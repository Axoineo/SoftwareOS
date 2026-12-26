# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Boot damaged and restored private copies of a D03 login disk and check what its user keeps.

    DISK=out/d03/build-XXXX/installed.raw DISK_SHA256=... ACCEL=kvm \\
        python3 -B tests/vm/recovery.py [CASE]...

The first guest sets up an account and preferences on a private copy. A project file is added
with that guest off. Each case then uses its own copy, changed only while no guest runs:

    restored      A fresh copy of DISK with the old home asks for a new password, keeps files
    identity      Another VM UUID gives no login. The original UUID logs in and keeps files
    hash-tree     A changed bit in the hash tree stops the boot before /var or /home is mounted
    boot-file     So does a changed root hash in the boot file
    damaged-home  A home without its superblock gives no login. Repaired offline, it logs in
    disk-errors   Errors that ext4 recorded on /var and /home are repaired during the start
    left-login    Signing in still works after 15 seconds of quick exits
    disk-types    The disk also starts as an NVMe, SATA and USB disk
    two-disks     A second disk from the same image gives no login. Without it, login works

Whenever a start is refused, the screen must say why.

DISK is only read. Every guest has one private disk, no network and private firmware variables.
A case's disk is deleted after it passes and kept for inspection if it fails. report.json is
written only after every chosen case has passed. It needs QEMU, tesseract and e2fsprogs.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
import mmap
import os
from pathlib import Path
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

import boot
import installed_boot
import installer
import selector
import state

disk = installer.disk
OUT = installer.ROOT / "out/i02"
BLOCK = 4096
SETTLE = 10  # Seconds a login prompt gets to appear after the boot has failed
PRESSES = 30  # Two a second. By default, systemd gives a console up at its sixth quick exit.
ESCAPES = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]|\r")
CMDLINE = re.compile(rb"ro root=/dev/mapper/root roothash=([0-9a-f]{64}) [\x20-\x7e]*")
VERITY = re.compile(rb"device-mapper: verity: [^\n]*metadata block (\d+) is corrupted")
# What the screen must say. These words avoid the letters that Tesseract confuses in this font.
NO_ACCOUNT = ("could not prepare the account", "set up on another", "press the")
NO_HOME = ("failed to", "/home", "stopped because a", "lost on restart")
NO_ROOT = ("panic", "verity")
TWO_DISKS = ("could not prepare the account", "disk is connected", "remove it")
PROJECT = "/live/recovery.project"
PREFERENCES = "/live/.config/softwareos/preferences.json"
ACCOUNT = ("/lib/softwareos/account/shadow", "/lib/softwareos/account/machine-id")


class Disk:
    """A private raw disk. Only used while no guest has it open."""

    def __init__(self, path, parts):
        self.path, self.parts = path, parts

    def start(self, name):
        return self.parts[name].start * disk.MIB

    def copy(self, path):
        subprocess.run(["cp", "--sparse=always", "--reflink=auto", "--", self.path, path],
                       check=True)
        path.chmod(0o600)  # An archived source may be read-only.
        return Disk(path, self.parts)

    def debugfs(self, name, command, *options, cwd=None):
        """Run one command. debugfs exits with 0 after most errors, so check the result."""
        target = f"{self.path}?offset={self.start(name)}"
        request = ["-R", command] if command else []
        return subprocess.run(["debugfs", *options, *request, target], cwd=cwd, check=True,
                              capture_output=True, timeout=120).stdout

    def fsck(self, *options, name="home"):
        """Check or repair one partition. 0 is clean, 1 repaired, others need attention."""
        return subprocess.run(["e2fsck", "-f", *options, f"{self.path}?offset="
                               f"{self.start(name)}"], capture_output=True,
                              timeout=600).returncode

    def read(self, name, *paths):
        found = {path: self.debugfs(name, f"cat {path}") for path in paths}
        if not all(found.values()):
            raise RuntimeError(f"a saved file on {name} is missing in {self.path}")
        return found

    def files(self):
        """What the user saved. home must be sound."""
        if self.fsck("-n"):
            raise RuntimeError(f"home is damaged in {self.path}")
        return self.read("home", PROJECT, PREFERENCES)

    def account(self):
        """A digest of the account, so that no password hash is kept or shown."""
        saved = self.read("state", *ACCOUNT)
        return hashlib.sha256(b"\0".join(saved.values())).hexdigest()

    def place(self, files, links=()):
        """Save files, their new folders and links in home as the live user, without a guest."""
        def own(path, mode):
            return [f"set_inode_field {path} {field} {value}"
                    for field, value in (("uid", 1000), ("gid", 1000), ("mode", mode))]

        links, folders, commands = dict(links), set(), []
        for path in [*files, *links]:
            folders.update(str(parent) for parent in Path(path).parents)
        for name in sorted(folders):
            if not self.debugfs("home", f"stat {name}").startswith(b"Inode:"):
                commands += [f"mkdir {name}", *own(name, "040755")]
        with tempfile.TemporaryDirectory(dir=self.path.parent) as tmp:
            for number, (path, data) in enumerate(files.items()):
                Path(tmp, str(number)).write_bytes(data)
                commands += [f"write {number} {path}", *own(path, "0100644")]
            commands += [f"symlink {path} {target}" for path, target in links.items()]
            Path(tmp, "commands").write_text("\n".join(commands) + "\n")
            self.debugfs("home", None, "-w", "-f", "commands", cwd=tmp)
        if (self.fsck("-n") or any(self.debugfs("home", f"cat {path}") != data
                                   for path, data in files.items())
                or any(f'"{target}"'.encode() not in self.debugfs("home", f"stat {path}")
                       for path, target in links.items())):
            raise RuntimeError(f"the files were not saved in {self.path}")

    def add_project(self):
        self.place({PROJECT: secrets.token_hex(32).encode() + b"\n"})

    def take_home(self, other):
        """Step 3 of the recovery steps in docs/installation/deployment-record.md."""
        home = self.parts["home"]
        subprocess.run(["dd", f"if={other.path}", f"of={self.path}", "bs=1M",
                        f"skip={home.start}", f"seek={home.start}", f"count={home.size}",
                        "conv=notrunc", "status=none"], check=True)

    def change(self, offset, data=None):
        """Replace bytes, or flip the lowest bit of one byte."""
        with self.path.open("r+b") as stream:
            if data is None:
                stream.seek(offset)
                data = bytes([stream.read(1)[0] ^ 1])
            stream.seek(offset)
            stream.write(data)

    def record_errors(self):
        """Leave a wrong link count and ext4's error mark in both partitions. Without the mark,
        the check at startup calls a partition clean."""
        for name, path in (("state", ACCOUNT[0]), ("home", PROJECT)):
            self.debugfs(name, f"set_inode_field {path} links_count 3", "-w")
            self.debugfs(name, "set_super_value state 2", "-w")

    def superblocks(self):
        """ext4 updates these at every mount."""
        with self.path.open("rb") as stream:
            found = []
            for name in ("state", "home"):
                stream.seek(self.start(name) + 1024)
                found.append(stream.read(1024))
            return found

    def command_line(self):
        """Return the boot file's command line and the offset of its root hash."""
        with self.path.open("rb") as stream, \
                mmap.mmap(stream.fileno(), self.start("system-a"),
                          access=mmap.ACCESS_READ) as area:
            found = list(CMDLINE.finditer(area, self.start("esp")))
            if len(found) != 1 or b" softwareos.login" not in found[0][0]:
                raise ValueError("DISK is not a login image")
            return found[0][0], found[0].start(1)


class Run:
    """The private source, one used installation and what its user saved."""

    def __init__(self, source, pair, accel, work, folder):
        self.source, self.pair, self.accel = source, pair, accel
        self.machine, self.secret = str(uuid.uuid4()), state.credentials()
        folder.mkdir()
        self.used = source.copy(work / "used.raw")
        state.login(folder / "first", self.used.path, pair, accel, self.machine, self.secret,
                    True)
        self.variables = folder / "private.fd"
        self.used.add_project()
        self.files, self.account = self.used.files(), self.used.account()

    def copy(self, folder):
        """The used installation again, on the same machine."""
        shutil.copyfile(self.variables, folder / "private.fd")
        return self.used.copy(folder / "disk.raw")

    def login(self, folder, media, **hardware):
        """Restart the installation on its own machine with its own password."""
        state.login(folder, media.path, self.pair, self.accel, self.machine, self.secret, False,
                    **hardware)


@contextmanager
def guest(run, folder, media, machine, *extra, options=boot.SERIAL):
    folder.mkdir()
    variables = folder.parent / "private.fd"
    if not variables.exists():
        shutil.copyfile(run.pair[1], variables)
    command = boot.qemu_command(media.path, run.pair[0], variables, run.accel, installed=True,
                                persistent=True, options=options)
    command[command.index("-serial") + 1] = "file:serial.log"
    command += ["-uuid", machine, "-qmp", "stdio", *extra]
    (folder / "command.txt").write_text(shlex.join(map(str, command)) + "\n")
    with (folder / "qemu.log").open("xb") as errors, \
            subprocess.Popen(command, cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=errors, bufsize=0) as proc:
        try:
            if "QMP" not in selector.response(proc):
                raise RuntimeError("missing monitor greeting")
            selector.request(proc, "qmp_capabilities")
            yield proc
        finally:
            if proc.poll() is None:
                proc.kill()


def serial(folder):
    path = folder / "serial.log"
    return ESCAPES.sub(b"", path.read_bytes()) if path.exists() else b""


def on_screen(proc, folder, name):
    """Save the screen and return its words in lower case."""
    selector.request(proc, "screendump", filename=f"{name}.png", format="png")
    text = subprocess.check_output(
        ["tesseract", str(folder / f"{name}.png"), "stdout", "-l", "eng", "--psm", "6"],
        text=True, stderr=subprocess.DEVNULL, timeout=15)
    (folder / f"{name}.txt").write_text(text)
    return " ".join(text.lower().split())


def control(proc, key):
    selector.request(proc, "send-key", keys=[{"type": "qcode", "data": name}
                                             for name in ("ctrl", key)], **{"hold-time": 80})


def sign_in(proc, folder, secret, *, first=False):
    """Set the password on a first boot, then log in and wait for the selector."""
    def screen(name, *terms, timeout=35, prompt=False):
        selector.screen(proc, folder, name, terms, timeout, last_line=prompt)

    if first:
        screen("enroll", "first boot", "new pass", timeout=100)
        state.type_line(proc, secret)
        screen("repeat", "repeat pass", prompt=True)
        state.type_line(proc, secret)
    screen("login", "login:", timeout=90)
    state.type_line(proc, "live")
    screen("password", "pass", prompt=True)
    state.type_line(proc, secret)
    # Only an installed system can pin applications.
    screen("authenticated", "is ready to start", "sort by", timeout=60)


def power_off(proc, folder, secret=None):
    selector.request(proc, "system_powerdown")
    if proc.wait(timeout=90) or b"reboot: Power down" not in serial(folder):
        raise RuntimeError(f"guest shutdown failed in {folder}")
    if secret and any(secret.encode() in path.read_bytes() for path in folder.glob("*.log")):
        raise RuntimeError("unexpected password echo")


def shows(text, words):
    """Look for every word. Tesseract reads an "m" of the console font as an "n" now and then."""
    return all(word.replace("m", "n") in text.replace("m", "n") for word in words)


def refuses_login(proc, folder, words, timeout=180):
    """The screen must say why there is no login, and none may follow."""
    deadline = time.monotonic() + timeout
    while not shows(on_screen(proc, folder, "refused"), words):
        if time.monotonic() >= deadline:
            raise RuntimeError(f"the screen does not explain the refusal in {folder}")
        time.sleep(1)
    time.sleep(SETTLE)
    text = on_screen(proc, folder, "refused")
    if any(word in text for word in ("login:", "password")) or b"login:" in serial(folder):
        raise RuntimeError(f"a login is offered in {folder}")


def refuses_root(run, folder, media, block):
    """dm-verity must reject one hash block before a user partition is mounted."""
    before = media.superblocks()
    with guest(run, folder, media, run.machine, options=boot.SCREEN) as proc:
        deadline = time.monotonic() + 240
        while installed_boot.PANIC not in serial(folder):
            if proc.poll() is not None or time.monotonic() >= deadline:
                raise RuntimeError(f"the root was not refused as expected in {folder}")
            time.sleep(1)
        time.sleep(2)  # The panic stays on the screen for 15 seconds.
        text = on_screen(proc, folder, "refused")
        status = proc.wait(timeout=60)
    failure = VERITY.search(serial(folder))
    if (status or not failure or int(failure[1]) != block
            or installed_boot.PANIC not in serial(folder)[failure.end():]):
        raise RuntimeError(f"the root was not refused as expected in {folder}")
    if not all(word in text for word in NO_ROOT):
        raise RuntimeError(f"the screen does not explain the refusal in {folder}")
    if media.superblocks() != before:
        raise RuntimeError(f"a user partition was mounted in {folder}")


def restored(run, folder):
    media = run.source.copy(folder / "disk.raw")
    media.take_home(run.used)
    secret, boots = state.credentials(), folder / "first"
    with guest(run, boots, media, str(uuid.uuid4())) as proc:
        # Neither key may end the only way to an account. Ctrl+D is an empty answer.
        selector.screen(proc, boots, "question", ("first boot", "new pass"), 100)
        control(proc, "c")
        time.sleep(1)
        control(proc, "d")
        selector.screen(proc, boots, "asks-again", ("first boot", "128 printable"), 20)
        sign_in(proc, boots, secret, first=True)
        selector.screen(proc, boots, "preferences", ("pinned", "sort by cat"), 35)
        power_off(proc, boots, secret)
    if media.account() == run.account:
        raise RuntimeError("the old account is still in use")
    return media


def identity(run, folder):
    media = run.copy(folder)
    with guest(run, folder / "other", media, str(uuid.uuid4()), options=boot.SCREEN) as proc:
        refuses_login(proc, folder / "other", NO_ACCOUNT)
        power_off(proc, folder / "other")
    run.login(folder / "original", media)
    if media.account() != run.account:
        raise RuntimeError("the account changed")
    return media


def hash_tree(run, folder):
    media = run.copy(folder)
    # The superblock and two upper levels take 130 blocks. The next one covers root block 0.
    block = 130
    media.change(media.start("verity-a") + block * BLOCK)
    refuses_root(run, folder / "changed", media, block)
    return media


def boot_file(run, folder):
    media = run.copy(folder)
    line, offset = media.command_line()
    digit = CMDLINE.match(line)[1][:1]
    media.change(offset, b"0" if digit != b"0" else b"1")
    refuses_root(run, folder / "changed", media, 1)  # The top of the tree is block 1.
    return media


def damaged_home(run, folder):
    media = run.copy(folder)
    media.change(media.start("home"), bytes(2 * BLOCK))
    if not media.fsck("-n"):
        raise RuntimeError("home is not damaged")
    with guest(run, folder / "damaged", media, run.machine, options=boot.SCREEN) as proc:
        refuses_login(proc, folder / "damaged", NO_HOME)
        selector.keys(proc, "ret")  # The prompt offers a restart, which ends this guest.
        if proc.wait(timeout=60):
            raise RuntimeError(f"Enter did not restart the guest in {folder}")
    if media.fsck("-y", "-b", "32768", "-B", str(BLOCK)) != 1 or media.files() != run.files:
        raise RuntimeError(f"the repair did not bring the files back in {folder}")
    run.login(folder / "repaired", media)
    return media


def disk_errors(run, folder):
    media = run.copy(folder)
    media.record_errors()
    if not all(media.fsck("-n", name=name) for name in ("state", "home")):
        raise RuntimeError("the partitions have no error to repair")
    run.login(folder / "repaired", media)
    if any(media.fsck("-n", name=name) for name in ("state", "home")):
        raise RuntimeError(f"the start did not repair the partitions in {folder}")
    return media


def left_login(run, folder):
    media = run.copy(folder)
    boots = folder / "exits"
    with guest(run, boots, media, run.machine) as proc:
        selector.screen(proc, boots, "before", ("login:",), 90, last_line=True)
        control(proc, "d")
        time.sleep(1)  # An exit clears the screen, and the prompt returns after two seconds.
        if "login:" in on_screen(proc, boots, "between"):
            raise RuntimeError(f"Ctrl+D did not end the login prompt in {boots}")
        for _ in range(PRESSES):
            control(proc, "d")
            time.sleep(0.5)
        time.sleep(4)
        sign_in(proc, boots, run.secret)
        power_off(proc, boots, run.secret)
    return media


def disk_types(run, folder):
    media = run.copy(folder)
    for bus in ("nvme", "sata", "usb"):
        run.login(folder / bus, media, bus=bus)
    return media


def two_disks(run, folder):
    media = run.copy(folder)
    second = "if=none,id=second,format=raw,snapshot=on,file=" + boot.drive(run.source.path)
    with guest(run, folder / "both", media, run.machine, "-drive", second, "-device",
               "virtio-blk-pci,drive=second", options=boot.SCREEN) as proc:
        refuses_login(proc, folder / "both", TWO_DISKS)
        power_off(proc, folder / "both")
    run.login(folder / "alone", media)
    return media


CASES = {"restored": restored, "identity": identity, "hash-tree": hash_tree,
         "boot-file": boot_file, "damaged-home": damaged_home, "disk-errors": disk_errors,
         "left-login": left_login, "disk-types": disk_types, "two-disks": two_disks}


def prepare(path, expected, work, copies=3):
    """Copy and verify DISK. copies is how many disks will exist at the same time."""
    if "eng" not in subprocess.check_output(["tesseract", "--list-langs"], text=True).split():
        raise ValueError("install the Tesseract English model or point TESSDATA_PREFIX at it")
    if (not path.is_file() or path.is_symlink() or path.suffix != ".raw"
            or not re.fullmatch("[0-9a-f]{64}", expected)):
        raise ValueError("provide a regular login DISK and its trusted DISK_SHA256")
    info = path.stat()
    size, remainder = divmod(info.st_size, disk.MIB)
    parts = disk.plan(size)
    if remainder:
        raise ValueError("unaligned disk size")
    need = copies * info.st_blocks * 512 + 2 * 1024 * disk.MIB
    if shutil.disk_usage(work).free < need:
        raise ValueError(f"needs {need // (1024 * disk.MIB) + 1} GiB of free space")
    source = Disk(path, parts).copy(work / "source.raw")
    installer.resolve.verify_file(source.path, expected)
    disk.inspect_disk(source.path)
    source.command_line()
    return source, {"bytes": info.st_size, "sha256": expected,
                    "layout": [[p.name, p.start, p.size] for p in parts.values()]}


def main(names):
    if os.geteuid() == 0:
        raise ValueError("use a disposable unprivileged worker")
    if not set(names) <= set(CASES):
        raise ValueError(f"choose from {' '.join(CASES)}")
    pair = boot.firmware(os.getenv("OVMF_CODE"), os.getenv("OVMF_VARS"))
    OUT.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=OUT, prefix="recovery-"))
    print(f"Preparing one used installation in {folder}", flush=True)
    results = {}
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        source, plan = prepare(Path(os.getenv("DISK", "")).absolute(),
                               os.getenv("DISK_SHA256", ""), Path(tmp))
        run = Run(source, pair, os.getenv("ACCEL", "tcg"), Path(tmp), folder / "used")
        for name in names or CASES:
            print(f"Recovery case {name}", flush=True)
            (folder / name).mkdir()
            media = CASES[name](run, folder / name)
            if media.files() != run.files:
                raise RuntimeError(f"{name} changed the user's files")
            media.path.unlink()
            results[name] = "PASS"
    report = {"source": plan, "firmware_sha256": [boot.digest(path) for path in pair],
              "recovery": results}
    (folder / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print("Passed", *results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=" ".join(__doc__.split("\n\n")[0].split()))
    parser.add_argument("case", nargs="*", help=f"{', '.join(CASES)}. Default: all")
    try:
        main(parser.parse_args().case)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(f"Recovery check failed: {exc}")

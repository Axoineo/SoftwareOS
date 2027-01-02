# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Shared toolkit for qualifying any catalog application in a disposable UEFI guest.

An application runner supplies only its catalog entry, input files, keyboard steps,
expected screen text and a check of the files it saved. This module boots the verified,
read-only ISO with no network device, adds the inputs through a disk that keeps the live
system's changes, starts the entry from the selector with the virtual keyboard and reads saved
files back from that disk afterwards. See tests/vm/wireshark.py for an example.
"""
import base64
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import socket
import subprocess
import tempfile
import time

import boot
import guest_line
import selector

FLATHUB = "dl.flathub.org"
# The start file keeps changes on the file system with this label, below these two folders. See
# profiles/live/start/hooks/softwareos-iso.
CHANGES = "softwareos.changes"
UPPER, WORK = "upper", "work"
LIVE_HOME = "/home/live"

# US layout. Each character is one key, optionally with shift.
QCODES = {" ": "spc", "/": "slash", ".": "dot", ",": "comma", "-": "minus", "=": "equal",
          "'": "apostrophe", ";": "semicolon", "\\": "backslash", "[": "bracket_left",
          "]": "bracket_right", "`": "grave_accent", "\n": "ret", "\t": "tab",
          "_": ("shift", "minus"), "+": ("shift", "equal"), '"': ("shift", "apostrophe"),
          ":": ("shift", "semicolon"), "&": ("shift", "7"), "!": ("shift", "1"),
          "@": ("shift", "2"), "#": ("shift", "3"), "$": ("shift", "4"), "%": ("shift", "5"),
          "^": ("shift", "6"), "*": ("shift", "8"), "(": ("shift", "9"), ")": ("shift", "0"),
          "<": ("shift", "comma"), ">": ("shift", "dot"), "?": ("shift", "slash"),
          "|": ("shift", "backslash"), "{": ("shift", "bracket_left"),
          "}": ("shift", "bracket_right"), "~": ("shift", "grave_accent")}


def chord(char):
    """Return the QEMU key names that type one character."""
    if char.isascii() and (char.islower() or char.isdigit()):
        return [char]
    if char.isascii() and char.isupper():
        return ["shift", char.lower()]
    code = QCODES[char]
    return list(code) if isinstance(code, tuple) else [code]


def press(monitor, *names):
    """Hold every key in names together, for shortcuts like ctrl-o."""
    selector.request(monitor, "send-key", keys=[{"type": "qcode", "data": n} for n in names],
                     **{"hold-time": 80})
    time.sleep(0.25)


def type_text(monitor, text):
    for char in text:
        press(monitor, *chord(char))


LONGEST_MENU = 20  # Entries to look at before giving up
# Letters Tesseract confuses on the console font. Applied to both sides, so a term still
# has to match everywhere else.
OCR_CONFUSIONS = str.maketrans({"w": "u", "j": "u", "y": "u", "m": "n"})
# Any of these on screen means the selector or session reported a failure.
FAILURES = ("not ready", "selection disabled", "graphics failed", "session failed",
            "did not open", "crashed (signal")


def normalize(text):
    return " ".join(text.lower().translate(OCR_CONFUSIONS).split())


def read_text(frame, mode):
    return subprocess.check_output(
        ["tesseract", str(frame), "stdout", "-l", "eng", "--psm", mode],
        text=True, stderr=subprocess.DEVNULL, timeout=15)


def read_frame(frame, wanted):
    """What OCR finds in a picture of the guest display"""
    text = read_text(frame, "6")
    if not all(term in normalize(text) for term in wanted):
        # Reading in lines can skip a whole row of a dialog. Look for scattered words too.
        text += "\n" + read_text(frame, "11")
    return text


def screen(monitor, folder, label, expected, timeout, reject=(), read=read_frame, pause=1):
    """Wait until the guest display contains every expected term.

    Any FAILURES text, or an application's own error text in reject, fails at once, unless the
    step expects it.
    """
    deadline = time.monotonic() + timeout
    frame = folder / f"{label}.png"
    wanted = [normalize(term) for term in expected]
    failures = [term for term in (*FAILURES, *reject)
                if not any(normalize(term) in part for part in wanted)]
    while True:
        selector.request(monitor, "screendump", filename=str(frame.resolve()), format="png")
        text = read(frame, wanted)
        frame.with_suffix(".txt").write_text(text)
        seen = normalize(text)
        if failed := [term for term in failures if normalize(term) in seen]:
            raise RuntimeError(f"{failed[0]}, see {frame}")
        if all(term in seen for term in wanted):
            print(f"Passed {label}", flush=True)
            return
        if time.monotonic() >= deadline:
            raise TimeoutError(f"did not see {expected} in {frame}")
        time.sleep(pause)


class Monitor:
    """QMP on a private Unix socket, shaped like the selector runner's process pipes."""

    def __init__(self, path, deadline):
        while True:
            try:
                self.sock = socket.socket(socket.AF_UNIX)
                self.sock.connect(str(path))
                break
            except (FileNotFoundError, ConnectionRefusedError):
                self.sock.close()
                if time.monotonic() >= deadline:
                    raise TimeoutError("QEMU monitor socket never opened")
                time.sleep(0.1)
        # Without a buffer, an event that arrives with a reply cannot hide it from select().
        self.stdout = self.sock.makefile("rb", buffering=0)
        self.stdin = self.sock.makefile("wb", buffering=0)

    def close(self):
        self.stdout.close()
        self.stdin.close()
        self.sock.close()


def overlay_disk(folder, label, inputs, *, journal=True, size="64M"):
    """Build an ext4 overlay adding root-owned, world-readable input files, without mounting.

    inputs maps absolute guest paths outside the live home to file contents. The guest's own
    changes need room as well. The file grows only with what is written into it.
    """
    if not re.fullmatch(r"[A-Z0-9]{1,16}", label):
        raise ValueError("overlay label must be 1-16 uppercase letters or digits")
    tree = folder / "disk"
    upper = tree / UPPER
    for name in (UPPER, WORK):
        (tree / name).mkdir(parents=True)
    for guest, data in inputs.items():
        path = Path(guest)
        if not path.is_absolute() or ".." in path.parts or path.is_relative_to(LIVE_HOME):
            raise ValueError(f"inputs must be absolute and read-only, not {guest}")
        target = upper / path.relative_to("/")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(0o644)
        for parent in target.relative_to(upper).parents:
            if parent != Path("."):
                (upper / parent).chmod(0o755)
    if (upper / "usr").exists():
        # A newer /usr looks like an update, after which systemd rebuilds every cache.
        os.utime(upper / "usr", (0, 0))
    disk = folder / "overlay.img"
    # Long runs read back flushed checkpoints while mounted. Without a journal,
    # debugfs can see them without waiting for a later journal checkpoint.
    options = [] if journal else ["-O", "^has_journal"]
    # Without room that only root can use, everybody sees the same free space.
    subprocess.run(["unshare", "--map-root-user", "--", "mke2fs", "-q", "-t", "ext4", "-m", "0",
                    *options, "-L", label, "-d", tree, disk, size], check=True)
    shutil.rmtree(tree)
    return disk


def firmware_files(inputs):
    """QEMU's words for a guest without that disk. The start takes the inputs from the firmware
    and writes them into the memory, where such a guest keeps every change."""
    lines = "".join(f"f+~ {path} 0644 root root - {base64.b64encode(data).decode()}\n"
                    for path, data in inputs.items())
    text = base64.b64encode(lines.encode()).decode()
    return ["-smbios", f"type=11,value=io.systemd.credential.binary:tmpfiles.extra={text}"]


def overlay_path(guest):
    """Return one literal absolute path for debugfs's command parser."""
    if (not re.fullmatch(r"(/[a-zA-Z0-9_.-]+)+", str(guest))
            or any(part in (".", "..") for part in str(guest).split("/"))):
        raise ValueError(f"invalid overlay path {guest}")
    return f"/{UPPER}{guest}"


def place(disk, guest):
    """Where debugfs finds a file of the guest: the image and the path in it. A string is the home
    partition of an installed disk, `file?offset=bytes`. Everything else is the overlay disk."""
    path = overlay_path(guest)
    if isinstance(disk, str):
        if not guest.startswith("/home/"):
            raise ValueError(f"{guest} is not in the home partition")
        return disk, guest.removeprefix("/home")
    return str(disk.resolve()), path


def present(disk, guest):
    """Check for a previous output. debugfs can exit zero even on a broken disk."""
    overlay_path(guest)
    image, path = place(disk, guest)
    result = subprocess.run(["debugfs", "-R", f"stat {path}", image],
                            env=dict(os.environ, LC_ALL="C"), capture_output=True,
                            check=True, text=True, timeout=15)
    if result.stdout.startswith("Inode:"):
        return True
    if result.stderr.rstrip().endswith(f"{path}: File not found by ext2_lookup"):
        return False
    raise RuntimeError(f"cannot check {path} on the overlay disk: {result.stderr.strip()}")


def read_back(disk, folder, guest, verify, timeout):
    """Copy a file the guest saved out of the overlay disk and return verify(data).

    Writeback can lag behind the application, so retry until verify stops raising.
    """
    image, path = place(disk, guest)
    target = folder / Path(guest).name
    deadline = time.monotonic() + timeout
    while True:
        target.unlink(missing_ok=True)
        subprocess.run(["debugfs", "-R", f"dump {path} {target.name}", image],
                       cwd=folder, check=True, capture_output=True, timeout=15)
        try:
            return verify(target.read_bytes())
        except (OSError, ValueError, IndexError) as error:
            problem = str(error) or type(error).__name__
        if time.monotonic() >= deadline:
            raise RuntimeError(f"{guest} not verified: {problem}")
        time.sleep(3)


def start(monitor, folder, name):
    """Start one catalog entry from the selector on tty1."""
    handshake(monitor)
    select(monitor, folder, name)


def handshake(monitor):
    """Enable QMP exactly once per connected monitor."""
    if "QMP" not in selector.response(monitor):
        raise RuntimeError("invalid QMP greeting")
    selector.request(monitor, "qmp_capabilities")


def select(monitor, folder, name, ready_timeout=360):
    """Start a catalog entry from an already connected guest at the selector."""
    screen(monitor, folder, "ready", ["details", "ready to start", name], ready_timeout)
    press(monitor, "home")
    for _ in range(LONGEST_MENU):
        try:
            # The selector names the highlighted entry below its list. OCR often skips the row
            # of keys at the bottom, because their boxes look like pictures.
            screen(monitor, folder, "selected", [f"{name} is ready to start"], 1)
            break
        except TimeoutError:
            press(monitor, "down")
    else:
        raise RuntimeError(f"the selector never highlighted {name}, see {folder}/selected.png")
    press(monitor, "ret")
    # labwc replaces tty1 at once, so the runner waits for its application's first screen.


def returned(monitor, folder, name, timeout=120):
    """Wait for the selector after the person closed the application."""
    screen(monitor, folder, "returned", ["ready", f"{name.lower()} closed"], timeout)


def helper(module):
    """A program of this folder that runs in the guest as root as soon as Guest asks for it, see
    guest_line.py."""
    program, unit = Path(module.__file__), "test-helper.service"
    start = f"[Service]\nExecStart=/usr/bin/python3 -B /srv/{program.name}\n"
    rule = (f'SUBSYSTEM=="virtio-ports", ATTR{{name}}=="{guest_line.NAME}", TAG+="systemd", '
            f'ENV{{SYSTEMD_WANTS}}+="{unit}"\n')
    return {
        f"/srv/{program.name}": program.read_bytes(),
        "/srv/guest_line.py": Path(guest_line.__file__).read_bytes(),
        f"/etc/systemd/system/{unit}": start.encode(),
        "/etc/udev/rules.d/90-test-helper.rules": rule.encode(),
    }


def hosts(server):
    """Give Flathub's name to a server of the test."""
    return {"/etc/hosts": f"127.0.0.1 localhost\n{server} {FLATHUB}\n".encode()}


def line(folder):
    """QEMU's words for the line to that program. Guest plugs it in."""
    return ["-chardev", f"socket,id=look,path={folder}/look.sock,server=on,wait=off",
            "-device", "virtio-serial"]


class Guest:
    """A guest with a cable that can be unplugged and with a helper that can be asked."""

    def __init__(self, monitor, folder):
        self.monitor, self.folder, self.looks = monitor, folder, {}
        handshake(monitor)
        self.line = socket.socket(socket.AF_UNIX)
        self.line.settimeout(30)
        self.line.connect(str(folder / "look.sock"))
        self.answers = self.line.makefile("rb")
        # The new device starts the helper, also in a guest that got its files a moment ago.
        selector.request(monitor, "device_add", driver="virtserialport", chardev="look",
                         name=guest_line.NAME, id="line")

    def ask(self, command):
        self.line.sendall(command.encode() + b"\n")
        return json.loads(self.answers.readline())

    def look(self, label, command="look"):
        state = self.ask(command)
        self.looks[label] = state
        (self.folder / "looks.json").write_text(json.dumps(self.looks, indent=1) + "\n")
        if "error" in state:
            raise RuntimeError(f"{label}: {state['error']}")
        return state

    def press(self, *keys):
        for key in keys:
            press(self.monitor, key)

    def end(self, pause=0.3):
        """Press Ctrl+Alt+Del."""
        keys = [{"type": "qcode", "data": name} for name in ("ctrl", "alt", "delete")]
        selector.request(self.monitor, "send-key", keys=keys, **{"hold-time": 40})
        time.sleep(pause)

    def type(self, text):
        type_text(self.monitor, text)

    def text(self):
        return self.ask("console")["text"]

    def sees(self, label, *texts, timeout=60, reject=()):
        """Wait for a text on the console. The helper reads it there, so no letter gets lost."""
        screen(self.monitor, self.folder, label, texts, timeout, reject,
               read=lambda *_: self.text(), pause=0.2)

    def welcome(self, timeout=60):
        """The first page of an image without software. Installing on a disk is the other choice."""
        self.sees("welcome", "> try softwareos", "install on a disk", timeout=timeout)
        self.press("ret")

    def starts(self, timeout=60):
        """From the first page to the start screen, without a network and without software"""
        self.welcome(timeout)
        self.sees("network", "continue without software")
        self.press("esc")
        self.sees("start", "no software is installed yet")

    def loses(self, label, word, *texts):
        """Wait until a word has left the screen, which still shows the others."""
        for _ in range(15):
            self.sees(label, *texts)
            if word not in (self.folder / f"{label}.txt").read_text().lower():
                return
            time.sleep(1)
        raise TimeoutError(f"{word} never left {label}.png")

    def plug(self, connected):
        selector.request(self.monitor, "set_link", name="cable", up=connected)


def guest(command, folder, label, timeout, qmp, drive, **watch):
    """Start QEMU and drive the guest as soon as boot.observe() has seen it start."""
    with (folder / "serial.log").open("wb", buffering=0) as log, \
            (folder / "qemu.log").open("wb") as errors, \
            subprocess.Popen(command, cwd=folder, stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=errors) as proc:
        try:
            boot.observe(proc, log, timeout, f" {CHANGES}={label}".encode() if label else b"",
                         **watch)
            monitor = Monitor(qmp, time.monotonic() + 15)
            try:
                drive(monitor)
            finally:
                monitor.close()
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


def run(ticket, label, inputs, workflow, report=None, *, journal=True, devices=None, size="64M"):
    """Boot the ISO from ISO and ISO_SHA256 with the inputs and run workflow.

    Without a label the guest keeps every change in memory, as it does on a USB stick.
    workflow(monitor, folder, disk, timeout) drives the guest and returns a dictionary
    of evidence for report.json. Evidence goes to out/<ticket>/run-*/. devices(folder) returns
    more words for QEMU. Without it the guest has no network card.
    """
    iso = Path(os.environ["ISO"]).resolve()
    checksum = boot.verify_iso(iso, os.environ["ISO_SHA256"])
    rom, template = boot.firmware(os.getenv("OVMF_CODE"), os.getenv("OVMF_VARS"))
    accel = os.getenv("ACCEL", "tcg")
    if "eng" not in subprocess.check_output(["tesseract", "--list-langs"], text=True).splitlines():
        raise RuntimeError("install the Tesseract English model for console checks")
    base = Path("out", ticket).resolve()
    base.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="run-", dir=base))
    print(f"Evidence: {folder}", flush=True)
    nvram = folder / "OVMF_VARS.fd"
    disk = overlay_disk(folder, label, inputs, journal=journal, size=size) if label else None
    qmp = folder / "qmp.sock"
    command = boot.qemu_command(iso, rom, nvram, accel) + [
        *(["-drive", f"if=virtio,format=raw,file={disk}"] if disk else firmware_files(inputs)),
        "-qmp", f"unix:{qmp},server=on,wait=off",
    ] + (devices(folder) if devices else [])
    (folder / "command.txt").write_text(shlex.join(command) + "\n")
    result = {"iso_sha256": checksum, "accel": accel, "command": command, "status": "failed",
              "firmware": {str(p): boot.digest(p) for p in (rom, template)}, **(report or {})}
    timeout = 120 if accel == "kvm" else 540
    started = time.monotonic()
    try:
        shutil.copyfile(template, nvram)
        guest(command, folder, label, timeout, qmp, lambda monitor: result.update(
            workflow(monitor, folder, disk, 600 if accel == "tcg" else 180)))
        result["status"] = "passed"
    except Exception as error:
        result["error"] = str(error)
        raise
    finally:
        result["elapsed_seconds"] = round(time.monotonic() - started, 2)
        (folder / "report.json").write_text(json.dumps(result, indent=2) + "\n")
    return folder

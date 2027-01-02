# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Install SoftwareOS from a stick on a disk, as a person would, and use it from there.

    ISO=out/b02/build-XXXX/artifacts/softwareos-....iso ISO_SHA256=... ACCEL=kvm \\
        python3 -B tests/vm/installer.py [CASE]...

    whole     From an empty disk to daily use. Other disks stay as they are
    software  Software from a small copy of Flathub, a saved order and a second installation
    keep      A damaged system is installed again. The files stay, and there is a new password
    cut       The power goes while SoftwareOS is copied. The disk cannot start, the files are safe
    two       Two disks with SoftwareOS in one PC. Each has its own files and password
    places    A disk with old files on SATA, and one on USB that starts in another PC as well
    refusals  What the screen says about damage, and what the start repairs by itself

The report of the case whole has the size of every partition and how much of it is in use.

Everything is virtual. Each disk is a new file below out/i02, and no PC has a network card except
in the case software, whose network has nothing but that copy. The firmware of a PC remembers its
settings from one start to the next, as a real one does. A case that fails keeps its disks.
"""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import string
import subprocess
import sys
import tempfile
import time

import apps
import boot
import flathub_copy as flathub
import installer_guest
import selector
import software
import software_guest

MIB, GIB = 1 << 20, 1 << 30
# Where each partition starts, in MiB. crates/selector/src/disks.rs has their sizes.
START = {"esp": 1, "system-a": 513, "system-b": 4609, "state": 8705, "home": 9217}
FIRST = {"nvme": "/dev/nvme0n1p", "sata": "/dev/sda", "usb": "/dev/sda"}
NOTE = "/live/Documents/note"
# The firmware prints this in every start. What comes after it is only on the screen.
FIRMWARE = b"BdsDxe: "
AGAIN = ("start this pc from a stick", "and install it again", "your files can stay")


class Disk:
    """A disk of a virtual PC. The host looks into it only while no PC has it."""

    def __init__(self, path, bus):
        self.path, self.bus = path, bus

    def copy(self, path):
        subprocess.run(["cp", "--sparse=always", "--reflink=auto", "--", self.path, path],
                       check=True)
        return Disk(path, self.bus)

    def changed(self):
        """When a guest has last written to it"""
        return self.path.stat().st_mtime_ns

    def boot_files(self):
        """The files that make it start"""
        place = f"{self.path}@@{START['esp'] * MIB}"
        found = subprocess.run(["mdir", "-b", "-/", "-i", place, "::/"], capture_output=True,
                               text=True).stdout
        return sorted(line for line in found.splitlines() if line.lower().endswith(".efi"))

    def debugfs(self, name, *commands):
        """Look into a partition, or change it."""
        text = "\n".join(commands) + "\n"
        return subprocess.run(["debugfs", "-w", "-f", "-",
                               f"{self.path}?offset={START[name] * MIB}"], input=text, text=True,
                              check=True, capture_output=True, timeout=120).stdout

    def partitions(self):
        """Name, start and size of each partition in MiB, as the table has them"""
        table = json.loads(subprocess.run(["sfdisk", "--json", self.path], check=True, text=True,
                                          capture_output=True).stdout)["partitiontable"]
        scale = MIB // table["sectorsize"]
        return [(row["name"], row["start"] / scale, row["size"] / scale)
                for row in table["partitions"]]

    def used(self, name):
        """MiB in use. The rest belongs to the person, apart from what ext4 keeps for itself."""
        if name == "esp":
            place = f"{self.path}@@{START[name] * MIB}"
            text = subprocess.run(["mdir", "-/", "-b", "-i", place, "::/"], check=True, text=True,
                                  capture_output=True).stdout
            return round(sum(len(self.boot_file(line)) for line in text.splitlines()
                             if not line.endswith("/")) / MIB, 1)
        text = subprocess.run(["debugfs", "-R", "stats -h",
                               f"{self.path}?offset={START[name] * MIB}"],
                              check=True, text=True, capture_output=True).stdout
        found = {key: int(re.search(rf"^{key}: +(\d+)$", text, re.M)[1])
                 for key in ("Block count", "Free blocks", "Block size")}
        return round((found["Block count"] - found["Free blocks"]) * found["Block size"] / MIB, 1)

    def boot_file(self, name):
        place = f"{self.path}@@{START['esp'] * MIB}"
        return subprocess.run(["mcopy", "-n", "-i", place, name, "-"], check=True,
                              capture_output=True).stdout

    def fsck(self, name, *options):
        """0 is a sound partition, 1 a repaired one."""
        return subprocess.run(["e2fsck", "-f", *options,
                               f"{self.path}?offset={START[name] * MIB}"], capture_output=True,
                              timeout=300).returncode

    def note(self):
        """What the person has written, read without the system"""
        found = subprocess.run(["debugfs", "-R", f"cat {NOTE}",
                                f"{self.path}?offset={START['home'] * MIB}"], check=True,
                               capture_output=True, text=True).stdout
        return found

    def mounted(self):
        """The first block of ext4 changes whenever somebody uses the partition."""
        with self.path.open("rb") as file:
            blocks = []
            for name in ("state", "home"):
                file.seek(START[name] * MIB + 1024)
                blocks.append(file.read(1024))
        return blocks

    def write(self, place, data):
        with self.path.open("r+b") as file:
            file.seek(place)
            file.write(data)

    def flip(self, place):
        with self.path.open("rb") as file:
            file.seek(place)
            byte, = file.read(1)
        self.write(place, bytes([byte ^ 1]))


class PC:
    """A virtual PC with its disks and the settings of its firmware"""

    def __init__(self, folder, stick):
        folder.mkdir()
        self.folder, self.stick, self.disks = folder, stick, []
        self.accel, self.secret, self.machine = os.getenv("ACCEL", "tcg"), password(), ""
        self.rom, template = boot.firmware(os.getenv("OVMF_CODE"), os.getenv("OVMF_VARS"))
        self.settings = folder / "OVMF_VARS.fd"
        shutil.copyfile(template, self.settings)

    def disk(self, name, bus, size=16 * GIB):
        path = self.folder / f"{name}.raw"
        with path.open("xb") as file:
            file.truncate(size)
        self.disks.append(Disk(path, bus))
        return self.disks[-1]

    def copy(self, folder):
        other = PC(folder, self.stick)
        shutil.copyfile(self.settings, other.settings)
        other.secret, other.machine = self.secret, self.machine
        other.disks = [disk.copy(folder / disk.path.name) for disk in self.disks]
        return other

    def words(self, stick, options, settings):
        return boot.qemu_command(self.stick if stick else None, self.rom, settings, self.accel,
                                 usb=True, options=options,
                                 disks=[(disk.path, disk.bus) for disk in self.disks])

    def run(self, label, command, steps, **watch):
        folder = self.folder / label
        qmp = folder / "qmp.sock"
        apps.guest([*command, "-qmp", f"unix:{qmp},server=on,wait=off"], folder, None,
                   120 if self.accel == "kvm" else 540, qmp, steps, **watch)
        print(f"Passed {self.folder.name} {label}", flush=True)

    def start(self, label, steps, *, stick=False, installed=None, server=None, extra=()):
        """Turn it on and do the steps with a Guest. With the stick it starts from there, unless
        the firmware prefers an installed disk. Only then does it remember new settings."""
        folder = self.folder / label
        folder.mkdir()
        settings = self.settings
        if not stick:
            settings = shutil.copyfile(self.settings, folder / "OVMF_VARS.fd")
        inputs, line = apps.helper(installer_guest), apps.line(folder)
        if server:
            inputs = apps.helper(software_guest) | apps.hosts(software.THIS_PC)
            inputs |= server.copy.trust()
            line = software.devices(folder)

        def drive(monitor):
            guest = software.Guest(monitor, folder, server)
            try:
                steps(guest)
            except (RuntimeError, TimeoutError):
                guest.look("failed")
                raise

        command = [*self.words(stick, boot.SERIAL, settings), *apps.firmware_files(inputs),
                   *line, *extra]
        self.run(label, command, drive,
                 installed=not stick if installed is None else installed)

    def refuses(self, label, *words, keys=()):
        """Turn it on without the stick. It has to say on the screen why it does not go on."""
        folder = self.folder / label
        folder.mkdir()
        settings = shutil.copyfile(self.settings, folder / "OVMF_VARS.fd")

        def drive(monitor):
            apps.handshake(monitor)
            apps.screen(monitor, folder, "refused", words, 90)
            if keys:
                apps.press(monitor, *keys)
                ends(monitor)

        self.run(label, self.words(False, boot.SCREEN, settings), drive,
                 installed=True, goal=FIRMWARE)


def password():
    return "".join(secrets.choice(string.ascii_lowercase) for _ in range(12))


def ends(monitor, timeout=90):
    """Wait until the PC restarts or turns itself off, which ends QEMU."""
    monitor.sock.settimeout(timeout)
    while monitor.stdout.readline():
        pass


def off(guest):
    selector.request(guest.monitor, "system_powerdown")
    ends(guest.monitor)


def expect(found, **wanted):
    """Compare what the guest says about itself."""
    wrong = [f"{key} is {found[key]}, not {value}" for key, value in wanted.items()
             if found[key] != value]
    if wrong:
        raise RuntimeError(", ".join(wrong))


def opens_installer(guest, software=False):
    """From the first page, or with a key where the image has software of its own"""
    if software:
        guest.sees("start", "ready to start", timeout=120)
        guest.press("i")
    else:
        guest.sees("welcome", "what do you want to do", "> try softwareos", "install on a disk",
                   timeout=120)
        guest.press("down", "ret")
    guest.sees("disks", "choose the disk for softwareos", "nothing changes until you confirm it")


def pick(guest, *words):
    """Move to the disk whose line has these words and return its name."""
    guest.press("home")
    for _ in range(9):
        text = guest.text()
        lines = [line for line in text.splitlines() if line.lstrip().startswith("> ")]
        if lines and all(word in lines[0] for word in words):
            return re.search(r"Details of (\w+)", text)[1]
        guest.press("down")
    raise RuntimeError(f"the list has no disk with {words}: {guest.text()}")


def confirm(guest, name):
    """Type the name of the disk. Only then can Enter erase it."""
    guest.sees("confirm", f"type {name} to confirm", "use the whole disk")
    guest.type(name)
    guest.sees("typed", "erase and install")


def erase(guest, *words):
    name = pick(guest, *words)
    guest.press("ret")
    confirm(guest, name)
    guest.press("ret")


def keep(guest):
    """Install again on the disk that has SoftwareOS and keep its files."""
    pick(guest, "SoftwareOS")
    guest.press("ret")
    guest.sees("again", "softwareos is already on this disk", "> install again and keep my files",
               "erase the disk and start from the beginning")
    guest.press("ret")
    guest.sees("keep", "your files, your software and its settings stay",
               "you choose a new password")
    guest.press("ret")


def installed(guest):
    """The end of an installation. The PC restarts then."""
    guest.sees("installed", "softwareos is installed", "take out the stick", timeout=240,
               reject=("choose the disk",))
    guest.press("ret")
    ends(guest.monitor)


def new_password(guest, secret):
    guest.sees("password", "choose a password for this pc", "8 to 64 characters", timeout=120)
    guest.type(secret + "\n")
    guest.sees("again", "type the same password again")
    guest.type(secret + "\n")


def sign_in(guest, secret):
    guest.sees("password", "type your password", timeout=120)
    guest.type(secret + "\n")


def without_software(guest):
    """A start without software begins with the network, which this PC does not have."""
    guest.sees("network", "continue without software")
    guest.press("esc")
    guest.sees("start", "no software is installed yet")


def is_sound(state, disk):
    """A system that has started from this disk as it should"""
    for target, number in (("/var", 4), ("/home", 5)):
        row = state["mounts"][target]
        if row["source"] != f"{FIRST[disk.bus]}{number}" or not {"nosuid", "nodev"} <= {
                *row["options"].split(",")}:
            raise RuntimeError(f"{target} is {row}")
    if "verity" not in state["check"]:
        raise RuntimeError(f"nothing checks the system: {state['check']}")
    expect(state, failed=[], account="$y$", password=1, mode="-rw-------")
    if "system.journal" not in state["log"]:
        raise RuntimeError("the log is not kept")


def same_system(disk):
    """The disk has the system and the boot file of the stick, bit by bit, and only the planned
    partitions. This is the comparison of the installed files with those of the live system."""
    iso = Path(os.environ["ISO"])
    end = disk.path.stat().st_size // MIB
    places = [*START.values(), end - 1]
    planned = [(name, start, after - start)
               for (name, start), after in zip(START.items(), places[1:])]
    if (found := disk.partitions()) != planned:
        raise RuntimeError(f"the partitions are {found}, not {planned}")
    size = 0
    with subprocess.Popen(["bsdtar", "-xOf", iso, "softwareos/system.erofs"],
                          stdout=subprocess.PIPE) as source, disk.path.open("rb") as target:
        target.seek(START["system-a"] * MIB)
        while block := source.stdout.read(MIB):
            if target.read(len(block)) != block:
                raise RuntimeError(f"the system differs from the stick after {size} bytes")
            size += len(block)
    boot_file = subprocess.run(["bsdtar", "-xOf", iso, "softwareos/boot.efi"], check=True,
                               capture_output=True).stdout
    own = [name for name in disk.boot_files() if "/EFI/Linux/" in name]
    if source.returncode or not size or [disk.boot_file(name) for name in own] != [boot_file]:
        raise RuntimeError(f"the boot files {own} are not the one of the stick")
    used = {"system-a": round(size / MIB, 1), "system-b": 0}
    return {"iso_mib": round(iso.stat().st_size / MIB, 1), "partitions": {
        name: {"mib": int(space), "used_mib": used[name] if name in used else disk.used(name)}
        for name, _, space in found}}


def entry(state, word):
    """The number of a system in the firmware's list"""
    return next(number for number, name, place in state["firmware"] if word in name + place)


def used(pc):
    """A PC with SoftwareOS, a password and a document. It starts from the stick next."""
    pc.disk("used", "nvme")
    def install(guest):
        opens_installer(guest)
        erase(guest, "NVMe")
        installed(guest)

    def first(guest):
        new_password(guest, pc.secret)
        without_software(guest)
        state = guest.look("saved", "save note words")
        expect(state, documents={"note": "words"})
        pc.machine = state["machine"]
        guest.look("stick", f"next {entry(state, 'USB')}")
        off(guest)

    pc.start("install", install, stick=True)
    pc.start("first", first, stick=True, installed=True)


def whole(pc):
    disk, linux = pc.disk("target", "nvme"), pc.disk("linux", "sata", 20 * GIB)
    small = pc.disk("small", "usb", 8 * GIB)
    subprocess.run(["mkfs.ext4", "-q", "-F", linux.path], check=True)
    before = [other.changed() for other in pc.disks]

    def install(guest):
        opens_installer(guest)
        pick(guest, "8.6 GB", "USB", "Empty")
        guest.sees("small", "it is too small", "at least 14 gb")
        pick(guest, "16 GB", "USB", "Files")
        guest.sees("stick", "it is in use", "softwareos may have started from it")
        name = pick(guest, "21 GB", "SATA", "Linux")
        guest.sees("linux", "the disk has files, but no partitions")
        guest.press("ret")
        guest.sees("warning", "everything on it will be lost", f"type {name} to confirm")
        guest.type("wrong\n")
        guest.sees("still", f"type {name} to confirm", "wrong")
        guest.press("esc")
        guest.sees("back", "choose the disk")
        guest.press("esc")
        opens_installer(guest)
        if [other.changed() for other in pc.disks] != before:
            raise RuntimeError("a disk was written before anybody confirmed it")
        guest.look("renamed", "rename")
        erase(guest, "17 GB", "NVMe", "Empty")
        # While the disk is written, Ctrl+Alt+Del must not restart the PC.
        for _ in range(12):
            guest.end()
        installed(guest)

    pc.start("install", install, stick=True)
    if [linux.changed(), small.changed()] != before[1:]:
        raise RuntimeError("another disk was written")
    sizes = same_system(disk)

    def first(guest):
        # The stick is still there, but the firmware has a new entry for the disk.
        guest.sees("password", "choose a password for this pc", timeout=120)
        guest.end()
        guest.type(pc.secret + "\n")
        guest.sees("again", "type the same password again")
        guest.type(pc.secret + "x\n")
        guest.sees("different", "the two passwords are not the same")
        new_password(guest, pc.secret)
        without_software(guest)
        state = guest.look("first")
        is_sound(state, disk)
        expect(state, starts=1)
        if state["firmware"][0][1] != "SoftwareOS":
            raise RuntimeError(f"the firmware prefers {state['firmware'][0]}")
        expect(guest.look("saved", "save note words"), documents={"note": "words"})
        pc.machine = state["machine"]
        off(guest)

    pc.start("first", first, stick=True, installed=True)
    pc.disks = [disk]

    def second(guest):
        for wrong in range(3):
            sign_in(guest, "not" + pc.secret)
            guest.sees(f"wrong-{wrong}", "this password is not right")
        guest.sees("forgotten", "install it again", "your files can stay")
        sign_in(guest, pc.secret)
        without_software(guest)
        state = guest.look("second")
        is_sound(state, disk)
        expect(state, documents={"note": "words"}, machine=pc.machine, starts=2)
        # Nobody gets past the password when the start screen has ended.
        guest.look("left", "leave")
        sign_in(guest, pc.secret)
        without_software(guest)
        off(guest)

    pc.start("second", second)
    if same_system(disk)["partitions"]["system-a"] != sizes["partitions"]["system-a"]:
        raise RuntimeError("the system has changed while it was in use")
    return sizes


def after_keep(pc):
    """The start after a second installation: a new password and the old files"""
    def again(guest):
        new_password(guest, pc.secret)
        without_software(guest)
        state = guest.look("again")
        is_sound(state, pc.disks[0])
        # Software that belongs to this PC goes on working, because its number stays as well.
        expect(state, documents={"note": "words"}, machine=pc.machine)
        off(guest)

    pc.start("again", again)


def with_software(pc):
    """Software, its order and its pins survive a restart and a second installation."""
    server = flathub.Server(flathub.Copy(pc.folder))

    def install(guest):
        sign_in(guest, pc.secret)
        guest.connect()
        guest.opens_list()
        guest.mark("draw", "chess")
        guest.press("ret")
        guest.sees("check", "2 to install", reject=("in memory",))
        guest.press("ret")
        guest.sees("done", "everything is done", "chess ready", reject=("in memory",))
        guest.press("ret")
        guest.sees("closed", "draw ended", "draw is ready to start", "sort by name")
        guest.press("o")
        guest.sees("sorted", "preferences saved", "sort by catalog")
        guest.press("down", "p")
        guest.sees("pinned", "preferences saved", "pinned", "chess is ready to start")
        guest.has("closed", "Chess", "Draw", primary="Draw")
        off(guest)

    def is_there(guest):
        guest.sees("start", "draw is ready to start", "pinned", "sort by catalog", "chess",
                   reject=("in memory",))
        guest.has("start", "Chess", "Draw", primary="Draw")
        guest.press("ret")
        guest.sees("closed", "draw ended", "draw is ready to start")
        off(guest)

    def next_start(guest):
        sign_in(guest, pc.secret)
        is_there(guest)

    def reinstall(guest):
        opens_installer(guest)
        keep(guest)
        installed(guest)

    def after(guest):
        new_password(guest, pc.secret)
        is_there(guest)

    pc.start("install", install, server=server)
    pc.start("next", next_start, server=server)
    pc.start("reinstall", reinstall, stick=True)
    pc.secret = password()
    pc.start("after", after, server=server)


def damaged_system(pc):
    disk = pc.disks[0]
    # The first block has the description of the file system, so every start reads it.
    disk.flip(START["system-a"] * MIB + 1024 + 16)
    before = disk.mounted()
    pc.refuses("damaged", "the system on the disk is damaged", *AGAIN)
    if disk.mounted() != before:
        raise RuntimeError("the files were in use although the system is damaged")

    def install(guest):
        opens_installer(guest)
        keep(guest)
        installed(guest)

    pc.start("install", install, stick=True)
    pc.secret = password()
    after_keep(pc)


def cut(pc):
    disk = pc.disks[0]

    def begins(guest):
        opens_installer(guest)
        keep(guest)
        guest.sees("copying", "copy softwareos ...", timeout=120)
        guest.look("stick", f"next {entry(guest.look('copying'), 'USB')}")
        guest.sees("still-copying", "copy softwareos ...")
        # QEMU ends here, in the middle of the work.

    pc.start("cut", begins, stick=True)
    if (files := disk.boot_files()) or disk.note() != "words":
        raise RuntimeError(f"after the cut: {files}, {disk.note()!r}")
    pc.refuses("no-start", "no bootable option or device was found")

    def install(guest):
        opens_installer(guest)
        keep(guest)
        installed(guest)

    pc.start("install", install, stick=True)
    after_keep(pc)


def two(pc):
    first, second = pc.disks[0], pc.disk("second", "sata")
    other = password()

    def install(guest):
        opens_installer(guest)
        erase(guest, "SATA", "Empty")
        installed(guest)

    before = first.changed()
    pc.start("install", install, stick=True)
    if first.changed() != before:
        raise RuntimeError("the installation wrote to the other disk")
    found = {}

    def new(guest):
        new_password(guest, other)
        without_software(guest)
        state = guest.look("new")
        is_sound(state, second)
        expect(state, documents={})
        own = [number for number, name, _ in state["firmware"] if name == "SoftwareOS"]
        if state["machine"] == pc.machine or len(own) != 2 or own[0] != state["firmware"][0][0]:
            raise RuntimeError(f"two installations: {state['machine']}, {state['firmware']}")
        guest.look("old", f"next {own[1]}")
        found["old"] = own[1]
        off(guest)

    pc.start("new", new, stick=True, installed=True)

    def old(guest):
        sign_in(guest, pc.secret)
        without_software(guest)
        state = guest.look("old")
        is_sound(state, first)
        expect(state, documents={"note": "words"}, machine=pc.machine)
        off(guest)

    pc.start("old", old)


def places(pc):
    disk = pc.disk("sata", "sata", 20 * GIB)
    subprocess.run(["mkfs.ext4", "-q", "-F", disk.path], check=True)
    usb, spare = pc.disk("usb", "usb"), pc.disk("spare", "usb")
    pc.disks.remove(spare)
    before = [usb.changed(), spare.changed()]
    words = ["-drive", f"if=none,id=spare,format=raw,file={boot.drive(spare.path)}"]

    def sata(guest):
        opens_installer(guest)
        # Another disk of the same size takes the place of the chosen one.
        name = pick(guest, "17 GB", "USB", "Empty")
        guest.press("ret")
        confirm(guest, name)
        exchange(guest.monitor)
        guest.press("ret")
        guest.sees("changed", "the disk has changed since you chose it", "nothing was written")
        if [usb.changed(), spare.changed()] != before:
            raise RuntimeError("a disk was written although it had changed")
        erase(guest, "21 GB", "SATA", "Linux")
        installed(guest)

    def first(guest):
        new_password(guest, pc.secret)
        without_software(guest)
        state = guest.look("first")
        is_sound(state, pc.disks[0])
        expect(state, documents={})
        off(guest)

    def stick(guest):
        opens_installer(guest)
        erase(guest, "17 GB", "USB", "Empty")
        guest.sees("installed", "softwareos is installed", "choose it in the boot menu",
                   timeout=240, reject=("choose the disk",))
        guest.press("ret")
        ends(guest.monitor)

    pc.start("sata", sata, stick=True, extra=words)
    pc.disks = [disk]
    pc.start("sata-first", first)
    pc.disks = [usb]
    fresh = shutil.copyfile(boot.firmware(os.getenv("OVMF_CODE"), os.getenv("OVMF_VARS"))[1],
                            pc.settings)
    pc.start("usb", stick, stick=True)
    # Another PC, which has never seen this disk
    shutil.copyfile(boot.firmware(os.getenv("OVMF_CODE"), os.getenv("OVMF_VARS"))[1], fresh)
    pc.start("usb-first", first)


def exchange(monitor):
    """Pull out the USB disk and plug in the spare one."""
    selector.request(monitor, "device_del", id="disk1")
    while True:
        event = json.loads(monitor.stdout.readline())
        if event.get("event") == "DEVICE_DELETED" and event["data"].get("device") == "disk1":
            break
    selector.request(monitor, "device_add", driver="usb-storage", bus="xhci.0", id="spare",
                     drive="spare")
    time.sleep(3)


def refusals(pc):
    disk = pc.disks[0]
    clean = disk.copy(pc.folder / "clean.raw")

    def damaged(name, change):
        clean.copy(disk.path)
        change()
        return name

    def hash_of_boot_file():
        """Another first digit of the hash in the boot file, for both of its entries"""
        data = disk.path.open("rb").read(START["system-a"] * MIB)
        places = [found.end() for found in re.finditer(rb"softwareos\.system=", data)]
        if not places:
            raise RuntimeError("the boot file has no hash")
        for place in places:
            disk.write(place, b"0" if data[place:place + 1] != b"0" else b"1")

    def no_password():
        """The file is there, but it is empty. That must not open the PC."""
        empty = pc.folder / "empty"
        empty.touch()
        disk.debugfs("state", "cd /lib/softwareos", "rm password", f"write {empty} password")

    def errors():
        for name, path in (("state", "/lib/softwareos/password"), ("home", NOTE)):
            disk.debugfs(name, f"set_inode_field {path} links_count 3", "set_super_value state 2")
            if disk.fsck(name, "-n") == 0:
                raise RuntimeError(f"{name} has no error to repair")

    pc.refuses(damaged("boot-file", hash_of_boot_file),
               "the disk has no system for its boot file", *AGAIN)
    pc.refuses(damaged("home", lambda: disk.write(START["home"] * MIB, bytes(8192))),
               "a system service failed", "/home", "restart", *AGAIN, keys=["ret"])
    pc.refuses(damaged("password", no_password),
               "a system service failed", "(sign in to", "restart", *AGAIN, keys=["ret"])
    damaged("home-again", lambda: disk.write(START["home"] * MIB, bytes(8192)))
    if disk.fsck("home", "-y", "-b", "32768", "-B", "4096") != 1 or disk.note() != "words":
        raise RuntimeError("the usual repair of ext4 does not bring the files back")

    def repaired(guest):
        sign_in(guest, pc.secret)
        without_software(guest)
        state = guest.look("repaired")
        is_sound(state, disk)
        expect(state, documents={"note": "words"}, machine=pc.machine)
        off(guest)

    pc.start(damaged("errors", errors), repaired)
    if any(disk.fsck(name, "-n") for name in ("state", "home")):
        raise RuntimeError("the start did not repair the partitions")

    def full(guest):
        sign_in(guest, pc.secret)
        without_software(guest)
        expect(guest.look("full", "fill"), free=0)
        for word, status in (("ensure", "storage-full"), ("set selector.order \"name\"",
                                                          "storage-full")):
            if (answer := guest.look(word.split()[0], f"preferences {word}"))["status"] != status:
                raise RuntimeError(f"{word}: {answer}")
        off(guest)

    pc.start(damaged("full", lambda: None), full)
    pc.start("full-again", repaired)


CASES = {"whole": whole, "software": with_software, "keep": damaged_system, "cut": cut, "two": two,
         "places": places, "refusals": refusals}
EMPTY = ("whole", "places")  # These cases begin with empty disks, the others with a used PC.


def write_stick(iso, folder):
    """A stick is larger than what was written to it."""
    stick = Disk(iso, "usb").copy(folder / "stick.raw").path
    os.truncate(stick, 15 * GIB)
    return stick


def main(names):
    if os.geteuid() == 0:
        raise ValueError("use an ordinary user")
    iso = Path(os.environ["ISO"])
    boot.verify_iso(iso, os.environ["ISO_SHA256"])
    flathub.alone()  # The case software has a network without the rest of the world.
    base = Path("out/i02").resolve()
    base.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="run-", dir=base))
    print(f"Evidence: {folder}", flush=True)
    stick = write_stick(iso, folder)
    report = {"iso_sha256": os.environ["ISO_SHA256"], "seconds": {}}
    ready = None
    for name in names:
        started = time.monotonic()
        if name in EMPTY:
            pc = PC(folder / name, stick)
        else:
            if not ready:
                ready = PC(folder / "used", stick)
                used(ready)
            pc = ready.copy(folder / name)
        if found := CASES[name](pc):
            report[name] = found
        for disk in pc.folder.glob("*.raw"):
            disk.unlink()
        report["seconds"][name] = round(time.monotonic() - started, 1)
        print(f"Passed {name} in {report['seconds'][name]} s", flush=True)
    for disk in folder.rglob("*.raw"):
        disk.unlink()
    (folder / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print("Passed", *names)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=" ".join(__doc__.split("\n\n")[0].split()))
    parser.add_argument("case", nargs="*", help=f"{', '.join(CASES)}. Default: all")
    try:
        main(parser.parse_args().case or CASES)
    except (KeyError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Installation failed: {error}")

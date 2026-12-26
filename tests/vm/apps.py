# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Shared toolkit for qualifying any catalog application in a disposable UEFI guest.

An application runner supplies only its catalog entry, input files, keyboard steps,
expected screen text and a check of the files it saved. This module boots the verified,
read-only ISO with no network device, adds the inputs through a disk that keeps the live
system's changes, starts the entry from the selector with the virtual keyboard and reads saved
files back from that disk afterwards. See tests/vm/wireshark.py for an example.
"""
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
import selector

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
OCR_CONFUSIONS = str.maketrans({"w": "u", "j": "u", "m": "n"})
# Any of these on screen means the selector or session reported a failure.
FAILURES = ("not ready", "selection disabled", "graphics failed", "session failed")


def normalize(text):
    return " ".join(text.lower().translate(OCR_CONFUSIONS).split())


def read_text(frame, mode):
    return subprocess.check_output(
        ["tesseract", str(frame), "stdout", "-l", "eng", "--psm", mode],
        text=True, stderr=subprocess.DEVNULL, timeout=15)


def screen(monitor, folder, label, expected, timeout, reject=()):
    """Wait until OCR of the guest display contains every expected term.

    Any FAILURES text, or an application's own error text in reject, fails at once.
    """
    deadline = time.monotonic() + timeout
    frame = folder / f"{label}.png"
    wanted = [normalize(term) for term in expected]
    while True:
        selector.request(monitor, "screendump", filename=str(frame.resolve()), format="png")
        text = read_text(frame, "6")
        if not all(term in normalize(text) for term in wanted):
            # Reading in lines can skip a whole row of a dialog. Look for scattered words too.
            text += "\n" + read_text(frame, "11")
        frame.with_suffix(".txt").write_text(text)
        seen = normalize(text)
        if failed := [term for term in (*FAILURES, *reject) if normalize(term) in seen]:
            raise RuntimeError(f"{failed[0]}, see {frame}")
        if all(term in seen for term in wanted):
            print(f"Passed {label}", flush=True)
            return
        if time.monotonic() >= deadline:
            raise TimeoutError(f"did not see {expected} in {frame}")
        time.sleep(1)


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


def overlay_disk(folder, label, inputs, *, journal=True):
    """Build an ext4 overlay adding root-owned, world-readable input files, without mounting.

    inputs maps absolute guest paths outside the live home to file contents.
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
    disk = folder / "overlay.img"
    # Long runs read back flushed checkpoints while mounted. Without a journal,
    # debugfs can see them without waiting for a later journal checkpoint.
    options = [] if journal else ["-O", "^has_journal"]
    subprocess.run(["unshare", "--map-root-user", "--", "mke2fs", "-q", "-t", "ext4", *options, "-L",
                    label, "-d", tree, disk, "64M"], check=True)
    shutil.rmtree(tree)
    return disk


def overlay_path(guest):
    """Return one literal absolute path for debugfs's command parser."""
    if (not re.fullmatch(r"(/[a-zA-Z0-9_.-]+)+", str(guest))
            or any(part in (".", "..") for part in str(guest).split("/"))):
        raise ValueError(f"invalid overlay path {guest}")
    return f"/{UPPER}{guest}"


def present(disk, guest):
    """Check for a previous output. debugfs can exit zero even on a broken disk."""
    path = overlay_path(guest)
    result = subprocess.run(["debugfs", "-R", f"stat {path}", str(disk)],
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
    path = overlay_path(guest)
    target = folder / Path(guest).name
    deadline = time.monotonic() + timeout
    while True:
        target.unlink(missing_ok=True)
        subprocess.run(["debugfs", "-R", f"dump {path} {target.name}", str(disk.resolve())],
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


class FirmwareStall(Exception):
    """The guest firmware stopped before it loaded anything from the ISO."""


def guest(command, folder, label, timeout, qmp, drive):
    with (folder / "serial.log").open("wb", buffering=0) as log, \
            (folder / "qemu.log").open("wb") as errors, \
            subprocess.Popen(command, cwd=folder, stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=errors) as proc:
        try:
            try:
                boot.observe(proc, log, timeout, f" {CHANGES}={label}".encode(),
                             menu_timeout=timeout // 4)
            except TimeoutError:
                if b"BdsDxe: loading" not in (folder / "serial.log").read_bytes():
                    raise FirmwareStall() from None
                raise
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


def run(ticket, label, inputs, workflow, report=None, *, journal=True, devices=None):
    """Boot the ISO from ISO and ISO_SHA256 with the inputs and run workflow.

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
    disk = overlay_disk(folder, label, inputs, journal=journal)
    qmp = folder / "qmp.sock"
    command = boot.qemu_command(iso, rom, nvram, accel) + [
        "-drive", f"if=virtio,format=raw,file={disk}",
        "-qmp", f"unix:{qmp},server=on,wait=off",
    ] + (devices(folder) if devices else [])
    (folder / "command.txt").write_text(shlex.join(command) + "\n")
    result = {"iso_sha256": checksum, "accel": accel, "command": command, "status": "failed",
              "firmware": {str(p): boot.digest(p) for p in (rom, template)}, **(report or {})}
    timeout = 120 if accel == "kvm" else 540
    started = time.monotonic()
    try:
        for attempt in range(3):
            shutil.copyfile(template, nvram)
            try:
                guest(command, folder, label, timeout, qmp,
                      lambda monitor: result.update(
                          workflow(monitor, folder, disk, 600 if accel == "tcg" else 180)))
                break
            except FirmwareStall:
                # OVMF sometimes stops under KVM before reading the ISO. Keep the log.
                (folder / "serial.log").rename(folder / f"serial-stall{attempt + 1}.log")
                result["firmware_stalls"] = attempt + 1
                print(f"Firmware stalled before loading the ISO, attempt {attempt + 1}", flush=True)
        else:
            raise RuntimeError("firmware never loaded the ISO in three attempts")
        result["status"] = "passed"
    except Exception as error:
        result["error"] = str(error)
        raise
    finally:
        result["elapsed_seconds"] = round(time.monotonic() - started, 2)
        (folder / "report.json").write_text(json.dumps(result, indent=2) + "\n")
    return folder

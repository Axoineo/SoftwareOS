# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""A02: open, filter, save and reopen the P01 capture in Wireshark as the live user.

The ISO stays read-only. Archiso's overlay disk adds only the root-owned, read-only
fixture. The guest has no network device. Every action goes through the virtual keyboard
from the selector, and the saved file is read back from the overlay disk afterwards.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time

import boot
import selector

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/fixtures"))
from capture import EPOCH, capture  # noqa: E402
from generate import DIGESTS  # noqa: E402

LABEL = "SOSA02"
FIXTURE = "/srv/softwareos-a02/traffic.pcap"
SAVED = "/home/live/a02-saved.pcapng"
UPPER = "persistent_/x86_64/upperdir"
FILTER = "udp.dstport == 49153"

# US layout. Each character is one key, optionally with shift.
QCODES = {" ": "spc", "/": "slash", ".": "dot", "-": "minus", "_": ("shift", "minus"),
          "&": ("shift", "7"),
          "=": "equal", '"': ("shift", "apostrophe"), "\n": "ret"}


def chord(char):
    if char.isascii() and (char.islower() or char.isdigit()):
        return [char]
    if char.isascii() and char.isupper():
        return ["shift", char.lower()]
    code = QCODES[char]
    return list(code) if isinstance(code, tuple) else [code]


def press(proc, *names):
    """Hold every key in names together, for shortcuts like ctrl-o."""
    selector.request(proc, "send-key", keys=[{"type": "qcode", "data": n} for n in names],
                     **{"hold-time": 80})
    time.sleep(0.25)


def type_text(proc, text):
    for char in text:
        press(proc, *chord(char))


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
        self.stdout = self.sock.makefile("rb")
        self.stdin = self.sock.makefile("wb", buffering=0)

    def close(self):
        self.stdout.close()
        self.stdin.close()
        self.sock.close()


def overlay_disk(folder):
    """An ext4 overlay that adds one root-owned, world-readable copy of the fixture."""
    data = capture()
    upper = folder / "disk" / UPPER
    fixture = upper / FIXTURE.lstrip("/")
    fixture.parent.mkdir(parents=True)
    (folder / "disk" / UPPER).parent.joinpath("workdir").mkdir()
    fixture.write_bytes(data)
    fixture.chmod(0o644)
    fixture.parent.chmod(0o755)
    disk = folder / "overlay.img"
    subprocess.run(["unshare", "--map-root-user", "--", "mke2fs", "-q", "-t", "ext4", "-L",
                    LABEL, "-d", folder / "disk", disk, "64M"], check=True)
    shutil.rmtree(folder / "disk")
    return disk


def blocks(data):
    """Yield (type, body) for each little-endian pcapng block."""
    offset = 0
    while offset < len(data):
        kind, length = struct.unpack_from("<II", data, offset)
        if length < 12 or length % 4 or offset + length > len(data):
            raise ValueError("truncated pcapng block")
        if struct.unpack_from("<I", data, offset + length - 4)[0] != length:
            raise ValueError("pcapng block lengths differ")
        yield kind, data[offset + 8:offset + length - 4]
        offset += length


def resolution(options):
    """Return ticks per second from an interface's if_tsresol option."""
    offset = 0
    while offset + 4 <= len(options):
        code, size = struct.unpack_from("<HH", options, offset)
        if code == 0:
            break
        if code == 9 and size == 1:
            value = options[offset + 4]
            return 2 ** (value & 0x7F) if value & 0x80 else 10 ** value
        offset += 4 + size + (-size % 4)
    return 10 ** 6


def frames(data):
    """Return (microseconds since EPOCH, bytes) for every packet in a saved pcapng file."""
    if data[:4] != b"\x0a\x0d\x0d\x0a" or data[8:12] != b"\x4d\x3c\x2b\x1a":
        raise ValueError("expected a little-endian pcapng file")
    rates, packets = [], []
    for kind, body in blocks(data):
        if kind == 1:
            if struct.unpack_from("<H", body)[0] != 1:
                raise ValueError("expected an Ethernet interface")
            rates.append(resolution(body[8:]))
        elif kind == 6:
            iface, high, low, captured, original = struct.unpack_from("<IIIII", body)
            if captured != original or 20 + captured + (-captured % 4) > len(body):
                raise ValueError("saved packet was truncated")
            if iface >= len(rates):
                raise ValueError("unknown packet interface")
            ticks = (high << 32) | low
            micros, remainder = divmod(ticks * 10 ** 6, rates[iface])
            if remainder:
                raise ValueError("saved timestamp differs from the microsecond fixture")
            packets.append((micros - EPOCH * 10 ** 6, body[20:20 + captured]))
        elif kind in (2, 3):
            raise ValueError("unexpected obsolete or simple packet block")
    return packets


def expected_frames():
    data, offset, packets = capture(), 24, []
    while offset < len(data):
        seconds, micros, captured, _ = struct.unpack_from("<IIII", data, offset)
        packets.append(((seconds - EPOCH) * 10 ** 6 + micros, data[offset + 16:offset + 16 + captured]))
        offset += 16 + captured
    return packets


def saved_file(disk, folder, timeout):
    """Read the saved capture from the overlay. Writeback can lag, so retry until valid."""
    target = folder / Path(SAVED).name
    deadline = time.monotonic() + timeout
    while True:
        target.unlink(missing_ok=True)
        subprocess.run(["debugfs", "-R", f"dump /{UPPER}{SAVED} {target}", str(disk)],
                       check=True, capture_output=True)
        try:
            data = target.read_bytes()
            if frames(data) == expected_frames():
                return data
            problem = "saved frames differ from the fixture"
        except (OSError, ValueError, struct.error, IndexError) as error:
            problem = str(error) or type(error).__name__
        if time.monotonic() >= deadline:
            raise RuntimeError(f"saved capture not verified: {problem}")
        time.sleep(3)


def listed_number(folder, label):
    text = (folder / f"{label}.txt").read_text().lower()
    numbers = re.findall(r"^[ \t]*>?[ \t]*([1-9][0-9]*)[ \t]+wireshark\b", text, re.M)
    if len(numbers) != 1:
        raise RuntimeError("expected one numbered Wireshark entry")
    return numbers[0]


def exercise(monitor, folder, graphics_timeout):
    screen = selector.screen
    if "QMP" not in selector.response(monitor):
        raise RuntimeError("invalid QMP greeting")
    selector.request(monitor, "qmp_capabilities")
    screen(monitor, folder, "ready", ["ready", "uid 1000", "wireshark", "enter starts a session"], 360)
    type_text(monitor, listed_number(folder, "ready") + "\n")
    screen(monitor, folder, "selected", ["selected wireshark", "enter to start"], 15)
    press(monitor, "ret")
    screen(monitor, folder, "started", ["wireshark"], graphics_timeout)
    # Wireshark shows its welcome page once the Qt main window is ready.
    screen(monitor, folder, "welcome", ["welcome to wireshark"], graphics_timeout)

    steps = [
        ("open", ["ctrl", "o"], FIXTURE, ["packets: 3", "displayed: 3"]),
        ("filtered", ["ctrl", "slash"], FILTER, ["packets: 3", "displayed: 2"]),
        ("payload", ["ctrl", "slash"], f'{FILTER} && udp contains "request 2"', ["displayed: 1"]),
    ]
    for label, shortcut, text, expected in steps:
        press(monitor, *shortcut)
        time.sleep(2)
        if shortcut == ["ctrl", "slash"]:
            press(monitor, "ctrl", "a")
        type_text(monitor, text + "\n")
        screen(monitor, folder, label, expected, 60)
    press(monitor, "ctrl", "slash")
    press(monitor, "ctrl", "a")
    press(monitor, "backspace")
    press(monitor, "ret")
    screen(monitor, folder, "cleared", ["packets: 3", "displayed: 3"], 60)

    press(monitor, "ctrl", "shift", "s")
    time.sleep(3)
    type_text(monitor, SAVED + "\n")
    screen(monitor, folder, "saved", ["a02-saved"], 60)
    press(monitor, "ctrl", "w")
    screen(monitor, folder, "closed", ["welcome to wireshark"], 60)

    press(monitor, "ctrl", "o")
    time.sleep(3)
    type_text(monitor, SAVED + "\n")
    screen(monitor, folder, "reopened", ["a02-saved", "packets: 3", "displayed: 3"], 60)
    press(monitor, "ctrl", "slash")
    time.sleep(1)
    type_text(monitor, FILTER + "\n")
    screen(monitor, folder, "refiltered", ["packets: 3", "displayed: 2"], 60)
    press(monitor, "ctrl", "q")
    screen(monitor, folder, "returned", ["ready", "wireshark closed"], 120)


def run():
    iso = Path(os.environ["ISO"]).resolve()
    checksum = boot.verify_iso(iso, os.environ["ISO_SHA256"])
    rom, template = boot.firmware(os.getenv("OVMF_CODE"), os.getenv("OVMF_VARS"))
    accel = os.getenv("ACCEL", "tcg")
    if "eng" not in subprocess.check_output(["tesseract", "--list-langs"], text=True).splitlines():
        raise RuntimeError("install the Tesseract English model for console checks")
    if hashlib.sha256(capture()).hexdigest() != DIGESTS["traffic.pcap"]:
        raise RuntimeError("generated capture differs from the reviewed P01 digest")
    base = Path("out/a02").resolve()
    base.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="run-", dir=base))
    print(f"Wireshark evidence: {folder}", flush=True)
    nvram = folder / "OVMF_VARS.fd"
    shutil.copyfile(template, nvram)
    disk = overlay_disk(folder)
    qmp = folder / "qmp.sock"
    command = boot.qemu_command(iso, rom, nvram, accel) + [
        "-drive", f"if=virtio,format=raw,file={disk}",
        "-qmp", f"unix:{qmp},server=on,wait=off",
    ]
    (folder / "command.txt").write_text(shlex.join(command) + "\n")
    report = {"iso_sha256": checksum, "accel": accel, "command": command, "status": "failed",
              "firmware": {str(p): boot.digest(p) for p in (rom, template)},
              "fixture_sha256": DIGESTS["traffic.pcap"]}
    timeout = 120 if accel == "kvm" else 540
    start = time.monotonic()
    try:
        with (folder / "serial.log").open("wb", buffering=0) as log, \
                (folder / "qemu.log").open("wb") as errors, \
                subprocess.Popen(command, cwd=folder, stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=errors) as proc:
            try:
                boot.observe(proc, log, timeout, f" cow_label={LABEL}".encode(),
                             menu_timeout=timeout // 4)
                monitor = Monitor(qmp, time.monotonic() + 15)
                try:
                    exercise(monitor, folder, 600 if accel == "tcg" else 180)
                    data = saved_file(disk, folder, 90)
                finally:
                    monitor.close()
                report["saved_sha256"] = boot.digest(folder / Path(SAVED).name)
                report["saved_frames"] = len(frames(data))
                report["status"] = "passed"
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        report["elapsed_seconds"] = round(time.monotonic() - start, 2)
        (folder / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print("Wireshark offline workflow passed: 3 frames load, filter, save and reload")


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        run()
    except (KeyError, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(f"Wireshark VM failed: {error}")

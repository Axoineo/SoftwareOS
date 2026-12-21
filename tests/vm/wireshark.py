# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""A02 example: open, filter, save and reopen the P01 capture in Wireshark as the live user.

Only Wireshark's keyboard steps, screen text and saved-file check are here. The shared
toolkit in apps.py boots the read-only ISO with no network device, adds the root-owned
fixture and reads the saved file back from the overlay disk.
"""
import argparse
import hashlib
from pathlib import Path
import struct
import subprocess
import sys
import time

import apps

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/fixtures"))
from capture import EPOCH, capture  # noqa: E402
from generate import DIGESTS  # noqa: E402

APP_ID, NAME = "wireshark", "Wireshark"
LABEL = "SOSA02"
FIXTURE = "/srv/softwareos-a02/traffic.pcap"
SAVED = "/home/live/a02-saved.pcap"
FILTER = "udp.dstport == 49153"
# Status bar text with no file open, in Wireshark 5.0.
START = ["ready to load or capture", "no packets"]
# Unfiltered, the status bar shows only the count. Frame 2's time and delta columns are
# visible only when no filter hides it.
ALL = ["packets: 3", "0.125000 0.125000"]
# Wireshark error dialogs for files.
REJECT = ("permission to create", "could not be opened", "capture file format")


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


def classic_frames(data):
    """Return (microseconds since EPOCH, bytes) for every packet in a little-endian pcap."""
    magic, major, _, _, _, _, link = struct.unpack_from("<IHHIIII", data)
    rates = {0xA1B2C3D4: 10 ** 6, 0xA1B23C4D: 10 ** 9}
    if magic not in rates or major != 2:
        raise ValueError("expected a little-endian pcap file")
    if link != 1:
        raise ValueError("expected an Ethernet capture")
    offset, packets = 24, []
    while offset < len(data):
        seconds, fraction, captured, original = struct.unpack_from("<IIII", data, offset)
        if captured != original or offset + 16 + captured > len(data):
            raise ValueError("saved packet was truncated")
        micros, remainder = divmod(fraction * 10 ** 6, rates[magic])
        if remainder:
            raise ValueError("saved timestamp differs from the microsecond fixture")
        packets.append(((seconds - EPOCH) * 10 ** 6 + micros, data[offset + 16:offset + 16 + captured]))
        offset += 16 + captured
    return packets


def saved_frames(data):
    """Read either format. Save As keeps the opened file's format by default."""
    return frames(data) if data[:4] == b"\x0a\x0d\x0d\x0a" else classic_frames(data)


def expected_frames():
    data, offset, packets = capture(), 24, []
    while offset < len(data):
        seconds, micros, captured, _ = struct.unpack_from("<IIII", data, offset)
        packets.append(((seconds - EPOCH) * 10 ** 6 + micros, data[offset + 16:offset + 16 + captured]))
        offset += 16 + captured
    return packets


def verify(data):
    try:
        saved = saved_frames(data)
    except struct.error as error:
        raise ValueError(f"malformed pcapng: {error}") from error
    if saved != expected_frames():
        raise ValueError("saved frames differ from the fixture")
    return data


def in_dialog(monitor, folder, label, path):
    """Type a path into a file dialog and check it is all there before confirming."""
    time.sleep(2)
    apps.type_text(monitor, path)
    # OCR reads "/" as "j" in this font. The screenshot keeps the whole path as evidence.
    apps.screen(monitor, folder, label, [Path(path).name], 30, reject=REJECT)
    apps.press(monitor, "ret")


def exercise(monitor, folder, timeout):
    press, screen, type_text = apps.press, apps.screen, apps.type_text
    apps.start(monitor, folder, APP_ID, NAME)
    # The start page. With no file capabilities, Wireshark reports that it cannot capture.
    screen(monitor, folder, "welcome", [*START, "permission to capture"], timeout)

    press(monitor, "ctrl", "o")
    in_dialog(monitor, folder, "open-dialog", FIXTURE)
    screen(monitor, folder, "open", ["traffic.pcap", *ALL], 60, reject=REJECT)
    steps = [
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
    screen(monitor, folder, "cleared", ALL, 60)

    press(monitor, "ctrl", "shift", "s")
    in_dialog(monitor, folder, "save-dialog", SAVED)
    screen(monitor, folder, "saved", ["a02-saved.pcap", *ALL], 60, reject=REJECT)
    press(monitor, "ctrl", "w")
    screen(monitor, folder, "closed", START, 60)

    press(monitor, "ctrl", "o")
    in_dialog(monitor, folder, "reopen-dialog", SAVED)
    screen(monitor, folder, "reopened", ["a02-saved.pcap", *ALL], 60, reject=REJECT)
    press(monitor, "ctrl", "slash")
    time.sleep(1)
    type_text(monitor, FILTER + "\n")
    screen(monitor, folder, "refiltered", ["packets: 3", "displayed: 2"], 60)
    press(monitor, "ctrl", "q")
    apps.returned(monitor, folder, NAME)


def workflow(monitor, folder, disk, timeout):
    exercise(monitor, folder, timeout)
    data = apps.read_back(disk, folder, SAVED, verify, 90)
    return {"saved_sha256": hashlib.sha256(data).hexdigest(), "saved_frames": len(saved_frames(data))}


def run():
    if hashlib.sha256(capture()).hexdigest() != DIGESTS["traffic.pcap"]:
        raise RuntimeError("generated capture differs from the reviewed P01 digest")
    apps.run("a02", LABEL, {FIXTURE: capture()}, workflow,
             {"fixture_sha256": DIGESTS["traffic.pcap"]})
    print("Wireshark offline workflow passed: 3 frames load, filter, save and reload")


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        run()
    except (KeyError, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(f"Wireshark VM failed: {error}")

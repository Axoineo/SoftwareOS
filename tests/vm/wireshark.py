# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""A02 example: open, filter, save and reopen the P01 capture in Wireshark as the live user.

Only Wireshark's keyboard steps, screen text and saved-file check are here. The shared
toolkit in apps.py boots the read-only ISO with no network device, adds the root-owned
fixture and reads the saved file back from the overlay disk.

Run standalone, this boots its own guest. Another runner that already booted a guest with
inputs() on its overlay disk, and holds a QMP connection at the selector, calls
Workflow(disk, folder).run(monitor, timeout) once per repetition. See
docs/handoffs/A02-reuse.md.
"""
import argparse
import hashlib
import re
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
# Each invocation saves to a new file. Names never contain one another, so OCR of one
# run's file name cannot match another run's.
SAVED = apps.LIVE_HOME + "/a02-saved-{:02d}.pcap"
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


def inputs():
    """Files a caller must put on the guest's overlay disk before it boots."""
    data = capture()
    if hashlib.sha256(data).hexdigest() != DIGESTS["traffic.pcap"]:
        raise RuntimeError("generated capture differs from the reviewed P01 digest")
    return {FIXTURE: data}


def handshake(monitor):
    """Accept QEMU's greeting once per connection. Workflow.run expects this done."""
    if "QMP" not in apps.selector.response(monitor):
        raise RuntimeError("invalid QMP greeting")
    apps.selector.request(monitor, "qmp_capabilities")


def select(monitor, folder, ready_timeout):
    """Start Wireshark from the selector on tty1 without repeating the QMP handshake."""
    apps.screen(monitor, folder, "ready",
                ["ready", "uid 1000", NAME.lower(), "enter starts a session"], ready_timeout)
    apps.type_text(monitor, apps.listed_number(folder, "ready", NAME) + "\n")
    apps.screen(monitor, folder, "selected", [f"selected {APP_ID}", "enter to start"], 15)
    apps.press(monitor, "ret")


class StaleOutput(RuntimeError):
    """The output path was used before, so its bytes could not prove a new save."""


class ReturnFailed(RuntimeError):
    """Wireshark did not return to the selector, so the guest cannot be reused."""


def exercise(monitor, folder, timeout, saved, stale=(), ready_timeout=360):
    """Run Wireshark's steps once, from the selector back to the selector.

    saved is the new file to write. stale lists earlier output names: seeing one where
    only the new file should appear fails the run.
    """
    press, screen, type_text = apps.press, apps.screen, apps.type_text
    name = Path(saved).name
    old = (*REJECT, *stale)
    select(monitor, folder, ready_timeout)
    # The start page. With no file capabilities, Wireshark reports that it cannot capture.
    screen(monitor, folder, "welcome", [*START, "permission to capture"], timeout)

    press(monitor, "ctrl", "o")
    in_dialog(monitor, folder, "open-dialog", FIXTURE)
    screen(monitor, folder, "open", ["traffic.pcap", *ALL], 60, reject=old)
    steps = [
        ("filtered", FILTER, ["packets: 3", "displayed: 2"]),
        ("payload", f'{FILTER} && udp contains "request 2"', ["displayed: 1"]),
    ]
    for label, text, expected in steps:
        press(monitor, "ctrl", "slash")
        time.sleep(2)
        press(monitor, "ctrl", "a")
        type_text(monitor, text + "\n")
        screen(monitor, folder, label, expected, 60)
    press(monitor, "ctrl", "slash")
    press(monitor, "ctrl", "a")
    press(monitor, "backspace")
    press(monitor, "ret")
    screen(monitor, folder, "cleared", ALL, 60)

    press(monitor, "ctrl", "shift", "s")
    in_dialog(monitor, folder, "save-dialog", saved)
    screen(monitor, folder, "saved", [name, *ALL], 60, reject=old)
    press(monitor, "ctrl", "w")
    screen(monitor, folder, "closed", START, 60)

    press(monitor, "ctrl", "o")
    in_dialog(monitor, folder, "reopen-dialog", saved)
    screen(monitor, folder, "reopened", [name, *ALL], 60, reject=old)
    press(monitor, "ctrl", "slash")
    time.sleep(1)
    type_text(monitor, FILTER + "\n")
    screen(monitor, folder, "refiltered", ["packets: 3", "displayed: 2"], 60)
    press(monitor, "ctrl", "q")
    try:
        apps.returned(monitor, folder, NAME)
    except (TimeoutError, RuntimeError) as error:
        raise ReturnFailed(f"Wireshark did not return to the selector: {error}") from error


def present(disk, guest):
    """Whether the overlay disk already holds guest, including an overlay whiteout."""
    result = subprocess.run(["debugfs", "-R", f"stat /{apps.UPPER}{guest}", str(disk)],
                            check=True, capture_output=True, text=True)
    return "Inode:" in result.stdout


def similar(a, b):
    a, b = apps.normalize(a), apps.normalize(b)
    return a in b or b in a


class Workflow:
    """Repeat A02 in one booted guest. Each run saves and checks a new file.

    disk is the guest's overlay image, built with inputs(). folder holds the evidence,
    one subfolder per run. A failed run leaves the guest in an unknown state, so the
    workflow then refuses further runs.
    """

    def __init__(self, disk, folder):
        self.disk, self.folder = Path(disk), Path(folder)
        self.saved, self.results, self.failure = [], [], None

    def output(self, saved):
        if saved is None:
            saved = SAVED.format(len(self.results) + 1)
        path = Path(saved)
        if (not path.is_absolute() or ".." in path.parts
                or not path.is_relative_to(apps.LIVE_HOME)
                or not re.fullmatch(r"[a-z0-9][a-z0-9._-]*\.pcap(ng)?", path.name)):
            raise ValueError(f"output must be a lowercase capture file in {apps.LIVE_HOME}")
        if any(similar(path.name, Path(old).name) for old in self.saved):
            raise StaleOutput(f"{saved} reuses an earlier output name")
        if present(self.disk, saved):
            raise StaleOutput(f"{saved} already exists in the guest")
        return saved

    def run(self, monitor, timeout, saved=None, ready_timeout=360):
        """Run A02 once from the selector and return evidence for this run.

        The QMP handshake must be done (see handshake) and the selector on tty1. Raises
        StaleOutput before any keystroke if saved was used or exists, and ReturnFailed
        if Wireshark does not return to the selector.
        """
        if self.failure:
            raise RuntimeError(f"guest unusable after an earlier failure: {self.failure}")
        saved = self.output(saved)
        number = len(self.results) + 1
        folder = self.folder / f"{APP_ID}-{number:02d}"
        folder.mkdir(parents=True)
        stale = [Path(old).name for old in self.saved]
        self.saved.append(saved)
        try:
            exercise(monitor, folder, timeout, saved, stale, ready_timeout)
            data = apps.read_back(self.disk, folder, saved, verify, 90)
        except Exception as error:
            self.failure = str(error) or type(error).__name__
            raise
        result = {"run": number, "saved": saved, "evidence": str(folder),
                  "saved_sha256": hashlib.sha256(data).hexdigest(),
                  "saved_frames": len(saved_frames(data))}
        self.results.append(result)
        return result


def workflow(monitor, folder, disk, timeout):
    handshake(monitor)
    result = Workflow(disk, folder).run(monitor, timeout)
    return {key: result[key] for key in ("saved", "saved_sha256", "saved_frames")}


def run():
    apps.run("a02", LABEL, inputs(), workflow, {"fixture_sha256": DIGESTS["traffic.pcap"]})
    print("Wireshark offline workflow passed: 3 frames load, filter, save and reload")


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        run()
    except (KeyError, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(f"Wireshark VM failed: {error}")

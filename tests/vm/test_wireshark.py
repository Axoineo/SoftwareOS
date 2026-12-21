# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check the A02 runner's saved-capture verification and keyboard input offline."""
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

import apps
import wireshark


def block(kind, body):
    body += bytes(-len(body) % 4)
    length = len(body) + 12
    return struct.pack("<II", kind, length) + body + struct.pack("<I", length)


def pcapng(packets, tsresol=None, link=1):
    options = b""
    if tsresol is not None:
        options = struct.pack("<HHB3x", 9, 1, tsresol) + struct.pack("<HH", 0, 0)
    rate = 10 ** 6 if tsresol is None else 10 ** tsresol
    data = block(0x0A0D0D0A, struct.pack("<IHHq", 0x1A2B3C4D, 1, 0, -1))
    data += block(1, struct.pack("<HHI", link, 0, 262144) + options)
    for micros, frame in packets:
        ticks = (wireshark.EPOCH * 10 ** 6 + micros) * rate // 10 ** 6
        data += block(6, struct.pack("<IIIII", 0, ticks >> 32, ticks & 0xFFFFFFFF,
                                     len(frame), len(frame)) + frame)
    return data


class SavedCaptureTests(unittest.TestCase):
    def test_fixture_frames_and_times(self):
        packets = wireshark.expected_frames()
        self.assertEqual([t for t, _ in packets], [0, 125000, 250000])
        self.assertEqual([len(f) for _, f in packets], [66, 64, 66])
        self.assertIn(b"SoftwareOS P01 request 2", packets[2][1])

    def test_microsecond_and_nanosecond_saves_match(self):
        expected = wireshark.expected_frames()
        for resolution in (None, 6, 9):
            self.assertEqual(wireshark.frames(pcapng(expected, resolution)), expected)

    def test_changed_frames_times_or_counts_differ(self):
        expected = wireshark.expected_frames()
        changed = [(t, f.replace(b"request 2", b"request 3")) for t, f in expected]
        late = [(t + 1, f) for t, f in expected]
        for packets in (changed, late, expected[:2], expected + expected[:1]):
            self.assertNotEqual(wireshark.frames(pcapng(packets)), expected)

    def test_submicrosecond_timestamp_change_fails_verification(self):
        data = bytearray(pcapng(wireshark.expected_frames(), 9))
        ticks = struct.pack("<I", wireshark.EPOCH * 10**9 & 0xffffffff)
        self.assertEqual(data.count(ticks), 1)
        data[data.index(ticks)] += 1
        with self.assertRaises(ValueError):
            wireshark.frames(data)

    def test_packet_length_must_fit_in_the_block(self):
        packets = wireshark.expected_frames()
        data = pcapng(packets)
        # The second frame is exactly 64 bytes with no padding.
        bad = data.replace(struct.pack("<II", 64, 64) + packets[1][1],
                           struct.pack("<II", 65, 65) + packets[1][1])
        self.assertNotEqual(bad, data)
        with self.assertRaises(ValueError):
            wireshark.frames(bad)

    def test_classic_pcap_saves_match(self):
        expected = wireshark.expected_frames()
        self.assertEqual(wireshark.saved_frames(wireshark.capture()), expected)
        # Wireshark writes a larger snapshot length on save. Frames and times still match.
        resaved = bytearray(wireshark.capture())
        resaved[16:20] = (262144).to_bytes(4, "little")
        self.assertEqual(wireshark.saved_frames(bytes(resaved)), expected)
        self.assertEqual(wireshark.saved_frames(pcapng(expected)), expected)

    def test_changed_classic_pcap_fails(self):
        data = wireshark.capture()
        for bad in (data[:-1], data.replace(b"request 2", b"request 3"),
                    data[:20] + (101).to_bytes(4, "little") + data[24:]):
            with self.assertRaises(ValueError):
                wireshark.verify(bad)

    def test_malformed_files_are_rejected(self):
        good = pcapng(wireshark.expected_frames())
        for data in (wireshark.capture(), good[:-1], good[:-4] + b"\0\0\0\0",
                     pcapng(wireshark.expected_frames(), link=101)):
            with self.assertRaises((ValueError, struct.error)):
                wireshark.frames(data)


class WorkflowTests(unittest.TestCase):
    def test_inputs_map_to_keys(self):
        for text in (wireshark.FIXTURE, wireshark.SAVED, wireshark.FILTER,
                     f'{wireshark.FILTER} && udp contains "request 2"'):
            for char in text:
                self.assertTrue(apps.chord(char), char)

    def test_full_workflow_can_type_the_compound_filter(self):
        # Drive every production keystroke. Mock only the monitor, screen and time.
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "ready.txt").write_text("Ready\n  12  Wireshark 5.0\n")
            with (patch.object(apps.selector, "response", return_value={"QMP": {}}),
                  patch.object(apps.selector, "request"),
                  patch.object(apps, "screen"),
                  patch.object(apps, "press") as press,
                  patch.object(apps.time, "sleep"),
                  patch.object(wireshark.time, "sleep")):
                wireshark.exercise(None, folder, 1)
            keys = [call.args[1:] for call in press.call_args_list]
            self.assertEqual(keys[:3], [("1",), ("2",), ("ret",)])
            self.assertEqual(keys.count(("shift", "7")), 2)
            self.assertEqual(keys[-1], ("ctrl", "q"))

    def test_verify_turns_malformed_data_into_a_retry(self):
        with self.assertRaises(ValueError):
            wireshark.verify(b"\x0a\x0d\x0d\x0a" + bytes(4) + b"\x4d\x3c\x2b\x1a" + bytes(2))
        self.assertTrue(wireshark.verify(pcapng(wireshark.expected_frames())))


if __name__ == "__main__":
    unittest.main()

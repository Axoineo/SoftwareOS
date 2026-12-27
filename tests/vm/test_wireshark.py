# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check the A02 runner's saved-capture verification, keyboard input and reuse offline."""
import hashlib
from pathlib import Path
import shutil
import struct
import subprocess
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


def saved_capture():
    return pcapng(wireshark.expected_frames())


class Guest:
    """Stand-in for a booted guest: records keys, screens and read-backs per run."""

    def __init__(self, folder, existing=(), fail_screen=None, saved=None):
        self.folder, self.existing = folder, set(existing)
        self.fail_screen, self.saved = fail_screen, saved
        self.fail_error = TimeoutError
        self.keys, self.screens, self.read = [], [], []

    def screen(self, _monitor, folder, label, expected, _timeout, reject=()):
        self.screens.append((folder.name, label, tuple(expected), tuple(reject)))
        if label == self.fail_screen:
            raise self.fail_error(f"failed at {label}")

    def read_back(self, disk, folder, guest, verify, _timeout):
        self.read.append((Path(disk), folder.name, guest))
        return verify(self.saved(guest) if self.saved else saved_capture())

    def __enter__(self):
        self.patches = [
            patch.object(apps, "screen", side_effect=self.screen),
            patch.object(apps, "press", side_effect=lambda _m, *k: self.keys.append(k)),
            patch.object(apps, "read_back", side_effect=self.read_back),
            patch.object(apps.time, "sleep"),
            patch.object(wireshark.time, "sleep"),
            patch.object(apps, "present", side_effect=lambda _d, g: g in self.existing),
            patch.object(apps.selector, "response", return_value={"QMP": {}}),
            patch.object(apps.selector, "request"),
        ]
        for item in self.patches:
            item.start()
        return self

    def __exit__(self, *_):
        for item in self.patches:
            item.stop()

    def typed(self):
        text = []
        for keys in self.keys:
            chars = [c for c, chord in ((c, apps.chord(c)) for c in map(chr, range(32, 127)))
                     if tuple(chord) == keys]
            text.append(chars[0] if chars else "\x00")
        return "".join(text)


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.disk = self.folder / "overlay.img"

    def test_inputs_map_to_keys(self):
        for text in (wireshark.FIXTURE, wireshark.SAVED.format(1), wireshark.FILTER,
                     f'{wireshark.FILTER} && udp contains "request 2"'):
            for char in text:
                self.assertTrue(apps.chord(char), char)

    def test_full_workflow_can_type_the_compound_filter(self):
        # Drive every production keystroke. Mock only the monitor, screen and time.
        with Guest(self.folder) as guest:
            wireshark.exercise(None, self.folder, 1, wireshark.SAVED.format(1))
        self.assertEqual(guest.keys[:3], [("home",), ("ret",), ("ctrl", "o")])
        self.assertEqual(guest.keys.count(("shift", "7")), 2)
        self.assertEqual(guest.keys[-1], ("ctrl", "q"))

    def test_standalone_workflow_handshakes_once_and_reports_the_save(self):
        with Guest(self.folder) as guest:
            report = wireshark.workflow("qmp", self.folder, self.disk, 1)
            calls = [c.args[1] for c in apps.selector.request.call_args_list]
        self.assertEqual(calls, ["qmp_capabilities"])
        self.assertEqual(report["saved"], "/home/live/a02-saved-01.pcap")
        self.assertEqual(report["saved_frames"], 3)
        self.assertEqual(report["saved_sha256"], hashlib.sha256(saved_capture()).hexdigest())
        self.assertEqual(guest.read, [(self.disk, "wireshark-01", report["saved"])])

    def test_standalone_runs_share_one_handshake_and_report_each_launch(self):
        with Guest(self.folder) as guest:
            report = wireshark.workflow("qmp", self.folder, self.disk, 1, runs=2)
            calls = [c.args[1] for c in apps.selector.request.call_args_list]
        self.assertEqual(calls, ["qmp_capabilities"])
        self.assertEqual([r["saved"] for r in report["runs"]],
                         ["/home/live/a02-saved-01.pcap", "/home/live/a02-saved-02.pcap"])
        self.assertEqual(len(guest.read), 2)

    def test_standalone_passes_the_launch_count_to_one_guest(self):
        with patch.object(apps, "run") as run, \
                patch.object(wireshark, "workflow", return_value={}) as flow:
            wireshark.run(2)
            callback = run.call_args.args[3]
            callback("qmp", self.folder, self.disk, 5)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.args[4]["launches"], 2)
        flow.assert_called_once_with("qmp", self.folder, self.disk, 5, 2)
        for runs in (0, 100):
            with self.assertRaises(ValueError):
                wireshark.run(runs)

    def test_repeated_runs_save_distinct_files_and_check_each(self):
        flow = wireshark.Workflow(self.disk, self.folder)
        with Guest(self.folder) as guest:
            results = [flow.run("qmp", 1) for _ in range(3)]
            self.assertFalse(apps.selector.request.called)
        paths = [r["saved"] for r in results]
        self.assertEqual(len(set(paths)), 3)
        self.assertEqual([r["run"] for r in results], [1, 2, 3])
        self.assertEqual([g for _, _, g in guest.read], paths)
        self.assertEqual({folder for _, folder, _ in guest.read},
                         {"wireshark-01", "wireshark-02", "wireshark-03"})
        # Each run typed its own path into both dialogs and quit once.
        typed = guest.typed()
        for path in paths:
            self.assertEqual(typed.count(path), 2)
        self.assertEqual(guest.keys.count(("ctrl", "q")), 3)
        # Each run waited for the selector itself, then the selector again on return.
        ready = [(f, label) for f, label, *_ in guest.screens if label in ("ready", "returned")]
        self.assertEqual(ready, [(f"wireshark-0{n}", label) for n in (1, 2, 3)
                                 for label in ("ready", "returned")])

    def test_later_runs_reject_earlier_names_on_screen(self):
        flow = wireshark.Workflow(self.disk, self.folder)
        with Guest(self.folder) as guest:
            flow.run("qmp", 1)
            flow.run("qmp", 1)
        rejects = {(f, label): r for f, label, _, r in guest.screens}
        for label in ("open", "saved", "reopened"):
            self.assertNotIn("a02-saved-01.pcap", rejects[("wireshark-01", label)])
            self.assertIn("a02-saved-01.pcap", rejects[("wireshark-02", label)])
            self.assertIn("could not be opened", rejects[("wireshark-02", label)])
        names = [e for f, label, e, _ in guest.screens if label == "saved"]
        self.assertIn("a02-saved-02.pcap", names[1])

    def test_existing_output_is_rejected_before_any_keystroke(self):
        flow = wireshark.Workflow(self.disk, self.folder)
        with Guest(self.folder, existing={"/home/live/a02-saved-01.pcap"}) as guest:
            with self.assertRaises(wireshark.StaleOutput):
                flow.run("qmp", 1)
            self.assertEqual(guest.keys, [])
            # The guest was not touched, so another path still works.
            result = flow.run("qmp", 1, saved="/home/live/fresh.pcapng")
        self.assertEqual(result["saved"], "/home/live/fresh.pcapng")

    def test_reused_or_overlapping_names_are_stale(self):
        flow = wireshark.Workflow(self.disk, self.folder)
        with Guest(self.folder) as guest:
            flow.run("qmp", 1, saved="/home/live/a02-run.pcap")
            for saved in ("/home/live/a02-run.pcap",
                          "/home/live/x-a02-run.pcap", "/home/live/A02-run.pcap".lower()):
                keys = len(guest.keys)
                with self.assertRaises(wireshark.StaleOutput, msg=saved):
                    flow.run("qmp", 1, saved=saved)
                self.assertEqual(len(guest.keys), keys)

    def test_outputs_must_be_new_capture_files_in_the_live_home(self):
        flow = wireshark.Workflow(self.disk, self.folder)
        with Guest(self.folder) as guest:
            for saved in ("a02.pcap", "/srv/softwareos-a02/traffic.pcap", "/tmp/a02.pcap",
                          "/home/live/../root/a02.pcap", "/home/live/A02.pcap",
                          "/home/live/a02.txt", "/home/live/a 02.pcap",
                          "/home/live/old/a02.pcap", "/home/live/./a02.pcap", "/home/live"):
                with self.assertRaises(ValueError, msg=saved):
                    flow.run("qmp", 1, saved=saved)
            self.assertEqual(guest.keys, [])

    def test_wrong_saved_bytes_fail_and_stop_reuse(self):
        flow = wireshark.Workflow(self.disk, self.folder)
        changed = saved_capture().replace(b"request 2", b"request 3")
        with Guest(self.folder, saved=lambda _g: changed) as guest:
            with self.assertRaises(ValueError):
                flow.run("qmp", 1)
            keys = len(guest.keys)
            with self.assertRaises(RuntimeError):
                flow.run("qmp", 1)
            self.assertEqual(len(guest.keys), keys)
        self.assertEqual(flow.results, [])

    def test_failed_return_to_the_selector_stops_reuse(self):
        flow = wireshark.Workflow(self.disk, self.folder)
        with Guest(self.folder) as guest:
            flow.run("qmp", 1)
            guest.fail_screen = "returned"
            with self.assertRaises(wireshark.ReturnFailed):
                flow.run("qmp", 1)
            # The saved file is not trusted when the session did not end cleanly.
            self.assertEqual(len(guest.read), 1)
            keys = len(guest.keys)
            guest.fail_screen = None
            with self.assertRaisesRegex(RuntimeError, "unusable"):
                flow.run("qmp", 1)
            self.assertEqual(len(guest.keys), keys)
        self.assertEqual(len(flow.results), 1)

    def test_selector_failure_text_on_return_is_a_failed_return(self):
        flow = wireshark.Workflow(self.disk, self.folder)
        with Guest(self.folder, fail_screen="returned") as guest:
            guest.fail_error = RuntimeError
            with self.assertRaises(wireshark.ReturnFailed):
                flow.run("qmp", 1)
            self.assertEqual(guest.read, [])

    def test_verify_turns_malformed_data_into_a_retry(self):
        with self.assertRaises(ValueError):
            wireshark.verify(b"\x0a\x0d\x0d\x0a" + bytes(4) + b"\x4d\x3c\x2b\x1a" + bytes(2))
        self.assertTrue(wireshark.verify(saved_capture()))


class OverlayTests(unittest.TestCase):
    def test_the_home_partition_of_an_installed_disk_is_read_as_one(self):
        with patch.object(wireshark.apps, "present", return_value=False) as present:
            wireshark.Workflow("disk.raw?offset=1048576", "out").output(None)
        self.assertEqual(present.call_args.args[0], "disk.raw?offset=1048576")

    @unittest.skipUnless(shutil.which("mke2fs") and shutil.which("debugfs")
                         and shutil.which("unshare"), "needs e2fsprogs and unshare")
    def test_shared_present_refuses_stale_output_on_a_real_overlay(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            try:
                disk = apps.overlay_disk(folder, "SOSTEST", wireshark.inputs())
            except subprocess.CalledProcessError:
                self.skipTest("cannot create a user namespace here")
            saved = wireshark.SAVED.format(1)
            self.assertTrue(apps.present(disk, wireshark.FIXTURE))
            self.assertFalse(apps.present(disk, saved))
            self.assertEqual(wireshark.Workflow(disk, folder).output(None), saved)
            # A file left by an earlier guest run, written as the guest's overlay would.
            (folder / "old.pcap").write_bytes(saved_capture())
            upper = f"/{apps.UPPER}"
            commands = folder / "commands"
            commands.write_text(f"mkdir {upper}/home\nmkdir {upper}/home/live\n"
                                f"write {folder / 'old.pcap'} {upper}{saved}\n")
            subprocess.run(["debugfs", "-w", "-f", commands, disk], check=True,
                           capture_output=True)
            self.assertTrue(apps.present(disk, saved))
            with self.assertRaises(wireshark.StaleOutput):
                wireshark.Workflow(disk, folder).output(None)


if __name__ == "__main__":
    unittest.main()

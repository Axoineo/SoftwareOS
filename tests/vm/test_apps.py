# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check the shared application VM toolkit offline, with no application named."""
import json
from pathlib import Path
import select
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

import apps


class KeyboardTests(unittest.TestCase):
    def test_printable_ascii_maps_to_keys(self):
        for code in range(0x20, 0x7F):
            self.assertTrue(apps.chord(chr(code)), repr(chr(code)))
        self.assertEqual(apps.chord("_"), ["shift", "minus"])
        self.assertEqual(apps.chord("A"), ["shift", "a"])
        self.assertEqual(apps.chord("\n"), ["ret"])
        with self.assertRaises(KeyError):
            apps.chord("é")

    def test_type_text_sends_one_chord_per_character(self):
        with patch.object(apps, "press") as press:
            apps.type_text(None, "a:B\n")
        self.assertEqual([c.args[1:] for c in press.call_args_list],
                         [("a",), ("shift", "semicolon"), ("shift", "b"), ("ret",)])


class SelectorTests(unittest.TestCase):
    def test_menu_number_for_any_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "ready.txt").write_text("Ready\n> 1  Sample Editor 2.0\n  2  Other 1\n")
            self.assertEqual(apps.listed_number(folder, "ready", "Sample Editor"), "1")
            self.assertEqual(apps.listed_number(folder, "ready", "Other"), "2")
            for name in ("Missing", "Sample"):
                if name == "Sample":
                    (folder / "ready.txt").write_text("1 Sample\n2 Sample\n")
                with self.assertRaises(RuntimeError):
                    apps.listed_number(folder, "ready", name)

    def test_start_selects_by_screen_number_and_confirms(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "ready.txt").write_text("Ready\n  3  Sample Editor\n")
            with (patch.object(apps.selector, "response", return_value={"QMP": {}}),
                  patch.object(apps.selector, "request"),
                  patch.object(apps, "screen") as screen,
                  patch.object(apps, "press") as press):
                apps.start(None, folder, "sample-editor", "Sample Editor")
            self.assertEqual([c.args[1:] for c in press.call_args_list],
                             [("3",), ("ret",), ("ret",)])
            self.assertIn("selected sample-editor", screen.call_args_list[1].args[3])

    def test_reuse_connection_for_another_selection(self):
        with (patch.object(apps.selector, "response", return_value={"QMP": {}}) as greeting,
              patch.object(apps.selector, "request") as request,
              patch.object(apps, "listed_number", side_effect=["1", "12"]),
              patch.object(apps, "type_text") as keys,
              patch.object(apps, "screen") as screen,
              patch.object(apps, "press")):
            apps.handshake(None)
            apps.select(None, Path("one"), "editor", "Editor")
            apps.select(None, Path("two"), "viewer", "Viewer", ready_timeout=30)
        greeting.assert_called_once()
        request.assert_called_once_with(None, "qmp_capabilities")
        self.assertEqual([c.args[1] for c in keys.call_args_list], ["1\n", "12\n"])
        self.assertEqual(screen.call_args_list[2].args[-1], 30)
        self.assertIn("selected viewer", screen.call_args_list[3].args[3])

    def test_start_rejects_a_wrong_greeting(self):
        with patch.object(apps.selector, "response", return_value={}):
            with self.assertRaisesRegex(RuntimeError, "QMP"):
                apps.start(None, Path("."), "x", "X")


class MonitorTests(unittest.TestCase):
    def test_a_reply_that_arrives_with_an_event_is_not_lost(self):
        with tempfile.TemporaryDirectory() as tmp, socket.socket(socket.AF_UNIX) as server:
            server.bind(tmp + "/qmp")
            server.listen()
            monitor = apps.Monitor(tmp + "/qmp", time.monotonic() + 5)
            guest = server.accept()[0]
            self.addCleanup(guest.close)
            self.addCleanup(monitor.close)
            guest.sendall(b'{"event": "RESET"}\n{"return": {}}\n')  # One packet
            wait = select.select
            with patch.object(select, "select", lambda r, w, x, _: wait(r, w, x, 0.5)):
                self.assertEqual(apps.selector.request(monitor, "stop"), {})


class ScreenTests(unittest.TestCase):
    def check(self, ocr, expected):
        with tempfile.TemporaryDirectory() as tmp:
            with (patch.object(apps.selector, "request"),
                  patch.object(apps.subprocess, "check_output", return_value=ocr),
                  patch.object(apps.time, "sleep")):
                apps.screen(None, Path(tmp), "label", expected, 0)

    def test_screenshot_and_ocr_use_the_same_launch_subdirectory(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp, "launch-02")
            folder.mkdir()
            with (patch.object(apps.selector, "request") as qmp,
                  patch.object(apps.subprocess, "check_output", return_value="ready") as ocr):
                apps.screen(None, folder, "menu", ["ready"], 0)
            image = str((folder / "menu.png").resolve())
            self.assertEqual(qmp.call_args.kwargs["filename"], image)
            self.assertEqual(ocr.call_args.args[0][1], image)
            self.assertEqual((folder / "menu.txt").read_text(), "ready")

    def test_a_row_skipped_by_the_first_reading_is_read_again(self):
        readings = {"6": "Blender File View\nscene.blend\n", "11": "Cancel\n\nSave As\n"}
        with tempfile.TemporaryDirectory() as tmp:
            def look(expected, reject=()):
                with (patch.object(apps.selector, "request"),
                      patch.object(apps.subprocess, "check_output",
                                   side_effect=lambda args, **_: readings[args[-1]]) as ocr):
                    apps.screen(None, Path(tmp), "dialog", expected, 0, reject)
                return ocr.call_count

            self.assertEqual(look(["blender file view", "scene.blend"]), 1)
            self.assertEqual(look(["blender file view", "scene.blend", "cancel"]), 2)
            saved = Path(tmp, "dialog.txt").read_text()
            self.assertEqual(saved, "\n".join(readings.values()))
            with self.assertRaises(TimeoutError):
                look(["cancel", "overwrite"])
            with self.assertRaisesRegex(RuntimeError, "save as"):
                look(["cancel"], reject=("save as",))

    def test_known_ocr_confusions_still_match(self):
        self.check("2 Uireshark 5.0\nInstalled - Enter starts a session", ["wireshark", "enter starts"])
        self.check("Jireshark closed", ["wireshark closed"])
        self.assertEqual(apps.normalize("  Wide\n  WINDOW "), "uide uindou")

    def test_other_differences_and_failures_do_not_match(self):
        with self.assertRaises(TimeoutError):
            self.check("2 Wireshork", ["wireshark"])
        for text in ("Not ready - selection disabled", "Sample session failed - x"):
            with self.assertRaisesRegex(RuntimeError, "see"):
                self.check(f"Ready wireshark {text}", ["wireshark"])

    def test_menu_number_survives_the_same_confusion(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "ready.txt").write_text("1 Blender\n2 Uireshark 5.0.0-1\n")
            self.assertEqual(apps.listed_number(Path(tmp), "ready", "Wireshark"), "2")

    def test_menu_number_may_be_read_twice_but_not_differently(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "ready.txt").write_text("1 Blender 5.3\n2 Wireshark\n\n1 Blender\n\n5.3\n")
            self.assertEqual(apps.listed_number(Path(tmp), "ready", "Blender"), "1")
            Path(tmp, "ready.txt").write_text("1 Blender 5.3\n\n7 Blender\n")
            with self.assertRaisesRegex(RuntimeError, "one numbered"):
                apps.listed_number(Path(tmp), "ready", "Blender")


class DiskTests(unittest.TestCase):
    def test_only_explicit_long_running_overlays_disable_journaling(self):
        for journal in (True, False):
            with (self.subTest(journal=journal), tempfile.TemporaryDirectory() as tmp,
                  patch.object(subprocess, "run") as run):
                options = {} if journal else {"journal": False}
                apps.overlay_disk(Path(tmp), "SOSTEST", {}, **options)
                args = run.call_args.args[0]
                self.assertEqual("^has_journal" in args, not journal)
                self.assertIn("ext4", args)

    def test_overlay_queries_require_literal_paths(self):
        for name in ("relative", "/a/../b", "/a/.", "/a b", "/a\nb", "//a"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                apps.present(None, name)

    def test_unreadable_overlay_is_not_a_missing_output(self):
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess(
                [], 0, stdout="", stderr="bad superblock")):
            with self.assertRaisesRegex(RuntimeError, "cannot check"):
                apps.present(Path("broken"), "/home/live/new")

    def test_inputs_must_be_absolute_and_outside_the_live_home(self):
        for guest in ("relative/file", "/srv/../etc/shadow", "/home/live/input"):
            with tempfile.TemporaryDirectory() as tmp:
                with self.assertRaises(ValueError):
                    apps.overlay_disk(Path(tmp), "SOSTEST", {guest: b"x"})
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                apps.overlay_disk(Path(tmp), "bad label", {})

    @unittest.skipUnless(shutil.which("mke2fs") and shutil.which("debugfs")
                         and shutil.which("unshare"), "needs e2fsprogs and unshare")
    def test_inputs_are_root_owned_read_only_and_read_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            try:
                disk = apps.overlay_disk(folder, "SOSTEST", {"/srv/test/input.bin": b"fixture"})
            except subprocess.CalledProcessError:
                self.skipTest("cannot create a user namespace here")
            self.assertTrue(apps.present(disk, "/srv/test/input.bin"))
            self.assertFalse(apps.present(disk, "/home/live/missing.bin"))
            listing = subprocess.run(
                ["debugfs", "-R", f"stat /{apps.UPPER}/srv/test/input.bin", str(disk)],
                capture_output=True, text=True, check=True).stdout
            self.assertIn("Mode:  0644", listing)
            self.assertRegex(listing, r"User:\s+0\s+Group:\s+0")
            data = apps.read_back(disk, folder, "/srv/test/input.bin", lambda d: d, 1)
            self.assertEqual(data, b"fixture")

            def never(_):
                raise ValueError("not yet")
            with patch.object(apps.time, "sleep"):
                with self.assertRaisesRegex(RuntimeError, "not verified: not yet"):
                    apps.read_back(disk, folder, "/srv/test/input.bin", never, 0)


class StallTests(unittest.TestCase):
    def run_with(self, outcomes):
        """Run the toolkit with a fake guest that raises or calls each outcome in turn."""
        calls = iter(outcomes)

        def fake_guest(command, folder, label, timeout, qmp, drive):
            (folder / "serial.log").write_bytes(b"log")
            outcome = next(calls)
            if outcome:
                raise outcome
            drive(None)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "vars.fd").write_bytes(b"vars")
            with (patch.dict(apps.os.environ, {"ISO": str(root / "a.iso"), "ISO_SHA256": "0" * 64}),
                  patch.object(apps.boot, "verify_iso", return_value="0" * 64),
                  patch.object(apps.boot, "firmware", return_value=(root / "code.fd", root / "vars.fd")),
                  patch.object(apps.boot, "digest", return_value="d"),
                  patch.object(apps.subprocess, "check_output", return_value="eng\n"),
                  patch.object(apps, "overlay_disk", return_value=root / "disk.img"),
                  patch.object(apps, "guest", side_effect=fake_guest),
                  patch.object(apps, "Path", side_effect=lambda *a: Path(tmp, *a) if a[:1] == ("out",) else Path(*a))):
                try:
                    folder = apps.run("test", "SOSTEST", {}, lambda *a: {"checked": True})
                except RuntimeError as error:
                    return error, sorted(p.name for p in (root / "out/test").glob("run-*/*"))
                return json.loads((folder / "report.json").read_text()), sorted(p.name for p in folder.iterdir())

    def test_two_firmware_stalls_then_a_pass(self):
        report, files = self.run_with([apps.FirmwareStall(), apps.FirmwareStall(), None])
        self.assertEqual((report["status"], report["firmware_stalls"], report["checked"]), ("passed", 2, True))
        self.assertIn("serial-stall2.log", files)

    def test_three_stalls_fail_and_other_timeouts_are_not_retried(self):
        error, files = self.run_with([apps.FirmwareStall()] * 3)
        self.assertIn("three attempts", str(error))
        self.assertIn("serial-stall3.log", files)
        with self.assertRaises(TimeoutError):
            self.run_with([TimeoutError("no login")])


if __name__ == "__main__":
    unittest.main()

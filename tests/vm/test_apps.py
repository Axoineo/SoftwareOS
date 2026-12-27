# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check the shared application VM toolkit offline, with no application named."""
import base64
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
    def pressed(self, names, wanted):
        """Drive a menu that shows these names and return the keys until it starts one."""
        place, keys = 0, []

        def press(_, key):
            nonlocal place
            keys.append(key)
            place = {"home": 0, "down": min(place + 1, len(names) - 1)}.get(key, place)

        def reading(args, **_):
            return f"{' '.join(names)}\nDetails\n{names[place]} is ready to start."

        with (tempfile.TemporaryDirectory() as tmp, patch.object(apps.selector, "request"),
              patch.object(apps, "press", side_effect=press),
              patch.object(apps.subprocess, "check_output", side_effect=reading),
              patch.object(apps.time, "monotonic", side_effect=range(1000)),
              patch.object(apps.time, "sleep")):
            apps.select(None, Path(tmp), wanted)
        return keys

    def test_any_entry_is_highlighted_before_enter(self):
        names = ["Sample", "Sample Editor", "Uireshark"]
        self.assertEqual(self.pressed(names, "Sample Editor"), ["home", "down", "ret"])
        self.assertEqual(self.pressed(names, "Wireshark"), ["home", "down", "down", "ret"])
        self.assertEqual(self.pressed(["Player"], "Player"), ["home", "ret"])

    def test_an_entry_that_is_never_highlighted_starts_nothing(self):
        # The name is on the screen, but below the list the selector names another entry.
        with self.assertRaisesRegex(RuntimeError, "never highlighted Editor"):
            self.pressed(["Editor-like Viewer", "Editor Two"], "Editor")

    def test_reuse_connection_for_another_selection(self):
        with (patch.object(apps.selector, "response", return_value={"QMP": {}}) as greeting,
              patch.object(apps.selector, "request") as request,
              patch.object(apps, "screen") as screen,
              patch.object(apps, "press") as press):
            apps.start(None, Path("one"), "Editor")
            apps.select(None, Path("two"), "Viewer", ready_timeout=30)
        greeting.assert_called_once()
        request.assert_called_once_with(None, "qmp_capabilities")
        self.assertEqual([c.args[1] for c in press.call_args_list], ["home", "ret"] * 2)
        self.assertEqual(screen.call_args_list[2].args[-1], 30)
        self.assertEqual(screen.call_args_list[3].args[3], ["Viewer is ready to start"])

    def test_start_rejects_a_wrong_greeting(self):
        with patch.object(apps.selector, "response", return_value={}):
            with self.assertRaisesRegex(RuntimeError, "QMP"):
                apps.start(None, Path("."), "X")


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
        self.check("Uireshark 5.0\nUireshark is ready to start.", ["wireshark is ready"])
        self.check("Jireshark closed", ["wireshark closed"])
        self.check("Tupe your passuord", ["type your password"])
        self.assertEqual(apps.normalize("  Wide\n  WINDOW "), "uide uindou")

    def test_a_crash_is_a_failure_unless_the_step_expects_it(self):
        text = "Blender is ready to start. Blender crashed (signal 9). Last message: x"
        self.check(text, ["blender crashed (signal 9)"])
        with self.assertRaisesRegex(RuntimeError, "crashed"):
            self.check(text, ["blender is ready"])

    def test_other_differences_and_failures_do_not_match(self):
        with self.assertRaises(TimeoutError):
            self.check("2 Wireshork", ["wireshark"])
        for text in ("Not ready - selection disabled", "Sample session failed - x"):
            with self.assertRaisesRegex(RuntimeError, "see"):
                self.check(f"Ready wireshark {text}", ["wireshark"])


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

    def test_an_installed_disk_keeps_the_files_in_its_home_partition(self):
        self.assertEqual(apps.place("disk.raw?offset=512", "/home/live/a.bin"),
                         ("disk.raw?offset=512", "/live/a.bin"))
        self.assertEqual(apps.place(Path("/x/overlay.img"), "/home/live/a.bin"),
                         ("/x/overlay.img", f"/{apps.UPPER}/home/live/a.bin"))
        for name in ("/srv/a.bin", "/home/../a.bin"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                apps.place("disk.raw?offset=512", name)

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

    def test_a_guest_without_a_disk_gets_its_inputs_from_the_firmware(self):
        _, value = apps.firmware_files({"/srv/test/input.bin": b"\0fixture"})
        lines = base64.b64decode(value.partition("tmpfiles.extra=")[2]).decode().splitlines()
        self.assertEqual(len(lines), 1)
        action, path, mode, user, group, _, data = lines[0].split()
        # systemd-tmpfiles writes the file, also over one of the image, and decodes its data.
        self.assertEqual((action, path, mode, user, group),
                         ("f+~", "/srv/test/input.bin", "0644", "root", "root"))
        self.assertEqual(base64.b64decode(data), b"\0fixture")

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


class RunTests(unittest.TestCase):
    def run_with(self, outcome):
        """Run the toolkit with a guest that only does its steps, or fails before them."""
        def guest(_command, folder, _label, _timeout, _qmp, drive):
            (folder / "serial.log").write_bytes(b"log")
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
                  patch.object(apps, "guest", side_effect=guest),
                  patch.object(apps, "Path", side_effect=lambda *a: Path(tmp, *a) if a[:1] == ("out",) else Path(*a))):
                try:
                    apps.run("test", "SOSTEST", {}, lambda *a: {"checked": True})
                except TimeoutError:
                    pass
            report, = (root / "out/test").glob("run-*/report.json")
            return json.loads(report.read_text())

    def test_the_report_has_the_evidence_or_the_error(self):
        report = self.run_with(None)
        self.assertEqual((report["status"], report["checked"]), ("passed", True))
        report = self.run_with(TimeoutError("no login"))
        self.assertEqual((report["status"], report["error"]), ("failed", "no login"))


if __name__ == "__main__":
    unittest.main()

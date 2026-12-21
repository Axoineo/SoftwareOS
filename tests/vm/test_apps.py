# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check the shared application VM toolkit offline, with no application named."""
from pathlib import Path
import shutil
import subprocess
import tempfile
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
                  patch.object(apps.selector, "screen") as screen,
                  patch.object(apps, "press") as press):
                apps.start(None, folder, "sample-editor", "Sample Editor")
            self.assertEqual([c.args[1:] for c in press.call_args_list],
                             [("3",), ("ret",), ("ret",)])
            self.assertIn("selected sample-editor", screen.call_args_list[1].args[3])

    def test_start_rejects_a_wrong_greeting(self):
        with patch.object(apps.selector, "response", return_value={}):
            with self.assertRaisesRegex(RuntimeError, "QMP"):
                apps.start(None, Path("."), "x", "X")


class DiskTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()

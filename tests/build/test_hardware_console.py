# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise the fixed live actions without touching hardware or any real profile."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import hardware
import hardware_console as console


class ConsoleTests(unittest.TestCase):
    def test_quick_report_uses_renderer_without_listening(self):
        tools = Mock()
        self.assertIs(console.collect(tools, False), tools.collect.return_value)
        tools.open_monitor.assert_not_called()
        tools.collect.assert_called_once_with(watch_s=0, monitor=None, monitor_reason=None,
                                              probe=tools.renderer)

    def test_display_watch_is_bounded_and_closes_even_on_failure(self):
        tools = Mock()
        monitor = Mock()
        tools.open_monitor.return_value = (monitor, None)
        tools.collect.side_effect = OSError("unavailable")
        with self.assertRaises(OSError):
            console.collect(tools, True)
        tools.collect.assert_called_once_with(watch_s=60, monitor=monitor, monitor_reason=None,
                                              probe=tools.renderer)
        monitor.close.assert_called_once_with()

    def test_invalid_requests_do_not_import_or_run_probes(self):
        for user, args in ((0, ["report"]), (1000, ["--renderer"]), (1000, ["watch", "3600"])):
            with patch.object(sys, "argv", ["console.py", *args]), \
                    patch.object(os, "getuid", return_value=user), \
                    patch.object(os, "geteuid", return_value=user), \
                    patch.object(console, "collect") as collect, self.assertRaises(SystemExit):
                console.main()
            collect.assert_not_called()

    def test_private_replacement_separates_actions_and_never_follows_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            path = base / "runtime"
            path.mkdir(mode=0o700)
            other = base / "project"
            other.write_text("unchanged")
            quick = path / "softwareos-hardware.json"
            quick.symlink_to(other)
            console.save({"id": 1}, path, False)
            console.save({"id": 2}, path, True)
            console.save({"id": 3}, path, False)
            self.assertEqual(other.read_text(), "unchanged")
            self.assertEqual(json.loads(quick.read_text()), {"id": 3})
            self.assertEqual(json.loads((path / "softwareos-display.json").read_text()), {"id": 2})
            self.assertEqual(len(list(path.iterdir())), 2)
            for file in path.iterdir():
                self.assertEqual(file.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(ValueError):
                console.save({"broken": float("inf")}, path, False)
            self.assertEqual(len(list(path.iterdir())), 2)
            self.assertEqual(json.loads(quick.read_text()), {"id": 3})

    def test_refuse_shared_foreign_or_linked_runtime_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "runtime"
            path.mkdir(mode=0o700)
            link = Path(tmp) / "link"
            link.symlink_to(path)
            with self.assertRaises(PermissionError):
                console.save({}, link, False)
            with patch.object(os, "getuid", return_value=os.getuid() + 1), self.assertRaises(PermissionError):
                console.save({}, path, False)
            path.chmod(0o755)
            with self.assertRaises(PermissionError):
                console.save({}, path, False)
            self.assertFalse(list(path.iterdir()))

    def test_native_graphics_firmware_and_index_are_pinned(self):
        lock = json.loads((ROOT / "locks/arch-x86_64.json").read_text())
        packages = {p["name"]: p for p in lock["packages"] if p["live"]}
        required = {"linux-firmware-" + name for name in ("amdgpu", "intel", "nvidia", "radeon")}
        self.assertTrue(required.issubset(lock["roots"]))
        required.add("linux-firmware-whence")
        self.assertEqual(len({packages[name]["version"] for name in required}), 1)
        for name in required:
            self.assertIn("LicenseRef-WHENCE", packages[name]["licenses"])

    def test_every_native_gpu_has_a_vulkan_driver_of_the_locked_mesa(self):
        """On NVIDIA cards from 2018 on, Mesa's OpenGL also needs one."""
        lock = json.loads((ROOT / "locks/arch-x86_64.json").read_text())
        packages = {p["name"]: p for p in lock["packages"] if p["live"]}
        native = [name for name, support in hardware.DRIVER_SUPPORT.items() if support == "native"]
        for driver in native:
            with self.subTest(driver=driver):
                name = "vulkan-" + hardware.VULKAN_DRIVERS[driver][0]
                self.assertIn(name, lock["roots"])
                self.assertEqual(packages[name]["version"], packages["mesa"]["version"])

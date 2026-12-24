# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check the private QEMU monitor protocol and selector failure handling offline."""
from io import BytesIO
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import selector


class SelectorTests(unittest.TestCase):
    def test_usb_uses_a_verified_copy_with_a_capacity_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            image = folder / "trusted.iso"
            image.write_bytes(b"trusted")
            checksum = selector.boot.digest(image)
            with self.assertRaisesRegex(ValueError, "capacity"):
                selector.usb_copy(image, checksum, folder, 6)
            with tempfile.TemporaryDirectory() as separate, self.assertRaisesRegex(ValueError, "mismatch"):
                selector.usb_copy(image, "a" * 64, Path(separate), 16)
            copy = selector.usb_copy(image, checksum, folder, 16)
            self.assertEqual(copy.read_bytes(), b"trusted" + bytes(9))
            self.assertEqual(image.read_bytes(), b"trusted")
            with self.assertRaises(FileExistsError):
                selector.usb_copy(image, checksum, folder, 16)

    def test_virtual_usb_can_never_be_writable_or_an_installed_disk(self):
        args = ("/tmp/test,usb.raw", "code", "vars", "tcg")
        for flag in ("installed", "persistent"):
            with self.assertRaisesRegex(ValueError, "read-only"):
                selector.boot.qemu_command(*args, usb=True, **{flag: True})
        cmd = selector.boot.qemu_command(*args, usb=True)
        self.assertIn("usb-storage,drive=stick,bus=xhci.0,removable=on", cmd)
        self.assertIn("if=none,id=stick,format=raw,readonly=on,file=/tmp/test,,usb.raw", cmd)
        self.assertNotIn("cdrom", " ".join(cmd))
        self.assertEqual(cmd[cmd.index("-nic") + 1], "none")

    def test_only_the_two_reviewed_graphics_cards_are_used(self):
        args = ("usb.raw", "code", "vars", "tcg")
        for options, card in (({}, "VGA"), ({"gpu": "vmware-svga"}, "vmware-svga")):
            cmd = selector.boot.qemu_command(*args, usb=True, **options)
            self.assertEqual(cmd[cmd.index("-device") + 1], card)
        for card in ("vfio-pci,host=01:00.0", "virtio-vga", ""):
            with self.assertRaisesRegex(ValueError, "graphics card"):
                selector.boot.qemu_command(*args, usb=True, gpu=card)

    @patch("selector.screen")
    @patch("selector.keys")
    def test_hardware_checks_watch_displays_and_return_to_the_menu(self, keys, screen):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "hardware.txt").write_text("Hardware report. Enter for next page")
            (folder / "hardware-2.txt").write_text("Session copy")
            (folder / "display.txt").write_text("Hardware report. Session copy")
            selector.hardware_checks(None, folder)
            self.assertEqual([call.args[2] for call in screen.call_args_list],
                             ["hardware", "hardware-2", "hardware-closed", "watch", "display",
                              "display-closed"])
            self.assertEqual([call.args[1] for call in keys.call_args_list],
                             ["h", "ret", "q", "d", "q"])
            (folder / "hardware-2.txt").write_text("Could not save the temporary report.")
            with self.assertRaisesRegex(RuntimeError, "missing evidence"):
                selector.hardware_checks(None, folder)
            (folder / "hardware.txt").write_text("UNREADABLE")
            with self.assertRaisesRegex(RuntimeError, "unreadable"):
                selector.hardware_checks(None, folder)

    @patch("selector.select.select", return_value=([1], [], []))
    def test_monitor_ignores_events_and_rejects_errors(self, _):
        stream = BytesIO(b'{"event":"RESET"}\n{"return":{}}\n{"error":{"desc":"failed"}}\n')
        proc = SimpleNamespace(stdin=BytesIO(), stdout=stream)
        self.assertEqual(selector.request(proc, "qmp_capabilities"), {})
        self.assertEqual(json.loads(proc.stdin.getvalue())["execute"], "qmp_capabilities")
        with self.assertRaisesRegex(RuntimeError, "failed"):
            selector.request(proc, "screendump")
        with self.assertRaisesRegex(RuntimeError, "exited"):
            selector.response(proc)

    @patch("selector.request")
    @patch("selector.subprocess.check_output", return_value="Not ready - selection disabled")
    def test_not_ready_cannot_match_ready(self, _ocr, _monitor):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(RuntimeError, "unavailable"):
                selector.screen(None, Path(tmp), "ready", ["ready"], 1)

    @patch("selector.request")
    @patch("selector.subprocess.check_output", return_value="Ready Graphics failed")
    def test_graphics_failure_stops_the_vm_test(self, _ocr, _monitor):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(RuntimeError, "graphics failed"):
                selector.screen(None, Path(tmp), "restored", ["ready"], 1)

    @patch("selector.screen")
    @patch("selector.keys")
    @patch("selector.request")
    @patch("selector.response", return_value={"QMP": {}})
    def test_graphics_requires_a_window_then_a_usable_selector(self, _hello, _qmp, keys, screen):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "serial.log").write_bytes(b"SoftwareOS (x86_64, UEFI)")
            selector.exercise(None, folder, graphics=True)
            self.assertEqual([call.args[2] for call in screen.call_args_list[-3:]],
                             ["window", "restored", "keyboard"])
            self.assertIn("scope clean", screen.call_args_list[-2].args[3])
            self.assertNotIn("rendering", screen.call_args_list[-2].args[3])
            self.assertEqual([call.args[1:] for call in keys.call_args_list[-2:]],
                             [("g", "ret"), ("r", "ret")])
            selector.exercise(None, folder, graphics=True, fallback=True)
            # The live notice as OCR can read it
            seen = "ready graphics passed - scope clean, gpu failed so softuare rendering uas used"
            for term in screen.call_args_list[-2].args[3]:
                self.assertIn(term, seen)
            self.assertIn("rendering", screen.call_args_list[-2].args[3])

    @patch("selector.select.select", return_value=([], [], []))
    def test_monitor_cannot_wait_forever_for_initial_response(self, _):
        with self.assertRaises(TimeoutError):
            selector.response(SimpleNamespace(stdout=BytesIO()))

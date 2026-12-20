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
            self.assertEqual([call.args[1:] for call in keys.call_args_list[-2:]],
                             [("g", "ret"), ("r", "ret")])

    @patch("selector.select.select", return_value=([], [], []))
    def test_monitor_cannot_wait_forever_for_initial_response(self, _):
        with self.assertRaises(TimeoutError):
            selector.response(SimpleNamespace(stdout=BytesIO()))

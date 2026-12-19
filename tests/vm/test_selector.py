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

    @patch("selector.select.select", return_value=([], [], []))
    def test_monitor_cannot_wait_forever_for_initial_response(self, _):
        with self.assertRaises(TimeoutError):
            selector.response(SimpleNamespace(stdout=BytesIO()))

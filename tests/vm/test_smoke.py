# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""I01 orchestration with a replacement pair, no guest or application installation."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import smoke


def driver(key):
    app = Mock(app_id=key)
    app.first.return_value = {"original": key}
    app.revisit.side_effect = lambda *args: {"visit": args[-1]}
    app.verify.return_value = key + "-digest"
    app.interrupt.return_value = {"interrupted": True}
    app.inputs.return_value = {f"/srv/{key}": b"input"}
    return app


class PairTests(unittest.TestCase):
    def setUp(self):
        self.pair = (driver("editor"), driver("viewer"))
        self.registry = {app.app_id: app for app in self.pair}
        self.ids = list(self.registry)

    def test_installed_pair_can_be_replaced_and_reordered(self):
        self.assertEqual(smoke.select_pair(self.ids, [], self.registry), self.pair)
        self.assertEqual(smoke.select_pair(self.ids + ["other"], self.ids[::-1], self.registry),
                         self.pair[::-1])

    def test_missing_ambiguous_or_unsupported_entries(self):
        for ids in (["editor"], ["editor", "editor"], ["editor", "other"],
                    ["missing", "editor"], self.ids + ["other"]):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                smoke.select_pair(self.ids + ["other"], ids, self.registry)
        self.pair[0].interrupt = None
        with self.assertRaisesRegex(ValueError, "interrupted"):
            smoke.select_pair(self.ids, self.ids, self.registry)

    def test_inputs_cannot_replace_the_observer_or_another_fixture(self):
        overlay = smoke.inputs(self.pair)
        self.assertIn("/srv/editor", overlay)
        self.assertIn("/srv/viewer", overlay)
        for duplicate in ("/srv/editor", "/srv/i01/bench.py"):
            self.pair[1].inputs.return_value = {duplicate: b"changed"}
            with self.assertRaisesRegex(ValueError, "duplicate"):
                smoke.inputs(self.pair)

    def test_a_disk_asks_for_the_password_first(self):
        with (tempfile.TemporaryDirectory() as tmp, patch.object(smoke.apps, "handshake"),
              patch.object(smoke.apps, "type_text") as typed,
              patch.object(smoke.apps, "screen") as screen):
            screen.side_effect = lambda *_: self.assertFalse(typed.called)
            typed.side_effect = InterruptedError
            with self.assertRaises(InterruptedError):
                smoke.exercise(self.pair, "monitor", Path(tmp), "disk", 1, "secret")
            typed.assert_called_once_with("monitor", "secret\n")

    def exercise(self, changed=None):
        def sample(disk, stage, number):
            result = {"boot_id": "one", "selector_pid": 23, "selector_start_ticks": 91}
            if changed and number == 3:
                result[changed] = "changed"
            return result

        with (tempfile.TemporaryDirectory() as tmp,
              patch("builtins.print"),
              patch.object(smoke.apps, "handshake") as handshake,
              patch.object(smoke, "checkpoint", side_effect=sample)):
            result = smoke.exercise(self.pair, None, Path(tmp), "disk", 120)
            handshake.assert_called_once()
            self.assertEqual(len(list(Path(tmp).glob("*/result.json"))), 22)
            return result

    def test_twenty_switches_plus_a_separate_crash_and_recovery(self):
        result = self.exercise()
        launches = result["launches"]
        self.assertEqual(result["switches"], 20)
        self.assertEqual(result["successful_launches"], 21)
        self.assertEqual([row["id"] for row in launches if not row["interrupted"]],
                         self.ids * 10 + ["editor"])
        self.assertTrue(launches[2]["interrupted"])
        self.assertEqual(launches[3]["result"], {"visit": 1})
        self.assertEqual(launches[-1]["result"], {"visit": 10})
        self.pair[0].interrupt.assert_called_once()
        self.assertEqual([app.verify.call_count for app in self.pair], [22, 21])
        self.assertTrue(all(set(row["verified_files"]) == set(self.ids) for row in launches[1:]))

    def test_reboot_or_selector_restart_fails_even_at_interruption(self):
        for changed in ("boot_id", "selector_pid", "selector_start_ticks"):
            with self.subTest(changed=changed), self.assertRaisesRegex(RuntimeError, "restarted"):
                self.exercise(changed)

    def test_data_loss_or_failed_recovery_stops_the_run(self):
        for method in ("verify", "interrupt", "revisit"):
            action = getattr(self.pair[0], method)
            action.side_effect = RuntimeError("lost")
            with self.subTest(method=method), self.assertRaisesRegex(RuntimeError, "lost"):
                self.exercise()
            action.side_effect = None
        self.pair[1].revisit.assert_not_called()

    def test_incomplete_guest_measurements_fail(self):
        good = {"boot_id": "one", "scope_removed": True, "active": [{}],
                "returned": {"status": "passed", "sample_count": 1, "samples": [{}]}}
        self.assertEqual(smoke.observation(json.dumps(good)), good)
        for bad in ({"error": "observer failed"}, {"active": []}, {"scope_removed": False},
                    {"returned": dict(good["returned"], status="failed")},
                    {"returned": dict(good["returned"], samples=[])}):
            with self.subTest(bad=bad), self.assertRaises(RuntimeError):
                smoke.observation(json.dumps({**good, **bad}))


if __name__ == "__main__":
    unittest.main()

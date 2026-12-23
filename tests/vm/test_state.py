# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check D03 qualification logic with temporary fixtures and no guest access."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import state


class StateTests(unittest.TestCase):
    def test_qualification_boots_same_machine_again_and_compares_identity(self):
        for after in ("a", "b"):
            with self.subTest(after=after), tempfile.TemporaryDirectory() as tmp, \
                    patch.object(state, "login") as login, \
                    patch.object(state, "inspect_home", side_effect=["a", after]) as probe:
                folder = Path(tmp)
                args = (folder, folder, folder / "target.raw", ("rom", "vars"), "tcg")
                if after == "a":
                    self.assertEqual(state.qualify(*args), "a")
                else:
                    with self.assertRaisesRegex(RuntimeError, "identity changed"):
                        state.qualify(*args)
                first, reboot = (call.args for call in login.call_args_list)
                self.assertEqual(first[1:-1], reboot[1:-1])
                self.assertEqual(first[-3], (folder / "vm.uuid").read_text().strip())
                self.assertEqual((first[-1], reboot[-1]), (True, False))
                before, check = (call.args for call in probe.call_args_list)
                self.assertEqual((before[-2], check[-2]), ("save", "recover"))
                self.assertEqual(before[-1], check[-1])

    def test_no_passing_report_for_duplicate_installations(self):
        def install(work, folder, plan, accel, case, verify_boot):
            self.assertEqual(case, "install")
            verify_boot(folder, folder / "target.raw", ("rom", "vars"), accel)

        for second in ("a", "b"):
            with self.subTest(second=second), tempfile.TemporaryDirectory() as tmp, \
                    patch.object(state, "OUT", Path(tmp)), patch.object(state.os, "geteuid", return_value=1000), \
                    patch.object(state.installer, "prepare", return_value={"sha256": "f" * 64}), \
                    patch.object(state.installer, "exercise", side_effect=install), \
                    patch.object(state, "qualify", side_effect=["a", second]) as check, redirect_stdout(io.StringIO()):
                if second == "a":
                    with self.assertRaisesRegex(RuntimeError, "distinct"):
                        state.main()
                    self.assertFalse(list(Path(tmp).glob("*/report.json")))
                else:
                    state.main()
                    report, = Path(tmp).glob("*/report.json")
                    self.assertEqual(json.loads(report.read_text())["identity_sha256"], ["a", "b"])
                targets = [call.args[2].parent.name for call in check.call_args_list]
                self.assertEqual(targets, ["first-install", "second-install"])

    def test_probe_cannot_replace_the_next_installers_payload(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(state.installer, "ramdisk", side_effect=OSError("full")):
            work = Path(tmp)
            payload = work / "payload/preview.py"
            payload.parent.mkdir()
            payload.write_bytes(b"original")
            with self.assertRaisesRegex(OSError, "full"):
                state.inspect_home(work, work, "tcg", "save", "example")
            self.assertEqual(payload.read_bytes(), b"original")

# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Offline checks for the A01 runner. No Blender installation or guest required."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import blender


def report():
    return {"pid": 173, "uid": 1000, "version": "5.3.1", "project": "/home/live/a01.blend",
            "objects": list(blender.OBJECTS), "engine": "CYCLES", "device": "CPU",
            "backend": "OPENGL", "renderer": "llvmpipe", "vendor": "Mesa",
            "project_sha256": hashlib.sha256(b"project").hexdigest(),
            "frame_sha256": hashlib.sha256(b"render").hexdigest()}


class CreationTests(unittest.TestCase):
    def test_inputs_are_reviewed_and_include_no_outputs(self):
        overlay = blender.inputs()
        self.assertEqual(set(overlay), {blender.STARTUP, "/srv/a01/scene.py"})
        with patch.object(Path, "read_bytes", return_value=b"changed"):
            with self.assertRaisesRegex(ValueError, "reviewed"):
                blender.inputs()

    def test_reopened_project_and_renderer(self):
        data = report()
        self.assertEqual(blender.evidence(json.dumps(data)), data)
        for key, bad in (("uid", 0), ("objects", data["objects"][:-1]),
                         ("project", "/srv/a01/input.blend"), ("engine", "EEVEE"),
                         ("device", "GPU"), ("renderer", ""), ("vendor", None),
                         ("backend", " "), ("project_sha256", "invalid"), ("frame_sha256", "")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                blender.evidence(json.dumps({**data, key: bad}))

    def test_two_launches_use_one_connection_and_verify_each_file(self):
        first = {"pid": 122, "project_sha256": report()["project_sha256"],
                 "preview_sha256": hashlib.sha256(b"preview").hexdigest()}
        files = {blender.SAVED: json.dumps(first), blender.PROJECT: b"project",
                 blender.PREVIEW: b"preview", blender.REPORT: json.dumps(report()),
                 blender.FRAME: b"render"}

        def read_back(disk, folder, path, check, timeout):
            return check(files.pop(path))

        with (tempfile.TemporaryDirectory() as tmp, patch.object(blender, "apps") as toolkit,
              patch.object(blender.time, "sleep")):
            toolkit.present.return_value = False
            toolkit.read_back.side_effect = read_back
            folder = Path(tmp)
            result = blender.workflow(None, folder, None, 60)
            self.assertEqual(result, {"saved": first, "blender": report()})
            self.assertEqual(files, {})
            toolkit.handshake.assert_called_once()
            for method in (toolkit.select, toolkit.returned):
                self.assertEqual([call.args[1] for call in method.call_args_list],
                                 [folder / "create", folder / "reopen"])
            self.assertEqual([c.args[1:] for c in toolkit.press.call_args_list],
                             [("ret",), ("ctrl", "q"), ("ctrl", "q")])

    def test_a_message_that_takes_the_first_key_is_closed(self):
        close = ("ctrl", "q")
        for answers, keys in (([None], [close]), ([TimeoutError, None], [close, ("esc",), close])):
            with (self.subTest(keys=keys), patch.object(blender.apps, "screen"),
                  patch.object(blender.apps, "press") as press,
                  patch.object(blender.apps, "returned", side_effect=answers)):
                blender.close(None, None, 180)
                self.assertEqual([call.args[1:] for call in press.call_args_list], keys)

    def test_stale_output_blocks_launch(self):
        for path in (blender.PROJECT, blender.FRAME, blender.REPORT):
            with (self.subTest(path=path),
                  patch.object(blender.apps, "present", side_effect=lambda _, name: name == path),
                  patch.object(blender, "launch") as start):
                with self.assertRaisesRegex(RuntimeError, "fresh"):
                    blender.create(None, None, None, 1)
                start.assert_not_called()

    def test_reopen_rejects_same_process_or_different_file(self):
        with (patch.object(blender.apps, "present", return_value=False),
              patch.object(blender, "launch"),
              patch.object(blender.apps, "read_back", return_value=report())):
            for first in (report(), {"pid": 222, "project_sha256": "0" * 64}):
                with self.subTest(first=first), self.assertRaisesRegex(RuntimeError, "new process"):
                    blender.reopen(None, None, None, 1, first)

    def test_guest_failure_propagates(self):
        with self.assertRaisesRegex(RuntimeError, "wrong colors"):
            blender.evidence(b'{"error":"wrong colors"}')

    def test_files_must_match_verified_guest_outputs(self):
        self.assertEqual(blender.verify(b"render", report()["frame_sha256"]),
                         report()["frame_sha256"])
        for data in (b"", b"wrong", b"project"):
            with self.assertRaises(ValueError):
                blender.verify(data, report()["frame_sha256"])


if __name__ == "__main__":
    unittest.main()

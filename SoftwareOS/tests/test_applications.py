# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

from pathlib import Path
import tempfile
import unittest

from tools.applications import CATALOG, check_fixture, reviewed, selected


class Applications(unittest.TestCase):
    def test_profile_choices(self):
        with tempfile.TemporaryDirectory() as folder:
            profile = Path(folder) / "applications.toml"
            profile.write_text('applications = ["inkscape"]')
            self.assertEqual(selected(profile), [CATALOG / "inkscape.toml"])
            for ids in ('[]', '["unknown"]', '["../inkscape"]', '["inkscape", "inkscape"]', '[1]'):
                profile.write_text(f"applications = {ids}")
                with self.assertRaises(ValueError):
                    selected(profile)

    def test_new_application_without_runtime_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "editor.toml"
            text = (CATALOG / "inkscape.toml").read_text().replace("inkscape", "editor")
            source.write_text(text.replace("Inkscape", "Example Editor"))
            app = reviewed(source.parent)["editor"]
            for patch in (dict(name="bad\nlabel"), dict(id="../editor"), dict(packages=[]),
                          dict(packages=["editor", "editor"]), dict(packages=["--help"]),
                          dict(profile="x;id"), dict(executable="/usr/bin/sh")):
                with self.assertRaises(ValueError):
                    check_fixture(app | patch)
            source.rename(source.with_name("wrong.toml"))
            with self.assertRaises(ValueError):
                reviewed(source.parent)

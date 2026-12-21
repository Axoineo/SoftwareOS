# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

from pathlib import Path
import tempfile
import unittest

from tools.applications import check_fixture, configuration, reviewed, selected


SAMPLE = """schema = 1
id = "editor"
name = "Example Editor"
packages = ["editor-package", "fonts"]
executable = "/usr/bin/editor"
args = []
display = "wayland"
profile = "documents"
"""


class Applications(unittest.TestCase):
    def test_profile_choices(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder) / "catalog"
            directory.mkdir()
            (directory / "editor.toml").write_text(SAMPLE)
            (directory / "viewer.toml").write_text(SAMPLE.replace("editor", "viewer"))
            profile = Path(folder) / "applications.toml"
            profile.write_text('applications = ["editor"]')
            self.assertEqual(selected(profile, directory), [directory / "editor.toml"])
            profile.write_text('applications = ["editor"]\nmenu_only = ["viewer"]')
            menu, packages = configuration(profile, directory)
            self.assertEqual(list(menu), ["editor", "viewer"])
            self.assertEqual(packages, {"editor-package", "fonts"})
            profile.write_text('applications = ["viewer", "editor"]')
            self.assertEqual(configuration(profile, directory)[1],
                             {"viewer-package", "editor-package", "fonts"})
            for ids in ('[]', '["unknown"]', '["../editor"]', '["editor", "editor"]', '[1]',
                        '["editor"]\nmenu_only = ["editor"]', '["editor"]\nother = true'):
                profile.write_text(f"applications = {ids}")
                with self.assertRaises(ValueError):
                    selected(profile, directory)

    def test_new_application_without_runtime_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "editor.toml"
            source.write_text(SAMPLE)
            app = reviewed(source.parent)["editor"]
            for patch in (dict(name="bad\nlabel"), dict(id="../editor"), dict(packages=[]),
                          dict(packages=["editor", "editor"]), dict(packages=["--help"]),
                          dict(profile="x;id"), dict(executable="/usr/bin/sh")):
                with self.assertRaises(ValueError):
                    check_fixture(app | patch)
            source.rename(source.with_name("wrong.toml"))
            with self.assertRaises(ValueError):
                reviewed(source.parent)

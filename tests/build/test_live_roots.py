# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Keep Q01 available on the offline live profile without adding capture privileges."""

from fnmatch import fnmatchcase
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/build"))
import audit_live


class LiveRootTests(unittest.TestCase):
    def test_private_data_must_match_the_entire_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inventory = root / "fixtures.sha256"
            inventory.write_text(f"{hashlib.sha256(b'test').hexdigest()}  input\n")
            def valid():
                return audit_live.test_data_matches(root, inventory, os.getuid())
            self.assertTrue(audit_live.test_data_matches(root, None))
            self.assertFalse(valid())
            folder = root / "usr/share/softwareos/fixtures"
            folder.mkdir(parents=True)
            data = folder / "input"
            data.write_bytes(b"test")
            data.chmod(0o644)
            self.assertTrue(valid())
            self.assertFalse(audit_live.test_data_matches(root, None))
            self.assertFalse(audit_live.test_data_matches(root, inventory, os.getuid() + 1))
            data.chmod(0o755)
            self.assertFalse(valid())
            data.chmod(0o644)
            data.write_bytes(b"changed")
            self.assertFalse(valid())
            data.write_bytes(b"test")
            (folder / "extra").symlink_to(data)
            self.assertFalse(valid())

    def test_firmware_notices_include_every_recorded_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, database = Path(tmp, "system"), Path(tmp, "database")

            def notices():
                return list(audit_live.firmware_notices(root, audit_live.package_files(database)))

            self.assertEqual(len(notices()), 6)
            for name in ("amdgpu", "intel", "nvidia", "radeon", "realtek", "whence"):
                package = f"linux-firmware-{name}"
                path = database / "local" / f"{package}-1:1.2-1/files"
                path.parent.mkdir(parents=True)
                prefix = f"usr/share/licenses/{package}/"
                path.write_text(f"%FILES%\n{prefix}\n{prefix}notice\n{prefix}second\n")
                (root / prefix).mkdir(parents=True)
                for file in ("notice", "second"):
                    (root / prefix / file).write_text("terms")
            self.assertEqual(notices(), [])
            (root / prefix / "second").write_text("")
            self.assertEqual(notices(), [f"missing firmware notice {prefix}second"])

    def test_each_application_comes_from_its_main_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(tmp, "viewer.toml")
            manifest.write_text('packages = ["viewer-ui", "viewer"]\nexecutable = "/usr/bin/viewer"\n')
            for files, wrong in (({"viewer-ui": ["usr/bin/viewer"]}, False),
                                 ({"viewer-ui": ["usr/bin/other"], "viewer": ["usr/bin/viewer"]}, True),
                                 ({}, True)):
                with self.subTest(files=files):
                    problems = list(audit_live.application_owners(files, [manifest]))
                    self.assertEqual(bool(problems), wrong, problems)

    def test_minimal_live_inputs(self):
        lock = json.loads((ROOT / "locks/arch-x86_64.json").read_text())
        removed = {"cloud-init", "hyperv", "openssh", "open-vm-tools",
                   "qemu-guest-agent", "virtualbox-guest-utils-nox"}
        self.assertIn("python", lock["roots"])
        self.assertFalse(removed.intersection(lock["roots"]))
        installed = {p["name"] for p in lock["packages"] if p["live"]}
        self.assertFalse(removed.intersection(installed))
        self.assertTrue({"python", "libcap"} <= installed)

    def test_image_calls_itself_softwareos(self):
        system = ROOT / "profiles/live/system"
        # The package's own name file and logos are never installed, so there is one of each.
        skipped = " ".join(re.findall(r"^NoExtract = (.*)$",
                                      (ROOT / "profiles/live/pacman.conf").read_text(), re.M)).split()
        self.assertLessEqual({"usr/lib/os-release", "etc/arch-release",
                              "usr/share/pixmaps/archlinux-logo*", "etc/plymouth/plymouthd.conf",
                              "usr/share/plymouth/themes/*", "usr/lib/initcpio/*"}, set(skipped))
        # A file of the profile takes the place of the package's file, which would come as *.pacnew.
        for name in ("etc/login.defs", "etc/plymouth/plymouthd.conf"):
            self.assertIn(name, skipped)
            self.assertTrue((system / name).is_file())
        text = (system / "etc/os-release").read_text()
        names = dict(line.split("=", 1) for line in text.splitlines() if line and line[0] != "#")
        self.assertEqual((names["ID"], names["DEFAULT_HOSTNAME"]), ("softwareos", "softwareos"))
        self.assertNotIn("ID_LIKE", names)
        self.assertNotIn("arch", text.lower())
        # The kernel's release, \r in this file, would name another system.
        self.assertEqual((system / "etc/issue").read_text(), "SoftwareOS (\\l)\n")

    def test_license_notices_among_the_documentation_stay(self):
        rows = re.findall(r"^NoExtract = (.*)$",
                          (ROOT / "profiles/live/pacman.conf").read_text(), re.M)
        # The last match wins, so the exceptions have to follow the rule.
        patterns = " ".join(rows).split()

        def extracted(name):
            for pattern in reversed(patterns):
                if fnmatchcase(name, pattern.removeprefix("!")):
                    return pattern.startswith("!")
            return True

        for name, wanted in (
                ("usr/share/doc/acl/COPYING", True), ("usr/share/doc/embree4/LICENSE.txt", True),
                ("usr/share/doc/libelf/AUTHORS", True), ("usr/share/doc/opensubdiv/license.html", True),
                ("usr/share/doc/blender/license/license.md", True),
                ("usr/share/doc/acl/CHANGES", False), ("usr/share/man/man1/ls.1.gz", False),
                ("usr/include/stdio.h", False), ("usr/lib/libz.a", False), ("usr/lib/libz.so", True),
                ("usr/share/licenses/zlib/LICENSE", True), ("etc/login.defs", False)):
            self.assertEqual(extracted(name), wanted, name)

    def test_residual_dumpcap_capability_fails_audit(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            binary = root / "usr/bin/dumpcap"
            binary.parent.mkdir(parents=True)
            binary.touch()
            (root / "etc").mkdir()
            for name in ("machine-id", "shadow", "gshadow"):
                (root / "etc" / name).touch(mode=0o600)

            def attrs(path, **kwargs):
                return ["security.capability"] if path == binary else []

            with patch("audit_live.os.listxattr", side_effect=attrs):
                self.assertIn("file capabilities on usr/bin/dumpcap",
                              list(audit_live.files(root, os.getuid())))

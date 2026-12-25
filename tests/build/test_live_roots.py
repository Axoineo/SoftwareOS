# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Keep Q01 available on the offline live profile without adding capture privileges."""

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
            root = Path(tmp)
            self.assertEqual(len(list(audit_live.firmware_notices(root))), 5)
            for name in ("amdgpu", "intel", "nvidia", "radeon", "whence"):
                package = f"linux-firmware-{name}"
                path = root / "var/lib/pacman/local" / f"{package}-1-1/files"
                path.parent.mkdir(parents=True)
                prefix = f"usr/share/licenses/{package}/"
                path.write_text(f"%FILES%\n{prefix}\n{prefix}notice\n{prefix}second\n")
                (root / prefix).mkdir(parents=True)
                for file in ("notice", "second"):
                    (root / prefix / file).write_text("terms")
            self.assertFalse(list(audit_live.firmware_notices(root)))
            (root / prefix / "second").write_text("")
            self.assertEqual(list(audit_live.firmware_notices(root)),
                             [f"missing firmware notice {prefix}second"])

    def test_minimal_live_inputs(self):
        lock = json.loads((ROOT / "locks/arch-x86_64.json").read_text())
        removed = {"cloud-init", "hyperv", "openssh", "open-vm-tools",
                   "qemu-guest-agent", "virtualbox-guest-utils-nox"}
        self.assertIn("python", lock["roots"])
        self.assertFalse(removed.intersection(lock["roots"]))
        installed = {p["name"] for p in lock["packages"] if p["live"]}
        self.assertFalse(removed.intersection(installed))
        self.assertTrue({"python", "libcap"} <= installed)

    def test_no_per_package_capability_hooks(self):
        # One hook covers every package. A second one would fail on a stripped file.
        hooks = sorted(p.name for p in (ROOT / "profiles/live/airootfs/etc/pacman.d/hooks").iterdir())
        self.assertEqual([h for h in hooks if not h.endswith(".license")],
                         ["90-softwareos-privileges.hook", "91-softwareos-capabilities.hook"])

    def test_image_calls_itself_softwareos(self):
        overlay = ROOT / "profiles/live/airootfs"
        # The package's own name file and logos are never installed, so there is one of each.
        skipped = " ".join(re.findall(r"^NoExtract = (.*)$",
                                      (ROOT / "profiles/live/pacman.conf").read_text(), re.M)).split()
        self.assertLessEqual({"usr/lib/os-release", "etc/arch-release",
                              "usr/share/pixmaps/archlinux-logo*", "etc/plymouth/plymouthd.conf",
                              "usr/share/plymouth/themes/*", "usr/lib/initcpio/install/plymouth*"},
                             set(skipped))
        text = (overlay / "etc/os-release").read_text()
        names = dict(line.split("=", 1) for line in text.splitlines() if line and line[0] != "#")
        # Programs read ID_LIKE to choose the right behavior. No person sees it.
        self.assertEqual((names["ID"], names.pop("ID_LIKE")), ("softwareos", "arch"))
        self.assertNotIn("arch", " ".join(names.values()).lower())
        # The kernel's release, \r in this file, names Arch too.
        self.assertEqual((overlay / "etc/issue").read_text(), "SoftwareOS (\\l)\n")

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

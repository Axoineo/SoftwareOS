# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Keep Q01 available on the offline live profile without adding capture privileges."""

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/build"))
import audit_live


class LiveRootTests(unittest.TestCase):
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

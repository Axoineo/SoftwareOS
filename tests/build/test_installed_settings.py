# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Which live settings an installed disk keeps, compared with docs/installation/live-settings.md.

The real builder code stages the live profile and configures both installed variants in temporary
folders. No image, device or privilege is used. Tests marked expectedFailure describe changes
proposed in docs/handoffs/I02-settings.md. When the product changes, they pass unexpectedly and the
suite fails until the marks are removed.
"""

import configparser
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "build"))
import disk
import image
import installed

DOC = ROOT / "docs/installation/live-settings.md"
LIVE = image.PROFILE / "airootfs"
UNITS = "etc/systemd/system"
VARIANTS = {"login": True, "storage check": False}


def table(heading):
    """Rows of the first table under a heading, as cell lists without the header."""
    section = DOC.read_text().split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0]
    rows = [[cell.strip() for cell in line.strip("|").split("|")]
            for line in section.splitlines() if line.startswith("|")]
    return rows[2:]


def path(cell):
    return re.fullmatch(r"`/([^`]+)`", cell)[1]


def snapshot(root):
    """Every file and link below a tree, with its bytes or target."""
    return {str(p.relative_to(root)): p.readlink() if p.is_symlink() else p.read_bytes()
            for p in root.rglob("*") if p.is_symlink() or p.is_file()}


def restart_policy(files):
    """The restart limit and delay that drop-ins give tty1, or None where systemd's default applies."""
    unit = configparser.ConfigParser(strict=False, interpolation=None)
    unit.optionxform = str
    for name in sorted(files):
        if re.fullmatch(re.escape(UNITS) + r"/getty@(tty1)?\.service\.d/[^/]+\.conf", name):
            unit.read_string(files[name].decode())
    return (unit.get("Unit", "StartLimitIntervalSec", fallback=None),
            unit.get("Service", "RestartSec", fallback=None))


class InstalledSettings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.after = {}
        for name, login in VARIANTS.items():
            with tempfile.TemporaryDirectory() as tmp:
                worker = Path(tmp)
                tree = cls.stage(worker)
                cls.before = snapshot(tree)
                with patch.object(installed, "ROOT", worker):
                    installed.configure(tree, disk.plan(disk.MIN_MIB), login=login)
                cls.after[name] = snapshot(tree)

    @staticmethod
    def stage(worker):
        """The live root as the builder writes it, plus the few package files configure() touches."""
        stock = worker / "usr/share/archiso/configs/baseline"
        for name in ("profiledef.sh", "grub/grub.cfg", "grub/loopback.cfg",
                     "syslinux/syslinux-linux.cfg", "airootfs/etc/ssh/sshd_config",
                     "airootfs/etc/systemd/system/stock.service"):
            (stock / name).parent.mkdir(parents=True, exist_ok=True)
            (stock / name).write_text("stock\n")
        image.overlay(worker)
        for name in image.SESSION_PROGRAMS:
            (worker / name).write_text("live build\n")
        image.install_session(worker / "profile", worker)
        tree = worker / "profile/airootfs"
        for name in ("fstab", "shells"):
            (tree / "etc" / name).write_text("# from the filesystem package\n")
        (tree / "etc/machine-id").write_text("uninitialized\n")
        units = tree / UNITS
        for name, target in (("getty.target.wants/getty@tty1.service", "getty@.service"),
                             ("multi-user.target.wants/remote-fs.target", "remote-fs.target")):
            (units / name).parent.mkdir()
            (units / name).symlink_to("/usr/lib/systemd/system/" + target)
        selector = worker / "target/release/softwareos-selector"
        selector.parent.mkdir(parents=True)
        selector.write_text("installed build\n")
        return tree

    def test_every_live_file_is_listed(self):
        listed = [path(row[0]) for row in table("Live files")]
        actual = [str(p.relative_to(LIVE)) for p in LIVE.rglob("*")
                  if not p.is_dir() and p.suffix != ".license"]
        self.assertEqual(sorted(listed), sorted(actual))

    def test_live_files_are_kept_or_removed_as_listed(self):
        for name, files in self.after.items():
            for cell, fate, _ in table("Live files"):
                with self.subTest(variant=name, file=cell):
                    self.assertIn(fate, ("Kept", "Removed"))
                    source = (LIVE / path(cell)).read_bytes()
                    self.assertEqual(files.get(path(cell)), source if fate == "Kept" else None)

    def test_every_installed_change_is_listed(self):
        rows = table("Changes on the installed root")
        for column, (name, files) in enumerate(self.after.items(), 1):
            changes = {}
            for file in self.before.keys() | files.keys():
                old, new = self.before.get(file), files.get(file)
                if old != new:
                    changes[file] = "Added" if old is None else "Removed" if new is None else "Changed"
            listed = {path(row[0]): row[column] for row in rows if row[column] != "—"}
            with self.subTest(variant=name):
                self.assertEqual(listed, changes)

    def test_remote_and_host_access_stays_masked(self):
        for name, files in self.after.items():
            for folder, units in (("system", image.MASKED_UNITS),
                                  ("system-generators", image.MASKED_GENERATORS),
                                  ("system", ("serial-getty@.service", "console-getty.service"))):
                for unit in units:
                    with self.subTest(variant=name, unit=unit):
                        self.assertEqual(files.get(f"etc/systemd/{folder}/{unit}"), Path("/dev/null"))
            with self.subTest(variant=name):
                self.assertIn("etc/cloud/cloud-init.disabled", files)
                self.assertFalse([f for f, data in files.items()
                                  if isinstance(data, bytes) and b"--autologin" in data])

    def test_live_tty1_always_returns(self):
        self.assertEqual(restart_policy(self.before), ("0", "2s"))

    @unittest.expectedFailure
    def test_installed_tty1_always_returns(self):
        """Without the live policy, six quick Ctrl+D presses end the only console until a restart."""
        self.assertEqual(restart_policy(self.after["login"]), restart_policy(self.before))

    @unittest.expectedFailure
    def test_restart_prompt_fits_an_installed_system(self):
        """An installed system has no live session, and its disks may well have changed."""
        for files in self.after.values():
            prompt = files["usr/lib/softwareos/recovery"].decode()
            self.assertNotIn("live session", prompt)
            self.assertNotIn("No disk was changed", prompt)


if __name__ == "__main__":
    unittest.main()

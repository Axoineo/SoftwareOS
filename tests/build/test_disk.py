# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""D01 planner, trust boundary and guest configuration checks without disk tools."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "build"))
import disk
import installed


class DiskTests(unittest.TestCase):
    def setUp(self):
        self.size = disk.MIN_MIB
        self.parts = disk.plan(self.size)
        self.rows = [dict(name=p.name, start=p.start * 2048, size=p.size * 2048,
                          type=p.type.upper(), uuid=p.uuid.upper()) for p in self.parts.values()]
        self.table = dict(label="gpt", unit="sectors", sectorsize=512, partitions=self.rows)

    def test_bounds_before_allocation(self):
        for size in (0, -1, self.size - 1, 20480.0, disk.MAX_MIB + 1):
            with self.subTest(size=size), self.assertRaises(ValueError):
                disk.plan(size)

    def test_slots_equal_and_only_home_grows(self):
        for size in (self.size, 20480, disk.MAX_MIB):
            parts = disk.plan(size)
            self.assertEqual(parts["esp"].start, 1)
            for slot in ("system", "verity"):
                self.assertEqual(parts[slot + "-a"].size, parts[slot + "-b"].size)
            end = 1
            for name, p in parts.items():
                self.assertEqual(p.start, end)
                self.assertEqual(p.type, disk.ESP if name == "esp" else disk.LINUX)
                if name != "home":
                    self.assertEqual(p.size, self.parts[name].size)
                end += p.size
            self.assertEqual(end, size - 1)
            self.assertGreaterEqual(parts["home"].size, 512)

    def test_gpt_readback(self):
        disk.check_table(self.table, self.size, self.parts)
        disk.check_table(self.table, self.size)
        for key, value in (("label", "dos"), ("sectorsize", 4096), ("unit", "bytes"),
                           ("partitions", self.rows[:-1]), ("partitions", self.rows[::-1])):
            with self.subTest(key=key), self.assertRaises(ValueError):
                disk.check_table({**self.table, key: value}, self.size)

    def test_changed_slot_or_duplicate_partition_id(self):
        for field in self.rows[1]:
            table = {**self.table, "partitions": self.rows.copy()}
            other = self.rows[0][field]
            table["partitions"][1] = {**self.rows[1], field: other}
            with self.subTest(field=field), self.assertRaises(ValueError):
                disk.check_table(table, self.size)
        with self.assertRaises(ValueError):
            disk.check_table(self.table, self.size, disk.plan(self.size))

    def test_never_overwrite_an_existing_image_or_follow_a_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "existing.raw"
            path.write_bytes(b"untouched")
            link = Path(tmp) / "link.raw"
            link.symlink_to(path)
            for target in (path, link):
                with self.assertRaises(FileExistsError):
                    disk.allocate(target, 1)
            self.assertEqual(path.read_bytes(), b"untouched")

    def test_untrusted_iso_stops_before_extraction(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(installed, "run") as run:
            iso = Path(tmp) / "sample.iso"
            iso.write_bytes(b"sample")
            for bad in ("", "0" * 64):
                with self.assertRaises(ValueError):
                    installed.extract(iso, bad, Path(tmp))
            run.assert_not_called()

    def test_installed_policy_requires_locked_accounts_and_matching_catalog(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog = root / "usr/share/softwareos/catalog"
            catalog.mkdir(parents=True)
            entry = root / "editor.toml"
            entry.write_text('id = "editor"\n')
            etc = root / "etc"
            etc.mkdir()
            with patch.object(installed, "live_manifests", return_value=[entry]):
                with self.assertRaisesRegex(ValueError, "catalog"):
                    installed.configure(root, self.parts)
                (catalog / entry.name).write_bytes(entry.read_bytes())
                for shadow in ("root::\nlive:!:\n", "root:!:\nlive::\n", "root:!:\n"):
                    (etc / "shadow").write_text(shadow)
                    with self.assertRaisesRegex(ValueError, "locked"):
                        installed.configure(root, self.parts)

    def test_installed_root_drops_live_login_and_requires_independent_mounts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            etc = root / "etc"
            units = etc / "systemd/system"
            login = units / "getty@tty1.service.d/selector.conf"
            enabled = units / "getty.target.wants/getty@tty1.service"
            live = etc / "mkinitcpio.conf.d/archiso.conf"
            for path in (login, enabled, live):
                path.parent.mkdir(parents=True)
                path.touch()
            (units / "multi-user.target.wants").mkdir()
            (root / "usr/lib/softwareos").mkdir(parents=True)
            (etc / "machine-id").write_text("old")
            (etc / "shadow").write_text("root:!:\nlive:!:\n")
            with patch.object(installed, "live_manifests", return_value=[]):
                installed.configure(root, self.parts)
            for path in (login, enabled, live):
                self.assertFalse(path.exists())
            for name in ("getty@", "serial-getty@", "console-getty"):
                self.assertEqual((units / f"{name}.service").readlink(), Path("/dev/null"))
            self.assertEqual((etc / "machine-id").read_bytes(), b"")
            mounts = (etc / "fstab").read_text().splitlines()
            self.assertIn("/dev/mapper/root / ext4 ro 0 0", mounts)
            for label, mount in (("state", "/var"), ("home", "/home")):
                # The last 2 has the file system checked before it is mounted.
                self.assertIn(f"PARTUUID={self.parts[label].uuid} {mount} ext4 "
                              "nosuid,nodev,errors=remount-ro 0 2", mounts)
            probe = units / "multi-user.target.wants/softwareos-storage-check.service"
            self.assertIn("User=live", probe.read_text().splitlines())
            self.assertIn("NoNewPrivileges=yes", probe.read_text().splitlines())

    def test_uki_binds_both_partitions_and_root_hash(self):
        cmdline = installed.command_line(self.parts, "a" * 64).split()
        for name, part in (("data", "system-a"), ("hash", "verity-a")):
            self.assertIn(f"systemd.verity_root_{name}=PARTUUID={self.parts[part].uuid}", cmdline)
        for arg in ("roothash=" + "a" * 64, "root=/dev/mapper/root", "ro",
                    "systemd.verity_root_options=panic-on-corruption"):
            self.assertIn(arg, cmdline)
        self.assertNotIn("rw", cmdline)

    def test_failures_reach_the_screen_and_a_good_start_is_quiet(self):
        for login in (False, True):
            cmdline = installed.command_line(self.parts, "a" * 64, login).split()
            # Without console= the kernel and systemd use the screen.
            self.assertEqual([arg for arg in cmdline if arg.startswith("console=")], [])
            for arg in ("quiet", "systemd.show_status=error", "panic=15", "drm.panic_screen=user"):
                self.assertIn(arg, cmdline)

    def test_boot_file_can_read_the_disks_of_any_pc(self):
        text = (installed.PROFILE / "mkinitcpio.conf").read_text()
        hooks, = [line for line in text.splitlines() if line.startswith("HOOKS=")]
        # autodetect would keep only the drivers of the computer that builds the image.
        self.assertEqual(hooks, "HOOKS=(systemd block sd-verity)")

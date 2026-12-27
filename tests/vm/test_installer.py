# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Checks of the installer's guest test without a guest, a firmware or a real disk."""
import json
from pathlib import Path
import re
import struct
import tempfile
import unittest
from unittest.mock import patch

import installer
import installer_guest

ROOT = Path(__file__).resolve().parents[2]


class RunnerTests(unittest.TestCase):
    def test_partitions_are_where_the_installer_puts_them(self):
        source = (ROOT / "crates/selector/src/disks.rs").read_text()
        layout = re.search(r"LAYOUT: .*? = \[(.*?)\];", source, re.S)[1]
        start, places = 1, {}
        for name, size in re.findall(r'\("([a-z-]+)", (\d+)\)', layout):
            places[name] = start
            start += int(size)
        self.assertEqual(installer.START, places)

    def test_every_case_is_described_and_has_a_known_beginning(self):
        listed = re.findall(r"^    ([a-z]+)  +[A-Z]", installer.__doc__, re.M)
        self.assertEqual(listed, list(installer.CASES))
        self.assertLessEqual(set(installer.EMPTY), set(installer.CASES))

    def test_a_disk_is_changed_only_where_the_test_says(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "disk.raw")
            path.write_bytes(bytes(100))
            disk = installer.Disk(path, "nvme")
            disk.flip(40)
            disk.write(50, b"ab")
            self.assertEqual(path.read_bytes(), bytes(40) + b"\1" + bytes(9) + b"ab" + bytes(48))

    def test_a_difference_names_the_value(self):
        state = {"failed": [], "machine": "a"}
        installer.expect(state, failed=[], machine="a")
        with self.assertRaisesRegex(RuntimeError, r"machine is a, not b"):
            installer.expect(state, machine="b")

    def test_a_sound_system_has_its_own_partitions_and_is_checked(self):
        disk = installer.Disk(None, "sata")
        rows = {target: {"source": f"/dev/sda{number}", "options": "rw,nosuid,nodev"}
                for target, number in (("/var", 4), ("/home", 5))}
        state = {"mounts": rows, "check": ["0", "8000", "verity"], "failed": [], "account": "$y$",
                 "password": 1, "mode": "-rw-------", "log": ["system.journal"]}
        installer.is_sound(state, disk)
        for key, value in (("check", []), ("failed", ["x.service"]), ("password", 2),
                           ("mode", "-rw-r--r--"), ("log", []),
                           ("mounts", rows | {"/home": {"source": "/dev/sdb5", "options": "rw"}})):
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                installer.is_sound(state | {key: value}, disk)


class GuestTests(unittest.TestCase):
    def test_the_firmwares_list_has_its_own_order(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(installer_guest, "VARIABLES", Path(tmp)):
            def write(name, data):
                installer_guest.variable(name).write_bytes(struct.pack("<I", 7) + data)

            write("BootOrder", struct.pack("<HH", 0x000A, 0x0001))
            for number, name in (("000A", "SoftwareOS"), ("0001", "Other")):
                write(f"Boot{number}", bytes(6) + name.encode("utf-16-le") + b"\0\0" + b"\4\1")
            entries = installer_guest.entries()
            self.assertEqual(entries, [("000A", "SoftwareOS", "0401"), ("0001", "Other", "0401")])
            self.assertEqual(installer.entry({"firmware": entries}, "Other"), "0001")
            with patch.object(installer_guest, "look", return_value={}), \
                    patch.object(installer_guest.os, "sync"):
                installer_guest.answer("next", "000A")
            self.assertEqual(installer_guest.variable("BootNext").read_bytes(),
                             struct.pack("<IH", 7, 10))

    def test_mounts_below_others_are_found(self):
        tree = {"filesystems": [{"target": "/", "source": "softwareos", "children": [
            {"target": "/var", "source": "/dev/sda4", "children": [
                {"target": "/var/tmp", "source": "tmpfs"}]}]}]}
        with patch.object(installer_guest, "output", return_value=json.dumps(tree)):
            self.assertEqual({target: row["source"] for target, row in
                              installer_guest.mounts().items()},
                             {"/": "softwareos", "/var": "/dev/sda4", "/var/tmp": "tmpfs"})


if __name__ == "__main__":
    unittest.main()

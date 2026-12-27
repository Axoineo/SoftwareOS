# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""How the start file finds an installed system. Its own code runs with stand-ins for the kernel's
folders and for every program that needs a real disk."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

HOOK = Path(__file__).resolve().parents[2] / "profiles/live/start/hooks/softwareos-iso"
HASH = "0123456789abcdef" * 4
OLD, LOADER, STATE = ("fedcba98-7654-3210-fedc-ba9876543210",
                      "6ba7b810-9dad-11d1-80b4-00c04fd430c8",
                      "7d444840-9dc0-11d1-b245-5ffdce74fad2")
PARTS = {"esp": LOADER, "system-a": "01234567-89ab-cdef-0123-456789abcdef", "system-b": OLD,
         "state": STATE, "home": "886313e1-3b8a-5372-9b90-0c9aee199e5d"}
STAND_INS = """
getarg() { case "$1" in softwareos.system) echo %s;; softwareos.blocks) echo 1000;; esac; }
find_device() { echo "find $1"; device=/dev/nvme0n1p1; }
dmsetup() { printf 'dmsetup'; printf ' [%%s]' "$@"; echo; return ${broken:-0}; }
mount() { echo "mount $*"; }
stop() { echo "stop $1"; exit; }
""" % HASH


class InstalledStartTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.disk = self.root / "sys/devices/pci/nvme0n1"
        (self.root / "sys/class/block").mkdir(parents=True)
        (self.root / "new/etc").mkdir(parents=True)
        for number, (name, uuid) in enumerate(PARTS.items(), 1):
            part = self.disk / f"nvme0n1p{number}"
            part.mkdir(parents=True)
            (part / "uevent").write_text(f"DEVNAME={part.name}\nDEVTYPE=partition\nPARTN={number}\n"
                                         f"PARTUUID={uuid}\nPARTNAME={name}\n")
            (self.root / "sys/class/block" / part.name).symlink_to(part)
        variables = self.root / "sys/firmware/efi/efivars"
        variables.mkdir(parents=True)
        (variables / "LoaderDevicePartUUID-4a67b082-0a4c-41cf-b6c7-440b29bb8c4f").write_bytes(
            b"\6\0\0\0" + f"{LOADER.upper()}\0".encode("utf-16-le"))

    def run_hook(self, command):
        code = HOOK.read_text().replace("/sys/", f"{self.root}/sys/")
        result = subprocess.run(["bash", "-c", f"{code}\n{STAND_INS}\n{command}"], check=True,
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.stderr, "")
        return result.stdout.splitlines()

    def test_the_disk_of_the_loader_gives_the_system_with_the_hash(self):
        self.assertEqual(self.run_hook("open_disk; echo ${disk##*/}"), [
            f"find PARTUUID={LOADER}",
            "dmsetup [create] [softwareos] [--readonly] [--table] [0 8000 verity 1 "
            f"/dev/nvme0n1p2 /dev/nvme0n1p2         4096 4096 1000 1001 sha256 {HASH} -]",
            "mount -r -t erofs /dev/mapper/softwareos /system", "nvme0n1"])

    def test_a_late_disk_is_found_by_its_link(self):
        link = self.root / LOADER
        link.symlink_to("/dev/nvme0n1p1")
        found = self.run_hook(f"find_device() {{ device={link}; }}; open_disk; echo ${{disk##*/}}")
        self.assertEqual(found[-1], "nvme0n1")

    def test_another_system_or_a_damaged_one_does_not_start(self):
        self.assertEqual(self.run_hook("broken=1; open_disk")[-1],
                         "stop The system on the disk is damaged.")
        shutil.rmtree(self.disk / "nvme0n1p2")
        self.assertEqual(self.run_hook("open_disk")[-1],
                         "stop The disk has no system for its boot file.")

    def test_the_files_of_the_person_belong_to_the_same_disk(self):
        keep = f'disk={self.disk}; keep_files {self.root}/new'
        self.assertEqual(self.run_hook(keep), [])
        self.assertEqual((self.root / "new/etc/fstab").read_text().splitlines(), [
            f"/dev/nvme0n1p{number} {place} ext4 nosuid,nodev,errors=remount-ro 0 2"
            for number, place in ((4, "/var"), (5, "/home"))])
        self.assertEqual((self.root / "new/etc/machine-id").read_text(),
                         STATE.replace("-", "") + "\n")
        shutil.rmtree(self.disk / "nvme0n1p5")
        self.assertEqual(self.run_hook(keep), ["stop The disk has no place for your files."])


if __name__ == "__main__":
    unittest.main()

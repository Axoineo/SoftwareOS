# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise both D01 verdicts with synthetic logs and no hypervisor."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import boot
import installed_boot as vm


class InstalledBootTests(unittest.TestCase):
    def test_disposable_disk_and_no_cd_or_network(self):
        cmd = boot.qemu_command("/x,y.raw", "code", "private", "tcg", installed=True)
        self.assertIn("if=virtio,format=raw,snapshot=on,file=/x,,y.raw", cmd)
        self.assertIn("order=c,strict=on", cmd)
        self.assertNotIn("cdrom", " ".join(cmd))
        self.assertEqual(cmd[cmd.index("-nic") + 1], "none")

    def test_only_installed_guests_get_boot_options_from_the_firmware(self):
        key = "type=11,value=io.systemd.stub.kernel-cmdline-extra="
        for options in (boot.SERIAL, boot.SCREEN):
            cmd = boot.qemu_command("x.raw", "code", "private", "tcg", installed=True,
                                    options=options)
            value = cmd[cmd.index("-smbios") + 1]
            self.assertTrue(value.startswith(key))
            # QEMU reads a doubled comma as one.
            self.assertNotIn(",", value[len(key):].replace(",,", ""))
            self.assertEqual(value[len(key):].replace(",,", ","), options)
        # The last console is /dev/console, where systemd and the prompts write.
        self.assertTrue(boot.SERIAL.startswith("console=ttyS0,115200n8 loglevel"))
        self.assertIn("console=ttyS0,115200n8 console=tty0 ", boot.SCREEN)
        for usb in (False, True):
            self.assertNotIn("-smbios", boot.qemu_command("x", "code", "private", "tcg", usb=usb))

    def test_every_disk_type_is_the_only_disk_and_starts_first(self):
        for bus, devices in boot.BUSES.items():
            cmd = boot.qemu_command("/x,y.raw", "code", "private", "tcg", installed=True, bus=bus)
            pairs = list(zip(cmd, cmd[1:]))
            for device in devices:
                self.assertIn(("-device", device), pairs)
            disks = [word for flag, word in pairs if flag == "-drive" and "x,,y.raw" in word]
            self.assertEqual(len(disks), 1)
            self.assertIn("snapshot=on", disks[0])
            self.assertEqual("if=virtio" in disks[0], bus == "virtio")
            self.assertEqual(sum("bootindex=0" in word for word in cmd), bus != "virtio")

    def test_reject_bad_inputs_before_copy_or_vm(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(vm, "guest") as guest:
            path = Path(tmp) / "wrong.raw"
            path.write_bytes(b"tiny")
            link = Path(tmp) / "link.raw"
            link.symlink_to(path)
            for source, value in ((path, ""), (link, "a" * 64), (path, "a" * 64)):
                with self.assertRaises(ValueError):
                    vm.qualify(source, value, "kvm")
            guest.assert_not_called()

    def test_corruption_is_confined_to_verified_private_copy(self):
        # Scale down the layout to one MiB. Exercise the real copy, digest and bit flip.
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            path = Path(tmp) / "original.raw"
            original = bytes(vm.disk.MIB)
            path.write_bytes(original)
            path.chmod(0o444)
            tiny = vm.disk.Partition("system-a", 0, 1, vm.disk.LINUX, "fixture")
            observed = []

            def observe(folder, media, pair, accel, damaged):
                self.assertFalse(media.samefile(path))
                self.assertEqual(media.read_bytes(), original[:1024] + bytes([int(damaged)])
                                 + original[1025:])
                observed.append(damaged)

            with (patch.object(vm, "ROOT", Path(tmp)),
                  patch.object(boot, "firmware", return_value=(path, path)),
                  patch.object(vm.disk, "plan", return_value={"system-a": tiny}),
                  patch.object(vm.disk, "inspect_disk") as inspect,
                  patch.object(vm, "guest", side_effect=observe)):
                with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                    vm.qualify(path, "a" * 64, "tcg")
                inspect.assert_not_called()
                self.assertEqual(observed, [])
                vm.qualify(path, boot.digest(path), "tcg")
                self.assertEqual(observed, [False, True])
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(path.stat().st_mode & 0o777, 0o444)

    def test_clean_and_damaged_proofs_are_exclusive(self):
        start = b"Booting initrd\nIntegrity Protection Setup for root\n"
        corruption = b"device-mapper: verity: 252:2: data block 0 is corrupted\n"
        panic = b"Kernel panic - not syncing: dm-verity device corrupted"
        clean = start + b"/ /dev/mapper/root ext4 ro,relatime\n" + vm.PASS + b"\nreboot: Power down"
        damaged = start + corruption + panic
        vm.check_log(clean, False)
        vm.check_log(damaged, True)
        for log in (b"", vm.PASS, damaged, clean + panic, clean + b"login:", clean + corruption):
            with self.subTest(log=log), self.assertRaises(ValueError):
                vm.check_log(log, False)
        for log in (clean, damaged + vm.PASS, start + panic, start + corruption,
                    start + panic + corruption, start + corruption + b"Kernel panic",
                    damaged.replace(b"block 0", b"block 1")):
            with self.subTest(log=log), self.assertRaises(ValueError):
                vm.check_log(log, True)

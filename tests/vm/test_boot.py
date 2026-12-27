# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check the boot helper without real firmware, downloads or guests."""
from argparse import Namespace
from contextlib import chdir, redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import boot


class BootTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_firmware_requires_a_pair_of_compatible_sizes(self):
        rom, nvram = self.root / "code", self.root / "vars"
        rom.write_bytes(bytes(3653632))
        nvram.write_bytes(bytes(540672))
        with patch.object(boot, "FIRMWARE", [(rom, nvram)]):
            self.assertEqual(boot.firmware(None, None), (rom, nvram))
        with self.assertRaises(ValueError):
            boot.firmware(rom, None)
        nvram.write_bytes(bytes(131072))
        with self.assertRaises(ValueError):
            boot.firmware(rom, nvram)

    def test_iso_integrity_before_execution(self):
        media = self.root / "test.iso"
        media.write_bytes(b"original")
        sha = boot.digest(media)
        self.assertEqual(boot.verify_iso(media, sha), sha)
        media.write_bytes(b"changed")
        for invalid in (sha, "", "x" * 64):
            with self.assertRaises(ValueError):
                boot.verify_iso(media, invalid)
        with self.assertRaises(ValueError):
            boot.verify_iso(self.root, sha)

    def test_only_private_nvram_is_writable(self):
        args = boot.qemu_command("/test,media.iso", "rom", "private", "tcg")
        drives = [args[i + 1] for i, value in enumerate(args) if value == "-drive"]
        self.assertEqual(len(drives), 3)
        self.assertIn("readonly=on", drives[0])
        self.assertIn("unit=1,format=raw,file=private", drives[1])
        self.assertIn("media=cdrom,format=raw,readonly=on,file=/test,,media.iso", drives[2])
        self.assertEqual(args[args.index("-nic") + 1], "none")
        self.assertEqual(args[args.index("-monitor") + 1], "none")
        self.assertNotIn("-kernel", args)

    def test_private_disks_can_be_written_and_an_image_cannot(self):
        disks = [("/a,b/one.raw", "nvme"), ("two.raw", "sata"), ("three.raw", "usb")]
        args = boot.qemu_command("medium.raw", "rom", "private", "tcg", usb=True, disks=disks)
        words = [args[i + 1] for i, value in enumerate(args) if value in ("-drive", "-device")]
        self.assertIn("if=none,id=stick,format=raw,readonly=on,file=medium.raw", words)
        own = [word for word in words if "id=disk" in word]
        self.assertEqual(own[::2], [f"if=none,id=disk{number},format=raw,discard=unmap,"
                                    f"detect-zeroes=unmap,file={name}" for number, name in
                                    enumerate(("/a,,b/one.raw", "two.raw", "three.raw"))])
        self.assertEqual(own[1::2], ["nvme,id=disk0,drive=disk0,serial=disk0",
                                     "ide-hd,id=disk1,drive=disk1,serial=disk1",
                                     "usb-storage,bus=xhci.0,id=disk2,drive=disk2,serial=disk2"])
        self.assertNotIn("/dev/", " ".join(map(str, args)))
        self.assertEqual(args[args.index("-nic") + 1], "none")
        # Without the image the firmware can only choose a disk. It gets the kernel's options.
        alone = boot.qemu_command(None, "rom", "private", "kvm", disks=disks[:1], options="a,b")
        self.assertNotIn("stick", " ".join(map(str, alone)))
        self.assertIn("type=11,value=io.systemd.stub.kernel-cmdline-extra=a,,b", alone)
        self.assertIn("kvm,kernel-irqchip=split", alone)
        with self.assertRaisesRegex(ValueError, "nothing to start from"):
            boot.qemu_command(None, "rom", "private", "tcg")

    def observe(self, output, **options):
        """What observe() makes of a guest that sends this and then waits."""
        program = f"import sys, time; sys.stdout.buffer.write({output!r}); sys.stdout.flush(); time.sleep(9)"
        with subprocess.Popen([sys.executable, "-c", program], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE) as proc:
            try:
                return boot.observe(proc, io.BytesIO(), 1.5, **options)
            finally:
                proc.terminate()

    def test_an_installed_disk_starts_without_a_menu(self):
        login = b"\r\nSoftwareOS 1.0 (ttyS0)\r\n\r\nsoftwareos login: "
        self.observe(boot.LOADER + b" Boot0005" + login, installed=True)
        with self.assertRaisesRegex(TimeoutError, "serial login"):
            self.observe(boot.LOADER + b" Boot0005", installed=True)
        # A disk that cannot start is a result as well, if the test expects it.
        self.observe(b"No bootable option", installed=True, goal=b"No bootable option")
        with self.assertRaisesRegex(RuntimeError, "guest failed"):
            self.observe(boot.LOADER + login, installed=True, goal=b"damaged", fatal=(b"login:",))

    def test_success_and_failure_evidence(self):
        media = self.root / "test.iso"
        media.write_bytes(b"offline fixture")
        rom, nvram = self.root / "code", self.root / "template"
        rom.write_bytes(bytes(3653632))
        nvram.write_bytes(bytes(540672))
        args = Namespace(iso=media, sha256=boot.digest(media), code=rom, vars=nvram, accel="tcg",
                         timeout=3)
        # Simulate the guest's side of the serial channel with ordinary pipes.
        guest = f"""
import sys
def send(data):
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()
send({boot.LOADER!r})
assert sys.stdin.buffer.read(1) == b'\\x1b'
send({boot.MENU!r})
while (key := sys.stdin.buffer.read(1)) == b'\\x1b':
    pass
assert key == b'e'
send({boot.ENTRY!r})
assert sys.stdin.buffer.read({len(boot.edit())}) == {boot.edit()!r}
send(b'Linux version 7.3.8\\nSoftwareOS (ttyS0)\\r\\nhost login: ')
"""
        with (
            chdir(self.root),
            redirect_stdout(io.StringIO()),
            patch.object(boot, "qemu_command") as command,
            patch.object(boot, "KEY_DELAY", 0),
            patch.object(boot, "SCREEN_DELAY", 0),
        ):
            command.return_value = [sys.executable, "-c", guest]
            boot.run(args)
            command.return_value = [sys.executable, "-c", "print('Kernel panic')"]
            with self.assertRaises(RuntimeError):
                boot.run(args)
        reports = [json.loads(p.read_text()) for p in self.root.glob("out/b02/run-*/report.json")]
        self.assertCountEqual([r["status"] for r in reports], ["passed", "failed"])
        self.assertEqual(nvram.read_bytes(), bytes(540672))

    def test_silent_or_early_exit_is_not_success(self):
        for code, error in [("print('login:')", RuntimeError), ("import time;time.sleep(1)", TimeoutError)]:
            with self.subTest(code=code), subprocess.Popen(
                [sys.executable, "-c", code], stdout=subprocess.PIPE
            ) as proc:
                try:
                    with self.assertRaises(error):
                        boot.observe(proc, io.BytesIO(), 0.35)
                finally:
                    proc.terminate()

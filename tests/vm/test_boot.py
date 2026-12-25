# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Unprivileged B01 checks. No real firmware, downloads or VMs required."""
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

BOOTSTRAP = Path(__file__).resolve().parents[2] / "build/bootstrap"


class BaselineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_profile_checks_do_not_execute_shell(self):
        (self.root / "grub").mkdir()
        (self.root / "grub/grub.cfg").write_text(
            "if serial --unit=0; then\n"
            "linux /arch/boot/x86_64/vmlinuz-linux archisobasedir=arch\n"
            "initrd /arch/boot/x86_64/initramfs-linux.img\n"
        )
        (self.root / "packages.x86_64").write_text("linux\nmkinitcpio-archiso\n")
        for modes, ok in [("'bios.syslinux'\n 'uefi.grub'", True),
                          ("'bios.syslinux'", False), ("'uefi-ia32.grub.eltorito'", False),
                          ("'uefi.systemd-boot'", False)]:
            with self.subTest(modes=modes):
                (self.root / "profiledef.sh").write_text(f"touch unexpected\nbootmodes=({modes})\n")
                result = subprocess.run(
                    [sys.executable, BOOTSTRAP, "--check", self.root],
                    cwd=self.root, capture_output=True,
                )
                self.assertEqual(result.returncode == 0, ok, result.stderr)
                self.assertFalse((self.root / "unexpected").exists())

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

    def test_success_and_failure_evidence(self):
        media = {name: self.root / f"{name}.iso" for name in ("archlinux-test", "softwareos-test")}
        for path in media.values():
            path.write_bytes(b"offline fixture")
        rom, nvram = self.root / "code", self.root / "template"
        rom.write_bytes(bytes(3653632))
        nvram.write_bytes(bytes(540672))
        checksum = boot.digest(media["softwareos-test"])

        def run(name):
            boot.run(Namespace(iso=media[name], sha256=checksum, code=rom, vars=nvram, accel="tcg",
                               timeout=3))

        # Simulate the guest's side of the serial channel with ordinary pipes.
        guest = """
import sys
def send(data):
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()
send(loader)
key = sys.stdin.buffer.read(1) if hidden else b''
assert key == (b'\\x1b' if hidden else b'')
send(menu)
while (key := sys.stdin.buffer.read(1)) == b'\\x1b' and hidden:
    pass
assert key == b'e'
send(entry)
assert sys.stdin.buffer.read(len(edit)) == edit
send(b'Linux version 7.3.8\\n' + issue + b'\\r\\nhost login: ')
"""
        with (
            chdir(self.root),
            redirect_stdout(io.StringIO()),
            patch.object(boot, "qemu_command") as command,
            patch.object(boot, "KEY_DELAY", 0),
            patch.object(boot, "SCREEN_DELAY", 0),
        ):
            # Only the menu of SoftwareOS is hidden. Esc would leave the other one.
            for name, system, issue in (("archlinux-test", "Arch Linux", b"Arch Linux 7.3.8 (ttyS0)"),
                                        ("softwareos-test", "SoftwareOS", b"SoftwareOS (ttyS0)")):
                menu, entry, _ = boot.MENUS[system]
                command.return_value = [
                    sys.executable, "-c", f"menu, entry, issue = {menu!r}, {entry!r}, {issue!r}\n"
                    f"loader, hidden = {boot.LOADER!r}, {system == 'SoftwareOS'}\n"
                    f"edit = {boot.edit(system)!r}\n" + guest
                ]
                run(name)
            command.return_value = [sys.executable, "-c", "print('Kernel panic')"]
            with self.assertRaises(RuntimeError):
                run("softwareos-test")
        reports = [json.loads(p.read_text()) for p in self.root.glob("out/b0?/run-*/report.json")]
        self.assertCountEqual([r["status"] for r in reports], ["passed", "passed", "failed"])
        self.assertCountEqual([r.get("system") for r in reports], ["Arch Linux", "SoftwareOS", None])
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

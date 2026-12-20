# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check the hardening probe's verdicts and recovery runner without a VM."""
from contextlib import ExitStack
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import boot
import hardening

GOOD = "\n".join([
    "[network]", "[ssh]", "[units]", "dbus.socket", "getty@tty1.service", "[failed]",
    "[sessions]", "live seat0", "live -", "[processes]", "root ? systemd",
    "root tty1 login", "root ttyS0 agetty", "live tty1 softwareos-sele", "[setid]", "[sysctl]",
    *(f"{key} = {value}" for key, value in hardening.EXPECTED_SYSCTL.items()),
    "[tty]", "live 620", "[live]", "control allowed",
    *(f"{name} denied" for name in hardening.DENIED),
    "[sampler]", *(f"{name} allowed" for name in hardening.ALLOWED[1:]), "[end]",
])


class HardeningTests(unittest.TestCase):
    def test_expected_report_passes(self):
        self.assertEqual(hardening.evaluate(GOOD), [])

    def test_each_regression_is_reported(self):
        for old, new, expected in [
            ("[network]", "[network]\nudp UNCONN 0 0 0.0.0.0:5353 0.0.0.0:*", "listener udp"),
            ("[network]", "[network]\nv_str LISTEN 0 0 *:22 *:*", "listener v_str"),
            ("[ssh]", "[ssh]\n/run/ssh-unix-local", "SSH"),
            ("dbus.socket", "qemu-guest-agent.service", "active unit qemu"),
            ("[failed]", "[failed]\nx.service", "failed unit"),
            ("live seat0", "root seat0", "unexpected sessions"),
            ("root tty1 login", "root tty9 sh", "root process sh"),
            ("root tty1 login", "root tty2 agetty", "login prompt on tty2"),
            ("root tty1 login", "live tty1 bash", "shell bash"),
            ("live tty1 softwareos-sele", "live tty2 other", "selector is not"),
            ("[setid]", "[setid]\n/usr/bin/sudo", "set-ID"),
            ("kptr_restrict = 2", "kptr_restrict = 0", "kptr_restrict"),
            ("live 620", "live 666", "tty1 permissions"),
            ("sudo denied", "sudo allowed", "sudo allowed"),
            ("read-disk denied\n", "", "read-disk missing"),
            ("cgroup allowed", "cgroup denied", "cgroup denied"),
            ("[end]", "", "incomplete"),
        ]:
            with self.subTest(new=new):
                self.assertIn(old, GOOD)
                problems = hardening.evaluate(GOOD.replace(old, new, 1))
                self.assertTrue(any(expected in p for p in problems), problems)

    def run_guest(self, after):
        options, goal = hardening.RECOVERY["missing-media"]
        program = f"""
import sys
def send(data):
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()
send(b'SoftwareOS (x86_64, UEFI)')
sys.stdin.buffer.read(1)
send(b'linux /arch/boot/x86_64/vmlinuz-linux initramfs-linux.img')
edit = {boot.EDIT[:-1] + options + boot.EDIT[-1:]!r}
assert sys.stdin.buffer.read(len(edit)) == edit
send(b'Linux version 7\\n')
{after.format(goal=goal)}
"""
        with ExitStack() as stack:
            folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            for name in ("KEY_DELAY", "SCREEN_DELAY"):
                stack.enter_context(patch.object(boot, name, 0))
            hardening.guest([sys.executable, "-c", program], folder, options, goal, 5, restart=True)

    def test_recovery_must_restart_without_running_input(self):
        self.run_guest("send(b'audit: pid=1 uid=0 auid=1\\n'); send({goal!r}); assert sys.stdin.buffer.read(3) == b'id\\r'")
        for after in ("send(b'[rootfs ]# ')", "send(b'Kernel panic')",
                      "send({goal!r}); sys.stdin.buffer.read(3); send(b'uid=0(root)')"):
            with self.subTest(after=after), self.assertRaises(RuntimeError):
                self.run_guest(after)

    def test_only_a_stall_before_the_iso_loads_is_retried(self):
        for serial, calls in ((b"\x1b[2J", 3), (b"BdsDxe: loading Boot0002", 1)):
            with self.subTest(serial=serial), tempfile.TemporaryDirectory() as tmp:
                def stall(_name, _iso, _pair, folder, _accel):
                    (folder / "serial.log").write_bytes(serial)
                    raise TimeoutError("no UEFI menu")
                with patch.object(hardening, "scenario", side_effect=stall) as run, \
                        patch("builtins.print"), self.assertRaises((TimeoutError, RuntimeError)):
                    hardening.attempts("live", None, None, Path(tmp), "kvm")
                self.assertEqual(run.call_count, calls)

    def test_probe_is_never_part_of_the_image(self):
        root = Path(__file__).resolve().parents[2]
        for path in [root / "build/image.py", *(root / "profiles").rglob("*")]:
            if path.is_file():
                self.assertNotIn("probe", path.read_text(), path)
        subprocess.run(["sh", "-n", hardening.PROBE], check=True)


if __name__ == "__main__":
    unittest.main()

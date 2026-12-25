# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check the hardening probe's verdicts and recovery runner without a VM."""
from contextlib import ExitStack
import os
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

import boot
import hardening
import probe

GOOD = "\n".join([
    "[network]", "[ssh]", "[units]", "dbus.socket", "getty@tty1.service", "[failed]",
    "[sessions]", "live seat0", "live -", "[processes]", "root ? systemd",
    "root tty1 login", "root ttyS0 agetty", "live tty1 softwareos-sele", "[setid]", "[sysctl]",
    *(f"{key} = {value}" for key, value in hardening.EXPECTED_SYSCTL.items()),
    "[tty]", "live 620", "[live]", "control allowed",
    *(f"{name} denied" for name in hardening.DENIED),
    "[sampler]", *(f"{name} allowed" for name in hardening.ALLOWED[1:]), "[end]",
])


class ProbeTests(unittest.TestCase):
    """What the probe reads from the kernel's own lists, with small samples of them."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def test_only_sockets_that_take_something_are_listeners(self):
        head = "  sl  local_address rem_address   st tx_queue rx_queue\n"
        (self.folder / "tcp").write_text(
            head + "   0: 00000000:0016 00000000:0000 0A 0:0\n   1: 0100007F:B291 0100007F:0050 01 0:0\n")
        (self.folder / "udp6").write_text(head + "  9: 0000:14E9 0000:0000 07 0:0\n")
        (self.folder / "packet").write_text("sk RefCnt Type\n0000 3 2\n")
        self.assertEqual(list(probe.listeners(self.folder)),
                         ["tcp 00000000:0016", "udp6 0000:14E9", "packet 0000 3 2"])

    def test_processes_have_a_user_a_terminal_and_a_program(self):
        for number, program, terminal in (("7", "a (b) c", 1025), ("8", "agetty", 0)):
            (self.folder / number).mkdir()
            (self.folder / number / "stat").write_text(f"{number} ({program}) S 1 7 7 {terminal} -1 4\n")
        user = probe.user_name(self.folder.stat().st_uid)
        self.assertEqual(sorted(probe.processes({1025: "tty1"}, self.folder)),
                         [f"{user} ? agetty", f"{user} tty1 a (b) c"])

    def test_a_server_for_the_host_of_a_virtual_pc_is_found(self):
        try:
            server = socket.socket(socket.AF_VSOCK, socket.SOCK_STREAM)
        except OSError:
            self.skipTest("this kernel has no such sockets")
        with server:
            server.bind((socket.VMADDR_CID_ANY, socket.VMADDR_PORT_ANY))
            server.listen(1)
            self.assertIn(f"vsock port {server.getsockname()[1]}", list(probe.vsock_listeners()))

    def test_only_programs_with_more_rights_are_privileged(self):
        for name, mode in (("plain", 0o755), ("sudo", 0o4755), ("write", 0o2755)):
            (self.folder / name).touch()
            (self.folder / name).chmod(mode)
        self.assertEqual(sorted(probe.privileged(str(self.folder))),
                         [str(self.folder / name) for name in ("sudo", "write")])

    def test_the_report_has_every_part_that_the_verdict_reads(self):
        with patch.object(probe, "output", return_value=[]), \
                patch.object(probe, "privileged", return_value=[]), \
                patch.object(probe, "processes", return_value=[]), \
                patch.object(probe.os, "stat", return_value=os.stat("/")), \
                patch.object(probe, "attempt", side_effect=lambda name, *_: f"{name} denied"), \
                patch.object(probe.Path, "read_text", return_value="0\n"):
            parts = {name: list(rows) for name, rows in probe.report()}
        self.assertEqual(set(parts) | {"end"}, set(hardening.sections(GOOD)))
        names = {row.split()[0] for name in ("live", "sampler") for row in parts[name]}
        self.assertEqual(names, {*hardening.DENIED, *hardening.ALLOWED})
        self.assertEqual({row.split()[0] for row in parts["sysctl"]}, set(hardening.EXPECTED_SYSCTL))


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
send({boot.MENU!r})
sys.stdin.buffer.read(1)
send({boot.ENTRY!r})
edit = {boot.edit(options)!r}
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
                self.assertNotRegex(path.read_text(), r"probe\.py|softwareos[.-]probe", path)


if __name__ == "__main__":
    unittest.main()

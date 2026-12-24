# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""D03 integration checks without a guest, real user profile or login."""
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / folder) for folder in ("build", "tests/vm", "profiles/installed/state")]
import boot
import disk
import identity
import installed
import login
import preferences


class LoginTests(unittest.TestCase):
    def test_first_boot_prompt_retries_invalid_input_and_mismatched_confirmation(self):
        valid = "a longer test value"
        answers = ["short", "a" * 129, "b" * 127 + "é", "invalid:password",
                   "line break\ninside", valid, "does not match", valid, valid]
        with patch.object(identity.getpass, "getpass", side_effect=answers) as ask, \
                patch.object(identity.warnings, "simplefilter"), patch("builtins.print"):
            self.assertEqual(identity.password(), valid)
            self.assertEqual(ask.call_count, len(answers))

    def test_no_key_ends_the_first_boot_setup(self):
        """Login needs this service, so a key that ended it would leave no way in."""
        valid = "a longer test value"
        with patch.object(identity.getpass, "getpass", side_effect=[EOFError, valid, EOFError,
                                                                    valid, valid]) as ask, \
                patch.object(identity.warnings, "simplefilter"), patch("builtins.print"), \
                patch.object(identity.time, "sleep") as sleep:
            self.assertEqual(identity.password(), valid)
            self.assertEqual(ask.call_count, 5)
            self.assertEqual(sleep.call_count, 2)  # A closed terminal must not spin.
        with patch.object(identity, "provision"), patch.object(os, "umask"), \
                patch.object(identity.signal, "signal") as ignore:
            identity.main()
        self.assertEqual({call.args for call in ignore.call_args_list},
                         {(key, signal.SIG_IGN) for key in (signal.SIGINT, signal.SIGQUIT,
                                                            signal.SIGTSTP)})

    def test_screen_says_why_there_is_no_login(self):
        command = subprocess.CalledProcessError(1, ["/usr/bin/chpasswd", "--root", "/run/secret"])
        for error, reason in (
                (RuntimeError("This disk was set up on another computer."),
                 "This disk was set up on another computer."),
                (OSError(28, "No space left on device", "/var/lib/secret"),
                 "No space left on device."),
                (OSError("/run/secret"), "A system command failed."),
                (command, "A system command failed."),
                (subprocess.TimeoutExpired("/run/secret", 5), "A system command failed."),
                (ValueError("/run/secret"), "A system command failed.")):
            with self.subTest(error=error), \
                    patch.object(identity, "provision", side_effect=error), \
                    patch.object(os, "umask"), patch.object(identity.signal, "signal"), \
                    redirect_stdout(io.StringIO()) as output:
                with self.assertRaises(type(error)) as raised:  # systemd must see the failure.
                    identity.main()
                self.assertIs(raised.exception, error)
                self.assertEqual(output.getvalue().splitlines(), [
                    "", "SoftwareOS could not prepare the account on this disk.", reason,
                    "Your files were not changed. Press the power button to switch off."])

    def test_reboot_requires_same_machine_and_does_not_reenroll(self):
        with tempfile.TemporaryDirectory() as tmp:
            account = Path(tmp) / "account"
            account.mkdir()
            saved = account / "machine-id"
            saved.write_text("a" * 32 + "\n")
            original = Path.read_text

            def read(path):
                if str(path) == "/proc/cmdline":
                    return "ro softwareos.login"
                if str(path) == "/etc/machine-id":
                    return "a" * 32
                self.assertEqual(path, saved)
                return original(path)

            with patch.object(identity, "STATE", account), patch.object(Path, "read_text", read), \
                    patch.object(identity, "connected_twice", return_value=False), \
                    patch.object(os, "geteuid", return_value=0), patch.object(os, "isatty", return_value=True), \
                    patch.object(os.path, "ismount", return_value=True), patch.object(identity, "password") as ask, \
                    patch.object(identity.subprocess, "run") as run:
                identity.provision()
                run.assert_called_once_with(["/usr/bin/mount", "--bind", "-o", "ro",
                                             account / "shadow", "/etc/shadow"], check=True)
                run.reset_mock()
                saved.write_text("b" * 32)
                with self.assertRaisesRegex(RuntimeError, "set up on another computer"):
                    identity.provision()
                ask.assert_not_called()
                run.assert_not_called()

    def test_installed_account_uses_explicit_console_login(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp)
            etc = tree / "etc"
            units = etc / "systemd/system"
            drop = units / "getty@tty1.service.d"
            live = drop / "selector.conf"
            enabled = units / "getty.target.wants/getty@tty1.service"
            binary = tree / "target/release/softwareos-selector"
            for path in (live, enabled, etc / "mkinitcpio.conf.d/archiso.conf", binary):
                path.parent.mkdir(parents=True)
                path.touch()
            (tree / "usr/lib/softwareos").mkdir(parents=True)
            (tree / "usr/bin").mkdir()
            (etc / "shadow").write_text("root:!:\nlive:!:\n")
            passwd = etc / "passwd"
            passwd.write_text("live:x:1000:1000:SoftwareOS Live:/home/live:/usr/bin/softwareos-selector\n")
            with patch.object(installed, "ROOT", tree), patch.object(installed, "live_manifests", return_value=[]):
                installed.configure(tree, disk.plan(disk.MIN_MIB), login=True)
            self.assertFalse(live.exists())
            self.assertTrue(enabled.exists())
            self.assertIn("Requires=softwareos-identity.service", (drop / "login.conf").read_text())
            self.assertIn("StartLimitIntervalSec=0", (drop / "login.conf").read_text())
            self.assertFalse((units / "softwareos-storage-check.service").exists())
            self.assertIn("/var/lib/pacman none bind,ro ", (etc / "fstab").read_text())
            self.assertIn("size=256M", (etc / "fstab").read_text())
            self.assertEqual((etc / "shadow").read_text(), "root:!:\nlive:!:\n")
            shell = "/usr/lib/softwareos/state/login.py"
            self.assertTrue(passwd.read_text().endswith(":" + shell + "\n"))
            self.assertIn(shell, (etc / "shells").read_text().splitlines())
            self.assertEqual((tree / shell[1:]).stat().st_mode & 0o777, 0o755)
            module = tree / "usr/lib/softwareos/state/preferences.py"
            self.assertEqual(module.stat().st_mode & 0o777, 0o644)
            self.assertEqual(module.read_bytes(), Path(preferences.__file__).read_bytes())

    def test_storage_probe_and_login_are_mutually_exclusive(self):
        parts = disk.plan(disk.MIN_MIB)
        for use_login in (False, True):
            args = installed.command_line(parts, "a" * 64, login=use_login).split()
            self.assertEqual("softwareos.login" in args, use_login)
            self.assertEqual("systemd.machine_id=firmware" in args, use_login)
            self.assertEqual("softwareos.storage-check" in args, not use_login)
            self.assertIn("root=/dev/mapper/root", args)

    def test_only_installed_test_target_opts_in_to_writes(self):
        args = ("fresh.raw", "code", "vars", "tcg")
        with self.assertRaises(ValueError):
            boot.qemu_command(*args, persistent=True)
        for write in (False, True):
            for bus in boot.BUSES:
                cmd = boot.qemu_command(*args, installed=True, persistent=write, bus=bus)
                self.assertIn("snapshot=off" if write else "snapshot=on", cmd[-1])
                self.assertEqual(cmd[cmd.index("-nic") + 1], "none")

    def test_ensure_once_before_selector_as_console_account(self):
        with patch.object(os, "getuid", return_value=1000), patch.object(os, "geteuid", return_value=1000), \
                patch.object(os, "ttyname", return_value="/dev/tty1"), patch.object(os, "execv") as launch, \
                patch.dict(os.environ, clear=True), patch.object(sys, "path", sys.path.copy()), \
                patch.object(preferences.Store, "ensure") as ensure:
            ensure.return_value = preferences.result("storage-full", "", preferences.empty())
            login.main()
            ensure.assert_called_once_with()
            self.assertIn("Storage full", os.environ["SOFTWAREOS_NOTICE"])
            launch.assert_called_once_with("/usr/bin/softwareos-selector", ["softwareos-selector"])

    def test_wrong_account_or_console_never_touches_settings(self):
        for uid, tty in [(0, "/dev/tty1"), (1000, "/dev/tty2")]:
            with patch.object(os, "getuid", return_value=uid), patch.object(os, "geteuid", return_value=uid), \
                    patch.object(os, "ttyname", return_value=tty), patch.object(preferences, "Store") as store:
                with self.assertRaises(SystemExit):
                    login.main()
                store.assert_not_called()

    def test_untrusted_settings_cannot_supply_commands_or_terminal_content(self):
        document = preferences.empty()
        document["applications"] = {name: {"pinned": True}
                                    for name in ("sample_editor", "absent", "a b", "\x1b[2J")}
        document["applications"]["viewer"] = {"pinned": 1}
        document["values"]["selector.order"] = "name\x1b[2J"
        for status in ("read-only", "storage-full", "newer-schema", "unsafe", "busy", "failed", "ok"):
            result = preferences.result(status, "\x1b[2J", document, actions=["quarantined"])
            env = login.hints(result, ["sample_editor", "a b", "viewer", "\x1b[2J"])
            self.assertEqual(env["SOFTWAREOS_ORDER"], "catalog")
            self.assertEqual(env["SOFTWAREOS_PINS"], "sample_editor")
            self.assertIn("Damaged", env["SOFTWAREOS_NOTICE"])
            self.assertNotIn("\x1b", env["SOFTWAREOS_NOTICE"])
            if status in login.NOTICES:
                self.assertIn(login.NOTICES[status], env["SOFTWAREOS_NOTICE"])

    def test_lock_or_document_writable_by_others_is_refused(self):
        for name in (preferences.LOCK, preferences.NAME):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                store = preferences.Store(tmp, allow_root=True)
                self.assertEqual(store.ensure()["status"], "ok")
                path = Path(tmp) / name
                before = path.read_bytes()
                path.chmod(0o620)
                self.assertEqual(store.update({"selector.order": "name"})["status"], "unsafe")
                self.assertEqual(path.read_bytes(), before)
                with path.open("rb") as stream, patch.object(os, "geteuid", return_value=os.geteuid() + 1):
                    path.chmod(0o600)
                    with self.assertRaises(preferences.StateError):
                        preferences._managed_file(stream.fileno(), name)

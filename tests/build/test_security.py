# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Negative tests for the live security policy. Uses temporary trees and no privileges."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import audit_live
import image
import inspect_iso

OVERLAY = image.PROFILE / "airootfs"
KEY = "-----BEGIN OPENSSH PRIVATE KEY-----\n" + "A" * 70 + "\n"


class LiveRootTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # The checkout may be group-writable. Images get explicit modes from the builder.
        self.addCleanup(os.umask, os.umask(0o022))
        profile = Path(tmp.name)
        self.root = profile / "airootfs"
        shutil.copytree(OVERLAY, self.root, symlinks=True, copy_function=shutil.copyfile,
                        ignore=shutil.ignore_patterns("*.license"))
        for folder in [self.root, *(p for p in self.root.rglob("*") if p.is_dir())]:
            folder.chmod(0o755)
        for folder, names in (("system", image.MASKED_UNITS),
                              ("system-generators", image.MASKED_GENERATORS)):
            (self.root / "etc/systemd" / folder).mkdir(exist_ok=True)
            for name in names:
                (self.root / "etc/systemd" / folder / name).symlink_to("/dev/null")
        (profile / "profiledef.sh").touch()
        for name in image.SESSION_PROGRAMS:
            (profile / name).write_bytes(b"program")
        image.install_session(profile, profile)
        self.write("etc/machine-id", "uninitialized\n")
        for name in ("shadow", "gshadow"):
            (self.root / "etc" / name).chmod(0o400)

    def write(self, name, text="", mode=0o644):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            path.chmod(0o600)
        path.write_text(text)
        path.chmod(mode)
        return path

    def test_catalog_must_match_profile_exactly(self):
        expected = [manifest.name for manifest in image.live_manifests()]
        self.assertTrue(audit_live.catalog_matches(self.root, expected))
        self.assertFalse(audit_live.catalog_matches(self.root, []))
        extra = self.write("usr/share/softwareos/catalog/unexpected.toml")
        self.assertFalse(audit_live.catalog_matches(self.root, expected))
        extra.unlink()
        entry = extra.parent / expected[0]
        entry.unlink()
        self.assertFalse(audit_live.catalog_matches(self.root, expected))
        entry.symlink_to(image.live_manifests()[0])
        self.assertFalse(audit_live.catalog_matches(self.root, expected))

    def audit(self):
        return audit_live.audit(self.root, os.getuid())

    def rejects(self, expected):
        problems = self.audit()
        self.assertTrue(any(expected in p for p in problems), f"{expected!r} not in {problems}")

    def test_the_reviewed_overlay_passes(self):
        self.assertEqual(self.audit(), [])

    def test_caches_need_a_current_mark(self):
        marks = [self.write(f"{folder}/.updated") for folder in ("etc", "var")]
        cache = self.write("etc/ld.so.cache", "cache")
        self.write("var/lib/systemd/catalog/database", "cache")
        for path in (self.root / "usr", *marks):
            os.utime(path, (1000, 1000))
        self.assertEqual(list(audit_live.caches(self.root)), [])
        cache.write_text("")
        os.utime(marks[1], (999, 999))
        self.assertEqual(list(audit_live.caches(self.root)), [
            "missing cache /etc/ld.so.cache",
            "every start builds /var/lib/systemd/catalog/database again,"
            " because /var/.updated is missing or too old"])
        marks[0].unlink()
        self.assertEqual(len(list(audit_live.caches(self.root))), 3)

    def test_accounts_cannot_open_a_shell(self):
        passwd = (self.root / "etc/passwd").read_text()
        for text, expected in [
            (passwd.replace("root:/usr/bin/nologin", "root:/usr/bin/bash"), "root has login shell"),
            (passwd.replace(audit_live.SELECTOR, "/bin/sh"), "live has login shell"),
            (passwd + "extra:x:0:0::/:/usr/bin/nologin\n", "UID 0"),
            (passwd + "extra:x:1001:1001::/:\n", "extra has login shell"),
        ]:
            with self.subTest(expected=expected):
                self.write("etc/passwd", text)
                self.rejects(expected)

    def test_empty_or_set_passwords_and_admin_groups_fail(self):
        for shadow in ("root::14871::::::\n", "root:$y$j9T$abc:::::::\n"):
            self.write("etc/shadow", shadow, 0o400)
            self.rejects("root is not password locked")
        self.write("etc/shadow", "root:!:::::::\n", 0o644)
        self.rejects("etc/shadow is readable")
        self.write("etc/group", "root:x:0:root\nwheel:x:998:live\n")
        self.rejects("live belongs to group wheel")
        self.rejects("administrative group wheel")

    def test_every_mask_is_required(self):
        for folder, name in [("system", "sshd.service"), ("system", "debug-shell.service"),
                             ("system", "qemu-guest-agent.service"),
                             ("system-generators", "systemd-ssh-generator")]:
            with self.subTest(name=name):
                path = self.root / "etc/systemd" / folder / name
                path.unlink()
                self.rejects(f"{name} is not masked")
                path.symlink_to("/usr/lib/systemd/system/other")
                self.rejects(f"{name} is not masked")

    def test_new_listeners_timers_and_enabled_services_need_review(self):
        for name in ("etc/systemd/system/multi-user.target.wants/systemd-networkd.service",
                     "usr/lib/systemd/system/sockets.target.wants/new.socket",
                     "usr/lib/systemd/system/sysinit.target.requires/other.socket",
                     "usr/lib/systemd/system/timers.target.wants/new.timer"):
            with self.subTest(name=name):
                path = self.root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.symlink_to("../unit")
                self.rejects(f"unreviewed unit {path.name}")
                path.unlink()
        self.write("usr/lib/systemd/system/sysinit.target.wants/copy.service", "[Unit]\n")
        self.rejects("systemd ignores copy.service")

    def test_first_boot_presets_cannot_enable_services(self):
        name = "etc/systemd/system-preset/00-softwareos.preset"
        text = (self.root / name).read_text()
        vendor = "enable systemd-networkd.service\nenable systemd-resolved.service\n"
        self.write("usr/lib/systemd/system-preset/90-systemd.preset", vendor)
        self.assertEqual(self.audit(), [])
        self.write(name, vendor + text)
        self.rejects("unreviewed preset systemd-networkd.service")
        self.write(name, text.replace("disable *\n", ""))
        self.rejects("vendor presets can enable")
        self.write(name, text)
        self.write("usr/lib/systemd/system-preset/00-earlier.preset", vendor)
        self.rejects("vendor presets can enable")
        (self.root / name).unlink()
        self.rejects("vendor presets can enable")

    def test_serial_autologin_and_shell_overrides_fail(self):
        self.write("etc/systemd/system/serial-getty@.service.d/x.conf",
                   "[Service]\nExecStart=-/usr/bin/agetty --autologin root - linux\n")
        self.rejects("automatic login in")
        self.write("etc/systemd/system/emergency.service.d/recovery.conf",
                   "[Service]\nExecStart=\nExecStart=/usr/bin/bash\n")
        self.rejects("interactive shell in")
        self.rejects("emergency mode does not use")
        shutil.rmtree(self.root / "etc/systemd/system/rescue.service.d")
        self.rejects("rescue mode does not use")

    def test_privileged_programs_and_writable_system_files_fail(self):
        for mode, expected in [(0o4755, "set-ID program"), (0o2755, "set-ID program"),
                               (0o757, "world-writable"), (0o775, "exclusively writable")]:
            with self.subTest(mode=oct(mode)):
                self.write("usr/bin/tool", "x", mode)
                self.rejects(f"{expected} usr/bin/tool" if mode != 0o775 else expected)
        self.assertTrue(any("exclusively writable" in p
                            for p in audit_live.audit(self.root, os.getuid() + 1)))

    def test_only_listed_public_test_keys_pass_anywhere(self):
        body = "MHcCAQEEIA" + "Q" * 60
        key = f"-----BEGIN EC PRIVATE KEY-----\r\n{body[:64]}\r\n{body[64:]}\r\n-----END EC PRIVATE KEY-----"
        fingerprint, = audit_live.key_fingerprints(key.encode())
        # The same key written with escaped line breaks has the same fingerprint.
        escaped = '{"key": "' + key.replace("\r\n", "\\n") + '"}'
        self.assertEqual(list(audit_live.key_fingerprints(escaped.encode())), [fingerprint])
        self.write("usr/bin/sample_server", f"\0{key}\0")
        self.rejects("private key in usr/bin/sample_server")
        with patch.object(audit_live, "PUBLIC_TEST_KEYS", frozenset({fingerprint})):
            self.assertEqual(self.audit(), [])
            # A listed key passes in any file. A changed key or a second key still fails.
            self.write("opt/other/lib.so", f"{key}\0{key.replace('Q' * 8, 'R' * 8)}\0")
            self.rejects("private key in opt/other/lib.so")

    def test_pem_headers_beside_unrelated_base64_pass(self):
        # A TLS library keeps header constants near tables such as the base64 alphabet.
        alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
        self.write("usr/lib/libtls.so", "-----BEGIN EC PRIVATE KEY-----\0\0-----END RSA PRIVATE KEY-----"
                   f"\n\0\0-----BEGIN RSA PRIVATE KEY-----\n\0\0{alphabet}\0")
        self.assertEqual(self.audit(), [])

    def test_keys_and_credentials_fail_but_parser_constants_pass(self):
        self.write("usr/lib/parser.so", "-----BEGIN PRIVATE KEY-----\0 expected")
        self.assertEqual(self.audit(), [])
        for name, text in [
            ("etc/ssh/ssh_host_ed25519_key", "x"), ("home/live/.ssh/authorized_keys", "x"),
            ("usr/share/notes.txt", KEY), ("etc/credstore/login.noauth", "yes"),
            ("etc/pacman.d/gnupg/pubring.gpg", "x"), ("home/live/.bash_history", "x"),
            ("etc/machine-id", "0123456789abcdef0123456789abcdef\n"),
        ]:
            with self.subTest(name=name):
                path = self.write(name, text)
                self.assertTrue(self.audit())
                path.unlink()
                if name.startswith("etc/pacman.d/gnupg"):
                    path.parent.rmdir()
                if name == "etc/machine-id":
                    self.write(name, "uninitialized\n")
                self.assertEqual(self.audit(), [])


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_initramfs_needs_the_hook_before_all_others(self):
        hook = self.root / "hooks/softwareos-recovery"
        hook.parent.mkdir()
        config = self.root / "config"
        config.write_text('EARLYHOOKS="softwareos-recovery udev"\nHOOKS="udev archiso"\n')
        self.assertTrue(list(audit_live.initramfs(self.root)))
        shutil.copyfile(OVERLAY / "etc/initcpio/hooks/softwareos-recovery", hook)
        self.assertTrue(list(audit_live.initramfs(self.root)))  # init skips non-executable hooks
        hook.chmod(0o755)
        self.assertEqual(list(audit_live.initramfs(self.root)), [])
        config.write_text('EARLYHOOKS="udev softwareos-recovery"\n')
        self.assertTrue(list(audit_live.initramfs(self.root)))
        config.write_text('EARLYHOOKS="softwareos-recovery"\n')
        (self.root / "secret.txt").write_text(KEY)
        self.assertTrue(list(audit_live.initramfs(self.root)))

    def test_boot_failure_input_is_never_executed(self):
        marker = self.root / "executed"
        hook = (OVERLAY / "etc/initcpio/hooks/softwareos-recovery").read_text()
        console = self.root / "console"
        console.write_text(f"touch {marker}\n$(touch {marker})\n")
        script = ("launch_interactive_shell() { sh -i; }\nplymouth() { echo picture $*; }\n"
                  + hook.replace("</dev/console", f"<{console}").replace(">/dev/console", ">&1")
                  .replace("1>&1", "").replace("2>&1", "")
                  + '\nreboot() { echo "reboot $*"; exit 0; }\nlaunch_interactive_shell --exec\n')
        result = subprocess.run(["sh", "-c", script], capture_output=True, text=True, timeout=10)
        # The picture has to be gone before the text comes.
        self.assertTrue(result.stdout.startswith("picture --wait quit\n"), result)
        self.assertIn("could not start", result.stdout)
        self.assertTrue(result.stdout.endswith("reboot -f\n"), result)
        self.assertFalse(marker.exists())

    def test_service_recovery_names_the_failure_and_only_restarts(self):
        marker = self.root / "executed"
        text = (OVERLAY / "usr/lib/softwareos/recovery").read_text()
        self.assertIn("exec /usr/bin/systemctl --force reboot", text)
        failed = f"example.service loaded failed failed $(touch {marker}) %s"
        script = f"units() {{ echo '{failed}'; }}\n" + text.replace(
            "exec /usr/bin/systemctl", "echo systemctl").replace("/usr/bin/systemctl", "units")
        result = subprocess.run(["sh", "-c", script], input=f"; touch {marker}\n",
                                capture_output=True, text=True, timeout=10)
        self.assertIn(f"  example.service ($(touch {marker}) %s)\n", result.stdout)
        self.assertTrue(result.stdout.endswith("systemctl --force reboot\n"), result)
        self.assertFalse(marker.exists())

    def test_privilege_hook_removes_set_id_bits(self):
        hook = (OVERLAY / "etc/pacman.d/hooks/90-softwareos-privileges.hook").read_text()
        command = re.search(r"^Exec = (.*)$", hook, re.M)[1].split()
        for name, mode in (("usr/a", 0o4755), ("usr/b", 0o2755), ("opt/c", 0o6711), ("usr/d", 0o755)):
            path = self.root / name
            path.parent.mkdir(exist_ok=True)
            path.touch()
            path.chmod(mode)
        paths = {"/usr": str(self.root / "usr"), "/opt": str(self.root / "opt")}
        subprocess.run([paths.get(word, word) for word in command], check=True)
        self.assertEqual([(self.root / n).stat().st_mode & 0o7777
                          for n in ("usr/a", "usr/b", "opt/c", "usr/d")], [0o755, 0o755, 0o711, 0o755])

    def test_capability_hook_covers_every_package(self):
        hook = (OVERLAY / "etc/pacman.d/hooks/91-softwareos-capabilities.hook").read_text()
        lines = [s.strip() for s in hook.splitlines() if s.strip() and not s.startswith("#")]
        self.assertEqual(lines[:lines.index("[Action]")], [
            "[Trigger]", "Operation = Install", "Operation = Upgrade",
            "Type = Package", "Target = *"])
        self.assertIn("When = PostTransaction", lines)
        self.assertIn("Exec = /usr/lib/softwareos/drop-capabilities", lines)

    def test_capability_script_removes_them_from_any_program(self):
        if not all(shutil.which(tool) for tool in ("unshare", "getcap", "setcap")):
            self.skipTest("needs unshare and libcap tools")
        # Some CI runners forbid unprivileged user namespaces. The hook test above still runs.
        if subprocess.run(["unshare", "--map-root-user", "--", "true"],
                          capture_output=True, timeout=10).returncode:
            self.skipTest("this host does not allow unprivileged user namespaces")
        names = ("usr/bin/dumpcap", "usr/lib/other app/helper", "opt/vendor/tool", "usr/bin/plain")
        for name in names:
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).touch(mode=0o755)
        script = OVERLAY / "usr/lib/softwareos/drop-capabilities"
        # File capabilities need namespace root. The script removes them from every path.
        result = subprocess.run(
            ["unshare", "--map-root-user", "--", "sh", "-c",
             'for f in "$1/usr/bin/dumpcap" "$1/usr/lib/other app/helper" "$1/opt/vendor/tool"; do'
             ' setcap cap_net_raw,cap_dac_override+ep "$f" || exit 2; done;'
             ' sh "$2" "$1" && getcap -r "$1"', "sh", str(self.root), str(script)],
            capture_output=True, text=True, timeout=30)
        if result.returncode == 2:
            self.skipTest("this host cannot set file capabilities in a user namespace")
        self.assertEqual(result.returncode, 0, result.stderr)
        removed = sorted(line for line in result.stdout.splitlines() if line.startswith("removed"))
        self.assertEqual(removed, [f"removed file capabilities from /{n}" for n in sorted(names[:3])])
        self.assertNotIn("cap_", result.stdout.replace("removed file capabilities", ""))

    def test_boot_entries_cannot_request_a_shell(self):
        ok = b"linux /sos/boot/x86_64/vmlinuz-linux archisobasedir=sos archisosearchuuid=2026\n"
        self.assertEqual(list(audit_live.boot_menu(ok + b"initrd /initramfs-linux.img\n")), [])
        for option in (b"init=/bin/sh", b"break", b"break=premount", b"systemd.debug_shell",
                       b"systemd.unit=rescue.target", b"SYSTEMD_SULOGIN_FORCE=1", b"single"):
            for prefix in (b"linux /vmlinuz ", b"    start quiet "):
                self.assertTrue(list(audit_live.boot_menu(prefix + option)), option)

    def test_early_microcode_archive_is_skipped(self):
        def entry(name, data=b""):
            fields = [0, 0, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(name) + 1, 0]
            head = b"070701" + b"".join(b"%08X" % f for f in fields) + name + b"\0"
            head += bytes(-len(head) % 4)
            return head + data + bytes(-len(data) % 4)
        early = entry(b"early_cpio", b"1\n") + entry(b"TRAILER!!!")
        self.assertEqual(inspect_iso.main_archive(early + bytes(512) + b"main"), b"main")
        with self.assertRaises(ValueError):
            inspect_iso.main_archive(b"unexpected")


@unittest.skipUnless(shutil.which("bsdtar"), "needs libarchive's bsdtar")
class StartPictureTests(unittest.TestCase):
    """The builder's start picture and the audit that every image has to pass."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        shutil.copytree(OVERLAY, base / "airootfs", ignore=shutil.ignore_patterns("*.license"))
        self.live, self.early = base / "airootfs", base / "early"
        package = base / "package"
        spinner = package / "usr/share/plymouth/themes/spinner"
        spinner.mkdir(parents=True)
        for name in ("throbber-0001.png", "throbber-0002.png", "animation-0001.png", "bullet.png",
                     "entry.png", "lock.png", "watermark.png", "spinner.plymouth"):
            (spinner / name).write_text(f"package {name}")
        subprocess.run(["bsdtar", "-cf", base / "plymouth.tar", "-C", package, "usr"], check=True)
        image.start_picture(base, base / "plymouth.tar")
        self.theme = self.live / image.THEME
        for name in (image.THEME, "etc/plymouth"):
            shutil.copytree(self.live / name, self.early / name)
        (self.early / "config").write_text('HOOKS="udev plymouth archiso"\n')

    def audit(self):
        return list(audit_live.start_picture(self.live, self.early))

    def test_builder_takes_the_circle_and_no_other_logo(self):
        self.assertEqual({path.name for path in self.theme.iterdir()}, {
            "softwareos.plymouth", "watermark.png", "bgrt-fallback.png", "throbber-0001.png",
            "throbber-0002.png", "bullet.png", "entry.png", "lock.png"})
        self.assertNotIn(b"package", (self.theme / "watermark.png").read_bytes())
        self.assertEqual(self.audit(), [])

    def test_every_difference_is_named(self):
        for change, expected in (
            (lambda: (self.theme / "watermark.png").write_text("x"), "is not SoftwareOS's logo"),
            (lambda: (self.theme / "lock.png").unlink(), "has no lock.png"),
            (lambda: (self.early / image.THEME / "entry.png").unlink(), "another start picture"),
            (lambda: (self.early / "config").write_text('HOOKS="udev archiso"\n'), "does not show"),
            (lambda: (self.live / "etc/plymouth/plymouthd.conf").write_text(""),
             "plymouthd.conf in the system differs"),
            (lambda: (self.early / "usr/share/plymouth/themes/bgrt").mkdir(), "start theme bgrt"),
        ):
            with self.subTest(expected=expected):
                self.setUp()
                change()
                problems = self.audit()
                self.assertTrue(any(expected in p for p in problems), problems)


class CommandTests(unittest.TestCase):
    def test_product_code_starts_only_literal_programs(self):
        # Catalog data must never reach Command::new. The host-only example is separate.
        found = {}
        for path in sorted((image.ROOT / "crates").glob("*/src/**/*.rs")):
            if path.name == "tests.rs":
                continue
            source = path.read_text().split("#[cfg(test)]")[0]
            found[path.name] = re.findall(r"Command::new\(([^)]*)\)", source)
        commands = {argument for arguments in found.values() for argument in arguments}
        self.assertEqual(commands, {
            "PACMAN", '"/usr/bin/kill"', '"/usr/bin/labwc"', '"/usr/bin/loginctl"',
            '"/usr/bin/softwareos-window"', '"/usr/bin/stty"', '"/usr/bin/systemd-run"',
            '"/usr/bin/python3"', "app.executable"})
        # The installed selector can only use the isolated interpreter with the
        # reviewed preference writer. Catalog IDs follow the fixed command.
        self.assertEqual([name for name, args in found.items() if '"/usr/bin/python3"' in args],
                         ["settings.rs"])
        settings = (image.ROOT / "crates/selector/src/settings.rs").read_text()
        self.assertIn('const STORE: &str = "/usr/lib/softwareos/state/preferences.py";', settings)
        self.assertIn('cmd.args(["-IB", STORE, "set"])', settings)
        self.assertIn('cmd.args(["--app", id, "pinned", value])', settings)
        # Only the session program starts a registry entry, after the installed catalog,
        # ownership and availability checks. The registry is compiled from reviewed source.
        self.assertEqual([name for name, args in found.items() if "app.executable" in args],
                         ["softwareos-session.rs"])
        session = (image.ROOT / "crates/selector/src/bin/softwareos-session.rs").read_text()
        self.assertIn("softwareos_catalog::load()?", session)
        self.assertIn("if !entry.is_available()", session)
        self.assertLess(session.index("is_available"), session.index("Command::new(app.executable)"))
        catalog = (image.ROOT / "crates/catalog/src/lib.rs").read_text()
        self.assertIn('const PACMAN: &str = "/usr/bin/pacman";', catalog)

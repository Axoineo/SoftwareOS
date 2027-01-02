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

SYSTEM = image.PROFILE / "system"
START_HOOK = image.PROFILE / "start/hooks" / audit_live.START_HOOK
DROP_PRIVILEGES = image.ROOT / "build/drop-privileges.sh"
KEY = "-----BEGIN OPENSSH PRIVATE KEY-----\n" + "A" * 70 + "\n"


class LiveRootTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        programs = Path(tmp.name)
        self.root = programs / "system"
        image.prepare(self.root)
        for name in image.SESSION_PROGRAMS:
            (programs / name).write_bytes(b"program")
        image.install_session(self.root, programs, image.live_manifests())
        image.set_modes(self.root)
        self.write("etc/machine-id", "uninitialized\n")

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
        self.assertFalse(audit_live.catalog_matches(self.root, image.live_manifests(private=False)))
        extra = self.write("usr/share/softwareos/catalog/unexpected.toml")
        self.assertFalse(audit_live.catalog_matches(self.root, expected))
        extra.unlink()
        entry = extra.parent / expected[0]
        entry.unlink()
        self.assertFalse(audit_live.catalog_matches(self.root, expected))
        entry.symlink_to(image.live_manifests()[0])
        self.assertFalse(audit_live.catalog_matches(self.root, expected))
        for path in extra.parent.iterdir():
            path.unlink()
        self.assertTrue(audit_live.catalog_matches(self.root, []))
        extra.parent.rmdir()
        self.assertFalse(audit_live.catalog_matches(self.root, []))

    def test_a_new_service_on_the_system_bus_needs_a_review(self):
        folder = "usr/share/dbus-1/system-services"
        self.write(f"{folder}/org.freedesktop.login1.service", "[D-BUS Service]\n")
        self.assertEqual(self.audit(), [])
        self.write(f"{folder}/org.freedesktop.PolicyKit1.service", "[D-BUS Service]\n")
        self.rejects("unreviewed service org.freedesktop.PolicyKit1")

    def test_the_software_list_has_what_it_needs(self):
        for name in audit_live.SOFTWARE[1:]:
            self.write(name, "content")
        certificates = self.root / audit_live.SOFTWARE[0]
        certificates.parent.mkdir(parents=True, exist_ok=True)
        certificates.symlink_to("../../ca-certificates/extracted/tls-ca-bundle.pem")
        self.assertEqual(list(audit_live.software(self.root)),
                         [f"the software list needs /{audit_live.SOFTWARE[0]}"])
        self.write("etc/ca-certificates/extracted/tls-ca-bundle.pem", "content")
        self.assertEqual(list(audit_live.software(self.root)), [])
        (self.root / "usr/bin/flatpak").unlink()
        self.assertEqual(list(audit_live.software(self.root)), ["the software list needs /usr/bin/flatpak"])

    def audit(self):
        return audit_live.audit(self.root, os.getuid())

    def rejects(self, expected):
        problems = self.audit()
        self.assertTrue(any(expected in p for p in problems), f"{expected!r} not in {problems}")

    def test_the_reviewed_files_pass(self):
        self.assertEqual(self.audit(), [])

    def test_another_systems_name_fails_in_texts_and_file_names(self):
        self.write("usr/share/licenses/tool/README", "Copyright Arch Linux developers\n")
        self.write("usr/share/blender/9.9/scripts/modules/_bpy_internal/platform/freedesktop.py",
                   "# https://wiki.archlinux.org/title/XDG_Base_Directory\n")
        self.write("usr/lib/tool.so", "\0built on archlinux\0")
        self.write("usr/share/tool/notes.txt", "arch=x86_64 for Linux, archive, searching\n")
        self.assertEqual(self.audit(), [])
        for name, text in (("etc/tool.conf", "# see bugs.archlinux.org\n"),
                           ("usr/share/tool/entry.conf", "title Arch Linux\n"),
                           ("usr/lib/tool/EXTERNALLY-MANAGED", "try 'pacman -S\n    tool'\n"),
                           ("opt/tool/start", "mount /run/archiso/bootmnt\n")):
            with self.subTest(name=name):
                path = self.write(name, text)
                self.rejects(f"another system's name in {name}")
                path.unlink()
        for name in ("usr/share/icons/archlinux-logo.png", "usr/lib/tmpfiles.d/arch.conf"):
            self.write(name, "\0")
            self.rejects(f"another system's name in the file name {name}")
        name = "usr/lib/systemd/system/archlinux-keyring.timer"
        self.write(name).unlink()
        (self.root / name).symlink_to("/dev/null")
        self.rejects(f"another system's name in the file name {name}")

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
                     "usr/lib/systemd/system/timers.target.wants/new.timer",
                     "etc/systemd/user/default.target.wants/pipewire.service",
                     "usr/lib/systemd/user/sockets.target.wants/more.socket"):
            with self.subTest(name=name):
                path = self.root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.symlink_to("../unit")
                self.rejects(f"unreviewed unit {path.name}")
                path.unlink()
        self.write("usr/lib/systemd/system/sysinit.target.wants/copy.service", "[Unit]\n")
        self.rejects("systemd ignores copy.service")

    def test_first_boot_presets_cannot_enable_services(self):
        for scope, unit in (("system", "systemd-networkd.service"),
                            ("user", "pipewire.service")):
            with self.subTest(scope=scope):
                name = f"etc/systemd/{scope}-preset/00-softwareos.preset"
                text = (self.root / name).read_text()
                vendor = f"enable {unit}\nenable other.service\n"
                self.write(f"usr/lib/systemd/{scope}-preset/90-systemd.preset", vendor)
                self.assertEqual(self.audit(), [])
                self.write(name, vendor + text)
                self.rejects(f"unreviewed preset {unit}")
                self.write(name, text.replace("disable *\n", ""))
                self.rejects(f"vendor presets can enable {scope} services")
                self.write(name, text)
                early = f"usr/lib/systemd/{scope}-preset/00-earlier.preset"
                self.write(early, vendor)
                self.rejects(f"vendor presets can enable {scope} services")
                (self.root / early).unlink()
                self.assertEqual(self.audit(), [])
                (self.root / name).unlink()
                self.rejects(f"vendor presets can enable {scope} services")
                self.write(name, text)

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
        (self.root / "usr/lib/softwareos/recovery").chmod(0o644)
        self.rejects("the restart prompt is not a program")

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
            ("home/live/.bash_history", "x"),
            ("etc/machine-id", "0123456789abcdef0123456789abcdef\n"),
        ]:
            with self.subTest(name=name):
                path = self.write(name, text)
                self.assertTrue(self.audit())
                path.unlink()
                if name == "etc/machine-id":
                    self.write(name, "uninitialized\n")
                self.assertEqual(self.audit(), [])


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def problems(self):
        return list(audit_live.start_file(self.root))

    def test_start_file_needs_our_part_before_all_others(self):
        hook = self.root / "hooks" / audit_live.START_HOOK
        hook.parent.mkdir()
        config = self.root / "config"
        config.write_text('EARLYHOOKS="softwareos-iso udev"\nHOOKS="udev plymouth"\n')
        self.assertTrue(self.problems())
        shutil.copyfile(START_HOOK, hook)
        self.assertTrue(self.problems())  # init skips parts that are not executable
        hook.chmod(0o755)
        self.assertEqual(self.problems(), [])
        config.write_text('EARLYHOOKS="udev softwareos-iso"\n')
        self.assertTrue(self.problems())
        config.write_text('EARLYHOOKS="softwareos-iso"\n')
        (self.root / "secret.txt").write_text(KEY)
        self.assertEqual(self.problems(), ["private key in secret.txt in the start file"])
        (self.root / "secret.txt").write_text("archisobasedir=")
        self.assertEqual(self.problems(),
                         ["another system's name in secret.txt of the start file"])

    def test_boot_failure_input_is_never_executed(self):
        marker = self.root / "executed"
        hook = START_HOOK.read_text()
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
        text = (SYSTEM / "usr/lib/softwareos/recovery").read_text()
        self.assertIn("exec /usr/bin/systemctl --force reboot", text)
        failed = f"example.service loaded failed failed $(touch {marker}) %s"
        script = f"units() {{ echo '{failed}'; }}\n" + text.replace(
            "exec /usr/bin/systemctl", "echo systemctl").replace("/usr/bin/systemctl", "units")
        result = subprocess.run(["sh", "-c", script], input=f"; touch {marker}\n",
                                capture_output=True, text=True, timeout=10)
        self.assertIn(f"  example.service ($(touch {marker}) %s)\n", result.stdout)
        self.assertTrue(result.stdout.endswith("systemctl --force reboot\n"), result)
        self.assertFalse(marker.exists())

    def test_set_id_bits_go_from_any_program(self):
        if not all(shutil.which(tool) for tool in ("getcap", "setcap")):
            self.skipTest("needs libcap tools")
        for name, mode in (("usr/a", 0o4755), ("usr/b", 0o2755), ("opt/c", 0o6711), ("usr/d", 0o755)):
            path = self.root / name
            path.parent.mkdir(exist_ok=True)
            path.touch()
            path.chmod(mode)
        subprocess.run([DROP_PRIVILEGES, self.root], check=True)
        self.assertEqual([(self.root / n).stat().st_mode & 0o7777
                          for n in ("usr/a", "usr/b", "opt/c", "usr/d")], [0o755, 0o755, 0o711, 0o755])

    def test_builder_drops_privileges_after_the_packages(self):
        worker = (image.ROOT / "build/worker.sh").read_text()
        self.assertLess(worker.index("pacman --sync"), worker.index('/drop-privileges.sh "$system"'))
        self.assertLess(worker.index('/drop-privileges.sh "$system"'), worker.index("mkfs.erofs"))

    def test_builder_reads_the_packed_system_back(self):
        worker = (image.ROOT / "build/worker.sh").read_text()
        steps = [worker.index(step) for step in (
            "\nmkfs.erofs ", '\nfsck.erofs --extract=/work/unpacked "$image"\n',
            '\ndiff -r --no-dereference "$system" /work/unpacked\n', "\nveritysetup format ")]
        self.assertEqual(steps, sorted(steps))
        # This option damaged files in version 1.9.4.
        self.assertNotIn("-E ztailpacking", worker)

    def test_file_capabilities_go_from_any_program(self):
        if not all(shutil.which(tool) for tool in ("unshare", "getcap", "setcap")):
            self.skipTest("needs unshare and libcap tools")
        # Some CI runners forbid unprivileged user namespaces. The other tests still run.
        if subprocess.run(["unshare", "--map-root-user", "--", "true"],
                          capture_output=True, timeout=10).returncode:
            self.skipTest("this host does not allow unprivileged user namespaces")
        names = ("usr/bin/dumpcap", "usr/lib/other app/helper", "opt/vendor/tool", "usr/bin/plain")
        for name in names:
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).touch(mode=0o755)
        # File capabilities need namespace root. The script removes them from every path.
        result = subprocess.run(
            ["unshare", "--map-root-user", "--", "sh", "-c",
             'for f in "$1/usr/bin/dumpcap" "$1/usr/lib/other app/helper" "$1/opt/vendor/tool"; do'
             ' setcap cap_net_raw,cap_dac_override+ep "$f" || exit 2; done;'
             ' sh "$2" "$1" && getcap -r "$1"', "sh", str(self.root), str(DROP_PRIVILEGES)],
            capture_output=True, text=True, timeout=30)
        if result.returncode == 2:
            self.skipTest("this host cannot set file capabilities in a user namespace")
        self.assertEqual(result.returncode, 0, result.stderr)
        removed = sorted(line for line in result.stdout.splitlines() if line.startswith("removed"))
        self.assertEqual(removed, [f"removed file capabilities from /{n}" for n in sorted(names[:3])])
        self.assertNotIn("cap_", result.stdout.replace("removed file capabilities", ""))

    def test_boot_entries_cannot_request_a_shell(self):
        ok = (image.PROFILE / "grub/grub.cfg").read_bytes()
        self.assertEqual(list(audit_live.boot_menu(ok)), [])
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
        self.live, self.early = base / "system", base / "early"
        image.prepare(self.live)
        package = base / "package"
        spinner = package / "usr/share/plymouth/themes/spinner"
        spinner.mkdir(parents=True)
        for name in ("throbber-0001.png", "throbber-0002.png", "animation-0001.png", "bullet.png",
                     "entry.png", "lock.png", "watermark.png", "spinner.plymouth"):
            (spinner / name).write_text(f"package {name}")
        subprocess.run(["bsdtar", "-cf", base / "plymouth.tar", "-C", package, "usr"], check=True)
        image.start_picture(self.live, base / "plymouth.tar")
        self.theme = self.live / image.THEME
        for name in (image.THEME, "etc/plymouth"):
            shutil.copytree(self.live / name, self.early / name)
        (self.early / "config").write_text('HOOKS="udev plymouth block"\n')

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
            (lambda: (self.early / "config").write_text('HOOKS="udev block"\n'), "does not show"),
            (lambda: (self.live / "etc/plymouth/plymouthd.conf").write_text(""),
             "plymouthd.conf in the system differs"),
            (lambda: (self.early / "usr/share/plymouth/themes/bgrt").mkdir(), "start theme bgrt"),
        ):
            with self.subTest(expected=expected):
                self.setUp()
                change()
                problems = self.audit()
                self.assertTrue(any(expected in p for p in problems), problems)


class EndKeyTests(unittest.TestCase):
    """Ctrl+Alt+Del ends the open application. It must never restart the PC."""

    def settings(self, name):
        rows = (line.partition("=") for line in (SYSTEM / name).read_text().splitlines()
                if "=" in line and not line.startswith("#"))
        return {key: value for key, _, value in rows}

    def test_the_keys_start_only_the_service_that_leaves_a_note(self):
        # In /etc it comes before the package's link to reboot.target.
        target = SYSTEM / "etc/systemd/system/ctrl-alt-del.target"
        self.assertFalse(target.is_symlink())
        self.assertEqual(self.settings(target.relative_to(SYSTEM)), {
            "Description": "Ctrl+Alt+Del", "DefaultDependencies": "no",
            "Wants": "softwareos-end.service"})
        manager = self.settings("etc/systemd/system.conf.d/softwareos.conf")
        self.assertEqual(manager, {"CtrlAltDelBurstAction": "none"})

    def test_the_service_has_no_rights_of_its_own(self):
        unit = self.settings("usr/lib/systemd/system/softwareos-end.service")
        source = (image.ROOT / "crates/selector/src/end.rs").read_text()
        folder = re.search(r'RUNTIME: &str = "([^"]+)"', source)[1]
        name = re.search(r'FILE: &str = "([^"]+)"', source)[1]
        self.assertEqual(unit["ExecStart"], f"-/usr/bin/touch {folder}/{name}")
        self.assertEqual((unit["User"], unit["CapabilityBoundingSet"], unit["NoNewPrivileges"]),
                         ("live", "", "yes"))
        # By default systemd refuses the sixth start within ten seconds.
        self.assertEqual(unit["StartLimitIntervalSec"], "0")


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
        network = {f'"/usr/bin/{name}"'
                   for name in ("busctl", "journalctl", "networkctl", "systemctl")}
        self.assertEqual(commands, {
            '"/usr/bin/dbus-run-session"', '"/usr/bin/flatpak"', '"/usr/bin/kill"',
            '"/usr/bin/labwc"', '"/usr/bin/loginctl"', '"/usr/bin/lsblk"', '"/usr/bin/python3"',
            '"/usr/bin/setfont"', '"/usr/bin/softwareos-window"',
            '"/usr/bin/stat"',
            '"/usr/bin/stty"', '"/usr/bin/systemd-run"', "app.executable",
            'format!("/usr/bin/{program}"',
            # Two for the sound
            '"/usr/bin/pw-play"', '"/usr/bin/wpctl"',
            # The installer asks it which device the start has used.
            '"/usr/bin/losetup"',
            *network})
        self.assertEqual([name for name, args in found.items() if '"/usr/bin/losetup"' in args],
                         ["setup.rs"])
        # Only the network helper controls services and cards. It takes six fixed requests. The
        # installer restarts the PC at its end, and the start screen stops the person's own
        # services for sound and what the terminal has left behind.
        for command in network:
            more = command == '"/usr/bin/systemctl"'
            self.assertEqual([name for name, args in found.items() if command in args],
                             ["softwareos-installer.rs"] * more + ["softwareos-network.rs"]
                             + ["shell.rs", "sound.rs"] * more)
        # Two programs of root name what they start in one place each. The names are fixed as well.
        self.assertEqual([name for name, args in found.items() if any("format!" in a for a in args)],
                         ["softwareos-sign-in.rs", "setup.rs"])
        for name, programs in (("setup.rs", {
                "blockdev", "bootctl", "fsck.ext4", "mkfs.ext4", "mkfs.fat", "mount", "sfdisk",
                "udevadm", "umount", "veritysetup"}),
                               ("bin/softwareos-sign-in.rs", {"chpasswd", "unix_chkpwd"})):
            source = (image.ROOT / "crates/selector/src" / name).read_text().split("#[cfg(test)]")[0]
            calls = re.findall(r"(?<!fn )\brun(?:_with)?\(\s*([^,\s]+)", source)
            self.assertEqual({call.strip('"') for call in calls if call != "program"}, programs, name)
        # The installed selector can only use the isolated interpreter with the
        # reviewed preference writer. Catalog IDs follow the fixed command.
        self.assertEqual([name for name, args in found.items() if '"/usr/bin/python3"' in args],
                         ["flathub.rs", "settings.rs"])
        settings = (image.ROOT / "crates/selector/src/settings.rs").read_text()
        self.assertIn('const STORE: &str = "/usr/lib/softwareos/preferences.py";', settings)
        self.assertIn('command.args(["-IB", STORE]).args(arguments)', settings)
        self.assertIn('command.args(["--app", id, "pinned", value])', settings)
        # Only the session program starts a registry entry, after the installed catalog and
        # availability checks. The registry is compiled from reviewed source.
        self.assertEqual([name for name, args in found.items() if "app.executable" in args],
                         ["softwareos-session.rs"])
        session = (image.ROOT / "crates/selector/src/bin/softwareos-session.rs").read_text()
        self.assertIn("softwareos_catalog::load()?", session)
        self.assertIn("if !entry.is_available()", session)
        # The words of a desktop file reach the shell of `script` only in quotes.
        self.assertEqual(session.count("--command\""), 1)
        self.assertIn('.arg(format!("exec {}", quoted(flatpak.into_iter())?))', session)
        self.assertLess(session.index("is_available"), session.index("Command::new(app.executable)"))

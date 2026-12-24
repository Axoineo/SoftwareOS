# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Recovery cases the D01 to D03 tests left uncovered. Temporary files only: no guest, device,
mount, real account or image write."""

from contextlib import redirect_stdout
import errno
import io
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "installer"), str(ROOT / "profiles/installed/state")]
import identity
import login
import preferences
import preview

UNIT = 16  # Stands in for one MiB, as in the D02 transfer tests
MACHINE = "0123456789abcdef0123456789abcdef"
SECRET = "a disposable test value"
SHADOW = "root:!:20000::::::\nlive:$y$j9T$salt$hash:20000:0:99999:7:::\n"


class InterruptedInstall(unittest.TestCase):
    """D02 discards incomplete disks. The installer itself must never mix two images."""

    def setUp(self):
        self.target = tempfile.TemporaryFile()
        self.addCleanup(self.target.close)

    def source(self, content):
        stream = tempfile.TemporaryFile()
        self.addCleanup(stream.close)
        stream.write(content)
        stream.flush()
        return stream

    def transfer(self, source, size):
        with patch.object(preview, "MIB", UNIT), redirect_stdout(io.StringIO()):
            preview.transfer(source.fileno(), self.target.fileno(), size)

    def interrupt(self, source, size, failing_fsync):
        calls = []

        def fsync(fd):
            calls.append(fd)
            if len(calls) == failing_fsync:
                raise OSError("power lost")

        self.target.truncate(size)
        with patch.object(preview.os, "fsync", fsync), self.assertRaises(OSError):
            self.transfer(source, size)

    def contents(self):
        self.target.seek(0)
        return self.target.read()

    def test_retry_with_the_same_image_completes_an_exact_copy(self):
        content = b"G" * UNIT + b"A" * 128 + bytes(64) + b"B" * 48 + b"T" * UNIT
        source = self.source(content)
        self.interrupt(source, len(content), 1)
        partial = self.contents()
        self.assertEqual(partial[:UNIT] + partial[-UNIT:], bytes(2 * UNIT))
        self.assertTrue(any(partial))
        self.transfer(source, len(content))
        self.assertEqual(self.contents(), content)

    def test_retry_with_another_image_is_refused_before_any_header(self):
        size = 2 * UNIT + 256
        old = self.source(b"G" * UNIT + b"O" * 256 + b"T" * UNIT)
        self.interrupt(old, size, 1)
        before = self.contents()
        new = self.source(b"H" * UNIT + bytes(256) + b"U" * UNIT)
        with self.assertRaisesRegex(preview.Refused, "readback"):
            self.transfer(new, size)
        after = self.contents()
        self.assertEqual(after[:UNIT] + after[-UNIT:], bytes(2 * UNIT))
        self.assertEqual(after, before)

    def test_retry_after_a_partial_header_write_is_refused(self):
        content = b"G" * UNIT + b"A" * 256 + b"T" * UNIT
        source = self.source(content)
        # The third flush follows the backup header. The primary header is never written.
        self.interrupt(source, len(content), 3)
        partial = self.contents()
        self.assertEqual(partial[:UNIT], bytes(UNIT))
        self.assertEqual(partial[-UNIT:], b"T" * UNIT)
        with self.assertRaisesRegex(preview.Refused, "existing-data"):
            self.transfer(source, len(content))
        self.assertEqual(self.contents(), partial)


class Enrollment(unittest.TestCase):
    """First-boot account enrollment on the installed state partition."""

    def setUp(self):
        self.folder = folder = Path(tempfile.mkdtemp(prefix="enrollment-"))
        self.addCleanup(shutil.rmtree, folder)
        self.run_folder = folder / "run"
        self.run_folder.mkdir()
        # The image does not ship /var/lib/softwareos, so a new disk starts without it.
        self.state = folder / "var/lib/softwareos/account"
        self.state.parent.parent.mkdir(parents=True)
        self.mounts, self.prompts = [], 0
        self.fstab, self.block = folder / "fstab", folder / "block"
        self.fstab.write_text("/dev/mapper/root / ext4 ro 0 0\nPARTUUID=aa-1 /var ext4 rw 0 2\n"
                              "PARTUUID=aa-2 /home ext4 rw 0 2\ntmpfs /tmp tmpfs rw 0 0\n")
        self.connect("sda1", "aa-1")
        self.connect("sda2", "aa-2")
        self.connect("dm-0", "")
        self.machine, self.cmdline = MACHINE, "ro softwareos.login"
        self.euid, self.mounted, self.tty = 0, True, True
        self.fail_rename = False
        # Errors for a full or read-only /var: creating the missing folder, creating the
        # staging folder inside it, and the nth fsync.
        self.folder_error = self.staging_error = self.full_after = None

    def connect(self, name, uuid):
        """One entry of /sys/class/block as the kernel writes it."""
        (self.block / name).mkdir(parents=True)
        (self.block / name / "uevent").write_text(
            f"DEVNAME={name}\nDISKSEQ=1\n" + (f"PARTN=1\nPARTUUID={uuid}\n" if uuid else ""))

    def provision(self):
        original_read, original_rename = Path.read_text, Path.rename
        original_mkdir = Path.mkdir
        real_temporary = tempfile.TemporaryDirectory

        def read(path, *args, **kwargs):
            if str(path) == "/proc/cmdline":
                return self.cmdline
            if str(path) == "/etc/machine-id":
                return self.machine + "\n"
            self.assertTrue(Path(path).is_relative_to(self.folder), path)
            return original_read(path, *args, **kwargs)

        def rename(path, target):
            if self.fail_rename and Path(target) == self.state:
                raise OSError("power lost")
            return original_rename(path, target)

        def mkdir(path, *args, **kwargs):
            # An existing folder reports EEXIST even on a read-only file system.
            if self.folder_error and path == self.state.parent and not path.exists():
                raise OSError(self.folder_error, os.strerror(self.folder_error))
            return original_mkdir(path, *args, **kwargs)

        def temporary(dir=None):
            if self.staging_error and dir == self.state.parent:
                raise OSError(self.staging_error, os.strerror(self.staging_error))
            return real_temporary(dir=self.run_folder if dir == "/run" else dir)

        synced = []
        real_fsync = os.fsync

        def fsync(fd):
            synced.append(fd)
            if self.full_after is not None and len(synced) >= self.full_after:
                raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
            return real_fsync(fd)

        def copyfile(source, target):
            self.assertIn(str(source), ("/etc/shadow", "/etc/passwd", "/etc/login.defs"))
            Path(target).write_text("root:!:20000::::::\nlive:!:20000::::::\n"
                                    if str(source) == "/etc/shadow" else "")

        def run(args, **kwargs):
            if args[0] == "/usr/bin/chpasswd":
                self.assertEqual(kwargs["input"], f"live:{SECRET}\n")
                (Path(args[2]) / "etc/shadow").write_text(SHADOW)
            else:
                self.mounts.append(args)

        def password():
            self.prompts += 1
            return SECRET

        staging = SimpleNamespace(TemporaryDirectory=temporary)
        with patch.object(identity, "STATE", self.state), \
                patch.object(identity, "FSTAB", self.fstab), \
                patch.object(identity, "BLOCK", self.block), \
                patch.object(Path, "read_text", read), patch.object(Path, "rename", rename), \
                patch.object(Path, "mkdir", mkdir), \
                patch.object(identity, "tempfile", staging), \
                patch.object(identity, "shutil", SimpleNamespace(copyfile=copyfile,
                                                                 rmtree=shutil.rmtree)), \
                patch.object(identity, "subprocess", SimpleNamespace(run=run)), \
                patch.object(identity, "password", password), \
                patch.object(identity.os, "geteuid", return_value=self.euid), \
                patch.object(identity.os, "isatty", return_value=self.tty), \
                patch.object(identity.os, "fsync", fsync), \
                patch.object(identity.os.path, "ismount", return_value=self.mounted), \
                patch.object(identity.os, "sync"):
            identity.provision()

    def bind(self):
        return ["/usr/bin/mount", "--bind", "-o", "ro", self.state / "shadow", "/etc/shadow"]

    def test_first_boot_enrolls_once(self):
        self.provision()
        self.assertEqual(self.prompts, 1)
        self.assertEqual(sorted(path.name for path in self.state.iterdir()),
                         ["machine-id", "shadow"])
        self.assertEqual((self.state / "shadow").read_text(), SHADOW)
        self.assertEqual((self.state / "machine-id").read_text(), MACHINE + "\n")
        self.assertEqual(stat.S_IMODE(self.state.parent.stat().st_mode), 0o700)
        self.assertEqual(self.mounts, [self.bind()])
        self.assertEqual(list(self.run_folder.iterdir()), [])
        self.provision()
        self.assertEqual(self.prompts, 1)

    def test_crash_before_commit_enrolls_again_on_next_boot(self):
        """A power cut leaves only a staging folder. The rename is the commit point."""
        stale = self.state.parent / "tmpstale1"
        stale.mkdir(parents=True)
        (stale / "shadow").write_text("live:$y$stale:20000::::::\n")
        self.fail_rename = True
        with self.assertRaisesRegex(OSError, "power lost"):
            self.provision()
        self.assertFalse(self.state.exists())
        self.assertEqual(self.mounts, [])
        self.fail_rename = False
        self.provision()
        self.assertEqual(self.prompts, 2)
        self.assertEqual((self.state / "shadow").read_text(), SHADOW)
        self.assertEqual(self.mounts, [self.bind()])
        # The hash of a password that was never used does not stay on the disk.
        self.assertEqual([path.name for path in self.state.parent.iterdir()], ["account"])

    def test_refuses_before_prompting_writing_or_mounting(self):
        cases = {"euid": [1000], "cmdline": ["ro", "ro softwareos.login=0"],
                 "mounted": [False], "tty": [False],
                 "machine": ["", "0" * 32, MACHINE.upper(), MACHINE[:-1], MACHINE + "0",
                             "uninitialized"]}
        for name, values in cases.items():
            for value in values:
                with self.subTest(name=name, value=value):
                    self.setUp()
                    setattr(self, name, value)
                    with self.assertRaises(RuntimeError):
                        self.provision()
                    self.assertEqual((self.prompts, self.mounts), (0, []))
                    self.assertFalse(self.state.parent.exists())

    def test_a_second_disk_from_the_same_image_is_refused(self):
        """Both disks have the same partition IDs, so /var and /home may be on different ones."""
        for uuid in ("aa-1", "aa-2"):
            for enrolled in (True, False):
                with self.subTest(uuid=uuid, enrolled=enrolled):
                    self.setUp()
                    if enrolled:
                        self.provision()
                    before = (self.prompts, len(self.mounts))
                    self.connect("sdb1", uuid)
                    with self.assertRaisesRegex(RuntimeError, "Another SoftwareOS disk"):
                        self.provision()
                    self.assertEqual((self.prompts, len(self.mounts)), before)
                    self.assertEqual(self.state.exists(), enrolled)
                    shutil.rmtree(self.block / "sdb1")
                    self.provision()
        # Other disks do not matter, even if they share an ID with each other.
        for name in ("sdc1", "sdd1"):
            self.connect(name, "bb-1")
        self.provision()

    def test_full_or_read_only_var_fails_closed_and_enrolls_after_repair(self):
        """On a new disk the folder for the account is the first write, so a full or read-only
        /var fails before the password prompt. Once the folder exists the prompt comes first.
        Getty requires this service, so there is no login until /var is repaired."""
        self.assertNotIn("var/lib/softwareos", (ROOT / "build/installed.py").read_text())
        cases = (("new disk, read-only", False, "folder_error", errno.EROFS, 0),
                 ("new disk, full", False, "folder_error", errno.ENOSPC, 0),
                 ("new disk, room for the folder only", False, "full_after", 1, 1),
                 ("folder exists, read-only", True, "staging_error", errno.EROFS, 1),
                 ("folder exists, full", True, "staging_error", errno.ENOSPC, 1),
                 ("folder exists, full at the hash", True, "full_after", 1, 1),
                 ("folder exists, full at the machine ID", True, "full_after", 2, 1))
        for name, exists, fault, value, prompts in cases:
            with self.subTest(name=name):
                self.setUp()
                if exists:
                    self.state.parent.mkdir()
                setattr(self, fault, value)
                with self.assertRaises(OSError) as raised:
                    self.provision()
                self.assertIn(raised.exception.errno, (errno.ENOSPC, errno.EROFS))
                self.assertEqual((self.prompts, self.mounts), (prompts, []))
                left = [path for path in self.state.parent.parent.rglob("*")
                        if path != self.state.parent]
                self.assertEqual((left, list(self.run_folder.iterdir())), ([], []))
                setattr(self, fault, None)
                self.provision()
                self.assertEqual(self.prompts, prompts + 1)
                self.assertEqual((self.state / "shadow").read_text(), SHADOW)
                self.assertEqual(self.mounts, [self.bind()])

    def test_enrolled_account_needs_no_write_to_var(self):
        """After enrollment the service only reads /var, so a full one does not stop it."""
        self.provision()
        self.folder_error = self.staging_error = errno.ENOSPC
        self.full_after = 1
        self.provision()
        self.assertEqual((self.prompts, self.mounts), (1, [self.bind(), self.bind()]))

    def test_damaged_account_state_is_never_reenrolled_or_mounted(self):
        self.state.mkdir(parents=True)
        (self.state / "shadow").write_text(SHADOW)
        with self.assertRaises(FileNotFoundError):
            self.provision()
        self.assertEqual((self.prompts, self.mounts), (0, []))
        self.assertEqual(sorted(path.name for path in self.state.iterdir()), ["shadow"])


class LoginFallback(unittest.TestCase):
    """A preference folder that cannot be opened must not block the session."""

    def test_store_errors_start_the_selector_with_defaults(self):
        for code, notice in (("unsafe", login.NOTICES["unsafe"]),
                             ("failed", "Could not save preferences.")):
            with self.subTest(code=code), \
                    patch.object(os, "getuid", return_value=1000), \
                    patch.object(os, "geteuid", return_value=1000), \
                    patch.object(os, "ttyname", return_value="/dev/tty1"), \
                    patch.object(os, "execv") as launch, patch.dict(os.environ, clear=True), \
                    patch.object(sys, "path", sys.path.copy()), \
                    patch.object(preferences, "Store",
                                 side_effect=preferences.StateError(code, "\x1b[2J folder")):
                login.main()
                launch.assert_called_once_with("/usr/bin/softwareos-selector",
                                               ["softwareos-selector"])
                self.assertEqual(os.environ["SOFTWAREOS_NOTICE"], notice)
                self.assertEqual(os.environ["SOFTWAREOS_ORDER"], "catalog")
                self.assertEqual(os.environ["SOFTWAREOS_PINS"], "")


if __name__ == "__main__":
    unittest.main()

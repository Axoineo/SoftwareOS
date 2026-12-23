# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Unprivileged D02 tests. No VM, device node, mount or worker packages required."""
from contextlib import redirect_stdout
from dataclasses import replace
import io
import os
from pathlib import Path
import stat
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import installer

sys.path.insert(0, str(installer.ROOT / "installer"))
import preview

SERIAL = "D02-123456789abc"
SIZE = 20480 * preview.MIB
PLAN = {"bytes": SIZE, "sha256": "a" * 64, "serial": SERIAL, "layout": [["esp", 1, 512]]}
SOURCE = preview.Disk("D02-source", 1, 1, SIZE, True)
TARGET = preview.Disk(SERIAL, 2, 2, SIZE, False)


class IdentityTests(unittest.TestCase):
    def test_rejects_wrong_disk_source_and_capacity(self):
        for source, target in ((replace(SOURCE, readonly=False), TARGET),
                               (SOURCE, replace(TARGET, dev=SOURCE.dev)),
                               (SOURCE, replace(TARGET, serial="other")),
                               (SOURCE, replace(TARGET, size=SIZE - 1))):
            with self.subTest(source=source, target=target), \
                    patch.object(preview, "observe", side_effect=[source, target]), \
                    self.assertRaises(preview.Refused):
                preview.inspect(PLAN)

    def test_only_exact_confirmation_can_reach_revalidation(self):
        for answer in ("", "\n", "yes\n", "INSTALL\n", "INSTALL D02-000000000000\n",
                       f"INSTALL {SERIAL} \n", f"install {SERIAL}\n"):
            output = io.StringIO()
            with self.subTest(answer=answer), redirect_stdout(output), \
                    patch.object(preview, "observe", side_effect=[SOURCE, TARGET]), \
                    patch.object(sys, "stdin", io.StringIO(answer)), patch("builtins.open") as op:
                preview.install(PLAN)
                op.assert_not_called()
                result = output.getvalue()
                for item in (SERIAL, PLAN["sha256"], "esp", "512", "D02 CANCELLED"):
                    self.assertIn(item, result)

    def test_replacement_or_new_mount_after_confirmation(self):
        for after in (replace(TARGET, serial="other"), replace(TARGET, sequence=3),
                      replace(TARGET, size=1), replace(TARGET, dev=9), preview.Refused("mounted")):
            with self.subTest(after=after), redirect_stdout(io.StringIO()), \
                    patch.object(preview, "observe", side_effect=[SOURCE, TARGET, after]), \
                    patch.object(sys, "stdin", io.StringIO(f"INSTALL {SERIAL}\n")), \
                    patch("builtins.open") as op, self.assertRaises(preview.Refused):
                try:
                    preview.install(PLAN)
                finally:
                    op.assert_not_called()

    def test_open_descriptor_must_match_observed_disk(self):
        for mode, dev, seq, size in ((stat.S_IFREG, 2, 2, SIZE), (stat.S_IFBLK, 3, 2, SIZE),
                                     (stat.S_IFBLK, 2, 3, SIZE), (stat.S_IFBLK, 2, 2, SIZE - 1)):
            info = SimpleNamespace(st_mode=mode, st_rdev=dev)
            with patch.object(os, "fstat", return_value=info), \
                    patch.object(preview.fcntl, "ioctl", side_effect=[struct.pack("Q", seq),
                                                                  struct.pack("Q", size)]), \
                    self.assertRaises(preview.Refused):
                preview.check_fd(100, TARGET)

    def test_final_revalidation_under_exclusive_open_precedes_writes(self):
        first = (SOURCE, TARGET)
        for final in (first, (SOURCE, replace(TARGET, sequence=7)), preview.Refused("mounted")):
            with (self.subTest(final=final), redirect_stdout(io.StringIO()),
                  patch.object(sys, "stdin", io.StringIO(f"INSTALL {SERIAL}\n")),
                  patch.object(preview, "inspect", side_effect=[first, first, final]),
                  patch.object(preview, "observe", return_value=TARGET),
                  patch("builtins.open"), patch.object(os, "open", return_value=99) as op,
                  patch.object(os, "close") as close, patch.object(preview, "check_fd") as check,
                  patch.object(preview, "transfer") as transfer):
                if final == first:
                    preview.install(PLAN)
                    transfer.assert_called_once()
                else:
                    with self.assertRaises(preview.Refused):
                        preview.install(PLAN)
                    transfer.assert_not_called()
                node, flags = op.call_args.args
                self.assertEqual(node, preview.TARGET)
                for flag in (os.O_EXCL, os.O_NOFOLLOW, os.O_RDWR):
                    self.assertTrue(flags & flag)
                check.assert_called_with(99, TARGET)
                close.assert_called_once_with(99)

    def test_mount_swap_and_holder_checks_include_partitions(self):
        with tempfile.TemporaryDirectory() as tmp:
            sysblock, proc = Path(tmp) / "block", Path(tmp) / "proc"
            node = sysblock / "vdb"
            (node / "holders").mkdir(parents=True)
            (proc / "self").mkdir(parents=True)
            for key, value in (("serial", SERIAL), ("diskseq", "2"), ("dev", "0:2"),
                               ("size", str(SIZE // 512)), ("ro", "0")):
                (node / key).write_text(value)
            mounts, swaps = proc / "self/mountinfo", proc / "swaps"
            mounts.write_text("")
            swaps.write_text("Filename Type Size Used Priority\n")

            def inspect():
                return preview.observe(preview.TARGET, sysblock, proc)

            self.assertEqual(inspect(), TARGET)
            child = node / "vdb1"
            (child / "holders").mkdir(parents=True)
            (child / "partition").write_text("1")
            (child / "dev").write_text("0:3")
            mounts.write_text("34 12 0:3 / /mnt rw - ext4 /dev/disk/by-label/data rw\n")
            with self.assertRaisesRegex(preview.Refused, "mounted"):
                inspect()
            mounts.write_text("")
            swaps.write_text("Filename Type Size Used Priority\n/dev/vdb1 partition 1 0 -1\n")
            with self.assertRaisesRegex(preview.Refused, "swap"):
                inspect()
            swaps.write_text("")
            (child / "holders/dm-0").touch()
            with self.assertRaisesRegex(preview.Refused, "in-use"):
                inspect()


class TransferTests(unittest.TestCase):
    def setUp(self):
        # Scale down the units and use only ordinary temporary fixture files.
        self.src = tempfile.TemporaryFile()
        self.dst = tempfile.TemporaryFile()
        self.addCleanup(self.src.close)
        self.addCleanup(self.dst.close)
        self.content = b"A" * 128 + bytes(64) + b"B" * 32
        self.src.write(self.content)
        self.src.flush()
        self.dst.truncate(len(self.content))

    def transfer(self):
        with patch.object(preview, "MIB", 16), redirect_stdout(io.StringIO()):
            preview.transfer(self.src.fileno(), self.dst.fileno(), len(self.content))

    def test_exact_copy_including_sparse_regions_and_last_short_chunk(self):
        self.transfer()
        self.assertEqual(self.dst.read(), self.content)

    def test_nonblank_edges_never_overwritten(self):
        for offset in (0, len(self.content) - 1):
            os.pwrite(self.dst.fileno(), b"!", offset)
            before = os.pread(self.dst.fileno(), len(self.content), 0)
            with self.assertRaisesRegex(preview.Refused, "existing-data"):
                self.transfer()
            self.assertEqual(os.pread(self.dst.fileno(), len(self.content), 0), before)
            os.pwrite(self.dst.fileno(), b"\0", offset)

    def test_interrupted_copy_never_reaches_the_gpts(self):
        with patch.object(os, "fsync", side_effect=OSError("power lost")), self.assertRaises(OSError):
            self.transfer()
        data = self.dst.read()
        self.assertEqual(data[:16], bytes(16))
        self.assertEqual(data[-16:], bytes(16))
        self.assertEqual(data[16:80], b"A" * 64)

    def test_short_write_or_failed_readback_stops_installation(self):
        for returned, reason in ((1, "short-write"), (64, "readback")):
            with patch.object(os, "pwrite", return_value=returned), \
                    self.assertRaisesRegex(preview.Refused, reason):
                self.transfer()

    def test_short_source_stops_installation(self):
        self.src.truncate(80)
        with self.assertRaisesRegex(preview.Refused, "short-read"):
            self.transfer()


class HarnessTests(unittest.TestCase):
    def test_invalid_source_rejected_before_copy_or_boot(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(installer.subprocess, "run") as run:
            work = Path(tmp)
            source = work / "source.raw"
            source.write_bytes(b"short")
            link = work / "linked.raw"
            link.symlink_to(source)
            for path, digest in ((link, "a" * 64), (source, ""), (source, "a" * 64)):
                with self.assertRaises(ValueError):
                    installer.prepare(work, path, digest)
            run.assert_not_called()

    def test_guest_has_one_readonly_source_and_one_private_target(self):
        cmd = installer.command(Path("/private,space"), Path("/run-1"), SERIAL, "tcg", False)
        drives = [cmd[i + 1] for i, item in enumerate(cmd) if item == "-drive"]
        self.assertEqual(len(drives), 2)
        self.assertIn("readonly=on,file=/private,,space/source.raw", drives[0])
        self.assertIn("readonly=off,file=/run-1/target.raw", drives[1])
        self.assertEqual(cmd[cmd.index("-nic") + 1], "none")
        self.assertNotIn("-qmp", cmd)
        self.assertNotIn("/dev/", " ".join(cmd))

    def test_rejects_option_injection(self):
        for serial, accel in ((SERIAL + ",drive=x", "kvm"), (SERIAL, "kvm,thread=multi")):
            with self.assertRaises(ValueError):
                installer.command(Path("/work"), Path("/test"), serial, accel, False)

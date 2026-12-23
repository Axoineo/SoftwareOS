# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tests for the installed disk size report. Synthetic sparse images only: no mkfs, mount,
guest, build or device."""

import ast
import contextlib
import io
import json
import os
from pathlib import Path
import random
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import uuid
import zlib

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "build")]
import disk
import installed_size as tool

TOOL = ROOT / "tools/installed_size.py"
HANDOFF = ROOT / "docs/handoffs/I02-size.md"
MIB = disk.MIB
BLOCK = 4096
TREE = 16513  # Hash blocks for an 8192 MiB root with 4096-byte blocks and SHA-256
PRINTABLE = re.compile(r"[\x20-\x7e]*")


class Synthetic:
    """A sparse raw disk laid out like build/disk.py assemble() leaves it."""

    def __init__(self, folder, mib=disk.MIN_MIB):
        self.path = folder / "installed.raw"
        self.mib = mib
        with self.path.open("xb") as stream:
            stream.truncate(mib * MIB)
        self.plan = disk.plan(mib)
        self.rows = [{"name": p.name, "type": p.type, "id": p.uuid,
                      "first": p.start * disk.SECTORS,
                      "last": (p.start + p.size) * disk.SECTORS - 1}
                     for p in self.plan.values()]

    def write(self, offset, data):
        with self.path.open("r+b") as stream:
            stream.seek(offset)
            stream.write(data)

    def start(self, name):
        return self.plan[name].start * MIB

    def size(self, name):
        return self.plan[name].size * MIB

    def entries(self, rows):
        data = b""
        for row in rows:
            name = row["name"].encode("utf-16-le")[:72]
            data += (uuid.UUID(row["type"]).bytes_le + uuid.UUID(row["id"]).bytes_le
                     + struct.pack("<QQQ", row["first"], row["last"], 0) + name.ljust(72, b"\0"))
        return data.ljust(128 * 128, b"\0")

    def header(self, current, backup, entries_lba, entries, **changes):
        total = self.mib * MIB // 512
        fields = {"signature": b"EFI PART", "size": 92, "entry_size": 128, "count": 128,
                  "entries_crc": zlib.crc32(entries), "first": 2048, "last": total - 34,
                  "guid": uuid.UUID(int=0x5EED).bytes_le}
        fields.update(changes)
        backup, entries_lba = fields.get("backup_lba", backup), fields.get("entries_at",
                                                                          entries_lba)
        header = struct.pack("<8sIII4xQQQQ16sQIII", fields["signature"], 0x00010000,
                             fields["size"], 0, current, backup, fields["first"],
                             fields["last"], fields["guid"], entries_lba, fields["count"],
                             fields["entry_size"], fields["entries_crc"])
        crc = fields.get("crc", zlib.crc32(header[:fields["size"]]))
        return header[:16] + struct.pack("<I", crc) + header[20:]

    def gpt(self, rows=None, primary=None, backup=None, backup_entries=None):
        rows = self.rows if rows is None else rows
        entries = self.entries(rows)
        total = self.mib * MIB // 512
        self.write(512, self.header(1, total - 1, 2, entries, **(primary or {})))
        self.write(1024, entries)
        self.write((total - 33) * 512, backup_entries or entries)
        self.write((total - 1) * 512, self.header(total - 1, 1, total - 33, entries,
                                                  **(backup or {})))

    def fat32(self, used=7936, total=None, fat_sectors=1022, signature=b"FAT32   "):
        boot = bytearray(512)
        boot[0:3] = b"\xebX\x90"
        boot[3:11] = b"MTOO4050"
        struct.pack_into("<HBHB", boot, 11, 512, 8, 32, 2)
        struct.pack_into("<II", boot, 32, total or self.size("esp") // 512, fat_sectors)
        boot[82:90] = signature
        boot[510:512] = b"\x55\xaa"
        self.write(self.start("esp"), bytes(boot))
        table = struct.pack("<II", 0x0FFFFFF8, 0x0FFFFFFF) + struct.pack("<I", 0x0FFFFFFF) * used
        self.write(self.start("esp") + 32 * 512, table)

    def ext4(self, name, used=None, inodes=32768, inodes_used=60, label=None, journal=None,
             blocks=None, bits64=True, high=0, shift=2):
        size = blocks if blocks is not None else self.size(name) // BLOCK
        used = (self.size(name) // BLOCK) // 10 if used is None else used
        journal = name != "system-a" if journal is None else journal
        block = bytearray(1024)
        struct.pack_into("<7I", block, 0, inodes, size & 0xFFFFFFFF, 0,
                         (size - used) & 0xFFFFFFFF, inodes - inodes_used, 0, shift)
        struct.pack_into("<H", block, 0x38, 0xEF53)
        struct.pack_into("<II", block, 0x5C, 0x38 | (0x4 if journal else 0),
                         0x2C2 | (0x80 if bits64 else 0))
        block[0x78:0x88] = (label if label is not None else name).encode().ljust(16, b"\0")
        if bits64:
            struct.pack_into("<III", block, 0x150, high, 0, 0)
        self.write(self.start(name) + 1024, bytes(block))

    def verity(self, data_block=BLOCK, hash_block=BLOCK, blocks=None, algorithm=b"sha256",
               signature=b"verity\0\0", version=1):
        header = bytearray(512)
        header[0:8] = signature
        struct.pack_into("<II", header, 8, version, 1)
        header[16:32] = uuid.UUID(int=7).bytes
        header[32:64] = algorithm.ljust(32, b"\0")
        blocks = self.size("system-a") // data_block if blocks is None else blocks
        struct.pack_into("<IIQH", header, 64, data_block, hash_block, blocks, 32)
        self.write(self.start("verity-a"), bytes(header))

    def complete(self):
        self.gpt()
        self.fat32()
        self.ext4("system-a", used=1500000, inodes=524288, inodes_used=130014)
        self.ext4("state", used=6528)
        self.ext4("home", used=30000)
        self.verity()
        return self


class Case(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="size-"))
        self.addCleanup(shutil.rmtree, self.folder)

    def disk(self, mib=disk.MIN_MIB):
        return Synthetic(self.folder, mib)

    def measure(self, image):
        return tool.measure(str(image.path if isinstance(image, Synthetic) else image))

    def reasons(self, result):
        return result["reasons"]

    def part(self, result, name):
        entry, = [entry for entry in result["partitions"] if entry["name"] == name]
        return entry


class Complete(Case):
    def test_planned_disk_is_measured(self):
        result = self.measure(self.disk().complete())
        self.assertEqual(result["verdict"], "OK")
        self.assertEqual(self.reasons(result), [])
        self.assertEqual(result["disk"], {"mib": disk.MIN_MIB, "minimum_mib": disk.MIN_MIB,
                                          "maximum_mib": disk.MAX_MIB})
        self.assertEqual([entry["name"] for entry in result["partitions"]],
                         [name for name, _ in disk.FIXED[:3]] + ["system-b", "verity-b",
                                                                 "state", "home"])
        esp = self.part(result, "esp")
        self.assertEqual((esp["filesystem"], esp["used"]), ("fat32", 7936 * BLOCK))
        self.assertEqual(esp["used"] + esp["free"], 130812 * BLOCK)
        root = self.part(result, "system-a")
        self.assertEqual((root["used"], root["free"]), (1500000 * BLOCK,
                                                        (2097152 - 1500000) * BLOCK))
        self.assertEqual((root["inodes"], root["inodes_used"], root["journal"]),
                         (524288, 130014, False))
        tree = self.part(result, "verity-a")
        self.assertEqual((tree["used"], tree["algorithm"]), ((1 + TREE) * BLOCK, "sha256"))
        self.assertEqual(tree["used"] + tree["free"], 128 * MIB)
        for name in tool.SLOT_B:
            self.assertEqual(self.part(result, name)["filesystem"], "empty")
        self.assertTrue(self.part(result, "home")["journal"])
        self.assertEqual(tool.EXIT[result["verdict"]], 0)

    def test_larger_disk_gives_home_the_rest(self):
        image = self.disk(disk.MIN_MIB + 1000).complete()
        result = self.measure(image)
        self.assertEqual(result["verdict"], "OK")
        self.assertEqual(self.part(result, "home")["size_mib"], 1512)
        self.assertIn(f"Disk {disk.MIN_MIB + 1000} MiB. The D01 plan needs at least "
                      f"{disk.MIN_MIB} MiB. Home gets 1512 MiB.", tool.render(result))

    def test_rendered_table(self):
        lines = tool.render(self.measure(self.disk().complete()))
        self.assertEqual(lines[0], "Installed disk size: OK")
        self.assertIn("system-a         513      8192  ext4          5859.4    2332.6   72%",
                      lines)
        self.assertIn("verity-a        8705       128  dm-verity       64.5      63.5   50%",
                      lines)
        self.assertIn("system-b        8833      8192  empty", lines)
        self.assertIn("Root slot headroom 2332.6 MiB. Inodes 130014 of 524288 used.", lines)

    def test_slot_b_in_use_is_a_note(self):
        image = self.disk().complete()
        image.write(image.start("system-b") + MIB - 1, b"\1")
        result = self.measure(image)
        self.assertEqual(result["verdict"], "OK")
        self.assertEqual(self.reasons(result), [("slot-b-in-use", "system-b")])
        self.assertEqual(self.part(result, "system-b")["filesystem"], "unknown")

    def test_tree_blocks(self):
        for args, expected in (((2097152, 4096, 32), TREE), ((1, 4096, 32), 1),
                               ((128, 4096, 32), 1), ((129, 4096, 32), 3),
                               ((16384, 4096, 64), 256 + 4 + 1), ((2097152, 4096, 20), TREE)):
            with self.subTest(args=args):
                self.assertEqual(tool.tree_blocks(*args), expected)


class PartitionTable(Case):
    def check(self, image, code, where):
        result = self.measure(image)
        self.assertEqual(result["verdict"], "PROBLEMS")
        self.assertIn((code, where), self.reasons(result))
        return result

    def test_missing_or_damaged_primary_header(self):
        image = self.disk()
        self.check(image, "gpt-missing", "primary")
        for changes in ({"crc": 1}, {"size": 91}, {"size": 513}, {"entry_size": 100},
                        {"count": 0}, {"count": 1000}, {"first": 10 ** 9},
                        {"last": 10 ** 12}, {"entries_at": 10 ** 12}, {"entries_at": 0}):
            with self.subTest(changes=changes):
                image.gpt(primary=changes)
                result = self.check(image, "gpt-header-crc", "primary")
                self.assertEqual(result["partitions"], [])

    def test_partition_array_checksum(self):
        image = self.disk().complete()
        image.write(1024 + 56, "x".encode("utf-16-le"))
        result = self.check(image, "gpt-entries-crc", "primary")
        self.assertEqual(result["partitions"], [])

    def test_backup_must_match(self):
        image = self.disk().complete()
        other = [dict(row) for row in image.rows]
        other[6]["name"] = "spare"
        total = image.mib * MIB // 512
        image.gpt(primary={"backup_lba": total - 2})
        self.check(image, "gpt-backup-differs", "backup")
        for backup, entries in (({"signature": b"EFI PARX"}, None), ({"crc": 0}, None),
                                ({"guid": uuid.UUID(int=1).bytes_le}, None),
                                ({}, image.entries(other))):
            with self.subTest(backup=backup):
                image.gpt(backup=backup, backup_entries=entries)
                result = self.check(image, "gpt-backup-differs", "backup")
                self.assertEqual(len(result["partitions"]), 7)
        image.gpt()
        self.assertEqual(self.measure(image)["verdict"], "OK")

    def test_layout_must_match_the_plan(self):
        image = self.disk().complete()
        changes = (("name", "root"), ("type", disk.ESP), ("first", 2048 * 514),
                   ("last", image.rows[1]["last"] - 2048))
        for field, value in changes:
            with self.subTest(field=field):
                rows = [dict(row) for row in image.rows]
                rows[1][field] = value
                image.gpt(rows)
                result = self.check(image, "partition-differs", "system-a")
                self.assertEqual(result["partitions"], [])
        rows = [dict(row) for row in image.rows]
        rows[5], rows[6] = rows[6], rows[5]
        image.gpt(rows)
        self.check(image, "partition-differs", "state")
        for rows in (image.rows[:-1], image.rows + [dict(image.rows[6], id=str(uuid.uuid4()),
                                                         name="extra")]):
            image.gpt(rows)
            self.check(image, "partition-count", None)
        rows = [dict(row) for row in image.rows]
        rows[6]["id"] = rows[5]["id"]
        image.gpt(rows)
        self.check(image, "duplicate-partition-id", None)

    def test_untrusted_names_never_reach_output(self):
        image = self.disk().complete()
        rows = [dict(row) for row in image.rows]
        rows[2]["name"] = "\x1b]0;owned\x07\x1b[2J"
        image.gpt(rows)
        result = self.check(image, "partition-differs", "verity-a")
        text = "\n".join(tool.render(result)) + json.dumps(tool.as_json(result))
        self.assertNotIn("owned", text)
        self.assertNotIn("\x1b", text)


class FileSystems(Case):
    def check(self, image, code, where, verdict="PROBLEMS"):
        result = self.measure(image)
        self.assertEqual(result["verdict"], verdict)
        self.assertIn((code, where), self.reasons(result))
        return result

    def test_esp_must_be_fat32(self):
        for changes in ({"signature": b"FAT16   "}, {"fat_sectors": 0},
                        {"fat_sectors": 1000}, {"fat_sectors": 20000}, {"total": 100}):
            with self.subTest(changes=changes):
                image = Synthetic(Path(tempfile.mkdtemp(dir=self.folder)))
                image.complete()
                image.fat32(**changes)
                result = self.check(image, "esp-not-fat32", "esp")
                self.assertIsNone(self.part(result, "esp")["filesystem"])
        image = self.disk().complete()
        image.write(image.start("esp") + 510, b"\0\0")
        self.check(image, "esp-not-fat32", "esp")

    def test_reserved_fat_bits_do_not_count_as_used(self):
        image = self.disk().complete()
        image.write(image.start("esp") + 32 * 512 + (2 + 7936) * 4,
                    struct.pack("<I", 0xF0000000) * 16)
        result = self.measure(image)
        self.assertEqual(result["verdict"], "OK")
        self.assertEqual(self.part(result, "esp")["used"], 7936 * BLOCK)

    def test_esp_size_must_match(self):
        image = self.disk().complete()
        image.fat32(total=image.size("esp") // 512 - 8)
        result = self.check(image, "esp-size-differs", "esp")
        self.assertEqual(self.part(result, "esp")["filesystem"], "fat32")

    def test_ext4_must_be_present_for_each_planned_file_system(self):
        for name in tool.EXT4_PARTITIONS:
            with self.subTest(name=name):
                image = Synthetic(Path(tempfile.mkdtemp(dir=self.folder))).complete()
                image.write(image.start(name) + 1024 + 0x38, b"\0\0")
                self.check(image, "ext4-missing", name)

    def test_ext4_fields(self):
        cases = ((dict(blocks=1000, used=100), "ext4-size-differs"),
                 (dict(high=1), "ext4-size-differs"),
                 (dict(used=-1), "ext4-counts-invalid"),
                 (dict(inodes_used=-1), "ext4-counts-invalid"),
                 (dict(label="home"), "ext4-label-differs"),
                 (dict(label=""), "ext4-label-differs"),
                 (dict(shift=7), "ext4-missing"), (dict(shift=40), "ext4-missing"))
        for changes, code in cases:
            with self.subTest(changes=changes):
                image = Synthetic(Path(tempfile.mkdtemp(dir=self.folder))).complete()
                image.ext4("state", **changes)
                self.check(image, code, "state")

    def test_32_bit_ext4_is_read(self):
        image = self.disk().complete()
        image.ext4("home", used=1234, bits64=False)
        result = self.measure(image)
        self.assertEqual(result["verdict"], "OK")
        self.assertEqual(self.part(result, "home")["used"], 1234 * BLOCK)

    def test_root_must_not_have_a_journal(self):
        image = self.disk().complete()
        image.ext4("system-a", journal=True)
        result = self.check(image, "root-has-journal", "system-a")
        self.assertTrue(self.part(result, "system-a")["journal"])

    def test_verity_superblock(self):
        for changes in ({"signature": b"VERITY\0\0"}, {"version": 2}, {"algorithm": b"md5"},
                        {"data_block": 3000}, {"hash_block": 0}, {"blocks": 0}):
            with self.subTest(changes=changes):
                image = Synthetic(Path(tempfile.mkdtemp(dir=self.folder))).complete()
                image.verity(**changes)
                self.check(image, "verity-missing", "verity-a")

    def test_verity_must_cover_the_root_and_fit(self):
        image = self.disk().complete()
        image.verity(blocks=2097152 - 1)
        self.check(image, "verity-data-differs", "verity-a")
        image.verity(data_block=512)
        result = self.check(image, "verity-tree-too-large", "verity-a")
        self.assertEqual(self.part(result, "verity-a")["free"], 0)
        # A SHA-512 tree for the whole slot needs about 130 MiB, more than the partition.
        image.verity(algorithm=b"sha512")
        result = self.check(image, "verity-tree-too-large", "verity-a")
        self.assertEqual(self.part(result, "verity-a")["used"],
                         BLOCK * (1 + tool.tree_blocks(2097152, BLOCK, 64)))
        self.assertGreater(self.part(result, "verity-a")["used"], 128 * MIB)
        image.verity(algorithm=b"sha1")
        result = self.measure(image)
        self.assertEqual(result["verdict"], "OK")
        self.assertEqual(self.part(result, "verity-a")["used"], (1 + TREE) * BLOCK)


class Unreadable(Case):
    def test_paths(self):
        image = self.disk().complete()
        os.symlink(image.path, self.folder / "link.raw")
        fifo = self.folder / "fifo"
        os.mkfifo(fifo)
        opened = []
        real_open = os.open

        def record(path, flags, *args, **kwargs):
            opened.append(str(path))
            return real_open(path, flags, *args, **kwargs)

        with deadline(), mock.patch.object(tool.os, "open", record):
            for path, code in ((self.folder / "absent", "path-missing"),
                               (self.folder / "link.raw", "not-regular-file"),
                               (self.folder, "not-regular-file"), (fifo, "not-regular-file"),
                               ("/dev/null", "not-regular-file")):
                with self.subTest(path=path):
                    result = self.measure(path)
                    self.assertEqual(result["verdict"], "UNREADABLE")
                    self.assertEqual(self.reasons(result), [(code, None)])
                    self.assertEqual(tool.EXIT["UNREADABLE"], 3)
        self.assertEqual(opened, [])

    def test_path_swapped_after_the_check(self):
        image = self.disk().complete()
        regular = os.stat(image.path)
        fifo = self.folder / "fifo"
        os.mkfifo(fifo)
        os.symlink(image.path, self.folder / "link.raw")
        with mock.patch.object(tool.os, "stat", return_value=regular), deadline():
            for path in (fifo, self.folder / "link.raw"):
                with self.subTest(path=path):
                    self.assertEqual(self.reasons(self.measure(path)),
                                     [("not-regular-file", None)])

    @unittest.skipIf(os.geteuid() == 0, "root reads any file")
    def test_permission_denied(self):
        image = self.disk().complete()
        image.path.chmod(0)
        self.assertEqual(self.reasons(self.measure(image)), [("path-unreadable", None)])

    def test_sizes(self):
        path = self.folder / "odd.raw"
        with path.open("xb") as stream:
            stream.truncate(disk.MIN_MIB * MIB + 512)
        self.assertEqual(self.reasons(self.measure(path)), [("not-whole-mib", None)])
        for mib in (disk.MIN_MIB - 1, disk.MAX_MIB + 1, 1):
            with self.subTest(mib=mib):
                image = Synthetic(Path(tempfile.mkdtemp(dir=self.folder)), disk.MIN_MIB)
                with image.path.open("r+b") as stream:
                    stream.truncate(mib * MIB)
                result = self.measure(image)
                self.assertEqual(result["verdict"], "PROBLEMS")
                self.assertEqual(self.reasons(result), [("size-out-of-range", None)])
                self.assertEqual(result["partitions"], [])

    def test_damaged_metadata_never_raises(self):
        image = self.disk().complete()
        regions = [(512, 92), (1024, 7 * 128), (image.start("esp"), 512),
                   (image.start("esp") + 32 * 512, 64)]
        regions += [(image.start(name) + 1024, 0x160) for name in tool.EXT4_PARTITIONS]
        regions += [(image.start("verity-a"), 96)]
        generator = random.Random(11)
        for _ in range(300):
            offset, length = generator.choice(regions)
            image.write(offset + generator.randrange(length), bytes([generator.randrange(256)]))
            result = self.measure(image)
            self.assertIn(result["verdict"], tool.EXIT)
            for line in tool.render(result):
                self.assertRegex(line, PRINTABLE)
            json.dumps(tool.as_json(result), allow_nan=False)


class ReadOnly(Case):
    def test_opened_read_only_and_reads_are_bounded(self):
        image = self.disk().complete()
        before = os.stat(image.path)
        opened, reads = [], []
        real_open, real_pread = os.open, os.pread

        def record_open(path, flags, *args, **kwargs):
            opened.append(flags)
            return real_open(path, flags, *args, **kwargs)

        def record_pread(fd, length, offset):
            reads.append(length)
            return real_pread(fd, length, offset)

        with mock.patch.object(tool.os, "open", record_open), \
                mock.patch.object(tool.os, "pread", record_pread):
            self.assertEqual(self.measure(image)["verdict"], "OK")
        self.assertEqual(len(opened), 1)
        self.assertEqual(opened[0] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC), 0)
        self.assertTrue(opened[0] & os.O_NOFOLLOW)
        self.assertLessEqual(sum(reads), 11 * MIB)
        self.assertLessEqual(len(reads), 20)
        after = os.stat(image.path)
        self.assertEqual((after.st_mtime_ns, after.st_size), (before.st_mtime_ns,
                                                              before.st_size))

    def test_source_writes_nothing(self):
        tree = ast.parse(TOOL.read_text())
        forbidden = {"write", "pwrite", "remove", "unlink", "rename", "replace", "mkdir",
                     "truncate", "chmod", "system", "popen", "O_WRONLY", "O_RDWR", "O_CREAT",
                     "O_TRUNC", "O_APPEND"}
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and \
                    node.value.id == "os":
                self.assertNotIn(node.attr, forbidden)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                self.assertNotIn(node.func.id, {"open", "exec", "eval", "compile"})
            if isinstance(node, ast.Import):
                imported |= {alias.name for alias in node.names}
            if isinstance(node, ast.ImportFrom):
                imported.add(node.module)
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and \
                    node.value.id == "disk":
                self.assertIn(node.attr, {"MIB", "SECTORS", "MIN_MIB", "MAX_MIB", "plan"})
        self.assertEqual(imported, {"argparse", "errno", "json", "os", "pathlib", "stat",
                                    "struct", "sys", "uuid", "zlib", "disk"})


class CommandLine(Case):
    def run_main(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stderr(io.StringIO()):
            try:
                return tool.main([str(arg) for arg in argv], out), out.getvalue()
            except SystemExit as exit:
                return exit.code, out.getvalue()

    def test_exit_status_and_json(self):
        image = self.disk().complete()
        self.assertEqual(self.run_main(image.path)[0], 0)
        status, out = self.run_main("--json", image.path)
        self.assertEqual(status, 0)
        document = json.loads(out)
        self.assertEqual(document["verdict"], "OK")
        self.assertEqual(document["partitions"][1]["used"], 1500000 * BLOCK)
        image.ext4("system-a", journal=True)
        status, out = self.run_main(image.path)
        self.assertEqual(status, 1)
        self.assertIn("problem root-has-journal system-a: The read-only root file system has "
                      "a journal.", out)
        self.assertEqual(self.run_main(self.folder / "absent")[0], 3)
        for argv in ((), (image.path, image.path), ("--size", image.path)):
            with self.subTest(argv=argv):
                self.assertEqual(self.run_main(*argv), (2, ""))

    def test_isolated_run(self):
        image = self.disk().complete()
        result = subprocess.run([sys.executable, "-I", "-B", str(TOOL), str(image.path)],
                                cwd=self.folder, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[0], "Installed disk size: OK")
        self.assertEqual(result.stderr, "")


class Contract(unittest.TestCase):
    def test_reasons_are_fixed_raised_tested_and_documented(self):
        source, tests = TOOL.read_text(), Path(__file__).read_text()
        handoff = HANDOFF.read_text()
        for code, (kind, message) in tool.REASONS.items():
            with self.subTest(code=code):
                self.assertIn(kind, ("unreadable", "problem", "note"))
                self.assertRegex(message, r"[A-Z][\x20-\x7e]+\.")
                self.assertGreaterEqual(source.count(f'"{code}"'), 2)
                self.assertIn(f'"{code}"', tests)
                self.assertIn(f"`{code}`", handoff)

    def test_plan_is_the_layout_source(self):
        self.assertEqual(disk.MIN_MIB, 2 + sum(size for _, size in disk.FIXED) + 512)
        self.assertEqual(tool.EXT4_PARTITIONS, ("system-a", "state", "home"))
        self.assertEqual([name for name, _ in disk.FIXED], ["esp", "system-a", "verity-a",
                                                            *tool.SLOT_B, "state"])
        installed = (ROOT / "build/installed.py").read_text()
        self.assertIn('run("mkfs.ext4", "-q", "-F", "-L", label, "-m", "0", "-d", seed, '
                      '*options, path)', installed)
        self.assertIn('options = [] if source else ["-O", "^has_journal"]', installed)
        self.assertIn('"--hash=sha256"', installed)
        self.assertIn('run("mformat", "-i", esp, "-F", "::")', installed)


@contextlib.contextmanager
def deadline(seconds=5):
    def expired(signum, frame):
        raise TimeoutError("blocked on a special file")

    previous = signal.signal(signal.SIGALRM, expired)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


if __name__ == "__main__":
    unittest.main()

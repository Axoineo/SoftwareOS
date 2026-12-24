# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tests for the deployment check. Synthetic sparse disks only: no mkfs, mount, guest, build or
device."""

import ast
import base64
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "build"), str(Path(__file__).resolve().parent)]
import check_deployment as tool
import disk
import installed
import test_installed_size as base  # Disk builder. Its own test cases stay in their module.

TOOL = ROOT / "tools/check_deployment.py"
HANDOFF = ROOT / "docs/handoffs/I02-deployment.md"
RECORD = ROOT / "docs/installation/deployment-record.md"
MIB = disk.MIB
BLOCK = tool.BLOCK
KERNEL = "7.3.8-arch1-1"
SALT = bytes(range(32))
LEAVES = 1 + 1 + 128  # Hash blocks before the lowest level: superblock, top and middle
FILES = {"EFI/Linux/softwareos-a.efi": "uki", "EFI/BOOT/BOOTX64.EFI": "loader",
         "LOADER/loader.conf": b"default softwareos-a.efi\ntimeout 0\neditor no\n"}
PRINTABLE = re.compile(r"[\x20-\x7e]*")
RAISED = set()  # Every reason a test has seen, for the coverage test
SEEN = {}  # Facts of disks that the running test does not write to


def salted(data):
    return hashlib.sha256(SALT + data).digest()


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def pe(sections, certificate):
    """A minimal PE32+ file with a certificate table, laid out like sbsign's output."""
    start, table = 0x80, 0x80 + 24 + 240
    offset = -(-(table + 40 * len(sections)) // 512) * 512
    rows = body = b""
    for name, data in sections.items():
        stored = data.ljust(-(-len(data) // 512) * 512, b"\0")
        rows += struct.pack("<8s4I16x", name, len(data), 0x1000, len(stored), offset + len(body))
        body += stored
    signature = struct.pack("<IHH", 8 + len(certificate) + 8, 0x200, 2) + b"\x30\x82ab" \
        + certificate + b"tail"
    header = bytearray(offset)
    header[:2], header[0x3C:0x40] = b"MZ", struct.pack("<I", start)
    struct.pack_into("<4sHH12xH", header, start, b"PE\0\0", 0x8664, len(sections), 240)
    struct.pack_into("<H", header, start + 24, 0x20B)
    struct.pack_into("<II", header, start + 24 + 144, offset + len(body), len(signature))
    header[table:table + len(rows)] = rows
    return bytes(header) + body + signature


def fat_name(name):
    """Return directory rows for the long name, if it needs one, and the 8.3 name."""
    stem, _, extension = name.partition(".")
    if len(stem) <= 8 and len(extension) <= 3 and name == name.upper():
        return [], stem.ljust(8).encode() + extension.ljust(3).encode()
    short = (stem[:6].upper() + "~1").ljust(8).encode() + extension[:3].upper().ljust(3).encode()
    checksum = 0
    for byte in short:
        checksum = ((checksum & 1) * 128 + (checksum >> 1) + byte) % 256
    text = name.encode("utf-16-le")
    if len(text) % 26:
        text += b"\0\0"
    text = text.ljust(-(-len(text) // 26) * 26, b"\xff")
    rows = []
    for number in range(len(text) // 26, 0, -1):
        part = text[(number - 1) * 26:number * 26]
        last = 0x40 if number == len(text) // 26 else 0
        rows.append(bytes([number | last]) + part[:10] + b"\x0f\0" + bytes([checksum])
                    + part[10:22] + b"\0\0" + part[22:])
    return rows, short


class Deployment(base.Synthetic):
    """A build folder like build/installed.py leaves, with a real hash tree and boot files."""

    def __init__(self, folder, login=True, files=None, root=None):
        folder.mkdir(parents=True, exist_ok=True)
        super().__init__(folder)
        self.folder, self.login = folder, login
        self.certificate = hashlib.sha512(str(login).encode()).digest() * 8
        self.complete()
        self.blocks = {0: None, 5: b"five" * 1024, 130: b"next group" + bytes(BLOCK - 10),
                       2097151: b"last" * 1024, **(root or {})}
        self.root_hash = self.tree()
        self.cmdline = installed.command_line(self.plan, self.root_hash, login)
        self.esp(files or {})
        self.record = {"iso_sha256": sha("iso"), "lock_sha256": sha("lock"),
                       "cmdline": self.cmdline, "kernel": KERNEL,
                       "disk_sha256": sha(f"disk {login}")}
        self.save()

    def tree(self):
        leaves = bytearray(salted(bytes(BLOCK)) * (self.size("system-a") // BLOCK))
        for number, data in self.blocks.items():
            offset = self.start("system-a") + number * BLOCK
            if data is None:
                with self.path.open("rb") as stream:
                    stream.seek(offset)
                    data = stream.read(BLOCK)
            else:
                self.write(offset, data)
            leaves[number * 32:number * 32 + 32] = salted(data)
        levels, known = [bytes(leaves)], {}
        while len(levels[0]) > BLOCK:
            upper = b""
            for at in range(0, len(levels[0]), BLOCK):
                block = levels[0][at:at + BLOCK]
                if block not in known:
                    known[block] = salted(block)
                upper += known[block]
            levels.insert(0, upper.ljust(-(-len(upper) // BLOCK) * BLOCK, b"\0"))
        self.write(self.start("verity-a") + 88, SALT)
        self.write(self.start("verity-a") + BLOCK, b"".join(levels))
        return salted(levels[0]).hex()

    def esp(self, changes):
        """Write the FAT32 ESP. changes maps a path to new bytes, or None to leave it out."""
        files = {**FILES, **changes}
        self.fat = [0x0FFFFFF8, 0x0FFFFFFF]
        self.fat32(used=0)
        start = self.start("esp")
        self.clusters = start + (32 + 2 * 1022) * 512
        self.write(start + 44, struct.pack("<I", 2))
        folders = {"": [self.allocate(1), []]}
        self.uki = pe({b".osrel": b"ID=softwareos\n", b".cmdline": self.cmdline.encode(),
                       b".uname": KERNEL.encode(), b".linux": b"kernel" * 2000},
                      self.certificate)
        self.loader = pe({b".text": b"loader"}, self.certificate)
        self.places = {}
        for path, data in files.items():
            if data is None:
                continue
            data = {"uki": self.uki, "loader": self.loader}.get(data, data) \
                if isinstance(data, str) else data
            parent, _, name = path.rpartition("/")
            prefix = ""
            for part in parent.split("/") if parent else ():
                child = f"{prefix}{part}/"
                if child not in folders:
                    folders[child] = [self.allocate(1), []]
                    folders[prefix][1].append((part, 0x10, folders[child][0], 0))
                prefix = child
            first = self.allocate(-(-len(data) // BLOCK)) if data else 0
            self.places[path] = self.clusters + (first - 2) * BLOCK
            if data:
                self.write(self.places[path], data)
            folders[prefix][1].append((name, 0x20, first, len(data)))
        for first, rows in folders.values():
            content = b""
            for name, kind, cluster, length in rows:
                long, short = fat_name(name)
                content += b"".join(long) + struct.pack("<11sB8xH4xHI", short, kind,
                                                        cluster >> 16, cluster & 0xFFFF, length)
            self.write(self.clusters + (first - 2) * BLOCK, content.ljust(BLOCK, b"\0"))
        self.write(start + 32 * 512, struct.pack(f"<{len(self.fat)}I", *self.fat))

    def allocate(self, count):
        first = len(self.fat)
        self.fat += [*range(first + 1, first + count), 0x0FFFFFFF]
        return first

    def save(self, **changes):
        """Write build.json, gpt.json and test-cert.pem."""
        text = base64.encodebytes(self.certificate).decode()
        pem = f"-----BEGIN CERTIFICATE-----\n{text}-----END CERTIFICATE-----\n".encode()
        (self.folder / "test-cert.pem").write_bytes(pem)
        self.record["test_cert_sha256"] = hashlib.sha256(pem).hexdigest()
        (self.folder / "build.json").write_text(json.dumps({**self.record, **changes}))
        rows = [{"node": f"/x{number}", "start": row["first"], "name": row["name"],
                 "size": row["last"] - row["first"] + 1, "type": row["type"].upper(),
                 "uuid": row["id"].upper()} for number, row in enumerate(self.rows)]
        (self.folder / "gpt.json").write_text(json.dumps({"label": "gpt", "partitions": rows}))

    @contextlib.contextmanager
    def changed(self, offset, data):
        with self.path.open("r+b") as stream:
            stream.seek(offset)
            before = stream.read(len(data))
        self.write(offset, data)
        try:
            yield self
        finally:
            self.write(offset, before)

    def tree_block(self, number):
        """The offset of a hash block, counted from the superblock."""
        return self.start("verity-a") + number * BLOCK

    def source(self):
        return {"bytes": self.mib * MIB, "sha256": self.record["disk_sha256"],
                "layout": [[p.name, p.start, p.size] for p in self.plan.values()]}


def setUpModule():
    global FOLDER, LOGIN, STORAGE
    FOLDER = Path(tempfile.mkdtemp(prefix="deployment-"))
    unittest.addModuleCleanup(shutil.rmtree, FOLDER)
    LOGIN = Deployment(FOLDER / "login")
    STORAGE = Deployment(FOLDER / "storage", login=False, root={9: b"storage " * 512})


class Case(unittest.TestCase):
    writes = True  # Whether a test may write to the login disk itself

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="case-", dir=FOLDER))
        self.addCleanup(shutil.rmtree, self.folder)
        for image in (LOGIN, STORAGE):
            self.addCleanup(image.save)
        self.lock = self.file("lock.json", {"packages": [
            {"name": "bash", "version": "5.3-1", "live": True}]})
        self.lock_sha256 = hashlib.sha256(self.lock.read_bytes()).hexdigest()
        for image in (LOGIN, STORAGE):
            image.record["lock_sha256"] = self.lock_sha256
            image.save()
        self.evidence = {
            "boot": {"disk_sha256": STORAGE.record["disk_sha256"], "firmware_sha256": [],
                     "clean": ["qemu"], "changed_byte": 537920512, "damaged": ["qemu"]},
            "installer": {"source": STORAGE.source(), "results": dict(tool.INSTALLER)},
            "login": {"source": LOGIN.source(), "identity_sha256": [sha("a"), sha("b")]}}

    def file(self, name, value):
        path = self.folder / name
        path.write_text(value if isinstance(value, str) else json.dumps(value))
        return path

    def check(self, evidence=None, sibling="storage", digests=None, **options):
        """Check the pair with every report. The disk digests are the recorded ones."""
        folder = STORAGE.folder if sibling == "storage" else sibling
        reports = self.evidence if evidence is None else evidence
        paths = [self.file(f"{name}.json", report) for name, report in reports.items()]
        saved = digests or {os.stat(image.path).st_ino: image.record["disk_sha256"]
                            for image in (LOGIN, STORAGE)}
        options.setdefault("lock", self.lock)
        inspect = tool.inspect_disk

        def cached(path, label, own, digest, pool):
            """Read a disk once if no test writes to it, as for the storage-check disk."""
            if label.startswith("installed") or self.writes and path != STORAGE.path:
                return inspect(path, label, own, digest, pool)
            if path not in SEEN:
                SEEN[path] = inspect(path, label, own, False, pool)
            return {**SEEN[path], "sha256": saved[path.stat().st_ino] if digest else None}

        with mock.patch.object(tool, "inspect_disk", cached), mock.patch.object(
                tool, "disk_digest", lambda image: saved[os.fstat(image.fd).st_ino]):
            result = tool.check(LOGIN.folder, folder, evidence=paths, **options)
        RAISED.update(code for code, _ in result["reasons"])
        lines = tool.render(result) + [json.dumps(tool.as_json(result))]
        for line in lines:
            self.assertRegex(line, PRINTABLE)
            self.assertNotIn("PARTUUID", line)
        return result

    def expect(self, verdict, *reasons, **options):
        result = self.check(**options)
        self.assertEqual((sorted(result["reasons"], key=str), result["verdict"]),
                         (sorted(reasons, key=str), verdict))
        return result


class Complete(Case):
    def test_pair_with_every_run_is_consistent(self):
        result = self.expect("CONSISTENT")
        self.assertEqual(tool.EXIT[result["verdict"]], 0)
        self.assertEqual(result["evidence"], [("boot", "sibling"), ("installer", "sibling"),
                                              ("login", "build")])
        main = dict(tool.describe(result["builds"][0]))
        self.assertEqual(main, {
            "Variant": "login", "ISO SHA-256": sha("iso"), "Lock SHA-256": self.lock_sha256,
            "Kernel": KERNEL, "Disk SHA-256": sha("disk True"), "Disk size": "18178 MiB",
            "Root hash": LOGIN.root_hash,
            "Boot file SHA-256": hashlib.sha256(LOGIN.uki).hexdigest(),
            "Loader SHA-256": hashlib.sha256(LOGIN.loader).hexdigest(),
            "Damaged root blocks": "0 of 2097152", "Damaged hash blocks": "0"})
        self.assertIn("evidence login on build: D03 login, persistence and recovery on two "
                      "installations", tool.render(result))
        saved = tool.as_json(result)
        self.assertEqual((saved["schema"], saved["builds"][1]["variant"], saved["evidence"][0]),
                         (1, "storage-check", {"kind": "boot", "disk": "sibling"}))
        self.assertEqual(saved["builds"][0]["root_hash"], LOGIN.root_hash)

    def test_inputs_are_not_changed(self):
        paths = [path for image in (LOGIN, STORAGE) for path in image.folder.iterdir()]
        before = [(path.stat().st_mtime_ns, path.stat().st_blocks) for path in paths]
        self.check()
        self.assertEqual([(path.stat().st_mtime_ns, path.stat().st_blocks) for path in paths],
                         before)

    def test_whole_disk_digest(self):
        path = self.folder / "small"
        data = random.Random(1).randbytes(9 * MIB + 7)
        path.write_bytes(data)
        fd = os.open(path, os.O_RDONLY)
        self.addCleanup(os.close, fd)
        self.assertEqual(tool.disk_digest(tool.size.Image(fd)), hashlib.sha256(data).hexdigest())

    def test_digest_and_skipping_it(self):
        other = {os.stat(LOGIN.path).st_ino: sha("other"),
                 os.stat(STORAGE.path).st_ino: STORAGE.record["disk_sha256"]}
        self.expect("INCONSISTENT", ("disk-digest-differs", "build"), digests=other)
        result = self.expect("INCOMPLETE", ("disk-digest-skipped", "build"),
                             ("disk-digest-skipped", "sibling"), digest=False)
        self.assertIn("  Disk SHA-256         not checked", tool.render(result))


class Blocks(Case):
    def damage(self, result, label="build"):
        entry, = [entry for entry in result["builds"] if entry["label"] == label]
        slot = entry["facts"]["slot"]
        return (slot["damaged_hash_blocks"], slot["damaged_root_blocks"],
                slot["first_damaged_block"])

    def test_changed_root_block(self):
        root = LOGIN.start("system-a")
        for block, data in ((5, b"x"), (130, b"x"), (2097151, b"x"), (4, b"x"), (90000, b"x")):
            with self.subTest(block=block), LOGIN.changed(root + block * BLOCK + 9, data):
                result = self.expect("INCONSISTENT", ("root-blocks-damaged", "build"))
                self.assertEqual(self.damage(result), (0, 1, block))
                self.assertIn(f"  Damaged root blocks  1 of 2097152, first {block}",
                              tool.render(result))

    def test_several_changed_blocks_are_counted(self):
        root = LOGIN.start("system-a")
        with LOGIN.changed(root + 129 * BLOCK, b"x" * (3 * BLOCK)), \
                LOGIN.changed(root + 700 * BLOCK, b"y"), \
                LOGIN.changed(root + 90000 * BLOCK, b"z"):
            self.assertEqual(self.damage(self.check()), (0, 5, 129))

    def test_changed_hash_block_on_each_level(self):
        for number, damaged, reasons in (
                (1, (1, 0, None), ("root-hash-differs", "hash-blocks-damaged")),
                (2 + 100, (2, 0, None), ("hash-blocks-damaged",)),
                (LEAVES + 16000, (1, 1, 16000 * 128), ("hash-blocks-damaged",
                                                      "root-blocks-damaged")),
                (LEAVES, (1, 1, 0), ("hash-blocks-damaged", "root-blocks-damaged"))):
            with self.subTest(number=number), \
                    LOGIN.changed(LOGIN.tree_block(number), b"\xff" * 32):
                result = self.expect("INCONSISTENT", *((code, "build") for code in reasons))
                self.assertEqual(self.damage(result), damaged)

    def test_hash_tree_for_other_settings_is_not_used(self):
        start = LOGIN.start("verity-a")
        for offset, data, extra in ((80, struct.pack("<H", 257), ()),
                                    (12, struct.pack("<I", 0), ("verity-missing",)),
                                    (32, b"sha512", ()),
                                    (64, struct.pack("<I", 8192), ("verity-data-differs",)),
                                    (72, struct.pack("<Q", 5), ("verity-data-differs",))):
            with self.subTest(offset=offset), LOGIN.changed(start + offset, data):
                result = self.check()
                self.assertEqual(result["verdict"], "INCONSISTENT")
                codes = {code for code, _ in result["reasons"]}
                self.assertLessEqual({"hash-tree-unsupported", *extra}, codes)
                self.assertNotIn("root-hash-differs", codes)
                self.assertIn("  Root hash            not checked", tool.render(result))

    def test_salt_is_part_of_every_digest(self):
        with LOGIN.changed(LOGIN.start("verity-a") + 88, b"\x55"):
            result = self.check()
        self.assertIn(("root-hash-differs", "build"), result["reasons"])
        self.assertEqual(self.damage(result)[1], 2097152)

    def test_groups_with_data(self):
        path = self.folder / "sparse"
        with path.open("wb") as stream:
            stream.truncate(64 * tool.GROUP)
            for offset, length in ((0, 10), (5 * tool.GROUP - 1, 2), (63 * tool.GROUP, 1)):
                stream.seek(offset)
                stream.write(b"x" * length)
        fd = os.open(path, os.O_RDONLY)
        self.addCleanup(os.close, fd)
        found = tool.data_groups(fd, 0, 64 * tool.GROUP)
        self.assertLessEqual({0, 4, 5, 63}, found)
        self.assertLess(len(found), 32)
        self.assertEqual(tool.data_groups(fd, 6 * tool.GROUP, 50 * tool.GROUP), set())
        self.assertIn(3, tool.data_groups(fd, 60 * tool.GROUP, 4 * tool.GROUP))


class BootFiles(Case):
    def esp(self, *reasons, verdict="INCONSISTENT", **files):
        """Rewrite the ESP with changed files, check it and put the good one back."""
        LOGIN.esp({{"uki": "EFI/Linux/softwareos-a.efi", "loader": "EFI/BOOT/BOOTX64.EFI",
                    "config": "LOADER/loader.conf"}.get(name, name): data
                   for name, data in files.items()})
        self.addCleanup(LOGIN.esp, {})
        return self.expect(verdict, *((code, "build") for code in reasons))

    def uki(self, **changes):
        sections = {b".cmdline": LOGIN.cmdline.encode(), b".uname": KERNEL.encode()}
        certificate = changes.pop("certificate", LOGIN.certificate)
        sections.update({f".{name}".encode(): data for name, data in changes.items()})
        return pe(sections, certificate)

    def test_boot_file_must_match_the_record(self):
        self.esp(verdict="CONSISTENT", uki=self.uki())
        self.esp(verdict="CONSISTENT", uki=self.uki(cmdline=LOGIN.cmdline.encode() + b"\n\0"))
        self.esp("command-line-differs", uki=self.uki(cmdline=LOGIN.cmdline.encode() + b" init=x"))
        self.esp("kernel-differs", uki=self.uki(uname=b"7.3.9-arch1-1"))
        self.esp("signer-differs", uki=self.uki(certificate=STORAGE.certificate))
        self.esp("signer-differs", loader=pe({b".text": b""}, b"none"))
        # The recorded certificate counts only in the certificate table.
        self.esp("signer-differs", uki=self.uki(linux=LOGIN.certificate,
                                                certificate=STORAGE.certificate))
        self.esp("command-line-differs", "kernel-differs", uki=pe({}, LOGIN.certificate))

    def test_loader_configuration(self):
        for text in (b"timeout 0\neditor no\n", b"default softwareos-a.efi\neditor yes\n",
                     b"default softwareos-b.efi\neditor no\n", b"", b"\xff\xfe"):
            with self.subTest(text=text):
                self.esp("boot-config-differs", config=text)

    def test_only_the_three_boot_files_belong_on_the_build(self):
        self.esp("boot-files-differ", "boot-config-differs", config=None)
        self.esp("boot-files-differ", "command-line-differs", "kernel-differs", uki=None)
        self.esp("boot-files-differ", loader=None)
        self.esp("boot-files-differ", **{"EFI/Linux/other.efi": b"x"})
        self.esp("boot-files-differ", **{"LOADER/random-seed": bytes(32)})

    def test_names_ignore_case(self):
        self.esp(verdict="CONSISTENT", config=None,
                 **{"loader/LOADER.CONF": FILES["LOADER/loader.conf"]})
        LOGIN.esp({})
        self.assertEqual(self.check()["verdict"], "CONSISTENT")

    def test_names_that_differ_only_in_case_are_refused(self):
        self.esp("boot-files-damaged", **{"loader/LOADER.CONF": b"editor yes\n"})

    def test_reserved_table_bits_are_ignored(self):
        first = (LOGIN.places["EFI/Linux/softwareos-a.efi"] - LOGIN.clusters) // BLOCK + 2
        entry = LOGIN.start("esp") + 32 * 512 + 4 * first
        with LOGIN.changed(entry, struct.pack("<I", 0xF0000000 | first + 1)):
            self.expect("CONSISTENT")

    def test_first_cluster_uses_both_halves(self):
        row = struct.pack("<11sB8xH4xHI", b"BIG        ", 0x20, 1, 2, 7)
        self.assertEqual(list(tool.entries(row)), [("BIG", False, 65538, 7)])

    def test_long_name_must_belong_to_its_short_name(self):
        rows, short = fat_name("softwareos-a.efi")
        self.assertEqual(tool.long_name(rows[::-1], short), "softwareos-a.efi")
        self.assertIsNone(tool.long_name(rows[::-1], b"OTHER      "))
        self.assertIsNone(tool.long_name(rows, short))
        self.assertIsNone(tool.long_name([], short))
        self.assertEqual(tool.short_name(short.ljust(32)), "SOFTWA~1.EFI")
        self.assertEqual(tool.short_name(b"LOADER     ".ljust(32)), "LOADER")

    def test_deleted_volume_and_dot_entries_are_skipped(self):
        def row(name, kind=0x20):
            return struct.pack("<11sB20x", name, kind)

        rows, short = fat_name("loader.conf")
        data = b"".join([row(b"VOLUME     ", 0x08), row(b".          ", 0x10),
                         row(b"..         ", 0x10), row(b"\xe5ONE    TXT"), *rows, row(short),
                         rows[0], row(b"\xe5WO        "), row(b"A       B  "), row(b"\0" * 11),
                         row(b"AFTER      ")])
        self.assertEqual([name for name, *_ in tool.entries(data)], ["loader.conf", "A.B"])

    def test_damaged_esp_is_reported(self):
        fat, start = LOGIN.start("esp") + 32 * 512, LOGIN.start("esp")
        root = LOGIN.clusters
        uki = LOGIN.places["EFI/Linux/softwareos-a.efi"]
        first = (uki - root) // BLOCK + 2
        for name, offset, data in (
                ("root folder loops", fat + 8, struct.pack("<I", 2)),
                ("root folder ends in a free cluster", fat + 8, struct.pack("<I", 0)),
                ("root folder is free", start + 44, struct.pack("<I", 0)),
                ("root folder outside", start + 44, struct.pack("<I", 10 ** 9)),
                ("file chain ends early", fat + 4 * first, struct.pack("<I", 0x0FFFFFFF)),
                ("folder points to itself", root + 26, struct.pack("<H", 2)),
                ("not a PE file", uki, b"ZM"), ("no PE header", uki + 0x80, b"XX"),
                ("PE header outside", uki + 0x3C, struct.pack("<I", 1 << 30)),
                ("not PE32+", uki + 0x80 + 24, b"\x0b\x01"),
                ("too many sections", uki + 0x86, b"\xff\xff")):
            with self.subTest(name), LOGIN.changed(offset, data):
                self.expect("INCONSISTENT", ("boot-files-damaged", "build"))

    def test_oversized_file_is_refused(self):
        image = tool.size.Image(os.open(LOGIN.path, os.O_RDONLY))
        self.addCleanup(os.close, image.fd)
        esp = tool.Esp(image, LOGIN.start("esp"))
        first = (LOGIN.places["EFI/Linux/softwareos-a.efi"] - LOGIN.clusters) // BLOCK + 2
        length = len(LOGIN.uki)
        with mock.patch.object(tool, "BOOT_LIMIT", length):
            self.assertEqual(esp.read(first, length), LOGIN.uki)
        with mock.patch.object(tool, "BOOT_LIMIT", length - 1), \
                self.assertRaises(tool.Damaged):
            esp.read(first, length)

    def test_unreadable_file_system_is_not_searched(self):
        with LOGIN.changed(LOGIN.start("esp") + 510, b"\0\0"):
            result = self.expect("INCONSISTENT", ("esp-not-fat32", "build esp"))
        self.assertIn("  Boot file SHA-256    missing", tool.render(result))


class Copies(Case):
    """Used installations: other state, home and seed files, the same system part."""

    @classmethod
    def setUpClass(cls):
        cls.copy = FOLDER / "copy.raw"
        subprocess.run(["cp", "--sparse=always", LOGIN.path, cls.copy], check=True)
        cls.used = object.__new__(Deployment)
        cls.used.__dict__.update(LOGIN.__dict__, path=cls.copy)
        cls.addClassCleanup(cls.copy.unlink)
        cls.used.esp({"LOADER/random-seed": b"r" * 32, "LOADER/boot-secret-mixin": b"m" * 32})
        cls.used.ext4("state", used=9000)
        cls.used.ext4("home", used=50000)

    def copies(self, verdict, *reasons, **options):
        return self.expect(verdict, *((code, f"installed 1{where}") for code, where in reasons),
                           installed=[self.copy], **options)

    def test_used_copy_still_holds_the_deployment(self):
        result = self.copies("CONSISTENT", ("boot-seeds-present", ""))
        entry, = result["installed"]
        self.assertEqual(entry["facts"]["slot"]["root_hash"], LOGIN.root_hash)
        self.assertIsNone(entry["facts"]["sha256"])
        self.assertIn("installed 1:", tool.render(result))
        self.assertEqual(tool.as_json(result)["installed"][0]["label"], "installed 1")

    def test_changes_to_the_system_part_are_found(self):
        used = self.used
        seeds = ("boot-seeds-present", "")
        with used.changed(used.start("system-a") + 5 * BLOCK, b"x"):
            self.copies("INCONSISTENT", seeds, ("root-blocks-damaged", ""))
        with used.changed(used.places["EFI/Linux/softwareos-a.efi"] + len(LOGIN.uki) - 1, b"!"):
            self.copies("INCONSISTENT", seeds, ("boot-digest-differs", ""))
        rows = [dict(row) for row in used.rows]
        rows[5]["id"] = "00000000-0000-0000-0000-000000000005"
        used.gpt(rows)
        self.copies("INCONSISTENT", seeds, ("partition-ids-differ", ""))
        used.gpt()

    def test_damaged_home_does_not_hide_a_good_system(self):
        with self.used.changed(self.used.start("home") + 1024 + 0x38, b"\0\0"):
            result = self.copies("INCONSISTENT", ("boot-seeds-present", ""),
                                 ("ext4-missing", " home"))
        self.assertEqual(result["installed"][0]["facts"]["slot"]["damaged_root_blocks"], 0)

    def test_only_seed_files_of_the_right_size_may_be_added(self):
        for files in ({"LOADER/random-seed": b"r" * 33}, {"LOADER/other": b"r" * 32},
                      {"EFI/Linux/softwareos-b.efi": b"r" * 32}):
            with self.subTest(files=files):
                self.used.esp(files)
                self.copies("INCONSISTENT", ("boot-files-differ", ""))
        self.used.esp({"LOADER/random-seed": b"r" * 32, "LOADER/boot-secret-mixin": b"m" * 32})

    def test_copy_without_a_partition_table_or_of_another_build(self):
        with self.used.changed(512, b"\0" * 8):
            self.copies("INCONSISTENT", ("gpt-missing", " primary"))
        result = self.check(installed=[STORAGE.path])
        self.assertLessEqual({("root-hash-differs", "installed 1"),
                              ("command-line-differs", "installed 1"),
                              ("signer-differs", "installed 1"),
                              ("partition-ids-differ", "installed 1"),
                              ("boot-digest-differs", "installed 1")}, set(result["reasons"]))

    def test_copies_are_skipped_without_a_build_record(self):
        LOGIN.save(kernel="")
        result = self.check(installed=[self.copy])
        self.assertEqual(result["installed"], [])
        self.assertIn(("build-malformed", "build"), result["reasons"])


class Records(Case):
    writes = False

    def test_malformed_build_record(self):
        good = LOGIN.record
        words = good["cmdline"].split()
        root = next(word for word in words if word.startswith("roothash="))
        for changes in ({"iso_sha256": "x"}, {"lock_sha256": None}, {"disk_sha256": "A" * 64},
                        {"test_cert_sha256": 5}, {"kernel": "7 \x1b[2J"}, {"kernel": ["x"]},
                        {"cmdline": None}, {"cmdline": good["cmdline"].replace(root, "")},
                        {"cmdline": good["cmdline"] + " " + root},
                        {"cmdline": good["cmdline"] + " softwareos.storage-check"},
                        {"cmdline": good["cmdline"].replace(" softwareos.login", "")}):
            with self.subTest(changes=changes):
                LOGIN.save(**changes)
                result = self.check()
                self.assertEqual(result["verdict"], "INVALID")
                self.assertIn(("build-malformed", "build"), result["reasons"])

    def test_unreadable_records(self):
        for name, data, code in (("build.json", "[]", "invalid-json"),
                                 ("build.json", '{"kernel": 1, "kernel": 2}', "invalid-json"),
                                 ("gpt.json", "{", "invalid-json"),
                                 ("build.json", " " * (tool.RECORD_LIMIT + 1), "too-large")):
            with self.subTest(name=name, code=code):
                (LOGIN.folder / name).write_text(data)
                result = self.check()
                self.assertEqual(result["verdict"], "UNREADABLE")
                self.assertIn((code, "build"), result["reasons"])
                LOGIN.save()
        (LOGIN.folder / "build.json").write_bytes(b"\xff")
        self.assertIn(("not-utf8", "build"), self.check()["reasons"])

    def test_certificate(self):
        path = LOGIN.folder / "test-cert.pem"
        good = path.read_bytes()
        path.write_bytes(good.replace(b"\n-----END", b"\n\n-----END"))
        self.expect("INCONSISTENT", ("certificate-differs", "build"))
        for data in (b"", good + good, b"-----BEGIN CERTIFICATE-----\nabc\n"
                     b"-----END CERTIFICATE-----\n", good.replace(b"CERTIFICATE", b"KEY")):
            with self.subTest(data=data[:30]):
                path.write_bytes(data)
                result = self.check()
                self.assertEqual(result["verdict"], "INVALID")
                self.assertLessEqual({("certificate-differs", "build"),
                                      ("certificate-malformed", "build")}, set(result["reasons"]))

    def test_partition_records(self):
        path = LOGIN.folder / "gpt.json"
        good = json.loads(path.read_text())
        for change in (lambda rows: rows.pop(), lambda rows: rows[1].update(size=1),
                       lambda rows: rows[1].update(uuid="x"), lambda rows: rows[0].clear(),
                       lambda rows: rows[2].update(type="x"), lambda rows: rows.insert(0, None)):
            value = json.loads(json.dumps(good))
            change(value["partitions"])
            path.write_text(json.dumps(value))
            self.expect("INCONSISTENT", ("gpt-record-differs", "build"))
        path.write_text(json.dumps({"partitions": "none"}))
        self.expect("INCONSISTENT", ("gpt-record-differs", "build"))

    def test_command_line_must_name_this_disk(self):
        for name in ("system-a", "verity-a"):
            other = LOGIN.cmdline.replace(LOGIN.plan[name].uuid, LOGIN.plan["system-b"].uuid)
            LOGIN.save(cmdline=other)
            self.expect("INCONSISTENT", ("partition-ids-differ", "build"),
                        ("command-line-differs", "build"))
        LOGIN.save(cmdline=LOGIN.cmdline.replace(LOGIN.root_hash, sha("x")))
        self.expect("INCONSISTENT", ("root-hash-differs", "build"),
                    ("command-line-differs", "build"))

    def test_lock(self):
        self.expect("INCOMPLETE", ("lock-not-given", None), lock=None)
        other = self.file("other.json", {"packages": []})
        result = self.check(lock=other)
        self.assertLessEqual({("lock-differs", "build"), ("lock-differs", "sibling")},
                             set(result["reasons"]))
        bad = self.file("bad.json", {"packages": [{"name": "x"}]})
        self.assertIn(("lock-malformed", "lock"), self.check(lock=bad)["reasons"])
        self.expect("UNREADABLE", ("path-missing", "lock"), lock=self.folder / "none")

    def test_sibling(self):
        result = self.check(sibling=None)
        self.assertEqual(result["verdict"], "INCONSISTENT")  # Two reports have no disk now
        self.assertIn(("sibling-missing", None), result["reasons"])
        result = self.check(sibling=LOGIN.folder)
        self.assertIn(("sibling-same-variant", "sibling"), result["reasons"])
        for changes in ({"iso_sha256": sha("other")}, {"kernel": "7.3.9-arch1-1"}):
            with self.subTest(changes=changes):
                STORAGE.save(**changes)
                self.assertIn(("sibling-differs", "sibling"), self.check()["reasons"])

    def test_storage_check_disk_is_not_the_recorded_deployment(self):
        LOGIN.save()
        result = tool.check(STORAGE.folder, lock=self.lock, digest=False)
        self.assertEqual(result["verdict"], "INCOMPLETE")
        self.assertIn(("not-login-build", "build"), result["reasons"])
        RAISED.add("not-login-build")

    def test_bad_paths(self):
        for folder in (self.folder / "none", self.lock):
            result = tool.check(folder, digest=False)
            self.assertEqual(result["verdict"], "UNREADABLE")
            self.assertEqual(result["builds"], [])
        folder = self.folder / "linked"
        folder.mkdir()
        for name in ("build.json", "gpt.json", "test-cert.pem"):
            shutil.copyfile(LOGIN.folder / name, folder / name)
        path = folder / "installed.raw"
        for make, remove in ((lambda: path.symlink_to(LOGIN.path), path.unlink),
                             (lambda: os.mkfifo(path), path.unlink), (path.mkdir, path.rmdir)):
            make()
            result = tool.check(folder, digest=False)
            self.assertIn(("not-regular-file", "build"), result["reasons"])
            remove()
        path.write_bytes(b"x")
        self.assertIn(("not-whole-mib", "build"), tool.check(folder, digest=False)["reasons"])
        path.write_bytes(bytes(MIB))
        self.assertIn(("size-out-of-range", "build"),
                      tool.check(folder, digest=False)["reasons"])


class Evidence(Case):
    writes = False

    def test_missing_runs(self):
        for name in self.evidence:
            with self.subTest(name=name):
                self.expect("INCOMPLETE", ("evidence-missing", name), evidence={
                    key: value for key, value in self.evidence.items() if key != name})

    def test_login_must_run_on_the_recorded_disk(self):
        self.evidence["login"]["source"] = STORAGE.source()
        result = self.expect("INCOMPLETE", ("evidence-missing", "login"))
        self.assertIn(("login", "sibling"), result["evidence"])

    def test_other_disks_do_not_count(self):
        self.evidence["boot"]["disk_sha256"] = sha("other")
        self.expect("INCONSISTENT", ("evidence-other-disk", "evidence 1"),
                    ("evidence-missing", "boot"))

    def test_partial_installer_run(self):
        for results in ({"interactive": "CANCELLED"}, {},
                        {**tool.INSTALLER, "mounted": "COPIED"}):
            with self.subTest(results=results):
                self.evidence["installer"]["results"] = results
                self.expect("INCOMPLETE", ("evidence-partial", "evidence 2"),
                            ("evidence-missing", "installer"))

    def test_layout_must_be_the_disks(self):
        for changes in ({"bytes": 5}, {"layout": []}, {"layout": None}):
            with self.subTest(changes=changes):
                self.evidence["login"]["source"] = {**LOGIN.source(), **changes}
                self.expect("INCONSISTENT", ("evidence-layout-differs", "evidence 3"),
                            ("evidence-missing", "login"))

    def test_malformed_reports(self):
        login, boot = self.evidence["login"], self.evidence["boot"]
        for report in ({}, {**boot, "damaged": []}, {**boot, "clean": None},
                       {**boot, "changed_byte": True}, {**boot, "disk_sha256": "x"},
                       {**login, "identity_sha256": [sha("a")]},
                       {**login, "identity_sha256": [sha("a"), sha("a")]},
                       {**login, "identity_sha256": [sha("a"), 5]},
                       {**login, "results": {}}, {**login, "source": []},
                       {**login, "source": {"sha256": None}},
                       {"source": LOGIN.source(), "results": []}):
            with self.subTest(report=str(report)[:60]):
                result = self.check(evidence={"only": report})
                self.assertEqual(result["verdict"], "INVALID")
                self.assertIn(("evidence-malformed", "evidence 1"), result["reasons"])
        result = tool.check(LOGIN.folder, evidence=[self.folder / "none"], digest=False)
        self.assertIn(("path-missing", "evidence 1"), result["reasons"])


class CommandLine(Case):
    def run_tool(self, *args):
        return subprocess.run([sys.executable, "-I", "-B", str(TOOL), *map(str, args)],
                              capture_output=True, text=True, timeout=60)

    def test_isolated_run(self):
        reports = [self.file(f"{name}.json", report) for name, report in self.evidence.items()]
        args = [LOGIN.folder, "--sibling", STORAGE.folder, "--lock", self.lock, "--skip-digest",
                "--installed", LOGIN.path]
        for report in reports:
            args += ["--evidence", report]
        result = self.run_tool(*args)
        self.assertEqual((result.returncode, result.stderr), (1, ""))
        self.assertEqual(result.stdout.splitlines()[0], "Deployment check: INCOMPLETE")
        self.assertIn("installed 1:", result.stdout)
        value = json.loads(self.run_tool(*args, "--json").stdout)
        self.assertEqual([entry["code"] for entry in value["reasons"]],
                         ["disk-digest-skipped"] * 2)

    def test_exit_status(self):
        self.assertEqual(self.run_tool().returncode, 2)
        self.assertEqual(self.run_tool(self.folder / "none").returncode, 3)
        out = io.StringIO()
        with mock.patch.object(tool, "check", return_value={
                "verdict": "CONSISTENT", "builds": [], "installed": [], "evidence": [],
                "reasons": []}) as check:
            self.assertEqual(tool.main(["x", "--skip-digest"], out), 0)
        check.assert_called_once_with("x", None, None, [], [], False)
        self.assertEqual(out.getvalue(), "Deployment check: CONSISTENT\n")


class Damage(Case):
    def test_random_damage_never_raises(self):
        """Flip bytes in every structure the check parses. It must always give a verdict."""
        source = random.Random(20261224)
        places = [(512, 512), (1024, 1024), (LOGIN.start("esp"), 96),
                  (LOGIN.start("esp") + 32 * 512, 64), (LOGIN.clusters, 5 * BLOCK),
                  (LOGIN.places["EFI/Linux/softwareos-a.efi"], 1024),
                  (LOGIN.start("verity-a"), 512)]
        for _ in range(40):
            offset, length = source.choice(places)
            at = offset + source.randrange(length)
            with self.subTest(at=at), LOGIN.changed(at, source.randbytes(source.choice((1, 4)))):
                result = tool.check(LOGIN.folder, digest=False)
                self.assertIn(result["verdict"], tool.EXIT)
                tool.render(result)


class Contracts(unittest.TestCase):
    def constant(self, path, name):
        for node in ast.parse((ROOT / path).read_text()).body:
            if isinstance(node, ast.Assign) and node.targets[0].id == name:
                return ast.literal_eval(node.value)
        self.fail(f"{path} has no {name}")

    def test_runner_reports(self):
        self.assertEqual(self.constant("tests/vm/installer.py", "CASES"), tool.INSTALLER)
        for path, texts in (("tests/vm/installed_boot.py", (
                'report = {"disk_sha256": expected', 'report["clean"]', 'report["changed_byte"]',
                'report["damaged"]')), ("tests/vm/installer.py", (
                    '{"source": plan, "results": results}',
                    '"layout": [[p.name, p.start, p.size] for p in parts.values()]')),
                ("tests/vm/state.py", ('{"source": plan, "identity_sha256": identities}',))):
            code = (ROOT / path).read_text()
            for text in texts:
                self.assertIn(text, code)

    def test_builder(self):
        code = (ROOT / "build/installed.py").read_text()
        config, = re.findall(r'config\.write_text\("(.*?)"\)', code)
        self.assertLessEqual(set(tool.CONFIG_LINES), set(config.split("\\n")))
        for text in ('(loader, "EFI/BOOT")', '(uki, "EFI/Linux")', '(config, "loader")',
                     'work / "BOOTX64.EFI", work / "softwareos-a.efi"', '"--hash=sha256"'):
            self.assertIn(text, code)
        for name in ("iso_sha256", "lock_sha256", "disk_sha256", "test_cert_sha256", "kernel",
                     "cmdline"):
            self.assertIn(f'"{name}":', code)

    def test_recovery_offsets_in_the_record(self):
        """The commands in the record name byte offsets, which must be the plan's."""
        text = RECORD.read_text()
        for mib in (disk.MIN_MIB, 20480):
            parts = disk.plan(mib)
            home = parts["home"]
            for part, number in (("state", "17986224128"), ("home", "18523095040"),
                                 ("system-a", "537919488")):
                self.assertEqual(parts[part].start * MIB, int(number))
                self.assertIn(number, text)
            self.assertIn(f"skip={home.start} seek={home.start}", text)
            self.assertIn("SIZE / 1048576 - 17666", text)
            self.assertEqual(mib - 17666, home.size)
        self.assertEqual({int(number) for number in re.findall(r"offset=(\d+)", text)},
                         {parts[name].start * MIB for name in ("system-a", "home")})

    def test_every_reason_is_raised_and_documented(self):
        own = set(tool.REASONS) - set(tool.size.REASONS) - {"too-large", "not-utf8",
                                                            "invalid-json", "lock-malformed"}
        if len(RAISED) > 20:  # Only after the whole module ran
            self.assertEqual(own - RAISED, set())
        rows = re.findall(r"^\| `([a-z0-9-]+)` \| ([a-z]+) \| (.*?) \|$",
                          HANDOFF.read_text(), re.M)
        self.assertEqual({code: (kind, text) for code, kind, text in rows},
                         {code: tool.REASONS[code] for code in own})


if __name__ == "__main__":
    unittest.main()

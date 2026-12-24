# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check that a saved installed disk holds the deployment its build record names, and which
saved guest runs support it. Offline and read-only.

    python3 -I -B tools/check_deployment.py out/d03/build-XXXX --lock locks/arch-x86_64.json \\
        --sibling out/d01/build-XXXX --evidence out/d01/run-XXXX/report.json \\
        --evidence out/d02/run-XXXX/report.json --evidence out/d03/run-XXXX/report.json \\
        [--installed COPY.raw]... [--skip-digest] [--json]

A deployment is one root file system, its dm-verity hash tree and the signed boot file whose
command line holds the root hash. BUILD is a folder from `make login-image` with build.json,
gpt.json, test-cert.pem and installed.raw. The tool compares build.json with the disk itself:
partition IDs, boot files, root hash, every block of the hash tree and root, and the disk
SHA-256. --skip-digest leaves out the last one, which reads the whole disk.

--sibling names a `make image` folder from the same ISO and lock. The D01 boot and D02 installer
checks accept only that storage-check disk. --evidence takes the report.json of a D01, D02 or
D03 run, which the runners write only after every check passed. --installed takes a raw copy of
an installed disk that may have been used. Its system part must still be BUILD's deployment.
State, home and the two seed files that the boot stub adds to the ESP may differ.

Disks and records are untrusted. They are opened read-only without following a final symbolic
link. Nothing is mounted, extracted, executed or written. Output holds only digests, the kernel
version, numbers, fixed labels and fixed text. Exit status:

    0  CONSISTENT    everything given agrees and nothing needed for the record is missing
    1  INCOMPLETE    nothing disagrees, but a build, lock, digest or run is missing
    1  INCONSISTENT  a disk, record or run describes something else, or a block is damaged
    1  INVALID       a build record, certificate or report is malformed
    2                invalid options
    3  UNREADABLE    a path is missing, unreadable or not the expected kind

CONSISTENT is not a qualification. See docs/installation/deployment-record.md.

From Python, check(build, ...) returns a result without raising for bad input. render(result)
gives text lines, as_json(result) a JSON-ready dict and EXIT[result["verdict"]] the exit status.
"""

import argparse
import base64
import binascii
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "build")]
import compare_inventory as records  # noqa: E402  Bounded readers for untrusted files
import disk  # noqa: E402  The layout's single source of truth
import installed_size as size  # noqa: E402  Partition table and file system checks

EXIT = {"CONSISTENT": 0, "INCOMPLETE": 1, "INCONSISTENT": 1, "INVALID": 1, "UNREADABLE": 3}
VERDICTS = {"unreadable": "UNREADABLE", "invalid": "INVALID", "difference": "INCONSISTENT",
            "gap": "INCOMPLETE"}
RECORD_LIMIT = 1 << 20
BOOT_LIMIT = 256 << 20  # The boot file is about 31 MiB.
FOLDER_LIMIT = 1 << 20
ENTRY_LIMIT = 1000  # Files and folders on the ESP. The builder makes seven.
BLOCK = 4096
DIGEST = 32
PER_BLOCK = BLOCK // DIGEST
GROUP = PER_BLOCK * BLOCK  # Root data covered by one block of the lowest hash level
BATCH = 64  # Groups checked per task, 32 MiB
DISKS = 4  # Disks checked side by side
SHA256 = re.compile(r"[0-9a-f]{64}")
KERNEL = re.compile(r"[A-Za-z0-9._+-]{1,64}")
CERTIFICATE = re.compile(rb"-----BEGIN CERTIFICATE-----\n([A-Za-z0-9+/=\n]+)"
                         rb"-----END CERTIFICATE-----\n?")

# FAT and the firmware ignore case, so names are compared in lower case.
UKI = "efi/linux/softwareos-a.efi"
LOADER = "efi/boot/bootx64.efi"
CONFIG = "loader/loader.conf"
CONFIG_LINES = ("default softwareos-a.efi", "editor no")
# systemd's boot stub writes these at the first boot. They are secrets of one installation.
SEEDS = {"loader/random-seed": 32, "loader/boot-secret-mixin": 32}
SLOT = {"system-a": "systemd.verity_root_data", "verity-a": "systemd.verity_root_hash"}
VARIANTS = {"softwareos.login": "login", "softwareos.storage-check": "storage-check"}
INSTALLER = {"wrong": "REFUSED wrong-disk", "mounted": "REFUSED mounted", "cancel": "CANCELLED",
             "changed": "REFUSED changed-id", "interrupt": "BODY STARTED", "install": "COPIED"}
EVIDENCE = {"boot": "D01 clean boot and refused damaged root",
            "installer": "D02 refusals, interruption and verified copy",
            "login": "D03 login, persistence and recovery on two installations"}

LAYOUT = {"unreadable": "unreadable", "problem": "difference", "note": "note"}
REASONS = {
    **{code: (LAYOUT[kind], message) for code, (kind, message) in size.REASONS.items()},
    **{code: records.REASONS[code] for code in ("too-large", "not-utf8", "invalid-json",
                                                "lock-malformed")},
    "build-malformed": ("invalid", "build.json lacks a valid digest, kernel or command line."),
    "certificate-malformed": ("invalid", "test-cert.pem is not one PEM certificate."),
    "evidence-malformed": ("invalid", "The report is not a complete D01, D02 or D03 report."),
    "certificate-differs": ("difference", "test-cert.pem differs from the build record."),
    "lock-differs": ("difference", "The build record names another lock."),
    "gpt-record-differs": ("difference", "gpt.json differs from the disk's partition table."),
    "partition-ids-differ": ("difference", "The command line or the build's disk names other "
                             "partitions."),
    "boot-files-damaged": ("difference", "The ESP or a boot file on it cannot be parsed."),
    "boot-files-differ": ("difference", "The ESP lacks a boot file or holds another file."),
    "boot-config-differs": ("difference", "loader.conf does not select slot A with editing "
                            "off."),
    "command-line-differs": ("difference", "The boot file's command line is not the recorded "
                             "one."),
    "kernel-differs": ("difference", "The boot file's kernel version is not the recorded one."),
    "signer-differs": ("difference", "A boot file does not carry the recorded certificate."),
    "boot-digest-differs": ("difference", "A boot file differs from the build's disk."),
    "hash-tree-unsupported": ("difference", "The hash tree does not use the builder's "
                              "settings, so no block was checked."),
    "root-hash-differs": ("difference", "The hash tree does not give the recorded root hash."),
    "hash-blocks-damaged": ("difference", "Blocks of the hash tree do not match the level "
                            "above."),
    "root-blocks-damaged": ("difference", "Root blocks do not match the hash tree."),
    "boot-seeds-present": ("note", "The ESP holds seed files from a boot. Do not share this "
                           "copy."),
    "disk-digest-differs": ("difference", "The disk's SHA-256 is not the recorded one."),
    "sibling-differs": ("difference", "The sibling comes from another ISO, lock or kernel."),
    "sibling-same-variant": ("difference", "The sibling is not a storage-check disk."),
    "evidence-other-disk": ("difference", "The report is about a disk that was not given."),
    "evidence-layout-differs": ("difference", "The report's disk size or layout is not the "
                                "disk's."),
    "not-login-build": ("gap", "The recorded build is not a login disk."),
    "lock-not-given": ("gap", "No lock was given."),
    "disk-digest-skipped": ("gap", "The disk's SHA-256 was not checked."),
    "sibling-missing": ("gap", "No storage-check disk from the same ISO was given."),
    "evidence-missing": ("gap", "No passing run of this kind was given for the disks."),
    "evidence-partial": ("gap", "The installer report does not hold all six cases."),
}


class Damaged(Exception):
    """The ESP or a PE file does not parse."""


class Findings:
    def __init__(self):
        self.reasons = []

    def add(self, code, where=None):
        if (code, where) not in self.reasons:
            self.reasons.append((code, where))


class Esp:
    """Files on the FAT32 ESP. installed_size.fat32 has already checked its geometry."""

    def __init__(self, image, start):
        boot = image.read(start, size.SECTOR)
        sector, per_cluster, reserved, copies = struct.unpack_from("<HBHB", boot, 11)
        fat_sectors, = struct.unpack_from("<I", boot, 36)
        self.root, = struct.unpack_from("<I", boot, 44)
        self.image, self.cluster = image, sector * per_cluster
        self.table = image.read(start + reserved * sector, fat_sectors * sector)
        self.data = start + (reserved + copies * fat_sectors) * sector

    def read(self, number, length=None):
        """A folder's whole cluster chain from number, or exactly length bytes of a file."""
        chunks, limit = [], len(self.table) // 4
        most = FOLDER_LIMIT if length is None else length
        if most > BOOT_LIMIT:
            raise Damaged
        while 2 <= number < limit and (length is None or len(chunks) * self.cluster < length):
            if len(chunks) * self.cluster >= most:
                raise Damaged
            chunks.append(self.image.read(self.data + (number - 2) * self.cluster, self.cluster))
            number = struct.unpack_from("<I", self.table, 4 * number)[0] & 0x0FFFFFFF
        data = b"".join(chunks)
        # A folder ends with its chain. Its first cluster must be a real one.
        if len(data) < length if length is not None else not data or number < 0x0FFFFFF8:
            raise Damaged
        return data[:length]

    def files(self):
        """Return {lower case path: (first cluster, size)} for every file."""
        found, folders, count = {}, [("", self.root)], 0
        while folders:
            prefix, number = folders.pop()
            for name, folder, first, length in entries(self.read(number)):
                count += 1
                path = prefix + name.lower()
                if count > ENTRY_LIMIT or path in found:
                    raise Damaged
                if folder:
                    folders.append((path + "/", first))
                else:
                    found[path] = (first, length)
        return found


def entries(data):
    """Yield (name, is folder, first cluster, size) for a FAT directory, with long names."""
    parts = []
    for offset in range(0, len(data), 32):
        row = data[offset:offset + 32]
        if row[0] == 0:
            return
        if row[0] == 0xE5:
            parts = []
        elif row[11] == 0x0F:
            parts = [row] if row[0] & 0x40 else [row, *parts]
        else:
            name, parts = long_name(parts, row[:11]) or short_name(row), []
            if row[11] & 0x08 or name in (".", ".."):
                continue
            high, low, length = struct.unpack("<20xH4xHI", row)
            yield name, bool(row[11] & 0x10), high << 16 | low, length


def short_name(row):
    stem, extension = (part.decode("ascii", "replace").rstrip() for part in (row[:8], row[8:11]))
    return f"{stem}.{extension}" if extension else stem


def long_name(parts, short):
    """The long name in parts, ordered from the first, or None if they do not belong to short."""
    checksum = 0
    for byte in short:
        checksum = ((checksum >> 1 | checksum << 7) + byte) & 0xFF
    if not parts or any(row[0] & 0x3F != number or row[13] != checksum
                        for number, row in enumerate(parts, 1)):
        return None
    text = b"".join(row[1:11] + row[14:26] + row[28:32] for row in parts)
    return text.decode("utf-16-le", "replace").split("\0", 1)[0]


def pe_parts(data):
    """Return ({section name: bytes}, certificate table) of a PE32+ file."""
    try:
        start, = struct.unpack_from("<I", data, 0x3C)
        count, optional = struct.unpack_from("<H12xH", data, start + 6)
        magic, = struct.unpack_from("<H", data, start + 24)
        if data[:2] != b"MZ" or data[start:start + 4] != b"PE\0\0" or magic != 0x20B:
            raise Damaged
        table, length = struct.unpack_from("<II", data, start + 168)
        sections = {}
        for index in range(count):
            name, used, _, stored, offset = struct.unpack_from(
                "<8s4I", data, start + 24 + optional + 40 * index)
            sections[name.rstrip(b"\0")] = data[offset:offset + min(used, stored)]
    except struct.error:
        raise Damaged from None
    return sections, data[table:table + length]


def read_boot_files(image, start):
    """Return facts about the three boot files, or raise Damaged."""
    esp = Esp(image, start)
    files = esp.files()
    data = {name: esp.read(*files[name]) for name in (UKI, LOADER, CONFIG) if name in files}
    facts = {"files": {name: length for name, (_, length) in files.items()},
             "digests": {name: hashlib.sha256(content).hexdigest()
                         for name, content in data.items()}}
    facts["config"] = set(CONFIG_LINES) <= set(
        data.get(CONFIG, b"").decode("ascii", "replace").splitlines())
    facts["signatures"] = []
    for name in (UKI, LOADER):
        if name in data:
            sections, table = pe_parts(data[name])
            facts["signatures"].append(table)
            if name == UKI:
                facts["cmdline"], facts["kernel"] = (
                    sections.get(key, b"").decode("utf-8", "replace").rstrip("\0\n")
                    for key in (b".cmdline", b".uname"))
    return facts


def data_groups(fd, start, length):
    """Return the numbers of the root's groups that hold data. The rest are holes, which read
    as zeros."""
    found, offset, end = set(), start, start + length
    while offset < end:
        try:
            offset = os.lseek(fd, offset, os.SEEK_DATA)
        except OSError:  # No data up to the end of the file
            break
        stop = min(end, os.lseek(fd, offset, os.SEEK_HOLE))
        found.update(range((offset - start) // GROUP, (stop - 1 - start) // GROUP + 1))
        offset = stop
    return found


def verify_slot(image, parts, pool):
    """Check slot A against its hash tree. Return None if the tree has other settings.

    dm-verity stores the levels from the top down after the superblock. Each entry is the
    SHA-256 of the salt and one block of the level below, or of the root for the lowest level.
    """
    start, root = parts["verity-a"].start * disk.MIB, parts["system-a"].start * disk.MIB
    blocks = parts["system-a"].size * disk.MIB // BLOCK
    header = image.read(start, size.SECTOR)
    salt_size, = struct.unpack_from("<H", header, 80)
    if (header[:16] != b"verity\0\0" + struct.pack("<II", 1, 1) or salt_size > 256
            or header[32:64] != b"sha256".ljust(32, b"\0")
            or struct.unpack_from("<IIQ", header, 64) != (BLOCK, BLOCK, blocks)):
        return None
    salted = hashlib.sha256(header[88:88 + salt_size])

    def digest(block):
        state = salted.copy()
        state.update(block)
        return state.digest()

    groups = blocks // PER_BLOCK  # The builder's root is a whole number of groups.
    counts = [groups]
    while counts[0] > 1:
        counts.insert(0, -(-counts[0] // PER_BLOCK))
    top = image.read(start + BLOCK, BLOCK)
    above, offset, damaged_hashes = top, start + 2 * BLOCK, 0
    for count in counts[1:-1]:
        level = image.read(offset, count * BLOCK)
        damaged_hashes += sum(digest(level[at * BLOCK:(at + 1) * BLOCK])
                              != above[at * DIGEST:(at + 1) * DIGEST] for at in range(count))
        above, offset = level, offset + count * BLOCK
    used = data_groups(image.fd, root, blocks * BLOCK)
    zeros = digest(bytes(BLOCK)) * PER_BLOCK  # The hash block of a group of zeros

    def check(first):
        """Check a batch of the lowest hash blocks, then the root blocks they cover."""
        count = min(BATCH, groups - first)
        hashes = image.read(offset + first * BLOCK, count * BLOCK)
        expected = above[first * DIGEST:(first + count) * DIGEST]
        data = used.intersection(range(first, first + count))
        if not data and hashes == zeros * count and expected == digest(zeros) * count:
            return 0, 0, None
        wrong, damaged, lowest = 0, 0, None
        for at in range(count):
            block = hashes[at * BLOCK:(at + 1) * BLOCK]
            wrong += digest(block) != expected[at * DIGEST:(at + 1) * DIGEST]
            found = zeros
            if first + at in data:
                content = memoryview(image.read(root + (first + at) * GROUP, GROUP))
                found = b"".join(digest(content[n:n + BLOCK]) for n in range(0, GROUP, BLOCK))
            if found != block:
                differ = [n for n in range(PER_BLOCK) if found[n * DIGEST:(n + 1) * DIGEST]
                          != block[n * DIGEST:(n + 1) * DIGEST]]
                damaged += len(differ)
                lowest = (first + at) * PER_BLOCK + differ[0] if lowest is None else lowest
        return wrong, damaged, lowest

    batches = list(pool.map(check, range(0, groups, BATCH)))
    return {"root_hash": digest(top).hex(), "root_blocks": blocks,
            "damaged_hash_blocks": damaged_hashes + sum(wrong for wrong, _, _ in batches),
            "damaged_root_blocks": sum(damaged for _, damaged, _ in batches),
            "first_damaged_block": next((lowest for *_, lowest in batches
                                         if lowest is not None), None)}


def disk_digest(image):
    state, offset = hashlib.sha256(), 0
    while offset < image.size:
        chunk = image.read(offset, min(8 * disk.MIB, image.size - offset))
        state.update(chunk)
        offset += len(chunk)
    return state.hexdigest()


def inspect_disk(path, label, findings, digest, pool):
    """Read one raw disk. Return its facts, or None if its partitions cannot be used."""
    fd = size.open_image(path)
    try:
        image = size.Image(fd)
        mib, remainder = divmod(image.size, disk.MIB)
        if remainder:
            raise size.Unreadable("not-whole-mib")
        layout = {"disk": None, "partitions": [], "reasons": []}
        size.measure_image(image, mib, layout)
        for code, where in layout["reasons"]:
            findings.add(code, f"{label} {where}" if where else label)
        if not layout["partitions"]:
            return None
        parts = disk.plan(mib)
        facts = {"mib": mib, "table": size.read_gpt(image, []), "boot": None}
        if ("esp-not-fat32", "esp") not in layout["reasons"]:
            try:
                facts["boot"] = read_boot_files(image, parts["esp"].start * disk.MIB)
            except Damaged:
                findings.add("boot-files-damaged", label)
        facts["slot"] = verify_slot(image, parts, pool)
        facts["sha256"] = disk_digest(image) if digest else None
        return facts
    finally:
        os.close(fd)


def inspect_disks(jobs, findings):
    """Read several disks side by side, as (label, path, digest). Return {label: facts}."""
    def inspect(job, pool):
        (label, path, digest), own = job, Findings()
        try:
            return label, inspect_disk(path, label, own, digest, pool), own
        except size.Unreadable as error:
            own.add(error.args[0], label)
            return label, None, own

    found = {}
    with ThreadPoolExecutor(os.cpu_count() or 1) as pool, ThreadPoolExecutor(DISKS) as disks:
        for label, facts, own in disks.map(lambda job: inspect(job, pool), jobs):
            for reason in own.reasons:
                findings.add(*reason)
            if facts:
                found[label] = facts
    return found


def options(cmdline):
    """The command line as {key: value}, or None if a key the check needs is repeated."""
    pairs = [word.partition("=")[::2] for word in cmdline.split()]
    needed = [key for key, _ in pairs if key in ("roothash", *SLOT.values(), *VARIANTS)]
    return dict(pairs) if len(set(needed)) == len(needed) else None


def read_build(folder, label, findings):
    """Return build.json's values with the root hash, variant and certificate, or None."""
    record = records.parse_json(records.read_file(Path(folder, "build.json"), RECORD_LIMIT))
    text = {key: record.get(key) for key in ("iso_sha256", "lock_sha256", "disk_sha256",
                                             "test_cert_sha256", "kernel", "cmdline")}
    words = options(text["cmdline"]) if isinstance(text["cmdline"], str) else None
    variants = [name for key, name in VARIANTS.items() if key in (words or ())]
    if (words is None or len(variants) != 1 or not SHA256.fullmatch(words.get("roothash", ""))
            or not all(isinstance(value, str) for value in text.values())
            or not all(SHA256.fullmatch(value) for key, value in text.items()
                       if key.endswith("sha256")) or not KERNEL.fullmatch(text["kernel"])):
        findings.add("build-malformed", label)
        return None
    pem = records.read_file(Path(folder, "test-cert.pem"), RECORD_LIMIT)
    if hashlib.sha256(pem).hexdigest() != text["test_cert_sha256"]:
        findings.add("certificate-differs", label)
    match = CERTIFICATE.fullmatch(pem)
    try:
        certificate = base64.b64decode(match[1].replace(b"\n", b""), validate=True) \
            if match else b""
    except binascii.Error:
        certificate = b""
    if not certificate:
        findings.add("certificate-malformed", label)
    table = records.parse_json(records.read_file(Path(folder, "gpt.json"), RECORD_LIMIT))
    return {**text, "root_hash": words["roothash"], "variant": variants[0],
            "partitions": {name: words.get(key, "") for name, key in SLOT.items()},
            "certificate": certificate, "gpt": table.get("partitions")}


def same_table(rows, saved):
    """Compare the disk's partitions with sfdisk's JSON rows."""
    def text(row, key):
        return str(row.get(key)).lower()

    return (isinstance(saved, list) and len(saved) == len(rows)
            and all(isinstance(other, dict)
                    and (row["name"], row["first"], row["last"] - row["first"] + 1)
                    == (other.get("name"), other.get("start"), other.get("size"))
                    and (row["type"], row["id"]) == (text(other, "type"), text(other, "uuid"))
                    for row, other in zip(rows, saved)))


def compare_disk(facts, record, label, findings, seeds=()):
    """Compare a disk with a build record. seeds are the files a boot may have added."""
    ids = {row["name"]: f"PARTUUID={row['id']}" for row in facts["table"]}
    if any(ids[name] != value for name, value in record["partitions"].items()):
        findings.add("partition-ids-differ", label)
    boot, slot = facts["boot"], facts["slot"]
    if boot:
        extra = {name for name, length in boot["files"].items()
                 if name not in (UKI, LOADER, CONFIG) and (name not in seeds
                                                           or length != SEEDS[name])}
        if len(boot["digests"]) < 3 or extra:
            findings.add("boot-files-differ", label)
        elif len(boot["files"]) > 3:
            findings.add("boot-seeds-present", label)
        for wrong, code in ((not boot["config"], "boot-config-differs"),
                            (boot.get("cmdline") != record["cmdline"], "command-line-differs"),
                            (boot.get("kernel") != record["kernel"], "kernel-differs"),
                            (any(record["certificate"] not in table
                                 for table in boot["signatures"]), "signer-differs")):
            if wrong:
                findings.add(code, label)
    if slot is None:
        findings.add("hash-tree-unsupported", label)
        return
    for wrong, code in ((slot["root_hash"] != record["root_hash"], "root-hash-differs"),
                        (slot["damaged_hash_blocks"], "hash-blocks-damaged"),
                        (slot["damaged_root_blocks"], "root-blocks-damaged")):
        if wrong:
            findings.add(code, label)


def compare_build(label, record, facts, lock, findings):
    """Compare a build's own disk with its record."""
    if lock and record["lock_sha256"] != lock:
        findings.add("lock-differs", label)
    if not same_table(facts["table"], record["gpt"]):
        findings.add("gpt-record-differs", label)
    compare_disk(facts, record, label, findings)
    if facts["sha256"] is None:
        findings.add("disk-digest-skipped", label)
    elif facts["sha256"] != record["disk_sha256"]:
        findings.add("disk-digest-differs", label)


def compare_copy(label, facts, record, built, findings):
    """Compare the system part of a used installed disk with the build and its disk."""
    compare_disk(facts, record, label, findings, SEEDS)
    if [row["id"] for row in facts["table"]] != [row["id"] for row in built["table"]]:
        findings.add("partition-ids-differ", label)
    if facts["boot"] and built["boot"] and facts["boot"]["digests"] != built["boot"]["digests"]:
        findings.add("boot-digest-differs", label)


def read_evidence(path):
    """Return (kind, disk SHA-256, source or None, complete), or None for another report."""
    report = records.parse_json(records.read_file(path, RECORD_LIMIT))
    source = report.get("source")
    if source is None:
        found = report.get("disk_sha256")
        runs = [report.get(name) for name in ("clean", "damaged")]
        if (isinstance(found, str) and SHA256.fullmatch(found)
                and all(isinstance(run, list) and run for run in runs)
                and type(report.get("changed_byte")) is int):
            return "boot", found, None, True
        return None
    if not isinstance(source, dict) or not isinstance(source.get("sha256"), str) \
            or not SHA256.fullmatch(source["sha256"]):
        return None
    results, identities = report.get("results"), report.get("identity_sha256")
    if isinstance(results, dict) and identities is None:
        return "installer", source["sha256"], source, results == INSTALLER
    if (results is None and isinstance(identities, list) and len(identities) == 2
            and all(isinstance(item, str) and SHA256.fullmatch(item) for item in identities)
            and identities[0] != identities[1]):
        return "login", source["sha256"], source, True
    return None


def check_evidence(paths, builds, findings):
    """Match each report to a build. Return [(kind, build label)] for complete passing runs."""
    passed = []
    for number, path in enumerate(paths, 1):
        label = f"evidence {number}"
        try:
            found = read_evidence(path)
        except records.Unreadable as error:
            findings.add(error.args[0], label)
            continue
        if found is None:
            findings.add("evidence-malformed", label)
            continue
        kind, digest, source, complete = found
        build = next((build for build in builds if build["record"]["disk_sha256"] == digest),
                     None)
        if build is None:
            findings.add("evidence-other-disk", label)
            continue
        mib = build["facts"]["mib"]
        layout = [[part.name, part.start, part.size] for part in disk.plan(mib).values()]
        if source and (source.get("bytes"), source.get("layout")) != (mib * disk.MIB, layout):
            findings.add("evidence-layout-differs", label)
        elif not complete:
            findings.add("evidence-partial", label)
        else:
            passed.append((kind, build["label"]))
    for kind in EVIDENCE:
        # Only a login disk can log in. The other checks may use either disk of the pair.
        labels = [label for found, label in passed if found == kind]
        if not labels or kind == "login" and "build" not in labels:
            findings.add("evidence-missing", kind)
    return passed


def check(build, sibling=None, lock=None, evidence=(), installed=(), digest=True):
    """Check one deployment. Bad input gives reasons, never exceptions."""
    findings = Findings()
    expected = None
    if lock:
        try:
            found = records.Lock(lock)
            expected = found.sha256
            if found.problems:
                findings.add("lock-malformed", "lock")
        except records.Unreadable as error:
            findings.add(error.args[0], "lock")
    else:
        findings.add("lock-not-given")
    known = {}
    for label, folder in (("build", build), ("sibling", sibling)):
        try:
            record = read_build(folder, label, findings) if folder else None
        except records.Unreadable as error:
            findings.add(error.args[0], label)
            continue
        if record:
            known[label] = record
    folders = {"build": build, "sibling": sibling}
    copies = {f"installed {number}": path for number, path in enumerate(installed, 1)}
    if "build" not in known:
        copies = {}  # Nothing to compare them with
    disks = inspect_disks([(label, Path(folders[label], "installed.raw"), digest)
                           for label in known]
                          + [(label, path, False) for label, path in copies.items()], findings)
    builds = [{"label": label, "record": record, "facts": disks[label]}
              for label, record in known.items() if label in disks]
    for entry in builds:
        compare_build(entry["label"], entry["record"], entry["facts"], expected, findings)
    if "build" in disks:
        for label in copies:
            if label in disks:
                compare_copy(label, disks[label], known["build"], disks["build"], findings)
    compare_pair(known, sibling, findings)
    result = {"builds": builds, "installed": [{"label": label, "facts": disks[label]}
                                              for label in copies if label in disks],
              "evidence": check_evidence(evidence, builds, findings),
              "reasons": findings.reasons}
    kinds = {REASONS[code][0] for code, _ in findings.reasons}
    result["verdict"] = next((verdict for kind, verdict in VERDICTS.items() if kind in kinds),
                             "CONSISTENT")
    return result


def compare_pair(known, sibling, findings):
    """The D01 and D02 runners need a storage-check disk, so a record needs a matching pair."""
    if "build" in known and known["build"]["variant"] != "login":
        findings.add("not-login-build", "build")
    if not sibling:
        findings.add("sibling-missing")
    if len(known) == 2:
        if known["sibling"]["variant"] != "storage-check":
            findings.add("sibling-same-variant", "sibling")
        if any(known["build"][key] != known["sibling"][key]
               for key in ("iso_sha256", "lock_sha256", "kernel")):
            findings.add("sibling-differs", "sibling")


def describe(entry):
    """The values that identify a deployment, as (name, value) pairs."""
    record, facts = entry.get("record"), entry["facts"]
    digests = facts["boot"]["digests"] if facts["boot"] else {}
    slot = facts["slot"]
    rows = []
    if record:
        rows += [("Variant", record["variant"]), ("ISO SHA-256", record["iso_sha256"]),
                 ("Lock SHA-256", record["lock_sha256"]), ("Kernel", record["kernel"]),
                 ("Disk SHA-256", facts["sha256"] or "not checked")]
    rows += [("Disk size", f"{facts['mib']} MiB"),
             ("Root hash", slot["root_hash"] if slot else "not checked"),
             ("Boot file SHA-256", digests.get(UKI, "missing")),
             ("Loader SHA-256", digests.get(LOADER, "missing"))]
    if slot:
        line = f"{slot['damaged_root_blocks']} of {slot['root_blocks']}"
        if slot["damaged_root_blocks"]:
            line += f", first {slot['first_damaged_block']}"
        rows += [("Damaged root blocks", line),
                 ("Damaged hash blocks", str(slot["damaged_hash_blocks"]))]
    return rows


def render(result):
    """Plain ASCII lines with digests, numbers, labels and fixed text only."""
    out = [f"Deployment check: {result['verdict']}"]
    for entry in result["builds"] + result["installed"]:
        out.append(f"{entry['label']}:")
        out += [f"  {name:<20} {value}" for name, value in describe(entry)]
    for kind, label in result["evidence"]:
        out.append(f"evidence {kind} on {label}: {EVIDENCE[kind]}")
    for code, where in result["reasons"]:
        kind, message = REASONS[code]
        out.append(f"{kind} {code} {where or '-'}: {message}")
    return out


def as_json(result):
    """The values and reasons for --json, without command lines or partition IDs."""
    def disks(entries):
        return [{"label": entry["label"], **{name.lower().replace(" ", "_").replace("-", ""):
                                             value for name, value in describe(entry)}}
                for entry in entries]

    return {"schema": 1, "verdict": result["verdict"], "builds": disks(result["builds"]),
            "installed": disks(result["installed"]),
            "evidence": [{"kind": kind, "disk": label} for kind, label in result["evidence"]],
            "reasons": [{"code": code, "kind": REASONS[code][0], "where": where,
                         "message": REASONS[code][1]} for code, where in result["reasons"]]}


def main(argv=None, stdout=None):
    parser = argparse.ArgumentParser(description=" ".join(__doc__.split("\n\n")[0].split()))
    parser.add_argument("build", help="a folder from make login-image")
    parser.add_argument("--sibling", help="a make image folder from the same ISO and lock")
    parser.add_argument("--lock", help="the package lock the disks were built from")
    parser.add_argument("--evidence", action="append", default=[], metavar="REPORT",
                        help="report.json of a passing D01, D02 or D03 run")
    parser.add_argument("--installed", action="append", default=[], metavar="COPY",
                        help="a raw copy of an installed disk")
    parser.add_argument("--skip-digest", action="store_true",
                        help="do not read the whole disk for its SHA-256")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args(argv)
    result = check(args.build, args.sibling, args.lock, args.evidence, args.installed,
                   not args.skip_digest)
    stream = stdout or sys.stdout
    if args.json:
        stream.write(json.dumps(as_json(result), indent=2) + "\n")
    else:
        stream.write("\n".join(render(result)) + "\n")
    return EXIT[result["verdict"]]


if __name__ == "__main__":
    sys.exit(main())

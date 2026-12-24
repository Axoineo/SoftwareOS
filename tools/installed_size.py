# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Measure a saved installed disk against the D01 layout, offline and read-only.

    python3 -I -B tools/installed_size.py out/d01/build-XXXX/installed.raw [--json]

The disk is a raw image from `make image` or `make login-image`. The tool reads both GPT
headers and partition arrays, the FAT32 boot sector and allocation table of the ESP, the ext4
superblocks of the root, state and home file systems, the dm-verity superblock and the first
MiB of each inactive slot partition. It compares the partition table with build/disk.py's plan
for the disk's size and reports each partition's use, the root slot's headroom and the space
the dm-verity tree needs.

The image is untrusted. It is opened read-only without following a symbolic link, only fixed
regions are read (at most about 11 MiB), and nothing is mounted, executed or written. Output
holds only numbers, partition names from the plan and fixed text. Exit status:

    0  OK          the layout matches the plan and every file system is consistent with it
    1  PROBLEMS    the partition table, a file system or the dm-verity tree disagrees
    2              invalid options
    3  UNREADABLE  the path is missing, unreadable, not a regular file or not whole MiB

From Python, measure(path) returns a result without raising for bad input. render(result)
gives text lines, as_json(result) a JSON-ready dict and EXIT[result["verdict"]] the exit status.
"""

import argparse
import errno
import json
import os
from pathlib import Path
import stat
import struct
import sys
import uuid
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "build"))
import disk  # noqa: E402  The layout's single source of truth

SECTOR = 512
EXIT = {"OK": 0, "PROBLEMS": 1, "UNREADABLE": 3}
FAT_LIMIT = 8 * 2**20
DIGESTS = {"sha256": 32, "sha512": 64, "sha1": 20}
SLOT_B = ("system-b", "verity-b")
EXT4_PARTITIONS = ("system-a", "state", "home")

REASONS = {
    "path-missing": ("unreadable", "The path does not exist."),
    "path-unreadable": ("unreadable", "The path cannot be opened or read."),
    "not-regular-file": ("unreadable", "The path is a symbolic link or not a regular file."),
    "not-whole-mib": ("unreadable", "The size is not a whole number of MiB."),
    "size-out-of-range": ("problem", "The size is outside the range the D01 plan accepts."),
    "gpt-missing": ("problem", "No GPT header was found where it belongs."),
    "gpt-header-crc": ("problem", "A GPT header fails its checksum or has invalid fields."),
    "gpt-entries-crc": ("problem", "A GPT partition array fails its checksum."),
    "gpt-backup-differs": ("problem", "The backup GPT does not match the primary GPT."),
    "partition-count": ("problem", "The disk does not have the planned number of partitions."),
    "partition-differs": ("problem", "A partition's name, start, size or type differs from "
                          "the plan."),
    "duplicate-partition-id": ("problem", "Two partitions share a unique ID."),
    "esp-not-fat32": ("problem", "The ESP holds no valid FAT32 file system."),
    "esp-size-differs": ("problem", "The ESP file system size differs from its partition."),
    "ext4-missing": ("problem", "A partition that should hold ext4 has no valid superblock."),
    "ext4-size-differs": ("problem", "An ext4 file system size differs from its partition."),
    "ext4-counts-invalid": ("problem", "An ext4 superblock reports more free space or inodes "
                            "than it has."),
    "ext4-label-differs": ("problem", "An ext4 label differs from its partition name."),
    "root-has-journal": ("problem", "The read-only root file system has a journal."),
    "verity-missing": ("problem", "The hash partition holds no valid dm-verity superblock."),
    "verity-data-differs": ("problem", "The dm-verity data size differs from the root "
                            "partition."),
    "verity-tree-too-large": ("problem", "The dm-verity tree needs more space than its "
                              "partition."),
    "slot-b-in-use": ("note", "An inactive slot partition is not empty."),
}


class Unreadable(Exception):
    """The argument is a reason code."""


def open_image(path):
    """Return a read-only descriptor of a regular file, without following a final link."""
    try:
        info = os.stat(path, follow_symlinks=False)
    except FileNotFoundError:
        raise Unreadable("path-missing") from None
    except OSError:
        raise Unreadable("path-unreadable") from None
    if not stat.S_ISREG(info.st_mode):
        raise Unreadable("not-regular-file")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError as error:
        raise Unreadable("not-regular-file" if error.errno == errno.ELOOP
                         else "path-unreadable") from None
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise Unreadable("not-regular-file")
    return fd


class Image:
    def __init__(self, fd):
        self.fd, self.size = fd, os.fstat(fd).st_size

    def read(self, offset, length):
        """Exactly length bytes, or zeros past the end, so short images fail checks."""
        if offset < 0 or offset >= self.size:
            return bytes(length)
        try:
            data = os.pread(self.fd, length, offset)
        except OSError:
            raise Unreadable("path-unreadable") from None
        return data + bytes(length - len(data))


def guid(raw):
    return str(uuid.UUID(bytes_le=bytes(raw)))


def gpt_header(image, lba, total_sectors):
    """Return (fields, entries bytes) for a valid GPT header at lba, or None."""
    header = image.read(lba * SECTOR, SECTOR)
    if header[:8] != b"EFI PART":
        return None
    size, crc = struct.unpack_from("<II", header, 12)
    if not 92 <= size <= SECTOR or zlib.crc32(header[:16] + bytes(4) + header[20:size]) != crc:
        return "crc"
    current, backup, first, last = struct.unpack_from("<QQQQ", header, 24)
    entries_lba, count, entry_size, entries_crc = struct.unpack_from("<QIII", header, 72)
    if (current != lba or entry_size not in (128, 256, 512) or not 0 < count * entry_size
            <= 32 * 1024 or not 0 < entries_lba < total_sectors or first > last
            or last >= total_sectors):
        return "crc"
    entries = image.read(entries_lba * SECTOR, count * entry_size)
    fields = {"backup": backup, "first": first, "last": last, "guid": header[56:72],
              "count": count, "entry_size": entry_size, "entries_crc": entries_crc,
              "entries_lba": entries_lba}
    return fields, entries


def read_gpt(image, reasons):
    """Return the used partitions as dicts in table order, or None."""
    total = image.size // SECTOR
    primary = gpt_header(image, 1, total)
    if primary is None:
        reasons.append(("gpt-missing", "primary"))
        return None
    if primary == "crc":
        reasons.append(("gpt-header-crc", "primary"))
        return None
    fields, entries = primary
    if zlib.crc32(entries) != fields["entries_crc"]:
        reasons.append(("gpt-entries-crc", "primary"))
        return None
    backup = gpt_header(image, total - 1, total)
    if backup is None or backup == "crc" or fields["backup"] != total - 1:
        reasons.append(("gpt-backup-differs", "backup"))
    else:
        other, other_entries = backup
        if (other_entries != entries or other["guid"] != fields["guid"]
                or other["backup"] != 1 or (other["first"], other["last"])
                != (fields["first"], fields["last"])):
            reasons.append(("gpt-backup-differs", "backup"))
    partitions = []
    for index in range(fields["count"]):
        entry = entries[index * fields["entry_size"]:][:128]
        if entry[:16] == bytes(16):
            continue
        first, last = struct.unpack_from("<QQ", entry, 32)
        name = entry[56:128].decode("utf-16-le", "replace").split("\0", 1)[0]
        partitions.append({"index": index, "type": guid(entry[:16]), "id": guid(entry[16:32]),
                           "first": first, "last": last, "name": name})
    return partitions


def check_layout(partitions, plan, reasons):
    """Return True when the table matches the plan exactly. File systems are read only then."""
    if len(partitions) != len(plan):
        reasons.append(("partition-count", None))
        return False
    count = len(reasons)
    for row, (name, part) in zip(partitions, plan.items()):
        if (row["name"] != name or row["type"] != part.type
                or row["first"] != part.start * disk.SECTORS
                or row["last"] - row["first"] + 1 != part.size * disk.SECTORS):
            reasons.append(("partition-differs", name))
    if len({row["id"] for row in partitions}) != len(partitions):
        reasons.append(("duplicate-partition-id", None))
    return len(reasons) == count


def fat32(image, start, size, reasons):
    boot = image.read(start, SECTOR)
    sector, per_cluster, reserved, copies = struct.unpack_from("<HBHB", boot, 11)
    total, fat_sectors = struct.unpack_from("<II", boot, 32)
    if (boot[510:512] != b"\x55\xaa" or boot[82:90] != b"FAT32   "
            or sector not in (512, 1024, 2048, 4096) or per_cluster not in (1, 2, 4, 8, 16,
                                                                            32, 64, 128)
            or not reserved or copies not in (1, 2) or not fat_sectors
            or fat_sectors * sector > FAT_LIMIT):
        reasons.append(("esp-not-fat32", "esp"))
        return None
    if total * sector != size:
        reasons.append(("esp-size-differs", "esp"))
    data = total - reserved - copies * fat_sectors
    clusters = data // per_cluster if data > 0 else 0
    if not clusters or fat_sectors * sector // 4 < clusters + 2:
        reasons.append(("esp-not-fat32", "esp"))
        return None
    table = image.read(start + reserved * sector, (clusters + 2) * 4)
    free = sum(1 for (entry,) in struct.iter_unpack("<I", table[8:]) if not entry & 0x0FFFFFFF)
    cluster = sector * per_cluster
    return {"filesystem": "fat32", "used": (clusters - free) * cluster, "free": free * cluster}


def ext4(image, start, size, name, reasons):
    block = image.read(start + 1024, 1024)
    inodes, low, _, free_low, free_inodes, _, shift = struct.unpack_from("<7I", block, 0)
    magic, = struct.unpack_from("<H", block, 0x38)
    compat, incompat = struct.unpack_from("<II", block, 0x5C)
    if magic != 0xEF53 or shift > 6 or not inodes:
        reasons.append(("ext4-missing", name))
        return None
    high = free_high = 0
    if incompat & 0x80:  # 64-bit block counts
        high, _, free_high = struct.unpack_from("<III", block, 0x150)
    unit = 1024 << shift
    blocks, free = high << 32 | low, free_high << 32 | free_low
    if free > blocks or free_inodes > inodes:
        reasons.append(("ext4-counts-invalid", name))
        return None
    if blocks * unit != size:
        reasons.append(("ext4-size-differs", name))
    if block[0x78:0x88].split(b"\0", 1)[0] != name.encode():
        reasons.append(("ext4-label-differs", name))
    if name == "system-a" and compat & 0x4:
        reasons.append(("root-has-journal", name))
    return {"filesystem": "ext4", "used": (blocks - free) * unit, "free": free * unit,
            "inodes": inodes, "inodes_used": inodes - free_inodes, "journal": bool(compat & 0x4)}


def tree_blocks(data_blocks, hash_block, digest):
    """Hash blocks in every level of a dm-verity tree, as veritysetup lays it out."""
    per_block = hash_block // (1 << (digest - 1).bit_length())
    total, level = 0, data_blocks
    while True:
        level = -(-level // per_block)
        total += level
        if level <= 1:
            return total


def verity(image, start, size, root_size, reasons):
    header = image.read(start, SECTOR)
    version, kind = struct.unpack_from("<II", header, 8)
    algorithm = header[32:64].split(b"\0", 1)[0].decode("ascii", "replace")
    data_block, hash_block, data_blocks = struct.unpack_from("<IIQ", header, 64)
    sizes = {1 << shift for shift in range(9, 17)}
    if (header[:8] != b"verity\0\0" or version != 1 or kind != 1 or algorithm not in DIGESTS
            or data_block not in sizes or hash_block not in sizes or not data_blocks):
        reasons.append(("verity-missing", "verity-a"))
        return None
    if data_blocks * data_block != root_size:
        reasons.append(("verity-data-differs", "verity-a"))
    needed = hash_block * (1 + tree_blocks(data_blocks, hash_block, DIGESTS[algorithm]))
    if needed > size:
        reasons.append(("verity-tree-too-large", "verity-a"))
    return {"filesystem": "dm-verity", "used": needed, "free": max(0, size - needed),
            "algorithm": algorithm}


def measure(path):
    """Measure the disk at path. Bad input gives reasons, never exceptions."""
    result = {"schema": 1, "verdict": None, "disk": None, "partitions": [], "reasons": []}
    reasons = result["reasons"]
    try:
        fd = open_image(path)
    except Unreadable as error:
        reasons.append((error.args[0], None))
        result["verdict"] = "UNREADABLE"
        return result
    try:
        image = Image(fd)
        mib, remainder = divmod(image.size, disk.MIB)
        if remainder:
            reasons.append(("not-whole-mib", None))
        else:
            measure_image(image, mib, result)
    except Unreadable as error:
        reasons.append((error.args[0], None))
    finally:
        os.close(fd)
    result["verdict"] = verdict(reasons)
    return result


def measure_image(image, mib, result):
    reasons = result["reasons"]
    result["disk"] = {"mib": mib, "minimum_mib": disk.MIN_MIB, "maximum_mib": disk.MAX_MIB}
    try:
        plan = disk.plan(mib)
    except ValueError:
        reasons.append(("size-out-of-range", None))
        return
    partitions = read_gpt(image, reasons)
    if partitions is None:
        return
    if not check_layout(partitions, plan, reasons):
        return
    root = plan["system-a"].size * disk.MIB
    for name, part in plan.items():
        start, size = part.start * disk.MIB, part.size * disk.MIB
        entry = {"name": name, "start_mib": part.start, "size_mib": part.size,
                 "filesystem": None}
        if name == "esp":
            found = fat32(image, start, size, reasons)
        elif name in EXT4_PARTITIONS:
            found = ext4(image, start, size, name, reasons)
        elif name == "verity-a":
            found = verity(image, start, size, root, reasons)
        else:
            empty = not any(image.read(start, disk.MIB))
            if not empty:
                reasons.append(("slot-b-in-use", name))
            found = {"filesystem": "empty" if empty else "unknown"}
        entry.update(found or {})
        result["partitions"].append(entry)


def verdict(reasons):
    kinds = {REASONS[code][0] for code, _ in reasons}
    if "unreadable" in kinds:
        return "UNREADABLE"
    return "PROBLEMS" if "problem" in kinds else "OK"


def mib(value):
    return f"{value / disk.MIB:.1f}"


def render(result):
    """Plain ASCII lines with numbers, plan partition names and fixed text only."""
    out = [f"Installed disk size: {result['verdict']}"]
    if result["disk"]:
        size = result["disk"]["mib"]
        line = f"Disk {size} MiB. The D01 plan needs at least {result['disk']['minimum_mib']} MiB."
        if disk.MIN_MIB <= size <= disk.MAX_MIB:
            line += f" Home gets {size - disk.MIN_MIB + 512} MiB."
        out.append(line)
    if result["partitions"]:
        out.append(f"{'Partition':<10} {'Start MiB':>9} {'Size MiB':>9}  {'Contents':<10}"
                   f" {'Used MiB':>9} {'Free MiB':>9} {'Use':>5}")
    for entry in result["partitions"]:
        row = (f"{entry['name']:<10} {entry['start_mib']:>9} {entry['size_mib']:>9}  "
               f"{entry['filesystem'] or 'invalid':<10}")
        if "used" in entry:
            share = 100 * entry["used"] / (entry["size_mib"] * disk.MIB)
            row += f" {mib(entry['used']):>9} {mib(entry['free']):>9} {share:>4.0f}%"
        out.append(row.rstrip())
    root = next((entry for entry in result["partitions"]
                 if entry["name"] == "system-a" and "used" in entry), None)
    if root:
        out.append(f"Root slot headroom {mib(root['free'])} MiB. "
                   f"Inodes {root['inodes_used']} of {root['inodes']} used.")
    for code, where in result["reasons"]:
        kind, message = REASONS[code]
        out.append(f"{kind} {code} {where or '-'}: {message}")
    return out


def as_json(result):
    """The result with reasons spelled out and sizes in bytes, for --json."""
    return {"schema": 1, "verdict": result["verdict"], "disk": result["disk"],
            "partitions": result["partitions"],
            "reasons": [{"code": code, "kind": REASONS[code][0], "where": where,
                         "message": REASONS[code][1]} for code, where in result["reasons"]]}


def main(argv=None, stdout=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("disk", help="a raw installed disk from make image or make login-image")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args(argv)
    result = measure(args.disk)
    stream = stdout or sys.stdout
    if args.json:
        stream.write(json.dumps(as_json(result), indent=2) + "\n")
    else:
        stream.write("\n".join(render(result)) + "\n")
    return EXIT[result["verdict"]]


if __name__ == "__main__":
    sys.exit(main())

# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""D02 installer for the isolated two-disk guest only. No user-supplied devices."""
from dataclasses import dataclass
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import struct
import sys

MIB = 1 << 20
SOURCE = Path("/dev/vda")
TARGET = Path("/dev/vdb")
# Linux x86-64 block ioctls. Cross-check the open descriptor against sysfs.
BLKGETSIZE64 = 0x80081272
BLKGETDISKSEQ = 0x80081280


class Refused(Exception):
    pass


@dataclass(frozen=True)
class Disk:
    serial: str
    sequence: int
    dev: int
    size: int
    readonly: bool


def observe(node, sysblock=Path("/sys/block"), proc=Path("/proc")):
    base = sysblock / node.name
    identity = (base / "serial").read_text().strip()
    sequence = int((base / "diskseq").read_text())
    major, minor = map(int, (base / "dev").read_text().split(":"))
    disk = Disk(identity, sequence, os.makedev(major, minor),
                int((base / "size").read_text()) * 512,
                int((base / "ro").read_text()) != 0)
    if node == SOURCE:
        return disk

    children = [p for p in base.glob("vdb*") if (p / "partition").is_file()]
    nodes = [base, *children]
    numbers = {(p / "dev").read_text().strip() for p in nodes}
    if any(row.split()[2] in numbers for row in (proc / "self/mountinfo").read_text().splitlines()):
        raise Refused("mounted")
    swaps = (proc / "swaps").read_text().splitlines()[1:]
    if any(row.split()[0] in {"/dev/" + p.name for p in nodes} for row in swaps):
        raise Refused("swap")
    if any(any((p / "holders").iterdir()) for p in nodes):
        raise Refused("in-use")
    if children or disk.readonly or (base / "partition").exists():
        raise Refused("not-blank-writable-disk")
    return disk


def inspect(plan):
    source = observe(SOURCE)
    target = observe(TARGET)
    if not source.readonly or source.serial != "D02-source" or source.dev == target.dev:
        raise Refused("source")
    if not re.fullmatch(r"D02-[a-f0-9]{12}", plan["serial"]) or target.serial != plan["serial"]:
        raise Refused("wrong-disk")
    if source.size != target.size or target.size != plan["bytes"]:
        raise Refused("size")
    return source, target


def check_fd(fd, disk):
    info = os.fstat(fd)
    if not stat.S_ISBLK(info.st_mode) or info.st_rdev != disk.dev:
        raise Refused("device-node")
    for request, expected in ((BLKGETDISKSEQ, disk.sequence), (BLKGETSIZE64, disk.size)):
        value, = struct.unpack("Q", fcntl.ioctl(fd, request, bytes(8)))
        if value != expected:
            raise Refused("changed-id")


def write_at(fd, data, offset):
    if not data or os.pwrite(fd, data, offset) != len(data):
        raise Refused("short-write")


def read_at(fd, length, offset):
    data = os.pread(fd, length, offset)
    if len(data) != length:
        raise Refused("short-read")
    return data


def transfer(source, target, size):
    """Withhold both GPTs until the body is checked and flushed."""
    tail = size - MIB
    for offset in (0, tail):
        if read_at(target, MIB, offset) != bytes(MIB):
            raise Refused("existing-data")
    empty = bytes(4 * MIB)
    for offset in range(MIB, tail, len(empty)):
        length = min(4 * MIB, tail - offset)
        data = read_at(source, length, offset)
        # The host supplies a newly allocated sparse file. Never skip readback.
        if data != empty[:length]:
            write_at(target, data, offset)
        if offset == MIB:
            os.fsync(target)
            print("D02 BODY STARTED", flush=True)
        if read_at(target, length, offset) != data:
            raise Refused("readback")
        if (offset - MIB + length) % (2048 * MIB) == 0:
            print(f"Checked {(offset - MIB + length) // MIB} MiB", flush=True)
    os.fsync(target)
    for offset in (tail, 0):
        data = read_at(source, MIB, offset)
        write_at(target, data, offset)
        os.fsync(target)
        if read_at(target, MIB, offset) != data:
            raise Refused("header-readback")


def install(plan):
    snapshots = inspect(plan)
    source, target = snapshots
    print(f"SoftwareOS virtual installation · source {source.serial} (read-only)")
    print(f"SHA-256 {plan['sha256']}")
    print(f"Destination {TARGET}  {target.serial}  {target.size // MIB} MiB  diskseq {target.sequence}")
    print("All contents of this disposable destination will be replaced.")
    print("Partition       Start MiB    Size MiB")
    for name, start, size in plan["layout"]:
        print(f"{name:<15} {start:>9}   {size:>9}")
    phrase = f"INSTALL {target.serial}"
    print(f"Type {phrase} exactly. Any other answer cancels.")
    print("D02 CONFIRM", flush=True)
    if sys.stdin.readline(80).removesuffix("\n") != phrase:
        print("D02 CANCELLED")
        return
    if observe(TARGET) != target or inspect(plan) != snapshots:
        raise Refused("changed-id")
    flags = os.O_NOFOLLOW | os.O_CLOEXEC
    with open(SOURCE, "rb", buffering=0, opener=lambda path, mode: os.open(path, mode | flags)) as src:
        check_fd(src.fileno(), source)
        fd = os.open(TARGET, flags | os.O_RDWR | os.O_EXCL)
        try:
            check_fd(fd, target)
            if inspect(plan) != snapshots:
                raise Refused("changed-id")
            transfer(src.fileno(), fd, target.size)
        finally:
            os.close(fd)
    print("D02 COPIED")


if __name__ == "__main__":
    try:
        if Path("/sys/class/dmi/id/product_name").read_text().strip() != "SoftwareOS-D02":
            raise Refused("vm-only")
        install(json.loads(Path("/run/plan.json").read_text()))
    except Refused as exc:
        sys.exit(f"D02 REFUSED {exc}")
    except (OSError, ValueError, KeyError) as exc:
        sys.exit(f"D02 ERROR {exc}")

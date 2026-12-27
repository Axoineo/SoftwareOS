# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Join systemd's start program, the kernel, the start file and the kernel's settings in one file.

The firmware starts such a unified kernel image from a disk without a menu or settings beside it.
The format is at https://uapi-group.org/specifications/specs/unified_kernel_image/. Each setting
after the first one becomes a further entry of the boot menu, with the same kernel."""
import argparse
from pathlib import Path
import struct

HEADER = struct.Struct("<8sIIIIIIHHI")  # Of a section, with its name first
CODE, DATA, READ = 0x20, 0x40, 0x40000000


def aligned(number, step):
    return -(-number // step) * step


def fields(pe):
    """Where the optional header and the list of sections are, and how many there are."""
    start, = struct.unpack_from("<I", pe, 60)
    if pe[:2] != b"MZ" or pe[start:start + 4] != b"PE\0\0":
        raise ValueError("not a program for UEFI")
    count, = struct.unpack_from("<H", pe, start + 6)
    size, = struct.unpack_from("<H", pe, start + 20)
    return start + 24, start + 24 + size, count


def join(stub, sections):
    """The start program with these sections behind its own, as (name, content, size in memory)."""
    pe = bytearray(stub)
    optional, table, count = fields(pe)
    memory_step, file_step = struct.unpack_from("<II", pe, optional + 32)
    headers, = struct.unpack_from("<I", pe, optional + 60)
    known = [HEADER.unpack_from(pe, table + HEADER.size * place) for place in range(count)]
    address = max(row[2] + row[1] for row in known)
    if table + HEADER.size * (count + len(sections)) > headers:
        raise ValueError("no room for more sections")
    for name, content, size in sections:
        address = aligned(address, memory_step)
        pe += bytes(aligned(len(pe), file_step) - len(pe))
        kind = CODE if name == ".linux" else DATA
        HEADER.pack_into(pe, table + HEADER.size * count, name.encode(), max(size, len(content)),
                         address, aligned(len(content), file_step), len(pe), 0, 0, 0, 0,
                         kind | READ)
        pe += content + bytes(aligned(len(content), file_step) - len(content))
        address += max(size, len(content))
        count += 1
    struct.pack_into("<H", pe, optional - 18, count)
    struct.pack_into("<I", pe, optional + 56, aligned(address, memory_step))
    struct.pack_into("<I", pe, optional + 64, 0)  # A checksum that UEFI does not read
    return bytes(pe)


def build(stub, kernel, initrd, release, settings):
    """`settings` has the kernel's settings of the first entry, then (name, settings) of others."""
    optional, _, _ = fields(kernel)
    image, = struct.unpack_from("<I", kernel, optional + 56)
    first, *others = settings
    sections = [(".osrel", release, 0), (".cmdline", first.encode(), 0), (".initrd", initrd, 0),
                (".linux", kernel, image)]
    if others:
        sections.append((".profile", b"ID=main\n", 0))
    for name, line in others:
        profile = f"ID={name.replace(' ', '-')}\nTITLE={name}\n"
        sections += [(".profile", profile.encode(), 0), (".cmdline", line.encode(), 0)]
    return join(stub, sections)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for name in ("stub", "kernel", "initrd", "release"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--settings", required=True, help="for the kernel")
    parser.add_argument("--entry", nargs=2, action="append", default=[],
                        metavar=("NAME", "SETTINGS"), help="one more for the boot menu")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    parts = [getattr(args, name).read_bytes() for name in ("stub", "kernel", "initrd", "release")]
    args.output.write_bytes(build(*parts, [args.settings, *args.entry]))


if __name__ == "__main__":
    main()

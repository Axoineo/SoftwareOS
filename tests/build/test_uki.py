# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""The boot file of an installed system, made from small stand-ins for its parts."""
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "build"))
import uki

HEADERS = 0x400


def program(*sections):
    """A small program for UEFI with these sections of its own, as (name, content)"""
    pe = bytearray(HEADERS)
    pe[:2], pe[60:64] = b"MZ", struct.pack("<I", 64)
    pe[64:68] = b"PE\0\0"
    struct.pack_into("<HH", pe, 68, 0x8664, 1)
    struct.pack_into("<H", pe, 64 + 20, 112)  # The size of the optional header
    struct.pack_into("<II", pe, 88 + 32, 0x1000, 0x200)
    struct.pack_into("<II", pe, 88 + 56, 0x1000, HEADERS)
    uki.HEADER.pack_into(pe, 88 + 112, b".start", 16, 0x1000, 0, HEADERS, 0, 0, 0, 0, 0)
    return uki.join(bytes(pe), [(name, content, 0) for name, content in sections])


def sections(pe):
    """What the firmware and systemd's start program find: name, size, address and content"""
    _, table, count = uki.fields(pe)
    rows = []
    for number in range(count):
        row = uki.HEADER.unpack_from(pe, table + uki.HEADER.size * number)
        rows.append((row[0].rstrip(b"\0").decode(), row[1], row[2], pe[row[4]:row[4] + row[1]]))
    return rows


class BootFileTests(unittest.TestCase):
    def setUp(self):
        self.stub = program((".text", b"stub" * 300), (".sdmagic", b"#### LoaderInfo ####"))
        kernel = bytearray(program((".text", b"kernel")))
        struct.pack_into("<I", kernel, 88 + 56, 0x5000)
        self.kernel = bytes(kernel)

    def build(self, *others):
        return uki.build(self.stub, self.kernel, b"start file" * 500, b"ID=softwareos\n",
                         ["quiet", *others])

    def test_every_part_is_there_and_nothing_overlaps(self):
        made = self.build()
        found = sections(made)
        self.assertEqual([row[0] for row in found],
                         [".start", ".text", ".sdmagic", ".osrel", ".cmdline", ".initrd", ".linux"])
        content = {name: data for name, _, _, data in found}
        self.assertEqual(content[".cmdline"], b"quiet")
        self.assertEqual(content[".osrel"], b"ID=softwareos\n")
        self.assertEqual(content[".initrd"], b"start file" * 500)
        self.assertTrue(content[".linux"].startswith(self.kernel))
        end = 0
        for name, size, address, _ in found:
            self.assertEqual(address % 0x1000, 0, name)
            self.assertGreaterEqual(address, end, name)
            end = address + size
        optional, _, _ = uki.fields(made)
        self.assertEqual(struct.unpack_from("<I", made, optional + 56)[0], uki.aligned(end, 0x1000))
        self.assertEqual(len(made) % 0x200, 0)

    def test_the_kernel_gets_the_memory_that_it_asks_for(self):
        size = next(size for name, size, _, _ in sections(self.build()) if name == ".linux")
        self.assertEqual(size, 0x5000)

    def test_each_other_entry_has_a_profile_and_its_own_settings(self):
        names = [(name, data) for name, _, _, data in sections(
            self.build(("safe graphics", "quiet nomodeset")))]
        self.assertEqual(names[-3:], [(".profile", b"ID=main\n"),
                                      (".profile", b"ID=safe-graphics\nTITLE=safe graphics\n"),
                                      (".cmdline", b"quiet nomodeset")])

    def test_parts_that_do_not_fit_or_are_no_programs_are_refused(self):
        with self.assertRaisesRegex(ValueError, "no room"):
            self.build(*(("entry", "settings"),) * 20)
        for damaged in (b"\x7fELF" + self.stub[4:], self.stub[:64] + b"NE\0\0" + self.stub[68:]):
            with self.assertRaisesRegex(ValueError, "not a program"):
                uki.join(damaged, [])


if __name__ == "__main__":
    unittest.main()

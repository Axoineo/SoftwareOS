# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Independent checks of the offline P01 contract without installed applications."""

import hashlib
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

import generate
import hardware_iso


class FixtureTests(unittest.TestCase):
    def test_private_image_receives_only_verified_data(self):
        with tempfile.TemporaryDirectory() as base, patch.object(generate, "ROOT", Path(base)):
            with patch.object(generate, "verify", side_effect=ValueError("bad render")):
                with self.assertRaisesRegex(ValueError, "bad render"):
                    hardware_iso.verified_inputs()

            def verify(folder):
                (folder / "scene.blend").write_bytes(b"project")
                (folder / "unexpected").write_bytes(b"private")

            with patch.object(generate, "verify", side_effect=verify):
                data = hardware_iso.verified_inputs()
            self.assertEqual(set(data), {"scene.blend", "traffic.pcap"})
            self.assertEqual(data["scene.blend"], b"project")
            self.assertEqual(hashlib.sha256(data["traffic.pcap"]).hexdigest(),
                             generate.DIGESTS["traffic.pcap"])

    def test_identical_inputs_in_independent_directories(self):
        with tempfile.TemporaryDirectory() as base:
            first = generate.generate(Path(base))
            second = generate.generate(Path(base))
            self.assertNotEqual(first, second)
            for name in ("traffic.pcap", "scene.py", "SHA256SUMS"):
                self.assertEqual((first / name).read_bytes(), (second / name).read_bytes())
            entries = (first / "SHA256SUMS").read_text().splitlines()
            self.assertEqual(len(entries), 2)
            for line in entries:
                digest, name = line.split()
                self.assertEqual(hashlib.sha256((first / name).read_bytes()).hexdigest(), digest)
            compile((first / "scene.py").read_bytes(), "scene.py", "exec")

    def test_drift_fails_before_writing_any_files(self):
        with tempfile.TemporaryDirectory() as base:
            for name in ("traffic.pcap", "scene.py"):
                with patch.dict(generate.DIGESTS, {name: "0" * 64}):
                    with self.assertRaisesRegex(ValueError, "reviewed P01 digest"):
                        generate.generate(Path(base))
            self.assertEqual(list(Path(base).iterdir()), [])

    def test_offline_frames_and_filter(self):
        data = generate.capture()
        self.assertEqual(struct.unpack("<IHHIIII", data[:24]), (0xA1B2C3D4, 2, 4, 0, 0, 65535, 1))
        pos = 24
        matches = []
        for index, payload in enumerate([b"request 1", b"reply 1", b"request 2"], start=1):
            sec, us, size, original = struct.unpack_from("<IIII", data, pos)
            self.assertEqual((sec, us), (1767225600, (index - 1) * 125000))
            self.assertEqual(size, original)
            frame = data[pos + 16:pos + 16 + size]
            pos += 16 + size
            self.assertEqual(len(frame), size)
            src, dst = (2, 1) if index == 2 else (1, 2)
            self.assertEqual(frame[:14].hex(), f"02000000000{dst}02000000000{src}0800")
            ip, udp = frame[14:34], frame[34:]
            self.assertEqual((ip[0], ip[9]), (0x45, 17))
            self.assertEqual(int.from_bytes(ip[2:4], "big"), len(ip) + len(udp))
            self.assertEqual(ip[12:], bytes([192, 0, 2, src, 192, 0, 2, dst]))
            sport, dport, length, checksum = struct.unpack("!HHHH", udp[:8])
            self.assertEqual((sport, dport), (49151 + src, 49151 + dst))
            self.assertEqual(length, len(udp))
            self.assertNotEqual(checksum, 0)
            self.assertEqual(udp[8:], b"SoftwareOS P01 " + payload)
            for block in (ip, ip[12:] + b"\x00\x11" + udp[4:6] + udp):
                words = struct.iter_unpack("!H", block + bytes(len(block) % 2))
                self.assertEqual(sum(word for word, in words) % 65535, 0)
            if dport == 49153:
                matches.append(index)
        self.assertEqual(matches, [1, 3])
        self.assertEqual(pos, len(data))

    @patch("generate.subprocess.check_output", return_value="1\n2\n3\n")
    def test_reader_must_match_the_filter(self, reader):
        with self.assertRaisesRegex(ValueError, "udp.dstport"):
            generate.verify_capture(Path("."), {})
        for call in reader.call_args_list:
            self.assertEqual(call.args[0][:4], ["tshark", "-n", "-r", "traffic.pcap"])

    @patch("generate.subprocess.run")
    def test_render_must_have_the_expected_dimensions(self, blender):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "scene.blend").write_bytes(b"project")
            (folder / "frame.png").write_bytes(b"wrong image")
            with self.assertRaisesRegex(ValueError, "480 by 270"):
                generate.verify_scene(folder, {})
            self.assertIn("--offline-mode", blender.call_args.args[0])
            self.assertIn("--disable-autoexec", blender.call_args.args[0])
            self.assertIn("--factory-startup", blender.call_args.args[0])

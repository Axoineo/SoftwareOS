# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Negative checks for archiving the internal live candidate."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import candidate


class CandidateTests(unittest.TestCase):
    def setUp(self):
        self.digest = "1" * 64
        self.safety = {"status": "passed", "iso_sha256": self.digest, "scenarios": {
            name: {"problems": []} for name in ("live", *candidate.hardening.RECOVERY)}}
        order = ["editor", "viewer", "editor"] + ["editor", "viewer"] * 9 + ["editor"]
        self.rows = [{"id": key, "interrupted": index == 2, "boot_id": "one", "selector_pid": 50,
                      "selector_start_ticks": 109, "verified_files": {"editor": "a" * 64}}
                     for index, key in enumerate(order)]
        for row in self.rows[1:]:
            row["verified_files"]["viewer"] = "b" * 64
        self.report = {"status": "passed", "iso_sha256": self.digest, "switches": 20,
                       "successful_launches": 21, "launches": self.rows,
                       "applications": [{"id": "editor"}, {"id": "viewer"}]}

    def review(self):
        candidate.review(self.report, self.safety, self.digest)

    def test_requires_all_switches_even_if_summary_passed(self):
        self.review()
        self.rows.pop()
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.review()

    def test_wrong_order_or_failure_does_not_qualify(self):
        for index, key, value in ((1, "id", "editor"), (2, "interrupted", False),
                                  (10, "boot_id", "two"), (12, "selector_start_ticks", 110),
                                  (20, "verified_files", {"editor": "a" * 64, "viewer": "c" * 64})):
            row = self.rows[index]
            old = row[key]
            row[key] = value
            with self.subTest(index=index), self.assertRaises(ValueError):
                self.review()
            row[key] = old

    def test_archive_checks_recovered_bytes_and_omits_vm_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile = root / "apps.toml"
            profile.write_text("applications = []")
            run = root / "run"
            run.mkdir()
            (run / "command.txt").write_text("guest command")
            (run / "overlay.img").write_bytes(b"private")
            safety = root / "safety"
            safety.mkdir()
            image = root / "image.iso"
            image.write_bytes(b"synthetic test image")
            (root / "pkglist.x86_64.txt").write_text("inventory")
            (root / "locks").mkdir()
            for folder in (root, root / "locks"):
                (folder / "arch-x86_64.json").write_text("{}")
            self.report["profile_sha256"] = candidate.boot.digest(profile)
            checksum = candidate.boot.digest(image)
            self.safety["iso_sha256"] = self.report["iso_sha256"] = checksum
            (safety / "report.json").write_text(json.dumps(self.safety))
            benchmark = {"status": "passed", "sample_count": 1, "samples": [{}], "target_pid": 50}
            scope = {"boot_id": "one", "scope_removed": True, "selector_start_ticks": 109,
                     "active": [{}], "returned": benchmark}
            for i, row in enumerate(self.rows, 1):
                stage = run / f"{i:02d}-{row['id']}"
                stage.mkdir()
                for name in row["verified_files"]:
                    recovered = stage / name
                    recovered.write_text(name)
                    row["verified_files"][name] = candidate.boot.digest(recovered)
                (stage / f"scope-{i:02d}.json").write_text(json.dumps(scope))
                (stage / "benchmark.json").write_text(json.dumps(benchmark))
                (stage / "result.json").write_text(json.dumps(row))
            (run / "report.json").write_text(json.dumps(self.report))
            with (patch.object(candidate.smoke, "ROOT", root),
                  patch.object(candidate.smoke, "PROFILE", profile)):
                output = candidate.archive(image, checksum, run, safety)
                self.assertFalse((output / "overlay.img").exists())
                self.assertEqual((output / image.name).read_bytes(), image.read_bytes())
                for line in (output / "SHA256SUMS").read_text().splitlines():
                    digest, name = line.split("  ")
                    self.assertEqual(candidate.boot.digest(output / name), digest)
                recovered.write_text("damage")
                with self.assertRaisesRegex(ValueError, "changed saved file"):
                    candidate.archive(image, checksum, run, safety)

    def test_requires_same_verified_image_and_all_hardening_scenarios(self):
        self.safety["iso_sha256"] = "3" * 64
        with self.assertRaisesRegex(ValueError, "same ISO"):
            self.review()
        self.safety["iso_sha256"] = self.digest
        self.safety["scenarios"]["emergency"]["problems"].append("unsafe prompt")
        with self.assertRaisesRegex(ValueError, "hardening"):
            self.review()


if __name__ == "__main__":
    unittest.main()

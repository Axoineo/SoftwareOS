# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Keep the H01 physical qualification checklist consistent with the repository and blank."""

import ast
from pathlib import Path
import re
import sys
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs/hardware/qualification.md"
sys.path.insert(0, str(ROOT / "tests/fixtures"))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import generate  # noqa: E402  P01 input digests
import hardware_summary  # noqa: E402
import test_hardware_summary as reports  # noqa: E402  Synthetic reports only

LINK = re.compile(r"\]\(([^)\s]+)\)")
# Columns that the blank sheet fills in advance: row labels and fixed expectations.
LABELS = {"Field", "Where to read it", "Watch", "Step", "File", "Content check"}


def anchors(path):
    """GitHub heading anchors of a Markdown file."""
    found = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if match := re.match(r"#{1,6} (.+)", line):
            slug = re.sub(r"[^\w\- ]", "", match[1].strip().lower()).replace(" ", "-")
            found.add(slug)
    return found


def section(text, heading):
    start = text.index(f"\n## {heading}\n")
    end = text.find("\n## ", start + 1)
    return text[start:end if end >= 0 else len(text)]


def tables(text):
    """Yield (header cells, data rows) for each Markdown table."""
    rows = []
    for line in text.splitlines() + [""]:
        if line.startswith("|"):
            rows.append([cell.strip() for cell in line.strip().strip("|").split("|")])
        elif rows:
            yield rows[0], [row for row in rows[2:]]
            rows = []


class Checklist(unittest.TestCase):
    def setUp(self):
        self.text = DOC.read_text(encoding="utf-8")

    def test_links_and_anchors_resolve(self):
        links = LINK.findall(self.text)
        self.assertGreater(len(links), 8)
        for target in links:
            with self.subTest(target=target):
                self.assertNotRegex(target, r"^[a-z]+://")
                path, _, anchor = target.partition("#")
                resolved = (DOC.parent / path).resolve()
                self.assertTrue(resolved.exists(), target)
                self.assertTrue(resolved.is_relative_to(ROOT), target)
                if anchor:
                    self.assertIn(anchor, anchors(resolved), target)

    def test_p01_digests_match_the_fixture_generator(self):
        digests = set(re.findall(r"`([0-9a-f]{64})` for `([\w.]+)`", self.text))
        self.assertEqual({(digest, name) for digest, name in digests},
                         {(digest, name) for name, digest in generate.DIGESTS.items()})

    def test_catalog_ids_profiles_and_workflows_exist(self):
        catalog = {entry["id"]: entry for entry in
                   (tomllib.loads(path.read_text()) for path in
                    (ROOT / "SoftwareOS/catalog").glob("*.toml"))}
        for app_id, profile in (("blender", "graphics"), ("wireshark", "offline-analysis")):
            with self.subTest(app=app_id):
                self.assertTrue(f"catalog ID `{app_id}`" in self.text, app_id)
                self.assertEqual(catalog[app_id]["profile"], profile)
                self.assertTrue(f"`{profile}` profile" in self.text, profile)
        classes = {node.name for node in ast.parse(
            (ROOT / "tests/vm/workloads.py").read_text()).body if isinstance(node, ast.ClassDef)}
        self.assertLessEqual({"Creation", "Analysis"}, classes)
        self.assertIn("SMOKE_APPS", (ROOT / "tests/vm/smoke.py").read_text())

    def test_commands_and_options_exist(self):
        makefile = (ROOT / "Makefile").read_text()
        for target in re.findall(r"`make ([\w-]+)", self.text):
            with self.subTest(target=target):
                self.assertRegex(makefile, rf"(?m)^{re.escape(target)}:")
        report = (ROOT / "tools/hardware.py").read_text()
        for option in re.findall(r"(--[a-z]+)", "--renderer --watch 60 --output FILE"):
            self.assertIn(f'"{option}"', report)
            self.assertTrue(option in self.text, option)

    def test_result_sheet_is_blank(self):
        sheet = section(self.text, "Result sheet")
        checked = 0
        for header, rows in tables(sheet):
            self.assertTrue(rows, header)
            for row in rows:
                self.assertEqual(len(row), len(header), row)
                for name, cell in zip(header, row):
                    if name in LABELS:
                        continue
                    checked += 1
                    self.assertEqual(cell, "", f"Record measured results in a copy, not in the "
                                               f"template: {name} = {cell}")
        self.assertGreater(checked, 50)
        self.assertIn("a blank result sheet", self.text)

    def test_every_filled_sheet_is_linked(self):
        for sheet in DOC.parent.glob("h01-*.md"):
            self.assertIn(f"]({sheet.name})", self.text)

    def test_every_line_the_sheet_names_is_on_the_live_screen(self):
        case = reports.Reports()
        case.setUp()
        self.addCleanup(case.doCleanups)
        report = case.reference()
        report["gpus"][0]["reported_versions"] = {"me_fw_version": "0x1"}
        _, lines = hardware_summary.summarize(report, 76, 144)
        sheet = section(self.text, "Result sheet")
        named = re.findall(r"\b[Ll]ines? `([^`]+)`", sheet)
        self.assertEqual(set(named), {"Tool SHA256", "Machine", "Kernel", "CPU", "GPU", "driver",
                                      "firmware for", "kernel reports", "renderer", "Hotplug"})
        for name in named:
            self.assertTrue(any(line.strip().startswith(name) for line in lines), name)
        self.assertTrue(any(" connected, " in line for line in lines))
        fields = [row for header, rows in tables(sheet) if "Where to read it" in header
                  for row in rows]
        self.assertGreater(len(fields), 14)
        for field, where, _ in fields:
            self.assertRegex(where, r"^(H, line `|Image build|Firmware settings|Your own note)",
                             field)

    def test_virtual_and_fixture_evidence_never_qualify(self):
        evidence = next(rows for header, rows in tables(section(self.text, "What counts as "
                                                                           "evidence"))
                        if header[-1] == "Qualifies H01")
        verdicts = {row[0]: row[-1] for row in evidence}
        self.assertTrue(verdicts.pop("Physical machine").startswith("**Yes**"))
        self.assertEqual(set(verdicts), {"Virtual machine", "Development host", "Fixture"})
        for name, verdict in verdicts.items():
            self.assertTrue(verdict.startswith("No."), name)

    def test_no_personal_identifiers_are_requested(self):
        sheet = section(self.text, "Result sheet").lower()
        for word in ("serial", "uuid", "mac address", "asset", "hostname", "email"):
            self.assertNotIn(word, sheet)
        self.assertTrue("**Never record serial numbers**" in self.text)


if __name__ == "__main__":
    unittest.main()

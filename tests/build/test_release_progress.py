# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check the public release counter without modifying the backlog or README."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import release_progress


class ReleaseProgressTests(unittest.TestCase):
    def test_only_done_prerequisites_and_release_count_once(self):
        tickets = [
            {"id": "L03", "depends_on": ["left", "right"], "status": "todo"},
            {"id": "left", "depends_on": ["base"], "status": "done"},
            {"id": "right", "depends_on": ["base"], "status": "active"},
            {"id": "base", "depends_on": [], "status": "done"},
            {"id": "later", "depends_on": ["L03"], "status": "done"},
        ]
        self.assertIn("`██░░` **50%** · 2 of 4", release_progress.bar(tickets))
        for ticket in tickets:
            ticket["status"] = "done"
        self.assertIn("`████` **100%** · 4 of 4", release_progress.bar(tickets))

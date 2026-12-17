# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

import unittest, json, tomllib
from tools.check import ROOT, check_graph, check_fixture

class Plan(unittest.TestCase):
    def setUp(self):
        self.t=json.loads((ROOT/'backlog.json').read_text())
        for item in self.t:
            item["status"]="todo"
        self.m=tomllib.loads((ROOT/'catalog/blender.toml').read_text())
    def test_ready(self):
        self.assertEqual(check_graph(self.t),["S01"])
        self.t[0]["status"]="done"
        self.assertEqual(set(check_graph(self.t)),{"B01","C01","P01"})
    def test_cycle(self):
        self.t[0]["depends_on"]=["L03"]
        self.assertRaises(ValueError,check_graph,self.t)
    def test_missing(self):
        self.t[1]["depends_on"]=["Z00"]
        self.assertRaises(ValueError,check_graph,self.t)
    def test_duplicate(self):
        self.assertRaises(ValueError,check_graph,self.t+self.t)
    def test_premature(self):
        self.t[1]["status"]="done"
        self.assertRaises(ValueError,check_graph,self.t)
    def test_invalid_manifest(self):
        for patch in (dict(schema=True),dict(executable="/bin/sh"),dict(args=["--bad"]),dict(root=True)):
            self.assertRaises(ValueError,check_fixture,self.m|patch)

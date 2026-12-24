# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check the paired report comparison on reports from the real sampler and a fake host."""

import ast
import contextlib
import copy
import io
import json
import os
from pathlib import Path
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(HERE)]
import check_benchmark as check
import compare_benchmarks as compare
import test_check_benchmark as sampler

TOOL = ROOT / "tools/compare_benchmarks.py"
HANDOFF = ROOT / "docs/handoffs/I02-bench-pairs.md"
PRINTABLE = re.compile(r"[\x20-\x7e]*")
BASELINE = {"system": "SoftwareOS", "mode": "live", "build": "B02 build z_uxju44",
            "snapshot": "2026-12-16, 484 packages", "workload": "idle selector",
            "gpu": "Synthetic GPU", "driver": "synthetic 1.0", "firmware": "UEFI 1.0",
            "display": "1920x1080, 60 Hz, scale 1", "power": "AC, performance",
            "ambient": "22 C", "labwc": "0.9.2, settings a1b2", "fixture_sha256": "0" * 64}
CANDIDATE = dict(BASELINE, mode="installed", build="D01 build myx_miw5")


class Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # One protocol-length run: 120 intervals from the real sampler. The fake host's 8 MiB
        # would run out after 88 intervals, so it gets 8 GiB that fill 1 MiB per interval.
        # Settling happens before the baseline is read, so recording 60 seconds is consistent.
        original = sampler.host

        def host(root, step):
            original(root, step)
            sampler.write(root, "meminfo", "MemTotal: 8388608 kB\nMemAvailable: "
                          f"{(5632 - step) * 1024} kB\nSwapTotal: 2048 kB\nSwapFree: 1536 kB\n")

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(sampler, "SAMPLES", 120), \
                mock.patch.object(sampler, "host", host):
            data = json.loads(sampler.run_sampler(Path(tmp)).read_text())
        data["settle_s"] = 60
        # The fixture's clock stops 3 ms after the last deadline, which only the 4-sample run
        # in test_check_benchmark.py reaches. End collection just after the last sample.
        overhead = data["overhead"]
        overhead["elapsed_s"] = data["samples"][-1]["elapsed_s"] + 0.003
        overhead["one_core_pct"] = 100 * overhead["sampler_cpu_s"] / overhead["elapsed_s"]
        cls.base = data

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="pairs-"))
        self.addCleanup(shutil.rmtree, self.folder)
        self.serial = 0

    def report(self, controls=None, offset=0.0, edit=None, **top):
        """Write one valid report. Each has its own start time and sampler process."""
        self.serial += 1
        data = copy.deepcopy(self.base)
        data["controls"] = dict(BASELINE if controls is None else controls)
        data["started_utc"] = f"2026-12-24T00:{self.serial // 60:02d}:{self.serial % 60:02d}+00:00"
        data["sampler_pid"] = 1000 + self.serial
        if offset:
            for sample in data["samples"]:
                sample["metrics"]["unavailable_mib"] += offset
            sampler.resummarize(data)
        data.update(top)
        if edit:
            edit(data)
        path = self.folder / f"report-{self.serial}.json"
        path.write_text(json.dumps(data, indent=2))
        return path

    def valid(self, path, **options):
        result = check.validate(json.loads(path.read_text()), **options)
        self.assertTrue(result.valid, result.errors)
        return path

    def pair(self, base=5, cand=5, **options):
        baseline = [self.report(offset=i * 0.5) for i in range(base)]
        candidate = [self.report(CANDIDATE, offset=i * 0.5) for i in range(cand)]
        return baseline, candidate

    def codes(self, result):
        # The fake host has no memory pressure file and no GPU, so those metrics are always
        # unavailable and noted.
        return [code for code, _ in result["reasons"] if code != "metric-unavailable"]

    def reason(self, result, code):
        found = [detail for name, detail in result["reasons"] if name == code]
        self.assertTrue(found, f"{code} not in {result['reasons']}")
        return found


class Matched(Case):
    def test_live_and_installed_pair(self):
        baseline, candidate = self.pair()
        self.valid(baseline[0], protocol=True)
        result = compare.compare(baseline, candidate, protocol=True)
        self.assertEqual(result["verdict"], "COMPARABLE")
        self.assertEqual(self.codes(result), ["software-differs"])
        self.assertEqual(self.reason(result, "software-differs"),
                         ['mode "live" to "installed"; build "B02 build z_uxju44" to '
                          '"D01 build myx_miw5"'])
        self.assertEqual([row["name"] for row in result["metrics"]], list(compare.COMPARED))
        row, = [row for row in result["metrics"] if row["name"] == "unavailable_mib"]
        self.assertEqual(row["baseline"]["trials"], 5)
        self.assertAlmostEqual(row["change"], 0)
        self.assertIsNone(row["investigate"])
        self.assertEqual(compare.EXIT[result["verdict"]], 0)

    def test_repeatable_difference_is_marked_for_investigation(self):
        baseline = [self.report(offset=i) for i in range(5)]
        mean = sum(json.loads(baseline[0].read_text())["summary"]["unavailable_mib"]["mean"]
                   + i for i in range(5)) / 5
        candidate = [self.report(CANDIDATE, offset=0.06 * mean + 4 + i) for i in range(5)]
        rows = {row["name"]: row for row in compare.compare(baseline, candidate)["metrics"]}
        row = rows["unavailable_mib"]
        self.assertEqual(row["investigate"], "higher")
        self.assertAlmostEqual(row["change"], 0.06 * mean + 4)
        self.assertAlmostEqual(row["change_pct"], 100 * (0.06 * mean + 4) / mean)
        self.assertAlmostEqual(row["baseline"]["min"], mean - 2)
        self.assertAlmostEqual(row["baseline"]["max"], mean + 2)
        reverse = {row["name"]: row for row in compare.compare(candidate, baseline)["metrics"]}
        self.assertEqual(reverse["unavailable_mib"]["investigate"], "lower")
        self.assertIsNone(rows["cpu_busy_pct"]["investigate"])

    def test_overlap_or_small_change_is_not_marked(self):
        mean = self.base["summary"]["unavailable_mib"]["mean"]
        baseline = [self.report(offset=i * 0.04 * mean) for i in range(5)]
        overlapping = [self.report(CANDIDATE, offset=(0.1 + i * 0.04) * mean) for i in range(5)]
        row, = [row for row in compare.compare(baseline, overlapping)["metrics"]
                if row["name"] == "unavailable_mib"]
        self.assertGreater(row["change_pct"], 5)
        self.assertIsNone(row["investigate"])
        close = [self.report(CANDIDATE, offset=0.1 + i * 0.001) for i in range(5)]
        same = [self.report(offset=0) for _ in range(5)]
        row, = [row for row in compare.compare(same, close)["metrics"]
                if row["name"] == "unavailable_mib"]
        self.assertGreater(row["candidate"]["min"], row["baseline"]["max"])
        self.assertIsNone(row["investigate"])

    def test_few_trials(self):
        baseline, candidate = self.pair(1, 2)
        result = compare.compare(baseline, candidate)
        self.assertEqual(result["verdict"], "COMPARABLE")
        self.assertEqual(self.reason(result, "few-trials"), ["baseline 1; candidate 2"])
        self.assertTrue(all(row["investigate"] is None for row in result["metrics"]))
        far = compare.compare(baseline, [self.report(CANDIDATE, offset=1000)])
        row, = [row for row in far["metrics"] if row["name"] == "unavailable_mib"]
        self.assertGreater(row["change_pct"], 5)
        self.assertIsNone(row["investigate"])
        result = compare.compare(baseline, candidate, protocol=True)
        self.assertEqual(result["verdict"], "UNCONFIRMED")
        self.assertIn("too-few-trials", self.codes(result))
        self.assertTrue(result["metrics"])

    def test_same_software_is_noted(self):
        baseline = [self.report()]
        result = compare.compare(baseline, [self.report()])
        self.assertIn("no-software-difference", self.codes(result))
        self.assertEqual(result["verdict"], "COMPARABLE")

    def test_overhead_is_compared(self):
        baseline = [self.report()]
        overhead = self.base["overhead"]

        def longer(data):
            # The same sampler CPU time over twice the collection time halves the share.
            data["overhead"].update(elapsed_s=overhead["elapsed_s"] * 2,
                                    one_core_pct=overhead["one_core_pct"] / 2)

        candidate = [self.valid(self.report(CANDIDATE, edit=longer))]
        rows = {row["name"]: row for row in compare.compare(baseline, candidate)["metrics"]}
        self.assertAlmostEqual(rows["sampler_one_core_pct"]["baseline"]["mean"],
                               overhead["one_core_pct"])
        self.assertAlmostEqual(rows["sampler_one_core_pct"]["change_pct"], -50)
        self.assertEqual(rows["sampler_peak_rss_mib"]["baseline"]["mean"],
                         overhead["peak_rss_mib"])
        self.assertEqual(rows["sampler_peak_rss_mib"]["change"], 0)

    def test_group_statistics(self):
        mean = self.base["summary"]["unavailable_mib"]["mean"]
        baseline = [self.report(offset=offset) for offset in (0, 0, 0, 1, 10)]
        result = compare.compare(baseline, [self.report(CANDIDATE)])
        row, = [row for row in result["metrics"] if row["name"] == "unavailable_mib"]
        self.assertEqual(row["baseline"]["trials"], 5)
        self.assertAlmostEqual(row["baseline"]["mean"], mean + 2.2)
        self.assertAlmostEqual(row["baseline"]["median"], mean)
        self.assertAlmostEqual(row["baseline"]["max"], mean + 10)
        self.assertAlmostEqual(row["change"], -2.2)


class Mismatch(Case):
    def check(self, candidate, code, baseline=None, **options):
        result = compare.compare(baseline or [self.report()], candidate, **options)
        self.assertEqual(result["verdict"], "INCOMPARABLE")
        self.assertEqual(result["metrics"], [])
        return self.reason(result, code)

    def test_settings(self):
        self.assertEqual(self.check([self.report(CANDIDATE, settle_s=0)], "settings-differ"),
                         ["settle_s: 60 in baseline 1; 0 in candidate 1"])

    def test_sampler(self):
        details = self.check([self.report(CANDIDATE, command=["python3", "other.py"])],
                             "sampler-differs")
        self.assertIn('["python3", "other.py"] in candidate 1', details[0])

    def test_target(self):
        itself = self.report(CANDIDATE, edit=lambda data: data.update(
            target_pid=data["sampler_pid"]))
        details = self.check([itself], "target-differs")
        self.assertEqual(details, ["another process in baseline 1; "
                                   "the sampler itself in candidate 1"])

    def test_hardware(self):
        self.check([self.report(CANDIDATE, cpu_model="Other CPU")], "hardware-differs")
        self.check([self.report(CANDIDATE, architecture="aarch64")], "hardware-differs")

    def test_total_memory(self):
        def scale(factor):
            def edit(data):
                for sample in data["samples"]:
                    sample["metrics"]["total_mib"] *= factor
                sampler.resummarize(data)
            return edit

        details = self.check([self.report(CANDIDATE, edit=scale(1.05))], "hardware-differs")
        self.assertEqual(details, ["total memory from 8192.0 to 8601.6 MiB"])
        result = compare.compare([self.report()], [self.report(CANDIDATE, edit=scale(1.01))])
        self.assertEqual(result["verdict"], "COMPARABLE")
        self.assertEqual(self.reason(result, "memory-total-differs"),
                         ["from 8192.0 to 8273.9 MiB"])

    def test_conditions(self):
        for name in compare.CONDITIONS:
            with self.subTest(name=name):
                details = self.check([self.report(dict(CANDIDATE, **{name: "other"}))],
                                     "conditions-differ")
                self.assertTrue(details[0].startswith(f"{name}: "))

    def test_workload(self):
        self.check([self.report(dict(CANDIDATE, workload="blender scene"))],
                   "workload-differs")
        self.check([self.report(dict(CANDIDATE, fixture_sha256="1" * 64))], "workload-differs")
        trials = [dict(BASELINE, workload=f"cold boot {i} of 2") for i in (1, 2)]
        baseline = [self.report(controls) for controls in trials]
        swapped = [self.report(dict(controls, mode="installed")) for controls in trials[::-1]]
        self.assertEqual(compare.compare(baseline, swapped)["verdict"], "COMPARABLE")
        repeated = [self.report(dict(trials[0], mode="installed")) for _ in range(2)]
        self.check(repeated, "workload-differs", baseline)
        fewer = [self.report(dict(trials[0], mode="installed"))]
        self.check(fewer + [self.report(dict(trials[0], mode="installed", workload="x"))],
                   "workload-differs", baseline)
        more = [self.report(dict(trials[1], mode="installed")) for _ in range(2)]
        self.assertEqual(compare.compare(baseline, fewer + more)["verdict"], "COMPARABLE")

    def test_mixed_group(self):
        baseline = [self.report(), self.report(dict(BASELINE, mode="installed"))]
        details = self.check([self.report(CANDIDATE)], "group-mixed", baseline)
        self.assertEqual(details, ['mode: "live" in baseline 1; "installed" in baseline 2'])
        baseline = [self.report(), self.report(kernel="7.4.0-arch1-1")]
        self.check([self.report(CANDIDATE)], "group-mixed", baseline)


class Gaps(Case):
    def test_each_unrecorded_control(self):
        for name in check.CONTROLS:
            with self.subTest(name=name):
                result = compare.compare([self.report()],
                                         [self.report(dict(CANDIDATE, **{name: None}))])
                self.assertEqual(result["verdict"], "UNCONFIRMED")
                self.assertEqual(self.reason(result, "control-unrecorded"),
                                 [f"{name} in candidate 1"])
                self.assertTrue(result["metrics"])

    def test_ignored_control(self):
        idle = dict(CANDIDATE, fixture_sha256=None)
        result = compare.compare([self.report(dict(BASELINE, fixture_sha256=None))],
                                 [self.report(idle)], ignore_controls=["fixture_sha256"])
        self.assertEqual(result["verdict"], "COMPARABLE")
        self.assertEqual(self.reason(result, "control-ignored"), ["fixture_sha256"])
        result = compare.compare([self.report()], [self.report(dict(CANDIDATE, gpu="other"))],
                                 ignore_controls=["gpu"])
        self.assertEqual(result["verdict"], "COMPARABLE")
        with self.assertRaises(ValueError):
            compare.compare([self.report()], [self.report()], ignore_controls=["colour"])

    def test_unrecorded_workload_still_shows_a_recorded_difference(self):
        baseline = [self.report(), self.report()]
        candidate = [self.report(dict(CANDIDATE, workload="other")),
                     self.report(dict(CANDIDATE, workload=None))]
        result = compare.compare(baseline, candidate)
        self.assertEqual(result["verdict"], "INCOMPARABLE")
        self.assertIn("workload-differs", self.codes(result))
        candidate = [self.report(CANDIDATE), self.report(dict(CANDIDATE, workload=None))]
        self.assertEqual(compare.compare(baseline, candidate)["verdict"], "UNCONFIRMED")

    def test_platform(self):
        for name in ("cpu_model", "os"):
            with self.subTest(name=name):
                result = compare.compare([self.report()], [self.report(CANDIDATE, **{name: None})])
                self.assertEqual(result["verdict"], "UNCONFIRMED")
                self.assertEqual(self.reason(result, "platform-unrecorded"),
                                 [f"{name} in candidate 1"])

    def test_ambient_is_a_note(self):
        result = compare.compare([self.report()],
                                 [self.report(dict(CANDIDATE, ambient="27 C"))])
        self.assertEqual(result["verdict"], "COMPARABLE")
        self.assertIn("ambient-differs", self.codes(result))

    def test_unavailable_metric_and_throttling(self):
        def blank(data):
            for sample in data["samples"]:
                sample["metrics"]["thermal_zone_max_c"] = None
            sampler.resummarize(data)

        def throttle(data):
            data["samples"][-1]["metrics"]["core_throttle_max_count"] = 3
            sampler.resummarize(data)

        candidate = [self.valid(self.report(CANDIDATE, edit=blank)),
                     self.valid(self.report(CANDIDATE, edit=throttle))]
        result = compare.compare([self.report()], candidate)
        self.assertEqual(result["verdict"], "COMPARABLE")
        self.assertIn("thermal_zone_max_c in candidate 1",
                      self.reason(result, "metric-unavailable"))
        self.assertEqual(self.reason(result, "throttling-observed"),
                         ["from 0 to 3 in candidate 2"])
        row, = [row for row in result["metrics"] if row["name"] == "thermal_zone_max_c"]
        self.assertIsNone(row["baseline"])
        self.assertIn(f"{'thermal_zone_max_c':<28}{'unavailable':>14}",
                      compare.render(result))


class Invalid(Case):
    def test_rejected_reports_stop_the_comparison(self):
        failed = self.report(CANDIDATE, status="failed", error="target process changed")
        junk = self.folder / "junk.json"
        junk.write_text('{"schema": 1, "schema": 1}')
        for path, text in ((failed, "run failed"), (junk, "invalid JSON"),
                           (self.folder / "absent.json", "cannot read")):
            with self.subTest(path=path.name):
                result = compare.compare([self.report()], [path])
                self.assertEqual(result["verdict"], "INVALID")
                self.assertEqual(result["metrics"], [])
                detail, = self.reason(result, "report-invalid")
                self.assertIn(text, detail)
                self.assertTrue(detail.startswith("candidate 1: "))

    def test_special_files_are_not_read(self):
        fifo = self.folder / "fifo"
        os.mkfifo(fifo)
        with deadline():
            for path in (fifo, Path("/dev/null"), self.folder):
                with self.subTest(path=path):
                    result = compare.compare([self.report()], [path])
                    self.assertEqual(result["verdict"], "INVALID")

    def test_validator_options_are_passed(self):
        baseline = [self.report()]
        short = [self.report(CANDIDATE, settle_s=0)]
        self.assertEqual(compare.compare(baseline, short, protocol=True)["verdict"], "INVALID")
        lax = [self.report(CANDIDATE, edit=lambda data: data["controls"].update(gpu=None))]
        result = compare.compare(baseline, lax, require_controls=["gpu"])
        self.assertIn("required control", self.reason(result, "report-invalid")[0])
        late = compare.compare(baseline, [self.report(CANDIDATE)], max_lateness=0.001)
        self.assertEqual(late["verdict"], "INVALID")

    def test_duplicates(self):
        report = self.report()
        result = compare.compare([report], [report])
        self.assertEqual(result["verdict"], "INVALID")
        self.assertEqual({code for code, _ in result["reasons"]}, {"duplicate-report"})
        self.assertEqual(result["metrics"], [])
        self.assertIn("identical bytes in baseline 1; candidate 1",
                      self.reason(result, "duplicate-report"))
        copy_path = self.folder / "reformatted.json"
        copy_path.write_text(json.dumps(json.loads(report.read_text())))
        result = compare.compare([report], [copy_path])
        self.assertEqual(self.reason(result, "duplicate-report"),
                         ["the same start time and sampler process in baseline 1; "
                          "candidate 1"])

    def test_junk_values_never_raise(self):
        generator = random.Random(5)
        junk = [None, True, -1, 2 ** 70, 1.5, "", "\x1b[2J", [], {}, [1, {"a": None}]]
        paths = list(sampler.paths(self.base))
        for _ in range(150):
            data = copy.deepcopy(self.base)
            path = generator.choice(paths[1:])
            sampler.replace(data, path, generator.choice(junk))
            target = self.folder / "junk.json"
            target.write_text(json.dumps(data))
            result = compare.compare([self.report()], [target])
            self.assertIn(result["verdict"], compare.EXIT)
            for line in compare.render(result):
                self.assertRegex(line, PRINTABLE)


class Output(Case):
    def test_text_and_json(self):
        baseline, candidate = self.pair(1, 1)
        result = compare.compare(baseline, candidate)
        lines = compare.render(result)
        self.assertEqual(lines[0], "Benchmark comparison: COMPARABLE")
        self.assertRegex(lines[1], r'^baseline 1 PASS ".*report-1\.json" sha256 [0-9a-f]{16}$')
        self.assertIn("Candidate minus baseline, from the mean of each report.", lines)
        self.assertTrue(any(line.startswith("unavailable_mib ") for line in lines))
        self.assertIn("note few-trials: baseline 1; candidate 1", lines)
        document = json.loads(json.dumps(compare.as_json(result), allow_nan=False))
        self.assertEqual(document["verdict"], "COMPARABLE")
        self.assertEqual(document["reasons"][0]["kind"], "note")
        self.assertNotIn("data", document["reports"][0])

    def test_unconfirmed_heading(self):
        result = compare.compare([self.report()], [self.report(dict(CANDIDATE, gpu=None))])
        self.assertIn("Unconfirmed pair: the means below are for review only.",
                      compare.render(result))

    def test_untrusted_text_is_escaped(self):
        hostile = dict(CANDIDATE, gpu="\x1b]0;owned\x07\x1b[2J", build="line\nbreak")
        result = compare.compare([self.report()], [self.report(hostile)])
        text = "\n".join(compare.render(result))
        self.assertNotIn("\x1b", text)
        self.assertIn("\\u001b]0;owned", text)
        self.assertNotIn("line\nbreak", text)
        for line in text.splitlines():
            self.assertRegex(line, PRINTABLE)


class ReadOnly(Case):
    def test_reports_are_unchanged_and_read_once(self):
        baseline, candidate = self.pair(2, 2)
        before = {path: (path.read_bytes(), os.stat(path).st_mtime_ns)
                  for path in baseline + candidate}
        loads = []
        real = check.load

        def record(path):
            loads.append(path)
            return real(path)

        with mock.patch.object(check, "load", record):
            compare.compare(baseline, candidate)
        self.assertEqual(loads, baseline + candidate)
        for path, state in before.items():
            self.assertEqual((path.read_bytes(), os.stat(path).st_mtime_ns), state)

    def test_source_writes_nothing(self):
        tree = ast.parse(TOOL.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                self.assertNotIn((node.value.id, node.attr),
                                 {("os", "open"), ("os", "write"), ("os", "remove"),
                                  ("os", "replace"), ("os", "rename")})
                self.assertNotIn(node.attr, {"write_text", "write_bytes", "unlink", "mkdir"})
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                self.assertNotIn(node.func.id, {"open", "exec", "eval", "__import__"})


class CommandLine(Case):
    def run_main(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stderr(io.StringIO()):
            try:
                return compare.main([str(arg) for arg in argv], out), out.getvalue()
            except SystemExit as exit:
                return exit.code, out.getvalue()

    def test_exit_status(self):
        base, cand = self.report(), self.report(CANDIDATE)
        self.assertEqual(self.run_main("--baseline", base, "--candidate", cand)[0], 0)
        status, out = self.run_main("--json", "--baseline", base, "--candidate", cand)
        self.assertEqual((status, json.loads(out)["verdict"]), (0, "COMPARABLE"))
        other = self.report(CANDIDATE, settle_s=0)
        self.assertEqual(self.run_main("--baseline", base, "--candidate", other)[0], 1)
        status, out = self.run_main("--protocol", "--baseline", base, "--candidate", cand)
        self.assertEqual(status, 1)
        self.assertIn("gap too-few-trials: baseline 1; candidate 1", out)
        for argv in (("--baseline", base), ("--candidate", cand),
                     ("--baseline", base, "--candidate", cand, "--ignore-control", "colour"),
                     ("--baseline", base, "--candidate", cand, "--max-lateness", "-1"),
                     ("--baseline", base, "--candidate", cand, "--max-lateness", "nan")):
            with self.subTest(argv=argv[-2:]):
                self.assertEqual(self.run_main(*argv), (2, ""))

    def test_isolated_run(self):
        base, cand = self.report(), self.report(CANDIDATE)
        result = subprocess.run([sys.executable, "-I", "-B", str(TOOL), "--baseline", str(base),
                                 "--candidate", str(cand)], cwd=self.folder,
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[0], "Benchmark comparison: COMPARABLE")
        self.assertEqual(result.stderr, "")


class Contract(unittest.TestCase):
    def test_controls_are_partitioned(self):
        sets = (compare.CONDITIONS, compare.WORKLOAD, compare.SOFTWARE, compare.AMBIENT)
        names = [name for group in sets for name in group]
        self.assertEqual(sorted(names), sorted(check.CONTROLS))
        self.assertEqual(len(names), len(set(names)))

    def test_compared_metrics(self):
        self.assertFalse(set(compare.COMPARED) & set(check.COUNTERS))
        self.assertNotIn("core_throttle_max_count", compare.COMPARED)
        self.assertTrue(set(check.DELTAS + check.PERCENTAGES + check.MEMORY)
                        <= set(compare.COMPARED))
        self.assertEqual(set(compare.OVERHEAD.values()) - check.OVERHEAD, set())

    def test_protocol_text(self):
        text = " ".join((ROOT / "BENCHMARKS.md").read_text().split())
        for phrase in ("Run five cold boots per configuration.",
                       "Investigate repeatable regressions over 5% against matched minimal Arch.",
                       "Separate live and installed runs.",
                       "Use the same sampler, options and sampling target on both systems.",
                       "Flag differences in hardware, software, workload or missing observations "
                       "before interpreting a result.",
                       "Compare the same workload on the same machine against minimal Arch with "
                       "identical labwc settings."):
            self.assertIn(phrase, text)
        self.assertEqual((compare.TRIALS, compare.INVESTIGATE), (5, 0.05))

    def test_reasons_are_raised_tested_and_documented(self):
        source, tests = TOOL.read_text(), Path(__file__).read_text()
        handoff = HANDOFF.read_text()
        for code, (kind, message) in compare.REASONS.items():
            with self.subTest(code=code):
                self.assertIn(kind, ("invalid", "mismatch", "gap", "note"))
                self.assertRegex(message, r"^[A-Z][\x20-\x7e]+\.$")
                self.assertGreaterEqual(source.count(f'"{code}"'), 2)
                self.assertIn(f'"{code}"', tests)
                self.assertIn(f"`{code}`", handoff)


@contextlib.contextmanager
def deadline(seconds=5):
    def expired(signum, frame):
        raise TimeoutError("blocked on a special file")

    previous = signal.signal(signal.SIGALRM, expired)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


if __name__ == "__main__":
    unittest.main()

# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check the Q01 report validator against real sampler output and corrupted copies."""

import contextlib
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[2] / "tools"
sys.path.insert(0, str(TOOLS))
import bench
import check_benchmark as check

SAMPLES = 4
BASE_TICKS = (100, 10, 50, 1000, 20, 5, 6, 0)
RATES = (7, 1, 3, 80, 0, 1, 0, 0)


def write(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def host(root, step):
    """Write the counters a fake host shows after `step` intervals."""
    ticks = [base + step * rate for base, rate in zip(BASE_TICKS, RATES)]
    ticks[0] += step * step  # uneven load
    ticks[4] += sum(i % 3 for i in range(1, step + 1))  # no iowait in the third interval
    write(root, "stat", "cpu " + " ".join(map(str, ticks)) + " 0 0\ncpu0 1\n")
    write(root, "meminfo", f"MemTotal: 8192 kB\nMemAvailable: {5632 - 64 * step} kB\n"
          "SwapTotal: 2048 kB\nSwapFree: 1536 kB\n")
    write(root, "42/smaps_rollup", f"Pss: {512 + 16 * step} kB\n")
    # The write counter falls at step 3, as after a counter reset.
    written = 10 if step == 3 else 70 * step
    write(root, "42/io", f"read_bytes: {4096 * step}\nwrite_bytes: {written}\n")
    write(root, "fs/cgroup/app.slice/sample.scope/memory.current", str(1572864 + 4096 * step))
    write(root, "pressure/cpu", f"some avg10=0.10 total={412 + 100 * step}\nfull avg10=0 total=5\n")
    write(root, "pressure/io", f"some avg10=0.00 total={90 + step}\n")
    write(root, "class/thermal/thermal_zone0/temp", str(41250 + 250 * step))


def run_sampler(root, advance=True):
    """Run the real Q01 sampler on a fake host with a simulated clock and return its report."""
    write(root, "cpuinfo", "model name : Synthetic CPU\n")
    write(root, "42/stat", "42 (fake (app)) S " + "0 " * 18 + "123 0\n")
    write(root, "42/cgroup", "0::/app.slice/sample.scope\n")
    write(root, "devices/system/cpu/cpu0/thermal_throttle/core_throttle_count", "0")
    write(root, "controls.toml", 'system = "minimal Arch"\nworkload = "idle selector"\n')
    host(root, 0)
    steps = iter(range(SAMPLES + 1))

    def sleep(_seconds):
        step = next(steps)
        if step and advance:
            host(root, step)

    clock = [0]
    for index in range(1, SAMPLES + 1):
        clock += [index - 0.998, index + 0.0004 * index]
    clock.append(SAMPLES + 0.003)
    env = {"BENCH_PID": "42", "BENCH_SETTLE": "0", "BENCH_SAMPLES": str(SAMPLES),
           "BENCH_CONTROLS": str(root / "controls.toml")}
    with patch.multiple(bench, ROOT=root, PROC=root, SYS=root), \
            patch.dict(bench.os.environ, env, clear=True), \
            patch.object(bench.time, "sleep", side_effect=sleep), \
            patch.object(bench.time, "monotonic", side_effect=clock), \
            patch.object(bench.time, "process_time", side_effect=[0, 0.02]), \
            contextlib.redirect_stdout(io.StringIO()):
        bench.main()
    report, = root.glob("out/q01/run-*/report.json")
    return report


def resummarize(data):
    """Rebuild the summary with the sampler's own code after an intended change."""
    rows = [sample["metrics"] for sample in data["samples"]]
    data["summary"] = {key: bench.summarize(row[key] for row in rows) for key in rows[-1]}


def paths(node, prefix=()):
    yield prefix
    children = node.items() if isinstance(node, dict) else enumerate(node) \
        if isinstance(node, list) else ()
    for key, child in children:
        yield from paths(child, prefix + (key,))


def replace(data, path, value):
    for key in path[:-1]:
        data = data[key]
    data[path[-1]] = value


class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            cls.raw = run_sampler(Path(tmp)).read_text()

    def report(self):
        return json.loads(self.raw)

    def result(self, mutate=None, **options):
        data = self.report()
        if mutate:
            mutate(data)
        return check.validate(data, **options)

    def assertAccepted(self, mutate=None, **options):
        result = self.result(mutate, **options)
        self.assertTrue(result.valid, result.errors)
        return result

    def assertRejected(self, pattern, mutate=None, **options):
        result = self.result(mutate, **options)
        self.assertFalse(result.valid, "the changed report was accepted")
        self.assertTrue(any(re.search(pattern, text) for text in result.errors),
                        f"no error matches {pattern!r}: {result.errors}")
        return result


class SamplerOutput(Fixture):
    def test_real_sampler_report_passes(self):
        result = self.assertAccepted()
        self.assertTrue(result.facts[0].startswith("4 of 4 samples, settle 0 s, latest sample"))
        unavailable, = (fact for fact in result.facts if fact.startswith("unavailable: "))
        self.assertEqual(unavailable.removeprefix("unavailable: ").split(", "), [
            "gpu_max_used_vram_mib", "target_main_wakeups", "memory_pressure_some_us",
            "delta_target_main_wakeups", "delta_memory_pressure_some_us"])

    def test_counter_reset_is_reported_but_accepted(self):
        data = self.report()
        self.assertIsNone(data["samples"][2]["metrics"]["delta_target_write_bytes"])
        self.assertEqual(data["samples"][3]["metrics"]["delta_target_write_bytes"], 270)
        result = self.assertAccepted()
        self.assertIn("target_write_bytes regressed in 1 of 4 intervals and those deltas are null",
                      result.warnings)

    def test_unrecorded_controls_are_listed(self):
        missing, = (text for text in self.result().warnings if text.startswith("controls"))
        self.assertEqual(missing, "controls not recorded: mode, build, snapshot, gpu, driver, "
                         "firmware, display, power, ambient, labwc, fixture_sha256")

    def test_short_run_warns_and_protocol_rejects(self):
        self.assertTrue(any("not the protocol run" in text for text in self.result().warnings))
        self.assertRejected(r"^settings: settle 0 s, 4 samples", protocol=True)

    def test_workload_is_opaque_text(self):
        def workload(data):
            data["controls"]["workload"] = "any reviewed editor, calculator or viewer, run 3 of 5"
        self.assertAccepted(workload)
        source = (TOOLS / "check_benchmark.py").read_text().lower()
        for name in ("blender", "wireshark", "galculator", "catalog"):
            self.assertNotIn(name, source)

    def test_schema_matches_sampler(self):
        data = self.report()
        self.assertEqual(check.CONTROLS, bench.CONTROLS)
        self.assertEqual(check.COUNTERS, bench.COUNTERS)
        self.assertEqual(list(check.CPU_FIELDS), bench.CPU_FIELDS)
        self.assertEqual(check.TOP, data.keys())
        self.assertEqual(set(check.SNAPSHOT), data["baseline"]["metrics"].keys())
        self.assertEqual(set(check.METRICS), data["samples"][0]["metrics"].keys())
        self.assertEqual(check.OVERHEAD, data["overhead"].keys())

    def test_real_failed_run_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaisesRegex(ValueError, "did not advance"):
                run_sampler(root, advance=False)
            report, = root.glob("out/q01/run-*/report.json")
            result, _ = check.check_file(report)
        self.assertFalse(result.valid)
        self.assertRegex(result.errors[0], r"run failed after 0 of 4 samples: .*did not advance")


class FailedAndIncomplete(Fixture):
    def test_failed_status(self):
        def failed(data):
            data.update(status="failed", error="target process changed during sampling")
            del data["samples"][2:], data["summary"], data["overhead"]
        self.assertRejected(r"run failed after 2 of 4 samples: \"target process changed", failed)

    def test_error_in_passed_run(self):
        self.assertRejected("a passed run must not record an error",
                            lambda data: data.update(error="interrupted"))

    def test_unknown_status(self):
        for status in ("running", None, True):
            with self.subTest(status=status):
                self.assertRejected('^status: expected "passed"',
                                    lambda data: data.update(status=status))

    def test_missing_sample(self):
        self.assertRejected(r"incomplete run with 3 of 4 samples",
                            lambda data: data["samples"].pop())

    def test_extra_sample(self):
        self.assertRejected(r"4 samples recorded but sample_count is 3",
                            lambda data: data.update(sample_count=3))

    def test_no_samples(self):
        self.assertRejected(r"^samples: no samples recorded", lambda data: data.update(samples=[]))
        self.assertRejected(r"^samples: expected a list", lambda data: data.update(samples={}))

    def test_settings_range(self):
        for key, value in (("sample_count", 0), ("sample_count", 3601), ("sample_count", True),
                           ("sample_count", 4.0), ("settle_s", -1), ("settle_s", "60"),
                           ("interval_s", 0), ("interval_s", None)):
            with self.subTest(key=key, value=value):
                self.assertRejected(f"^{key}: expected", lambda data: data.update({key: value}))

    def test_missing_and_unexpected_sections(self):
        for key in ("baseline", "summary", "overhead", "samples", "controls", "started_utc",
                    "command", "sample_count"):
            with self.subTest(key=key):
                self.assertRejected(rf"^report\.{key}: missing field",
                                    lambda data: data.pop(key))
        self.assertRejected(r'^report\."comparison": unexpected field',
                            lambda data: data.update(comparison="faster"))

    def test_schema_version(self):
        for value in (2, True, "1", 1.0):
            with self.subTest(value=value):
                self.assertRejected("^schema: expected 1", lambda data: data.update(schema=value))


class Timestamps(Fixture):
    def test_elapsed_time_increases(self):
        def repeat(data):
            data["samples"][2]["elapsed_s"] = data["samples"][1]["elapsed_s"]
        self.assertRejected(r"^samples\[2\]\.elapsed_s: 2\.0008 s is not after 2\.0008 s", repeat)

    def test_sample_before_deadline(self):
        def early(data):
            data["samples"][0]["elapsed_s"] = 0.9
        self.assertRejected(r"0\.9 s precedes the 1 s sampling deadline", early)

    def test_scheduling_delay(self):
        def late(data):
            data["samples"][1]["elapsed_s"] = 2.5
        self.assertRejected(r"0\.500 s after the 2 s deadline exceeds 0\.1 s", late)
        self.assertAccepted(late, max_lateness=0.6)
        self.assertRejected(r"exceeds 0 s", max_lateness=0)

    def test_malformed_elapsed_time(self):
        for value in (0, -1, None, "1.0", True, float("nan")):
            with self.subTest(value=value):
                def bad(data):
                    data["samples"][0]["elapsed_s"] = value
                self.assertRejected(r"^samples\[0\]\.elapsed_s: expected positive seconds", bad)

    def test_start_time_in_utc(self):
        for value in ("2026-12-22T10:00:00", "2026-12-22T10:00:00+01:00", "yesterday",
                      1766397600, None):
            with self.subTest(value=value):
                self.assertRejected("^started_utc: expected",
                                    lambda data: data.update(started_utc=value))
        self.assertAccepted(lambda data: data.update(started_utc="2026-12-22T10:00:00Z"))

    def test_collection_covers_last_sample(self):
        def short(data):
            data["overhead"].update(elapsed_s=3.5, one_core_pct=100 * 0.02 / 3.5)
        self.assertRejected(r"3\.5 s ends before the last sample at 4\.0016 s", short)


class CpuDeltas(Fixture):
    def test_busy_percentage_matches_ticks(self):
        def busy(data):
            data["samples"][1]["metrics"]["cpu_busy_pct"] += 1
        self.assertRejected(r"^samples\[1\]\.metrics\.cpu_busy_pct: .* differs from .* "
                            "recalculated from raw ticks", busy)

    def test_iowait_percentage_matches_ticks(self):
        def wait(data):
            self.assertEqual(data["samples"][2]["metrics"]["iowait_pct"], 0)
            data["samples"][2]["metrics"]["iowait_pct"] = 5.0
        self.assertRejected(r"^samples\[2\]\.metrics\.iowait_pct: 5\.0 differs from 0\.0", wait)

    def test_regressed_ticks(self):
        def regress(data):
            data["samples"][2]["cpu_ticks"][0] = data["samples"][1]["cpu_ticks"][0] - 1
        self.assertRejected(r"^samples\[2\]\.cpu_ticks: user regressed", regress)

        def baseline(data):
            data["baseline"]["cpu_ticks"][3] = 10**6
        self.assertRejected(r"^samples\[0\]\.cpu_ticks: idle regressed", baseline)

    def test_stalled_ticks(self):
        def stall(data):
            data["samples"][2]["cpu_ticks"] = list(data["samples"][1]["cpu_ticks"])
        self.assertRejected(r"^samples\[2\]\.cpu_ticks: CPU counters did not advance", stall)

    def test_malformed_ticks(self):
        for value in ([1] * 7, [1] * 9, [-1] + [1] * 7, [1.5] + [1] * 7, [True] * 8, "1 2 3",
                      [2**64] + [1] * 7, None):
            with self.subTest(value=value):
                def bad(data):
                    data["samples"][1]["cpu_ticks"] = value
                self.assertRejected(r"^samples\[1\]\.cpu_ticks: expected", bad)

    def test_cpu_field_order(self):
        def swap(data):
            data["cpu_fields"][3:5] = ["iowait", "idle"]
        self.assertRejected("^cpu_fields: expected", swap)

    def test_percentage_range(self):
        def over(data):
            data["samples"][0]["metrics"]["cpu_busy_pct"] = 100.5
        self.assertRejected("percentage exceeds 100", over)


class Summaries(Fixture):
    def test_each_statistic_is_recalculated(self):
        for key, change in (("count", 1), ("mean", 0.5), ("median", 0.5), ("min", -0.5),
                            ("max", 0.5)):
            with self.subTest(key=key):
                def shift(data):
                    data["summary"]["cpu_busy_pct"][key] += change
                self.assertRejected(rf"^summary\.cpu_busy_pct\.{key}: ", shift)

    def test_even_count_median(self):
        data = self.report()
        values = sorted(sample["metrics"]["target_pss_mib"] for sample in data["samples"])
        self.assertEqual(data["summary"]["target_pss_mib"]["median"], (values[1] + values[2]) / 2)
        self.assertAccepted()

    def test_count_must_be_an_integer(self):
        def real(data):
            data["summary"]["cpu_busy_pct"]["count"] = 4.0
        self.assertRejected(r"^summary\.cpu_busy_pct\.count: 4\.0 but 4 observed", real)

    def test_missing_and_extra_summaries(self):
        self.assertRejected(r"^summary\.iowait_pct: missing field",
                            lambda data: data["summary"].pop("iowait_pct"))
        self.assertRejected(r"^summary\.cpu_busy_pct\.median: missing field",
                            lambda data: data["summary"]["cpu_busy_pct"].pop("median"))
        self.assertRejected(r'^summary\."p95_cpu": unexpected field',
                            lambda data: data["summary"].update(p95_cpu={"count": 0}))

    def test_unavailable_metric_has_count_only(self):
        for entry in ({"count": 1, "mean": 0, "median": 0, "min": 0, "max": 0}, {"count": False},
                      {"count": 0, "mean": 0}, None):
            with self.subTest(entry=entry):
                def fake(data):
                    data["summary"]["gpu_max_used_vram_mib"] = entry
                self.assertRejected(r'^summary\.gpu_max_used_vram_mib: expected \{"count": 0\}',
                                    fake)

    def test_observed_metric_needs_statistics(self):
        def empty(data):
            data["summary"]["target_pss_mib"] = {"count": 0}
        self.assertRejected(r"^summary\.target_pss_mib\.mean: missing field", empty)

    def test_summary_excludes_nulls(self):
        def gap(data):
            data["samples"][1]["metrics"]["target_pss_mib"] = None
        self.assertRejected(r"^summary\.target_pss_mib\.count: 4 but 3 observed values", gap)
        result = self.assertAccepted(lambda data: (gap(data), resummarize(data)))
        self.assertIn("target_pss_mib missing in 1 of 4 samples", result.warnings)


class MissingCounters(Fixture):
    def test_absent_field_differs_from_null(self):
        self.assertRejected(r"^samples\[1\]\.metrics\.target_read_bytes: missing field",
                            lambda data: data["samples"][1]["metrics"].pop("target_read_bytes"))
        self.assertRejected(r"^baseline\.metrics\.cgroup_memory_mib: missing field",
                            lambda data: data["baseline"]["metrics"].pop("cgroup_memory_mib"))

    def test_repeated_errors_are_merged(self):
        def drop(data):
            for sample in data["samples"]:
                del sample["metrics"]["target_read_bytes"]
        result = self.assertRejected(r"^samples\[0\]\.metrics\.target_read_bytes: missing field "
                                     r"\(also in 3 more samples\)$", drop)
        self.assertFalse(any(text.startswith("samples[1]") for text in result.errors))

    def test_mandatory_readings(self):
        for name in ("total_mib", "unavailable_mib", "swap_used_mib", "cpu_busy_pct",
                     "iowait_pct"):
            with self.subTest(name=name):
                def null(data):
                    data["samples"][0]["metrics"][name] = None
                self.assertRejected(rf"^samples\[0\]\.metrics\.{name}: mandatory reading", null)
        self.assertRejected(r"^baseline\.metrics\.total_mib: mandatory reading",
                            lambda data: data["baseline"]["metrics"].update(total_mib=None))

    def test_required_metrics(self):
        self.assertRejected(r"^samples\.metrics\.target_main_wakeups: required metric missing "
                            "in 4 of 4 samples", require_metrics=["target_main_wakeups"])
        self.assertAccepted(require_metrics=["target_pss_mib", "cgroup_memory_mib",
                                             "delta_target_read_bytes"])
        self.assertRejected(r"delta_target_write_bytes: required metric missing in 1 of 4",
                            require_metrics=["delta_target_write_bytes"])

    def test_unknown_options_raise(self):
        data = self.report()
        for options in ({"require_metrics": ["target_pss"]}, {"require_controls": ["hostname"]},
                        {"max_lateness": -1}, {"max_lateness": math.nan}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                check.validate(data, **options)

    def test_delta_without_reading(self):
        def gap(data):
            data["samples"][1]["metrics"]["target_read_bytes"] = None
        self.assertRejected(r"^samples\[1\]\.metrics\.delta_target_read_bytes: has a value "
                            "although a reading is missing", gap)

    def test_delta_recalculated(self):
        def wrong(data):
            data["samples"][1]["metrics"]["delta_target_read_bytes"] += 1
        self.assertRejected(r"delta_target_read_bytes: 4097 differs from 4096", wrong)

        def null(data):
            data["samples"][0]["metrics"]["delta_target_read_bytes"] = None
        self.assertRejected(r"^samples\[0\]\.metrics\.delta_target_read_bytes: None differs", null)

    def test_reset_counter_needs_null_delta(self):
        def zero(data):
            data["samples"][2]["metrics"]["delta_target_write_bytes"] = 0
        self.assertRejected(r"must be null because target_write_bytes regressed from 140 to 10",
                            zero)

    def test_counter_types(self):
        for value in (1.5, -1, "7", 2**64, True):
            with self.subTest(value=value):
                def bad(data):
                    data["samples"][2]["metrics"]["target_read_bytes"] = value
                self.assertRejected(r"target_read_bytes: counter must be null or a nonnegative",
                                    bad)

    def test_gauge_values(self):
        self.assertRejected(r"target_pss_mib: must not be negative",
                            lambda data: data["samples"][0]["metrics"].update(target_pss_mib=-1))
        self.assertRejected(r"thermal_zone_max_c: must be null or a finite number",
                            lambda data: data["samples"][0]["metrics"].update(
                                thermal_zone_max_c="hot"))

        def cold(data):
            data["samples"][0]["metrics"]["thermal_zone_max_c"] = -5.0
            resummarize(data)
        self.assertAccepted(cold)

    def test_memory_consistency(self):
        self.assertRejected(r"unavailable_mib: 9000 MiB exceeds total memory 8\.0 MiB",
                            lambda data: data["samples"][0]["metrics"].update(
                                unavailable_mib=9000))

    def test_total_memory_change_is_reported(self):
        def grow(data):
            data["samples"][3]["metrics"]["total_mib"] = 8.5
            resummarize(data)
        result = self.assertAccepted(grow)
        self.assertIn("total memory changed between 8.0 and 8.5 MiB", result.warnings)

    def test_controls(self):
        self.assertRejected(r"^controls\.build: required control was not recorded",
                            require_controls=["build"])
        self.assertAccepted(require_controls=["system", "workload"])
        for value in ("", "  ", 5, ["minimal Arch"]):
            with self.subTest(value=value):
                self.assertRejected(r"^controls\.system: expected null or nonempty text",
                                    lambda data: data["controls"].update(system=value))
        self.assertRejected(r'^controls\."hostname": unexpected field',
                            lambda data: data["controls"].update(hostname="lab-3"))
        result = self.assertAccepted(lambda data: data["controls"].update(fixture_sha256="abc"))
        self.assertIn("controls.fixture_sha256 is not a 64-digit hexadecimal SHA-256",
                      result.warnings)
        result = self.assertAccepted(
            lambda data: data["controls"].update(fixture_sha256="0436ad5b" * 8))
        self.assertFalse(any("fixture_sha256" in text for text in result.warnings))


class OverheadAndPlatform(Fixture):
    def test_overhead_percentage_recalculated(self):
        def double(data):
            data["overhead"]["one_core_pct"] *= 2
        self.assertRejected(r"^overhead\.one_core_pct: ", double)

    def test_overhead_fields(self):
        self.assertRejected(r"^overhead\.peak_rss_mib: missing field",
                            lambda data: data["overhead"].pop("peak_rss_mib"))
        self.assertRejected(r"^overhead\.sampler_cpu_s: expected nonnegative",
                            lambda data: data["overhead"].update(sampler_cpu_s=-1))
        self.assertRejected(r"^overhead\.elapsed_s: collection time must be positive",
                            lambda data: data["overhead"].update(elapsed_s=0))

    def test_platform_fields(self):
        self.assertRejected("^kernel: expected nonempty text", lambda data: data.update(kernel=""))
        self.assertRejected("^command: expected a nonempty list",
                            lambda data: data.update(command=[]))
        self.assertRejected("^command: expected a nonempty list",
                            lambda data: data.update(command=["python3", ""]))
        for value in (0, True, 2**22 + 1, "42"):
            with self.subTest(value=value):
                self.assertRejected("^target_pid: expected an integer",
                                    lambda data: data.update(target_pid=value))
        result = self.assertAccepted(lambda data: data.update(cpu_model=None))
        self.assertIn("cpu_model not recorded", result.warnings)

    def test_sampler_as_target_is_reported(self):
        self.assertFalse(any("sampler itself" in text for text in self.result().warnings))
        result = self.assertAccepted(lambda data: data.update(target_pid=data["sampler_pid"]))
        self.assertTrue(any("sampler itself" in text for text in result.warnings))


class Robustness(Fixture):
    def test_any_field_replaced_with_junk(self):
        locations = [path for path in paths(self.report()) if path]
        self.assertGreater(len(locations), 300)
        for path in locations:
            for junk in (None, "x", [], {}, -1, 2**70, 1e300, True):
                data = self.report()
                replace(data, path, junk)
                result = check.validate(data)
                if junk == {}:
                    self.assertFalse(result.valid, path)


class Files(Fixture):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def save(self, name, text=None, data=None):
        path = self.dir / name
        path.write_text(text if text is not None else json.dumps(data))
        return path

    def cli(self, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = check.main([str(arg) for arg in args])
        return status, output.getvalue()

    def test_cli_accepts_valid_report_without_writing(self):
        path = self.save("report.json", self.raw)
        before = (path.read_bytes(), path.stat().st_mtime_ns, sorted(self.dir.iterdir()))
        path.chmod(0o444)
        self.dir.chmod(0o555)
        self.addCleanup(self.dir.chmod, 0o755)
        status, output = self.cli(path)
        self.assertEqual(status, 0)
        self.assertTrue(output.startswith(f"PASS {json.dumps(str(path))}\n"))
        self.assertIn(f"  sha256 {hashlib.sha256(self.raw.encode()).hexdigest()}\n", output)
        self.assertEqual(before, (path.read_bytes(), path.stat().st_mtime_ns,
                                  sorted(self.dir.iterdir())))

    def test_cli_fails_when_any_report_fails(self):
        data = self.report()
        data.update(status="failed", error="interrupted")
        good, bad = self.save("good.json", self.raw), self.save("bad.json", data=data)
        status, output = self.cli(good, bad)
        self.assertEqual(status, 1)
        self.assertIn('FAIL "', output)
        self.assertTrue(output.endswith("1 of 2 reports valid\n"))

    def test_cli_options(self):
        path = self.save("report.json", self.raw)
        self.assertEqual(self.cli(path, "--protocol")[0], 1)
        self.assertEqual(self.cli(path, "--require-metric", "target_main_wakeups")[0], 1)
        self.assertEqual(self.cli(path, "--require-control", "build")[0], 1)
        self.assertEqual(self.cli(path, "--max-lateness", "0")[0], 1)
        self.assertEqual(self.cli(path, "--require-control", "system")[0], 0)
        for bad in (["--max-lateness", "-1"], ["--max-lateness", "nan"],
                    ["--require-metric", "target_pss"], []):
            with self.subTest(bad=bad), self.assertRaises(SystemExit) as stop, \
                    contextlib.redirect_stderr(io.StringIO()):
                self.cli(*bad, *([path] if bad else []))
            self.assertEqual(stop.exception.code, 2)

    def test_invalid_json(self):
        huge = self.report()
        huge["samples"][0]["metrics"]["target_pss_mib"] = 123456.789
        cases = {
            "nan.json": (self.raw.replace('"one_core_pct": ', '"one_core_pct": NaN, "x": ', 1),
                         "non-finite number NaN"),
            "duplicate.json": ('{"status": "passed", "status": "failed"}',
                               'duplicate key "status"'),
            "truncated.json": (self.raw[:-40], "invalid JSON"),
            "array.json": ("[]", "^report: expected a JSON object"),
            "inf.json": (json.dumps(huge).replace("123456.789", "1e400"),
                         r"target_pss_mib: must be null or a finite number"),
        }
        for name, (text, pattern) in cases.items():
            with self.subTest(name=name):
                result, digest = check.check_file(self.save(name, text))
                self.assertFalse(result.valid)
                self.assertTrue(any(re.search(pattern, error) for error in result.errors),
                                result.errors)
                self.assertIsNotNone(digest)

    def test_binary_and_unreadable_paths(self):
        (self.dir / "binary.json").write_bytes(b"\xff\xfe{}")
        result, _ = check.check_file(self.dir / "binary.json")
        self.assertRegex(result.errors[0], "^file: invalid JSON")
        result, digest = check.check_file(self.dir / "missing.json")
        self.assertEqual(result.errors, ["file: cannot read: No such file or directory"])
        self.assertIsNone(digest)
        result, _ = check.check_file(self.dir)
        self.assertEqual(result.errors, ["file: cannot read: not a regular file"])
        if hasattr(os, "mkfifo"):
            fifo = self.dir / "pipe"
            os.mkfifo(fifo)
            result, _ = check.check_file(fifo)
            self.assertEqual(result.errors, ["file: cannot read: not a regular file"])

    def test_size_limit(self):
        with patch.object(check, "MAX_BYTES", 100):
            result, _ = check.check_file(self.save("report.json", self.raw))
        self.assertEqual(result.errors, ["file: cannot read: larger than 100 bytes"])

    def test_report_text_cannot_control_the_terminal(self):
        data = self.report()
        data.update(status="failed", error="\x1b]0;title\x07\nPASS forged.json")
        status, output = self.cli(self.save("bad.json", data=data))
        self.assertEqual(status, 1)
        self.assertNotIn("\x1b", output)
        self.assertNotIn("\nPASS", output)
        self.assertIn(r"\u001b]0;title\u0007\nPASS forged.json", output)


if __name__ == "__main__":
    unittest.main()

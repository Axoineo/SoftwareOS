# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise Q01 with synthetic Linux counters and a simulated clock."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import bench

MEM = "MemTotal: 8192 kB\nMemAvailable: 5632 kB\nSwapTotal: 2048 kB\nSwapFree: 1536 kB\n"


class Metrics(unittest.TestCase):
    def test_memory_and_swap_are_separate_mib(self):
        self.assertEqual(bench.memory(MEM), {
            "total_mib": 8, "unavailable_mib": 2.5, "swap_used_mib": 0.5,
        })
        for bad in ("9000", "-1", "NaN"):
            with self.assertRaises(ValueError):
                bench.memory(MEM.replace("5632", bad))
        with self.assertRaises(ValueError):
            bench.memory(MEM.replace("kB", "MB"))
        with self.assertRaises(KeyError):
            bench.memory("MemTotal: 1 kB")

    def test_cpu_ignores_duplicate_guest_and_separates_wait(self):
        old = bench.ticks("cpu 50 20 30 40 10 1 2 3 10 5\ncpu0 1")
        new = bench.ticks("cpu 65 25 40 90 20 4 4 8 25 10")
        self.assertEqual(bench.cpu_delta(old, new), {"cpu_busy_pct": 40, "iowait_pct": 10})
        for invalid in (old, [0] + new[1:], new[:6]):
            with self.assertRaises(ValueError):
                bench.cpu_delta(old, invalid)
        with self.assertRaises(ValueError):
            bench.ticks("cpu0 1 2 3 4 5 6 7 8")

    def test_deltas_handle_absent_counters_and_resets(self):
        start = dict.fromkeys(bench.COUNTERS, 10)
        end = dict(start, target_read_bytes=15, target_write_bytes=0, target_main_wakeups=None)
        change = bench.counter_deltas(start, end)
        self.assertEqual(change["delta_target_read_bytes"], 5)
        self.assertEqual(change["delta_cpu_pressure_some_us"], 0)
        self.assertIsNone(change["delta_target_write_bytes"])
        self.assertIsNone(change["delta_target_main_wakeups"])

    def test_statistics_preserve_zero_and_exclude_missing(self):
        self.assertEqual(bench.summarize([10, None, 0, 2, 4]), {
            "count": 4, "mean": 4, "median": 3, "min": 0, "max": 10,
        })
        self.assertEqual(bench.summarize([2, 9, 3])["median"], 3)
        self.assertEqual(bench.summarize([None]), {"count": 0})


class Sampler(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.target = self.root / "42"
        self.target.mkdir()
        (self.root / "meminfo").write_text(MEM)
        (self.root / "stat").write_text("cpu 0 0 0 100 0 0 0 0 0 0")
        (self.root / "cpuinfo").write_text("model name : CPU")
        (self.target / "stat").write_text("42 (a ) b) S " + "0 " * 18 + "123 0")
        self.enterContext(patch.multiple(bench, ROOT=self.root, PROC=self.root, SYS=self.root))
        self.enterContext(patch.dict(bench.os.environ, {
            "BENCH_PID": "42", "BENCH_SETTLE": "0", "BENCH_SAMPLES": "1",
        }, clear=True))

    def report(self):
        path, = self.root.glob("out/q01/run-*/report.json")
        return json.loads(path.read_text())

    def test_optional_counters_and_target_reuse(self):
        _, metrics = bench.snapshot(self.target, 123)
        self.assertIsNone(metrics["cgroup_memory_mib"])
        self.assertIsNone(metrics["gpu_max_used_vram_mib"])
        (self.target / "cgroup").write_text("0::/user.slice/sample.scope")
        group = self.root / "fs/cgroup/user.slice/sample.scope"
        group.mkdir(parents=True)
        (group / "memory.current").write_text("1572864")
        (self.target / "smaps_rollup").write_text("Pss: 512 kB")
        (self.target / "io").write_text("read_bytes: 0\nwrite_bytes: 70")
        (self.target / "sched").write_text("se.statistics.nr_wakeups : 17")
        _, metrics = bench.snapshot(self.target, 123)
        self.assertEqual(metrics["cgroup_memory_mib"], 1.5)
        self.assertEqual(metrics["target_pss_mib"], 0.5)
        self.assertEqual(metrics["target_read_bytes"], 0)
        self.assertEqual(metrics["target_main_wakeups"], 17)
        with self.assertRaisesRegex(ValueError, "target process"):
            bench.snapshot(self.target, 124)
        (self.target / "cgroup").write_text("0::/../../host")
        with self.assertRaises(ValueError):
            bench.group_memory(self.target)

    def test_sensor_units_and_missing_values(self):
        for path, data in {
            "class/thermal/thermal_zone0/temp": "28500",
            "class/thermal/thermal_zone1/temp": "41250",
            "class/drm/card0/device/mem_info_vram_used": "3145728",
            "devices/system/cpu/cpu0/thermal_throttle/core_throttle_count": "7",
            "pressure/cpu": "some avg10=0.33 total=412\nfull avg10=0.0 total=5",
            "pressure/memory": "some avg10=0.2",
        }.items():
            item = self.root / path
            item.parent.mkdir(parents=True, exist_ok=True)
            item.write_text(data)
        readings = bench.sensors()
        self.assertEqual(readings["thermal_zone_max_c"], 41.25)
        self.assertEqual(readings["gpu_max_used_vram_mib"], 3)
        self.assertEqual(readings["core_throttle_max_count"], 7)
        self.assertEqual(readings["cpu_pressure_some_us"], 412)
        self.assertIsNone(readings["memory_pressure_some_us"])
        self.assertIsNone(readings["io_pressure_some_us"])

    def test_report_and_overhead(self):
        def advance(seconds):
            if seconds:
                (self.root / "stat").write_text("cpu 25 0 0 175 0 0 0 0")

        with patch.object(bench.time, "sleep", side_effect=advance) as sleep, \
                patch.object(bench.time, "monotonic", side_effect=[0, 0.1, 1, 1.1]), \
                patch.object(bench.time, "process_time", side_effect=[0, 0.011]):
            bench.main()
        self.assertEqual(sleep.call_args.args, (0.9,))
        report = self.report()
        self.assertEqual(report["status"], "passed")
        self.assertEqual(len(report["samples"]), 1)
        self.assertEqual(report["summary"]["cpu_busy_pct"]["median"], 25)
        self.assertAlmostEqual(report["overhead"]["one_core_pct"], 1)
        self.assertIsNone(report["controls"]["build"])

    @patch("bench.time.sleep")
    def test_failed_read_keeps_diagnostics(self, _sleep):
        with self.assertRaisesRegex(ValueError, "did not advance"):
            bench.main()
        report = self.report()
        self.assertEqual(report["status"], "failed")
        self.assertIn("did not advance", report["error"])
        self.assertEqual(report["samples"], [])

    def test_bad_parameters_and_control_fields(self):
        for key, value in (("BENCH_PID", "-1"), ("BENCH_SAMPLES", "0"), ("BENCH_SETTLE", "-1")):
            with patch.dict(bench.os.environ, {key: value}), self.assertRaises(ValueError):
                bench.main()
        controls = self.root / "control.toml"
        controls.write_text('system = "minimal Arch"')
        self.assertEqual(bench.controls(controls)["system"], "minimal Arch")
        controls.write_text('unrecognized = "field"')
        with self.assertRaises(ValueError):
            bench.controls(controls)

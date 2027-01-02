# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Read-only Linux resource sampler for SoftwareOS and minimal Arch controls."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import resource
import statistics
import sys
import tempfile
import time
import tomllib

ROOT = Path(__file__).resolve().parents[1]
PROC = Path("/proc")
SYS = Path("/sys")
CONTROLS = ("system", "mode", "build", "snapshot", "workload", "gpu", "driver", "firmware",
            "display", "power", "ambient", "labwc", "fixture_sha256")
COUNTERS = ("target_read_bytes", "target_write_bytes", "target_main_wakeups",
            "cpu_pressure_some_us", "memory_pressure_some_us", "io_pressure_some_us")
CPU_FIELDS = "user nice system idle iowait irq softirq steal".split()


def memory(text):
    fields = {}
    for line in text.splitlines():
        key, _, value = line.partition(":")
        if key in {"MemTotal", "MemAvailable", "SwapTotal", "SwapFree"}:
            number, unit = value.split()
            if unit != "kB" or int(number) < 0:
                raise ValueError(f"invalid memory reading for {key}")
            fields[key] = int(number)
    used = fields["MemTotal"] - fields["MemAvailable"]
    swap = fields["SwapTotal"] - fields["SwapFree"]
    if min(used, swap) < 0 or fields["MemTotal"] == 0:
        raise ValueError("inconsistent memory counters")
    return {"total_mib": fields["MemTotal"] / 1024,
            "unavailable_mib": used / 1024, "swap_used_mib": swap / 1024}


def ticks(text):
    # Guest ticks are already counted in user and nice.
    name, *values = text.splitlines()[0].split()
    if name != "cpu" or len(values) < 8:
        raise ValueError("missing aggregate CPU counters")
    return [int(n) for n in values[:8]]


def cpu_delta(before, after):
    delta = [b - a for a, b in zip(before, after, strict=True)]
    total = sum(delta)
    if len(delta) != 8 or min(delta) < 0 or not total:
        raise ValueError("CPU counters regressed or did not advance")
    busy = total - delta[3] - delta[4]
    return {"cpu_busy_pct": 100 * busy / total, "iowait_pct": 100 * delta[4] / total}


def counter_deltas(before, after):
    changes = {}
    for key in COUNTERS:
        first, last = before[key], after[key]
        valid = first is not None and last is not None and last >= first
        changes["delta_" + key] = last - first if valid else None
    return changes


def summarize(values):
    valid = [v for v in values if v is not None]
    if not valid:
        return {"count": 0}
    return {"count": len(valid), "mean": statistics.fmean(valid),
            "median": statistics.median(valid), "min": min(valid), "max": max(valid)}


def optional(read):
    try:
        return read()
    except (OSError, ValueError, IndexError, KeyError, StopIteration):
        return None


def field(path, key):
    return int(next(line.split(":", 1)[1].split()[0] for line in path.read_text().splitlines()
                    if line.partition(":")[0].strip() == key))


def group_memory(target):
    group = next(s[4:] for s in (target / "cgroup").read_text().splitlines()
                 if s.startswith("0::/"))
    path = Path(group)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError("cgroup outside visible hierarchy")
    return int((SYS / "fs/cgroup" / path / "memory.current").read_text()) / 2**20


def sensors():
    def maximum(pattern, scale):
        readings = [optional(lambda: int(p.read_text())) for p in SYS.glob(pattern)]
        return max(x for x in readings if x is not None) / scale

    result = {
        "thermal_zone_max_c": optional(lambda: maximum("class/thermal/thermal_zone*/temp", 1000)),
        "gpu_max_used_vram_mib": optional(lambda: maximum(
            "class/drm/card[0-9]*/device/mem_info_vram_used", 2**20)),
        "core_throttle_max_count": optional(lambda: maximum(
            "devices/system/cpu/cpu*/thermal_throttle/core_throttle_count", 1)),
    }
    for name in ("cpu", "memory", "io"):
        def pressure():
            line = next(s for s in (PROC / "pressure" / name).read_text().splitlines()
                        if s.startswith("some "))
            return int(dict(pair.split("=") for pair in line.split()[1:])["total"])
        result[f"{name}_pressure_some_us"] = optional(pressure)
    return result


def identity(target):
    # Field 22 is starttime. The parenthesized comm field can itself contain spaces and ')'.
    return int((target / "stat").read_text().rsplit(")", 1)[1].split()[19])


def snapshot(target, start_id):
    counters = ticks((PROC / "stat").read_text())
    metrics = memory((PROC / "meminfo").read_text())
    metrics.update(sensors())
    metrics.update({
        "target_pss_mib": optional(lambda: field(target / "smaps_rollup", "Pss") / 1024),
        "cgroup_memory_mib": optional(lambda: group_memory(target)),
        "target_read_bytes": optional(lambda: field(target / "io", "read_bytes")),
        "target_write_bytes": optional(lambda: field(target / "io", "write_bytes")),
        "target_main_wakeups": optional(lambda: field(target / "sched", "se.statistics.nr_wakeups")),
    })
    if identity(target) != start_id:
        raise ValueError("target process changed during sampling")
    return counters, metrics


def measure(report, target, settle, count):
    start_id = identity(target)
    time.sleep(settle)
    start = time.monotonic()
    cost = time.process_time()
    previous, metrics = snapshot(target, start_id)
    report["baseline"] = {"cpu_ticks": previous, "metrics": metrics}
    samples = report["samples"]
    for index in range(1, count + 1):
        time.sleep(max(0, start + index - time.monotonic()))
        elapsed = time.monotonic() - start
        current, metrics = snapshot(target, start_id)
        prior = samples[-1]["metrics"] if samples else report["baseline"]["metrics"]
        metrics.update(counter_deltas(prior, metrics))
        metrics.update(cpu_delta(previous, current))
        samples.append({"elapsed_s": elapsed, "cpu_ticks": current, "metrics": metrics})
        previous = current
    duration = time.monotonic() - start
    cpu = time.process_time() - cost
    report["overhead"] = {"elapsed_s": duration, "sampler_cpu_s": cpu,
                          "one_core_pct": 100 * cpu / duration,
                          "peak_rss_mib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024}
    report["summary"] = {k: summarize(row["metrics"][k] for row in samples) for k in metrics}


def controls(path):
    data = tomllib.loads(Path(path).read_text()) if path else {}
    if set(data) - set(CONTROLS) or any(not isinstance(v, str) or not v.strip() for v in data.values()):
        raise ValueError("expected named, nonempty control strings from the benchmark guide")
    return {name: data.get(name) for name in CONTROLS}


def main():
    settle = int(os.getenv("BENCH_SETTLE", "60"))
    count = int(os.getenv("BENCH_SAMPLES", "120"))
    pid = int(os.getenv("BENCH_PID", str(os.getpid())))
    if not (0 <= settle <= 3600 and 1 <= count <= 3600 and pid > 0):
        raise ValueError("invalid settle time, sample count or PID")
    report = {
        "schema": 1, "status": "failed", "started_utc": datetime.now(timezone.utc).isoformat(),
        "controls": controls(os.getenv("BENCH_CONTROLS")),
        "kernel": platform.release(), "architecture": platform.machine(),
        "cpu_model": optional(lambda: next(s.partition(":")[2].strip()
                              for s in (PROC / "cpuinfo").read_text().splitlines()
                              if s.startswith("model name"))),
        "os": platform.freedesktop_os_release().get("PRETTY_NAME"),
        "target_pid": pid, "sampler_pid": os.getpid(), "settle_s": settle,
        "command": [Path(sys.executable).name, Path(sys.argv[0]).name],
        "sample_count": count, "interval_s": 1, "cpu_fields": CPU_FIELDS, "samples": [],
    }
    base = ROOT / "out/q01"
    base.mkdir(parents=True, exist_ok=True)
    output = Path(tempfile.mkdtemp(prefix="run-", dir=base)) / "report.json"
    print(f"Benchmark report {output}", flush=True)
    try:
        measure(report, PROC / str(pid), settle, count)
        report["status"] = "passed"
    except (OSError, ValueError, KeyError, IndexError, KeyboardInterrupt) as error:
        report["error"] = str(error) or type(error).__name__
        raise
    finally:
        output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(f"{count} samples, sampler CPU {report['overhead']['one_core_pct']:.3f}% of one core")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, IndexError, KeyboardInterrupt) as error:
        sys.exit(f"Benchmark failed: {error or type(error).__name__}")

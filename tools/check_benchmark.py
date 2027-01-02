# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check Q01 schema 1 benchmark reports without changing them.

The checker recalculates CPU percentages from raw ticks, counter deltas and summary
statistics from the raw samples. It rejects failed, incomplete and inconsistent runs.
Controls and workload text are checked for format only, so any application works.
"""

import argparse
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import sys

CONTROLS = ("system", "mode", "build", "snapshot", "workload", "gpu", "driver", "firmware",
            "display", "power", "ambient", "labwc", "fixture_sha256")
CPU_FIELDS = ("user", "nice", "system", "idle", "iowait", "irq", "softirq", "steal")
COUNTERS = ("target_read_bytes", "target_write_bytes", "target_main_wakeups",
            "cpu_pressure_some_us", "memory_pressure_some_us", "io_pressure_some_us")
MEMORY = ("total_mib", "unavailable_mib", "swap_used_mib")
GAUGES = ("thermal_zone_max_c", "gpu_max_used_vram_mib", "core_throttle_max_count",
          "target_pss_mib", "cgroup_memory_mib")
DELTAS = tuple("delta_" + key for key in COUNTERS)
PERCENTAGES = ("cpu_busy_pct", "iowait_pct")
SNAPSHOT = MEMORY + GAUGES + COUNTERS
METRICS = SNAPSHOT + DELTAS + PERCENTAGES
TOP = {"schema", "status", "started_utc", "controls", "kernel", "architecture", "cpu_model",
       "os", "target_pid", "sampler_pid", "settle_s", "command", "sample_count", "interval_s",
       "cpu_fields", "samples", "baseline", "overhead", "summary"}
OVERHEAD = {"elapsed_s", "sampler_cpu_s", "one_core_pct", "peak_rss_mib"}
STATISTICS = {"count", "mean", "median", "min", "max"}

# The protocol in the benchmark guide settles for 60 seconds and samples 120 one-second intervals.
PROTOCOL_SETTLE_S, PROTOCOL_SAMPLES, PROTOCOL_INTERVAL_S = 60, 120, 1
DEFAULT_LATENESS_S = 0.1
# time.sleep never returns early, so a sample can precede its deadline only by rounding.
EARLY_TOLERANCE_S = 1e-3
COUNTER_LIMIT = 2**64
PID_LIMIT = 2**22
MAX_BYTES = 64 * 2**20
SHOWN_ERRORS = 25


@dataclass
class Result:
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    facts: list = field(default_factory=list)

    @property
    def valid(self):
        return not self.errors

    def error(self, path, message):
        self.errors.append(f"{path}: {message}")

    def warn(self, message):
        self.warnings.append(message)


def quote(value, limit=120):
    """Show untrusted report text with control characters escaped."""
    text = json.dumps(value, ensure_ascii=True)
    return text if len(text) <= limit else text[:limit] + "..."


def is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def is_number(value):
    # The bound keeps sums of up to 3600 readings finite. Real readings are far smaller.
    numeric = is_int(value) or isinstance(value, float) and math.isfinite(value)
    return numeric and abs(value) < COUNTER_LIMIT


def close(found, expected):
    return math.isclose(found, expected, rel_tol=1e-9, abs_tol=1e-9)


def fields(out, path, value, expected):
    """Require a JSON object with exactly the expected keys."""
    if not isinstance(value, dict):
        out.error(path, "expected an object")
        return False
    for key in sorted(expected - value.keys()):
        out.error(f"{path}.{key}", "missing field")
    for key in sorted(value.keys() - expected):
        out.error(f"{path}.{quote(key)}", "unexpected field")
    return True


def integer(out, path, value, low, high):
    if not is_int(value) or not low <= value <= high:
        out.error(path, f"expected an integer from {low} to {high}, found {quote(value)}")
        return None
    return value


def ticks(out, path, value):
    if not isinstance(value, list) or len(value) != len(CPU_FIELDS):
        out.error(path, f"expected {len(CPU_FIELDS)} CPU tick counters")
        return None
    valid = all(is_int(n) and 0 <= n < COUNTER_LIMIT for n in value)
    if not valid:
        out.error(path, "expected nonnegative 64-bit integer ticks")
    return value if valid else None


def metric(out, path, name, value):
    """Return True when one metric value is well formed for its kind."""
    if name in MEMORY or name in PERCENTAGES:
        problem = None if is_number(value) else "mandatory reading must be a finite number"
        if problem is None and name == "total_mib" and value <= 0:
            problem = "total memory must be positive"
        elif problem is None and value < 0:
            problem = "must not be negative"
        elif problem is None and name in PERCENTAGES and value > 100:
            problem = "percentage exceeds 100"
    elif value is None:
        problem = None
    elif name in COUNTERS or name in DELTAS:
        valid = is_int(value) and 0 <= value < COUNTER_LIMIT
        problem = None if valid else "counter must be null or a nonnegative 64-bit integer"
    elif not is_number(value):
        problem = "must be null or a finite number"
    elif name != "thermal_zone_max_c" and value < 0:
        problem = "must not be negative"
    else:
        problem = None
    if problem:
        out.error(path, f"{problem}, found {quote(value)}")
    return problem is None


def metrics(out, path, value, names):
    """Return the well-formed readings of one snapshot, or None if it is not an object."""
    if not fields(out, path, value, set(names)):
        return None
    readings = {name: value[name] for name in names
                if name in value and metric(out, f"{path}.{name}", name, value[name])}
    total, used = readings.get("total_mib"), readings.get("unavailable_mib")
    if total is not None and used is not None and used > total:
        out.error(f"{path}.unavailable_mib", f"{used} MiB exceeds total memory {total} MiB")
    return readings


def cpu(out, path, before, after, readings):
    delta = [b - a for a, b in zip(before, after)]
    regressed = [name for name, change in zip(CPU_FIELDS, delta) if change < 0]
    if regressed:
        out.error(f"{path}.cpu_ticks", f"{', '.join(regressed)} regressed")
        return
    total = sum(delta)
    if not total:
        out.error(f"{path}.cpu_ticks", "CPU counters did not advance")
        return
    expected = {"cpu_busy_pct": 100 * (total - delta[3] - delta[4]) / total,
                "iowait_pct": 100 * delta[4] / total}
    for key, value in expected.items():
        if key in readings and not close(readings[key], value):
            out.error(f"{path}.metrics.{key}",
                      f"{readings[key]!r} differs from {value!r} recalculated from raw ticks")


def deltas(out, path, before, after, regressions):
    for key in COUNTERS:
        name = "delta_" + key
        if not {key, name} <= after.keys() or key not in before:
            continue
        first, last, change = before[key], after[key], after[name]
        if first is None or last is None:
            if change is not None:
                out.error(f"{path}.metrics.{name}", "has a value although a reading is missing")
        elif last < first:
            regressions[key] = regressions.get(key, 0) + 1
            if change is not None:
                out.error(f"{path}.metrics.{name}",
                          f"must be null because {key} regressed from {first} to {last}")
        elif change != last - first:
            out.error(f"{path}.metrics.{name}", f"{change!r} differs from {last - first}")


def statistics(out, path, entry, values):
    if not values:
        if not isinstance(entry, dict) or entry.keys() != {"count"} or not is_int(
                entry["count"]) or entry["count"] != 0:
            out.error(path, 'expected {"count": 0} without observed values, found '
                      + quote(entry))
        return
    if not fields(out, path, entry, STATISTICS):
        return
    ordered, n = sorted(values), len(values)
    median = ordered[n // 2] if n % 2 else (ordered[n // 2 - 1] + ordered[n // 2]) / 2
    if not is_int(entry.get("count")) or entry.get("count") != n:
        out.error(f"{path}.count", f"{quote(entry.get('count'))} but {n} observed values")
    for key, expected in (("mean", math.fsum(values) / n), ("median", median),
                          ("min", ordered[0]), ("max", ordered[-1])):
        found = entry.get(key)
        if key in entry and not (is_number(found) and close(found, expected)):
            out.error(f"{path}.{key}", f"{quote(found)} differs from {expected!r} recalculated "
                      "from samples")


def collapse(errors):
    """Merge an error repeated in several samples into one line."""
    groups = {}
    for text in errors:
        groups.setdefault(re.sub(r"^samples\[\d+\]", "samples[*]", text), []).append(text)
    return [items[0] if len(items) == 1 else f"{items[0]} (also in {len(items) - 1} more samples)"
            for items in groups.values()]


def header(out, data, protocol, required):
    # Absent fields were already reported, so each check covers only fields present.
    if "schema" in data and (not is_int(data["schema"]) or data["schema"] != 1):
        out.error("schema", f"expected 1, found {quote(data['schema'])}")
    if "started_utc" in data:
        started = data["started_utc"]
        try:
            when = datetime.fromisoformat(started) if isinstance(started, str) else None
        except ValueError:
            when = None
        if when is None:
            out.error("started_utc", f"expected an ISO 8601 time, found {quote(started)}")
        elif when.utcoffset() != timedelta(0):
            out.error("started_utc", f"expected a UTC offset of zero, found {quote(started)}")

    controls = data.get("controls")
    if "controls" in data and fields(out, "controls", controls, set(CONTROLS)):
        missing = []
        for name in CONTROLS:
            value = controls.get(name)
            if value is None:
                missing.append(name)
            elif not isinstance(value, str) or not value.strip():
                out.error(f"controls.{name}",
                          f"expected null or nonempty text, found {quote(value)}")
        for name in required:
            if name in missing:
                out.error(f"controls.{name}", "required control was not recorded")
        if missing:
            out.warn("controls not recorded: " + ", ".join(missing))
        digest = controls.get("fixture_sha256")
        if isinstance(digest, str) and not re.fullmatch(r"[0-9a-fA-F]{64}", digest.strip()):
            out.warn("controls.fixture_sha256 is not a 64-digit hexadecimal SHA-256")

    for name in ("kernel", "architecture"):
        if name in data and (not isinstance(data[name], str) or not data[name].strip()):
            out.error(name, f"expected nonempty text, found {quote(data[name])}")
    for name in ("cpu_model", "os"):
        if name in data and data[name] is None:
            out.warn(f"{name} not recorded")
        elif name in data and (not isinstance(data[name], str) or not data[name].strip()):
            out.error(name, f"expected null or nonempty text, found {quote(data[name])}")
    command = data.get("command")
    if "command" in data and (not isinstance(command, list) or not command or not all(
            isinstance(part, str) and part for part in command)):
        out.error("command", f"expected a nonempty list of arguments, found {quote(command)}")
    if "cpu_fields" in data and data["cpu_fields"] != list(CPU_FIELDS):
        out.error("cpu_fields", f"expected {list(CPU_FIELDS)}, found {quote(data['cpu_fields'])}")

    def number(name, low, high):
        return integer(out, name, data[name], low, high) if name in data else None

    target, sampler = number("target_pid", 1, PID_LIMIT), number("sampler_pid", 1, PID_LIMIT)
    if target is not None and target == sampler:
        out.warn("process metrics describe the sampler itself because target_pid equals "
                 "sampler_pid")
    settle, count = number("settle_s", 0, 3600), number("sample_count", 1, 3600)
    interval = data.get("interval_s")
    if "interval_s" in data and (not is_number(interval) or not 0 < interval <= 3600):
        out.error("interval_s", f"expected a positive number of seconds, found {quote(interval)}")
    if not is_number(interval) or not 0 < interval <= 3600:
        interval = None
    if None not in (settle, count, interval) and (
            settle < PROTOCOL_SETTLE_S or count < PROTOCOL_SAMPLES
            or interval != PROTOCOL_INTERVAL_S):
        message = (f"settle {settle} s, {count} samples at {interval} s is not the protocol "
                   f"run of {PROTOCOL_SETTLE_S} s settle and {PROTOCOL_SAMPLES} samples at "
                   f"{PROTOCOL_INTERVAL_S} s")
        if protocol:
            out.error("settings", message)
        else:
            out.warn(message)
    return count, interval


def validate(data, protocol=False, max_lateness=DEFAULT_LATENESS_S, require_controls=(),
             require_metrics=()):
    """Return the errors, warnings and facts for one decoded report."""
    if not is_number(max_lateness) or max_lateness < 0:
        raise ValueError("max_lateness must be a nonnegative number of seconds")
    unknown = set(require_controls) - set(CONTROLS) | set(require_metrics) - set(METRICS)
    if unknown:
        raise ValueError(f"unknown required names: {', '.join(sorted(unknown))}")
    out = Result()
    if not isinstance(data, dict):
        out.error("report", "expected a JSON object")
        return out
    status = data.get("status")
    if status == "failed":
        kept = len(data["samples"]) if isinstance(data.get("samples"), list) else 0
        out.error("status", f"run failed after {kept} of {quote(data.get('sample_count'))} "
                  f"samples: {quote(data.get('error', 'no error recorded'))}")
        return out
    if "status" in data and status != "passed":
        out.error("status", f'expected "passed", found {quote(status)}')
    if "error" in data:
        out.error("error", f"a passed run must not record an error, found {quote(data['error'])}")
    fields(out, "report", data, TOP | ({"error"} if "error" in data else set()))
    count, interval = header(out, data, protocol, require_controls)

    previous_ticks = previous = None
    baseline = data.get("baseline")
    if "baseline" in data and fields(out, "baseline", baseline, {"cpu_ticks", "metrics"}):
        previous_ticks = ticks(out, "baseline.cpu_ticks", baseline.get("cpu_ticks"))
        previous = metrics(out, "baseline.metrics", baseline.get("metrics"), SNAPSHOT)

    samples = data.get("samples", [])
    if not isinstance(samples, list):
        out.error("samples", "expected a list")
        samples = []
    elif not samples and "samples" in data:
        out.error("samples", "no samples recorded")
    elif count is not None and len(samples) < count:
        out.error("samples", f"incomplete run with {len(samples)} of {count} samples")
    elif count is not None and len(samples) > count:
        out.error("samples", f"{len(samples)} samples recorded but sample_count is {count}")

    rows, regressions, last_elapsed, latest = [], {}, 0, None
    for index, sample in enumerate(samples):
        path = f"samples[{index}]"
        if not fields(out, path, sample, {"elapsed_s", "cpu_ticks", "metrics"}):
            rows.append(None)
            previous_ticks = previous = last_elapsed = None
            continue
        elapsed = sample.get("elapsed_s")
        if not is_number(elapsed) or elapsed <= 0:
            out.error(f"{path}.elapsed_s", f"expected positive seconds, found {quote(elapsed)}")
            elapsed = None
        else:
            if last_elapsed is not None and elapsed <= last_elapsed:
                out.error(f"{path}.elapsed_s", f"{elapsed} s is not after {last_elapsed} s")
            if interval is not None:
                deadline = (index + 1) * interval
                late = elapsed - deadline
                latest = late if latest is None else max(latest, late)
                if late < -EARLY_TOLERANCE_S:
                    out.error(f"{path}.elapsed_s",
                              f"{elapsed} s precedes the {deadline} s sampling deadline")
                elif late > max_lateness:
                    out.error(f"{path}.elapsed_s", f"{late:.3f} s after the {deadline} s "
                              f"deadline exceeds {max_lateness} s")
        current_ticks = ticks(out, f"{path}.cpu_ticks", sample.get("cpu_ticks"))
        current = metrics(out, f"{path}.metrics", sample.get("metrics"), METRICS)
        if current is not None and previous_ticks is not None and current_ticks is not None:
            cpu(out, path, previous_ticks, current_ticks, current)
        if current is not None and previous is not None:
            deltas(out, path, previous, current, regressions)
        rows.append(current)
        previous_ticks, previous, last_elapsed = current_ticks, current, elapsed

    for key, times in sorted(regressions.items()):
        out.warn(f"{key} regressed in {times} of {len(samples)} intervals and those deltas "
                 "are null")
    complete = [row for row in rows if row is not None]
    unavailable = []
    for name in METRICS:
        values = [row[name] for row in complete if name in row]
        absent = values.count(None)
        if values and absent == len(values):
            unavailable.append(name)
        elif absent and name in SNAPSHOT:
            out.warn(f"{name} missing in {absent} of {len(values)} samples")
        if name in require_metrics and absent:
            out.error(f"samples.metrics.{name}",
                      f"required metric missing in {absent} of {len(values)} samples")
    totals = sorted({row["total_mib"] for row in complete if "total_mib" in row})
    if len(totals) > 1:
        out.warn(f"total memory changed between {totals[0]} and {totals[-1]} MiB")

    summary = data.get("summary")
    if "summary" in data and fields(out, "summary", summary, set(METRICS)):
        for name in METRICS:
            # Skip recalculation when a malformed reading already failed the report.
            if name in summary and len(complete) == len(rows) and all(
                    name in row for row in complete):
                statistics(out, f"summary.{name}", summary[name],
                           [row[name] for row in complete if row[name] is not None])

    overhead = data.get("overhead")
    if "overhead" in data and fields(out, "overhead", overhead, OVERHEAD):
        numbers = {key: overhead[key] for key in OVERHEAD
                   if key in overhead and is_number(overhead[key]) and overhead[key] >= 0}
        for key in sorted(OVERHEAD & overhead.keys() - numbers.keys()):
            out.error(f"overhead.{key}", f"expected nonnegative seconds or units, found "
                      f"{quote(overhead[key])}")
        duration = numbers.get("elapsed_s")
        if duration is not None and duration <= 0:
            out.error("overhead.elapsed_s", "collection time must be positive")
            duration = None
        if duration is not None and last_elapsed is not None and duration < last_elapsed:
            out.error("overhead.elapsed_s", f"{duration} s ends before the last sample at "
                      f"{last_elapsed} s")
        if duration is not None and {"sampler_cpu_s", "one_core_pct"} <= numbers.keys():
            expected = 100 * numbers["sampler_cpu_s"] / duration
            if not close(numbers["one_core_pct"], expected):
                out.error("overhead.one_core_pct",
                          f"{numbers['one_core_pct']!r} differs from {expected!r}")
        if {"one_core_pct", "peak_rss_mib"} <= numbers.keys():
            out.facts.append(f"sampler {numbers['one_core_pct']:.3f}% of one core, peak RSS "
                             f"{numbers['peak_rss_mib']:.2f} MiB")

    settle = data.get("settle_s")
    timing = f"settle {settle} s" if is_int(settle) else "settle unknown"
    if latest is not None:
        timing += f", latest sample {latest * 1000:.2f} ms after its deadline"
    out.facts.insert(0, f"{len(samples)} of {count if count is not None else '?'} samples, "
                     + timing)
    if unavailable:
        out.facts.append("unavailable: " + ", ".join(unavailable))
    out.errors = collapse(out.errors)
    return out


def load(path):
    """Read one regular file without following FIFOs or devices into a blocking read."""
    flags = os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOCTTY", 0) | getattr(os, "O_CLOEXEC", 0)
    descriptor = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValueError("not a regular file")
        handle = os.fdopen(descriptor, "rb")
    except BaseException:
        os.close(descriptor)
        raise
    with handle:
        raw = handle.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError(f"larger than {MAX_BYTES} bytes")
    return raw


def decode(raw):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate key {quote(key)}")
            result[key] = value
        return result

    def constant(name):
        raise ValueError(f"non-finite number {name}")

    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=constant)


def check_file(path, **options):
    """Return the result and SHA-256 of one report file. The file is only read."""
    out = Result()
    try:
        raw = load(path)
    except (OSError, ValueError) as error:
        out.error("file", f"cannot read: {getattr(error, 'strerror', None) or error}")
        return out, None
    digest = hashlib.sha256(raw).hexdigest()
    try:
        data = decode(raw)
    except (ValueError, RecursionError) as error:
        out.error("file", f"invalid JSON: {error}")
        return out, digest
    return validate(data, **options), digest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("reports", nargs="+", type=Path, metavar="REPORT",
                        help="report.json written by tools/bench.py")
    parser.add_argument("--protocol", action="store_true",
                        help="reject runs shorter than the protocol of the benchmark guide")
    parser.add_argument("--max-lateness", type=float, default=DEFAULT_LATENESS_S,
                        metavar="SECONDS", help="largest accepted delay after each sampling "
                        f"deadline (default {DEFAULT_LATENESS_S})")
    parser.add_argument("--require-control", action="append", default=[], choices=CONTROLS,
                        metavar="NAME", help="reject a report that leaves this control null")
    parser.add_argument("--require-metric", action="append", default=[], choices=METRICS,
                        metavar="NAME", help="reject a report missing this metric in any sample")
    args = parser.parse_args(argv)
    if not math.isfinite(args.max_lateness) or args.max_lateness < 0:
        parser.error("--max-lateness must be a nonnegative number of seconds")
    invalid = 0
    for path in args.reports:
        result, digest = check_file(path, protocol=args.protocol, max_lateness=args.max_lateness,
                                    require_controls=args.require_control,
                                    require_metrics=args.require_metric)
        invalid += not result.valid
        print(("PASS " if result.valid else "FAIL ") + quote(str(path), 400))
        lines = ([f"sha256 {digest}"] if digest else []) + result.facts
        lines += ["warning: " + text for text in result.warnings]
        lines += ["error: " + text for text in result.errors[:SHOWN_ERRORS]]
        if len(result.errors) > SHOWN_ERRORS:
            lines.append(f"error: {len(result.errors) - SHOWN_ERRORS} more errors not shown")
        for line in lines:
            print("  " + line)
    if len(args.reports) > 1:
        print(f"{len(args.reports) - invalid} of {len(args.reports)} reports valid")
    return 1 if invalid else 0


if __name__ == "__main__":
    sys.exit(main())

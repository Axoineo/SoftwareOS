# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check that two groups of Q01 reports form a matched pair, then compare their means.

Every report must first pass tools/check_benchmark.py. The groups must then share sampler
settings, sampling target, hardware, conditions and workload, as the benchmark guide requires.
Software may differ between the groups but not within one. Report means are compared
without pass or fail thresholds. Reports are only read. A comparable pair is still not a
performance result: guest reports support functional review only.
"""

import argparse
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_benchmark as check  # noqa: E402

GROUPS = ("baseline", "candidate")
SETTINGS = ("settle_s", "sample_count", "interval_s")
SAMPLER = ("command", "cpu_fields")
HARDWARE = ("architecture", "cpu_model")
# The controls fall into four sets. The benchmark guide asks for the same machine, conditions and
# workload on both systems and for live and installed runs to stay apart.
CONDITIONS = ("gpu", "firmware", "display", "power", "labwc")
WORKLOAD = ("workload", "fixture_sha256")
SOFTWARE = ("system", "mode", "build", "snapshot", "driver")
AMBIENT = ("ambient",)
PLATFORM_SOFTWARE = ("kernel", "os")
# Cumulative counters depend on uptime, so only their per-interval deltas are compared.
CUMULATIVE = check.COUNTERS + ("core_throttle_max_count",)
OVERHEAD = {"sampler_one_core_pct": "one_core_pct", "sampler_peak_rss_mib": "peak_rss_mib"}
COMPARED = tuple(name for name in check.METRICS if name not in CUMULATIVE) + tuple(OVERHEAD)
# The benchmark guide runs five cold boots per configuration and investigates repeatable
# regressions over 5%. Total memory may differ slightly between kernels on one machine.
TRIALS = 5
INVESTIGATE = 0.05
MEMORY_TOLERANCE = 0.02
EXIT = {"COMPARABLE": 0, "UNCONFIRMED": 1, "INCOMPARABLE": 1, "INVALID": 1}

REASONS = {
    "report-invalid": ("invalid", "The report fails tools/check_benchmark.py."),
    "duplicate-report": ("invalid", "The same report or run appears more than once."),
    "settings-differ": ("mismatch", "Settling time, sample count or interval differ."),
    "sampler-differs": ("mismatch", "The sampler command or CPU fields differ."),
    "target-differs": ("mismatch", "Some reports sample the sampler itself and others "
                       "another process."),
    "hardware-differs": ("mismatch", "Architecture, CPU model or total memory differ."),
    "conditions-differ": ("mismatch", "GPU, firmware, display, power or labwc controls "
                          "differ."),
    "workload-differs": ("mismatch", "The groups ran different workloads or fixtures."),
    "group-mixed": ("mismatch", "Software differs within one group."),
    "control-unrecorded": ("gap", "A control needed for matching was not recorded."),
    "platform-unrecorded": ("gap", "The CPU model or operating system was not recorded."),
    "too-few-trials": ("gap", "The protocol needs five trials per configuration."),
    "software-differs": ("note", "Software differs between the groups."),
    "no-software-difference": ("note", "The groups record the same software."),
    "ambient-differs": ("note", "Recorded ambient conditions differ."),
    "memory-total-differs": ("note", "Total memory differs by at most 2 percent."),
    "metric-unavailable": ("note", "A metric is missing from some reports and is not "
                           "compared."),
    "throttling-observed": ("note", "A core throttle count rose during a run."),
    "control-ignored": ("note", "A control was left out of matching on request."),
    "few-trials": ("note", "A group has fewer than five trials, so no difference is "
                   "marked for investigation."),
}
SHOWN_ERRORS = 3


def read(path, options):
    """Read, decode and validate one report from a single read. Never raises for the file."""
    out = check.Result()
    try:
        raw = check.load(path)
    except (OSError, ValueError) as error:
        out.error("file", f"cannot read: {getattr(error, 'strerror', None) or error}")
        return out, None, None
    digest = hashlib.sha256(raw).hexdigest()
    try:
        data = check.decode(raw)
    except (ValueError, RecursionError) as error:
        out.error("file", f"invalid JSON: {error}")
        return out, digest, None
    return check.validate(data, **options), digest, data


def labels(entries):
    """Name reports compactly, for example 'baseline 1, 2; candidate 3'."""
    parts = []
    for group in GROUPS:
        numbers = [str(entry["number"]) for entry in entries if entry["group"] == group]
        if numbers:
            parts.append(f"{group} {', '.join(numbers)}")
    return "; ".join(parts)


def spread(entries, value):
    """Return each distinct recorded value with the reports that carry it, in order."""
    seen = {}
    for entry in entries:
        found = value(entry)
        if found is not None:
            seen.setdefault(json.dumps(found, sort_keys=True), (found, []))[1].append(entry)
    return list(seen.values())


def describe(name, values):
    return f"{name}: " + "; ".join(f"{check.quote(found, 60)} in {labels(where)}"
                                   for found, where in values)


def control(name):
    return lambda entry: entry["data"]["controls"][name]


def field(name):
    return lambda entry: entry["data"][name]


def total_memory(entry):
    return entry["data"]["summary"]["total_mib"]["max"]


def matching(entries, ignored, protocol, reasons):
    """Append every reason that bears on whether the valid reports form a matched pair."""
    def add(code, detail):
        reasons.append((code, detail))

    def unrecorded(name, value, code):
        missing = [entry for entry in entries if value(entry) is None]
        if missing:
            add(code, f"{name} in {labels(missing)}")

    def agree(names, value, code):
        for name in names:
            values = spread(entries, value(name))
            if len(values) > 1:
                add(code, describe(name, values))

    for name in sorted(ignored):
        add("control-ignored", name)
    agree(SETTINGS, field, "settings-differ")
    agree(SAMPLER, field, "sampler-differs")
    itself = spread(entries, lambda entry: entry["data"]["target_pid"]
                    == entry["data"]["sampler_pid"])
    if len(itself) > 1:
        add("target-differs", "; ".join(
            ("the sampler itself" if found else "another process") + f" in {labels(where)}"
            for found, where in itself))
    agree(HARDWARE, field, "hardware-differs")
    unrecorded("cpu_model", field("cpu_model"), "platform-unrecorded")
    unrecorded("os", field("os"), "platform-unrecorded")
    totals = [total_memory(entry) for entry in entries]
    if max(totals) > (1 + MEMORY_TOLERANCE) * min(totals):
        add("hardware-differs", f"total memory from {min(totals):.1f} to {max(totals):.1f} MiB")
    elif max(totals) != min(totals):
        add("memory-total-differs", f"from {min(totals):.1f} to {max(totals):.1f} MiB")

    checked = [name for name in check.CONTROLS if name not in ignored]
    for name in checked:
        unrecorded(name, control(name), "control-unrecorded")
    agree([name for name in CONDITIONS if name in checked], control, "conditions-differ")
    agree([name for name in AMBIENT if name in checked], control, "ambient-differs")
    groups = {group: [entry for entry in entries if entry["group"] == group] for group in GROUPS}
    for name in (name for name in WORKLOAD if name in checked):
        # Trials may carry their own text, such as "cold boot 2 of 5", and the groups may hold
        # different numbers of trials. A value recorded in one group only is a difference
        # unless the other group has an unrecorded trial that could carry it.
        recorded = [{json.dumps(value) for value in map(control(name), groups[group])
                     if value is not None} for group in GROUPS]
        blank = [any(control(name)(entry) is None for entry in groups[group])
                 for group in GROUPS]
        if recorded[0] - recorded[1] and not blank[1] or recorded[1] - recorded[0] and not \
                blank[0]:
            add("workload-differs", describe(name, spread(entries, control(name))))

    software = [(name, control(name)) for name in SOFTWARE if name in checked]
    software += [(name, field(name)) for name in PLATFORM_SOFTWARE]
    changes = []
    for name, value in software:
        sides = [spread(groups[group], value) for group in GROUPS]
        for side in sides:
            if len(side) > 1:
                add("group-mixed", describe(name, side))
        if all(len(side) == 1 for side in sides) and sides[0][0][0] != sides[1][0][0]:
            changes.append(f"{name} {check.quote(sides[0][0][0], 60)} to "
                           f"{check.quote(sides[1][0][0], 60)}")
    if changes:
        add("software-differs", "; ".join(changes))
    elif not any(code == "group-mixed" for code, _ in reasons):
        add("no-software-difference", "among the recorded software fields")

    for entry in entries:
        before = entry["data"]["baseline"]["metrics"].get("core_throttle_max_count")
        peak = entry["data"]["summary"]["core_throttle_max_count"].get("max")
        if before is not None and peak is not None and peak > before:
            add("throttling-observed", f"from {before:g} to {peak:g} in {labels([entry])}")
    short = [group for group in GROUPS if len(groups[group]) < TRIALS]
    if short:
        add("too-few-trials" if protocol else "few-trials",
            "; ".join(f"{group} {len(groups[group])}" for group in short))


def reading(entry, name):
    """Return one report's mean for a compared metric, or None when it was not observed."""
    data = entry["data"]
    if name in OVERHEAD:
        return data["overhead"][OVERHEAD[name]]
    summary = data["summary"][name]
    return summary["mean"] if summary["count"] else None


def summarize(values):
    return {"trials": len(values), "mean": math.fsum(values) / len(values),
            "median": statistics.median(values), "min": min(values), "max": max(values)}


def compare_metrics(entries, reasons):
    """Return a row per compared metric from the report means of each group."""
    trials = {group: sum(entry["group"] == group for entry in entries) for group in GROUPS}
    rows = []
    for name in COMPARED:
        missing = [entry for entry in entries if reading(entry, name) is None]
        if missing:
            reasons.append(("metric-unavailable", f"{name} in {labels(missing)}"))
            rows.append({"name": name, "baseline": None, "candidate": None, "change": None,
                         "change_pct": None, "investigate": None})
            continue
        base, cand = (summarize([reading(entry, name) for entry in entries
                                 if entry["group"] == group]) for group in GROUPS)
        change = cand["mean"] - base["mean"]
        mark = None
        if min(trials.values()) >= TRIALS and name != "total_mib":
            margin = INVESTIGATE * abs(base["mean"])
            if cand["min"] > base["max"] and change > margin:
                mark = "higher"
            elif cand["max"] < base["min"] and -change > margin:
                mark = "lower"
        rows.append({"name": name, "baseline": base, "candidate": cand, "change": change,
                     "change_pct": 100 * change / abs(base["mean"]) if base["mean"] else None,
                     "investigate": mark})
    return rows


def verdict(reasons):
    kinds = {REASONS[code][0] for code, _ in reasons}
    for kind, name in (("invalid", "INVALID"), ("mismatch", "INCOMPARABLE"),
                       ("gap", "UNCONFIRMED")):
        if kind in kinds:
            return name
    return "COMPARABLE"


def compare(baseline, candidate, protocol=False, max_lateness=check.DEFAULT_LATENESS_S,
            require_controls=(), require_metrics=(), ignore_controls=()):
    """Compare two lists of report paths. Raises ValueError only for invalid options."""
    if not baseline or not candidate:
        raise ValueError("each group needs at least one report")
    unknown = set(ignore_controls) - set(check.CONTROLS)
    if unknown:
        raise ValueError(f"unknown controls: {', '.join(sorted(unknown))}")
    options = {"protocol": protocol, "max_lateness": max_lateness,
               "require_controls": tuple(require_controls),
               "require_metrics": tuple(require_metrics)}
    entries, reasons = [], []
    for group, paths in zip(GROUPS, (baseline, candidate)):
        for number, path in enumerate(paths, 1):
            result, digest, data = read(path, options)
            entry = {"group": group, "number": number, "path": str(path), "sha256": digest,
                     "valid": result.valid, "errors": result.errors[:SHOWN_ERRORS],
                     "data": data if result.valid else None}
            entries.append(entry)
            if not result.valid:
                reasons.append(("report-invalid", f"{labels([entry])}: "
                                f"{result.errors[0]}"))
    for key, name in ((lambda entry: entry["sha256"], "identical bytes"),
                      (lambda entry: entry["data"] and (entry["data"]["started_utc"],
                                                        entry["data"]["sampler_pid"]),
                       "the same start time and sampler process")):
        for _, where in spread(entries, lambda entry: key(entry) or None):
            if len(where) > 1:
                reasons.append(("duplicate-report", f"{name} in {labels(where)}"))
    result = {"verdict": None, "reports": entries, "reasons": reasons, "metrics": []}
    if not any(REASONS[code][0] == "invalid" for code, _ in reasons):
        matching(entries, set(ignore_controls), protocol, reasons)
        rows = compare_metrics(entries, reasons)
        if verdict(reasons) in ("COMPARABLE", "UNCONFIRMED"):
            result["metrics"] = rows
    result["verdict"] = verdict(reasons)
    return result


def number(value):
    return f"{value:.2f}" if value is not None else "-"


def render(result):
    """Return the text report. Untrusted report text is escaped by check_benchmark.quote."""
    lines = [f"Benchmark comparison: {result['verdict']}"]
    for entry in result["reports"]:
        state = "PASS" if entry["valid"] else "FAIL"
        digest = f" sha256 {entry['sha256'][:16]}" if entry["sha256"] else ""
        lines.append(f"{labels([entry])} {state} {check.quote(entry['path'], 400)}{digest}")
    if result["metrics"]:
        if result["verdict"] != "COMPARABLE":
            lines.append("Unconfirmed pair: the means below are for review only.")
        lines.append("Candidate minus baseline, from the mean of each report.")
        lines.append(f"{'Metric':<28}{'Baseline':>14}{'Candidate':>14}{'Change':>14}"
                     f"{'Percent':>10}  Investigate")
        for row in result["metrics"]:
            if row["baseline"] is None:
                lines.append(f"{row['name']:<28}{'unavailable':>14}")
                continue
            percent = f"{row['change_pct']:+.1f}%" if row["change_pct"] is not None else "-"
            lines.append(f"{row['name']:<28}{number(row['baseline']['mean']):>14}"
                         f"{number(row['candidate']['mean']):>14}{row['change']:>+14.2f}"
                         f"{percent:>10}  {row['investigate'] or ''}".rstrip())
    for code, detail in result["reasons"]:
        lines.append(f"{REASONS[code][0]} {code}: {detail}")
    return lines


def as_json(result):
    reports = [{key: entry[key] for key in ("group", "number", "path", "sha256", "valid",
                                            "errors")} for entry in result["reports"]]
    return {"verdict": result["verdict"], "reports": reports,
            "reasons": [{"code": code, "kind": REASONS[code][0], "detail": detail}
                        for code, detail in result["reasons"]],
            "metrics": result["metrics"]}


def main(argv=None, out=sys.stdout):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--baseline", action="append", required=True, type=Path,
                        metavar="REPORT", help="a report of the reference configuration, "
                        "such as minimal Arch or the live system; repeat for each trial")
    parser.add_argument("--candidate", action="append", required=True, type=Path,
                        metavar="REPORT", help="a report of the configuration under test; "
                        "repeat for each trial")
    parser.add_argument("--protocol", action="store_true",
                        help="require protocol runs and five trials per group")
    parser.add_argument("--max-lateness", type=float, default=check.DEFAULT_LATENESS_S,
                        metavar="SECONDS", help="passed to the report validator")
    parser.add_argument("--require-control", action="append", default=[],
                        choices=check.CONTROLS, metavar="NAME",
                        help="passed to the report validator")
    parser.add_argument("--require-metric", action="append", default=[],
                        choices=check.METRICS, metavar="NAME",
                        help="passed to the report validator")
    parser.add_argument("--ignore-control", action="append", default=[],
                        choices=check.CONTROLS, metavar="NAME",
                        help="leave this control out of matching, for example "
                        "fixture_sha256 for an idle workload")
    parser.add_argument("--json", action="store_true", help="print JSON")
    args = parser.parse_args(argv)
    if not math.isfinite(args.max_lateness) or args.max_lateness < 0:
        parser.error("--max-lateness must be a nonnegative number of seconds")
    result = compare(args.baseline, args.candidate, protocol=args.protocol,
                     max_lateness=args.max_lateness, require_controls=args.require_control,
                     require_metrics=args.require_metric, ignore_controls=args.ignore_control)
    if args.json:
        out.write(json.dumps(as_json(result), indent=2, allow_nan=False) + "\n")
    else:
        out.write("\n".join(render(result)) + "\n")
    return EXIT[result["verdict"]]


if __name__ == "__main__":
    sys.exit(main())

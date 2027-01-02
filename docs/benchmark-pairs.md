<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Comparison of two groups of benchmarks

[`tools/compare_benchmarks.py`](../tools/compare_benchmarks.py) reads two groups of reports from the [sampler](../BENCHMARKS.md) offline. It decides whether they form a matched pair, then compares their means. It sets no pass or fail threshold, and a comparable pair is not a performance result.

## Interface

```sh
# Licensed under GPL-3.0-or-later
python3 -I -B tools/compare_benchmarks.py \
  --baseline live-1/report.json --baseline live-2/report.json \
  --candidate installed-1/report.json --candidate installed-2/report.json
python3 -I -B tools/compare_benchmarks.py --protocol --json --ignore-control fixture_sha256 \
  --baseline arch-1/report.json --candidate softwareos-1/report.json
```

Repeat `--baseline` and `--candidate` once for each trial. The baseline is the reference configuration, such as minimal Arch or the live system. Changes are candidate minus baseline. `--protocol`, `--max-lateness`, `--require-control` and `--require-metric` go to the validator unchanged. `--protocol` also requires five trials in each group. `--ignore-control NAME` leaves one control out of matching, for example `fixture_sha256` for an idle workload. Every ignored control is listed in the output.

| Exit | Verdict | Meaning |
| --- | --- | --- |
| 0 | `COMPARABLE` | Every report is valid and every recorded field that must match does match. Each control is recorded or explicitly ignored. Notes may be present. |
| 1 | `UNCONFIRMED` | No recorded field disagrees, but a control, the CPU model, the operating system or protocol trials are missing. The means are printed under a heading that limits them to review. |
| 1 | `INCOMPARABLE` | Recorded settings, sampler, target, hardware, conditions or workload disagree, or software is mixed within one group. No means are printed. |
| 1 | `INVALID` | A report fails the validator, cannot be read, or appears twice. No matching or means are attempted. |
| 2 | — | Invalid options |

From Python, `compare(baseline, candidate, **options)` returns a result and raises `ValueError` only for invalid options. `render(result)` gives text lines and `as_json(result)` a JSON-ready dict. `EXIT[result["verdict"]]` gives the exit status.

## Matching rules

| Field | Rule | Reason when broken |
| --- | --- | --- |
| `settle_s`, `sample_count`, `interval_s` | Same in every report | `settings-differ` |
| `command`, `cpu_fields` | Same in every report | `sampler-differs` |
| `target_pid` against `sampler_pid` | Either every report samples the sampler itself or none does | `target-differs` |
| `architecture`, `cpu_model` | Same where recorded. A missing CPU model is a gap. | `hardware-differs`, `platform-unrecorded` |
| Total memory, the largest `total_mib` of each report | Within 2 % across all reports. Smaller differences are noted because kernels reserve different amounts on one machine. | `hardware-differs`, `memory-total-differs` |
| Controls `gpu`, `firmware`, `display`, `power`, `labwc` | Same where recorded | `conditions-differ` |
| Controls `workload`, `fixture_sha256` | The groups hold the same set of distinct values. Per-trial text such as "cold boot 2 of 5" and unequal trial counts are allowed. A value in one group only counts as a difference unless the other group has an unrecorded trial that could carry it. | `workload-differs` |
| Controls `system`, `mode`, `build`, `snapshot`, `driver`, and `kernel`, `os` | One value within each group. Differences between the groups are what the comparison is about, so they are listed as a note. This keeps live and installed runs apart, as BENCHMARKS.md requires. | `group-mixed`, `software-differs` |
| Control `ambient` | Differences are noted only, since room conditions vary | `ambient-differs` |
| Any control left null | A gap unless the control is ignored | `control-unrecorded` |

## Comparison

For each metric, the value of a report is its validated summary mean. For sampler overhead it is the report's `one_core_pct` and `peak_rss_mib`. Each group gets the number of trials, mean, median, minimum and maximum of those values. The change is the candidate mean minus the baseline mean, with a percentage when the baseline mean is not zero.

- Cumulative counters, meaning the six raw counters and `core_throttle_max_count`, depend on uptime and are not compared. Their per-interval `delta_` fields are compared. A throttle count that rises during a run is noted.
- A metric missing from any report is left out of the comparison rather than compared over different reports.
- BENCHMARKS.md asks to investigate repeatable regressions over 5 % against matched minimal Arch. A metric is marked `higher` or `lower` only when both groups have at least five trials, every candidate value lies beyond every baseline value, and the change exceeds 5 % of the baseline mean. The mark asks for investigation. It is not a pass or a fail, and it is never set for total memory.

## Reasons

| Code | Kind | Message |
| --- | --- | --- |
| `report-invalid` | invalid | The report fails tools/check_benchmark.py. |
| `duplicate-report` | invalid | The same report or run appears more than once. |
| `settings-differ` | mismatch | Settling time, sample count or interval differ. |
| `sampler-differs` | mismatch | The sampler command or CPU fields differ. |
| `target-differs` | mismatch | Some reports sample the sampler itself and others another process. |
| `hardware-differs` | mismatch | Architecture, CPU model or total memory differ. |
| `conditions-differ` | mismatch | GPU, firmware, display, power or labwc controls differ. |
| `workload-differs` | mismatch | The groups ran different workloads or fixtures. |
| `group-mixed` | mismatch | Software differs within one group. |
| `control-unrecorded` | gap | A control needed for matching was not recorded. |
| `platform-unrecorded` | gap | The CPU model or operating system was not recorded. |
| `too-few-trials` | gap | The protocol needs five trials per configuration. |
| `software-differs` | note | Software differs between the groups. |
| `no-software-difference` | note | The groups record the same software. |
| `ambient-differs` | note | Recorded ambient conditions differ. |
| `memory-total-differs` | note | Total memory differs by at most 2 percent. |
| `metric-unavailable` | note | A metric is missing from some reports and is not compared. |
| `throttling-observed` | note | A core throttle count rose during a run. |
| `control-ignored` | note | A control was left out of matching on request. |
| `few-trials` | note | A group has fewer than five trials, so no difference is marked for investigation. |

A duplicate is either identical bytes or the same start time and sampler process, which catches a reformatted copy of one run. Each report is read once with the validator's own reader, which refuses FIFOs, devices and files over 64 MiB. Report text in the output passes through the validator's `quote`, which escapes control characters.

## Limitations

- All controls are self-reported text. The tool compares them exactly, after no normalization, so "AC, performance" and "AC performance" differ.
- It cannot see whether trials were cold or warm boots, whether runs overlapped with builds or VM boots, or whether a VM was used. Record these in the controls. Guest reports support functional review only.
- Means of single-interval reports, like those I01 takes at the selector, describe one second each. Use protocol runs for any comparison.
- The 2 % memory tolerance is a judgement. The 5 % mark and five trials come from BENCHMARKS.md.

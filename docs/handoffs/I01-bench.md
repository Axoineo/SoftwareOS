<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# I01 benchmark report review

**22 December 2026** · Opus on `i01/benchmark-review` from `ad1ea75`, alongside Codex's `i01/live-integration`. The work is offline only. No guest booted, no timed run took place and the sampler is unchanged.

## Interface

```sh
# Licensed under GPL-3.0-or-later
python3 -B tools/check_benchmark.py out/q01/run-*/report.json
python3 -B tools/check_benchmark.py --protocol --require-control system --require-control build \
    --require-metric target_pss_mib "$REPORT"
```

[The validator](../../tools/check_benchmark.py) opens each report read-only and writes nothing. For each report it prints PASS or FAIL, the file's SHA-256, the sample count, the largest delay after a sampling deadline, sampler overhead, unavailable metrics, then warnings and errors. Errors repeated in several samples are shown once with a count. The exit status is 0 when every report is valid, 1 when any is invalid and 2 for invalid options.

- `--protocol` rejects runs shorter than the [benchmark protocol](../../BENCHMARKS.md#protocol), meaning 60 seconds of settling and 120 one-second intervals. Without it, a short run passes with a warning.
- `--max-lateness SECONDS` sets the largest accepted delay after each deadline. The default is 0.1 seconds.
- `--require-control NAME` rejects a report that leaves that control null. `--require-metric NAME` rejects a report missing that metric in any sample. Unknown names are refused.

From Python, `validate(data, ...)` returns a `Result` with `errors`, `warnings`, `facts` and `valid`. `check_file(path, ...)` also returns the SHA-256.

## What it checks

- **Failed and incomplete runs** — A failed status is rejected, showing the preserved error text and how many samples were kept. A passed report must not record an error. The number of samples must equal `sample_count`. Every object must have exactly the fields the sampler writes, so a missing field is not the same as a null one.
- **Timestamps** — `started_utc` must be ISO 8601 with zero UTC offset. Elapsed times must be positive and increasing. They must not come before their deadline by more than 1 ms of rounding, because the sampler's sleep never returns early, or after it by more than the lateness limit. Collection time must cover the last sample.
- **CPU deltas** — Eight nonnegative integer ticks per snapshot, in the documented field order. No field may regress and the total must advance from the baseline to the first sample and between later samples. Busy and iowait percentages are recalculated from the raw deltas.
- **Counters** — The six deltas are recalculated. A delta must be null when either reading is null or the counter fell, and a fall is reported as a warning. Memory and CPU readings are mandatory. Unavailable memory cannot exceed the total, and gauges other than temperature cannot be negative. The output lists metrics that are null in every sample and warns about readings that are only intermittently null or a total memory that changes.
- **Summaries** — Each of the 22 metrics has a summary. Count, mean, median, minimum and maximum are recalculated from non-null samples. A metric with no observations must be exactly `{"count": 0}`.
- **Overhead** — All four fields must be present and nonnegative. The percentage of one core is recalculated.
- **Controls** — Only the 13 documented names are allowed, each null or nonempty text. Null controls are listed. A `fixture_sha256` that is not 64 hexadecimal digits gets a warning.
- **Files** — Only regular files are read, so a FIFO cannot block the check. The limit is 64 MiB. NaN, infinities, duplicate keys and invalid UTF-8 are rejected. Report text is printed with control characters escaped.

The validator names no application and reads no catalog. Workload text is opaque, so the same checks apply to any reviewed application.

## Evidence

The tests start from a report written by the real sampler with a fake procfs and a simulated clock. That report has four samples, one counter reset and three unavailable counters. A change to the sampler's report format therefore fails the suite. The schema constants are also compared with the sampler's. Each negative test changes one aspect of the report and checks for a specific error. Over 300 fields were each replaced with eight junk values without a crash, and replacing any field with an empty object was always rejected. Twelve deliberate faults planted in the validator each failed at least one test.

The validator read the six existing local reports, and their hashes were unchanged afterwards.

| Report | Result | Notes |
| --- | --- | --- |
| `out/q01/run-mpwvkxn1/` (Q01 host run) | PASS | 120 of 120 samples. Latest sample 1.40 ms after its deadline. Sampler 0.518% of one core. SHA-256 `77acdb3e…` matches the Q01 audit. Nine controls null. The sampler measured itself. |
| `out/q01/run-ygb21i1j/` | PASS | Three-sample functional run with a protocol warning. |
| `run-avhus30w/` in the Q02 worktree | PASS | Three samples as UID 1000 in a disposable guest, with a protocol warning. |
| `out/q01/run-ii5z1plc/` | FAIL | Failed run after 0 samples. The target PID did not exist. |
| `out/q01/run-nc8zmh_l/`, `out/q01/run-puubs539/` | FAIL | Earlier sampler revision without `command` and delta fields. Q01 had already excluded the first. |

See [PROGRESS.md](../../PROGRESS.md#i01--benchmark-report-review--opus) for the check results.

## I01 guest reports

**22 December 2026, 21:40 IST** · Checked after Codex released the timed slot at 21:36. No guest, image build or bench process was running. The validator file was `e3be8660…` from `1b730b4`, the same file Codex used.

- All 22 reports in `out/i01/run-ido0yfcf/*/benchmark.json` passed. The output matches Codex's `out/i01/validation.log` line for line. All 22 fail with `--protocol`, as expected for zero-settle, single-interval observations. Codex's `protocol.log` covers only the first. The 22 copies in `out/i01/candidate-tmpvj4w6crd/` are byte-identical and also pass. All 44 hashes were unchanged afterwards.
- Each report holds one sample, taken 0.10 to 0.93 ms after its deadline, with the sampler using 0.239% to 0.594% of one core. All 22 share guest kernel 7.3.8-arch1-1, 1,448 MiB total memory, one observer process (PID 449, `observe_guest.py`) and target PID 479. Start times increase over nine minutes. Temperature, VRAM, throttling and main-thread wakeups were unavailable in every report.
- No report records any control. The build, mode and workload are known only from the run directory and PROGRESS.md, so `--require-control` fails for every report. Codex could have the observer fill at least `mode`, `build` with the ISO SHA-256, and `workload` with the launch number and catalog ID.
- These are single intervals after each session exit in a software-rendered KVM guest. They show complete, consistent observations. They do not show settled resource use and support no performance comparison.

## Limitations

- **Consistency only, not authenticity** — A fabricated report with consistent arithmetic passes. The SHA-256 identifies a file but does not authenticate it. Keep reports with their trusted run evidence.
- **Controls are self-reported** — The validator checks names and format only. It cannot confirm that any of the 13 controls (system, mode, build, snapshot, workload, gpu, driver, firmware, display, power, ambient, labwc and fixture_sha256) matches the machine, image, input or configuration. The same applies to the recorded kernel, architecture, CPU model and OS.
- **Gauges are range-checked only** — Memory, PSS, cgroup memory, VRAM, temperature and throttling have no raw source in the report to recalculate from.
- **Tick rate** — The report records neither the CPU count nor USER_HZ, so ticks per interval cannot be bounded. An interval with plausible ticks and consistent timestamps passes.
- **Settling and start time** — `settle_s` is a recorded setting with no start timestamp, so the settling period itself cannot be verified. `started_utc` is not compared with any clock.
- **Overhead** — Peak RSS and sampler CPU are checked for consistency only. They cannot be reproduced.
- **One report at a time** — The validator does not confirm that paired reports used the same sampler revision, options, target and hardware, as the benchmark protocol requires.
- **No comparison** — A passing report shows only that the run is complete and consistent. VM reports are functional evidence and support no performance comparison. Use matched physical hardware for performance claims.
- **Threshold** — The 0.1 second lateness default is a judgement. The Q01 host run peaked at 1.40 ms. Record any `--max-lateness` value used for a software-emulated guest.
- **Older reports** — Reports from the earlier sampler revision are rejected rather than migrated.

## For Codex

- `make check` already discovers the new tests through `tests/bench`, so no Makefile change is needed. Codex can decide whether a command or the I01 collection step should call the validator.
- For I01 collection, consider `--require-control system --require-control mode --require-control build --require-control workload`, adding `--protocol` for any run used in a comparison.
- Optional sampler additions would let the validator check more: online CPU count and USER_HZ (`os.sysconf("SC_CLK_TCK")`) to bound ticks per interval, the monotonic time when settling began, and the sampler revision for pairing reports.
- The progress entry is a separate section at the top of [PROGRESS.md](../../PROGRESS.md). If an I01 entry lands at the same place, keep both.
- I ran no timed guest. The I01 reports were checked read-only after the slot was released. See [I01 guest reports](#i01-guest-reports).

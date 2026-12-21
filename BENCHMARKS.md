<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Performance measurement plan

The [Q01 sampler](tools/bench.py) reads Linux counters as an ordinary user with Python 3.11 or later. It measures the running system. It does not launch applications or control the machine. No comparative SoftwareOS performance results are available yet.

## Run the sampler

Run `make bench` from the repository root. The default run waits 60 seconds, reads a baseline and collects 120 one-second intervals using monotonic deadlines. Each invocation prints a unique `out/q01/run-*/report.json` path. A short functional check can use `make bench BENCH_SETTLE=0 BENCH_SAMPLES=3`. The permitted ranges are 0 to 3600 seconds of settling and 1 to 3600 intervals.

Use `BENCH_PID` to select an existing accessible process. By default the process metrics describe the sampler itself. System CPU and memory always describe the whole visible system. The sampler checks process start ticks for PID reuse. Set `BENCH_CONTROLS` to a TOML file based on the [control template](tests/bench/controls.toml). Supply only observed values. Missing fields become JSON null. Review machine details and free text before sharing.

## Report format

Schema 1 contains UTC start time, platform, controls, settings, raw baseline, timed samples, summary and overhead. A failed read of mandatory data or a changed target stops the run with nonzero status and preserves prior samples and an error. Reject failed or incomplete runs. Check elapsed times for scheduling delays. Optional counters unavailable under the current permissions or kernel are null. Summaries exclude nulls and give count, mean, median, minimum and maximum for observed values.

- CPU busy percentage uses the delta of user, nice, system, IRQ, soft IRQ and steal divided by all eight aggregate fields. Idle and iowait stay in the denominator. Guest and guest-nice are already included. Iowait is also reported separately. A regressed or stalled CPU counter invalidates the run.
- Memory and swap are in MiB. Process PSS comes from smaps_rollup. Cgroup memory covers the target's current cgroup v2, which can include other processes. GPU memory is the highest visible DRM device reading. None of these should be added together.
- Raw process storage bytes, main-thread scheduler wakeups and system pressure stall totals in microseconds have matching `delta_` fields for each interval. Missing or regressed optional counters yield null deltas. Temperature is the maximum readable thermal zone in degrees Celsius. Throttling is the highest cumulative core throttle count.
- Overhead records sampler process CPU seconds during collection, percentage of one core over that interval and peak process RSS through the final sample. It excludes report serialization. Use the same sampler, options and sampling target on both systems.

## Controls

For each pair of trials, create separate control files and record the exact command and report path. Collect a fresh minimal Arch run before comparing SoftwareOS. Avoid concurrent VM boots and image builds. Flag differences in hardware, software, workload or missing observations before interpreting a result.

Compare the same workload on the same machine against minimal Arch with identical labwc settings. Record package snapshot, kernel, driver, firmware, CPU, RAM, GPU, display, power policy, ambient conditions and fixture digests. Separate live and installed runs. Use VMs for functional tests and physical hardware for performance and compatibility claims.

Choose versioned inputs for each application and declare the expected output. Generate once and reuse identical hashes on both systems. The [P01 fixtures](tests/fixtures/README.md) cover the reference applications. Exclude fixture generation and validation from workload timing. Keep an unchanged copy for the next run.

## Protocol

1. Run five cold boots per configuration. Measure kernel entry to an interactive selector separately from firmware time. Settle for 60 seconds, then sample at 1 Hz for 120 seconds. Measure sampler overhead on both builds.
2. Record unavailable memory as MemTotal minus MemAvailable in MiB. Report process PSS, cgroup memory, swap and VRAM separately because they overlap. Sample CPU deltas excluding duplicate guest fields, report iowait separately and record wakeups, I/O, pressure, temperature and throttling.
3. Time five cold and five warm launches per app to the first usable window. Measure the same operations on each system. For example, time a scene load, a fixed-frame render and viewport response for a graphics workload, or opening and filtering a dataset for an analysis workload. Verify the active renderer when applicable. Validate outputs before comparing speed.
4. Alternate applications 20 times. Check saved data, released session resources, input focus and selector recovery after every close. Inspect memory and VRAM trends after warmup.

Keep raw samples, units, commands, build IDs, failures and hardware details. Report count, mean, median and range. Add percentiles only with enough observations to support them. Investigate repeatable regressions over 5% against matched minimal Arch. Initial goals are below 200 MiB unavailable at the selector, 0.5% idle CPU and eight seconds from kernel entry. Correctness, security and application performance take priority.

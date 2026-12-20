<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Performance measurement plan

Q01 will implement the sampler. Until then, `make bench` exits with a diagnostic. There are no measured SoftwareOS performance results.

## Controls

Compare the same workload on the same machine against minimal Arch with identical labwc settings. Record package snapshot, kernel, driver, firmware, CPU, RAM, GPU, display, power policy, ambient conditions and fixture digests. Separate live and installed runs. Use VMs for functional tests and physical hardware for performance and compatibility claims.

Use the [P01 fixtures](tests/fixtures/README.md) for both systems. Generate once, check the input hashes and reuse the same capture and Blender project. Exclude fixture generation and validation from workload timing. Keep an unchanged copy for the next run.

## Protocol

1. Run five cold boots per configuration. Measure kernel entry to an interactive selector separately from firmware time. Settle for 60 seconds, then sample at 1 Hz for 120 seconds. Measure sampler overhead on both builds.
2. Record unavailable memory as MemTotal minus MemAvailable in MiB. Report process PSS, cgroup memory, swap and VRAM separately because they overlap. Sample CPU deltas excluding duplicate guest fields, report iowait separately and record wakeups, I/O, pressure, temperature and throttling.
3. Time five cold and five warm launches per app to the first usable window. Measure Blender scene load, fixed-frame render and viewport responsiveness. Verify the active renderer. Time Wireshark opening and filtering a synthetic offline capture. Validate outputs before comparing speed.
4. Alternate applications 20 times. Check saved data, released session resources, input focus and selector recovery after every close. Inspect memory and VRAM trends after warmup.

Keep raw samples, units, commands, build IDs, failures and hardware details. Report count, mean, median and range. Add percentiles only with enough observations to support them. Investigate repeatable regressions over 5% against matched minimal Arch. Initial goals are below 200 MiB unavailable at the selector, 0.5% idle CPU and eight seconds from kernel entry. Correctness, security and application performance take priority.

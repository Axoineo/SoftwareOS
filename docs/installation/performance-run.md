<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Performance suite on an installed disk

**27 December 2026** · I02. The same run as on the live system: two applications, 21 starts, 20 switches between them and one crash, with a check of the saved files after every start. [`smoke.py --installed`](../../tests/vm/smoke.py) first installs the image on a virtual disk, as a person does, and then starts from that disk. It uses the private test image, because the public one contains no application.

```sh
# Licensed under GPL-3.0-or-later
make smoke ISO="$TEST_ISO" ISO_SHA256="$TEST_ISO_SHA256" ACCEL=kvm
make vm-performance ISO="$TEST_ISO" ISO_SHA256="$TEST_ISO_SHA256" ACCEL=kvm
```

## Pair of 27 December

Both runs used the private test image `24f68a28…` on the same computer on 28 December, at different times and with nothing beside them. From a disk: `performance-kd2sdync`. From a stick: `run-lg15u8sa`. Both passed.

| | From a disk | From a stick |
| --- | --- | --- |
| Successful starts, switches, crashes | 21, 20, 1 | 21, 20, 1 |
| Blender work, first and later median | 42.7 s, 23.2 s | 42.0 s, 23.3 s |
| Highest sampled memory of Blender, median | 758 MiB | 671 MiB |
| Wireshark work, first and later median | 77.7 s, 16.9 s | 76.0 s, 19.1 s |
| Highest sampled memory of Wireshark, median | 129 MiB | 177 MiB |
| Memory in use at the start screen, after the first and the last start | 183, 185 MiB | 226, 167 MiB |
| Whole run | 554 s | 555 s |

The memory of an application is the highest of a few samples, and the memory at the start screen is one sample. This test ran once on each side, so differences between the columns are no result.

These are times in a guest on one computer, with the test's own typing and reading of the screen in them. They show that an installed system works and does not become slower from start to start. They say nothing about the speed of a PC, and [BENCHMARKS.md](../../BENCHMARKS.md) allows such claims only from real hardware.

## How the test reads a running system

The test files come from a small second disk, which only a guest with a special option in its virtual firmware uses. The home partition has no journal during this test, so that the computer outside can read what a guest has just saved. Both are true for the test alone. The first start and all other cases have the journal.

The runs of 24 December used another disk layout and an older image. They are [in Git's history](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/docs/installation/performance-run.md).

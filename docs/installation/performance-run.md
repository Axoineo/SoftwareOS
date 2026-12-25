<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Performance suite on an installed disk

**24 December 2026** · Prepared by Opus for I02 "Validate installed preview". I02 asks for the installed performance suite. [`installed_smoke.py`](../../tests/vm/installed_smoke.py) runs the live suite, [`smoke.py`](../../tests/vm/smoke.py), on a private copy of an installed login disk. **It passed in a guest on 24 December**, see [the first run](#first-guest-run). That covers one application pair on one development disk. It is not PC performance, and I02 still waits for H01.

## Where the files go

The live runner adds its files through a disposable disk for changes. An installed root is read-only and checked by dm-verity, so nothing can be added to it. Only `/home` and `/var` are writable. Every file the suite adds has a place in the home folder:

| Live overlay path | Used by | Installed path |
| --- | --- | --- |
| `/srv/a01/scene.py`, `/srv/a01/recovery-test` | `blender_guest.py`, `workloads.py` | `/home/live/i02/srv/a01/` |
| `/usr/share/blender/5.3/scripts/startup/softwareos_a01.py` | `blender.py` | `/home/live/.config/blender/5.3/scripts/startup/softwareos_a01.py` |
| `/srv/softwareos-a02/traffic.pcap` | `wireshark.py` | `/home/live/i02/srv/softwareos-a02/traffic.pcap` |
| `/srv/i01/observe_guest.py`, `/srv/i01/bench.py` | `smoke.py` | `/home/live/i02/srv/i01/` |
| `/etc/systemd/system/softwareos-observe.service` | `smoke.py` | `/home/live/.config/systemd/user/softwareos-observe.service` |
| `/etc/systemd/system/multi-user.target.d/i01.conf` | `smoke.py` | A link in `/home/live/.config/systemd/user/default.target.wants/` |

Only paths change. In the programs and the service `/srv/` becomes `/home/live/i02/srv/`. The observer already runs as the live user, so a user service gives it the same rights. A test compares this table with the runner.

## Run it

```sh
# Licensed under GPL-3.0-or-later
make vm-performance DISK="$LOGIN_DISK" DISK_SHA256="$LOGIN_DISK_SHA256" ACCEL=kvm
```

It needs QEMU and OVMF, e2fsprogs, Tesseract with its [English model](../../DEVELOPMENT.md) and about 8 GiB of free space for a 20 GiB disk. The saved live run took 11 minutes. Allow 15 here for the copy and the extra boot. Leave the computer idle meanwhile: the live drivers give each screen reading 15 seconds, and a rehearsal failed at that limit while other tests kept every core busy.

1. **Copy.** `DISK` is only read. Its copy must match the digest and the planned layout.
2. **First boot.** Set a password, log in and power off.
3. **Place the files.** With the guest off, `debugfs` writes them into the home partition as UID 1000. This needs no mount or privilege. Each file is read back, and `e2fsck -fn` must pass.
4. **Second boot.** Log in. The user service starts with the session and waits for the first application.
5. **Exercise.** This is the live suite itself: 21 successful launches that make 20 switches, and one interrupted launch, with the same pair, order, screen checks and file checks after every launch.
6. **Check again.** Power off, then require a clean shutdown in the serial log, a clean home, exactly one observer record per launch and unchanged application files.

The report has the fields of the live report, with the disk's digest in place of the ISO's. It is written only after everything has passed. The used disk holds secrets, so it is then deleted. After a failure it stays under `out/i02/performance-*/`. Delete that folder after looking at it.

## Reading a running guest

The live overlay has no journal so that the host can read results after each launch. The installed home has one. What a guest has just saved may exist only there, and a plain read then shows an older folder or no file. Before each check the runner copies the used parts of the home partition, lets `e2fsck` apply the journal to the copy as a boot after a power cut would, and reads the file from the copy. The guest keeps running, and the host never writes to its disk.

Some parts of such a copy can be older than others. A file read from it counts only after the live suite's own content check, such as a digest or a complete record. Otherwise the runner takes a new copy until the suite's time limit. A home that cannot be read is an error, never an empty folder.

## Comparing with the live system

- Run live and installed guests in pairs on one host: same accelerator, processor count, memory, display device, application pair and image inputs. Alternate their order. Both reports record the QEMU command, the applications and the digests of the added files. The [comparison tool](../../tools/compare_benchmarks.py) also needs the sampler's controls, such as the display and the workload. Neither run records them yet, so it calls every pair unconfirmed.
- Expect different memory use for reasons other than the applications. The live system keeps its overlay and temporary files in memory or on an extra disk. The installed system limits `/tmp` to 256 MiB and checks every root block it reads.
- [BENCHMARKS.md](../../BENCHMARKS.md) allows performance claims only from physical hardware. This runner uses a virtual disk in a guest, so an installed run shows function and trends, not PC performance.

## First guest run

The second attempt passed on 24 December 2026 in 641 seconds, with KVM on the saved D03 disk `8c0f3d70…5625`. The saved live run `out/i01/run-ido0yfcf` took 641 seconds too.

| | Installed | Live |
| --- | --- | --- |
| Successful launches, switches, interrupted launches | 21, 20, 1 | 21, 20, 1 |
| Files after every launch, and after the power-off | Unchanged | Unchanged |
| Blender workflow, first and later median | 58.2 s, 23.6 s | 60.6 s, 24.0 s |
| Wireshark workflow, first and later median | 81.0 s, 19.9 s | 80.2 s, 19.6 s |
| Highest sampled memory of Blender's scope, median | 724 MiB | 682 MiB |
| Highest sampled memory of Wireshark's scope, median | 293 MiB | 193 MiB |
| Memory in use at the selector after launch 2 and 22 | 280 and 278 MiB | 255 and 268 MiB |

One boot and one selector process served all launches. The workflow times include the test's own typing and screen reading. The pair is unconfirmed under [the benchmark rules](#comparing-with-the-live-system): both runs used the same host, processor count, memory and display device, but neither report records the sampler's controls, and the live run is from another day. A scope's memory includes files the kernel keeps cached for it, so the difference is not proof that an application needs more. The home partition was read after every launch while the guest kept running, and no check failed.

**The first attempt failed** at the first launch. Blender's save dialog was complete on the screen, but Tesseract left out the row with its buttons, because an installed system lists more volumes beside it. The [shared reader](../../tests/vm/apps.py) now reads a screen a second time, in a mode for scattered text, when an expected word is missing. No check became weaker: every word must still be on the screen.

## Newest pair

Both runs passed on 24 December 2026 on one image, SHA-256 `d276144e…d862`: the live system in `out/i01/run-q0ispupr` and the login disk `f14b73bd…b720` in `out/i02/performance-nrn53jfa`. They ran on one host with KVM, about an hour apart, and the files were unchanged after every launch. The installed system has the [fixes](../handoffs/I02-installed-fixes.md). The pair is still unconfirmed, for the reasons above.

| | Installed | Live |
| --- | --- | --- |
| Successful launches, switches, interrupted launches | 21, 20, 1 | 21, 20, 1 |
| Whole run | 652 s | 560 s |
| Blender workflow, first and later median | 61.4 s, 24.3 s | 42.0 s, 23.7 s |
| Wireshark workflow, first and later median | 81.7 s, 20.4 s | 74.5 s, 19.2 s |
| Highest sampled memory of Blender's scope, median | 727 MiB | 684 MiB |
| Highest sampled memory of Wireshark's scope, median | 299 MiB | 224 MiB |
| Memory in use at the selector, median of the first and last 11 launches | 288 and 285 MiB | 273 and 274 MiB |

The memory in use went up and down from launch to launch, between 261 and 333 MiB on the installed system, without a trend.

## What was tried before the first run

All of it without a guest. The first six rows used programs copied read-only from the D03 disk `out/d03/build-pjdwm69k`, in a sandbox with no network and no host files.

| Part | Result |
| --- | --- |
| Blender 5.3.1 finds the startup module in the home folder | Passed |
| The A01 workload creates, saves and renders its project from the relocated files, as UID 1000 under the disk's labwc with a headless display and software rendering | Passed. The reviewed colour check accepts the render. |
| Files placed in a copy of the home partition with `debugfs -w` | `e2fsck -fn` clean, files identical when read back |
| The disk's Wireshark opens the relocated capture | It ran for 25 seconds without an error. The window was not inspected. The disk's `tshark` reads the packets. |
| The observer's user service, checked by the disk's `systemd-analyze --user verify` | Passed |
| The observer starts from the home folder with the disk's Python and waits for an application | Passed |
| The whole runner on a private copy of the same 20 GiB disk, with a stand-in for the guest that replays the screens and files of the saved live I01 run | Passed. All 22 launches gave the order and file digests of the live run. Each of the 120 reads of the home partition took 0.02 seconds or less. |
| The runner's journal step on copies of 14 disks that real guests left without a clean shutdown | Every copy was sound afterwards. A plain read showed older folders on one disk and could not open another. |

The guest run has since covered the user service at a real login, both applications' dialogs with the relocated files and reading a home while the guest writes to it. Not tried: other applications, a second disk and any comparable measurement.

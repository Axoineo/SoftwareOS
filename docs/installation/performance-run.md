<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Performance suite on an installed disk

**24 December 2026** · Prepared by Opus for I02 "Validate installed preview" from `62e2243`. I02 asks for the installed performance suite. The live suite, [`make smoke`](../../tests/vm/smoke.py), cannot run on an installed disk. This page says why, proposes a way that leaves the verified root unchanged and records which parts were tried. No installed run exists yet, and this page qualifies nothing.

## Why the live runner does not fit

The live runner adds its files through an Archiso overlay disk. An installed root is read-only and checked by dm-verity, so nothing can be added to it. Only `/home` and `/var` are writable. Every file the suite adds has a place in the home folder:

| Live overlay path | Used by | Installed path |
| --- | --- | --- |
| `/srv/a01/scene.py`, `/srv/a01/recovery-test` | `blender_guest.py`, `workloads.py` | `/home/live/i02/srv/a01/` |
| `/usr/share/blender/5.3/scripts/startup/softwareos_a01.py` | `blender.py` | `/home/live/.config/blender/5.3/scripts/startup/softwareos_a01.py` |
| `/srv/softwareos-a02/traffic.pcap` | `wireshark.py` | `/home/live/i02/srv/softwareos-a02/traffic.pcap` |
| `/srv/i01/observe_guest.py`, `/srv/i01/bench.py` | `smoke.py` | `/home/live/i02/srv/i01/` |
| `/etc/systemd/system/softwareos-observe.service` | `smoke.py` | `/home/live/.config/systemd/user/softwareos-observe.service` |
| `/etc/systemd/system/multi-user.target.d/i01.conf` | `smoke.py` | A link in `/home/live/.config/systemd/user/default.target.wants/` |

The observer already runs as the live user, so a user service gives it the same rights. Two other parts of the live runner do not carry over:

- **Reading results while the guest runs.** The live overlay has no journal so that the host can read results after each launch. The installed home has one, so the host can see old or missing files until the guest powers off cleanly.
- **Starting the session.** An installed disk asks for a new password at first boot and for a login after that. [`state.py`](../../tests/vm/state.py) already does both.

## Proposed run

Use a private copy of the qualified login disk and one private firmware variable file and UUID. Never use a disk that anyone keeps.

1. **Place the files.** With the guest off, write them into the copy's home partition with `debugfs -w`, owned by UID 1000. No mount or privilege is needed. Then require `e2fsck -fn` to pass.
2. **Start.** Boot the copy alone, enroll and sign in as `state.py` does. The user service starts with the session and waits for the first application.
3. **Exercise.** Repeat the launch sequence of `smoke.py`: 21 successful launches that make 20 switches, and one interrupted launch. Use the same pair, order and screen checks. Check only the screen between launches.
4. **Finish.** Power off through the monitor and require a clean shutdown in the serial log.
5. **Read.** Take each `scope-NN.json`, the renders, the project and the saved capture from the home partition with `debugfs`. Then apply the existing checks: one boot ID and one selector process across all launches, no scope left behind, file digests unchanged and every return sample valid.
6. **Delete the copy.** The user service would start again at the next login.

## Comparing with the live system

- Run live and installed guests in pairs on one host: same accelerator, processor count, memory, display device, application pair and image inputs. Alternate their order. Record these conditions with every report, because the current reports do not contain them.
- Expect different memory use for reasons other than the applications. The live system keeps its overlay and temporary files in memory or on an extra disk. The installed system limits `/tmp` to 256 MiB and checks every root block it reads.
- [BENCHMARKS.md](../../BENCHMARKS.md) allows performance claims only from physical hardware. Installed disks have only virtio drivers, so an installed run shows function and trends inside a guest, not PC performance.

## What was tried

Without a guest, on programs copied read-only from the D03 disk `out/d03/build-pjdwm69k` and run in a sandbox with no network and no host files:

| Part | Result |
| --- | --- |
| Blender 5.3.1 finds the startup module in the home folder | Passed |
| The A01 workload creates, saves and renders its project from the relocated files, as UID 1000 under the disk's labwc with a headless display and software rendering | Passed. The reviewed colour check accepts the render. |
| Files placed in a copy of the home partition with `debugfs -w` | `e2fsck -fn` clean, files identical when read back |
| The disk's Wireshark opens the relocated capture | It ran for 25 seconds without an error. The window was not inspected. The disk's `tshark` reads the packets. |
| The observer's user service, checked by the disk's `systemd-analyze --user verify` | Passed |
| The observer starts from the home folder with the disk's Python and waits for an application | Passed |

Not tried: Blender's Save As dialog and everything after it, Wireshark's dialogs, the selector, the observer during a launch, the user service at a real login and any measurement. These need the guest slot.

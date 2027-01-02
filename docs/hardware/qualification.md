<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# H01 physical qualification

H01 closes when a physical PC passes the qualified graphics and file workflows on the selected profile, with unsupported devices and GPU limitations recorded. See [the backlog](../../SoftwareOS/backlog.json) and the [H01 handoff](report.md#tested-machines). This page is the procedure and a blank result sheet. Filled sheets for one PC: [24 December 2026](h01-2026-12-24.md), not qualified, and [25 December 2026](h01-2026-12-25.md), qualified. Later runs on the same PC tried the [network with a real Wi-Fi card](h01-2026-12-26.md) and [software from Flathub](h01-2026-12-27.md), and a third one tried [Firefox and the pages for sound and the terminal](h01-2026-12-28.md). Fill in a copy only with values measured on the machine. The sheet says where to read each value.

## What counts as evidence

| Evidence | Where it comes from | What it can show | Qualifies H01 |
| --- | --- | --- | --- |
| Physical machine | The reviewed ISO booted from USB media on a real x86-64 UEFI PC | Real PCI IDs, firmware, KMS, renderer, displays, hotplug and workflows | **Yes**, when every required row below passes |
| Virtual machine | `make vm-blender`, `make vm-wireshark`, `make smoke` and `make vm-hardening` in QEMU | That the image, selector and workflows function | No. The report flags `virtual-machine` and virtual GPUs. |
| Development host | `tools/hardware.py` run on a developer's own Linux system | That the report parses real sysfs | No. It is not the selected profile. |
| Fixture | Synthetic trees in `tests/build/test_hardware*.py` | Report and summary logic | No. Reports say `"source": "fixture"`. |

Keep VM, development host and physical results in separate sheets. Never copy a VM value into a physical sheet. A VM row in the [H01 matrix](report.md#tested-machines) says so in its Machine column.

## Before the run

Use the private `softwareos-hardware-test-*` ISO from [the hardware build](../../DEVELOPMENT.md#h01-live-hardware-checks). Record the verified image, package lock and fixture digests before booting. The normal ISO omits the workflow files. The hardware image includes the same locked packages, the H and D actions, and two generated read-only inputs under `/usr/share/softwareos/fixtures/`. Open the files manually from each application's file dialog. Neither input runs automatically.

The image includes Intel, AMDGPU, Radeon and NVIDIA firmware with the corresponding notices. A render node lets the compositor select a renderer. It does not establish acceleration. Verify which GPU drives the actual output and which one renders the application, especially when the PC has both integrated and discrete graphics. See [ADR 0011](../adr/0011.md).

## Machine and media

- An x86-64 PC that boots through UEFI, with a GPU the profile calls `native`: Intel (`i915` or `xe`) or AMD (`amdgpu` or `radeon`). NVIDIA with `nouveau` is native too but needs GSP firmware on recent cards. On NVIDIA cards from the Turing generation (2018) on, Mesa runs OpenGL through its Vulkan driver, which this image includes. A [T400](h01-2026-12-24.md#renderer) rendered that way. No other card has been tried. A proprietary driver is unsupported by definition.
- An external display on a connector that can be unplugged and replugged while the machine runs. Record the connector and any adapters. VGA can be used for an initial boot. A missing transition or event leaves hotplug unverified. Repeat on another suitable connector or machine. A motherboard output and a plug-in card can lead to different GPUs. Plug the display into the GPU that you want to test. The session renders on the GPU with the display. The firmware's boot menu and the text menu may still appear only on the card that the firmware starts with. That has not been tried. If the screen stays black, record it and plug the display into the other GPU.
- A disposable USB drive. Writing it is outside development checks. Use the one-time boot menu. Leave the firmware configuration and internal disks alone. If the image is refused, record the exact error and stop.
- Record the vendor, model and BIOS version. **Never record serial numbers**, asset tags, UUIDs or MAC addresses. The report omits them. Review photos before sharing.

## Procedure

Run every step in one live boot, in this order. Mark a step `not run` with the reason rather than leaving it out.

1. **Media.** Check the ISO against its SHA-256 before writing it, for example with `sha256sum -c`. Record the ISO name and SHA-256 and the profile and lock SHA-256 from the build.
2. **Boot.** Boot from USB through UEFI and leave the stick plugged in, because the system runs from it. The start needs no key. The screen shows the PC maker's logo, a loading circle and the SoftwareOS logo until the selector appears. Record whether both logos and the circle appeared, and any black or broken picture in between. If it hangs, press Esc for the messages and photograph the last lines. If the screen stays black, restart from the stick, press Esc once a second until the menu opens and choose "SoftwareOS (safe graphics)". Record that. The PC then draws in software and cannot pass the graphics part. Begin when the image starts, because earlier Esc can open a menu of the PC's own firmware. With a tool that holds several images, such as Ventoy, that is after choosing the image. The screen then stays black for some seconds before the picture. Record the Secure Boot state as found and whether the selector appeared on the external display.
3. **Hardware report.** At the selector press H. Photograph each page. The Down and Up keys turn the pages, and Esc leaves. Next press D. During the 60-second watch, disconnect the external display once, wait about five seconds and reconnect it. Wait for the report. Expect `PASSED`, a hardware renderer on the GPU driving that connector, DRM hotplug events and both status changes on that same connector. Record every finding code. A graphics window check with G is useful but does not prove acceleration. If a notice in the menu says "GPU failed so software rendering was used", the applications work but the GPU has failed this part of H01. Record it.
4. **Second watch.** If the first watch missed a change, photograph the first result before repeating D once. H and D each replace their own private session copy in `/run/user/1000/`. The selector has no shell or export action. For a separate development run the equivalent [report](../../tools/hardware.py) options are `--renderer --watch 60 --output FILE`. Keep any available JSON private and unedited. Record missing evidence explicitly.
5. **Creation workflow.** Use the graphics workflow from A01 with the reference catalog ID `blender` and the [P01 scene recipe](../../tests/fixtures/README.md#blender-expectations). Open `/usr/share/softwareos/fixtures/scene.blend`, render frame 1, save a copy in `/home/live/` through the application's own dialog, quit, relaunch and reopen the copy. Check the seven objects and the coral, teal and gold shapes. Ctrl+Space with the pointer over the object list enlarges it for a photo. If Blender first says that Vulkan failed to load and that it uses OpenGL, continue and record that. Record the renderer the application reports. Mesa llvmpipe or another software renderer fails this step. Cycles on the CPU is expected.
6. **File workflow.** Use the offline analysis workflow from A02 with the reference catalog ID `wireshark` and the [P01 capture](../../tests/fixtures/README.md#wireshark-expectations). Open `/usr/share/softwareos/fixtures/traffic.pcap` offline and apply `udp.dstport == 49153`. Frames 1 and 3 must remain. Clear the filter, save all packets to a new file in `/home/live/`, reopen it, then check the three payloads, their timestamps and the two matches. Maximize the window for the photos, because its first size cuts off the bytes.
7. **Application switching.** Alternate the two catalog applications through the selector, as in I01 (`make smoke`: 20 switches). Record how many switches you made, failures, whether each launch returned to the selector and whether keyboard and pointer focus went to the new window. A simulated crash is optional on hardware. Record it only if it was done.
8. **Hotplug with an application.** Optional. With the creation application open, unplug and replug the display once. Record whether the window and session came back.
9. **File verification.** Before shutdown, reopen the saved copies from the live home directory in fresh application sessions and verify their contents as in steps 5 and 6. Photograph the results. Saved projects and PNGs can vary between builds. Check the original image files against `fixtures.sha256` on the build worker using the image inspection procedure. Keep that inventory with the report. The live home is temporary. Do not mount a disk to transfer files. The P01 input digests are `0f8a08ff85626a287352337883841e667b9cbe22ccaab2311ff427497e26b4c5` for `scene.py` and `0436ad5b7817063a737e306d95d102a89ec877e22822c5d75851bf47aa45d193` for `traffic.pcap`.
10. **Record.** Add a row to the [H01 matrix](report.md#tested-machines) and save the filled sheet in this folder as `h01-<date>.md`. Keep any available JSON, photos and logs with the ISO SHA-256, outside Git.

### Alternate applications

The steps describe roles, not products. Blender and Wireshark are the reference examples. Any reviewed entry in `SoftwareOS/catalog/` can fill a role if the catalog's validator accepts it and it has a reviewed workflow test. Today those tests are the `Creation` and `Analysis` workflows in [`tests/vm/workloads.py`](../../tests/vm/workloads.py), which `make smoke` selects with `SMOKE_APPS`. Use a `graphics` profile application for step 5 and an `offline-analysis` profile application for step 6. Record the catalog ID, version and workflow used. The checks on PCI IDs, firmware, renderer, displays and hotplug do not depend on the application.

## Result sheet

Copy this section for each machine. Leave a cell empty until measured. Write `not run` or `n/a` with a reason instead of guessing.

### Run

| Field | Where to read it | Value |
| --- | --- | --- |
| Evidence class: physical, VM or development host | Your own note | |
| Date | Your own note | |
| Operator role, not name | Your own note | |
| ISO name and SHA-256 | Image build | |
| Profile and lock SHA-256 | Image build | |
| `tools/hardware.py` SHA-256 from the report | H, line `Tool SHA256` | |
| `tools/hardware_summary.py` SHA-256 | Image build. Not on the screen. | |
| Photos kept, private path | Your own note. The report file cannot leave the live system. | |

### Machine

| Field | Where to read it | Value |
| --- | --- | --- |
| Vendor and model | H, line `Model` under Computer | |
| BIOS vendor, version and date | H, line `Model` under Computer | |
| UEFI word size | H, line `Kernel` | |
| Secure Boot state as found | Firmware settings. Not on the screen. | |
| CPU model | H, line `Processor` | |
| Memory | Firmware settings. Not on the screen. | |
| USB port and media used | Your own note | |

### GPUs

One row per display controller in the report. Read them from H, in the part `Graphics card N`: the names are in line `Model`, the IDs in line `Address`, and the driver in line `Driver`.

| PCI address | [vendor:device] | Subsystem | Revision | Name | Boot VGA | Driver | Support | KMS cards | Render nodes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| | | | | | | | | | |

### Firmware

Read the files from H, line `Firmware` of each graphics card. The live user may not read the kernel log, so write `n/a` for load failures. Only some drivers publish versions. If the line `Versions` is missing, write `n/a`.

| PCI address | Module | Declared files | Present files | Load failures in kernel log | Versions the driver reports |
| --- | --- | --- | --- | --- | --- |
| | | | | | |

### Renderer

Read the report's columns from H, line `Renderer` of each graphics card. The last column comes from the application itself.

| PCI address | Render node | EGL renderer from the report | OpenGL ES version | Hardware or software | OpenGL renderer the creation application reports |
| --- | --- | --- | --- | --- | --- |
| | | | | | |

### Displays

Read each display from H, in the line that says `connected`. The first mode shown is the preferred one. The report does not record the mode in use, so read it from the monitor's own menu.

| Connector | Monitor manufacturer, product and model name from EDID | EDID valid | Preferred mode | Mode in use | Enabled |
| --- | --- | --- | --- | --- | --- |
| | | | | | |

### Hotplug

Read the counts from D, line `Hotplug`, and the times from the lines below it. Whether the picture came back is your own observation.

| Watch | Connector | Unplug seen at | Replug seen at | DRM uevents | Status changes | Display restored | Report verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Report, step 3 | | | | | | | |
| Repeat, step 4 | | | | | | | |
| With an application, step 8 | | | | | | | |

### Workflows

| Step | Catalog ID and version | Result | Evidence |
| --- | --- | --- | --- |
| 5 · Open, render, save, reopen | | | |
| 5 · Seven objects and three colors | | | |
| 6 · Open offline and filter to frames 1 and 3 | | | |
| 6 · Save, reopen, three payloads and timestamps | | | |
| 7 · Switches made and failures | | | |
| 7 · Return to the selector and focus | | | |
| 7 · Simulated crash, optional | | | |

### File verification

| File | SHA-256 on the test machine, if available | Builder SHA-256, if applicable | Content check | Result |
| --- | --- | --- | --- | --- |
| `scene.py` recipe on the worker | | | Matches P01 | |
| `scene.blend` input | | | Matches this build | |
| `traffic.pcap` input | | | Matches P01 | |
| Saved project copy | | | Seven objects, colors, resolution and frame | |
| Saved capture | | | Three frames, payloads and timestamps | |

### Findings and limitations

| Finding code or limitation | Severity and category | Device | Note |
| --- | --- | --- | --- |
| | | | |

### Verdict

| Field | Value |
| --- | --- |
| Qualified, not qualified or blocked | |
| Unsupported devices found | |
| GPU limitations found | |
| Blockers | |
| Reviewer and reviewed evidence | |

A physical run qualifies H01 only when steps 1 to 3 and 5 to 7 pass, step 9 passes for every file, the renderer is hardware in both the report and the creation application, and the report shows hotplug for the unplugged connector.

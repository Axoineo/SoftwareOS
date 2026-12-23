<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# H01 physical qualification

H01 closes when a physical PC passes the qualified graphics and file workflows on the selected profile, with unsupported devices and GPU limitations recorded. See [the backlog](../../SoftwareOS/backlog.json) and the [H01 handoff](../handoffs/H01.md#closing-h01). This page is the procedure and a blank result sheet. **No physical results are recorded here yet.** Fill in a copy only with values measured on the machine.

## What counts as evidence

| Evidence | Where it comes from | What it can show | Qualifies H01 |
| --- | --- | --- | --- |
| Physical machine | The reviewed ISO booted from USB media on a real x86-64 UEFI PC | Real PCI IDs, firmware, KMS, renderer, displays, hotplug and workflows | **Yes**, when every required row below passes |
| Virtual machine | `make vm-blender`, `make vm-wireshark`, `make smoke` and `make vm-hardening` in QEMU | That the image, selector and workflows function | No. The report flags `virtual-machine` and virtual GPUs. |
| Development host | `tools/hardware.py` run on a developer's own Linux system | That the report parses real sysfs | No. It is not the selected profile. |
| Fixture | Synthetic trees in `tests/build/test_hardware*.py` | Report and summary logic | No. Reports say `"source": "fixture"`. |

Keep VM, development host and physical results in separate sheets. Never copy a VM value into a physical sheet. A VM row in the [H01 matrix](../handoffs/H01.md#closing-h01) says so in its Machine column.

## Before the run

Record a blocker instead of a result while any of these is open:

1. **Firmware.** The lock has no `linux-firmware*` package, so amdgpu, radeon, xe and recent nouveau GPUs fail or lose features. An Intel GPU that runs without firmware can still be tested. See H01 gap 1.
2. **Running the report.** The live user's shell is the selector. Until the live session can run [the report](../../tools/hardware.py) and show its summary or save the JSON to removable media, steps 3 and 4 cannot be done. See H01 gap 2 and Codex's live hardware work.
3. **Session renderer.** labwc runs with `WLR_RENDERER=pixman`. Applications may get llvmpipe on a native GPU. [ADR 0001](../adr/0001.md) requires accelerated rendering before qualification. A software renderer in step 5 fails the run. See H01 gap 3.

## Machine and media

- An x86-64 PC that boots through UEFI, with a GPU the profile calls `native`: Intel (`i915` or `xe`) or AMD (`amdgpu` or `radeon`). NVIDIA with `nouveau` is native too but needs GSP firmware on recent cards. A proprietary driver is unsupported by definition.
- An external display on a connector that can be unplugged and replugged while the machine runs. Note the connector type, such as HDMI or DisplayPort.
- A disposable USB drive. Writing it is outside development checks. The live system does not mount internal disks.
- Record the vendor, model and BIOS version. **Never record serial numbers**, asset tags, UUIDs or MAC addresses. The report omits them. Review photos before sharing.

## Procedure

Run every step in one live boot, in this order. Mark a step `not run` with the reason rather than leaving it out.

1. **Media.** Check the ISO against its SHA-256 before writing it, for example with `sha256sum -c`. Record the ISO name and SHA-256 and the profile and lock SHA-256 from the build.
2. **Boot.** Boot from USB through UEFI. Record the Secure Boot state as found and whether the selector appeared on the external display.
3. **Hardware report.** Run the report with `--renderer --watch 60 --output FILE`. During the watch, unplug the external display, wait about five seconds and plug it back in. Keep the JSON. Show it with the console summary, `tools/hardware_summary.py FILE`, proposed in `eb5ab58` on `h01/console-summary`, or read the JSON. Expect `PASSED`, a hardware renderer on the native GPU, DRM uevents and both status changes for the connector. Record every finding code.
4. **Second watch.** If the first watch saw no change, repeat it once. Record both reports. Do not edit a report.
5. **Creation workflow.** Use the graphics workflow from A01 with the reference catalog ID `blender` and the [P01 scene recipe](../../tests/fixtures/README.md#blender-expectations). Open the project, render frame 1, save a copy through the application's own dialog, quit, relaunch and reopen the copy. Check the seven objects and the coral, teal and gold shapes. Record the OpenGL renderer the application reports. Mesa llvmpipe or another software renderer fails this step. Cycles on the CPU is expected.
6. **File workflow.** Use the offline analysis workflow from A02 with the reference catalog ID `wireshark` and the [P01 capture](../../tests/fixtures/README.md#wireshark-expectations). Open `traffic.pcap` offline and apply `udp.dstport == 49153`. Frames 1 and 3 must remain. Clear the filter, save all packets to a new file, reopen it, then check the three payloads, their timestamps and the two matches.
7. **Application switching.** Alternate the two catalog applications through the selector, as in I01 (`make smoke`: 20 switches). Record how many switches you made, failures, whether each launch returned to the selector and whether keyboard and pointer focus went to the new window. A simulated crash is optional on hardware. Record it only if it was done.
8. **Hotplug with an application.** Optional. With the creation application open, unplug and replug the display once. Record whether the window and session came back.
9. **File verification.** Copy the saved project and capture to removable media. On another machine, run `make fixtures` and check the inputs with `sha256sum -c SHA256SUMS`. Then verify the saved files as in steps 5 and 6. Saved project and PNG bytes may differ between builds, so a content check is the pass criterion and a matching SHA-256 is extra evidence. The P01 input digests are `0f8a08ff85626a287352337883841e667b9cbe22ccaab2311ff427497e26b4c5` for `scene.py` and `0436ad5b7817063a737e306d95d102a89ec877e22822c5d75851bf47aa45d193` for `traffic.pcap`.
10. **Record.** Add a row to the [H01 matrix](../handoffs/H01.md#closing-h01) and update PROGRESS.md. Keep the JSON, photos and logs with the ISO SHA-256, outside Git.

### Alternate applications

The steps describe roles, not products. Blender and Wireshark are the reference examples. Any reviewed entry in `SoftwareOS/catalog/` can fill a role if the catalog's validator accepts it and it has a reviewed workflow test. Today those tests are the `Creation` and `Analysis` workflows in [`tests/vm/workloads.py`](../../tests/vm/workloads.py), which `make smoke` selects with `SMOKE_APPS`. Use a `graphics` profile application for step 5 and an `offline-analysis` profile application for step 6. Record the catalog ID, version and workflow used. The checks on PCI IDs, firmware, renderer, displays and hotplug do not depend on the application.

## Result sheet

Copy this section for each machine. Leave a cell empty until measured. Write `not run` or `n/a` with a reason instead of guessing.

### Run

| Field | Value |
| --- | --- |
| Evidence class: physical, VM or development host | |
| Date | |
| Operator role, not name | |
| ISO name and SHA-256 | |
| Profile and lock SHA-256 | |
| `tools/hardware.py` SHA-256 from the report | |
| `tools/hardware_summary.py` SHA-256, if used | |
| Report files kept, private path | |

### Machine

| Field | Value |
| --- | --- |
| Vendor and model | |
| BIOS vendor, version and date | |
| UEFI word size | |
| Secure Boot state as found | |
| CPU model | |
| Memory | |
| USB port and media used | |

### GPUs

One row per display controller in the report.

| PCI address | [vendor:device] | Subsystem | Revision | Name | Boot VGA | Driver | Support | KMS cards | Render nodes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| | | | | | | | | | |

### Firmware

| PCI address | Module | Declared files | Present files | Load failures in kernel log | Versions the driver reports |
| --- | --- | --- | --- | --- | --- |
| | | | | | |

### Renderer

| PCI address | Render node | EGL renderer from the report | OpenGL ES version | Hardware or software | OpenGL renderer the creation application reports |
| --- | --- | --- | --- | --- | --- |
| | | | | | |

### Displays

| Connector | Monitor manufacturer, product and model name from EDID | EDID valid | Preferred mode | Mode in use | Enabled |
| --- | --- | --- | --- | --- | --- |
| | | | | | |

### Hotplug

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

| File | SHA-256 on the test machine, if available | SHA-256 on the second machine | Content check | Result |
| --- | --- | --- | --- | --- |
| `scene.py` input | | | Matches P01 | |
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

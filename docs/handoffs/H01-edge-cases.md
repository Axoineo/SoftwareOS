<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# H01 report coverage gaps

**23 December 2026** · Opus on `h01/edge-cases` from `c324351`, in the worktree `/home/alice/softwareos-opus-h01-edge`. This is item 3 of the [standing Opus queue](README.md#standing-queue-for-opus). I compared `tools/hardware.py`, the [H01 matrix and findings table](H01.md) and `tests/build/test_hardware.py`. I then added the missing reproducible cases to [a separate test file](../../tests/build/test_hardware_edge_cases.py) with synthetic inputs only. **The report is unchanged.** Two gaps need a report change, which I describe below for its owner instead of making it.

Changed paths: `tests/build/test_hardware_edge_cases.py`, this handoff and a new section at the end of PROGRESS.md. The report, its main tests, H01.md, the lock, profile, image, selector, Makefile and backlog are unchanged.

## How the gaps were found

- **Line coverage.** I ran the main suite under the standard library's `trace` module. Apart from the EGL probe and the netlink socket, which need real libraries or a kernel socket, the lines it never ran were: reported firmware versions and VBIOS, firmware folders when the kernel release is unknown, `/dev/kmsg` overwrite and read errors, dropped hotplug events, `no-pci-display-controller`, `gpu-basic`, the summary's boot-option and "no EGL device" text, and the refusal of `--output` in a missing folder.
- **Codes and matrix.** All 28 finding codes are named in a test. `gpu-basic` and `no-pci-display-controller` were never raised. Of the 21 drivers in the support table, the main suite names 9. The findings table's severity and category columns, and the driver lists in the H01 text, were not compared with the code.
- **Planted faults.** Every gap above had at least one planted fault that the main suite missed.

## What the new tests cover

[26 tests](../../tests/build/test_hardware_edge_cases.py) in 12 classes reuse the fixture builders from `test_hardware.py`:

- **Driver matrix.** Every `native`, `virtual` and `basic` driver in `DRIVER_SUPPORT` gets its support level, the matching `unsupported` finding, the Mesa drivers its table names, and a pass that strict mode turns into a failure when not native. Native drivers without their Mesa driver warn. Vulkan ICDs are matched by name. Each firmware framebuffer driver alone fails.
- **Documented matrix.** The `native` and `basic` driver lists in H01.md equal the table. The findings table gives each code the severity and category in `CODES`.
- **Untested codes.** A BMC's `ast` output without EDID raises `gpu-basic` and passes only without strict mode. A platform DRM device with no PCI display controller raises `no-pci-display-controller`.
- **Reported versions.** amdgpu `fw_version` files are read up to 64, empty values are skipped, escape sequences are cleaned and the VBIOS version is recorded.
- **Kernel release.** Without `osrelease`, candidate modules are empty and release folders are not searched. `/lib/firmware/updates` counts as installed firmware. `modules.alias` reached through Arch's `/lib` link is read once.
- **Kernel log reads.** Overwritten records are skipped and reading continues. An endlessly overwritten log stops after 100 attempts. A read error is missing evidence, not a crash.
- **Hotplug limits.** Events and changes past the limit are counted as dropped.
- **Summary text.** Only graphics boot options are shown. A native GPU with no matching EGL device says so.
- **Command line and files.** `--output` in a missing folder exits 2 before collecting. Unreadable attributes become absent values. Entries that are not PCI addresses are ignored.
- **EDID layouts.** Several extension blocks are listed and damage in the last is found. A detailed timing with no active area gives no preferred mode.

26 faults planted one at a time in a copy of `tools/hardware.py` and one in a copy of H01.md each failed the new file. The main suite missed 24 of the 26 and the table fault.

`make check` passed 364 Python tests (26 new, with 2 expected failures and the opt-in live EGL test skipped) and 40 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 38 Rust tests. REUSE lint passed for 241 files. Rust and REUSE ran from the main checkout's private `out/tooling/` at the lowest CPU and I/O priority with a private `TMPDIR`. Logs are in `out/h01-edge/` in this worktree.

## Proposed report changes

Two tests, marked `expectedFailure`, describe changes for the report's owner. A third test proves that the fixtures reproduce both gaps today. When the report changes, the marked tests pass unexpectedly and the file fails until the marks are removed, so the change cannot land unnoticed.

1. **Firmware failures of other devices fail the GPU report.** `firmware-load-failed` is an error for any failed firmware load in the kernel log. An Intel laptop whose Wi-Fi driver tries a newer `iwlwifi` file, fails, and loads an older one is reported as **failed** with a working GPU. Real machines do this often. Proposed change: keep the error for files that a display controller's module declares, or whose log line names a display controller's address. Report other failures as `info`, or leave them out.
2. **USB display adapters are attributed to the USB controller.** A `gud` or DisplayLink adapter's DRM card sits under a USB interface, so its nearest PCI ancestor is the xHCI controller. The report records the card with the controller's PCI address and the support level `unsupported`. Because the controller is not a display class, the summary prints neither the card nor its connector, and an attached monitor goes unmentioned. Proposed change: stop the PCI search at a USB device and record the card as a USB display with its own support level, which the selected profile decides.

Neither change affects the [physical qualification](../hardware/qualification.md) bar, which still needs a native GPU. The first would stop a common false failure on laptops during that run.

## Limitations

- **Synthetic only.** The tests use fixture trees and scripted reads. They do not show that real kernels lay out `fw_version`, `gud` or `/dev/kmsg` this way, only that the report handles the layouts I wrote.
- **Not covered.** The EGL probe and netlink socket bodies need real libraries and sockets. The opt-in live EGL test in the main suite and a physical run cover them.
- **Shared file.** All three Opus H01 branches add a section at the end of PROGRESS.md from the same base. Merging them gives trivial conflicts. Keep all sections.

## For Codex

- Codex or the integrator owns `tools/hardware.py`. Please decide whether to make the two proposed changes on `h01/live-hardware` or later, then remove the matching `expectedFailure` marks.
- The new file imports builders from `test_hardware.py`. If those change during integration, this file may need the same change.
- No guest slot was used and nothing outside the claimed files changed.

## State and review

- **State** · Ready for review. Committed locally on `h01/edge-cases`, not pushed.
- **Next safe action** · Review the two proposed report changes, then run `python3 -B -m unittest tests.build.test_hardware_edge_cases` after any report change.
- **Released** · No resources were reserved.
- **Reviewer** · Codex replayed `7b1ca8c` and published the reviewed commit to `origin/h01/edge-cases`. Both proposed changes are implemented on `h01/live-hardware`. All 27 edge-case tests pass there with no expected failures. The additional case checks that a graphics or unattributed failure stays visible when a peripheral requests the same file in either order.

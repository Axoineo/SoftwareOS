<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# H01 evidence review

**23 December 2026** · Opus on `h01/evidence-review` in `/home/alice/softwareos-opus-h01-evidence`, item 1 of the standing Opus assignment on the coordination board. Started from `c324351` and fast-forwarded to `62e2243` after #24, #25 and #26 merged, before any commit. [The review](../../tools/check_hardware_evidence.py) reads one saved schema 1 report offline and says whether it holds the hardware evidence H01 needs from a physical PC. It explains every gap with a fixed reason. **It never qualifies a PC.** No device, guest, image, lock or physical machine was used.

Changed paths: `tools/check_hardware_evidence.py`, `tests/build/test_hardware_evidence.py`, this handoff and a new section at the end of PROGRESS.md. `tools/hardware.py`, the console summary and its tests, H01.md, the checklist, the lock, profile, image, selector, Makefile, README and backlog are unchanged.

## Interface

```sh
# Licensed under GPL-3.0-or-later
python3 -I -B tools/check_hardware_evidence.py REPORT.json
python3 -I -B tools/check_hardware_evidence.py REPORT.json --tool-sha256 HEX --json
python3 -I -B tools/hardware.py --json | python3 -I -B tools/check_hardware_evidence.py -
```

The file runs alone in isolated mode with the standard library. It imports nothing from the repository and keeps copies of the report's finding codes, driver table and software renderer pattern, which a test keeps equal to `tools/hardware.py`. It opens only the report, or standard input for `-`, with a non-blocking open of a regular file of at most 4 MiB. It starts no process and opens no device or socket.

- **Verdicts and exit status.** `COMPLETE` 0. `INCOMPLETE` 1 when evidence is missing or cannot count. `INCONSISTENT` 1 when the report contradicts itself. `MALFORMED` 1 when a field is missing, has the wrong type or exceeds a bound. `UNREADABLE` 3 for a missing, unreadable, oversized, empty, non-UTF-8, invalid, duplicate-key, too deep or non-schema-1 file. Invalid options exit 2. The worst kind present decides the verdict.
- **Output.** Plain ASCII: the verdict, a fixed notice that the review never qualifies a PC, the seven requirements as `met`, `not met` or `not checked`, then at most 64 reasons with their fixed messages. `--json` prints `{"schema", "verdict", "qualifies": false, "requirements", "reasons", "omitted"}`. A reason subject is a PCI address, a DRM card, render node or connector name that matches a strict pattern, or a field path the review builds itself. No other report text is printed.
- **Python.** `review(report, tool_sha256=None)`, `review_bytes(data, tool_sha256=None)` and `review_file(path, tool_sha256=None, stdin=None)` return that dict and never raise for report content. An invalid `tool_sha256` argument raises `ValueError`. `render(result)` returns the text lines and `EXIT[result["verdict"]]` the exit status. `main(argv, stdin, stdout)` is the command.
- **`--tool-sha256`.** With a reviewed digest, a report from another tool version is `tool-not-reviewed`. Without one, the note `tool-digest-unchecked` says the tool was not compared.

## What complete means

All of these hold in one report, and the native GPU requirements hold on the same GPU:

| Requirement | Needs |
| --- | --- |
| `report` | Well-formed schema 1, findings that agree with the data, a recorded result of `passed` and, if given, the reviewed tool digest |
| `physical-source` | `"source": "host"`, UEFI, a DMI vendor or product, no hypervisor flag, no virtual machine names in DMI, no virtual PCI vendor (1af4, 1b36, 1234, 15ad, 80ee, 5853, 1ab8) and no virtual GPU driver |
| `native-gpu` | A PCI display controller on i915, xe, amdgpu, radeon or nouveau, matching its vendor, with a DRM card, no failed probe and KMS enabled |
| `firmware` | Known firmware counts for that GPU's module with files installed, counts that add up, and no firmware load failure that the report does not attribute to another device |
| `native-renderer` | A non-software, non-virtual OpenGL ES context with a version on that GPU's own render node, present in the probe's device list |
| `connected-output` | A connector on that GPU that is connected and enabled with a valid EDID, not forced by `video=…e` or `…D` and with no `edid_firmware` override |
| `hotplug-cycle` | A listening watch with nothing dropped, in which one connector on that GPU went connected → disconnected → connected, ended connected, and is still connected in the report. Each of the two changes has its own DRM `change` uevent with `HOTPLUG=1` from that card, naming that connector or no connector, within one polling interval plus 0.5 s |

On a machine with several native GPUs every one is judged and the GPU with the fewest unmet requirements is reported, so a hybrid laptop's render-only GPU does not hide the GPU that drives the display. A test puts the render-only GPU first to show the choice does not rest on order. Unsupported controllers still fail the report itself, so they block through `report-not-passed`.

**The kernel log is a recorded limitation, not a requirement.** The live H and D actions run as the live user with `kernel.dmesg_restrict = 1` ([ADR 0011](../adr/0011.md)), so a real report cannot read it. An unread log gives the note `kernel-log-unread` and leaves firmware met on the counts alone. A read log with an unattributed firmware failure or a failed probe still blocks. DRM error lines give the note `kernel-drm-errors`. Please decide whether either should block. Both are one-line changes in the reason table.

## Consistency checks

The review does not rerun `analyse()`, which would tie it to one version of the report. It checks the relations the evidence depends on, using the report's own rules: the result against the findings and strict mode; each finding's severity and category against schema 1; GPUs against the PCI list; support levels against the driver table for GPUs and cards; native drivers against their PCI vendor; each GPU's cards, render nodes and connectors against the DRM section; GPU renderer entries against the probe's devices; firmware totals against their directories; status changes chaining from the initial to the final state; change and uevent times inside the watch and in order. Findings are compared with their data for virtual machines and GPUs, UEFI, `nomodeset`, missing or unsupported drivers, unknown or missing firmware, software renderers, an unavailable probe or kernel log, firmware load failures, DRM errors, the uevent monitor, a quiet watch, connected displays and DRM itself.

These catch damage, version skew and careless edits. A careful forger can edit a report consistently, so the review is not authentication. The reviewed tool digest and the operator's photographs remain the provenance.

The optional `other_device` flag on kernel log firmware failures, which `f5734c8` on Codex's unmerged `h01/live-hardware` adds, is accepted: such a failure needs no finding and does not block. A failure that names no device raises `firmware-load-failed` with or without that change and blocks, as a test shows. In a throwaway merge with that branch at `c1e3968`, a report from the changed tool with another device's firmware failure was reviewed as complete. The first version of this test assumed the older tool and failed there, so a second commit changes its input. The checker did not change.

## Reasons

A test checks that every code is raised by the review, named in a test and listed here.

| Code | Kind | Requirement | Meaning |
| --- | --- | --- | --- |
| `file-missing` | unreadable | report | No report file at the given path. |
| `file-unreadable` | unreadable | report | The report file cannot be opened or read. |
| `not-regular-file` | unreadable | report | The report path is not a regular file. |
| `too-large` | unreadable | report | The report is larger than 4 MiB. |
| `empty` | unreadable | report | The report is empty. |
| `not-utf8` | unreadable | report | The report is not UTF-8 text. |
| `invalid-json` | unreadable | report | The report is not valid JSON. |
| `duplicate-key` | unreadable | report | The report repeats a key in one JSON object. |
| `too-deep` | unreadable | report | The report is nested too deeply. |
| `bad-number` | unreadable | report | The report has a number outside JSON limits. |
| `not-object` | unreadable | report | The report is not a JSON object. |
| `schema-missing` | unreadable | report | The report has no schema, so it is not an H01 hardware report. |
| `schema-unsupported` | unreadable | report | The report is not schema 1. |
| `field-missing` | malformed | report | A schema 1 field is missing. |
| `field-type` | malformed | report | A field has the wrong type or an impossible value. |
| `list-too-long` | malformed | report | A list is longer than any report the tool writes. |
| `status-disagrees` | inconsistent | report | The recorded result does not follow from the recorded findings. |
| `finding-not-in-schema` | inconsistent | report | A finding's code, severity or category is not one schema 1 defines. |
| `finding-disagrees` | inconsistent | report | A finding contradicts the data it describes, or the data lacks the finding it implies. |
| `gpu-not-in-pci` | inconsistent | report | A GPU does not match a PCI display controller in the PCI list. |
| `support-disagrees` | inconsistent | report | A support level does not match its driver. |
| `driver-disagrees-with-vendor` | inconsistent | report | A native driver is bound to another vendor's PCI device. |
| `kms-disagrees` | inconsistent | report | A GPU's DRM cards, render nodes or connectors do not match the DRM section. |
| `renderer-disagrees` | inconsistent | report | A GPU's renderer entries do not match the probe's devices or the GPU's render nodes. |
| `firmware-counts-disagree` | inconsistent | report | Firmware counts or their module do not add up. |
| `hotplug-sequence-broken` | inconsistent | report | Connector changes do not chain from the initial to the final state. |
| `hotplug-time-invalid` | inconsistent | report | Hotplug times fall outside the watch or go backwards. |
| `report-not-passed` | excluded | report | The report's own result is failed. Every error finding must be resolved or recorded as a limitation. |
| `tool-not-reviewed` | excluded | report | The report's tool digest differs from the reviewed digest given with --tool-sha256. |
| `tool-digest-unchecked` | note | report | No reviewed tool digest was given, so the report's tool was not compared. |
| `fixture-source` | excluded | physical-source | The report describes a fixture tree, not a machine. |
| `virtual-machine` | excluded | physical-source | The report records a hypervisor. |
| `virtual-dmi` | excluded | physical-source | The DMI vendor, product, board or BIOS names a virtual machine. |
| `virtual-pci-device` | excluded | physical-source | A PCI device comes from a virtual machine vendor. |
| `virtual-gpu` | excluded | physical-source | A display controller uses a virtual GPU driver. |
| `not-uefi` | excluded | physical-source | The machine did not boot through UEFI. |
| `machine-unidentified` | missing | physical-source | The report has no DMI vendor or product to identify the machine. |
| `no-display-controller` | missing | native-gpu | The report lists no PCI display controller. |
| `no-native-gpu` | excluded | native-gpu | No display controller uses a native driver: i915, xe, amdgpu, radeon or nouveau. |
| `gpu-no-kms` | missing | native-gpu | The native GPU created no DRM card. |
| `gpu-probe-failed` | excluded | native-gpu | The kernel log shows a failed probe for the native GPU. |
| `kms-disabled` | excluded | native-gpu | nomodeset or modeset=0 disables native KMS. |
| `kernel-drm-errors` | note | native-gpu | The kernel log has DRM error messages. Record them as a limitation. |
| `no-firmware-record` | missing | firmware | The native GPU has no firmware record. |
| `firmware-unknown` | missing | firmware | The native GPU module's declared firmware is unknown. |
| `firmware-not-installed` | excluded | firmware | The native GPU module declares firmware and none of it is installed. |
| `firmware-load-failed` | excluded | firmware | The kernel log shows a firmware load failure not attributed to another device. |
| `kernel-log-unread` | note | firmware | The kernel log was not read, so firmware load failures could not be ruled out. Record this limitation. |
| `renderer-not-probed` | missing | native-renderer | The report was collected without the renderer probe. |
| `renderer-unavailable` | missing | native-renderer | The renderer probe could not run. |
| `no-render-node` | missing | native-renderer | The native GPU has no render node. |
| `no-egl-device` | missing | native-renderer | No EGL device matched the native GPU's render node. |
| `renderer-error` | missing | native-renderer | EGL could not create a context on the native GPU's render node. |
| `software-renderer` | excluded | native-renderer | Only a software renderer answered for the native GPU. |
| `virtual-renderer` | excluded | native-renderer | The renderer names virtual hardware. |
| `renderer-version-missing` | missing | native-renderer | The hardware context reports no OpenGL ES version. |
| `drm-unavailable` | missing | connected-output | The report has no DRM section. |
| `no-connected-output` | missing | connected-output | No connector on the native GPU reports a connected display. |
| `output-not-enabled` | missing | connected-output | The connected output is not enabled. |
| `output-edid-missing` | missing | connected-output | The connected output has no EDID, so no monitor is identified. |
| `output-edid-invalid` | excluded | connected-output | The connected output's EDID is invalid. |
| `output-forced` | excluded | connected-output | A video= boot option forces the connector on. |
| `edid-override` | excluded | connected-output | An edid_firmware boot option replaces monitor EDID. |
| `hotplug-not-watched` | missing | hotplug-cycle | The report was collected without a hotplug watch. |
| `hotplug-uevents-unavailable` | missing | hotplug-cycle | DRM uevents were not received during the watch. |
| `hotplug-overflow` | excluded | hotplug-cycle | Hotplug events or changes were dropped. Repeat the watch. |
| `hotplug-not-observed` | missing | hotplug-cycle | No connector on the native GPU changed status during the watch. |
| `hotplug-half-cycle` | missing | hotplug-cycle | No connector went from connected to disconnected and back to connected, in that order. |
| `hotplug-not-reconnected` | missing | hotplug-cycle | The connector did not end the watch connected. |
| `hotplug-state-changed` | missing | hotplug-cycle | The connector's state after the watch differs from its end of watch state. Repeat the watch. |
| `unrelated-uevents-only` | excluded | hotplug-cycle | DRM uevents came only from other cards or connectors, or did not signal a hotplug. |
| `hotplug-uevent-unmatched` | missing | hotplug-cycle | A status change has no DRM hotplug uevent from the connector's card at about the same time. |

## Evidence

[90 tests](../../tests/build/test_hardware_evidence.py) in 14 classes. Most feed the review reports from `tools/hardware.py`'s own `collect()` on fixture machines from `test_hardware.py`, with a scripted probe, uevent monitor and clock, saved through JSON and marked as host reports. The review is under test, so its input is the report the real tool writes.

- **Complete.** An i915 desktop with HDMI unplugged and replugged. An amdgpu desktop on another card. A hybrid machine with a render-only nouveau GPU. Uevents without a connector ID. An unreadable kernel log and DRM error lines are notes. A force option for another connector does not exclude this one. Another device's firmware failure blocks unless attributed. A reviewed digest leaves no reasons, another digest blocks.
- **Each reason.** Fixture reports from the command line, hypervisors, QEMU DMI names without the hypervisor flag, a virtio device, a bochs GPU, legacy boot and missing DMI. No controller, a proprietary driver, no KMS, a failed probe, `modeset=0` and `nomodeset`. Unknown, absent, failed and missing firmware records. No probe, a failed probe, llvmpipe on the native node, only Mesa's software device, an EGL error, a virgl name, no version and no render node. No connected output, a disabled output, absent or damaged EDID, four forms of forced connectors, an EDID override and no DRM. No watch, polling only, a quiet watch, half cycles in both orders, a display left unplugged, uevents from another card, for another connector or without `HOTPLUG`, a uevent for only one change, one long after the change, none at all, a connector that appears, a state that changed after the watch and dropped events.
- **Same GPU.** An integrated GPU with the display and no render node next to a render-only GPU with a renderer is incomplete.
- **Consistency.** Every check above, with edited reports.
- **Structure.** Missing and mistyped fields, impossible values, oversized lists. Every value in a complete report replaced by 16 values of other types, and deleted, one at a time, never raises and always renders bounded printable ASCII. Removing or nulling any of 30 evidence fields never leaves the report complete.
- **Privacy.** Every string in a complete report, and two connector-name keys, replaced one at a time by a terminal escape, a home folder and a serial number. None reaches the text or JSON output. Subjects are only addresses, DRM names or field paths.
- **Unreadable.** Fourteen kinds of bad bytes, a missing file, a folder, a FIFO, a locked file, an oversized file and oversized standard input.
- **Command line.** Exit status per verdict, JSON on standard input with a digest, invalid options and a run in isolated mode from another folder.
- **Boundaries.** An audit hook sees no write or process while the review runs, the report keeps its timestamp, and the file imports only eight standard modules.

Of 73 faults planted one at a time in a scratch copy of the review, 71 failed at least one test, starting from a passing baseline. The two that passed remove checks that another check repeats: the driver half of the native GPU test, which the support level already decides, and the standard input size check, which the parser repeats.

`make check` passed 503 Python tests (90 new, with the 2 expected failures in `test_hardware_edge_cases.py` and the opt-in live EGL test skipped) and 40 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 38 Rust tests. REUSE lint passed for 250 files. Rust and REUSE ran from the main checkout's private `out/tooling/` at the lowest CPU and I/O priority with a private `TMPDIR`. Logs are in `out/h01-evidence/` in the worktree.

## Limitations

- **Synthetic only.** No physical report exists yet. The fixtures follow the kernel layouts in `test_hardware.py`. A real report may show cases these do not, such as several uevents per change or an MST hub.
- **One report.** The H and D actions save separate reports. D runs the renderer probe as well as the watch, so one D report can be complete. The review does not combine two reports.
- **Not the whole of H01.** The review covers only report evidence. The workflows, file verification, ISO checksum, photographs and a reviewer remain, as in [the checklist](../hardware/qualification.md). COMPLETE never qualifies a PC.
- **Timing.** The 0.5 s margins assume the watch loop of `tools/hardware.py` at `62e2243`. A change there may need a matching change here.

## For Codex

- Decide whether `kernel-log-unread` and `kernel-drm-errors` should block, and whether the live session should record the kernel log, for example through a fixed privileged reader. Today neither is possible for the live user.
- If the selector or checklist should show this review after the D action, call `review(report, approved_digest)` and print `render(result)`. Its lines are at most 160 printable ASCII characters and 140 lines. Wiring it in touches the selector and image, which are yours.
- When `tools/hardware.py` adds a finding code, field or driver, update the copied tables. `Tables.test_copied_tables_match_the_report` fails until then.
- The earlier Opus H01 branches are merged. This branch adds one section at the end of PROGRESS.md.

## State and review

- **State** · Ready for review. Committed locally on `h01/evidence-review`, not pushed.
- **Next safe action** · Review the requirements and the two blocking decisions above, then run `python3 -B -m unittest tests.build.test_hardware_evidence`.
- **Released** · No guest slot or other resource was reserved.
- **Reviewer** · Pending.

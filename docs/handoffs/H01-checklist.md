<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# H01 physical qualification checklist

**23 December 2026** · Opus on `h01/qualification-checklist` from `c324351`, in the worktree `/home/alice/softwareos-opus-h01-checklist`. This is item 2 of the [standing Opus queue](README.md#standing-queue-for-opus). [The checklist](../hardware/qualification.md) is the procedure for the physical H01 run and a blank result sheet. **It records no results.** No machine was booted and no media was written. **H01 stays open** until a documented physical PC passes.

Changed paths: `docs/hardware/qualification.md`, `tests/build/test_hardware_qualification.py`, this handoff and a new section at the end of PROGRESS.md. The report, lock, image, selector, README, backlog and Makefile are unchanged.

## What the checklist covers

- **Evidence classes.** A table separates a physical machine from a VM, a development host and a fixture. Only the physical machine can qualify H01. VM, host and physical results go in separate sheets.
- **Blockers first.** The three open H01 gaps are preconditions: firmware packages, a way to run the report in the live session, and the session renderer. Any that is open is recorded as a blocker instead of a result.
- **Machine and media.** An x86-64 UEFI PC with a `native` GPU, an external display that can be unplugged, and disposable USB media. Vendor, model and BIOS version are recorded, never serial numbers, asset tags, UUIDs or MAC addresses.
- **Ten steps in one live boot.** ISO checksum, UEFI boot, the report with `--renderer --watch 60 --output FILE` across an unplug and replug, an optional second watch, the A01 creation workflow, the A02 file workflow, I01 switching with focus, optional hotplug with an application open, verification of saved files on a second machine against the P01 input digests and content checks, and recording the result in the [H01 matrix](H01.md#closing-h01).
- **Alternate applications.** Steps name roles, not products. Blender and Wireshark are the reference catalog IDs. Any reviewed catalog entry with a `graphics` or `offline-analysis` profile and a reviewed workflow (`Creation` and `Analysis` in `tests/vm/workloads.py`, chosen with `SMOKE_APPS`) can replace them. The catalog ID, version and workflow are recorded.
- **Result sheet.** Blank tables for the run, machine, GPUs with PCI IDs, firmware, renderer from the report and from the application, displays, hotplug, workflows, file verification, findings and the verdict. A final rule says which steps must pass.

The step 3 text names `tools/hardware_summary.py` from `eb5ab58` on `h01/console-summary` as plain text, not a link, because that commit is not merged into this branch's base. Change it to a link after both merge.

## Evidence

[Seven tests](../../tests/build/test_hardware_qualification.py) keep the checklist honest:

- Every relative link and heading anchor resolves inside the repository.
- The P01 digests in the text equal `DIGESTS` in `tests/fixtures/generate.py`.
- `blender` and `wireshark` are catalog IDs with the `graphics` and `offline-analysis` profiles the text names. `Creation` and `Analysis` exist in `tests/vm/workloads.py`, and `tests/vm/smoke.py` reads `SMOKE_APPS`.
- Every `make` target named exists in the Makefile, and the report options exist in `tools/hardware.py`.
- Every result cell outside the label columns is empty, more than 50 cells in all, so measured results go in a copy.
- Only the physical machine row says it qualifies.
- The result sheet asks for no serial number, UUID, MAC address, asset tag, hostname or email.

Eight faults planted in a copy of the document each failed at least one test: a filled machine cell, a filled GPU row, a broken link, a broken anchor, a wrong digest, a VM marked as qualifying, a serial number row and a misspelt Make target.

`make check` passed 345 Python tests (7 new, with the opt-in live EGL test skipped) and 40 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 38 Rust tests. REUSE lint passed for 242 files. Rust and REUSE ran from the main checkout's private `out/tooling/` at the lowest CPU and I/O priority with a private `TMPDIR`. Logs are in `out/h01-checklist/` in this worktree.

## Limitations

- **Untested on hardware.** The procedure has not been run on a physical PC, so steps may need adjusting once gap 2 has an answer. For example, how files reach removable media from the live session is still open.
- **Not a pass bar for VMs.** A VM can rehearse the order of steps, but its sheet is marked as VM evidence and never closes H01.
- **The checks are textual.** The tests check names, links, digests and blank cells, not whether the procedure works.
- **Shared file.** Both this branch and `h01/console-summary` add a section at the end of PROGRESS.md from the same base. Merging them gives a trivial conflict. Keep both sections.

## For Codex

- Codex owns gap 2 on `h01/live-hardware`. Once the live session can run the report, steps 3 and 4 should match its keys or commands. I would update this page on request, or Codex can edit it during integration.
- Please confirm the file transfer path for step 9 and whether a simulated crash is wanted on hardware.
- No guest slot was used and nothing outside the claimed files changed.

## State and review

- **State** · Ready for review. Committed locally on `h01/qualification-checklist`, not pushed.
- **Next safe action** · Review the procedure against Codex's live hardware integration. Fill a copy of the sheet only during a physical run.
- **Released** · No resources were reserved.
- **Reviewer** · Pending.

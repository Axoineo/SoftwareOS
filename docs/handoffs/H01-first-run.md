<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# H01 first physical run and window buttons

**24 December 2026** · Opus on `live/first-run` from `origin/main` `6dc48a6`, in the worktree `/home/alice/softwareos-opus-first-run`. The maintainer ran the H01 image on a real PC, asked to check the evidence first and then to fix what it showed. **No second reviewer has looked at this work.** H01 stays open.

## Result of the run

The [result sheet](../hardware/h01-2026-12-24.md) has every value from the 26 photos. USB start, both GPUs, the monitor's hotplug and both file workflows passed. The verdict is "not qualified yet", because the mouse could not close, move or resize a window and three checks were not fully recorded. The sheet lists [what is left](../hardware/h01-2026-12-24.md#what-is-left). It fits into one short run with the next image.

## Window buttons

| | |
| --- | --- |
| Problem | No title bar reacted to the mouse, in any application. A second window, such as Blender's render, stayed open. |
| Cause | [`rc.xml`](../../tests/graphics/rc.xml) had one mouse rule. In labwc one rule of our own turns off all default mouse rules. The same holds for shortcuts. |
| Why no test saw it | Every guest runner used the keyboard only |
| Fix | The file lists each button, drag and shortcut a person needs. The maintainer wants Alt+Tab for switching windows, so it stays. The minimize button is gone, because without a taskbar a minimized window looks lost. labwc's own menu and program shortcuts stay off. |
| New test | `make vm-windows` uses a virtual mouse on every application of the live profile. Nine unit tests check the rules without a guest. |

## Evidence

All guests used the tested image `d276144e…` with KVM, one at a time. The repaired session program `190e612e…` was placed over the old one by an overlay disk. Logs are in the worktree's private `out/windows/`.

| Run | Program | Result |
| --- | --- | --- |
| `run-39golv64`, Blender | As tested on the PC | Failed at "second window closed", like the PC |
| `run-0xi861y0`, Wireshark | As tested on the PC | Failed at "second window closed", like the PC |
| `run-bfrhpmzb`, both | Repaired | Passed: open a second window, Alt+Tab, close it with the button, double click, maximize, move, resize, close the main window, return to the selector |
| `run-vaujv1wf`, Blender | Repaired | Passed: Alt+Shift+Tab, a click raises a window, Alt+F4 closes one. A single run with a private script, not part of `make vm-windows`. |

Earlier runs of the new test stopped twice because of the test itself. Blender's message about Vulkan needed a second Escape, and a button under the pointer changes its colour, so the bar measured too short. Both are fixed in the test.

**Tests** — All parts of `make check` passed, with 786 Python tests, 1 opt-in skip and 56 Rust tests. The independent checks passed. `make graphics-test` passed its twelve starts with the new rules. REUSE lint passed for 290 files. Logs are in `out/windows/checks/`.

## Design for the next steps

The maintainer also asked for a quiet start with logos, a network and software from the internet, and wanted these compared with the plan before any code. The [proposal](../proposals/first-run.md) does that. It contains measurements and no product code.

## What the runs do not show

- No image contains the repaired program yet, and no PC has run it.
- The guests closed the windows that Ctrl+O opens. Blender's render window has the same title bar but was not tried.
- Guests render in software.
- In Wireshark, Alt+Tab was not expected to leave the open file dialog, because a dialog that needs an answer keeps the focus.

## Next safe action

1. The maintainer answers the [five decisions](../proposals/first-run.md#decisions-for-the-maintainer).
2. Build the next private image with this fix, and with the quiet start if approved. Run its inspection, `make vm-hardware`, `make vm-windows` and `make smoke`.
3. The maintainer does the short second run on the PC.

**Released** · The guest slot is free. The photos went to the desktop's trash at the maintainer's request, after the sheet had been checked against them. The tested image stays in this worktree's private `out/iso/`, as the baseline for measuring the next start.

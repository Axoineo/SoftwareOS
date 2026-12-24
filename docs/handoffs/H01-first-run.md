<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# H01 first physical run, window buttons, own profile and text screens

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

The maintainer also asked for a quiet start with logos, a network and software from the internet, and wanted these compared with the plan before any code. The [proposal](../proposals/first-run.md) does that. They then chose the recommended route and asked for the parts below.

## Text screens, name and start

| Part | What changed |
| --- | --- |
| [Start screen](../../crates/selector/src/main.rs) | Arrow keys and one Enter in place of a number, Enter and another Enter. Letters act at once. Title bar, highlighted line, details below it. The last row shows the keys with arrow signs and a box with the key for the next step. No new crate. |
| [Software list](../../crates/selector/examples/software/list.rs) | Search, one primary application, more optional ones, sizes with shared libraries counted once, a reason for what cannot run. Tab leads to a page with everything that was chosen, and Enter confirms there. **Only a trial.** No image contains it, and it downloads nothing. |
| Name | SoftwareOS wherever a person looks, with one file in each place. The [proposal](../proposals/first-run.md#name) lists the places. |
| [Live profile](../../profiles/live/) | A complete profile of our own. Before, the builder copied Archiso's example and edited it. Now the boot menu, the definition of the medium and `os-release` are our own files, and Arch's record and logos are never installed. `syslinux` left the package list, because the medium starts on UEFI PCs only. |
| Start | The first entry of the boot menu is quiet and runs from the stick. It starts after 5 seconds in place of 15. Two more entries show the messages or copy the system into memory. The builder marks two caches as current, so a start no longer builds them again. |

**The maintainer's rule for this work**: no duplicates, and nothing glued on top of Arch. Where SoftwareOS has its own part, Arch's part leaves.

**U01's keys changed**, so the guest tests of U01, D03, I01 and I02 drive the selector with arrow keys now. One Enter starts an application, so keys pressed while the system starts or while an application is open are dropped.

### Evidence for these parts

The trial image `3ea12dc5…` of 25 December has the code of commit `9f72ef3` with the marks for the ready caches. It lacks the four Vulkan drivers, because their packages are on a disk that is not open. All guests used KVM, one at a time. Logs are in the worktree's private `out/choose/sequence/` and `out/trial/out/`.

| Check | Result |
| --- | --- |
| Checksums and inspection | Passed inventory, repository, live root and security checks |
| Every file name against the tested image | None added, 281 gone. 234 belong to `syslinux` and 38 to the four drivers. The other 9 are Arch's name files and logos and a link for the time zone. The list comes from an earlier trial image. |
| "SoftwareOS", the quiet start | "Starting SoftwareOS...", then the start screen 6.9 s after Enter in the boot menu, without a limit for the drive. The image before, without the marks, took 8.2 s. One run each. No screen names Arch. |
| "SoftwareOS with messages" | Every message appears, then the selector |
| Ready caches, with the marks added to an older image through the guest's overlay | The selector logs in after 6.6 s in place of 18.8 s with the drive at 27 MiB/s, and after 5.9 s in place of 8.7 s without a limit. One run each. The skipped work had written the same two files again, byte for byte, and no accounts. |
| `make vm-hardware` | Passed, `run-ittr2mrn`: every key of the menu, the graphics check, the report and the display watch. At 1280x800 the report fits on one page, so only unit tests turn its pages. A first run, `run-fd61ih3v`, stopped at a correct start screen, because this test read it in a mode of its own that skipped the list. It now reads it like every other screen. |
| `make vm-hardening` | Passed, `run-qob6ve1j`: the live system, a missing medium, a requested shell and the emergency mode |
| `make vm-windows` | Passed in Blender and Wireshark, `run-tdiaxyl8`. The image contains the repaired window buttons. |
| `make smoke` | Passed, `run-7bbh9v_o`: 22 launches with 20 switches and one interrupted launch, every file intact. A run on the image before, `run-naoop799`, stopped at launch 20. Blender's message about the missing Vulkan came after the project and took the key that closes Blender. The test now closes the message first, and a guest with this order on purpose passed. |
| `make login-image` and `make vm-state` | Passed, `run-l8ia3fhm`: two independent installations with login, saved preferences and recovery |
| `make vm-recovery` | Passed all nine cases, `recovery-i246qzs_`, among them a damaged system, boot file and home, an ended login, a start as an NVMe, SATA and USB disk and a second SoftwareOS disk |

**Tests** — All parts of `make check` passed, with 789 Python tests, 1 opt-in skip, 77 Rust tests and 1 ignored. The independent checks passed. `make graphics-test` passed its twelve starts. REUSE lint passed for 297 files. The first of the two large commits also passes its Python tests alone.

## What the runs do not show

- No PC has run any of this. The trial image has the repaired window buttons, but neither the four Vulkan drivers nor the marks for the ready caches. The image for the PC will be the first one with both.
- Ventoy, which started the first run, was not tried with the new boot menu. Its source looks for a line that begins with `initrd` and a plain path. The new menu has exactly one. It does not depend on the folder's name.
- "SoftwareOS in memory" was not started.
- The guests closed the windows that Ctrl+O opens. Blender's render window has the same title bar but was not tried.
- Guests render in software.
- In Wireshark, Alt+Tab was not expected to leave the open file dialog, because a dialog that needs an answer keeps the focus.

## Next safe action

1. The maintainer opens the Storage disk. The four Vulkan packages of the lock are only there.
2. Build the image for the PC from this branch with `make hardware-iso`. Run its inspection, `make vm-hardware`, `make vm-windows` and `make smoke`.
3. The maintainer does the short second run on the PC, with the entries "SoftwareOS" and "SoftwareOS with messages".
4. The [open decisions](../proposals/first-run.md#decisions) are downloads. Each needs a yes of its own.

**Released** · The guest slot is free. The photos went to the desktop's trash at the maintainer's request, after the sheet had been checked against them. The tested image stays in this worktree's private `out/iso/`, as the baseline for measuring the next start.

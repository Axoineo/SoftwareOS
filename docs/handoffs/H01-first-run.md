<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# H01 first physical run, window buttons, own profile, text screens and start picture

**24 and 25 December 2026** · Opus on `live/first-run` from `origin/main` `6dc48a6`, in the worktree `/home/alice/softwareos-opus-first-run`. The maintainer ran the H01 image on a real PC, asked to check the evidence first and then to fix what it showed. **No second reviewer has looked at this work.** H01 stays open.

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

## Start picture

On 25 December the maintainer approved the download of Plymouth, 1.1 MB from Arch's server. Its signature and checksum passed. It is the only new package. The lock already had everything it needs, and the other 502 packages are unchanged.

| Part | What changed |
| --- | --- |
| [Theme](../../profiles/live/airootfs/usr/share/plymouth/themes/softwareos/softwareos.plymouth) | The PC maker's logo where the firmware shows it, a loading circle and the SoftwareOS logo. A PC without a logo of its own shows our emblem. The builder takes the circle from the verified package. None of the package's themes is installed. |
| [Start file](../../profiles/live/airootfs/etc/initcpio/install/plymouth) | Our own list of what Plymouth needs there. The package's list asks for Arch's logo and adds every keyboard layout and three fonts. The start file grows from 39.0 to 39.7 MB. |
| Errors | The recovery text ends the picture first. The [restart prompt](../../profiles/live/airootfs/usr/lib/softwareos/recovery) names the service that failed. A kernel stop shows the kernel's own screen. The hardware report lists every service that failed without stopping the start. |
| Slow start | A [timer](../../profiles/live/airootfs/usr/lib/systemd/system/softwareos-slow-start.timer) writes one line under the circle after a minute |
| End of the picture | Plymouth asks systemd for its messages and stops them only when the picture is already gone. In 4 of 11 provoked starts, lines like "[ OK ] Finished ..." flashed up before the start screen. A [setting](../../profiles/live/airootfs/usr/lib/systemd/system/plymouth-quit.service.d/softwareos.conf) now stops them first, and 11 provoked starts with it showed none. |
| Other entries | "SoftwareOS with messages" and "SoftwareOS in memory" start without the picture. They are the way back if it fails on a PC. |
| Installed disk | Has no picture yet. The [builder](../../build/installed.py) turns it off there. |
| New test | `make vm-start` has a case for every row of the [table](../proposals/first-run.md#start). It compares the screen itself, because Plymouth shows messages in place of the picture once a serial console is on the kernel line. |

**Two known limits.** Behind Esc every message appears twice once the graphics driver has loaded, because Plymouth counts the firmware's screen and the driver's as two. Its other view for messages avoids that, but it needs 1.6 MB more in the start file and shows systemd's control characters, so it stays off. An Esc in the first second or two only stops the circle, because the start file has no messages yet. They follow as soon as the system has some.

## Evidence for these parts

The trial image `1a34b315…` of 25 December has the code of commit `5072f6d`. It lacks the four Vulkan drivers, because their packages are on a disk that is not open. All guests used KVM, one at a time. Logs are in the worktree's private `out/start/`, `out/choose/` and `out/trial/out/`.

| Check | Result |
| --- | --- |
| Checksums and inspection | Passed inventory, repository, live root, start picture and security checks |
| `make vm-start` | Passed all eight cases, `run-cddf7vbc`: a normal start, a PC without a logo, the entry with messages, a start of more than a minute with Esc, a missing medium, a required and another service that fail, and a stopped kernel. The picture also appears at shutdown. In that run the entry with messages took 20 s, because the test took screenshots without a pause. With a pause it took 5.2 s, `run-b1w7exde`. The two cases that watch for flashing lines at the end of the picture passed twice more. |
| Cost of the picture | 0.06 s. With the drive at 27 MiB/s, like the USB stick, the selector logs in 4.56 s after the kernel starts, and 4.50 s without the picture. Medians of four starts each, turn by turn. |
| From Enter in the boot menu to the start screen | 4.6 to 5.4 s with the picture in five starts, 5.2 and 5.3 s with messages in two, without a limit for the drive. Only the messages name Arch. |
| Ready caches, measured on an older image through the guest's overlay | The selector logs in after 6.6 s in place of 18.8 s with the drive at 27 MiB/s, and after 5.9 s in place of 8.7 s without a limit. One run each. The skipped work had written the same two files again, byte for byte, and no accounts. |
| `make vm-hardware` | Passed, `run-_xqpcpyf`: every key of the menu, the graphics check, the report and the display watch. At 1280x800 the report fits on one page, so only unit tests turn its pages. |
| `make vm-hardening` | Passed, `run-encczjg6`: the live system, a missing medium, a requested shell and the emergency mode |
| `make vm-windows` | Passed in Blender and Wireshark, `run-h7u74i50`. The image contains the repaired window buttons. |
| `make smoke` | Passed, `run-hfqs5lwv`: 22 launches with 20 switches and one interrupted launch, every file intact. On an older image, `run-naoop799`, it had stopped at launch 20. Blender's message about the missing Vulkan came after the project and took the key that closes Blender. The test now closes the message first. |
| `make login-image` and `make vm-state` | Passed, `run-pqv1j_ot`: two independent installations with login, saved preferences and recovery |
| `make vm-recovery` | Passed all nine cases, `recovery-_784eqtp`, among them a damaged system, boot file and home, an ended login, a start as an NVMe, SATA and USB disk and a second SoftwareOS disk |

The files of the own profile were compared with the tested image on an earlier trial image. None was added and 281 are gone: 234 of `syslinux`, 38 of the four drivers and 9 with Arch's name, its logos and a link for the time zone.

**Tests** — All parts of `make check` passed, with 801 Python tests, 1 opt-in skip, 77 Rust tests and 1 ignored. The independent checks passed. `make graphics-test` passed its twelve starts. REUSE lint passed for 306 files.

## What the runs do not show

- No PC has run any of this. The trial image has no Vulkan drivers for a real graphics card. The image for the PC will be the first one with everything.
- The picture starts on the firmware's screen and moves to the graphics driver's. A guest shows one broken frame at that moment, for about 20 ms. The test PC has an NVIDIA card with the nouveau driver, and only a start there can show how it looks.
- A guest shows the logo of its own firmware. HP's logo has not been seen in the picture.
- Ventoy, which started the first run, was not tried with the new boot menu. Its source looks for a line that begins with `initrd` and a plain path. The new menu has exactly one. It does not depend on the folder's name.
- "SoftwareOS in memory" was not started.
- The guests closed the windows that Ctrl+O opens. Blender's render window has the same title bar but was not tried.
- Guests render in software.
- In Wireshark, Alt+Tab was not expected to leave the open file dialog, because a dialog that needs an answer keeps the focus.

## Next safe action

1. The maintainer opens the Storage disk. The four Vulkan packages of the lock are only there.
2. Build the image for the PC from this branch with `make hardware-iso`. Run its inspection, `make vm-start`, `make vm-hardware`, `make vm-windows` and `make smoke`. Hiding the boot menu fits in before it, because it is the last open part of a quiet start.
3. The maintainer does the short second run on the PC, with the entries "SoftwareOS" and "SoftwareOS with messages".
4. The [open decisions](../proposals/first-run.md#decisions) are downloads. Each needs a yes of its own.

**Released** · The guest slot is free. The photos went to the desktop's trash at the maintainer's request, after the sheet had been checked against them. The tested image stays in this worktree's private `out/iso/`, as the baseline for measuring the next start.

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
| [Software list](../../crates/selector/examples/software/list.rs) | Search, one primary application, more optional ones, sizes with shared libraries counted once, a reason for what cannot run. Tab leads to a page with everything that was chosen, and Enter confirms there. **Only a trial.** No image contains it, and it downloads nothing. On an 80x25 screen that page has room for 16 applications and only counts the others, so it has to scroll before real use. |
| Name | SoftwareOS wherever a person looks, with one file in each place. The [proposal](../proposals/first-run.md#name) lists the places. |
| [Live profile](../../profiles/live/) | A complete profile of our own. Before, the builder copied Archiso's example and edited it. Now the boot menu, the definition of the medium and `os-release` are our own files, and Arch's record and logos are never installed. `syslinux` left the package list, because the medium starts on UEFI PCs only. |
| Start | The first entry of the boot menu is quiet and runs from the stick. The menu is [hidden](#hidden-boot-menu). Two more entries show the messages or copy the system into memory. The builder marks two caches as current, so a start no longer builds them again. |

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

## Hidden boot menu

The first entry starts by itself after 3 seconds in place of Archiso's 15. Until then Esc opens the menu.

Hiding it alone was not enough. `mkarchiso` writes a loader that reads the menu with GRUB's `configfile`. A guest showed what that does: the screen went black for 5 seconds between the firmware's logo and the picture, and a second Esc left the menu for GRUB's `grub>` command line. The [worker](../../build/worker.sh) now puts `source` in its place, in the unpacked copy of the tool and next to the edit it already makes to `pacstrap`. The logo then stays from the firmware to the picture, and the menu stays open however often someone presses Esc. A kernel file that is missing still brings GRUB's error and then the menu. That was tried with a changed copy of the image.

The build stops if Archiso changes that line. The inspection reads both loaders of the finished image. In `make vm-start` the normal case presses no key and fails if the logo goes away before the picture. The other cases open the menu with several Esc.

## Evidence for these parts

The image for the PC, `5e3adde0…` of 25 December, has the code of commit `c87be7b` and everything the lock names, with the four Vulkan drivers. Its two files for the applications are the ones that passed their check on 24 December. All guests used KVM, one at a time. Logs are in the worktree's private `out/choose/pc/` and in the folder of each runner.

| Check | Result |
| --- | --- |
| Checksums and inspection | Passed inventory, repository, live root, start picture, loader and security checks |
| `make vm-start` | Passed all eight cases, `run-dopk6or3`: a normal start without a key, the entry with messages, a PC without a logo, a start of more than a minute with Esc, a missing medium, a required and another service that fail, and a stopped kernel. The start screen appeared 8.6 s after the firmware had started the loader, with the 3 s in which Esc opens the menu. The picture also appears at shutdown. |
| Its first run on this image, `run-wt_4cgon` | Seven cases passed. One failed because the test took stripes for text. QEMU's log of the guest's graphics card shows it switched off for 24 ms while its driver takes over, and the caught screen falls into that time. All its 800 lines are the same, which no text has, so the test now counts such a screen as empty. |
| `make vm-hardware` | Passed, `run-xhw5_71t`: every key of the menu, the graphics check, the report and the display watch. At 1280x800 the report fits on one page, so only unit tests turn its pages. |
| `make vm-hardening` | Passed, `run-nzw371cz`: the live system, a missing medium, a requested shell and the emergency mode |
| `make vm-windows` | Passed in Blender and Wireshark, `run-za8u2qkt`: open a second window, Alt+Tab, close it with the button, double click, maximize, move, resize, close the main window and return to the start screen |
| A start through Ventoy | Passed with both entries. The maintainer's stick has Ventoy 1.1.19. Its boot partition was opened read-only, and its files went onto a virtual USB stick beside this image. Without a key the picture appeared 7.1 s after the choice in Ventoy's menu, and the start screen after 12.1 s. Until the picture the screen is black with a cursor. With Esc once a second the hidden menu opened, and "SoftwareOS with messages" reached the start screen. |
| Steps for the PC | Tried what no other test covers, `run-6mhnywaf` and `run-d9_ef9_v`: Blender's list of seven objects with Ctrl+Space, and in Wireshark the bytes of frames 2 and 3 and the filter. Wireshark's first window cuts the bytes off, so the steps now ask to maximize it. |
| `make smoke` | Passed, `run-v9rmxsg4`: 20 switches between Blender and Wireshark, an interrupted start, the saved files and the return to the start screen. An earlier run, `run-3n06rgg9`, was stopped on purpose at its fifth start. |
| `make login-image` and `make vm-state` | Passed, `build-ipc64dt2` and `run-as29wl1c`: two independent installations, each with a new account, a refused wrong password, a login, and preferences and a project that were still there after a restart |
| `make vm-recovery` | Passed all nine cases, `recovery-fj9ogrp3`, among them a damaged system, boot file and home, an ended login, a start as an NVMe, SATA and USB disk and a second SoftwareOS disk |

These were measured on trial images without the drivers:

| Measurement | Result |
| --- | --- |
| Cost of the picture | 0.06 s. With the drive at 27 MiB/s, like the USB stick, the selector logs in 4.56 s after the kernel starts, and 4.50 s without the picture. Medians of four starts each, turn by turn. |
| Ready caches, through the guest's overlay | The selector logs in after 6.6 s in place of 18.8 s with the drive at 27 MiB/s, and after 5.9 s in place of 8.7 s without a limit. One run each. The skipped work had written the same two files again, byte for byte, and no accounts. |

The files of the own profile were compared with the tested image on an earlier trial image. None was added and 281 are gone: 234 of `syslinux`, 38 of the four drivers and 9 with Arch's name, its logos and a link for the time zone.

**Tests** — All parts of `make check` passed, with 806 Python tests, 1 opt-in skip, 77 Rust tests and 1 ignored. The independent checks passed. `make graphics-test` passed its twelve starts. REUSE lint passed for 306 files. The Python tests also passed without the Arch, QEMU and OCR programs, as on GitHub's machine. Two more were skipped there, because they need `bsdtar`.

## What the runs do not show

- No PC has run any of this.
- The picture starts on the firmware's screen and moves to the graphics driver's. A guest's card is off for 24 ms at that moment and shows stripes. The test PC has an NVIDIA card with the nouveau driver, and only a start there can show how it looks.
- A guest shows the logo of its own firmware. HP's logo has not been seen in the picture.
- Ventoy started this image from a virtual stick, with OVMF and a fast drive. The real stick, the PC's firmware and its speed are open. With QEMU's `VGA` card Ventoy leaves a screen of 8x32 pixels, with the image of the first run as well, so those guests had `bochs-display` in its place. On the PC the lines of Ventoy and Archiso were readable in the first run.
- The guests have UEFI firmware for 64-bit processors. The loader for 32-bit firmware was read but not started.
- "SoftwareOS in memory" was not started.
- The guests closed the windows that Ctrl+O opens. Blender's render window has the same title bar but was not tried.
- Guests render in software.
- In Wireshark, Alt+Tab was not expected to leave the open file dialog, because a dialog that needs an answer keeps the focus.

## Next safe action

1. The maintainer does the short second run on the PC. With their yes, `5e3adde0…` replaces the first image on their USB stick, after the copy has been read back and compared. The run uses the entries "SoftwareOS" and "SoftwareOS with messages". It covers what the [result sheet](../hardware/h01-2026-12-24.md#what-is-left) leaves open.
2. With the maintainer's yes, push `live/first-run` and open a pull request.
3. The [open decisions](../proposals/first-run.md#decisions) are downloads. Each needs a yes of its own.

**Released** · The guest slot is free. The photos went to the desktop's trash at the maintainer's request, after the sheet had been checked against them. The image of the first run stays in this worktree's private `out/iso/`, as the baseline for measuring the next start.

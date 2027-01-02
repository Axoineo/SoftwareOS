<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# SoftwareOS's own image, key box and second physical run

**25 December 2026** · Opus on `live/own-names` from `origin/main` `c28dd52`, in the worktree `/home/alice/softwareos-opus-first-run`. After the second run on the PC the maintainer asked for three things: a key box in the middle that does not look selected, no entry "SoftwareOS with messages", and no trace of Arch anywhere a person can look, as far as that is possible. **No second reviewer has looked at this work.** The new image has started on the maintainer's PC.

## What changed

| Part | Before | Now |
| --- | --- | --- |
| [Result sheet](../hardware/h01-2026-12-25.md) | The second run was not recorded | Filled in from 11 photos and a video. H01 is done, and the README counts 16 of 26 tickets. |
| [Key box](../../crates/selector/src/terminal.rs) | At the right edge, in the color of a selected line | In the middle, in brackets, bright and without a color behind it. The start screen, the hardware report and the trial list share it. |
| [Builder](../../build/worker.sh) | Archiso's `mkarchiso` with a patched line and pacstrap with another one | Our own steps with the tools that every distribution uses. See [ADR 0012](../adr/0012.md). |
| [Start file](../../profiles/live/start/hooks/softwareos-iso) | Archiso's hook and a second one of ours for the restart prompt | One hook of our own. It names SoftwareOS and says what a person can do when the medium is missing, damaged or cannot be read. |
| [Boot menu](../../profiles/live/grub/grub.cfg) | Entries with messages and for a copy in memory | "SoftwareOS (safe graphics)", firmware settings, restart, shut down |
| Loader | 8.2 MB with every part of GRUB and Arch's line in its version list | 1.8 MB with the parts that our two files use |
| Stock image of B01 | `build/bootstrap` built Archiso's own image as a control, and the [boot helper](../../tests/vm/boot.py) knew two menus | Gone. The helper knows SoftwareOS's menu only. |
| Kernel and start file tools | In the image, with their scripts | Only in the builder. Three Plymouth plugins for other pictures are gone too. |
| Package manager | In the image, with its keys, hooks and database | Only in the builder. The system has a [list of packages](../../crates/catalog/src/lib.rs), and the full database is saved beside the ISO. |
| Names | 621 files named Arch, programs included | Now 315 do, and only through a version, an address for bug reports or a note of the compiler inside a program. No file name and no text says Arch Linux, Archiso or pacman, apart from license notices and one quoted address in a file of Blender. The [audit](../../tests/build/audit_live.py) reads every file name and text and fails on a new one. |
| [Installed disk](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/build/installed.py) | Moved the package database and mounted it read-only | Needs neither. Its start file is made with the builder's tools, which lie below the system in a sandbox. |

The [ADR](../adr/0012.md#names-that-stay) lists the names that stay and why. The main one is the kernel's release, `7.3.8-arch1-1`, which an application can show in its window about itself.

## Found on the way

- Some packages rely on programs that they do not name as dependencies. Without `grep`, `find` and `vercmp`, install scripts of systemd, fontconfig and dconf skipped steps and pacman went on. The builder gives these programs to the scripts and stops when one reports a missing command.
- 22 packages keep their license notice only among their documentation. The image leaves the documentation out but keeps all 161 notices in it.
- GRUB's package states a wrong number in the list that Secure Boot's shim reads. The loaders carry no such list, because nothing signs them yet.

## What other work relies on

| Interface | Before | Now |
| --- | --- | --- |
| Versions of the packages in a running system | pacman's records in `/var/lib/pacman/local` | `/usr/share/softwareos/packages`, one line for each package |
| Complete records of an image | In the image | `database.tar.zst` beside it |
| System file on the medium | `softwareos/x86_64/airootfs.erofs` | `softwareos/system.erofs` |
| Options on the kernel line | `archisosearchuuid` and `cow_label` | `softwareos.medium` and `softwareos.changes`, both set by the menu or a test |
| Lock | `live` for a package of the system, all others only for the builder | `live` for the system, `tool` for the builder. A package can have both. |
| Files of the live system | `profiles/live/airootfs` | `profiles/live/system`, and `profiles/live/start` for the start file |

Scripts that run in the system find fewer programs there: `grep`, `gawk`, `diffutils` and `ip` are gone. The probe of `make vm-hardening` is Python for that reason.

## Evidence

The image is `c0c56418…` of 25 December, built from the code of commit `2c21cf7` with the four Vulkan drivers. All guests used KVM, one at a time. Logs are in the worktree's private `out/choose/pc/` and in the folder of each runner.

| Check | Result |
| --- | --- |
| Checksums and inspection | Passed inventory, repository, medium, live root, start file, start picture and security checks |
| `make vm-start` | Passed all eight cases, `run-9f3v2inw`: a normal start without a key, safe graphics with the start screen, the graphics check and an application, a PC without a logo, a start of more than a minute with Esc, a missing medium, a required and another service that fail, and a stopped kernel |
| Start time | Measured on the build before this one, `702ce1d3…`, which still had the unused tools that commit `2c21cf7` removed. Four starts of it and of the second run's image without a key, turn by turn. The start screen appears 9.0 s after the firmware has started the loader, in place of 10.4 s, with the 3 s in which Esc opens the menu. These are medians, and the new build was sooner in every pair. |
| `make vm` | Passed, `run-cdiosv9r`. In the try before it, `run-2mro768w`, the guest's firmware stood still before it read the medium. That also happened with earlier images. |
| `make vm-hardware` | Passed, `run-twdqfnb4`: every key of the menu, the graphics check, the report and the display watch |
| `make vm-hardening` | Passed, `run-uxq4lwdd`: the live system, a missing medium, a requested shell and the emergency mode |
| `make vm-windows` | Passed in Blender and Wireshark, `run-z48ji62_`: open a second window, Alt+Tab, close it with the button, double click, maximize, move, resize, close the main window and return to the start screen |
| Names | 315 files name Arch, 161 of them only because of the two applications. They do so inside programs, with four exceptions among the texts: two license notices, a web address in a script of Blender, and Perl's note about the PC that built it. The [ADR](../adr/0012.md#names-that-stay) has the list. Wireshark's window about itself shows `Linux 7.3.8-arch1-1` at its end, `run-0igmexeo`. |
| A start through Ventoy | Passed three times without a key and once with Esc, on a virtual USB stick with the boot files of the maintainer's Ventoy 1.1.19. Esc opened the menu with the entry for safe graphics, and that entry reached the start screen. The image of the second run started in between for comparison. Test data was being copied at the same time, so these runs say nothing about speed. |
| Steps for the PC | Tried what no other test covers, `run-2n1dxdzl`: Blender's list of seven objects with Ctrl+Space, and in Wireshark the bytes of frames 2 and 3 and the filter |
| `make smoke` | Passed, `run-tnu9xtlz`: 20 switches between Blender and Wireshark, an interrupted start, the saved files and the return to the start screen |
| `make login-image` and `make vm-state` | Passed, `build-g6g9tlqe` and `run-2d57f8sl`: two independent installations, each with a new account, a refused wrong password, a login, and preferences and a project that were still there after a restart |
| `make vm-recovery` | Passed all nine cases, `recovery-k7iz6kiw`, among them a damaged system, boot file and home, an ended login, a start as an NVMe, SATA and USB disk and a second SoftwareOS disk |

**Tests** — All parts of `make check` passed, with 813 Python tests, 1 opt-in skip and 77 Rust tests. The independent checks passed. `make graphics-test` passed its twelve starts, and REUSE lint passed for 309 files.

## What the runs do not show

- **The PC has run only a part.** In the [third run](../hardware/h01-2026-12-25.md#third-run-with-softwareoss-own-image) the image started through Ventoy without a key, and its hardware report passed. The menu with Esc, safe graphics and the applications have run only in guests.
- On the PC's NVIDIA T400 the screen is black for 5.4 s between the start picture and the start screen.
- The loader for 32-bit firmware was built and read but not started.
- Guests render in software.
- An installed disk starts without a picture and with systemd's messages, as before.
- Version names of the kernel, systemd and Mesa still say `arch`. See the [ADR](../adr/0012.md#names-that-stay).

## Next safe action

1. The maintainer merges [GetSoftwareOS/SoftwareOS#37](https://github.com/GetSoftwareOS/SoftwareOS/pull/37).
2. One rule for the keys on all text screens, and the cause of the black screen on the T400.
3. Then the [open decisions](../proposals/first-run.md#decisions), step 3 first. Each download needs a yes of its own.

**Reviewer** · None yet. **Released** · The guest slot is free.

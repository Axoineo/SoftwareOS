<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# SoftwareOS's own image, key box and second physical run

**25 December 2026** · Opus on `live/own-names` from `origin/main` `c28dd52`, in the worktree `/home/alice/softwareos-opus-first-run`. After the second run on the PC the maintainer asked for three things: a key box in the middle that does not look selected, no entry "SoftwareOS with messages", and no trace of Arch anywhere a person can look, as far as that is possible. **No second reviewer has looked at this work, and no PC has run the new image.**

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
| Package manager | In the image, with its keys, hooks and database | Only in the builder. The system has a [list of packages](../../crates/catalog/src/lib.rs), and the full database is saved beside the ISO. |
| Names | 621 files of 41 packages named Arch, programs included | No file name and no text does, apart from license notices and one quoted address in a file of Blender. The [audit](../../tests/build/audit_live.py) reads every file name and text and fails on a new one. |
| [Installed disk](../../build/installed.py) | Moved the package database and mounted it read-only | Needs neither. Its start file is made with the builder's tools, which lie below the system in a sandbox. |

The [ADR](../adr/0012.md#names-that-stay) lists the names that stay and why. The main one is the kernel's release, `7.3.8-arch1-1`, which an application can show in its window about itself.

## Found on the way

- Some packages rely on programs that they do not name as dependencies. Without `grep`, `find` and `vercmp`, install scripts of systemd, fontconfig and dconf skipped steps and pacman went on. The builder gives these programs to the scripts and stops when one reports a missing command.
- 22 packages keep their license notice only among their documentation. The image leaves the documentation out but keeps all 161 notices in it.
- GRUB's package states a wrong number in the list that Secure Boot's shim reads. The loaders carry no such list, because nothing signs them yet.

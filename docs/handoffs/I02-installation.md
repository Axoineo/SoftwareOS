<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Installation on a disk, sound and a terminal

**27 December 2026** · Opus on `i02/installed-software` from `origin/main` `5357657`, in the worktree `/home/alice/softwareos-opus-first-run`. The branch has ticket I02 and the [findings](../hardware/h01-2026-12-27.md#reported-afterwards) that the maintainer reported from the test PC on the same day. **No second reviewer has looked at this work, and nothing of it has run on a real PC.** No physical disk was written, and no disk of the computer was ever given to a guest.

## What changed

| Part | What it does |
| --- | --- |
| [Decision on the installation](../adr/0016.md) | Replaces ADR 0008 to 0010. One image, copied to the disk without a change. |
| [Installer's screens](../../crates/selector/src/disks.rs) and [service](../../crates/selector/src/bin/softwareos-installer.rs) | `I` on the start screen of a stick. The screens ask, and only the service can write. |
| [Sign-in](../../crates/selector/src/bin/softwareos-sign-in.rs) | Chooses the password at the first start from a disk and asks for it at every later one |
| [Start file](../../profiles/live/start/hooks/softwareos-iso) | Finds the system on a stick or on the disk that the firmware started from, and says in words why a start stops |
| [Boot file](../../build/uki.py) | Kernel, start file and root hash in one file, made together with the image |
| [Decision on sound and the terminal](../adr/0017.md) | PipeWire that only runs while something needs it, `S` for the output and the volume, the volume keys, and foot behind `T` |
| [Session](../../crates/selector/src/bin/softwareos-session.rs) | Starts an application with the words of its desktop file, tries again without the graphics card, brings a hidden window back, and says why an application did not open |
| [Builder](../../build/worker.sh) and [audit](../../tests/build/audit_live.py) | Compare every packed file. See the [reason](../adr/0012.md). |

D01's disk builder, D02's worker, D03's login and their tests are gone, because the new installation does the same work with one system in place of two.

## Evidence

@EVIDENCE@

## What the guests found

1. **13 damaged files in the public image**, silently, by an option of `mkfs.erofs`. No earlier test compared the finished image with the packages.
2. **The terminal opened the start screen inside itself**, because that is the login shell of the account. It now starts Bash.
3. **The last change of the volume was lost** when the Sound screen was left at once. The sound services now stay for 1.5 seconds longer, because WirePlumber saves with a delay.
4. **mpv only printed its help and ended.** Applications now start with the words of their desktop file.
5. **A failed command made the terminal look broken.** Foot ends with the status of the last command, and the start screen said "Terminal stopped with error 127".
6. **The installer could not read its own stick, in one start of several.** A stick shows its file system under two names, the whole stick and its first partition, and the kernel opens only one of them at a time. The installer took whichever name came first. It now opens the one that the start has used.
7. **The logo in the title bar disappeared** when the start picture ended after the start screen had loaded its font.

The maintainer saw that keys in two rows touched each other. They now have a small gap, without an empty row between them, see [ADR 0013](../adr/0013.md).

## Real applications from Flathub

13 applications were loaded to a private disk. In guests Firefox, Brave, Telegram, Obsidian, mpv, Kate, Okular, LibreOffice, Web and Text Editor opened from the start screen and closed. On a busy computer Text Editor needed more than 9 seconds the first time. These guests have no graphics card, so they say nothing about the `nouveau` driver of the test PC. Twelve real applications were also removed again, and the start screen no longer offered them.

In Flathub's list of 26 December the rules block ten terminals, Konsole, foot and Ptyxis among them, and name `T` as the way to a terminal. 2,563 of 3,477 applications can be chosen.

`flatpak install` by hand in the terminal works for the person's own software. The start screen offers it afterwards and starts it with the fixed rights of [ADR 0015](../adr/0015.md), also when the list would have blocked it. `flatpak run` in the terminal gives an application the rights that it asks for itself, as on any other system.

## Open

1. **A real disk.** Nothing has been written to one. The first one needs the maintainer's yes, by name. Neither disk of the test PC can be used, because both hold the maintainer's data.
2. **A second look.** Nobody but its author has read this branch or its results.
3. **The test PC.** Sound, the terminal, the second start of an application, the hidden window and the new keys have only run in guests. Firefox did not open there and the PC once stayed on after turning off. Both may come from the `nouveau` driver, and neither happened in a guest. The next run should turn the PC off three times after using an application, and then try "SoftwareOS (safe graphics)".
4. **Not built.** An installed system does not remember a Wi-Fi password, has only the US keyboard, does not encrypt the disk and has no key to turn the PC off from the start screen. It cannot share a disk with another system. Updates are R01 to R05.
5. **Small ones.** The first press of a volume key does nothing while no sound service runs. The sign-in does not say that Caps Lock is on. `systemctl --user` does not work in the terminal.

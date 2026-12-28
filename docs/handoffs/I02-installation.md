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
| [Decision on sound and the terminal](../adr/0017.md) | PipeWire that only runs while something needs it, `S` for the output and the volume, the volume keys, and a shell below the bar behind `T` |
| [Terminal](../../crates/selector/src/shell.rs) and its [settings](../../profiles/live/system/usr/share/softwareos/terminal.bash) | Run Bash on the console itself since 28 December. foot is no longer in the image. |
| [Session](../../crates/selector/src/bin/softwareos-session.rs) | Starts an application with the words of its desktop file, tries again without the graphics card, brings a hidden window back, and says why an application did not open |
| [Builder](../../build/worker.sh) and [audit](../../tests/build/audit_live.py) | Compare every packed file. See the [reason](../adr/0012.md). |

D01's disk builder, D02's worker, D03's login and their tests are gone, because the new installation does the same work with one system in place of two.

## Evidence

Both images come from the same lock and from commit `c5d1c10`. The public one is `66649945…` with 948 MB, and the private test image `24f68a28…` has 3,382 MB. Later commits change only tests and documents. All guests used KVM. Logs are in the worktree's private `out/i02/log/final/`.

| Check | Result |
| --- | --- |
| Checksums and inspection | Passed for both images |
| `make vm-installer`, all seven cases, public image | Passed, see the [record](../installation/deployment-record.md#what-was-checked) |
| Installation from a virtual Ventoy stick, public image | Passed with a private script, `ventoy-noj52aqa`. The maintainer's stick is made that way. The list shows the stick as a disk in use and offers only the other one. |
| `make vm-sound`, public image | Passed, `run-dcpiv5_v`. The sound card plays the test tone and a program of the terminal, and nothing while muted. The volume keys work and the volume stays. |
| `make vm-software`, public image | Passed, all four parts |
| `make vm-start`, test image | Passed, all eight cases in `run-q92a9mva`. The logo in the title bar is compared dot by dot, also on the public image. |
| `make vm-network`, test image | Passed: cable, Wi-Fi, cancel and no card |
| `make vm`, `make vm-hardening`, `make vm-windows`, test image | Passed, `run-g4y91qom`, `run-boa_14ir` and `run-fcg9vvoq`. A hidden window comes back in both applications. |
| `make vm-hardware`, test image | Passed, `run-kzlx0_ns` |
| `make smoke` and `make vm-performance`, test image | Passed, see the [performance run](../installation/performance-run.md) |
| `make check` in parts, the independent checks and REUSE lint | Passed, 638 Python tests with 1 skipped and 125 Rust tests |

**Repeated** — Seven tests failed at first because of the tests themselves. `vm-hardware` looked for words that this branch had changed. `vm-sound` read the letters of the keys, which the start screen now draws itself. The case `whole` could not find the second name of the stick. `vm-software` and the case `software` looked while the sound services were still stopping, which takes them 1.5 seconds. `smoke` took the crash that it causes itself for a failure, because the start screen names it in new words. `vm-performance` did not find the word "Type" on the sign-in screen, because the reader took it for "Tupe". It then looked for Wireshark's file at the wrong place of the installed disk. The private Ventoy script had time limits that were too short, and later read the picture at the wrong place. Each was corrected and ran again from its beginning. The computer was restarted once in between, and the test that this cut off ran again too.

## After the test PC, 28 December

The [run on the test PC](../hardware/h01-2026-12-28.md) led to changes, on `h01/run-2026-12-28`. The public image `7fadcd6a…` and the test image `ff2f5cb1…` have them. Neither has run on the test PC.

| Change | Result in guests |
| --- | --- |
| The terminal is a screen of SoftwareOS, without foot | Passed, `run-3lz258ra`. The bar stays after `clear` and after a reset of the console, `sudo` is explained, and nothing that was started stays behind. [ADR 0017](../adr/0017.md) has the memory. |
| A lost connection during a download | Passed, `run-_e6arqtv`. The size stays the same, no speed or time is promised, and the download goes on. |
| A list that waits for data says so | Passed, in the same run |
| The display check has a bar and can be canceled | Passed, `run-7zitxtnb` |
| Software that cannot be chosen | All 904 entries of Flathub's list of 26 December that are blocked have a reason, and the list shows it at once. Typing the next name after the space bar could take the last choice back, which is corrected and has a unit test. |
| The volume keys, now checked in an open application | Passed, `run-udhv45je` |
| Repeated on the public image | Inspection, software, sound, the logo and the case `whole` of the installation, `run-mbrlqhb2` |
| Repeated on the test image | Inspection, windows, network, hardware, start and hardening |

The other six installation cases, the virtual Ventoy stick and the performance run were not repeated. Two tests failed first because of the tests: the volume keys were pressed in the small window of the graphics check, which does not have them, and the network test was started on the image without applications.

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
3. **The test PC.** The [run of 28 December](../hardware/h01-2026-12-28.md) opened Firefox, the terminal and the sound page, and the maintainer heard sound. Open is the second start without the graphics card. The PC [did not turn off completely](../hardware/h01-2026-12-28.md#turning-off) the first time, and the cause is not known. "SoftwareOS (safe graphics)" is the next thing to try. The run also found no time zone and no way to open a downloaded file. A wrong progress after a lost connection, a list that seemed stuck and a display check without a way out are [changed and passed in guests](#after-the-test-pc-28-december).
4. **Not built.** An installed system does not remember a Wi-Fi password, has only the US keyboard, does not encrypt the disk and has no key to turn the PC off from the start screen. It cannot share a disk with another system. Updates are R01 to R05.
5. **Small ones.** The first press of a volume key does nothing while no sound service runs. The sign-in does not say that Caps Lock is on. `systemctl --user` does not work in the terminal.

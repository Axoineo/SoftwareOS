<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# One rule for the keys on every text screen

**25 December 2026** · Opus on `live/keys` from `origin/main` `5dea4c2`, in the worktree `/home/alice/softwareos-opus-first-run`. After the [third run on the PC](../hardware/h01-2026-12-25.md#third-run-with-softwareoss-own-image) the maintainer found the bracketed box out of place and asked for one arrangement that holds everywhere. **No second reviewer has looked at this work.** The PC has not run this image and does not need to for this change.

## What changed

| Part | Before | Now |
| --- | --- | --- |
| [Rule](../adr/0013.md) | Each screen named its keys in its own way | In the last row Esc leaves on the left, Enter goes on in the middle, and the arrows turn pages on the right. The other keys stand right above. A key that does nothing right now is not shown. |
| [Shared page](../../crates/selector/src/terminal.rs) | Drew the box and a line of keys | Draws both rows. A screen passes its keys and never places one itself. |
| [Start screen](../../crates/selector/src/main.rs) | `[ Press Enter to start ]` | `Enter Start` in the look of the other keys. After an error Enter tries again. |
| [Hardware report](../../crates/selector/src/hardware.rs) | Enter turned the page, and Q left as well | The arrow keys turn the pages and Esc leaves. The title has the number of the page. |
| [Trial software list](../../crates/selector/examples/software/list.rs) | Enter marked an entry and Tab went on | The space bar marks and Enter goes on, with the highlighted application if none is marked |
| Restart prompts | A sentence | `Enter Restart` in the same look, in the [start file](../../profiles/live/start/hooks/softwareos-iso) and the [recovery program](../../profiles/live/system/usr/lib/softwareos/recovery) |

## Evidence

The image is `7a3c5805…` of 25 December, built from commit `a3034aa` with the four Vulkan drivers. The guests ran with the tests of commit `a75c235`, which changes one expected phrase of a test and a link. All of them used KVM, one at a time. Logs are in the worktree's private `out/choose/pc/` and in the folder of each runner.

| Check | Result |
| --- | --- |
| Checksums and inspection | Passed |
| `make vm-start` | Passed all eight cases, `run-8kszl73c`. The first try, `run-aiiqs7ns`, failed in the case with a missing medium: the screen was right, but the test read "checksum" in the picture as "checksun". It now expects words that are read reliably. |
| `make vm-hardware` | Passed, `run-m0hgugbl`: every key of the start screen, the graphics check, the report and the display watch. The report has one page there and shows `Esc Exit` alone. |
| Pages of the report | A private script gave a guest a screen of 640 × 480, where the report has two pages. The first page showed only "Next page" and the second only "Previous page", and both keys worked, `pages-uhfpn2sl`. |
| `make vm-hardening` and `make vm` | Passed, `run-zoehzfjd` and `run-kcxuy8z8` |
| `make vm-windows` | Passed in Blender and Wireshark, `run-bu90efcz` |
| `make smoke` | Passed, `run-4ze6v6xg`: 20 switches between Blender and Wireshark, an interrupted start, the saved files and the return to the start screen |
| `make login-image` and `make vm-state` | Passed, `build-cxj36z0m` and `run-48ui9r8h`: two independent installations |
| `make vm-recovery` | Passed all nine cases, `recovery-o0mhpiph`. The restart prompt after a damaged home shows the new key, and Enter restarts the guest. |
| A start through Ventoy | Passed three times without a key and once with Esc, on a virtual USB stick |
| Names | 315 files name Arch, as many as in the image before |

**Tests** — All parts of `make check` passed, with 813 Python tests, 1 opt-in skip and 78 Rust tests. The independent checks and REUSE lint passed.

## What the runs do not show

- A report with three pages or more, where a page in the middle has both keys. The unit tests cover it.
- The software list in an image. It is still a trial that runs in a terminal and has no source of software.
- A restart prompt with its key in the middle. Shell code prints both prompts from the left edge, below their text.
- On the PC's NVIDIA T400 the screen is still black for 5.4 s between the start picture and the start screen. This work does not touch it.

## Next safe action

1. The maintainer decides about the push of `live/keys` and merges its pull request.
2. Flatpak and three applications from Flathub on the Storage disk: measure speed and memory. The maintainer has approved these downloads.
3. Then the network and the real list, as in the [open decisions](../proposals/first-run.md#decisions). Each other download needs a yes of its own.

**Reviewer** · None yet. **Released** · The guest slot is free.

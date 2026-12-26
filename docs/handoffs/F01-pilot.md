<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Flathub's applications against the image's own builds

**26 December 2026** · Opus on `f01/flatpak-pilot` from `origin/main` `5e8e3a3`, in the worktree `/home/alice/softwareos-opus-first-run`. The [design](../proposals/first-run.md#where-software-comes-from) set the limits before anything was loaded. **No second reviewer has looked at this work.** It changes documents only. Nothing of Flatpak is in an image, and ticket F01 stays open.

## Result

Flathub passes every limit except one part of memory: Wireshark. The recommendation is to go on with Flathub. The maintainer decides.

| Check | Limit | Image's own build | Flathub | |
| --- | --- | --- | --- | --- |
| Rendering time, P01 at 200 % and 64 samples, 4 each | 5 % | 24.71 s (24.48 to 24.86) | 25.68 s (25.59 to 25.72) | +3.9 % |
| Processor time of the same renders | | 93.7 s | 97.6 s | +4.2 % |
| Most memory of the same renders | 5 % | 389 MiB (388 to 398) | 395 MiB (395 to 396) | +1.5 % |
| Blender, first 3D view, warm, 5 each | 2 s | 1.18 s (1.17 to 1.18) | 2.66 s (2.63 to 2.71) | +1.5 s |
| Blender, first 3D view, cold, 3 each | 2 s | 4.41 s (4.41 to 4.53) | 5.94 s (5.88 to 5.96) | +1.5 s |
| Wireshark, first window, warm, 5 each | 2 s | 0.26 s (0.26 to 0.27) | 0.43 s (0.42 to 0.44) | +0.2 s |
| Wireshark, first window, cold, 3 each | 2 s | 1.24 s (1.22 to 1.25) | 2.14 s (2.12 to 2.21) | +0.9 s |
| Blender, memory while open, warm | | 527 MiB, 336 private | 505 MiB, 290 private | −4 % |
| Wireshark, memory while open, warm | 5 % | 172 MiB, 82 private | 226 MiB, 83 private | **+31 %, not met** |

Times and memory are medians with the range in brackets. Memory is the proportional share (PSS) of all processes of the application. Wireshark's private memory is the same in both. The difference lies in libraries that Flathub's build brings along and shares with nothing else.

**In a SoftwareOS guest**, memory of the whole system in MiB:

| | Start screen | Open | Most during A01 or A02 | After closing |
| --- | --- | --- | --- | --- |
| Blender, image | 242 | 959 | 1,032 | 315 |
| Blender, Flathub | 238 | 741 | 867 | 285 |
| Wireshark, image | 230 | 361 | 397 | 262 |
| Wireshark, Flathub | 236 | 381 | 399 | 268 |
| GIMP, Flathub | 235 | | 587 | 276 |

One run each. The guest has no graphics card, so Blender's numbers there say nothing about a PC.

| Check | Evidence |
| --- | --- |
| Files | A01 and A02 passed with Flathub's builds: open, save, close and reopen in the application's own dialogs, and a render of the reopened project |
| Session | After closing, no process and no scope of the application was left, in the guest and on the PC |
| Forced stop | On the PC with Wireshark: nothing left with `--die-with-parent`, three processes left without it |
| No network | The guest has no network device, and the applications were on a disk from before its start |
| GIMP with fewer rights | `--nodevice=all --device=dri --nofilesystem=host`. It opened a PNG file, filled it and exported it. The exported file was read back and has the new color. |
| Interrupted download | Flatpak was killed while it loaded GNOME's runtime. All 15 finished parts were still listed, and Blender answered with its version. The second attempt skipped Blender and loaded 764 MB for the rest. After it `flatpak repair --dry-run` went through every part and found no damage. |
| Full disk | In 30 MB, a second part of 28 MB was refused before it loaded. The first part passed `ostree fsck`. |

## What was compared

- **Flathub.** Blender 5.3.0 (`3e510e350730`), Wireshark 5.0.0 (`7f028f52c025`) and GIMP 3.2.8 (`01eacaf5a764`), with Mesa 26.2.8. With their three runtimes they take 5.1 GB.
- **Image.** Blender 5.3.1, Wireshark 5.0.0 and Mesa 26.3.2 from the image `7a3c5805…` of 25 December. Blender and Wireshark with everything that only they need take 4.3 GB before compression. GIMP would add 0.5 GB.
- **Flatpak** 1.18.6 adds 30 packages to the pinned set, 16.2 MB to load and 74.5 MB on disk. The design had estimated 36 MB. All signatures were good.

**Method.** Both ran on the test PC (i5-6500T, Intel HD 530), on its own Arch system and kernel, from the same solid-state disk, in a private labwc without a screen, one after the other in changing order and with nothing else running. The image's builds ran inside the image's own files. "Cold" means that the files of both were dropped from memory. A check showed that a cold Blender start reads about 300 MB from the disk.

**Where Blender's 1.5 s come from.** Flathub's Blender also ran without Flatpak, in the image's own files, and still needed 2.55 and 2.58 s, against 2.66 and 2.67 s inside Flatpak. So the sandbox costs about 0.1 s. For the render two runs each were too few to separate the sandbox from the build.

## What the session needs

1. **A message bus for each application.** GIMP stops at once without one, with all of its rights as well. GNOME's picture loaders start through Flatpak's portal in a sandbox of their own. A private `dbus-daemon` that can start only this portal was enough. Bus and portal need about 6 MiB. Blender and Wireshark run without it.
2. **A cleanup that follows the application.** Flatpak moves each application into its own scope, outside `softwareos-app.scope`. The [cleanup in the session](../../crates/selector/src/graphics.rs) does not see it there. `--die-with-parent` covers a forced stop, but the session should check the other scope as well.
3. **A real language.** With the session's `LANG=C.UTF-8` GIMP asks its 135 plug-ins at every start: 13.2 s. With `en_US.UTF-8` a warm start takes 4.5 s and a cold one 8.0 s.

Flathub's Wireshark says at the first start that it cannot capture traffic. The list has to say so before the download.

**Tests** — Only documents changed. All parts of `make check`, the independent checks and REUSE lint passed.

## What the runs do not show

- Updates, going back to an older version and kept preferences, which F01's acceptance asks for
- Blender and Wireshark on SoftwareOS on the PC itself, on the NVIDIA T400 or with rendering on the graphics card
- An installed system. The applications came on a separate disk that was made on the PC.
- Any other application, and any download from inside SoftwareOS, which has no network yet

The scripts and logs are private, in `out/f01` of the worktree. The downloaded applications stay on the Storage disk for the software list.

## Next safe action

1. The maintainer decides about the push of `f01/flatpak-pilot`.
2. The network: cable and Wi-Fi, only when the user connects. Its downloads need a yes of their own.
3. Then the software list with Flathub as its source, and the image without applications. The three points above belong to that work.

**Reviewer** · None yet. **Released** · The guest slot is free.

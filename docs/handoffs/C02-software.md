<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Software from Flathub, and an image without applications

**27 December 2026** · Opus on `c02/software-list` from `origin/main` `962df6b`, in the worktree `/home/alice/softwareos-opus-first-run`. This is step 4 of the [first-run design](../proposals/first-run.md#software-list). **No second reviewer has looked at this work.** It ran on the [test PC](../hardware/h01-2026-12-27.md) on the same day. C02 is not in the backlog yet, so the release bar does not change.

## What changed

| Part | What it does |
| --- | --- |
| [Decision](../adr/0015.md) | Which applications can be chosen, what they can reach, and two images from one lock |
| [First start](../../crates/selector/src/add.rs) | Network, list, check page, download, start screen. Later starts go straight to the start screen, and `A` opens the same list. |
| [List](../../crates/selector/src/software.rs) | Search, one primary application, more optional ones, sizes with shared libraries counted once, and the reason for what cannot be chosen |
| [Rules](../../crates/selector/src/flathub.rs) and [loader](../../tools/flathub.py) | The loader reads Flathub's signed index and writes a small list. The rules decide what can run. |
| [Install screen](../../crates/selector/src/install.rs) | One row for each application, a bar with size, speed and time left, and the keys of the design |
| [Session](../../crates/selector/src/bin/softwareos-session.rs) | Checks the ID again, then starts the application through Flatpak with fixed rights, its own message bus and a cleanup of Flatpak's scope |
| [Network helper](../../crates/selector/src/bin/softwareos-network.rs) | A chosen connection stays while its cable is loose or its router is off, and the page says that it waits |
| [Kernel setting](../../profiles/live/system/etc/sysctl.d/60-softwareos.conf) | A smaller reserve of free memory |
| [Builder](../../build/image.py) and [lock](../../locks/arch-x86_64.json) | `make iso` builds the public image without an application. `make hardware-iso` builds the private test image with Blender and Wireshark. |
| [Guest test](../../tests/vm/software.py) | `make vm-software` with a [small copy of Flathub](../../tests/vm/flathub_copy.py) in a network of its own |

## Evidence

Both images come from the same lock and have Mesa's Vulkan drivers. The public one is `8d1e9f5e…` of 27 December with 845 MB. The private test image `b1e7141a…` of 26 December has 3,225 MB. It was built before the last fix, number 8 [below](#what-the-guests-found), which only concerns a start screen without an application. The test image never shows one. Later changes touch only documents and a comment. All guests used KVM. Logs are in the worktree's private `out/c02/`, `out/n01/logs/` and `out/choose/pc/`.

| Check | Result |
| --- | --- |
| Virtual Ventoy stick, public image | Passed, three starts without a key and one with Esc |
| Checksums and inspection | Passed for both images. The public one has no application and no test data. |
| `make vm-software`, public image | |
| — first start | Passed, `run-empnx_j6`. Nothing is loaded before a person connects. A canceled download leaves nothing behind after the list is closed, a skipped application is not installed, and the download waits while the primary application runs. The hardware report and the graphics check work before anything is installed. |
| — later starts | Passed, `run-v8_2s5tk`. The start screen comes at once. Adding, removing, another primary application and no software at all work, and saved files stay. |
| — failures | Passed, `run-_vxlking`. No answer, a full disk, a missing part and a loose cable each get their own words, and another try goes on. |
| — a USB stick | Passed, `run-p_ej42r5`. Each page says that software is only in memory. |
| `make vm-network`, test image | Passed: cable `run-v1_4nhoq`, Wi-Fi `run-ykysgljk`, cancel `run-dfj0zw7i`, no card `run-lu1x69tb`. New is that a connection comes back after its cable was loose. The same steps passed on the public image, which opens the network page by itself, with a private script: `run-xy_x8ret`, `run-5ulwj_ei`, `run-w4c6z76q`, `run-2x9rnbi8`. |
| `make vm` and `make vm-start` | Passed, `run-jb5pmk7d` and all eight cases in `run-phow73ef` |
| `make vm-hardware`, `make vm-hardening` and `make vm-windows` | Passed, `run-ohvf7v3q`, `run-4ruyoe_o` and `run-uu625dmu` |
| `make smoke` | Passed, `run-df6jknhf`: 20 switches between Blender and Wireshark, an interrupted start and the saved files |
| `make login-image` and `make vm-state` | Passed, `build-yt2et1ui` and `run-eqgml5dc`: two independent installations of the test image |
| `make vm-recovery` | Passed, all nine cases in `recovery-44tm6i1e`, from a restored home folder to two disks with the same system |
| `make check` in parts, the independent checks and REUSE lint | Passed, 859 Python tests with 1 opt-in skip and 116 Rust tests |

**Repeated** — Five runs stopped because of the tests themselves, with two guests and a build on one PC. Three times the first start's test did not wait: for the application, for the first part of a download, and for a download to end before it looked at the store. It now waits for what happened. Twice the typed kernel options did not reach the boot editor. The firmware hands over an Esc up to two seconds late, which closed the editor, so the runner now waits longer before it opens it.

**Start time** — With the drive as slow as the maintainer's USB stick, 27 MiB/s, the first screen of the public image comes 10.0 seconds after Enter in the boot menu. The test image needs 9.6 seconds. These are medians of three starts each in a guest. The public image is packed with LZMA, which makes it small but takes longer to unpack. Larger blocks of 64 KiB made it 6 % smaller, and the image before them needed 10.3 seconds.

**The real applications** — GIMP, Blender and Wireshark from Flathub, as the pilot had loaded them, ran from the start screen of a public image in a private script. After closing each of them, neither a program nor a scope of it was left. GIMP ran again on the final image, `run-scezc__i`. It opened a picture, filled it and exported it with its own windows, the exported file has the new color, and a second start worked.

**The real list** — Loaded from Flathub's server on 26 December in 23.6 seconds, and in 2.0 seconds when nothing had changed. The PC keeps 8.7 MB. The list has 3,477 applications. 2,573 can be chosen, 661 need X11, 214 use libraries without support, and 29 have no window. In a guest it opened from the copy, with GIMP and Inkscape chosen for the picture in the [README](../../README.md#screenshots).

## What the guests found

1. **An application could reach the system's services.** `--nosocket=system-bus` is not enough: Flatpak still lets an application talk to every service that it names itself. A test application asked logind for its version and got an answer. The private message bus now takes the place of the system's bus as well, and the same application finds nothing there.
2. **An application saw every device.** Flathub's builds ask for all of them, and each permission has to be taken away by its own name. The test application now sees the graphics card and what every sandbox has.
3. **A download did not go on after the cable was back.** Closing the network page switched off a connection that had no cable at that moment. The helper now keeps a connection that a person has made until they end it.
4. **Enter on the reopened list chose the first application of the alphabet.** The list now opens at the primary application, so Enter alone changes nothing.
5. **Half of a reason was missing on the install screen.** The reason for a failed download now has more room than the name.
6. **A space in a search chose the wrong application.** The space bar chooses, so `gnu image` first chose another name that begins with "gnu". If the search goes on and still finds something, the space now belongs to the name and chooses nothing.
7. **80 MiB of memory were never used.** The kernel starts to clear memory while they are still free, mostly to find huge pages more easily. With a full memory the smaller reserve left 6 % fewer huge pages and no slowdown that could be measured. The programs themselves need as much memory as before.
8. **A key of the empty start screen did nothing.** Without an application it offered the graphics check, but `G` only asked for the arrow keys. This was found while the run on the test PC was prepared. The first start's test now presses `H` and `G` there.

## Limits

- One PC has run it once, with GIMP and GNOME Calculator. No recording shows its start time or the message for a wrong password.
- Only Blender, GIMP, Wireshark and GNOME Calculator from Flathub have run. For the others the rules expect it, and the list says so for Calculator too.
- No updates and no links between applications. [ADR 0015](../adr/0015.md#consequences-and-limits) lists them. **Updated 27 December 2026** · Sound is [there now](../adr/0017.md).
- An installed disk still shows only applications of the image. It has no network page and no list yet, so the public image would have nothing to start there. **Updated 27 December 2026** · A disk has [the same system as the stick](../adr/0016.md) now, with both.
- Flathub's key in the image expires on 14 June 2027.

## Next

1. Done: the message for a wrong password with a real router was [seen on 28 December](../hardware/h01-2026-12-28.md).
2. Updates of installed applications, with ticket F01.
3. Sound, with a review of its own. **Done** with [ADR 0017](../adr/0017.md).

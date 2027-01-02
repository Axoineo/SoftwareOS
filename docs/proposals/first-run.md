<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# First start, network and software from the internet

**Proposed for review on 24 December 2026.** After the [first run on a real PC](../hardware/h01-2026-12-24.md) the maintainer asked for a faster and quieter start and for software from the internet. They also asked to compare these ideas with the plan before any code, and then chose the recommended route. Everything in it is built and has run in guests: a [quiet start](#start) with a picture and without the copy into memory, [SoftwareOS's own name](#name) in place of Arch's, the [network on request](#network-and-first-start), the [software list](#software-list) with [its installation](#while-software-installs) and the [image without applications](#image-without-applications). The start, the network and the software list have also run on the test PC. Installing on a real disk and the comparison with other systems are still ahead. The [backlog](../../SoftwareOS/backlog.json) and the release count are unchanged.

## Comparison

| Idea | Fits the plan? | Proposal |
| --- | --- | --- |
| A faster start | Yes | Built. The system no longer copies itself into memory. On the test PC that copy took 2 minutes and 8 seconds. It also no longer rebuilds a cache that the image already has, which took 12 seconds more at the stick's speed. |
| The PC maker's logo, the SoftwareOS logo and a loading circle in place of text | Yes | Built with Plymouth, as in Fedora |
| SoftwareOS's name wherever a person looks, not Arch's | Yes | Built, as Ubuntu does with Debian |
| No applications in the ISO | Yes | Built. It has 0.8 GB. The separate test image keeps Blender and Wireshark and has 3.2 GB. |
| Software from the internet | Yes, the [roadmap](../../ROADMAP.md) has it in phase 5 | Built with Flathub, after a test of this way of delivery |
| A list kept by SoftwareOS itself | Later | Built without one. The PC takes Flathub's list and keeps a copy. |
| `yay` as the source | **No** | Flatpak with Flathub. A pilot with fixed limits came first. |
| A list of all available software | **Partly** | Built. It shows what passes fixed checks. A search also finds the rest and says why it is not available. |
| A text screen for this list, not a graphical one | Yes. The roadmap said "graphical selector". | Built, and the roadmap follows |
| Connect to a network first | **Partly** | Built. It comes first, and stays off until a person connects. |
| No way on without a primary application | **Partly** | Built. Required, with one way on without software, for a PC that has no internet. |
| Cancel a download, and skip one | Yes | Built. Cancel leads back to the list. Skip is only for the additional applications, because SoftwareOS needs a primary one. |
| Everything from the USB stick | **No** | A live session keeps downloads in memory and loses them at shutdown. The full flow belongs to the installed system. |

## Start

The screen follows the [Fedora example](https://discussion.fedoraproject.org/t/fedora-boot-screen-shows-both-fedora-logo-and-lenovo-logo-how-to-remove-lenovo-logo-2025-edition/151279) that the maintainer chose. The PC maker's logo stays where the firmware put it, the loading circle is below it, and the SoftwareOS logo is at the bottom.

- **Speed, built.** The system runs from the stick and is no longer copied to memory first. The stick then stays plugged in, as with other live systems, and 3.3 GiB of memory stay free for the application.
- **Ready caches, built.** A live system forgets its last start, so systemd took every start for the first one after an update. It opened 886 library files to build a cache that the image already had, byte for byte the same. The image now marks this cache and the log catalog as current.
- **Picture in place of the checks, built.** Errors still appear, and Esc shows everything.
- **PC maker's logo, built.** It comes from the PC's own firmware, through the ACPI table BGRT. SoftwareOS ships no logo of another company. The test PC has one from HP. A PC without one shows the SoftwareOS emblem in its place.
- **Boot menu, built.** It is hidden. The first entry starts after 3 seconds in place of Archiso's 15, and Esc opens the menu before that. The PC maker's logo stays on the screen from the firmware to the picture. If the kernel cannot be read, the loader says so and then shows the menu.
- **Cost.** Plymouth is one package, a download of 1.1 MB, and the start file grows by 0.7 MB. The picture adds 0.06 seconds with a drive as slow as the USB stick. It ends before the first application starts.

| What happens | What the screen shows |
| --- | --- |
| A normal start | Logos and the loading circle. Esc switches to the messages and back. |
| The start takes more than a minute | One line under the circle: "Still starting. Press Esc for details." |
| The medium is missing or damaged | The picture goes away. The [start file's text](../../profiles/live/start/hooks/softwareos-iso) says what to do. |
| A required service fails | The picture goes away. The restart prompt names the service. |
| The kernel stops | The kernel's own message |
| Something fails that does not stop the start | Nothing during the start. The hardware report lists it. |

The boot menu has one more start, "SoftwareOS (safe graphics)", for a PC whose screen stays black. It took the place of an entry with messages, which was a tool for developers. Ventoy shows its own menu and a few lines before SoftwareOS starts, and SoftwareOS cannot change those.

| Measured on 24 December, without the copy | Drive at 27 MiB/s, like the USB stick | Drive without a limit |
| --- | --- | --- |
| Kernel to selector | 22 s | 13 s |
| Kernel to the selector's login, before and after the marks | 18.8 s and 6.6 s | 8.7 s and 5.9 s |
| Blender, first and second start | 24 s and 12 s | 21 s and 8 s |
| Wireshark, first and second start | 6 s and 5 s | 8 s and 4 s |

These are single runs in a guest with software rendering, not on the test PC. They include the moment the test needs to notice the screen, except for the second row. That one is from 25 December and from the guest's own log. The guest got the marks through its overlay. The trial image built later has them, and its start screen appeared 6.9 seconds after Enter in the boot menu, in place of 8.2.

**Done when** the picture adds at most one second, a guest has shown every row of the table with the screens, both entries start on the test PC, and a report names what still takes time. All but the report were met on 25 December, see the [handoff](https://github.com/GetSoftwareOS/worklog/blob/main/handoffs/H01-first-run.md#start-picture) and the [run on the PC](../hardware/h01-2026-12-25.md#start). The goal in [BENCHMARKS.md](../../BENCHMARKS.md) is eight seconds from kernel entry to the selector. The newest image logs the selector in after 4.6 seconds in a guest with the drive at the stick's speed, so the goal looks possible. Only the PC can show it. QEMU's firmware has a logo of its own, so guests can test both kinds of PC.

## Image without applications

**Built on 26 December 2026.** Both images come from one lock and have the same programs otherwise.

| | Public image, `make iso` | Private test image, `make hardware-iso` |
| --- | --- | --- |
| Applications | None. A person chooses them. | Blender and Wireshark, which H01, I01, I02 and Q01 need |
| Packages, with their size on a disk | 282 with 1.8 GB | 493 with 6.0 GB |
| Compression | LZMA, for a small download | LZ4, for quick builds |
| ISO | 0.8 GB | 3.2 GB |

## Where software comes from

| Source | Verdict | Why |
| --- | --- | --- |
| AUR with `yay` | No | [ADR 0001](../adr/0001.md) excludes it. Build scripts from strangers run on the PC and install as administrator. In June 2026 [about 1,500 AUR packages](https://www.privacyguides.org/news/2026/06/12/around-1-500-aur-packages-compromised-with-rootkit-like-malware/) were taken over to steal credentials. It also needs `sudo` and a writable system, which SoftwareOS removed on purpose, and compilers, which are only there as long as Blender's packages ask for them. |
| Arch packages with pacman | No | They are signed and fast, but they write into the system. An installed system is [read-only and verified](../adr/0008.md). Arch does not support new packages on an older system. |
| Flathub with Flatpak | **Chosen** | Signed, installed without administrator rights into the user's home, independent of the system version and separated from other files. |
| One signed image for each application, built by SoftwareOS | Fallback | Full control and native speed. Every application needs its own builds, tests and hosting, so the list stays short. |

[KDE Linux](https://kde.org/linux) has the same split: a read-only system made from Arch packages, with applications from Flathub.

| Download and space on disk | From Arch | From Flathub, first application | From Flathub, later ones |
| --- | --- | --- | --- |
| Blender | 1,025 MB and 4,187 MB | 942 MB and 2,383 MB | 509 MB and 1,188 MB |
| Wireshark | 152 MB and 656 MB | 623 MB and 1,756 MB | 59 MB and 193 MB |

The first application also brings shared libraries and graphics drivers. Later ones reuse them if they need the same version.

**Flatpak could still break the promise of minimum overhead**, so a pilot decides. It compares Blender and Wireshark from Flathub with the native builds on the same machine.

| Check | Limit |
| --- | --- |
| Rendering time and memory | At most 5 % worse, the limit in [BENCHMARKS.md](../../BENCHMARKS.md) |
| Start | At most 2 seconds slower |
| Files | Open, save, close and reopen as in A01 and A02, with the application's own dialogs |
| Session | Closing the application ends all its processes, as in [ADR 0007](../adr/0007.md) |
| Without a network | Both start after a restart |
| Fewer rights | GIMP, which asks for every device, opens, edits and saves without them |
| Interrupted download, full disk | The state from before still works |

If a limit fails and cannot be fixed, SoftwareOS uses the fallback for a small number of applications.

### What the pilot found

**Measured on 25 and 26 December 2026. Flathub stays the recommended source.** Every check passed except one part of memory: Wireshark needs more of it than the image's own build. [Method, all numbers and gaps](https://github.com/GetSoftwareOS/worklog/blob/main/handoffs/F01-pilot.md).

| Check | The image's own build | From Flathub | Result |
| --- | --- | --- | --- |
| Blender, rendering time | 24.7 s | 25.7 s | 3.9 % slower. Within the limit, but close to it. |
| Blender, most memory while rendering | 389 MiB | 395 MiB | 1.5 % more |
| Blender, start until the 3D view is drawn | 1.2 s, and 4.4 s after a restart | 2.7 s and 5.9 s | 1.5 s slower. The sandbox takes about 0.1 s of it. The rest comes from Flathub's build. |
| Wireshark, start until its window shows | 0.3 s and 1.2 s | 0.4 s and 2.1 s | Up to 0.9 s slower |
| Blender, memory while open | 527 MiB | 505 MiB | 4 % less |
| Wireshark, memory while open | 172 MiB | 226 MiB | **54 MiB more.** In a guest the whole system needed 20 MiB more, which is 5.5 %. |
| Files, session, no network | Passed | Passed | A01's and A02's steps, with the application's own dialogs |
| GIMP with fewer rights | Not in the image | Passed | Opened, changed and exported a picture without every device and without the whole disk |
| Interrupted download, full disk | | Passed | What was installed before still worked, and finished parts were not loaded again |

"After a restart" means that no file of the application was in memory. The times are from the test PC with its Intel graphics, not from SoftwareOS itself.

The pilot also found what a session needs before it can start such applications:

1. **A message bus for each application.** GIMP stops at once without one, even with all its rights, because GNOME's picture loaders start in a sandbox of their own through Flatpak's portal. A private bus that offers only this portal is enough, about 6 MiB.
2. **Its own group of processes.** Flatpak moves an application out of the session's scope, so the cleanup in [ADR 0007](../adr/0007.md) no longer sees it. With `--die-with-parent` nothing was left after a forced stop. Without it three processes were.
3. **A real language.** The session sets `LANG=C.UTF-8`. GIMP then asks all of its 135 plug-ins again at every start and takes 13 s in place of 4.5 s.

**What Flathub's builds cannot do.** Its Wireshark opens files but cannot capture traffic, and says so at the first start. Its Blender was 5.3.0 while the image has 5.3.1. The list has to show such limits and the real version.

Flathub [reviews submissions](https://docs.flathub.org/docs/for-app-authors/requirements), but its "verified" mark only says [who publishes an application](https://docs.flathub.org/docs/for-users/verification). It does not say that the application is safe.

## Software list

The maintainer first saw a graphical sketch and chose a text screen. That fits the promise of minimum overhead: it needs no graphics session, adds no package and still works when a graphics driver fails. The design takes its parts from other systems.

| Setup screen | Taken over | Left out |
| --- | --- | --- |
| [Ubuntu Server](https://canonical-subiquity.readthedocs-hosted.com/en/latest/tutorial/screen-by-screen.html) | Title bar, one sentence of help and `[ ]` marks | A page of its own for each entry |
| [Arch](https://ostechnix.com/archinstall-4-0-textual-tui-release/) | Search, and details of the highlighted entry | A second column |
| [FreeBSD](https://docs.freebsd.org/en/books/handbook/bsdinstall/) | One list with a short text for each entry | Dialog windows, shadows and colored letters |

The list is alphabetical. The arrow keys, Page Up, Page Down, Home and End move in it. Typing searches in names, in IDs, which often hold a shorter name, and in summaries. The space bar chooses an application, so a search ignores spaces. The first one is the primary application, marked `[P]`, and more get `[x]`. Without it, the next one becomes the primary. Each line shows the name, the version and the download for this PC, including missing libraries. Below the list stand a summary, one label and the total with its space on disk.

The keys follow [the rule for all text screens](../adr/0013.md): Esc goes back, on the left of the last row, and Enter continues, in the middle. Enter opens a second page with everything that was chosen and what it needs. If nothing was chosen, it takes the highlighted application, which is all that most people need. Enter installs from there, and no download starts before that.

**Built on 26 December 2026.** [One program](../../tools/flathub.py) loads the list and applies the rules, and [the screen](../../crates/selector/src/software.rs) shows it. The console font has no Asian or accented letters, so a few names appear in plain letters.

| Label | Applications | Rule |
| --- | --- | --- |
| Tested | 3 | A test on SoftwareOS opened, saved and closed a file with this version. With another version the list names the tested one. |
| Should run | 2,560 | It speaks Wayland and uses maintained libraries |
| Not available yet, found only by a search | 914 | 661 need X11, for example Krita, VLC and KiCad. 214 use libraries without support, 29 have no window and 10, mostly terminals, need a shell outside their sandbox. |

Of the 2,563 that can run, 482 want cameras or other devices, 116 want programs outside their sandbox and 66 want to print. They get none of it, and the list says so for each of them. More than a thousand play or record sound, and since 27 December they [can](../adr/0017.md). GIMP asks for every device, for example, and works without them.

- **From Flathub, with a copy on the PC.** After connecting, the PC loads Flathub's index and descriptions, about 13 MB together, applies the rules itself and keeps the result with the index, 9 MB. Later it asks for changes when someone opens the list, at most once a day. New versions arrive that way without work on our side. Without internet the copy still opens and shows its date, and downloads wait.
- **Rules, not a list by hand.** Fedora had its own short list of Flathub applications and [gave it up](https://fedoraproject.org/wiki/Changes/UnfilteredFlathub), because people were confused by the small choice.
- **A list of our own can come later.** A daily job would apply the same rules and publish one small signed file. Each PC would load 0.2 MB in place of 13 MB, and "Tested" marks could change without a new image. It needs a signing key, a fixed address and someone who looks after it. The maintainer decided to wait. The screen and the rules would stay the same.
- **This PC counts too.** An application that does not fit into the free space or memory cannot be chosen, and the list says why.
- **Data never becomes a command.** The selector passes one application ID with a fixed pattern to one fixed program, which checks it again. Flatpak checks the signature with a key from the image. Every application gets the same [few rights](../adr/0015.md#what-an-application-can-reach), whatever it asks for.

One addition would open more of the list. Xwayland is a download of 2 MB for most of the 661 applications that need X11. It should start only when an application needs it, as [sound](../adr/0017.md) does.

## Name

People see SoftwareOS and not Arch, as Ubuntu does with Debian. The name is not laid over Arch's. In each place there is one file, and it is SoftwareOS's own. SoftwareOS also has [its own image builder](../adr/0012.md), and the system has no package manager of another system. [Arch's policy](https://terms.archlinux.org/docs/trademark-policy/) asks for the same: a system with larger changes does not call itself by Arch's name and may say that it is based on Arch Linux. The [README](../../README.md) and the [branding policy](../../TRADEMARKS.md) say so.

| Place | Before | Now |
| --- | --- | --- |
| Boot menu | Archiso's menu with the name replaced | A small menu of our own, for UEFI |
| Loader | Arch's line in its version list | No such line |
| Start | `Welcome to Arch Linux!` and lines with `archiso` | The start picture with SoftwareOS's logo. Behind Esc the start file's own text |
| Login line | `SoftwareOS 7.3.8-arch1-1 (tty1)` | `SoftwareOS (tty1)` |
| Start screen | Version `17:5.3.1-2` | Version `5.3.1` |
| Hardware report | Kernel `7.3.8-arch1-1`, Mesa `26.3.2-arch1.1` | `7.3.8` and `26.3.2`. The JSON keeps the full names. |
| Folder on the stick | `arch` | `softwareos` |
| Labels on the medium | `SOS_20261216` and `PREPARED BY MKARCHISO` | `SOFTWAREOS` for each |
| Folder in an application's file window | `bootmnt` | None |
| The system's own record, `os-release` | Arch Linux | SoftwareOS, in one file for the stick, the installed disk and its boot file |
| Logos in the system | Four pictures of Arch's logo | SoftwareOS's own, for the start picture |

The image audit reads every file name and every text in the system and fails when one names Arch. Its name stays in the authors' license notices, and in what the packages have compiled in: the release names of the kernel, systemd and Mesa. A person can still meet the kernel's, `7.3.8-arch1-1`, in an application's window about itself, or after changing the kernel's options in the boot menu. [ADR 0012](../adr/0012.md#names-that-stay) says what changing them would need.

## Network and first start

[ADR 0006](../adr/0006.md) keeps the network off and asks for a separate review before that changes. The proposal keeps its idea: nothing connects until a person asks for it, and nothing can connect to the PC. **Built on 26 December 2026** with `iwd`, as [ADR 0014](../adr/0014.md) describes. It ran [on the test PC](../hardware/h01-2026-12-26.md) on the same day.

1. **Connect.** A cable needs no settings, and its parts are already in the image. Wi-Fi shows a list of names, strongest first, and asks for the password of the chosen one. The screen then says that it connects, or why it could not: a wrong password, no answer from the router or no internet behind it. On the USB stick the password stays in memory and is gone after shutdown. An installed disk needs a place for it that only the system can read.
2. **Choose.** One primary application is required. More are optional.
3. **Check.** The total download and the space are shown before anything starts.
4. **Download.** The primary application comes first. [The screen below](#while-software-installs) can cancel, skip and continue.
5. **Ready.** Enter starts the primary application. The selector shows it first from then on.

Every later start goes straight to the selector and needs no network.

### While software installs

**Agreed with the maintainer and built on 26 December 2026.** One text screen lists every chosen application with its state: Waiting, Downloading, Installing, Ready, Skipped or Failed. Below stand one bar, the size, the speed and the time left. The keys follow [the rule for all text screens](../adr/0013.md).

| Situation | Keys |
| --- | --- |
| The primary application loads | `Esc` Cancel |
| The primary one is ready and another one loads | `S` Skip, `Esc` Cancel, `Enter` Start the primary application |
| The primary one failed | `Esc` Back, `Enter` Try again |
| Everything has ended | `R` Try again, only if one failed. `Esc` Back, `Enter` Start the primary application |

- **Cancel** ends the download and opens the list again, with the same choices still marked. Applications that are ready stay. Loaded parts stay too, so continuing does not start from zero. The parts of an application that is no longer chosen are removed.
- **Skip** drops the current additional application and goes on with the next one. After the last one the primary application starts, because the person who pressed the key is there. A skipped application can be chosen again later.
- **No skip for the primary application.** Someone who no longer wants it cancels and chooses another one.
- **A failure stops only its own application.** An additional one is marked with the reason, and the next one goes on, so nobody has to watch the screen. If the network is gone, everything waits and tries again, and `N` opens the network page.
- **Nothing opens unasked.** If everything ends by itself, the screen waits with "Ready". An application that opens hours later would take memory with nobody there.
- **The primary application gets the whole PC.** While it runs, the other downloads wait. They go on when it closes.

A guest has shown every row of the table, a cut connection and a full disk, and no part of a skipped or canceled application stayed behind. The [handoff](https://github.com/GetSoftwareOS/worklog/blob/main/handoffs/C02-software.md) has the evidence.

### Switch, add and remove later

**Built on 26 December 2026.** The start screen is the place for all three, so nobody has to learn a second one.

- **Switch.** Save, close the application, and the start screen is back with every installed one. The arrow keys and Enter start the next. One application runs at a time, because it should get the whole PC. Alt+Tab switches between the windows of the running one.
- **Add.** `A` Add or remove opens the same list. Installed applications are marked there. If the list is not on the PC yet, the network page comes first, and otherwise only before a download. The check page and the install screen are the same as at the first start.
- **Remove, and change the primary one.** The same list does both. A mark that goes away removes an application, and the page names the space that becomes free. On the second page `P` makes another one the primary. Saved files always stay.

Two applications side by side, for example to copy between them, are not possible this way. They exchange saved files. If that turns out to be too little, it needs a decision of its own, because it gives up part of the promise.

**Without internet** the screen offers another try, another network or "Continue without software". The last one leads to the selector with the hardware report, restart and shutdown, and the question comes back at the next start. A strict lock would leave a PC unusable because of a router. I03 also requires that offline starts keep working.

Wi-Fi uses `iwd`, the smallest choice with 0.9 MB. The test PC's Realtek USB stick [works with it](../hardware/h01-2026-12-26.md). The image has the firmware for Realtek only. All of Realtek, MediaTek, Atheros and Broadcom adds up to 118 MB. Networks with a login page, as in hotels, come later.

## Bluetooth

**Proposed on 28 December 2026, not built.** The maintainer wants it in the alpha. It comes after the open problems from the test PC and the time zone. If pairing is not reliable by then, the alpha goes out without it.

- **A page of its own.** A key on the start screen opens it, like Network and Sound. It lists the devices nearby with their kind and says which one is connected. Enter connects, or disconnects a connected device. When a device shows a number, the page shows the same one and asks before it pairs.
- **It runs only while it is wanted.** The service starts when a person turns Bluetooth on, and stops when they turn it off. The PC is visible to others only while this page is open.
- **Headphones first, then mouse and keyboard.** PipeWire has the part for Bluetooth sound already, so the Sound page would list headphones as one more output. Sending files comes later, together with a way to open files.
- **Few rights.** A small service with fixed commands talks to BlueZ, as [ADR 0014](../adr/0014.md) does it for the network. Applications get sound, but no way to Bluetooth itself.
- **Pairings.** An installed system keeps them. A stick keeps nothing, so a device has to be paired again after each start. The keys of a pairing never appear in a report.

| What it needs | Measured or read on 28 December |
| --- | --- |
| Download | One package, `bluez`, 0.73 MB. All that it depends on is in the image. |
| Space in the system | 1.9 MB before compression |
| Memory while it is on | 2.3 MB for the service on the maintainer's daily system, 4.3 MB at most since its start. SoftwareOS still has to be measured, with sound to headphones as well. |
| Memory while it is off | Nothing for the service. The kernel loads its driver, about 1.6 MB, as soon as it finds an adapter. |
| Firmware | The files for Realtek are in the image. Other makers have to be checked. |

**Limits to say openly.** A PC with only a Bluetooth keyboard cannot be set up, because pairing needs a keyboard that already works. The same keyboard could not type the password at the start from a disk either.

**To prove first:** pairing in a guest with a virtual adapter if the kernel's own test driver is enough for that, then headphones and a mouse on the test PC. The download needs the maintainer's yes, and a decision record comes with the code.

## USB stick or installed system

| | From the USB stick | Installed |
| --- | --- | --- |
| Downloads go to | Memory. Blender needs 2.4 GB of the test PC's 7.6 GiB. | The user's part of the disk |
| After a restart | Gone | Still there |
| Useful for | A look, the hardware report, small applications | Daily work |

So the ISO should start fast, check the hardware and install SoftwareOS. The same list works in both places, and on the stick it offers only what fits into memory. Installing on a real disk stays closed until H01 and I02 have passed and the maintainer approves it.

## A simple terminal

**Decided and built on 27 December 2026** with foot in the image, as [ADR 0017](../adr/0017.md) describes. The maintainer had asked for one small, plain terminal window under SoftwareOS's name. This was the comparison of 25 December.

| Candidate | Download | License | Verdict |
| --- | --- | --- | --- |
| [foot](https://codeberg.org/dnkl/foot) | 0.35 MB, and about 0.2 MB for two small libraries | MIT | **Proposed.** Made for Wayland, and it draws with the processor through pixman, so it needs no graphics driver. |
| [st](https://st.suckless.org/) from suckless | Not in Arch's packages or on Flathub | MIT | As plain as foot, and its license allows another name too. But it is made for X, and SoftwareOS has only Wayland. It would need Xwayland and a build of our own. |
| Alacritty | 2.6 MB | Apache-2.0 or MIT | Needs OpenGL |
| Ghostty | 17 MB | MIT | Large, and needs OpenGL |
| kitty | 21 MB | GPL-3.0 | Large, and needs OpenGL |

- **Name.** The [MIT license](https://codeberg.org/dnkl/foot/raw/branch/master/LICENSE) allows changes and another name as long as the copyright line and the license text stay with it. No fork is needed for that. The menu calls it "Terminal", and foot's own name stays in the license notices.
- **For commands and files.** The system is read-only and has no package manager or `sudo`, so most people have little use for a terminal. It needs 0.5 MB and no memory while it is closed.
- **Not a way into the system.** It runs as the ordinary user in the same [session](../adr/0007.md) as every application. [ADR 0006](../adr/0006.md) stays as it is: recovery never opens a shell, and no other console does.
- **In the image, not from the list.** On the test PC neither foot nor Konsole from Flathub worked. They start their shell outside the sandbox, which no application may do on SoftwareOS.

### A terminal that is a screen of SoftwareOS

**Built on 28 December 2026**, as [ADR 0017](../adr/0017.md) describes. The maintainer wanted `T` to open like SoftwareOS's own screens and not like an application, with SoftwareOS's look and less weight.

- **The console is a terminal already.** The start screen runs on it. `T` starts the shell right there, below the bar with the logo. `exit` goes back to the start screen. No compositor, no window and no second terminal program run for it.
- **foot leaves the image**, with its two libraries, instead of getting another name. Its [MIT license](https://codeberg.org/dnkl/foot/raw/branch/master/LICENSE) would allow a new name as long as the copyright line and the license text stay, but then SoftwareOS would maintain a program that it does not need.
- **The rights stay the same.** The shell runs as the same account in a scope of its own, and everything it started ends with it. No other console opens.
- **What gets lost:** copying with the mouse, scrolling back, and letters outside the console's font, such as Hindi. `less` would help with long texts and is not in the image.

**`sudo` and more accounts.** There is no `sudo`, because [ADR 0006](../adr/0006.md) keeps every way to become root out of the image. The system is read-only, so `sudo` could not install anything either. The terminal says that and names the software list. What a person has to change, such as the time zone or the password, belongs on a page of its own. An installed system has one account with a password. More accounts and an administrator are not planned yet and need a decision after the alpha.

## A familiar desktop

**Open idea from the maintainer, 27 December 2026. To decide after the alpha, nothing is planned or built.** Text screens remind many people of the 1990s, and some will not feel at home. As a choice beside SoftwareOS's own screens, a person could install a known desktop such as GNOME or KDE Plasma, adapted a little as Ubuntu and Fedora do. Whoever chooses SoftwareOS keeps the start of today.

- **It is possible.** A read-only system cannot add a desktop later like a package, because no program may change the system while it runs. The desktop has to be in an image of its own. [Fedora Silverblue](https://fedoraproject.org/atomic-desktops/silverblue/) does that with GNOME, and [KDE Linux](https://kde.org/linux) with Plasma.
- **GNOME and Plasma run on Wayland**, which SoftwareOS has. Cinnamon and Xfce are still made mostly for X11, which the image does not have, so they would be much more work.
- **What it costs.** Every desktop is another image to build, test, sign and update for good. It also takes the memory that SoftwareOS gives to the application, and that is [the reason to choose it](#why-people-would-choose-softwareos). With a full desktop SoftwareOS competes where the large distributions are strongest.
- **Before that.** Phase 3 of the [roadmap](../../ROADMAP.md) brings a light interface of our own with the Control Center. It may answer the same wish without the cost.
- **What would decide it.** Reports from people who try the alpha, the memory and start time of such an image measured on the test PC, and somebody who can maintain it.

## Why people would choose SoftwareOS

Users and sponsors will ask why they should leave an established distribution. A name and a clean start are not an answer. A measurement is: on the same PC, with the same application and the same file, SoftwareOS leaves more memory and processor time to the application.

[BENCHMARKS.md](../../BENCHMARKS.md) compares only with a minimal Arch system so far. That finds our own overhead, but few people use such a system. The proposal adds Ubuntu and Fedora with their normal desktops, installed on the same PC. That is possible after step 5 below. Nothing of it is measured yet. All of these systems use nearly the same kernel and drivers, so a render will probably take about as long everywhere. The difference should show in free memory, in work in the background and in the time until the application is ready.

**What to expect.** These numbers come from different computers, so they show a direction and not a result.

| | SoftwareOS so far | Ubuntu and Fedora | Expectation |
| --- | --- | --- | --- |
| Memory in use before an application starts | 168 MiB at the text screen, in a guest | Ubuntu 26.04 with GNOME: [894 MiB in a guest](https://computingforgeeks.com/desktop-environment-ram-usage/), counted the same way | The clearest lead, about 700 MiB. A part of it is a smaller reserve, see below. |
| ISO | 0.8 GB without applications | [Ubuntu 26.10](https://releases.ubuntu.com/26.10/) 6.2 GB, [Fedora 45](https://dl.fedoraproject.org/pub/fedora/linux/releases/45/Workstation/x86_64/iso/) 2.7 GB | Smaller, but the applications come on top |
| Kernel to the first screen | 4.6 s in a guest with the test image, about 0.7 s more with the public one | 11.2 s to the panel for Ubuntu in the guest above | Probably faster. Only a run on one PC can say. |
| Rendering time | 3.9 % slower with Flathub's Blender than with the image's own | Not measured | About the same everywhere |
| Start of an application | Blender 1.5 s slower from Flathub | Not measured | No lead |
| Choice of software, hardware and habits | 2,563 of Flathub's 3,477 applications, one PC tested | Far ahead | They stay ahead |

**The own goal is met in a guest.** [BENCHMARKS.md](../../BENCHMARKS.md) asks for less than 200 MiB at the selector. It was 236 to 249 MiB, and with step 4 it is 168 MiB. The programs did not become smaller. The kernel kept 80 MiB free that no program could use, and it now keeps [a smaller reserve](../../profiles/live/system/etc/sysctl.d/60-softwareos.conf). `make vm-software` fails above 200 MiB, so that the system cannot grow unnoticed. The test PC has not been measured yet.

Every new part still has to pay for itself. Network, Flatpak and the start picture each have a limit above or get one in their ticket, and a part that misses it does not go in.

## What would change

| Record | Change |
| --- | --- |
| [ADR 0001](../adr/0001.md) | None. AUR and programs from anywhere stay out. |
| [ADR 0003](../adr/0003.md) | From a closed list to one reviewed source with fixed rules |
| [ADR 0006](../adr/0006.md) | From no network to a network on request |
| [ADR 0007](../adr/0007.md) | A second fixed way to start an application, through Flatpak, with a private bus and a cleanup that follows the application's own scope. [ADR 0015](../adr/0015.md) records it. |
| [Roadmap](../../ROADMAP.md) | Phase 3 says text screens in place of a graphical selector |
| [Benchmarks](../../BENCHMARKS.md) | Ubuntu and Fedora join minimal Arch as systems to compare with |
| [Update proposal](application-updates.md) | The pilot answers its third point and moves F01 even earlier |

| Order | Ticket | Result | Needs |
| --- | --- | --- | --- |
| 1 | New, B03 | Fast and quiet start, built. The second run on the test PC showed it and closed H01. | Done |
| 2 | F01's pilot, moved forward | [Measured](#what-the-pilot-found). Updates and going back to an older version stay with F01. | Done. Flatpak adds 30 packages, 16 MB to load and 75 MB on disk. The three applications with their libraries take 5.1 GB. |
| 3 | New, N01 | Network on request, [built](https://github.com/GetSoftwareOS/worklog/blob/main/handoffs/N01-network.md). It connected on the test PC. | A look at the message for a wrong password there |
| 4 | New, C02 | A source for the software list, the first start and the ISO without applications, [built](https://github.com/GetSoftwareOS/worklog/blob/main/handoffs/C02-software.md). It [ran on the test PC](../hardware/h01-2026-12-27.md) with GIMP and GNOME Calculator. | [Two small changes](../hardware/h01-2026-12-27.md#findings) which that run asks for |
| 5 | I02, then the first real disk | Daily use becomes possible | H01 and the maintainer's approval |
| 6 | R01 to R05, I03 | Signed system updates | 3 and 5 |

**Why the pilot comes before the updates.** Without applications the system is 1.7 GB on disk in place of 6.0 GB. Updates, disk layout and compatibility reports built for the large system would have to change later. The updates also need the network from step 3.

**The release bar.** Three new tickets and F01 before the release make it 16 of 30, so it falls from 62 % to 53 %. No finished work is lost.

## Decisions

**Made on 24 December 2026.** The look of the start, text screens in place of graphical ones, Flathub after a pilot in place of `yay`, no list of our own for now, and SoftwareOS's name wherever a person looks. For the rest the maintainer asked to follow the recommended route. Until they object, that means:

1. A search also shows software that cannot run yet, with the reason.
2. "Continue without software" exists while there is no internet.
3. The order above and its four ticket changes.

**Still open.** Each download needs a yes of its own. The maintainer gave it for Plymouth and for the pilot's three applications on 25 December. The five packages for the network followed on 26 December. The first real disk needs a yes too. Sound, foot and 13 applications for tests followed on 27 December. [A familiar desktop](#a-familiar-desktop) as a choice is open until after the alpha.

## Limits of this comparison

- The counts come from Flathub's list of 26 December and Arch's lists of 23 December 2026. An application that breaks several rules is counted once.
- Only Blender, Wireshark and GIMP from Flathub have run on SoftwareOS, in a virtual machine. For every other application "should run" is a rule, not a result.
- Sizes from Arch count what a system without applications still needs. Sizes from Flathub include the libraries and graphics drivers of the version that each application uses.

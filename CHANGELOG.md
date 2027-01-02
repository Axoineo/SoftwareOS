<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Changelog

## Unreleased

- Added signed releases for later updates. A command turns a public image into a release, signs it and checks it. The update tool of the image refuses expired, changed, older and unsigned ones, and keys of other distributions no longer count. No real key exists, and no PC takes updates yet.
- Added a way out of every application. Ctrl+Alt+Del ends what is open, also without a window or when it hangs, and leads back to the start screen. On the console these keys restarted the PC before, without a question and also during an installation. Programs for a terminal, such as Vim, now open on the console instead of a black screen.
- Moved the project to the GetSoftwareOS organization. The full artwork has a [repository of its own](https://github.com/GetSoftwareOS/branding), and only the pictures that the image and the tests use are still here. The progress record and the handoffs are in [worklog](https://github.com/GetSoftwareOS/worklog), and the guides and decisions in [documentation](https://github.com/GetSoftwareOS/documentation).
- Added software from Flathub. The first start connects, lists what can run, and installs one primary application and any others. The image itself no longer contains an application. Each application runs in a sandbox with five folders of the user and no way to the system's services.
- Added a network page for a cable and for Wi-Fi. Nothing connects before a person asks, and nothing accepts connections.
- Made the live image with SoftwareOS's own builder in place of Archiso's tool. The running system has no package manager, the image is smaller, and its audit fails when a file name or text names another system. Added a start with safe graphics to the boot menu.
- Gave the live image its own profile and name. It starts with the PC maker's logo, a loading circle and the SoftwareOS logo in place of a list of checks, and shows text only when an error stops the start. The boot menu stays hidden until someone presses Esc.
- Hardened the live image. Removed recovery shells, network and SSH listeners, guest agents and set-ID programs. Added image and running guest checks.
- Added a reproducible Blender scene recipe and a three-packet offline capture with optional Blender and TShark checks.
- Added a labwc graphics check with a GTK test window, headless crash tests and a disposable VM check for return to tty1.
- Added an ordinary-user live console selector, catalog retry and a virtual keyboard test for tty1.
- Added a Rust catalog for reviewed Blender and offline Wireshark profiles, with filesystem and Arch package ownership checks.
- Added a dated Arch package lock, SoftwareOS live profile, signed local build repository and two-build inventory check. Moved artwork to `assets/branding/`.
- Added the stock Archiso baseline builder and an isolated UEFI boot test with ISO verification, private firmware variables and serial login evidence.
- Established a Rust workspace and command checks with a pinned toolchain, offline Cargo builds and read-only development CI.
- Consolidated the project roadmap around a single application session on Arch Linux. Updated the README with light and dark logo variants.
- Adopted GPL-3.0-or-later for first-party software, CC BY 4.0 for documentation and separate artwork terms. Added license checks and a corresponding-source checklist.

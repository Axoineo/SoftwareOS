<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/branding/variants/SoftwareOS-Full-DarkBG.svg">
    <img src="assets/branding/master/SoftwareOS-Full.svg" width="420" alt="SoftwareOS">
  </picture>
</p>

# SoftwareOS

**First public ISO · v1.0** `█████████████████░░░░░░░░░` **65%** · 17 of 26 tickets complete

**Maximum performance. Minimum overhead.**

SoftwareOS is an operating system in development for x86-64 UEFI PCs. Its goal is to give one primary application as much of the machine as possible while keeping the controls and supporting services it needs.

At the first start users connect to the internet and choose their software from [Flathub](https://flathub.org). One application is the primary one, and more are optional. The image itself contains none. Image builders can still [put reviewed applications into an image](DEVELOPMENT.md#c01-trusted-catalog). Blender and Wireshark are example workloads for testing graphics, file handling and application switching.

**v0.1 internal demo** · The live ISO boots in a UEFI virtual machine. In [one boot](https://github.com/GetSoftwareOS/worklog/blob/main/PROGRESS.md#i01--one-boot-live-integration), the selector completed 20 switches between two applications and recovered from a forced crash. The saved project and capture stayed intact. Rebooting discards the live session.

**Installation preview** · `I` on the start screen [installs SoftwareOS on a whole disk](docs/adr/0016.md). It names the disk and asks before it erases anything. This has been [tested on virtual disks](DEVELOPMENT.md#i02-installation-on-virtual-disks) only. The live image also [passed on a real PC](docs/hardware/h01-2026-12-25.md).

**Public release** · No public ISO is available yet. Hardware support, installation, updates and distribution review remain open. See the [release milestones](ROADMAP.md#when-can-we-share-an-image) and [development build instructions](DEVELOPMENT.md#b02-locked-live-image).

## Screenshots

| | |
| --- | --- |
| ![The start picture: HP's logo, a loading circle and the SoftwareOS logo on black](docs/images/start.png) | ![The network page lists Ethernet and a Wi-Fi network with a lock](docs/images/network.png) |
| **Start.** The PC maker's logo comes from the PC's own firmware. | **Network.** Nothing connects before you choose it. |
| ![The list of software with a search, versions, download sizes and the choice of GIMP and Inkscape](docs/images/software.png) | ![The start screen lists GIMP, Blender, Firefox and LibreOffice and names its keys below](docs/images/start-screen.png) |
| **Software.** Choose from what can run. Everything comes from Flathub. | **Start screen.** Choose an application and press Enter. |

Development images of 26 and 27 December 2026 in a virtual machine, with the firmware logo of the HP test PC. HP does not make, support or endorse SoftwareOS.

## Design

| Area | Planned approach |
| --- | --- |
| Base | Stable Linux kernel and systemd, based on Arch Linux in coherent package snapshots |
| Applications | [Software from Flathub](docs/adr/0015.md) in a sandbox, a Rust selector and session supervisor, Wayland with labwc and on-demand services |
| Controls | A floating Control Center for sound, displays, networking and power |
| Updates | Tested rolling updates with signed A/B deployments and rollback |

## Get started

Use a Linux checkout with Git, GNU Make, Python 3.11+, a C linker and [the pinned Rust toolchain](DEVELOPMENT.md). Run these commands from the repository root. Setup downloads locked Rust dependencies for offline checks.

```sh
# Licensed under GPL-3.0-or-later
make setup
make check
```

Use `make check-plan` for the Python checks alone and `make help` to see which commands are available. The checks run without administrator privileges, a VM, Blender or Wireshark.

## Project guides

- [Architecture](ARCHITECTURE.md) and [engineering decisions](docs/adr/0001.md)
- [Roadmap](ROADMAP.md), [current progress](https://github.com/GetSoftwareOS/worklog/blob/main/PROGRESS.md) and [changelog](CHANGELOG.md)
- [All documentation](docs/README.md)
- [Development](DEVELOPMENT.md), [contributing](CONTRIBUTING.md) and [security](SECURITY.md)
- [Repositories of the organization](docs/adr/0018.md)
- [Benchmark methodology](BENCHMARKS.md) and [Telegram community](https://t.me/software0S)

## License

SoftwareOS first-party code, scripts, tests and configuration are free software under the [GNU GPL version 3 or later](LICENSE), without warranty. Project documentation, including the roadmap and planning notes, uses [CC BY 4.0](LICENSES/CC-BY-4.0.txt). Embedded code and scripts use GPL-3.0-or-later. Credit the named creators, link to the source and license and indicate changes when sharing adapted documentation.

The [branding repository](https://github.com/GetSoftwareOS/branding) has the logo in all formats. The [branding policy](TRADEMARKS.md) covers the name and logos. [Third-party components](THIRD_PARTY_LICENSES.md) retain their own terms. See the [licensing audit](docs/LICENSING.md) for prior permissions.

Read the [contribution rules](CONTRIBUTING.md) before submitting files and the [source distribution checklist](docs/RELEASING.md) before distributing images.

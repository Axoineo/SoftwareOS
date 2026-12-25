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

**First public ISO · v1.0** `████████████████░░░░░░░░░░` **62%** · 16 of 26 tickets complete

**Maximum performance. Minimum overhead.**

SoftwareOS is an operating system in development for x86-64 UEFI PCs. Its goal is to give one primary application as much of the machine as possible while keeping the controls and supporting services it needs.

Users choose an application from a reviewed catalog. Image builders can [choose which applications to install and list](DEVELOPMENT.md#c01-trusted-catalog) in one profile. End users can select installed entries. Installing new applications from the live selector is planned for a later release. Blender and Wireshark are example workloads for testing graphics, file handling and application switching.

**v0.1 internal demo** · The live ISO boots in a UEFI virtual machine. In [one boot](PROGRESS.md#i01--one-boot-live-integration), the selector completed 20 switches between two applications and recovered from a forced crash. The saved project and capture stayed intact. Rebooting discards the live session.

**Installer preview** · The [VM installer](DEVELOPMENT.md#d02-installer-preview) confirms the destination and checks its identity before writing. [Two independent installations](PROGRESS.md#d03--installed-login-and-persistence) booted through UEFI, authenticated a local user and kept a project, menu order and favorite across reboot. Both recovered from full and read-only home storage. The [login preview](DEVELOPMENT.md#d03-installed-login) supports disposable virtual disks only. Real hardware qualification is next.

**Public release** · No public ISO is available yet. Hardware support, installation, updates and distribution review remain open. See the [release milestones](ROADMAP.md#when-can-we-share-an-image) and [development build instructions](DEVELOPMENT.md#b02-locked-live-image).

## Design

| Area | Planned approach |
| --- | --- |
| Base | Stable Linux kernel and systemd, based on Arch Linux in coherent package snapshots |
| Applications | Rust selector and session supervisor, Wayland with labwc and on-demand services |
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
- [Roadmap](ROADMAP.md), [current progress](PROGRESS.md) and [changelog](CHANGELOG.md)
- [Development](DEVELOPMENT.md), [contributing](CONTRIBUTING.md) and [security](SECURITY.md)
- [Benchmark methodology](BENCHMARKS.md) and [Telegram community](https://t.me/software0S)

## License

SoftwareOS first-party code, scripts, tests and configuration are free software under the [GNU GPL version 3 or later](LICENSE), without warranty. Project documentation, including the roadmap and planning notes, uses [CC BY 4.0](LICENSES/CC-BY-4.0.txt). Embedded code and scripts use GPL-3.0-or-later. Credit the named creators, link to the source and license and indicate changes when sharing adapted documentation.

The [logo guide](assets/branding/README.md) lists the artwork and formats. The [branding policy](TRADEMARKS.md) covers the name and logos. [Third-party components](THIRD_PARTY_LICENSES.md) retain their own terms. See the [licensing audit](docs/LICENSING.md) for prior permissions.

Read the [contribution rules](CONTRIBUTING.md) before submitting files and the [source distribution checklist](docs/RELEASING.md) before distributing images.

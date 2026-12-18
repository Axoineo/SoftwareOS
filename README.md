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

**Maximum performance. Minimum overhead.**

SoftwareOS is an Arch Linux distribution in development for x86-64 UEFI PCs. Its goal is to give one primary application as much of the machine as possible while keeping the controls and supporting services it needs.

The first live demo will start at a keyboard-driven selector. Open Blender, save a scene and close it. Choose Wireshark, inspect an offline capture and return to the selector. Reopen the scene in the same boot. Dialogs, child processes and secondary windows belong to the active session. Switching applications should require no reboot.

**Current status** — The SoftwareOS development ISO reached a serial login prompt under UEFI in QEMU. Two clean builds installed the same 204 package versions. [View the test evidence](PROGRESS.md) or [build and test the live image](DEVELOPMENT.md#b02-locked-live-image). The [Rust catalog](docs/adr/0003.md) validates Blender and Wireshark manifests. The selector, application sessions and installer are still planned. Hardware support and performance remain unverified.

## Design

| Area | Planned approach |
| --- | --- |
| Base | Arch Linux, stable Linux kernel, systemd and coherent package snapshots |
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

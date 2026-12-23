<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# SoftwareOS architecture

The workspace covers image construction, catalog validation, development commands and planning inputs. The following architecture describes the target system. [ADR 0001](docs/adr/0001.md) records the initial choices and exclusions.

## One primary session

1. **Login.** The live image starts an ordinary local user. The [D03 installed preview](docs/adr/0010.md) enrolls one local account on first boot and authenticates through PAM. The session user loads preferences before the selector starts. systemd-logind owns the active seat, virtual terminal and device access.
2. **Select.** A keyboard-driven console lists reviewed applications, installed versions and reasons an entry cannot launch. The selector sends an ID to the user supervisor. The supervisor rejects a second active session.
3. **Launch.** Validate the executable against the trusted catalog and installed package metadata. Activate required services, release selector resources and start labwc in the active login session. Launch the application with literal arguments on its Wayland socket. Record process start and first usable window separately.
4. **Run.** The application may open dialogs, plugins, windows and worker processes. Track its process group with cgroups v2. The planned floating Control Center opens with Super+A, restores focus when dismissed and stops rendering while hidden.
5. **Return.** On exit or crash, stop only session-owned processes and services, reap the compositor, restore the terminal and return to the selector. Retain user files. Recovery must allow cancellation before forcing a healthy application to close.

## Trust and data

The [catalog](SoftwareOS/catalog/) contains reviewed native application manifests. The [live profile](profiles/live/applications.toml) selects the compiled registry, installed manifests and requested packages. The [C01 catalog](docs/adr/0003.md) validates the schema, ownership, unique IDs, executable paths and packages. A missing package disables its own entry. Manifest data cannot supply shell commands or request privileges. Applications run with the user's file access. The session supervisor cannot install packages or modify boot entries.

## Building and updating

B01 starts with a disposable UEFI guest. [B02](docs/adr/0002.md) locks a dated Arch snapshot, package bases, versions, hashes and signing fingerprints. An offline worker creates a signed local repository and compares the installed package inventories from two clean builds. The [live console](docs/adr/0004.md) uses a dedicated non-administrative account. The [G01 graphics check](docs/adr/0005.md) runs a single disposable GTK window on labwc. The [session runner](docs/adr/0007.md) accepts a catalog ID and rechecks its installed executable and package ownership before launch.

The [D01 VM disk](docs/adr/0008.md) derives its installed root from the audited live image. It keeps writable state and home separate from two system slots. The first slot boots through systemd-boot and a test-signed unified kernel image with a dm-verity root. The second slot is empty.

The [D02 installer preview](docs/adr/0009.md) runs in a separate guest. It rechecks the selected disk after confirmation, copies the verified image and keeps both GPT regions until the end. The worker checks the whole installed disk against the source digest before a separate UEFI boot.

Future updates must stage a signed candidate in the inactive slot, verify its dm-verity root and matching kernel image, then trial boot. Promote only after storage, graphics and selector health checks pass. Preserve the previous working deployment after a failure. Rolling updates must keep the kernel, drivers, applications and shared libraries compatible.

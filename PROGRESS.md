<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# SoftwareOS progress

## B01 · UEFI baseline boot

**Passed locally on 17 December 2026** on `b01/uefi-baseline` after the S01 checks. The stock Archiso baseline booted from a read-only virtual CD to `Arch Linux 7.3.8-arch1-1 (ttyS0)` and `archlinux login:`. The guest was stopped at that prompt. No login, installation or physical-device test was performed.

| Item | Evidence |
| --- | --- |
| Image | `out/b01/baseline/archlinux-baseline-2026.12.17-x86_64.iso`, 522,530,816 bytes, 204 packages |
| ISO SHA-256 | `12c1a6fb132c815a50685420a9f16b8cf4ac9e3fa2b7fb5241162ce1293386ba` |
| Package list SHA-256 | `25e80645109b9eccfa8033bae7e59187206347a59f77b94aed8e652da6561b8a` |
| Builder | Archiso 92-1, GRUB 2.16, Linux 7.3.8.arch1-1 and mkinitcpio 42.2-1 |
| Firmware and VM | edk2-ovmf 202611-1, EFI 2.7, QEMU 11.1.4, Q35, TCG, two vCPUs, 1536 MiB RAM, no NIC or data disk |
| Result | 147.53 seconds from runner startup to shutdown at the serial login prompt. This is a functional emulation result. |
| Local evidence | `out/b01/B01-evidence.zip` contains the filtered build log, installed package list, hashes, commands, report and sanitized serial output. Raw results are in `out/b01/run-kx7mdj3p/`. Generated artifacts stay outside Git. |

### Reproduction and limitations

See the [B01 procedure](DEVELOPMENT.md#b01-baseline-boot). The offline worker used a fresh user, mount, process and network namespace. It used a local mirror of signature-checked packages from the builder's Arch databases. The worker selected pacstrap's existing user-namespace mount routine to avoid host device access. The installed baseline profile matched the signed Archiso package, including symlinks. The stock profile and mkarchiso were unchanged.

```sh
# Licensed under GPL-3.0-or-later
# Inside the isolated Arch builder
mkarchiso -v -w /work/baseline-sm1u671j/work -o /work/baseline-sm1u671j /usr/share/archiso/configs/baseline

# From the repository root on the test machine
make vm ISO=out/b01/baseline/archlinux-baseline-2026.12.17-x86_64.iso ISO_SHA256=12c1a6fb132c815a50685420a9f16b8cf4ac9e3fa2b7fb5241162ce1293386ba
```

Earlier build attempts stopped on worker setup, missing detached package signatures and a missing worker account. The final build retained signature checks. An initial guest run was interrupted because the kernel banner was hidden. The successful run added `console=tty0 console=ttyS0,115200n8 loglevel=7` to GRUB in memory. The serial log confirms the UEFI firmware, kernel, Archiso root mount and login. Build warnings concerned device permissions, a shadow file update and optional firmware. The guest reported a clocksource watchdog timeout and a missing wireless regulatory database. The stock image starts SSH, so keep the test isolated.

The baseline is unsigned and internal. No SoftwareOS features, reproducible snapshot, acceleration or physical hardware support are claimed. To roll back, stop the disposable guest and discard its private variables. The host boot path and packages were never changed. The [backlog](SoftwareOS/backlog.json) now lists B02, C01 and P01 as ready. Remote CI and merge remain pending.

## S01 · Workspace and safety boundaries

**Completed locally on 17 December 2026** by Integration, with no prerequisite tickets. The working tree was based on `4547b3b` and included the licensing work, branding and planning inputs. The two earlier roadmaps and handoff instructions were consolidated into the [current roadmap](ROADMAP.md) and [development guide](DEVELOPMENT.md). [ADR 0001](docs/adr/0001.md) records the architecture and rollback plan.

A temporary clean Git clone of the proposed files was tested on Arch Linux x86-64 with Git 2.56.1, GNU Make 4.4.1, Python 3.14.10, Rust and Cargo 1.93.0 and REUSE 6.3.0. The Rust toolchain was isolated from the host installation.

| Check | Local evidence |
| --- | --- |
| `make check` | Toolchain, lockfile, license policy, 29 tickets, two fixtures, six Python tests, rustfmt, Clippy and two Rust tests passed |
| `make help` and pending commands | All nine returned nonzero with the expected ticket when invoked. A directory named `image` did not suppress the diagnostic. |
| `make build`, `make format`, `make clean` | All passed. The clone had no source changes and cleanup preserved evidence under `out/`. |
| `reuse --no-multiprocessing lint` | Passed REUSE 3.3 |
| Workflow review | Both workflows parsed as YAML. Hosted runners, read-only repository permissions, no persisted Git credentials, secrets or privileged build steps. |

One clean `make check` run took 1.30 seconds with a largest child peak RSS of 186,364 KiB. Cargo output occupied 10,544 KiB after the build. These are local development costs. S01 installs no service and provides no operating system performance measurement. The Cargo.lock SHA-256 was `7d4499c5adbf8dea151f8e3b4ed0fd8b22e01df89cee62d0ba8cc893f11aff02`.

S01 covered workspace checks only. At its completion B01, C01 and P01 became dependency-ready.

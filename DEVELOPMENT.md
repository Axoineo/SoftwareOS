<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Development guide

## Fresh checkout

Use Git, GNU Make, Python 3.11 or later, a Linux C toolchain with `cc` and Rust with Cargo, rustfmt and Clippy. The [toolchain file](rust-toolchain.toml) pins Rust 1.93.0. With rustup installed, the first invocation in this directory can download the pinned components. An offline worker must provision them beforehand. Use a normal user account.

```sh
# Licensed under GPL-3.0-or-later
make setup
make check
```

The current workspace needs no external Rust crates or Python packages for these checks. [REUSE lint](CONTRIBUTING.md) runs separately in licensing CI.

## Command reference

| Command | Scope |
| --- | --- |
| `make help` | Show available commands and ticket assignments |
| `make setup` | Check prerequisites and inspect locked workspace metadata |
| `make check-plan` | Check license policy, backlog dependencies, both TOML fixtures, the VM harness and the planning tests without Rust |
| `make format` | Apply rustfmt to workspace sources |
| `make lint` | Check formatting and run Clippy with warnings denied |
| `make test` | Run Cargo tests, including actual failing Make invocations |
| `make check` | Verify prerequisites, then run planning checks, lint and Rust tests |
| `make build` | Compile all current Cargo targets, presently the contract tests |
| `make vm` | Verify a supplied baseline digest and boot it in a headless UEFI guest. See [B01](#b01-baseline-boot). |
| `make clean` | Clear the local Cargo target directory, keeping image and evidence files under `out/` |

The [Makefile](Makefile) registers pending work. Each pending command fails with its ticket ID. B02 owns `resolve` and `iso`, Q01 owns `bench`, I01 owns `smoke`, D01 owns `image`, R04 owns `upgrade-test` and `recovery-test`, and L01 owns `release-check`. Replace a pending entry and its [negative test](tests/commands.rs) together. Keep image creation, disk operations and release signing out of ordinary checks.

## B01 baseline boot

This optional integration test uses Archiso’s stock `baseline` profile on x86-64. The [official monthly installer](https://wiki.archlinux.org/title/Archiso) uses `releng` and a different boot menu. Keep the baseline private, disconnected and disposable. No SoftwareOS applications or hardening are present.

### Build in a disposable Arch worker

Provision a clean worker with Python 3.11+, Archiso, GRUB, current Arch signing keys and access to a trusted, complete package mirror. Use a reviewed copy of the repository and a fresh writable directory. Keep administrator access, package hooks and generated system files in the worker. The preflight only reads the profile. The build always uses the worker's installed profile, never a caller-supplied one.

```sh
# Licensed under GPL-3.0-or-later
builder="$PWD/build/bootstrap"
"$builder"
mkdir -p out/b01
cd out/b01
"$builder" --build-in-worker
```

The builder writes its command, ISO and SHA-256 sidecar into a new `baseline-*` directory. Retain the build log and the trusted checksum separately from any untrusted transfer. Copy only the ISO and evidence back to the test machine. Verify the origin before booting. A digest cannot authenticate an unknown publisher.

### Boot as an ordinary user

Use QEMU's x86-64 system emulator with sandbox support and the non-Secure Boot x64 OVMF firmware. From the checkout root, supply the path to the ISO and the 64-character digest printed by the trusted build.

```sh
# Licensed under GPL-3.0-or-later
make vm ISO="$ISO" ISO_SHA256="$ISO_SHA256"
```

The runner defaults to software emulation (`ACCEL=tcg`), two vCPUs and 1536 MiB. Use `ACCEL=kvm` only on a worker with KVM access. It searches standard Arch and Debian firmware paths. If needed, set both `OVMF_CODE` and `OVMF_VARS` to a matching x64 pair from one package. Size checks detect mixed flash layouts but cannot authenticate the files.

Only a fresh copy of the firmware variables is writable. The guest gets a read-only CD, no attached data disk, no shared folders and no NIC. The runner edits the stock GRUB entry in memory to add the serial console and kernel information messages for this boot. It requires the x86-64 UEFI menu, Linux kernel output and an Arch login on ttyS0. The runner targets the Archiso 92 GRUB layout. It fails on an unexpected menu, early exit, panic or 300-second timeout. The VM stops at the login prompt without signing in.

Each launch stores `serial.log`, `qemu.log`, `SHA256SUMS`, `command.txt` and `report.json` under a new `out/b01/run-*` directory. The report includes QEMU arguments, firmware hashes and GRUB input. Use `make vm` for a replay with clean variables. Review logs and paths before sharing. Running `make check` uses only local fixtures and pipes, with no guest launch or downloads.

## Development workflow

- Check [progress](PROGRESS.md) and [ticket dependencies](SoftwareOS/backlog.json). Use a branch per task and keep changes to the assigned scope. Preserve the standalone planning checks in `SoftwareOS/`.
- Add Rust members to the root workspace. Inherit edition and license, review dependency provenance, licensing and resource cost, update the single lockfile deliberately and arrange offline inputs. Keep generated files in `target/` or `out/`.
- Add positive and negative tests. Follow [contribution rules](CONTRIBUTING.md) for new files. Record decisions affecting trust boundaries, schemas or upstream choices in [docs/adr](docs/adr/).
- Report the ticket, source revision, environment, exact commands, results, unresolved failures and skipped checks. Include measured impact, sanitized logs, artifact hashes and rollback steps where applicable. Update [progress](PROGRESS.md) with acceptance evidence. Coordinate changes to shared manifests and ticket status with the integrator.

For standalone planning checks in `SoftwareOS/`, run `python3 tools/check.py` followed by `python3 -m unittest discover -s tests`. These validate proposed inputs only.

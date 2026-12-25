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

Run `make setup` before the first build and after a lockfile change. It fetches the exact Rust dependencies from [Cargo.lock](Cargo.lock). Provision the same Cargo cache on offline workers. The checks use the Python standard library. [REUSE lint](CONTRIBUTING.md) runs separately in licensing CI.

## Command reference

| Command | Scope |
| --- | --- |
| `make help` | Show available commands and ticket assignments |
| `make setup` | Check prerequisites, fetch locked crates and inspect workspace metadata |
| `make check-plan` | Check license policy, backlog dependencies, the lock and profile, VM harness and planning fixtures without Rust |
| `make fixtures` | Generate the reviewed P01 Blender recipe and three-packet capture in a new output directory |
| `make fixtures-verify` | Generate the same inputs, verify packet filters in TShark and reopen and render the project in Blender |
| `make format` | Apply rustfmt to workspace sources |
| `make lint` | Check formatting and run Clippy with warnings denied |
| `make test` | Run Cargo tests, including actual failing Make invocations |
| `make check` | Verify prerequisites, then run planning checks, lint and Rust tests |
| `make bench` | Collect a read-only Linux resource report. See [controls and timing](BENCHMARKS.md). |
| `make build` | Compile the catalog library and all workspace test targets |
| `make resolve` | Fetch missing snapshot files and verify the complete reviewed package lock |
| `make iso` | Verify the cached inputs offline and make one development ISO in a new disposable root |
| `make rebuild-check` | Make two independent images and compare their installed packages with the lock and each other |
| `make vm` | Verify a supplied ISO digest and boot it in a headless UEFI guest. See [B01](#b01-baseline-boot). |
| `make vm-selector` | Boot the live ISO and exercise tty1 with a virtual keyboard and screen checks |
| `make graphics-test` | Exercise a private headless labwc session with a GTK test window |
| `make vm-graphics` | Repeat the keyboard checks and verify return from labwc in a disposable guest |
| `make vm-hardening` | Run the live security probe and three recovery scenarios in disposable UEFI guests. See [Q02](#q02-live-hardening). |
| `make vm-blender` | Run A01 in a disposable guest with Blender. Uses the same firmware, ISO and host tools as A02. |
| `make vm-wireshark` | Run the A02 offline workflow on a Wireshark image with the A02 runner. Uses `ISO`, `ISO_SHA256`, `ACCEL`, `OVMF_CODE` and `OVMF_VARS`. Requires `debugfs`, `mke2fs` and Tesseract English. |
| `make smoke` | Check 20 switches, one interrupted launch, file preservation and selector measurements in one disposable I01 guest |
| `make image` | Create a new private UEFI test disk from an audited ISO. See [D01](#d01-installed-disk). |
| `make vm-image` | Test a clean boot and rejection of a corrupted copy |
| `make installer-preview` | Show the D02 plan in a disposable VM and wait for explicit confirmation |
| `make vm-installer` | Exercise five refusal or interruption cases and a complete VM installation |
| `make login-image` | Build a private D03 disk with authenticated login from the audited ISO |
| `make vm-state` | Check two independent installs, authenticated reboots and home storage recovery |
| `make hardware-iso` | Build a private reference test image with verified read-only workflow inputs |
| `make vm-start` | Show each way a start can look: the start picture, its messages, a slow start and every kind of failure. `CASES="normal slow"` runs some of them. |
| `make vm-hardware` | Boot the live ISO on a simulated 16 GB USB stick, exercise graphics and check both reports through their final page |
| `make vm-windows` | Close, maximize, move and resize the windows of every live application with a virtual mouse |
| `make progress` | Refresh the README bar from the release dependencies |
| `make clean` | Clear the local Cargo target directory, keeping image and evidence files under `out/` |

The [Makefile](Makefile) registers pending work. Each pending command fails with its ticket ID. R04 owns `upgrade-test` and `recovery-test`, and L01 owns `release-check`. Replace a pending entry and its [negative test](tests/commands.rs) together. Keep image creation, disk operations and release signing out of ordinary checks.

The README progress bar counts completed tickets in the dependency tree for L03, including L03 itself. Each ticket counts once, regardless of effort. After changing a dependency or status, run `make progress` and commit the README with the backlog and evidence. Only mark a ticket done after its acceptance checks pass. The checked-in bar also works offline. `make check-plan` verifies it.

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

## B02 locked live image

Use a disposable x86-64 Arch Linux worker with reviewed sources and a private checkout. Run as an ordinary user with Bash, GNU Make, Python 3.11+, pacman, archlinux-keyring, curl, GnuPG including gpgv, bsdtar, util-linux, shadow, a C compiler, pkg-config and GTK 3 development files matching the live ABI. The worker needs user namespaces and subordinate UID and GID ranges with working `newuidmap` and `newgidmap`. Provision the pinned Rust toolchain and run `make setup` before disconnecting the worker. Keep host storage devices, personal files and production keys away from this worker. Never substitute sudo if namespace setup fails.

1. Review [the snapshot](locks/snapshot.toml), [base roots](profiles/live/packages.x86_64), [application profile](profiles/live/applications.toml) and [lock](locks/arch-x86_64.json). Run `make resolve` with HTTPS access to the Arch Linux Archive. Save the verified `out/b02/inputs/` databases and `out/b02/cache/` packages and detached signatures together. A changed file stops resolution. Investigate the mismatch and quarantine the suspect copy before retrying.
2. Disconnect the worker. Run `make iso` for a single build or `make rebuild-check` for the two-build acceptance test. Each run prints its own `out/b02/build-*/` directory. Inspect `build.log` and `command.txt`. A failed build can leave a partial worker directory. Retain logs and discard the disposable worker after testing.
3. In each completed `artifacts/` directory, run `sha256sum -c SHA256SUMS`. Retain the trusted build output separately. The printed ISO digest identifies this specific build.
4. From the checkout root, run `python3 -B tests/build/inspect_iso.py "$ARTIFACTS"` for each trusted local artifacts directory. Set `ARTIFACTS` to its path and provide `dump.erofs` from erofs-utils on PATH. The check uses temporary space for one live filesystem, compares package records and signatures against the checkout, verifies the local database signature and reads the live overlay without mounting it. The public key from the build checks internal consistency only.
5. Once image construction finishes, use the ISO and SHA-256 values printed by the builder with `make vm ISO="$ISO" ISO_SHA256="$ISO_SHA256"`. For a SoftwareOS image, inspect `out/b02/run-*/report.json` and `serial.log` for a SoftwareOS UEFI menu, kernel and ttyS0 login. This checks the separate serial login prompt. See U01 below to test the application selector.

The [build decision](docs/adr/0002.md) explains the trust boundary and what the comparison proves. These are internal development images. Complete [source and distribution review](docs/RELEASING.md) before sharing any image.

**Profile.** [`profiles/live/`](profiles/live/) is a complete profile of our own for `mkarchiso`. Nothing comes from the profiles that Archiso ships, so an Archiso update cannot add a service, a menu entry or a name. [`profiledef.sh`](profiles/live/profiledef.sh) holds the names and formats of the medium, and the builder reads them from there. [`os-release`](profiles/live/airootfs/etc/os-release) is the system's only record of its name. [`pacman.conf`](profiles/live/pacman.conf) leaves out Arch's record and logos at install time. Pacman refuses a package whose files already exist, so our record lies in `/etc`, which programs read before `/usr/lib`. The [proposal](docs/proposals/first-run.md#name) lists every place with a name.

**Start entries.** The [boot menu](profiles/live/grub/grub.cfg) has three and stays hidden. The first one starts by itself after three seconds, shows the [start picture](#start-picture) and errors, and runs from the medium. To open the menu, press Esc once a second until it shows, because nothing on the screen says when its three seconds begin. "SoftwareOS with messages" shows every message and no picture. Use it when a start hangs. "SoftwareOS in memory" copies the system first, so that the medium can be removed. It needs more memory than the size of the image. The medium starts on UEFI PCs only.

`mkarchiso` writes a loader that reads this menu with GRUB's `configfile`. That clears the PC maker's logo from the screen, and a second Esc leaves the menu for GRUB's command line. The [worker](build/worker.sh) puts `source` in its place, in the unpacked copy of the tool only. The build stops if an Archiso update changes that line, and the inspection reads both loaders of the finished image.

### Start picture

Plymouth shows the PC maker's logo, a loading circle and the SoftwareOS logo until the selector takes over. SoftwareOS has one [theme](profiles/live/airootfs/usr/share/plymouth/themes/softwareos/softwareos.plymouth), its own [settings](profiles/live/airootfs/etc/plymouth/plymouthd.conf) and its own [start file hook](profiles/live/airootfs/etc/initcpio/install/plymouth). None of the package's themes is installed. The builder takes both logos from [`assets/branding/boot`](assets/branding/boot/) and the circle from the verified Plymouth package. The audit compares them in the system and in the start file.

Esc switches between the picture and the messages. After a minute one line under the circle says so. The start file prints nothing, so an Esc in the first second or two stops the circle, and the messages follow when the system has some. Once the graphics driver has loaded, Plymouth writes each message twice, because it counts the firmware's screen and the driver's as two. The picture ends before every text that a person has to read. A [setting](profiles/live/airootfs/usr/lib/systemd/system/plymouth-quit.service.d/softwareos.conf) for Plymouth's last unit first tells systemd to stop its messages, so none of them flash up before the selector. `plymouth.enable=0 disablehooks=plymouth` on the kernel line starts without it, as the other two entries do. With a serial console on the kernel line Plymouth shows messages instead, so only `make vm-start` sees the picture. It opens no serial console and compares the screen itself. In the normal case nobody presses a key, and the firmware's logo has to stay on the screen until the picture.

```sh
# Licensed under GPL-3.0-or-later
make vm-start ISO="$ISO" ISO_SHA256="$ISO_SHA256" ACCEL=kvm
```

Each case is a fresh guest, and a disposable overlay disk adds the service that fails, hangs or stops the kernel. The screens and `report.json` are in `out/start/run-*/`. A guest shows the logo of its own firmware in place of a PC maker's. Only a real PC can show how the picture survives the change from the firmware's screen to the graphics driver.

### Refresh the snapshot

Choose a single archive day and independently check both database hashes. Update both dates and digests in `locks/snapshot.toml` together. Start with a fresh `out/b02/` in a new worker. Run `python3 build/resolve.py --update` to propose a replacement lock. Review additions, removals, provider choices, licenses, signatures and source availability. Repeat `make resolve`, `make check`, `make rebuild-check` and the VM test. Keep the previous revision and matching cache for rollback. Changing a live package root or builder tool also requires a reviewed lock refresh.

## C01 trusted catalog

Replace the contents below the SPDX header in [applications.toml](profiles/live/applications.toml) with your choice of reviewed IDs. For a calculator-only image, use `applications = ["galculator"]`. The builder adds each selected manifest’s packages to the base roots and the selector lists entries by ID. Optional `menu_only` entries add no packages and can show missing dependencies during development. Both lists must contain unique, disjoint IDs. Keep at least one entry across the two lists.

When the package set changes, run `python3 build/resolve.py --update` in the profile checkout, review the lock diff and follow [B02](#b02-locked-live-image). Never reuse an unrelated profile's lock. The base package file is reserved for OS components.

Run `python3 -B tests/build/independent.py` after `make setup` to repeat the CI check. It compiles the shared components and runs Rust tests in a temporary workspace with only a synthetic editor manifest. Application qualification still requires a real guest.

To exercise the calculator-only image after [inspection](#b02-locked-live-image), run `ACCEL=kvm ISO="$ISO" ISO_SHA256="$ISO_SHA256" python3 -B tests/vm/galculator.py` with the A02 VM prerequisites. It uses the shared guest toolkit to start the app twice, verify the displayed result of 123 + 456, close it and reload the selector. Check screenshots and the report under `out/galculator/`. This example requires no other application manifest.

To add a native Wayland application, submit a schema 1 manifest named after its ID with the owning package first. Review the executable, dependencies, permissions, services, licenses and session needs. Cargo runs the Python 3.11+ catalog validator at build time. Run `make check`, rebuild the image, inspect it and run `make vm-selector` against the same profile. Qualify launch, dialogs, file handling, shutdown, crash recovery and resource usage separately. A catalog entry alone establishes no compatibility guarantee.

The [catalog contract](docs/adr/0003.md) defines the eight fields, trust checks and failure handling. Run `cargo test --locked --offline -p softwareos-catalog` after setup. The unit tests read the supplied manifests directly, exercise disposable files with the test user's UID and simulate package availability. Production always checks UID 0.

On Arch, separately run `cargo test --locked --offline -p softwareos-catalog local_arch_package_queries -- --ignored` to check the installed pacman client and its owner through read-only queries. The ordinary CI worker has no Arch package database. Neither test launches an application.

## P01 application fixtures

Follow the [fixture guide](tests/fixtures/README.md) for expected frames, scene settings and redistribution rights. `make fixtures` needs only Python. Run `make fixtures-verify` on a disposable worker with trusted Blender and TShark binaries. Record the versions and retain the generated checksums alongside each run. To change an input, review the generator and expected results, reproduce the change independently, then update the pinned digest and tests together.

## U01 live selector

Follow the [locked build procedure](#b02-locked-live-image). For the U01 test, provide QEMU and OVMF as in B01 plus the Tesseract command and English trained data on the test host. Neither OCR nor QEMU runs inside the live image. Set `TESSDATA_PREFIX` if the model is outside the default installation.

```sh
# Licensed under GPL-3.0-or-later
make vm-selector ISO="$ISO" ISO_SHA256="$ISO_SHA256"
```

The [runner](tests/vm/selector.py) opens the verified CD read-only in a fresh UEFI guest with no network, data disks or host shares. QEMU monitor commands use private process pipes. The runner lets the default GRUB entry start by itself and checks the VGA console after each keyboard action. See `out/u01/run-*/` for the report, boot menu log, screen captures and OCR text. Review screenshots when recognition fails. The serial test and keyboard test use different consoles.

For a manual test, use the same disposable media settings. At tty1 check the live identity, seat and application list. Move with the arrow keys and press Enter to recheck the highlighted application and start it. Esc cancels and returns to the first entry. R reloads the catalog and stays on the same application. Letters act at once, without Enter. A malformed catalog disables selection. The supervisor tests exercise failure, replacement and retry with in-memory fixtures. No host catalog changes are needed.

The [software list](docs/proposals/first-run.md#software-list) of the planned first start uses the same text screen. No image contains it yet. Try it in any terminal with a list from a file. The [example](crates/selector/examples/software/main.rs) describes the format. It downloads and installs nothing.

```sh
# Licensed under GPL-3.0-or-later
cargo run --locked --offline -p softwareos-selector --example software -- "$LIST"
```

## G01 graphics lifecycle

Run the [graphics probe](docs/adr/0005.md) as an ordinary user. For the headless test use a systemd user session on cgroup v2, labwc with wlroots, GTK 3 development files, pkg-config, a C compiler and a font. No real display, input devices, graphics drivers or VM are needed for the headless backend. It defaults to `/usr/bin/labwc`. To use a trusted private extraction, set `G01_LABWC` and `G01_LIBDIR` to absolute paths for the executable and libraries. These variables apply only to the host example.

```sh
# Licensed under GPL-3.0-or-later
make graphics-test
```

Expect ten closes followed by one forced window exit and one forced compositor exit. Every trial checks the window painted, a duplicate was refused and the cgroup contains only the runner after cleanup. A Wayland disconnect message is expected when labwc is killed. Retain the process events for diagnosis. The test uses a fixed user scope so concurrent runs conflict.

To test the console transition, follow the U01 procedure with the new ISO and run the following command.

```sh
# Licensed under GPL-3.0-or-later
make vm-graphics ISO="$ISO" ISO_SHA256="$ISO_SHA256"
```

The guest uses a standard QEMU VGA display. The runner presses G in the selector, looks for the first test window, checks the result on tty1 and reloads the catalog with R. Inspect `out/g01/run-*/` for screenshots, OCR text and the VM report. For manual testing in the same disposable guest, leave the window alone until the automated checks finish. The first window stays open for eight seconds. The probe cannot open arbitrary commands, Blender or Wireshark.

## Q02 live hardening

[ADR 0006](docs/adr/0006.md) explains the policy. `make check` runs its negative tests offline. The `inspect_iso.py` step in [B02](#b02-locked-live-image) also audits accounts, units, modes, secrets, boot entries and the initramfs of a built ISO. It needs `fsck.erofs` and `dump.erofs` from erofs-utils, `unshare` and the builder's subordinate ID ranges.

The offline profile omits cloud provisioning, SSH and guest integration agents. Keep Python explicit for the [Q01 sampler](BENCHMARKS.md). A [pacman hook](profiles/live/airootfs/etc/pacman.d/hooks/91-softwareos-capabilities.hook) removes file capabilities from every program on install and upgrade, whichever application brings them. Wireshark's `dumpcap` is one example. Do not add per-package capability hooks. Verify the final filesystem with the same ISO audit. Offline analysis needs no capture privileges.

Then check the running system. Provide QEMU and OVMF as in B01, plus `mke2fs` from e2fsprogs.

```sh
# Licensed under GPL-3.0-or-later
make vm-hardening ISO="$ISO" ISO_SHA256="$ISO_SHA256"
```

Four fresh guests boot the unmodified ISO. The first adds a root [probe](tests/vm/probe.sh) through a disposable Archiso overlay disk. It lists listeners, units, sessions and privileged files, then attempts forbidden actions as the live user. The others request missing media, an initramfs break and emergency mode, send a command and require a restart. Set `ACCEL=kvm` where available. Inspect `out/q02/run-*/`. Run this after builds and benchmarks finish.

When a package change reports an unreviewed unit, find out what it does. Mask it in [the builder](build/image.py) unless the session needs it. Add it to the reviewed list in [the audit](tests/build/audit_live.py) only with a reason in the ticket.

## I01 live integration

Use a locally built, audited image and matching checkout. Run the [A01](#a01-graphical-creation), [A02](#a02-offline-wireshark) and [Q02](#q02-live-hardening) checks first. Use the same ISO variables and host prerequisites. Reserve the machine for one guest at a time.

```sh
# Licensed under GPL-3.0-or-later
make smoke ACCEL=kvm ISO="$ISO" ISO_SHA256="$ISO_SHA256"
```

The default pair comes from the installed IDs in the live profile. For larger menus set `SMOKE_APPS` to two space-separated installed IDs in the intended order. Each needs a [reviewed test adapter](tests/vm/workloads.py). The first must support interruption. Never execute a command or import a module from catalog data.

The runner starts each application, saves work and returns to the selector. The first application is interrupted once after it reloads the project. It must report the failure and recover. The test requires 21 successful alternating launches for 20 switches. The additional interrupted attempt does not count. Every return checks the saved bytes of all projects created so far and the identity of the guest and selector. Each revisit must use a fresh evidence directory.

The disposable overlay adds test fixtures and an ordinary-user observer. It uses ext4 without a journal so host readback can see flushed checkpoints. Keep this disk private and disposable. The observer samples the application scope during its lifetime, waits for its removal and takes one Q01 interval at the selector. Review `out/i01/run-*/report.json`, the per-launch `scope-*.json`, `benchmark.json`, `result.json`, screenshots and recovered files. Workflow durations include automation and validation. Guest measurements support functional review only. Follow the [benchmark protocol](BENCHMARKS.md) for comparisons.

After the run, archive the exact ISO with its adjacent lock and inventory, smoke evidence and matching Q02 report. Use the verified `ISO` and `ISO_SHA256` environment variables and the directories printed by the two runners.

```sh
# Licensed under GPL-3.0-or-later
python3 -B tests/vm/candidate.py "$SMOKE_RUN" "$HARDENING_RUN"
```

This creates a private directory under `out/i01/`. Run `sha256sum -c SHA256SUMS` from inside it. The archive excludes mutable disks and firmware. It may contain local paths, screenshots, process details and generated work. Keep it private. Public media require [release review](docs/RELEASING.md).

## H01 live hardware checks

Use a private ISO built with the [locked profile](#b02-locked-live-image). For a full physical test of the reference workflows, use a disconnected disposable build worker with the trusted [P01 readers](tests/fixtures/README.md#generate-and-verify) on PATH. Run `make hardware-iso` as the ordinary builder. It regenerates the P01 inputs, verifies the capture, renders and reopens the project and packs only the two data files. Temporary homes isolate the readers' settings. The generated project can contain build paths. Keep the output private.

The `softwareos-hardware-test-*` image uses LZ4 for faster test builds. Its fixture inventory is `fixtures.sha256` beside the ISO. The public build path `make iso` retains the upstream compression settings and omits these inputs. A different catalog may use its own workflow data. The selector and hardware probes do not depend on the reference readers.

Verify `SHA256SUMS` and run `python3 -B tests/build/inspect_iso.py "$ARTIFACTS"` against the trusted local artifacts directory before the VM check. Inspection compares the exact test files, hashes, owner and permissions and rejects test data on ordinary images. Use the [U01 tools](#u01-live-selector), space for a sparse 16,000,000,000-byte file and a fresh OVMF variable store.

```sh
# Licensed under GPL-3.0-or-later
make vm-hardware ISO="$ISO" ISO_SHA256="$ISO_SHA256" ACCEL=kvm
```

The runner verifies the copied payload before extending the file and attaches it read-only on an emulated USB controller. It accepts no destination argument. Under `out/h01/run-*/` retain the command, serial log, report and screen captures. The test exercises the catalog, the graphics lifecycle, opening both reports and returning to the menu. A VM without accelerated graphics can legitimately show failed hardware findings. Only a physical machine can qualify H01.

Run `make vm-windows` with the same variables. It uses a virtual mouse to close, maximize, move and resize the windows of every application in the live profile.

On the live tty1 selector, press a letter. It acts at once.

| Key | Action |
| --- | --- |
| H | Show the hardware report and per-device renderer probes. Photograph the report pages for the test record. |
| D | Watch displays for 60 seconds. Disconnect and reconnect an external display once during that interval, allowing time for detection between changes. Wait for the report. |
| G | Check the compositor and test window. Returning to the selector tests cleanup. This alone cannot verify GPU acceleration. |

Use Enter for the next page and Esc to leave the report early. The latest JSON for each action is private to the live account at `/run/user/1000/softwareos-hardware.json` and `/run/user/1000/softwareos-display.json`. These files disappear when the session runtime is removed. The console does not export files to another disk. Record the ISO digest and photograph the necessary pages before shutting down. Keep raw hardware evidence private.

Use the [physical checklist and result sheet](docs/hardware/qualification.md) to record hardware, monitor and application evidence. Confirm the active display and accelerated application renderer refer to the GPU under test. A spare GPU with a working render node does not establish that the display used it. If a connector cannot report a hotplug event, record that limitation and arrange a second test on a suitable port. Keep the ticket open while required evidence is missing.

## D01 installed disk

Use a disconnected [B02 worker](#b02-locked-live-image) with working subordinate IDs. Install Bubblewrap, erofs-utils, e2fsprogs, cryptsetup, mtools, systemd-ukify with its Python dependencies, OpenSSL and sbsigntools in the worker. Keep at least 30 GiB free for scratch files. Use a filesystem supporting sparse files and extended attributes. Follow the B02 inspection procedure first. Supply the audited local ISO and its trusted SHA-256. The builder checks the digest, package inventory and selected catalog. Never process an untrusted ISO.

```sh
# Licensed under GPL-3.0-or-later
make image ISO="$ISO" ISO_SHA256="$ISO_SHA256"
make vm-image DISK="$DISK" DISK_SHA256="$DISK_SHA256" ACCEL=tcg
```

Set `DISK` and `DISK_SHA256` from the first command's output before running the second. The builder creates a new 20 GiB sparse regular file in a private `out/d01/build-*/` directory. It accepts a size in whole MiB through `DISK_MIB` (18178–65536). It has no destination argument. No sudo, host mounts, loop devices or host EFI updates are needed. Keep the build report, GPT readback and public test certificate with the disk. The test signing key is temporary. See [ADR 0008](docs/adr/0008.md) for the trust boundary and state layout.

Use the [B01 OVMF pair](#boot-as-an-ordinary-user) and optionally `ACCEL=kvm`. The runner hashes a private copy and checks its GPT. The first guest must demonstrate a verified read-only root and write a file as UID 1000 on the separate home filesystem. After shutdown the runner flips one bit in the copy, starts with fresh variables and requires an explicit dm-verity corruption report for data block zero and a kernel panic. A timeout or a generic boot failure fails the test. The original stays unchanged. Retain the serial logs, QEMU diagnostics and successful report in `out/d01/run-*/`. Discard failed builds and temporary media with the worker. No login, installer, rollback or physical hardware qualification is part of this check.

An installed disk shows its messages on the screen and names no serial port. The runners add `console=ttyS0,115200n8` for one boot through the virtual firmware (`SERIAL` and `SCREEN` in [`boot.py`](tests/vm/boot.py)). For a VM of your own with a serial log, copy the `-smbios` option from the `command.txt` that a [recovery run](docs/handoffs/I02-recovery-runner.md) saves for each boot. It has no effect with Secure Boot on.

## D02 installer preview

Use a disposable x86-64 worker with the [D01 tools](#d01-installed-disk), GNU cpio, GNU objcopy, QEMU and OVMF. Keep the verified `mkinitcpio-busybox` archive in the B02 package cache. Allow space for two additional copies of the source disk. Run as an ordinary user. Set `DISK` to the **source** raw file from `make image` and `DISK_SHA256` to its trusted digest. The runner creates the destination itself.

```sh
# Licensed under GPL-3.0-or-later
make installer-preview DISK="$DISK" DISK_SHA256="$DISK_SHA256" ACCEL=kvm
make vm-installer DISK="$DISK" DISK_SHA256="$DISK_SHA256" ACCEL=kvm
```

Use `ACCEL=tcg` without KVM. The interactive command shows the source digest, virtual target serial, capacity and proposed partition layout. Press Enter to cancel. Only the exact displayed phrase containing the new serial authorizes a copy. On success, the runner checks the installed disk's full hash and GPT, then boots that disk alone through UEFI. The guest powers off after its storage check.

The automated command supplies answers only for its own disposable guests. It tries a wrong serial, a mounted filesystem, cancellation, a same-size hot-swap after preview, a forced stop after the first flushed write and a successful install. See [ADR 0009](docs/adr/0009.md) for the checks and limitations.

Each run prints its private `out/d02/run-*/` directory. Retain the report, commands and serial and QEMU logs for review. The successful automated target is `install/target.raw`. Interactive runs use `interactive/target.raw`. Use only a target whose report records `COPIED` after a successful boot. Discard cancelled and incomplete disks and rerun with new media. Keep the source and its clones separate because their partition IDs match. These commands have no physical installation mode.

## D03 installed login

Use the [D01 worker](#d01-installed-disk), the [D02 installer prerequisites](#d02-installer-preview), an offline Rust toolchain and Tesseract with English data. Use the reviewed checkout matching the audited ISO and catalog. Supply the trusted ISO digest as in D01. Allow space for the source, its verified copy, two destinations and scratch files. All four raw disks have a logical size of 20 GiB each by default. Use a private worker with sparse file support. Reserve the guest slot for this run.

```sh
# Licensed under GPL-3.0-or-later
make login-image ISO="$ISO" ISO_SHA256="$ISO_SHA256"
# Use the DISK and DISK_SHA256 printed by this successful login-image build.
make vm-state DISK="$DISK" DISK_SHA256="$DISK_SHA256" ACCEL=kvm
```

The [login image](docs/adr/0010.md) replaces the automatic D01 storage check. Only use the new disk with `vm-state`. The runner performs two D02 installs. Each receives a separate firmware UUID and variable store. It enrolls a disposable password on tty1, tests a wrong password, signs in as `live`, toggles order with O and pins the highlighted entry with P. It powers off and signs in again with the same VM identity. A maintenance guest checks the saved preferences and a synthetic project, fills the guest home partition, remounts it read-only and verifies successful writes after recovery.

Keep `out/d03/build-*/build.json`, `out/d03/run-*/report.json`, serial logs and screenshots private. The report requires two different identity digests. Inspect the failed phase if there is no report. Start each retry with fresh targets. Never use personal passwords, attach both clones to one normal boot or publish enrolled disks. The automated test passwords are discarded. For an interactive development VM, boot a fresh copy of the login image alone with a unique persistent firmware UUID, a private OVMF variable store, a VGA console and no network or host disks. Preserve that UUID to log in again.

## I02 installed system checks

Use a disk from `make login-image` on the [D03 worker](#d03-installed-login). Both runners only read `DISK` and work on private copies. They also need e2fsprogs. Reserve the guest slot and leave the computer otherwise idle, because screens are read with time limits.

```sh
# Licensed under GPL-3.0-or-later
make vm-recovery DISK="$DISK" DISK_SHA256="$DISK_SHA256" ACCEL=kvm
make vm-performance DISK="$DISK" DISK_SHA256="$DISK_SHA256" ACCEL=kvm
```

The [recovery cases](docs/handoffs/I02-recovery-runner.md#cases) move, damage and repair copies of a used disk. The user's files must stay identical, and a refused start must say why on the screen. `CASES="identity disk-types"` runs only some of them. The [performance run](docs/installation/performance-run.md) is the I01 suite on an installed disk. Neither completes I02 before H01 has passed on a PC.

## A01 graphical creation

Build and inspect the [locked image](#b02-locked-live-image) with the Blender example enabled. Use the same verified ISO, firmware and host tools as [A02](#a02-offline-wireshark). Set `ACCEL=kvm` when available.

```sh
# Licensed under GPL-3.0-or-later
make vm-blender ACCEL=kvm ISO="$ISO" ISO_SHA256="$ISO_SHA256"
```

The [runner](tests/vm/blender.py) starts the catalog entry from the selector using the virtual keyboard. A disposable overlay supplies the digest-checked P01 scene recipe and a [Blender startup script](tests/vm/blender_guest.py) for the pinned Blender version. Neither script ships in the ISO. Check the startup path when updating Blender. Never use this test script with a personal project or persistent home.

The first launch creates the P01 project, opens it with embedded scripts disabled, renders frame 1 and opens the native Save As dialog. The runner captures the dialog, moves the virtual pointer into the file list, presses Enter, quits Blender and waits for the selector. It checks the saved copy and preview against the guest digests.

The second launch requires a different process ID and the same project digest. It reopens the saved copy with embedded scripts disabled, checks the scene and renders frame 1 again with Cycles on the CPU. P01 verifies both images for dimensions and colors of all three shapes. The runner checks the second return to the selector and reads the new render back from disk.

Inspect `out/a01/run-*/` for screenshots, OCR text, the project, PNG and `report.json`. The report separates the viewport backend and renderer from the Cycles device. KVM accelerates the guest CPU. It provides no evidence of GPU acceleration. This workflow uses application scripting for scene operations and does not qualify manual editing or hardware graphics.

## A02 offline Wireshark

Selecting an installed catalog entry and pressing Enter starts `softwareos-session` in `softwareos-app.scope`. It runs the application under a private labwc until a person closes it, then returns to the selector. See [ADR 0007](docs/adr/0007.md).

Once the image includes Wireshark, run the offline workflow in a disposable guest with the same variables as `make vm`. It needs `debugfs`, `mke2fs` and the Tesseract English model.

```sh
# Licensed under GPL-3.0-or-later
make vm-wireshark ACCEL=kvm ISO="$ISO" ISO_SHA256="$ISO_SHA256"
```

The runner adds the P01 capture to a private overlay disk and drives Wireshark with the virtual keyboard. Evidence goes to `out/a02/run-*/`. It includes screenshots, OCR text, the saved capture and `report.json`. The ISO stays read-only. Delete the run directory to discard the guest.

### Qualifying another application

Wireshark is one example. The [shared toolkit](tests/vm/apps.py) boots the ISO, adds read-only input files through the overlay disk, starts a catalog entry from the selector, types with the virtual keyboard, checks screen text and reads saved files back. A runner for another application supplies only its catalog ID and name, inputs, keyboard steps, expected screen text and a check of the saved file. Copy the structure of [the Wireshark runner](tests/vm/wireshark.py), and keep application shortcuts and assertions in the new runner, not in the toolkit. The toolkit retries up to three times if OVMF stalls before loading the ISO. Its screen matching treats letters that OCR confuses on the console font as equal. Pass an application's own error texts as `reject`, so an error dialog cannot satisfy a check.

If the Tesseract English model is not installed system-wide, point `TESSDATA_PREFIX` at a directory containing `eng.traineddata`.

## Development workflow

- Check [progress](PROGRESS.md) and [ticket dependencies](SoftwareOS/backlog.json). Use a branch per task and keep changes to the assigned scope. Preserve the standalone planning checks in `SoftwareOS/`.
- Add Rust members to the root workspace. Inherit edition and license, review dependency provenance, licensing and resource cost, update the single lockfile deliberately and arrange offline inputs. Keep generated files in `target/` or `out/`.
- Add positive and negative tests. Follow [contribution rules](CONTRIBUTING.md) for new files. Record decisions affecting trust boundaries, schemas or upstream choices in [docs/adr](docs/adr/).
- Report the ticket, source revision, environment, exact commands, results, unresolved failures and skipped checks. Include measured impact, sanitized logs, artifact hashes and rollback steps where applicable. Update [progress](PROGRESS.md) with acceptance evidence. Coordinate changes to shared manifests and ticket status with the integrator.

For standalone planning checks in `SoftwareOS/`, run `python3 tools/check.py` followed by `python3 -m unittest discover -s tests`. These validate proposed inputs only.

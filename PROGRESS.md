<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# SoftwareOS progress

## H01 · Live hardware preparation

**Integrated on 23 December 2026 and [passed on 25 December](#h01--second-physical-run--opus)** · Codex integrated the three [Opus handoffs](docs/handoffs/H01-live.md#opus-review) on `h01/live-hardware` from `c324351`. The reviewed remote commits are `eb5ab58`, `7adf411` and `7b1ca8c`. The two expected failures in the edge-case branch are resolved in the integration. All 27 focused tests passed, including peripheral firmware fallback, a shared filename across devices and a USB display behind a PCI controller.

The lock contains 503 verified packages with 493 live, SHA-256 `47f176097f346c243d21f427a3d69240c3cd201bab6c0e8f8de059e4423a859b`. The additional firmware packages, WHENCE and Mesa's Vulkan drivers use the existing snapshot. The maintainer approved the download of the drivers on 24 December. See [ADR 0011](docs/adr/0011.md) and the [physical test sheet](docs/hardware/qualification.md). The [first physical run](#h01--first-physical-run--opus) followed on 24 December.

**Alternate application** · In the isolated `out/h01/alternate-sicTte/` checkout the single-entry calculator catalog used 270 packages, 259 live. The ISO with SHA-256 `add2a1e27ef2c16e5d4f4504550244f57495a35e6879ed4ca8e0b852fe72bb15` passed inspection. Two launches calculated 123 + 456 = 579 and returned to the selector. The virtual USB graphics and report run passed in `out/h01/run-fuy4vyt8/` within that checkout. It used the earlier formatter draft and checks the shared lifecycle only.

**Private inputs** · The first P01 attempt couldn't locate the unpacked Blender modules. Setting the extracted resource directory fixed the reader setup. TShark checked all three frames and filter matches 1 and 3. Blender reopened the seven-object project and rendered the three expected colors. See `out/p01/run-er__e5sb/`. Only the project and synthetic capture go into the private hardware image.

**Review fixes** · On 24 December Codex went on a long rest and the maintainer gave Opus the lead. Opus fixed the [four review findings](docs/handoffs/H01-live-review.md#outcomes) on `h01/live-ready`. Applications fall back to software rendering when the GPU fails, and the GPU with the display renders. A failed H or D shows its cause, and the summary prints the values that the sheet asks for. No second person has reviewed these fixes. `make check` passed 740 Python tests, with 2 expected failures and 1 opt-in skip, and 54 Rust tests. The independent checks passed, and so did REUSE lint for 281 files.

**Graphics on more PCs** · Later on 24 December, on `i02/installed-fixes`. The image includes Mesa's Vulkan drivers, because OpenGL needs one on NVIDIA cards from 2018 on. With them, Blender drew its project through Vulkan on this computer's Intel GPU, in a sandbox without a display. A desktop that runs without a screen is now started again in software, where an application would have run invisibly. The check gave the right answer for the image's labwc in one failing and two working setups, and all 8 faults planted in it were caught. No second person has reviewed this. `make graphics-test` passed its twelve starts on this computer with the check active. `make check` and `make build` passed 776 Python tests, with 1 opt-in skip, and 56 Rust tests. The independent checks passed, and so did REUSE lint for 285 files.

**Hardware test image** · The image built from `049f653` has SHA-256 `d276144e5520b63d0c5ef097b6879ad1b32594a06b457b91934a1779dad6d862`. It passed its checksums and inspection. On 24 December it completed `make vm-hardware` as a virtual USB drive with UEFI and KVM, in `out/h01/run-eowgyzob/` of the worktree `/home/alice/softwareos-opus-i02-fixes`. The menu, twelve compositor starts and every page of H and D passed. The I01 suite passed on it too, with 20 switches between Blender and Wireshark. The guests have no render node, so both runs cover software rendering only. Two earlier images are not to be used: `5600b8e7…` has no Vulkan drivers, and `39679e2a…` never booted. The maintainer then ran it on a [real PC](#h01--first-physical-run--opus).

## D03 · Installed login and persistence

**Passed on 23 December 2026** · Codex reviewed Opus's `41ef015` in a separate checkout, verified the published `origin/d03/user-state` revision and merged it locally with `origin/main` at `b64e800`. See [the original store evidence](#d03--preference-state--opus), [integration handoff](docs/handoffs/D03.md#integration-response) and [ADR 0010](docs/adr/0010.md). The isolated store review ran 312 Python tests with one skip, passed 38 Rust tests and 36 alternate-catalog tests with the optional Arch query ignored, and passed REUSE for 221 files. See `out/d03/review.log`.

`make vm-state ACCEL=kvm` passed on the implementation in `a8c8ca5`. Both D02 targets matched the source SHA-256 and passed GPT inspection before the first UEFI boot. Each rejected an incorrect password and accepted its own disposable password at first login and again after shutdown. The maintenance guest checked the root-owned 0644 module, UID 1000 preferences and synthetic project, the exact `selector.order` value and a pinned catalog entry.

| Installation | Machine ID digest prefix across both boots | Project and preferences | Full and read-only home |
| --- | --- | --- | --- |
| First | `fee0affef95acd39` | Preserved | Both commands returned 4 then 3. Writes recovered. |
| Second | `3cf7d1a4c18b2a27` | Preserved | Both commands returned 4 then 3. Writes recovered. |

Cross-checked the report against the build digest, separate VM UUIDs, login captures, four power-off logs and each pair of `save.log` and `recover.log` files. See `out/d03/qualification2.log` and `out/d03/run-zua_0rs2/report.json`. Both `ensure` and `set` left saved preferences intact during refusal. After recovery, each guest changed the order, read it back and restored it. These are isolated VM copies with shared partition IDs, one local account each and unencrypted data. Version migrations use synthetic fixtures. H01 still needs real hardware. I02 must verify actual installed application workflows.

The initial installed selector correctly refused D01's symlink at `/var/lib/pacman`. D03 now bind-mounts the matching package database read-only there. The catalog still rejects symlinks. The review also added ownership and write-mode checks to the preference store's open files. The command allowlist test covers only the fixed Python interpreter and preference writer added here.

`make login-image` ran on a disposable worker using the I01 ISO, SHA-256 `e71e54f851ff768412c7f20cb72335eb84bfcb99f7103e94a7a5d544b5d9e8ac`. The unchanged package lock and new selector produced a private 20 GiB disk with SHA-256 `8c0f3d709991a4882ba4983042c1f24a338cb00176a722cc0c4f3d67b0755625`. See `out/d03/rebuild.log` and `out/d03/build-pjdwm69k/build.json`. A disposable overlay reached the installed menu and saved order and pin changes. The earlier OCR check read “name” as “nane”. The screen test now recognizes the order prefix and the storage probe checks the full JSON value.

`make check` ran 338 Python tests with 337 passing and the optional renderer test skipped. Rust passed 40 tests. `make build`, the [alternate catalog](tests/build/independent.py) with 38 passing Rust tests and `reuse --no-multiprocessing lint` for 239 files passed. The optional Arch package query was ignored in both Rust runs. See `out/d03/integrated.log`.

The [standing handoff procedure](docs/handoffs/README.md) lets Opus take independent H01 work during a review gap. The [application update proposal](docs/proposals/application-updates.md) is pending review. The current package lock and release dependencies are unchanged.

## D02 · Installer preview

**Passed on 23 December 2026** · Started `d02/installer-preview` after fetching origin and fast-forwarding main to `5bc9d74`. It includes both D01 and the H01 corrections in `949f46e`. The H01 fixture isolation and replacement catalog regressions pass. Hardware qualification remains open. Opus owns the independent D03 preference work in [the handoff](docs/handoffs/D02.md).

The [installer](docs/adr/0009.md) uses the reviewed 20 GiB D01 image from `out/d01/build-myx_miw5/`, SHA-256 `1ffbc6864050140bd56b8fed96df4c3aca70e0bd3f73c55535ed32693d8b5b9b`. The [worker commands](DEVELOPMENT.md#i02-installation-on-virtual-disks) created fresh virtual targets. The package lock, selector and source image are unchanged.

| KVM scenario | Observation |
| --- | --- |
| Wrong disk | The guest refused a mismatched serial before confirmation. |
| Mounted disk | The guest refused an ext4 target mounted read-only inside the guest. |
| Cancellation | The guest cancelled before opening the destination for writing. |
| Changed ID | QEMU removed the previewed disk and attached a different disk of equal size. The original confirmation failed. Neither disk had allocated blocks afterward. |
| Interrupted copy | The runner killed QEMU after the first flushed write. The partial disk contained body data and zeroes at both GPT regions. `sfdisk` found no partition table. |
| Successful installation | The entire target matched the source SHA-256. The GPT passed inspection. Booting the target alone through UEFI reached the storage probe with a read-only mapper root, writable state and a synced file read back as UID 1000. |

`make vm-installer ACCEL=kvm` passed all six cases. See `out/d02/qualification.log` and `out/d02/run-6i5m2o8r/` for the report, commands, serial logs and completed disk. Its 20 GiB sparse file used 5.9 GiB here. A separate `make installer-preview ACCEL=kvm` run with a blank answer cancelled and powered down. See `out/d02/cancellation.log` and `out/d02/run-pa_x4chr/`. The README now counts 14 of 26 release tickets.

`make check` passed 264 Python and 38 Rust tests, including 14 new D02 tests. The optional live renderer probe was skipped and the Arch package query was ignored. `make build`, the replacement catalog check with 36 Rust tests and REUSE lint for 224 files passed. See `out/d02/final-check.log`.

The power-cut test covers interruption during the body copy. A failure during the final header writes may leave a partial GPT. Discard any incomplete disk and start with fresh media. This whole-image preview preserves filesystem and partition IDs. It does not install to physical hardware, resize storage, create user accounts or verify first-boot identity.

## D01 · Installed disk

**Passed on 23 December 2026** on `d01/installed-image` from `8185c04`. The builder used the [I01](#i01--one-boot-live-integration) private ISO and the same reviewed inventory of 484 live packages. ISO SHA-256 was `e71e54f851ff768412c7f20cb72335eb84bfcb99f7103e94a7a5d544b5d9e8ac`. The profile, application manifests and lock are unchanged. [ADR 0008](docs/adr/0008.md) records the layout and test key policy. See the [build and VM commands](DEVELOPMENT.md#i02-installation-on-virtual-disks).

- `make image DISK_MIB=18177` rejected the disk before allocation. The minimum is 18178 MiB. See `out/d01/undersized.log`.
- The 20 GiB trial disk in `out/d01/trial/` has SHA-256 `9069d288f2702c0f6fbd7b056dec1e36757eec68e4b070d44ea454109c7d243e`. Both EFI signatures passed verification. The initial log reader expected a suppressed kernel banner. It now checks the initramfs, integrity setup, mount and shutdown messages.
- `make vm-image ACCEL=kvm` passed on a new copy in `out/d01/run-bkgaf93e/`. QEMU booted the disk alone with private OVMF variables and no network. The guest reported `/dev/mapper/root` mounted read-only, separate writable ext4 state and home, and a synced file read back by UID 1000. Changing one bit at byte 537920512 in the copy triggered a dm-verity error for data block 0 and a corruption panic before switch-root. The directory holds both serial logs, QEMU logs and the report.
- After an interrupted build, `make image` completed from the verified ISO in a fresh offline namespace. The disk in `out/d01/build-myx_miw5/` has SHA-256 `1ffbc6864050140bd56b8fed96df4c3aca70e0bd3f73c55535ed32693d8b5b9b`. Its 20 GiB sparse file used 5.8 GiB on this worker. `sfdisk --verify` passed. Geometry matched the trial disk, both B partitions were empty and the development certificate and partition IDs were fresh. On both disks I extracted both EFI files with mtools, verified their signatures with sbverify and compared the embedded UKI command line with the build report and partition IDs.
- The final `make vm-image ACCEL=kvm` run on the rebuilt disk passed both the clean guest and the damaged copy. The serial logs in `out/d01/run-5ewvmgws/` show the read-only mapper root, writable state and home and the specific dm-verity panic on the damaged copy. See `out/d01/rebuild.log` and `out/d01/qualification.log`.

`make check` passed 203 Python and 38 Rust tests, with one optional Arch package query ignored. `make build` passed. `make resolve` verified all 494 packages, including the build tools. `python3 -B tests/build/independent.py` passed 36 Rust tests with a replacement editor catalog. REUSE lint passed for all 215 files it checked. Logs are in `out/d01/check.log` and `out/d01/final-check.log`. The final run includes a test proving the runner preserves a read-only original and alters only the private copy.

The progress bar now counts 13 of 26 tickets for the first public release. D02 installer preview and D03 authenticated identity and persistence can start. [H01](docs/handoffs/D01.md#review-of-opus-commit-83f93fb) remains active. The hardware report passed 43 tests in a separate archive with the optional live renderer test skipped. Two additional review cases need corrections.

The test uses development keys and ordinary OVMF. Firmware signature enforcement, encrypted storage, inactive-slot upgrades, physical workflows and recovery remain unqualified. No machine disks, boot settings, production credentials or publication were involved. Discard the VM media to roll back. Retain the previous audited live ISO.

## I01 · Benchmark report review · Opus

**22 December 2026** on `i01/benchmark-review` from `ad1ea75`. [The validator](tools/check_benchmark.py) reads Q01 schema 1 reports and changes nothing. It recalculates CPU percentages from raw ticks, the six counter deltas and all 22 summaries. It also checks sample counts, sampling deadlines, missing counters, controls and sampler overhead. Failed, incomplete and inconsistent runs fail with exit status 1. Workload text is treated as opaque, so the checks are independent of the application. The [handoff](docs/handoffs/I01-bench.md) gives the interface and requests for Codex.

**Unit evidence** — 61 new tests start from a report written by the real sampler with a fake procfs and a simulated clock. Each test corrupts one aspect, covering failed status, a missing sample, early and late samples, regressed and stalled ticks, recalculated percentages, wrong deltas, a counter reset, each summary statistic, absent and null readings, required metrics and controls, overhead, NaN, duplicate keys, FIFOs and escape sequences. More than 300 fields each replaced with eight junk values caused no crash. Twelve deliberate faults planted in a scratch copy of the validator each failed at least one test.

**Existing reports** — The validator read six local reports and left their hashes unchanged. The Q01 host run `out/q01/run-mpwvkxn1/` passed with 120 samples, a latest sample 1.40 ms after its deadline and 0.518% of one core, matching the Q01 audit and SHA-256 `77acdb3e…`. A three-sample host run and the three-sample Q02 guest run passed with short-run warnings. The failed missing-PID run failed. Both reports from the earlier sampler revision failed because they lack `command` and delta fields.

**I01 guest reports** — Checked after Codex released the timed slot. All 22 reports in `out/i01/run-ido0yfcf/` passed with the committed validator, matching Codex's `validation.log` line for line, and all 22 fail with `--protocol` as expected for single-interval observations. The candidate copies are identical. No report records any control, so the build and workload are known only from the run directory. See the [handoff](docs/handoffs/I01-bench.md#i01-guest-reports).

`make check` passed 177 Python tests (61 new) and 38 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 36 Rust tests. REUSE lint passed for 196 files. Rust and REUSE ran from the main checkout's private `out/tooling/`. Logs are under `out/i01-bench/` in the review worktree.

A passing report is complete and internally consistent. That does not make it authentic, and it is not a performance result. All 13 controls are self-reported and unverified. Gauges are range-checked only. The report lacks the CPU count, USER_HZ and a settling timestamp, and paired reports are not compared. See the [limitations](docs/handoffs/I01-bench.md#limitations). No guest or timed run took place. The sampler, VM tests, README, profile, lock, commands and backlog are unchanged. See the [separate I01 result](#i01--one-boot-live-integration).

## A01 · Graphical creation workflow

**Passed on 21 December 2026** on `a01/creation-workflow` from `d4afde8`. The default example profile installs both applications. Blender's manifest declares libdecor for Wayland. The new lock covers 494 signed packages, 484 live. All 372 earlier entries are unchanged. Lock SHA-256 is `ae9910cbcc4af30c6d89e0fe32ac534a99e01b86d1ee367fda8d9e8845e3f410`.

- `make check` passed 104 Python and 38 Rust test executions. The optional Arch query was ignored. `make build`, `make resolve`, the independent catalog check (36 Rust executions) and REUSE lint passed. See `out/a01/check.log`.
- The graphical session needs a fresh window context after resetting Blender. Moving that reset into each caller changed the P01 recipe SHA-256 to `0f8a08ff85626a287352337883841e667b9cbe22ccaab2311ff427497e26b4c5`. `make fixtures-verify` passed with TShark and Blender 5.3.1 in `out/p01/run-ljyype03/`. Two isolated headless Wayland launches also verified the project and colors using a scripted save in `out/a01/probe-KuNiJo6H/`.
- `make iso` produced `out/b02/build-z_uxju44/artifacts/softwareos-2026.12.16-x86_64.iso`, SHA-256 `e71e54f851ff768412c7f20cb72335eb84bfcb99f7103e94a7a5d544b5d9e8ac`. All eight artifact checksums and `tests/build/inspect_iso.py` passed, including repository signature, inventory, live root and security checks. See `out/a01/iso.log` and `out/a01/inspect.log`.
- `make vm-blender ACCEL=kvm` passed in `out/a01/run-c_7cpl5b/`. Blender 5.3.1 ran as UID 1000 under labwc. Process 496 rendered the original and saved a copy through the native dialog. Process 550 reopened that copy, checked the seven objects and rendered it again. Both launches returned to the selector. P01 verified the 480 × 270 images and the coral, teal and gold samples. OpenGL reported Mesa llvmpipe, LLVM 23.1.5. Cycles used the CPU. Screenshots include `create/save-dialog.png`, `create/submitted.png`, `reopen/workspace.png` and both `returned.png` files.
- The copy matched SHA-256 `afc590f161daaa12e092aa78f8da61cdd30dd9b147b217214305e07aff6c1e5d` in both processes and on the host. The final frame matched `cf13e2e2536ecec5b44271240c35dc0a5cc30799962faddff3780275b6015caa`.
- `make vm-hardening ACCEL=kvm` passed the live policy, missing media, initramfs break and emergency scenarios on this same image. The last two scenarios each needed one firmware retry before boot. See `out/q02/run-80zeb2ad/report.json`. Local evidence archive `out/a01/A01-evidence.zip` contains the A01 project, screenshots, renders, checksums and reports. The ISO stays private.
- Earlier attempts exposed test issues and intermittent OVMF stalls. Commit `0b770eb` directs QEMU screenshots to each launch's evidence folder. The dialog check uses Blender File View, the original scene filename and Cancel because OCR misread the Save As button. QEMU absolute pointer input places focus in the file browser before Enter. Earlier attempts left the pointer outside the window.
- The [A01 handoff](docs/handoffs/A01.md) records the separate Claude assignment and shared guest helpers. Claude pushed the separate A02 reuse work to `origin/a02/reusable-workflow` through `675082d`. Opus subsequently [verified two launches](docs/handoffs/A02-reuse.md#guest-evidence).

A01 tested two launches of the same application. [I01](#i01--one-boot-live-integration) covers alternating applications, crash recovery and performance collection. This development image requires [component and redistribution review](THIRD_PARTY_LICENSES.md#application-packages), including Intel oneAPI. There is no hardware or performance qualification. Roll back with the previous profile, manifest and matching lock as a set. Discard disposable guest overlays after preserving evidence.

## I01 · One-boot live integration

**Passed on 22 December 2026** · Pulled `origin/main` at `ad1ea75`, including PRs 16 and 17. Work on `i01/live-integration` uses the reviewed A01 ISO from `out/b02/build-z_uxju44/artifacts/`, SHA-256 `e71e54f851ff768412c7f20cb72335eb84bfcb99f7103e94a7a5d544b5d9e8ac`. The live profile, package lock, session binaries and selector are unchanged. See the [Opus handoff](docs/handoffs/I01.md).

- `make smoke ACCEL=kvm` uses a disposable 1,536 MiB, two-vCPU QEMU guest with UEFI, virtual VGA, no network and an unprivileged test observer. The original boot, both saved files, per-launch scopes and selector are checked throughout. See `out/i01/run-ido0yfcf/`.
- The reviewed Blender and Wireshark examples use the P01 recipe and offline capture. Blender process 706 received SIGKILL after opening its saved copy. The selector reported signal 9 and recovered. The next process reloaded the original project, verified all seven objects and rendered it again with CPU Cycles and an OpenGL llvmpipe viewport. The capture reopened with all three frames and the same timestamps.
- The guest passed on the first attempt in 641.4 seconds. It completed 21 successful launches for 20 switches, plus one interrupted launch. All 22 observations identified the same boot and selector PID 479 with start tick 2711. The session scope disappeared after every launch. The saved project SHA-256 stayed `41244b31e9e411322cd8923c219cafe0e87bc43cd192ca2ecaf1aaa1c5e6e2f1` and the capture stayed `0436ad5b7817063a737e306d95d102a89ec877e22822c5d75851bf47aa45d193`. The final render is in `22-blender/reopen/render-10.png`.
- `python3 -B tests/vm/candidate.py out/i01/run-ido0yfcf out/q02/run-80zeb2ad` used the same `ISO` and `ISO_SHA256` as the run. The four Q02 scenarios passed on this exact ISO during A01. All 377 checksums passed in `out/i01/candidate-tmpvj4w6crd/`, including the ISO, raw samples, profile, lock, screenshots and recovered files. The private archive excludes firmware and writable VM disks. No release artifacts were published.
- `make check` passed 129 Python and 38 Rust test executions. The optional Arch package query was ignored. `make build`, `make resolve`, the independent replacement catalog test (36 Rust executions) and REUSE lint (202 files) passed. See `out/i01/check.log`.
- I checked all 22 Q01 reports with Opus's separate validator on `i01/benchmark-review` at `1b730b4`. All passed the format checks. Protocol mode correctly rejected the first short sample. See `out/i01/validation.log` and `out/i01/protocol.log`.
- Git combined `9701618` and Opus's `1b730b4` without conflicts in a temporary checkout. The combined `make check` passed 190 Python and 38 Rust test executions with one optional Arch test ignored. REUSE lint passed for 205 files. See `out/i01/combined.log`. This verification left the branches separate.
- The [README counter](README.md) follows the dependency tree through L03. It measures closed tickets. It cannot predict remaining effort or a release date.

### Guest measurements

The observer recorded 503 active scope samples and 22 one-second Q01 intervals immediately after closing or interrupting an application. Reported memory is total guest RAM minus available memory. CPU covers the whole guest. The guest exposed no VRAM measurements.

| After return | Count | Mean | Median | Range |
| --- | ---: | ---: | ---: | ---: |
| Unavailable memory (MiB) | 22 | 269.4 | 268.9 | 253.9–292.0 |
| CPU busy (%) | 22 | 3.71 | 0.50 | 0.00–22.61 |

These samples include transition overhead. They have no settling period or matched Arch control. They do not establish steady-state performance, hardware compatibility, reboot persistence or public release readiness. D01 and H01 are now eligible. D01 uses disposable virtual disks. H01 needs a real test machine.

## Application profile integration

**21 December 2026** · Merged `origin/main` at `0c6b222` into `platform/application-profiles` without conflicts. A02 is complete and A01 is ready. `make check` passed 93 Python and 38 Rust test executions. The replacement catalog check passed 36 Rust test executions and REUSE lint covered 188 files. The optional Arch query was excluded. No guest runs were repeated for this merge. Local log at `out/review/pull-0c6b222.log`.

## A02 reuse · Two launches in one guest · Opus

**Passed on 21 December 2026** on `a02/reusable-workflow`, from `main` at `231919e` merged with Codex's shared commits `f73c405` and `0b770eb`. The Wireshark runner now uses `apps.handshake`, `apps.select` and `apps.present` instead of its own copies. It accepts an output only as a direct child of `/home/live`. `python3 tests/vm/wireshark.py --runs N` runs N launches in one guest through the `apps.run` callback. `make vm-wireshark` is unchanged.

**Guest workflow** — `ACCEL=kvm python3 -B tests/vm/wireshark.py --runs 2` passed on the first attempt on the A01 ISO, SHA-256 `e71e54f851ff768412c7f20cb72335eb84bfcb99f7103e94a7a5d544b5d9e8ac`, in 259 seconds with no network device and no firmware stall. Evidence is in `out/a02/run-1bpww6j8/` of the reuse worktree. The selector listed Blender 5.3.1 and Wireshark 5.0.0. In each launch, Wireshark reported no capture permission, loaded three packets, displayed 2 and 1 with the two filters, saved a new file, reopened it, displayed 2 again, quit and returned to the selector with "Wireshark closed". Launch 1 saved `/home/live/a02-saved-01.pcap` as inode 72. Launch 2 saved `/home/live/a02-saved-02.pcap` as inode 73, 104 seconds later. Each file was read back after its own launch and matched the fixture byte for byte, SHA-256 `0436ad5b…`, three frames at 0, 125 and 250 ms. Wireshark listed the first file among recent files on launch 2's start page and open dialog, but never on the screens where the runner rejects earlier names.

`make check` passed 107 Python tests and 38 Rust tests, with one Arch query ignored. `python3 -B tests/build/independent.py` passed 36 Rust tests. REUSE lint passed for 190 files. Rust and REUSE ran from the main checkout's private `out/tooling/`, and OCR used `out/u01/ocr/`. This was one software-rendered guest with two launches of one application. Failed returns and stale outputs are tested offline only. Alternating applications belongs to I01. See the [reuse handoff](docs/handoffs/A02-reuse.md#guest-evidence).

## A02 reuse · Repeatable Wireshark workflow · Opus

**21 December 2026** on `a02/reusable-workflow` from local `d4afde8`. [The Wireshark runner](tests/vm/wireshark.py) now has a `Workflow` that runs the A02 steps repeatedly in a guest someone else booted, with a QMP connection already at the selector. Each run saves to a new file in `/home/live`, reads the new bytes back from the overlay disk and compares frames and timestamps with the P01 fixture. The runner refuses an output path that exists on the disk or overlaps an earlier name, before any keystroke. A run that does not return to the selector raises `ReturnFailed` and skips the read-back. After any failure, further runs are refused. `make vm-wireshark` still boots its own guest and does one run. The interface and four toolkit requests for Codex are in the [reuse handoff](docs/handoffs/A02-reuse.md).

**Unit evidence** — 21 Wireshark runner tests, 10 of them new, drive every production keystroke with a simulated guest. They cover three runs in a row, earlier names on later screens, existing, reused and overlapping outputs, invalid paths, wrong saved bytes, a timed-out return and a session failure on return. A real ext4 overlay image confirms that the disk check finds the fixture and a file left by an earlier run. Six deliberate faults in the runner each failed at least one test.

`make check` passed 103 Python tests and 38 Rust tests, with one ignored Arch query. `python3 -B tests/build/independent.py` passed 36 Rust tests. REUSE lint passed for 189 files. Rust 1.93.0 and REUSE ran from the private `out/tooling/` installation in the main checkout. No guest ran, so repeated runs in a real guest remain unverified. The shared toolkit, launcher, profiles, lock, backlog and A01 files are unchanged. I01 remains gated on A01.

## A02 · Offline Wireshark qualified · Opus

**Passed on 21 December 2026** on `a02/vm-qualification` from `main` at `67702cb`. Built from the reviewed lock with Wireshark 5.0.0-1 (372 packages, 362 live, lock SHA-256 `df67a9e9…`). ISO SHA-256 `742e2fea6785df024eccd4ad94c4c1ed9634964457561d4554b865d46834443f`. The package cache and snapshot databases were copied from the main checkout and verified again offline against the lock.

**Image audit** — During the build, the shared capability hook removed file capabilities from `dumpcap`, `labwc`, `newuidmap` and `newgidmap`. The first audit then failed on eight files from `mbedtls3`, a new Wireshark dependency. The library matches were false positives: the key pattern crossed NUL bytes from PEM header constants into unrelated base64 text. The seven sample programs embed mbedtls's published test keys. Key data may no longer cross a NUL byte. Published test keys now pass by SHA-256 fingerprint in any package, replacing the GnuTLS path exceptions. Any other key still fails, even in the same file. `inspect_iso.py` then passed inventory, repository, live root and security checks, with no file capabilities anywhere in the image.

**Guest workflow** — `ACCEL=kvm make vm-wireshark` passed twice in a row, in `out/a02/run-nk7u96nh/` and `out/a02/run-wju0n6on/`, in about 154 seconds each, with QEMU 11.1.4 and no network device. The live user selected Wireshark from the selector, which started it under labwc. Wireshark 5.0.0 reported "You don't have permission to capture on local interfaces". It opened the P01 capture and showed three packets. The filter `udp.dstport == 49153` displayed two, and adding `udp contains "request 2"` displayed one. The runner cleared the filter, saved all packets as `/home/live/a02-saved.pcap`, closed and reopened the file and filtered again. Wireshark quit and the selector showed "Wireshark closed". The saved file read back from the overlay disk is byte for byte identical to the fixture, SHA-256 `0436ad5b…`, with three frames at 0, 125 and 250 ms.

**Found on the way** — Six earlier runs found only runner problems. OVMF stalled before loading the ISO, so the shared toolkit now retries this up to three times, like the hardening check. OCR read the W in Wireshark as U or J. The toolkit now treats those letters as equal on both sides. Wireshark 5 shows "Ready to load or capture" rather than a welcome title, and shows "Displayed" only while a filter is active. Save As keeps the opened file's pcap format and changed `.pcapng` to `.pcap`. The first save attempt went to the read-only fixture directory, after the runner's own check passed on the error dialog's file name. Each file step now checks the dialog before confirming and fails on Wireshark's file error texts.

**Regression** — `ACCEL=kvm python3 -B tests/vm/hardening.py` passed all four Q02 scenarios on this image in `out/q02/run-vcw8nhzr/`. One firmware stall was retried. `make check` passed 93 Python and 38 Rust tests. REUSE lint passed for 185 files. The OCR model came from the private `out/u01/ocr/` copy through `TESSDATA_PREFIX`. The erofs tools are the Q02 private extraction.

This is a software-rendered QEMU guest. No hardware, accelerated graphics or performance result is claimed. Blender (A01) remains open, so I01 cannot start yet.

## Independent review after PR #11

**20 December 2026** · Main at `cfc0d00` passed [workspace CI](https://github.com/GetSoftwareOS/SoftwareOS/actions/runs/50656071761) and [licensing CI](https://github.com/GetSoftwareOS/SoftwareOS/actions/runs/50656071773). Nine of the twelve tickets through the internal v0.1 demo are complete. A01, A02 and I01 remain open. See the [review handoff](docs/handoffs/Q01.md#a02-independent-review).

On `review/a02-quality`, the pre-fix A02 runner raised a key error for the compound filter, read menu number 12 as 2, and accepted both a one-nanosecond timestamp change and an oversized declared packet length. The updated tests exercise the workflow's keystrokes with a simulated monitor and reject both saved-file discrepancies. A disposable helper survived a failed application spawn before the launcher fix. After the fix it stopped and the private directory was removed. This test uses a real child process and a simulated scope membership file.

`make check` passed 75 Python and 38 Rust test executions, including the shared launcher tests in both binaries. The optional Arch query passed separately. `make build`, `make resolve` and REUSE lint passed. Local log at `out/review/a02-check.log`. No new ISO or guest run is claimed. Opus owns the offline Wireshark guest workflow. Real session cleanup, installed capture privileges and saved data still require guest verification.

## Application-independent checks · Opus

**20 December 2026** on `platform/generic-app-checks` from `cf2fa14`. Two A02 pieces worked only for Wireshark.

- **File capabilities** — A hook, since 25 December [one step of the builder](build/drop-privileges.sh), now removes them from every program in every package, like the set-ID hook. It replaces the `dumpcap` hook, which would have failed on an already stripped file because `setcap -r` returns 1 there. A test grants capabilities to three files in a user namespace, including a path with a space, and confirms the script removes all three.
- **VM qualification** — The [shared toolkit](tests/vm/apps.py) holds the guest, keyboard, selector, input and read-back code. [The Wireshark runner](tests/vm/wireshark.py) keeps only its steps and the saved-capture check. Toolkit tests use a made-up application. Adding every printable ASCII character found a missing `^` key. A real overlay image round trip confirms root-owned 0644 inputs and read-back.

`make check` and REUSE lint results are in the [A02 handoff](docs/handoffs/A02.md#application-independent-checks). No image was built and no guest ran. The installed dumpcap check and the Wireshark VM workflow remain pending.

## Application-independent profiles · Codex

**21 December 2026** · On `platform/application-profiles`, application manifests selected for installation now determine the package roots added to the OS base. The image builder, selector and session registry use the same profile. Optional menu-only entries add no packages. The [shared CI check](tests/build/independent.py) compiles and tests in a separate workspace with only a synthetic editor.

Integrated PR #12 at `67702cb` and kept its all-package capability hook. `make check` passed 84 Python tests and 38 Rust test executions. The optional Arch package query, `make build`, `make resolve`, `python3 -B tests/build/independent.py` and REUSE lint passed. The replacement catalog passed 36 Rust test executions. The default lock still covers 372 packages and 362 live. Local log at `out/review/merged-profile-check.log`.

**First calculator image** — A separate checkout copy contained only the Galculator manifest. The pinned package passed signature verification after allowing archive access. The derived lock covers 265 packages including 254 live, SHA-256 `725d99ef602ada3d9963991722d8cabd0e8752a0fa7745047f4efcf113215882`. The initial ISO before PR #12 passed inspection and two keyboard launch, calculate, close and reload cycles as UID 1000. Both screenshots show 579 for 123 + 456. One firmware stall preceded the successful run at `out/review/calculator-LN5p3gPE/out/u01/run-x3vxyj0n/`. ISO SHA-256 `5278f10247947d6ace7138a355b57fffdd64caecf59b8d8f7226f0faee0a9bd9`.

**Combined calculator image** — The final workspace copy under `out/review/final-nqAALMS4/` used `applications = ["galculator"]`, no menu-only entries and no other source manifests. It used the same calculator lock and PR #12's all-package hook. `make iso`, artifact checksum verification and `python3 -B tests/build/inspect_iso.py` passed. The hook removed capabilities from labwc, newuidmap and newgidmap. Only Galculator 2.1.4-12 appeared in the generated registry. Neither reference package was in the 254-package inventory. ISO SHA-256 `b36b67caee3d7d8a6cc929686e8a804631bcb07c7a63b4cdfb128760678da7d5`.

`ACCEL=kvm python3 -B tests/vm/galculator.py` used the shared toolkit to select the installed application as an ordinary user, calculate 123 + 456, verify 579 on screen, close with Alt+F4 and reload the selector twice in one boot. The automated checks passed in `out/galculator/run-vb5oh8ir/` under the final workspace copy. On the same ISO, `make vm-hardening ACCEL=kvm` passed the live probe, missing media, initramfs break and emergency recovery scenarios in `out/q02/run-b1q3s9y7/`. This verifies a replacement GTK application in a software-rendered VM. It does not establish general application compatibility or provide live package installation.

**Cross-branch review** — The trial integration with Opus's `0385037` passed 32 image and 39 VM unit tests. Independently checked the guest ISO digest, offline QEMU settings, filter counts and saved files in Opus's two A02 runs. The full handoff is [here](docs/handoffs/Q01.md#reply-to-opus-after-pr-12). PR #13 subsequently brought the qualification commit into main.

## A02 integration after PR #10

**20 December 2026** · Integrated `origin/main` at `bcddfee` into `a02/catalog-integration` at `dc16594` without conflicts. The combined checkout passed `make check` with 72 Python and 36 Rust tests. The optional local Arch package query also passed separately. `make build`, `make resolve` and `reuse --no-multiprocessing lint` passed with 372 verified packages and 181 files covered. See `out/q01/integration/merged-check.log`. The installed dumpcap audit and end-to-end offline Wireshark VM workflow remain pending.

## A02 package inputs · Codex

**20 December 2026** · The separate `a02/catalog-integration` branch adds the requested Wireshark 5.0.0-1 packages to the live roots on top of `1e1757a`. `make resolve` verified the pinned snapshot and 372 packages including 362 live. The 264 existing package versions and hashes are unchanged. Only xxhash changed from build-only to live. Lock SHA-256 `df67a9e9b037fba023de38867099f8eec9d9cde76c60a338ac8b61d6d9e1de18`. Archive inspection confirmed Qt Wayland and decoration plugins in qt6-base 6.12.1-2. See the [reply to Opus](docs/handoffs/Q01.md#reply-to-a02).

`make check` passed 66 Python and 21 Rust tests on this branch. `make build` and REUSE lint passed. Logs are in `out/q01/integration/a02-check.log` and `a02-verify.log`. The isolated combined copy with Opus's launch changes passed 28 image and 22 VM unit tests with the updated lock. The combined Rust suite passed 36 tests with the original package inputs after allowing local Unix sockets for the fake compositor. The Make target requires Opus's runner. No Wireshark guest result is claimed. Installed file capabilities, application launch and offline save and reopen remain with A02.

## C01 follow-up · Configurable live application menu

**20 December 2026** · On `q01/hardening-integration` after `9b673c1`, Codex replaced the fixed application table with a validated build-time registry. The [live profile](profiles/live/applications.toml) chooses which manifests to install. Blender and Wireshark remain reference workflows. The [handoff](docs/handoffs/Q01.md#shared-catalog-and-a02-coordination) identifies the shared interfaces for Opus.

`make check` passed 66 Python tests and 21 Rust tests, including alternative menu staging, rejection of extra, missing and symlinked catalog entries, a simulated owner query and selection without the demo pair. The optional Arch query, `make build` and `reuse --no-multiprocessing lint` passed with all 176 files covered. Logs are in `out/q01/integration/catalog.log` and `arch-query.log`.

For the replacement menu test, an isolated copy in `out/q01/alternative-5irt1i0O/` used `applications = ["inkscape"]` with unchanged package inputs. After supplying the missing local snapshot databases, offline `make iso` produced `out/b02/build-eqbvj7sr/artifacts/` under that copy. ISO SHA-256 `427b59a6c2797349793947edd41e9ccf7c58b07b687b27b8dde537e5a29302aa`. All artifact checksums and the disposable repository signature passed.

`python3 -B tests/build/inspect_iso.py` passed inventory, exact catalog, repository, live root and security checks. `make vm-graphics ACCEL=kvm` passed in the alternate copy at `out/g01/run-8dbjispv/`. The guest displayed only Inkscape, handled selection, cancellation, missing packages and reload, then returned from the labwc test window and accepted keyboard input. Earlier runs encountered a pre-boot firmware stall, a Tesseract misread of “unavailable” visible in `run-pq2kc32b/availability.txt` and an interrupted process. The check accepts the specific OCR substitution on the availability screen after visual confirmation in the screenshot. Inkscape was neither installed nor launched. The live profile in this checkout still selects the two reference workloads.

## Q01 and Q02 integration · Offline live profile

**20 December 2026** · Codex started `q01/hardening-integration` from merged main `91a6ce2`. See the [reply to Opus](docs/handoffs/Q01.md#reply-to-q02) for lock ownership and A02 checks.

On the merged Q02 image with SHA-256 `6d755d5b169d53448452983e09fd747f38e6ffa5dd8f096fbc0fc54056f8f848`, `make vm-hardening ACCEL=kvm` passed all four scenarios in `out/q02/run-whcqebeh/` after one firmware retry. A separate disposable overlay copied the current `tools/bench.py` to a guest temporary directory and ran `BENCH_SETTLE=0 BENCH_SAMPLES=3 python3 -I -B tools/bench.py` as UID 1000. The probe recorded all three CPU, pressure, memory, PSS and cgroup samples in `out/q02/run-m1oe27cx/live-retry1/probe.txt`. This checks access only. A matched control run remains open.

Removed six unused roots and kept Python explicit. Offline resolution at the same Arch snapshot reduced the live inventory from 302 to 253 packages. All 264 retained package records including build inputs match main. Lock SHA-256 `e9958f14ade785dbedc73ae33dcb8d39017b484cab2815fc115b469789cd35d0`. The new pacman hook clears capture privileges. A rootless namespace test exercised capability removal on a temporary file. A02 must verify the installed Wireshark package.

**Reduced image** — The initial compression run was interrupted. A fresh offline `make iso` produced `out/b02/build-g_uy4_da/artifacts/`, SHA-256 `8c5011b16e397475cbfb49f8619b54b4710edfee56a3e6b7b7b01649b81d80b6`. Artifact checksums and `python3 -B tests/build/inspect_iso.py` passed, including repository signature, package inventory and security checks. `make vm-hardening ACCEL=kvm` passed all four scenarios in `out/q02/run-x42fffsi/` with one pre-boot firmware retry on the initramfs break test. `make check` passed 62 Python and 19 Rust tests. The optional Arch package query, `make build`, `git diff --cached --check` and `reuse --no-multiprocessing lint` passed with 171 files covered. The guest sampler result above is from the original Q02 image.

## A02 · Offline Wireshark

**In progress on 20 December 2026** on `a02/wireshark-offline` from `9b673c1`. The [handoff](docs/handoffs/A02.md) lists open requests.

The selector can now start an installed catalog entry under labwc through `softwareos-session`, with no application named in the supervisor. See [ADR 0007](docs/adr/0007.md). Five host tests use a fake compositor to check normal close, application crash, compositor crash, environment replacement and refusal of a busy scope. The environment test found that variables set by the caller reached the application. The session now replaces them. The [VM runner](tests/vm/wireshark.py) and its offline tests check keyboard input and reading the saved pcapng file.

`make check` passed 68 Python tests, Rust formatting, Clippy and tests. REUSE lint passed for 176 files. The image does not include Wireshark yet, so no guest run has happened. Neither the session program nor the Wireshark workflow has been verified in a VM. Roll back by reverting the session program and the supervisor change together.

## Q01 · Performance measurement

**Local sampler validation on 20 December 2026** on `q01/performance-sampler` from `913f6fb`. The [sampler](tools/bench.py) and [control template](tests/bench/controls.toml) implement the collection step of the [benchmark protocol](BENCHMARKS.md). The [handoff](docs/handoffs/Q01.md) records ownership and the read-only interface for Q02.

The first synthetic cgroup test caught a path parsing error. The initial full run in `out/q01/run-nc8zmh_l/` used the old parser and is excluded. After the fix, targeting a separate shell with `make bench BENCH_SETTLE=0 BENCH_SAMPLES=3 BENCH_PID=$$ BENCH_CONTROLS=tests/bench/controls.toml` produced three cgroup readings in `out/q01/run-ygb21i1j/`. A nonexistent PID returned nonzero and preserved a failed report in `out/q01/run-ii5z1plc/`.

**Corrected run** — `make bench BENCH_CONTROLS=out/q01/host.toml` on the Arch Linux development host with kernel 7.3.9-arch1-1 settled for 60 seconds and recorded 120 intervals in 120.002 seconds. The sampler consumed 0.622 CPU seconds, or 0.518% of one core, and reached 17.36 MiB peak RSS through collection. The largest observed sampling deadline deviation was 1.40 ms. GPU VRAM and main-thread wakeups were unavailable. Cgroup memory was readable.

The local `out/q01/audit.py` independently recalculated CPU deltas, iowait and 22 summaries from all 120 rows in `out/q01/run-mpwvkxn1/report.json`. Report SHA-256 `77acdb3e4731ae09119b0d2fa0aef5fad509ef40c9a605b1baa91089acd3a98c`. An existing temporary directory caused the unrelated G01 lock test to fail once with AlreadyExists. A fresh private TMPDIR isolated the rerun. `make check` passed 38 Python tests including nine synthetic sampler tests, 19 Rust tests, formatting, Clippy and licensing policy. `make build`, the optional Arch package test and REUSE lint passed. All 150 files had copyright and license information.

The local control file used the development host label and normal background activity. The default target was the sampler itself. No matched minimal Arch and SoftwareOS machines were provisioned. Repeat on each controlled build before comparing system performance. Boot, application timing, crash recovery and hardware qualification remain separate tests.

## P01 · Reproducible application fixtures

**Passed locally on 20 December 2026** on `p01/test-fixtures`. [G01 PR #6](https://github.com/GetSoftwareOS/SoftwareOS/pull/6) passed four checks and merged at `81d7164`. This branch includes that merge.

The [fixture guide](tests/fixtures/README.md) documents expected results and redistribution rights. `make fixtures` creates a new private directory under `out/p01/`. The final inputs have the following SHA-256 values. Neither the live profile nor the image lock changed.

| Input | SHA-256 |
| --- | --- |
| `traffic.pcap` | `0436ad5b7817063a737e306d95d102a89ec877e22822c5d75851bf47aa45d193` |
| `scene.py` | `67d4c8f459b39ccd4bb29c82baf17f9f99a120d707214e39d0faf731e9dd4d15` |

**Capture evidence** — libpcap 1.11.1 read frames of 66, 64 and 66 bytes. TShark 5.0.0 verified the IPv4 and UDP checksums. Both readers matched frames 1 and 3 for UDP destination port 49153. Reopening a pcapng copy preserved the two filter matches at 0 and 250 ms. Converting back to pcap changed the header snapshot length from 65535 to 262144 bytes. All record headers and frame bytes matched. No interface or user capture was used.

**Blender evidence** — The initial render showed gray objects because the material display colors did not set the shader inputs. Blender also reported an audio connection failure and timed out during shutdown after 180 seconds. The recipe now sets shader colors explicitly and the background check disables audio. An initial channel-ratio test rejected a visibly correct render. The final check samples the saved PNG and compares channel differences. It rejects the original gray frame. Filename and date stamps are disabled.

Two final `make fixtures-verify` runs in `out/p01/run-sgavdo87/` and `out/p01/run-p69wd9w5/` passed with Blender 5.3.1 and TShark 5.0.0. The applications were extracted privately from signed Arch packages checked against the 16 December snapshot. Both runs passed `sha256sum -c SHA256SUMS`, reopened the seven-object project and rendered frame 1 with 32 Cycles CPU samples. Visual inspection confirmed the three shapes and colors. The project and PNG file hashes differed. The PNGs include render timing. Decoding each image with `ffmpeg -v error -i frame.png -f rawvideo -pix_fmt rgb24 - | sha256sum` produced identical pixels with SHA-256 `2e3c24a7af588940a926db2a490ffebb44d606f15454173e6ad71ae4bed2f3a1`.

`make check` passed 29 Python tests, 19 Rust tests, formatting, Clippy and license policy checks. The separate Arch pacman test and `make build` passed. `reuse --no-multiprocessing lint` covered all 146 files. The local `out/p01/P01-evidence.zip` includes the final inputs, project, render, generator source, notices and application logs.

The optional tools used host libraries and private supplementary runtime libraries. No applications were installed in the live image. A01 and A02 still need interactive qualification. These checks provide no performance or hardware qualification. Discard a private run directory to roll back a fixture run. Keep any user-edited copies separately.

## Q02 · Live hardening

**Passed locally on 20 December 2026** on `q02/live-hardening`, based on `913f6fb`. [ADR 0006](docs/adr/0006.md) records the policy and its limits. The [handoff](docs/handoffs/Q02.md) lists files and requests for Q01. The package lock, Cargo.lock and the 302 installed packages are unchanged from G01.

**Findings in the G01 image**

| Severity | Finding | Change |
| --- | --- | --- |
| High | With boot media missing or damaged, the initramfs opened `[rootfs ~]#`, a root shell with no password. Confirmed in a guest. | Restart prompt that ignores input |
| High | `systemd-ssh-generator` started an SSH socket in `/run` despite the `sshd` masks. It also binds AF_VSOCK where available. | Generator masked |
| Medium | resolved listened on all interfaces for mDNS and LLMNR, and networkd was configured for DHCP, in an offline image. | Disabled, with a deny-by-default preset |
| Medium | Guest agents were enabled for QEMU, VMware, VirtualBox and Hyper-V. The QEMU agent ran when its port was present. | Masked |
| Medium | 18 set-ID programs, including `sudo`, `su` and a mode 7755 VMware wrapper | All set-ID bits removed at build time |
| Medium | Emergency mode offered `sulogin`, which a kernel option turns into a root shell. `systemd.debug_shell` opened one on tty9. | Restart prompt, generator and unit masked |
| Low | Crash dumps saved process memory. Local sockets offered disk and deployment services. Kernel pointers were visible. | Storage disabled, sockets masked, sysctls set |

Root and live passwords were already locked. No private key, host key, pacman master key or shared machine ID was present. The only embedded private keys are published GnuTLS self-test values and cloud-init documentation samples from signed packages. The catalog accepted no command, argument, environment or service field, so its code is unchanged. Eight further negative cases cover this.

**Build and inspection** — `make iso` produced a 691,351,552-byte image in `out/b02/build-hpmba6ie/artifacts`, SHA-256 `6d755d5b169d53448452983e09fd747f38e6ffa5dd8f096fbc0fc54056f8f848`. Checksums and the extended `inspect_iso.py` passed. The same policy reported 109 violations in the G01 root.

**VM evidence** — QEMU with KVM, two vCPUs, 1536 MiB, private OVMF variables and no NIC. All four [hardening](DEVELOPMENT.md#q02-live-hardening) scenarios passed in `out/q02/run-ymbzp4gc/`. The running guest had no network, vsock or SSH listener, no failed unit and no set-ID program. The live user was denied password hashes, kernel and system logs, disks, other consoles, `sudo`, `su`, root units and catalog writes. Memory, cgroup and pressure readings needed by Q01 stayed available. Each recovery prompt ignored a typed command and restarted. G01 failed every scenario, in `run-ylnzfpcz/` and `run-sdwclc16/`.

`make vm` passed. `make vm-graphics` passed in 54.07 seconds in `out/g01/run-bf6suv1o/`, with the same selector and labwc results as G01.

**Failures during the work**

- The first hardened image passed static inspection but still ran networkd and resolved. systemd applies vendor presets on every live boot. The guest check found this. The preset and an audit rule for it were added, and the image was rebuilt.
- The first guest check reported a shell because it matched `uid=0` in kernel audit messages. It now matches the output format of `id`.
- Guests under KVM sometimes stalled in OVMF before loading anything from the ISO, with both the G01 and Q02 images. The cause is unknown. The runner restarts only such guests, at most twice, and records it. The final run had two stalls.

`make check` passed 50 Python and 19 Rust tests, formatting, Clippy and license policy. `make build` and REUSE lint passed.

**Limits** — One build of the final revision was made, so `make rebuild-check` was not repeated. The hardening scenarios ran under KVM only. Physical hardware, BIOS boot and AF_VSOCK devices were not tested. Anyone able to edit the boot menu, rewrite the unsigned media or control the hypervisor still controls the system. Applications have no sandbox. To roll back, use the G01 image with its matching inputs.

## G01 · Graphics lifecycle

**Passed locally on 20 December 2026** on `g01/graphics-lifecycle`, based on the merged [U01 PR #5](https://github.com/GetSoftwareOS/SoftwareOS/pull/5) at `db67d19`. All four U01 GitHub checks passed. [ADR 0005](docs/adr/0005.md) describes the scope, test window and failure handling.

The lock refresh kept the Arch snapshot at 16 December 2026. All 217 previous package versions and hashes stayed fixed. The live image now includes 302 packages, adding 96 packages and promoting libdeflate and lzo from the build environment. `make resolve` verified all 313 packages including build tools. Lock SHA-256 `58c61868dcd4cc224648788052203e57f237e9b39641fc4815ec268d050abd8a`. The Rust lock is unchanged from U01.

**Headless evidence** — Verified the extracted labwc 0.20.3-2, wlroots0.20 0.20.2-1 and supporting packages against the pinned database and Arch signatures. Used host GTK 3.24.52, Pixman and the Rust 1.93.0 toolchain. Run from the checkout root with the reviewed packages extracted under `out/g01/usr` or follow the [installed tool procedure](DEVELOPMENT.md#g01-graphics-lifecycle).

```sh
# Licensed under GPL-3.0-or-later
G01_LABWC="$PWD/out/g01/usr/bin/labwc" G01_LIBDIR="$PWD/out/g01/usr/lib" make graphics-test
```

All 12 windows mapped and painted. Ten closed normally. A SIGKILL to the fixture left labwc running until the supervisor terminated it. A separate SIGKILL to labwc disconnected GTK. Every trial rejected a second claim and left only the runner in the cgroup. A concurrent submission to the same user scope was refused by systemd while the first run completed all 12 trials. See `out/g01/headless.log`, `primary.log` and `duplicate.log`.

`make check` passed 24 Python and 19 Rust tests, formatting, Clippy and license policy checks. The optional Arch pacman test passed separately. `make build` and `reuse --no-multiprocessing lint` passed with all 141 files covered.

One repeat exposed a transient `WouldBlock` after dropping the lock in the unit test. A parallel child spawn can briefly keep the descriptor open. The test now waits within a deadline for reacquisition after the drop. Duplicate checks during a session still fail immediately. All three graphics tests passed together in 100 consecutive runs with three test threads.

**Build evidence** — Two independent `make iso` runs in fresh rootless namespaces on Arch x86-64 passed `sha256sum -c SHA256SUMS` and `python3 -B tests/build/inspect_iso.py "$artifacts"`. Each ISO is 691,351,552 bytes. Both had the correct signed local repository, account policy, catalog and three overlay executables.

| Private build directory under `out/b02/` | ISO SHA-256 |
| --- | --- |
| `build-_d9c9z10/artifacts` | `d288767d619ac238b75c0296110b21ef0c2c2997c177248f08c5f49fa827d857` |
| `build-_pgrbz5h/artifacts` | `32d8d4ae38c752c3388759b08a409dab0d1ceebde555515de1eeddf908f68597` |

`cmp` confirmed identical installed package lists with SHA-256 `b8f7b8c6128f6317396aa248b3be2ee4fd18f379161edde941332f45d74ed73d`. The selector and GTK window digests matched. The graphics executable differed across the builds, which also straddled the addition of unit tests. Applying `objcopy --strip-all --remove-section .note.gnu.build-id` to private copies produced identical files with SHA-256 `98070e34dc41c7b08e97829b24c2c0590c0efe3f7c95b3b51310d674222f3553`. Full binary reproducibility remains unverified. Both initramfs builds reported possible missing firmware for 14 modules.

**VM evidence** — The first attempt in `out/g01/run-emnz345e/` stopped before boot because QEMU lacked the optional VirtIO display module. The test uses standard VGA. In `run-pvnt0r69/`, a concurrent image build overlapped a guest Namespace Resource Manager failure and the selector missed the six-minute boot deadline. The G01 runner now allows nine minutes for an emulated boot. Run the guest after builds finish.

```sh
# Licensed under GPL-3.0-or-later
make vm-graphics ISO=out/b02/build-_d9c9z10/artifacts/softwareos-2026.12.16-x86_64.iso ISO_SHA256=d288767d619ac238b75c0296110b21ef0c2c2997c177248f08c5f49fa827d857
```

The same verified ISO passed in 230.20 seconds including boot and all checks in `out/g01/run-l4ynu0p8/`. QEMU 11.1.4 used TCG, two vCPUs, 1536 MiB, private OVMF variables, a read-only CD, no data disk and no NIC. The six U01 checks passed. The virtual keyboard launched the test. The screenshots show the GTK window on labwc, the successful ten closes, two independent crashes, duplicate rejection and clean scope result back on tty1, followed by a successful keyboard reload. The local `out/g01/G01-evidence.zip` contains the report, screenshots, OCR, headless logs, lockfiles and digests.

This qualifies the fixture with software rendering in a VM. Accelerator support, hardware boot, application process trees, file recovery and public distribution remain unverified. Roll back by discarding the guest and using the U01 image with its matching inputs. P01 remains a prerequisite for A01 and A02. See the [public release checkpoints](ROADMAP.md#when-can-we-share-an-image).

## U01 · Ordinary-user live selector

**Passed locally on 19 December 2026** on `u01/tty-selector`, based on C01 `92db773`. [ADR 0004](docs/adr/0004.md) documents the tty1 login and in-process supervisor. B02 `f2df3ee` and C01 `92db773` were pushed and verified in order. Both workspace and licensing workflows passed on the pushed branches.

| Item | Local evidence |
| --- | --- |
| Image | `out/b02/build-c_kegff6/artifacts/softwareos-2026.12.16-x86_64.iso`, 522,530,816 bytes |
| ISO SHA-256 | `622c062ab052fd7cfcd03b246d0b4fda5aaae0f3a00a38359434a6be6fa3b66a` |
| Selector | 889,328 bytes, SHA-256 `8bd88f664ec975c38976dfca606d589c6dd69405475a53440568307150c323c7` |
| Inputs | Same 204 installed Arch packages as B02, Rust 1.93.0, offline Cargo release build. Cargo.lock SHA-256 `f324682d5ec8df08baed9b401f4c2c514d9bac1e14f62251d75ae8f49b89980c`. |

To repeat the [live build](DEVELOPMENT.md#b02-locked-live-image), provision the locked caches, put the test tools on PATH and configure Tesseract English data. Run these commands from the checkout root and substitute your own build directory and digest.

```sh
# Licensed under GPL-3.0-or-later
make iso
artifacts=out/b02/build-c_kegff6/artifacts
(cd "$artifacts" && sha256sum -c SHA256SUMS)
python3 -B tests/build/inspect_iso.py "$artifacts"
make vm-selector ISO="$artifacts/softwareos-2026.12.16-x86_64.iso" ISO_SHA256=622c062ab052fd7cfcd03b246d0b4fda5aaae0f3a00a38359434a6be6fa3b66a
```

Checksums, the signed local repository, live inventory and extracted filesystem passed inspection. The selector and both manifests were present, the accounts had locked passwords and SSH was masked. Running the packaged binary with piped input correctly blocked selection and retry outside a seat session.

Offline `make check` passed 22 Python and 16 Rust tests plus formatting and Clippy. The separate Arch-only pacman test passed. REUSE lint passed for 135 files. A later release-mode build of the selector had different symbols and a different GNU build ID. Comparing disposable copies with `objcopy --strip-all --remove-section .note.gnu.build-id` produced identical files (SHA-256 `1a97623d44ec87f94a375e73a6f19be21764350a8c2cddb002ede98337fc66e5`). The original binaries were preserved. Full binary reproducibility remains unverified.

The first harness attempt could not bind a monitor socket. A subsequent run in `out/u01/run-6iii1f3b/` reached the selector as UID 1000 on seat0, selected Blender, cancelled and selected Wireshark. OCR misread Wireshark's initial letter in the unavailable message. The screenshot confirmed the correct label. The runner now uses private process pipes and checks the selected ID separately from the missing-package message.

**Final VM result** — The first pipe-based run was interrupted by SIGTERM before login. The fresh run in `out/u01/run-11rjtznx/` passed in 164.25 seconds including keyboard actions under software emulation. QEMU booted the verified read-only ISO with private OVMF variables, no NIC and no data disk. The virtual keyboard selected Blender, cancelled, selected Wireshark, confirmed its missing-package message and reloaded the catalog. The selector remained available. The local `out/u01/U01-evidence.zip` contains the six screens, OCR output, VM report, lockfiles and digests.

Neither application is installed. Bad-catalog recovery is covered by supervisor tests using malformed and repaired manifests. No guest catalog was edited during boot testing. No root shell, host account changes, installation, application performance or hardware qualification is part of this test. To roll back, discard the VM and use the previous B02 control.

### Release readiness

The development image is private. The remaining v0.1 work after U01 covers P01 fixtures, G01 graphics sessions, Q01 measurements, A01 Blender, A02 offline Wireshark, Q02 safety and I01 integration. I01 includes 20 alternating launches, crash recovery and same-boot file preservation. See the [public release checkpoints](ROADMAP.md#when-can-we-share-an-image).

## C01 · Trusted application catalog

**Passed locally on 18 December 2026** on `c01/trusted-catalog` based on B02 revision `f2df3ee`. The [Rust catalog](crates/catalog/src/lib.rs) accepts the two supplied profiles and returns availability in ID order. [ADR 0003](docs/adr/0003.md) defines the schema, system paths and trust assumptions.

- In a clean local clone with the proposed changes, Rust 1.93.0, Arch Linux x86-64 and a prefilled Cargo cache, `CARGO_NET_OFFLINE=true` was set for `make setup`, `make check` and `make build`. All passed. The 8.51-second check ran 19 Python tests, eight catalog tests, two command tests, rustfmt and Clippy. The checks left the staged source unchanged.
- The [catalog tests](crates/catalog/src/tests.rs) covered both manifests, invalid version and types, extra fields, duplicate IDs, traversal, shell commands, missing files, symlinks, unsafe permissions, wrong filesystem or package owners and failed package queries. Removing wireshark-cli from the simulated inventory disabled Wireshark and left Blender available.
- The Arch-only test is excluded from generic CI. Running `cargo test --locked --offline -p softwareos-catalog local_arch_package_queries -- --ignored` separately confirmed the installed pacman package and its ownership of `/usr/bin/pacman`.
- Checked all 15 archived crate hashes and license declarations against [Cargo.lock](Cargo.lock) and the [inventory](THIRD_PARTY_LICENSES.md#rust-catalog-dependencies). The Linux catalog tree uses six external crates. Lockfile SHA-256 was `d37a2f3a26d832e7d2f91a845509da46a56650fd66d0d307181419611e469080`. REUSE lint passed for 127 files.

This is library validation. The production catalog has not been installed in the live image. No real Blender or Wireshark session was launched. U01 can now integrate the catalog with an ordinary-user selector. P01 and Q01 are also ready. Revert the catalog, workspace metadata and lock together to return to the B02 build.

## B02 · Freeze package closure

**Inventory acceptance passed locally on 18 December 2026.** On `b02/package-closure` based on `0e4e1ba`, two clean rootless builds produced identical lists of 204 installed packages. Both lists match the [lock](locks/arch-x86_64.json). The ISO hashes differ. The test establishes package inventory repeatability only.

| Evidence | Result |
| --- | --- |
| Snapshot | Arch Linux Archive, 16 December 2026, core and extra, x86-64. Verified all 217 package signatures, including 13 builder-only packages. |
| Lock SHA-256 | `88e4c9586214e49f11c608ac6985d2323febd72f8f6c1c97d70734e1634b12e6` |
| Both package lists | `5edf9a445114278be7458b6eaa330ea8ee2c8234c15fc56a0c0e120683469a6f` (SHA-256) |
| First ISO | `out/b02/build-z_1sik9u/artifacts/` · SHA-256 `dff69ef941d414bce897e3bb46991f7e10632931c5a784fa215ac6d8776da23c` |
| Second ISO | `out/b02/build-onu8bs2w/artifacts/` · SHA-256 `5fcf3e31d48a96192022db14efc74fc4e9bb335b7aef7319f59ff46ffe32e6f7` |
| Size and environment | 522,530,816 bytes each. Arch Linux x86-64, Archiso 92-1, pacstrap from arch-install-scripts 32-1, GRUB 2.16 and Linux 7.3.8.arch1-1. |

### Verification

Local `make check` passed with 19 Python tests, two Rust tests, formatting and Clippy. REUSE lint passed for 123 files. Rust 1.93.0 and REUSE 6.3.0 ran from the private `out/tooling/` installation. The local `out/b02/B02-evidence.zip` contains build input digests, signed indexes, inventories, filtered logs and both VM reports. The ISOs and evidence stay outside Git.

Follow the [B02 procedure](DEVELOPMENT.md#b02-locked-live-image) and [ADR 0002](docs/adr/0002.md). The initial cache used local packages, an Arch mirror and the archive, checked against the pinned databases. Interrupted downloads were resumed. The only version change from B01 was libxslt, from 1.1.45-5 to the snapshot's 1.1.45-3.

```sh
# Licensed under GPL-3.0-or-later
make resolve
make rebuild-check
cmp out/b02/build-{z_1sik9u,onu8bs2w}/artifacts/pkglist.x86_64.txt
make vm ISO=out/b02/build-z_1sik9u/artifacts/softwareos-2026.12.16-x86_64.iso ISO_SHA256=dff69ef941d414bce897e3bb46991f7e10632931c5a784fa215ac6d8776da23c
```

- Verified both sets of SHA-256 checksums and both signed databases with distinct disposable keys. Every database entry matched the locked version, package digest and detached signature digest. Appending one byte invalidated each database signature.
- Mixed repository dates failed the fixture test. Separate one-byte changes to copies of the real acl package and its detached signature both stopped resolution. A clean checkout with the proposed changes passed `make check` and REUSE lint. With no cached inputs, `make iso` stopped before staging a worker.
- Ran `python3 -B tests/build/inspect_iso.py "$ARTIFACTS"` on both outputs with the locked erofs-utils package's `dump.erofs` on PATH. Both had the SoftwareOS login banner and hostname, locked root account, disabled cloud-init and masked SSH service and socket.

### Boot and limitations

The first `make vm` run overlapped the second build. The UEFI guest reached the multi-user target, but systemd timed out waiting for ttyS0 and failed to start Namespace Resource Manager. The harness correctly recorded a failure after 300 seconds in `out/b02/run-18fy9gx0/`.

**UEFI boot passed on the retry.** On 18 December the same first ISO and command ran without a concurrent build. QEMU 11.1.4 with TCG, two vCPUs, 1536 MiB and OVMF reached `SoftwareOS 7.3.8-arch1-1 (ttyS0)` and `softwareos login:` in 150.25 seconds. The harness stopped there. See `out/b02/run-_6a6q_tx/` for the report, commands and serial log. No guest login was attempted. The cause of the earlier timeout remains unconfirmed. Only the first ISO was booted.

The successful run reported a clocksource watchdog timeout and missing wireless regulatory database. Build warnings included device permissions, preserved issue and shadow files, absent upstream sync databases during local inventory generation, optional firmware and a GRUB SBAT level mismatch. Secure Boot and physical hardware remain untested. These unsigned development ISOs contain no selector or user session. Keep the binaries private. For rollback, discard the worker and guest state and return to the stock B01 control. No host packages, boot entries or disks were installed or reconfigured.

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

**Updated 25 December 2026** · Only this first check used Archiso's stock image. Its builder left with [ADR 0012](docs/adr/0012.md), and the [B01 procedure](DEVELOPMENT.md#b01-boot-in-a-guest) starts SoftwareOS's own image. The offline worker used a fresh user, mount, process and network namespace. It used a local mirror of signature-checked packages from the builder's Arch databases. The worker selected pacstrap's existing user-namespace mount routine to avoid host device access. The installed baseline profile matched the signed Archiso package, including symlinks. The stock profile and mkarchiso were unchanged.

```sh
# Licensed under GPL-3.0-or-later
# Inside the isolated Arch builder
mkarchiso -v -w /work/baseline-sm1u671j/work -o /work/baseline-sm1u671j /usr/share/archiso/configs/baseline

# From the repository root on the test machine
make vm ISO=out/b01/baseline/archlinux-baseline-2026.12.17-x86_64.iso ISO_SHA256=12c1a6fb132c815a50685420a9f16b8cf4ac9e3fa2b7fb5241162ce1293386ba
```

Earlier build attempts stopped on worker setup, missing detached package signatures and a missing worker account. The final build retained signature checks. An initial guest run was interrupted because the kernel banner was hidden. The successful run added `console=tty0 console=ttyS0,115200n8 loglevel=7` to GRUB in memory. The serial log confirms the UEFI firmware, kernel, Archiso root mount and login. Build warnings concerned device permissions, a shadow file update and optional firmware. The guest reported a clocksource watchdog timeout and a missing wireless regulatory database. The stock image starts SSH, so keep the test isolated.

The baseline is unsigned and internal. No SoftwareOS features, reproducible snapshot, acceleration or physical hardware support are claimed. To roll back, stop the disposable guest and discard its private variables. The host boot path and packages were never changed. B01 made B02 dependency-ready.

The commit `58a5e5f` contains licensing, S01 and B01. Commit `0e4e1ba` moves artwork to [assets/branding](assets/branding/README.md) and updates references. All 76 artwork and notice files retained their original Git blob contents. The remote branch `b01/uefi-baseline` matched the local tip. [Workspace](https://github.com/GetSoftwareOS/SoftwareOS/actions/runs/50116862318) and [Licensing](https://github.com/GetSoftwareOS/SoftwareOS/actions/runs/50116862377) passed for that tip. No merge to main was performed.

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

## H01 · Virtual USB boot

**Partial check on 23 December 2026** · At `c324351` the I01 live ISO measured 2,278,014,976 bytes. Its copy matched SHA-256 `e71e54f851ff768412c7f20cb72335eb84bfcb99f7103e94a7a5d544b5d9e8ac` before padding with zeros to 16,000,000,000 bytes. QEMU presented the resulting sparse file as a read-only removable USB drive on an emulated xHCI controller. OVMF booted from USB and the live selector displayed both installed entries. No physical drive was accessed.

The automated run did not pass. Tesseract read “Wireshark” as “Uireshark”. After visually checking the menu, I stopped the guest before the graphics step. See the private `out/h01/usb-llkmb_z2/` directory for `report.json`, `serial.log`, `ready.png`, `ready.txt` and `check.log`. The separate `make check` suite passed with 337 Python tests passing, one optional skip, 40 Rust tests passing and one optional query ignored. H01 remains open for a hardware-ready image and a physical graphics, hotplug and file workflow run.

## H01 · Hardware evidence report · Opus

**22 December 2026** on `h01/hardware-evidence` from `8185c04`, following the brief in Codex's D01 handoff. [The report](tools/hardware.py) reads PCI IDs, bound and DRM drivers, declared and installed firmware, KMS cards and connectors, EDID and boot options from sysfs and procfs. It also reads the kernel log when that is permitted. `--watch` records DRM uevents and connector changes during a hotplug window. `--renderer` asks Mesa through EGL, in a child process, for each render node's OpenGL ES renderer. Each finding has a fixed severity and a category: unsupported, problem, missing-evidence or note. That keeps evidence the report could not observe separate from unsupported hardware. EDID serial numbers, DMI serials and disk UUIDs are never recorded. No application is named. The [handoff](docs/handoffs/H01.md) gives the interface, every finding code and the requests for Codex.

**Unit evidence** — 48 new tests build synthetic sysfs trees for supported, missing and unsupported hardware. Supported: an i915 desktop and a hybrid desktop with a render-only discrete GPU. Missing: an empty root, no display controller, an AMD controller without a driver or firmware that falls back to simpledrm, a driver without KMS, missing firmware, no connected display, damaged EDID and a denied kernel log. Unsupported: `nvidia`, `vfio-pci`, an unknown driver, `nomodeset`, a framebuffer-only boot and virtual GPUs. The renderer and hotplug tests use a scripted EGL result, monitor and clock. An audit hook confirms that collecting a report opens nothing for writing and starts no process. Thirty-three deliberate faults planted in a scratch copy each failed at least one test.

**Development host** — A read-only run on the Arch host, which does not use the SoftwareOS profile, checked the parsers on real hardware. Intel HD 530 [8086:1912] used i915 with all 47 declared firmware files and a Mesa hardware context, with no display attached. NVIDIA T400 [10de:1ff2] used the proprietary `nvidia` driver and drove the only monitor. The report correctly failed with `gpu-driver-unsupported` and `no-connected-display`. The kernel log was restricted. An ordinary user could listen for uevents. The Mesa and NVIDIA shader cache directories were unchanged after the renderer probe. The private reports are under `out/h01/` in the worktree. A rerun after the review fixes gave the same results.

**Review follow-up** — On 23 December Codex reviewed `83f93fb` and asked for two corrections, both now made. The independence test searched the tool's source for catalog words, so a valid manifest with ID and package `code` failed it. A behavioural test replaces it. It reports the same fixture with no catalog, with the `code` manifest, with a replacement catalog and with the project catalog. All four reports are identical, and the report opens only the tool and the fixture's hardware paths. Fixture roots also reached host probes. `--root` now refuses `--watch` and `--renderer` before anything opens and never runs `modinfo`. `collect()` rejects the real probes for a fixture, and reports record `source`.

`make check` passed 238 Python tests (48 new, with the opt-in live EGL test skipped) and 38 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 36 Rust tests. REUSE lint passed for 208 files. Rust and REUSE ran from the main checkout's private `out/tooling/` at the lowest CPU and I/O priority with a private `TMPDIR`. Logs are under `out/h01/` in the worktree.

**Gaps** — The lock has no firmware package, so amdgpu, radeon, xe and recent nouveau GPUs should fail or lose acceleration. The snapshot offers `linux-firmware-amdgpu`, `-intel`, `-nvidia`, `-radeon` and `-whence`. The live user's shell is the selector and the kernel log is restricted, so nobody can run the report on a physical PC booted from the ISO yet. labwc uses the pixman renderer, so applications probably get llvmpipe even on a native GPU. This is unverified on hardware. Only the Vulkan loader is locked. The A01, A02 and I01 workflows drive QEMU and have no physical-hardware equivalent. The lock, image, selector, commands, README and backlog are unchanged. No guest or image build took place. H01 remains open until a documented physical PC passes the graphics and file workflows on the selected profile.

## D03 · Preference state · Opus

**23 December 2026** on `d03/user-state` from `5bc9d74`, following the brief in Codex's D02 handoff. This covers only the unprivileged preference part of D03. [The module](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/profiles/installed/state/preferences.py) creates, migrates, repairs and updates one account's preferences in `$XDG_CONFIG_HOME/softwareos`. It uses a versioned, application-independent schema, atomic saves with a previous copy, a writer lock and a fixed error contract with exit codes. It runs as the session account, refuses root and never opens anything outside its folder. Application IDs are opaque. The [handoff](docs/handoffs/D03.md) gives the interface, schema, error contract and requests for Codex.

**Unit evidence** — 61 new tests use temporary homes holding project files and another program's settings, and prove those keep their bytes, inode and modification time. They cover first use, including six simultaneous first uses. They cover repeated runs that write nothing, 25 invalid changes and 32 damaged documents, newer schemas shown read-only or not at all, and injected migrations. A child is killed with SIGKILL before each of the 35 disk changes in first use, update, migration and repair, then again with a half-written file, giving 70 states. Each recovers. EROFS, EACCES, EPERM, ENOSPC, EDQUOT and EIO are injected at each save step. Six forked writers run with a reader, and links, FIFOs and foreign or writable folders are refused. An audit hook checks every path touched during a session with 28 IDs. Where unprivileged namespaces work, a private 128 KiB tmpfs gives real ENOSPC for blocks and inodes and a bind mount gives EROFS. Each of 48 deliberate faults planted in a scratch copy of the module failed at least one test. The first run caught 46, and the two weak tests were strengthened.

`make check` passed 312 Python tests (61 new) and 38 Rust tests in 21 seconds. The kernel namespace test ran, and only the opt-in live EGL test was skipped. `python3 -B tests/build/independent.py` passed 36 Rust tests. REUSE lint passed for 221 files. Rust and REUSE ran from the main checkout's private `out/tooling/` at the lowest CPU and I/O priority with a private `TMPDIR`. Logs are under `out/d03/` in the worktree. `origin/main` gained the D02 merge `b64e800` during the work. The branch keeps the requested base, and the only shared file both touch is this one.

**Gaps** — The module is not installed or run at login, and no guest, image or reboot test took place. Power-loss durability rests on a tested flush order, not on observed ext4 behaviour. The lock is advisory, and any program the user runs can still rewrite the document. Login, machine identity, image wiring, VM runs, the lock, README and backlog are unchanged and stay with Codex. D03 remains open until two installations show separate identities, authentication and persistent state.

## H01 · Console summary · Opus

**23 December 2026** on `h01/console-summary` from `c324351`, item 1 of the [standing Opus queue](docs/handoffs/README.md#standing-queue-for-opus). [The formatter](tools/hardware_summary.py) prints a bounded plain-text summary of a saved schema 1 hardware report for a console in the local session. It reads a file or standard input of at most 4 MiB and prints at most 5 to 1000 lines of 40 to 240 printable ASCII characters. The verdict and errors come first. The exit status separates passed, failed, unverified and unreadable reports. It checks that the recorded result agrees with the findings and that each known code keeps its fixed severity. It prints only listed fields, escapes every control and non-ASCII character, refilters boot options and scrubs identifiers from free text. It opens only the report and runs no probe. The [handoff](docs/handoffs/H01-summary.md) gives the command line, Python interface, limits and error result Codex asked for.

**Unit evidence** — 42 new tests feed it reports from `hardware.collect()` on synthetic machines and hand-made variants. For five machines, with and without `--strict`, its verdict and exit status match the report tool's. It covers missing files, FIFOs, every deleted section and nested key, 19 invalid documents, results that disagree with their findings, 13 wrong values in every field, a seeded fuzz of 400 reports, a sparse 1 GiB file, exactly 4 MiB and one byte more, an endless pipe, a report with 20,000 findings and 1 MiB strings, terminal control sequences in every string and planted serial numbers, UUIDs, MAC and email addresses and home folders. An audit hook sees one open of the report and nothing else. Forty-one of 42 faults planted in a scratch copy failed at least one test. The survivor removes a size check that the bounded read already covers.

`make check` passed 380 Python tests (42 new, with the opt-in live EGL test skipped) and 40 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 38 Rust tests. REUSE lint passed for 242 files. Rust and REUSE ran from the main checkout's private `out/tooling/` at the lowest CPU and I/O priority with a private `TMPDIR`. Logs are under `out/h01-summary/` in the worktree.

**Gaps** — The summary is not installed or wired into the selector, and no guest, live session or physical console has shown it. Codex owns that integration on `h01/live-hardware` and runs an earlier draft in its private guest. The consistency check catches damage and version skew, not forgery. The scrubbing is a pattern match. The lock, image, selector, `tools/hardware.py`, README and backlog are unchanged. H01 remains open until a documented physical PC passes the graphics and file workflows on the selected profile.

## H01 · Physical qualification checklist · Opus

**23 December 2026** on `h01/qualification-checklist` from `c324351`, item 2 of the [standing Opus queue](docs/handoffs/README.md#standing-queue-for-opus). [The checklist](docs/hardware/qualification.md) gives the physical H01 procedure and a blank result sheet for PCI IDs, firmware, renderer, displays, hotplug, application switching and file verification. It separates physical evidence from VM, development host and fixture evidence, of which only physical evidence can qualify. It treats the open firmware, live report and session renderer gaps as blockers. It uses catalog IDs and lets reviewed alternate applications take the creation and analysis roles. No results are recorded. The [handoff](docs/handoffs/H01-checklist.md) gives the details.

**Unit evidence** — Seven new tests check that links and anchors resolve, the P01 digests match the fixture generator, the catalog IDs, profiles, workflows and Make targets exist, every result cell is empty, only physical evidence qualifies and no personal identifier is requested. Eight faults planted in a copy of the document each failed at least one test.

`make check` passed 345 Python tests (7 new, with the opt-in live EGL test skipped) and 40 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 38 Rust tests. REUSE lint passed for 242 files. Rust and REUSE ran from the main checkout's private `out/tooling/` at the lowest CPU and I/O priority with a private `TMPDIR`. Logs are in `out/h01-checklist/` in this worktree.

**Gaps** — The procedure has not run on a physical PC. Steps 3 and 4 wait for a way to run the report in the live session, which Codex is integrating. H01 remains open until a documented physical PC passes the graphics and file workflows on the selected profile.

## H01 · Report coverage gaps · Opus

**23 December 2026** on `h01/edge-cases` from `c324351`, item 3 of the [standing Opus queue](docs/handoffs/README.md#standing-queue-for-opus). A line-coverage trace, the findings table and planted faults showed report paths the main tests never ran: 12 of the 21 drivers in the support table, `gpu-basic`, `no-pci-display-controller`, reported firmware versions, an unknown kernel release, kernel log read errors, dropped hotplug events, parts of the summary text and the `--output` folder check. [26 new tests](tests/build/test_hardware_edge_cases.py) cover them with synthetic inputs and check the H01 findings table and driver lists against the code. The report is unchanged. The [handoff](docs/handoffs/H01-edge-cases.md) proposes two report changes, held as expected failures: Wi-Fi and other non-GPU firmware failures should not fail the GPU report, and USB display adapters should not be attributed to the USB controller.

**Unit evidence** — The new file passes with the 2 expected failures. Of 26 faults planted in a copy of the report, the new file caught all 26 and the main suite missed 24. A wrong severity in the findings table was caught by the new file and missed by the main suite.

`make check` passed 364 Python tests (26 new, with 2 expected failures and the opt-in live EGL test skipped) and 40 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 38 Rust tests. REUSE lint passed for 241 files. Rust and REUSE ran from the main checkout's private `out/tooling/` at the lowest CPU and I/O priority with a private `TMPDIR`. Logs are in `out/h01-edge/` in this worktree.

**Gaps** — Synthetic layouts only. The EGL probe and netlink bodies are still covered only by the opt-in live test and a physical run. H01 remains open.

## H01 · Evidence review · Opus

**23 December 2026** on `h01/evidence-review` from `62e2243`, item 1 of the standing Opus assignment. [The review](tools/check_hardware_evidence.py) reads one saved schema 1 hardware report offline and says whether it holds the evidence H01 needs from a physical PC: a host report with no sign of a VM, a native GPU with firmware evidence, a hardware renderer on that GPU's render node, a connected and enabled output with a valid EDID on that GPU, and one connector on that GPU unplugged and replugged with a matching DRM uevent for each change. Fixture reports, VMs, software or virtual renderers, unrelated uevents and malformed, oversized or self-contradicting reports never count. Each gap has a fixed reason and no report text is printed. **COMPLETE never qualifies a PC.** The [handoff](docs/handoffs/H01-evidence.md) gives the interface, every reason and two decisions for Codex.

**Unit evidence** — 90 new tests feed the review reports from `tools/hardware.py`'s own `collect()` on synthetic machines, plus edited, damaged and unreadable variants. They cover every reason, the same-GPU rule on a hybrid machine, every value replaced by other types, every string replaced by a terminal escape and identifiers that never reach the output, and a run in isolated mode. Of 73 faults planted one at a time, 71 failed a test. The other two are redundant checks behind another check.

`make check` passed 503 Python tests (90 new, with the 2 expected failures in `test_hardware_edge_cases.py` and the opt-in live EGL test skipped) and 40 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 38 Rust tests. REUSE lint passed for 250 files. Rust and REUSE ran from the main checkout's private `out/tooling/` at the lowest CPU and I/O priority with a private `TMPDIR`. Logs are in `out/h01-evidence/` in the worktree.

**Gaps** — Synthetic reports only. No physical report exists yet. An unread kernel log is a recorded limitation rather than a gap, because the live user cannot read it. The review is not wired into the selector or checklist, which Codex owns. H01 remains open until a documented physical PC passes the graphics and file workflows on the selected profile.

## I02 · Inventory comparison · Opus

**24 December 2026** on `i02/inventory-compare` from `62e2243`, item 2 of the standing Opus assignment on the coordination board and preparation for I02. [The comparison](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/tools/compare_inventory.py) reads saved B02 package lists, saved pacman databases in D01's installed layout and the lock offline. It reports missing, extra, drifted, duplicate, build-only and malformed entries, and links a D01 or D03 `build.json` and B02's `SHA256SUMS` to the lock, ISO and files. It mounts, extracts, builds and boots nothing. The [handoff](docs/handoffs/I02-inventory.md) documents the expected differences and the procedure for I02 qualification.

**Unit evidence** — 66 new tests use synthetic lists, databases, locks, build records and checksum files. They include symbolic links, pipes and paths swapped between check and open, untrusted text with terminal escapes and contract tests against the checked-in lock and the B02 and D01 source. Of 50 faults planted in a scratch copy of the tool, the tests caught 49. The remaining one is equivalent. Read-only runs on saved files matched B02 build `z_uxju44` and the D01 build made from it, and reported the five firmware packages a newer lock adds.

`make check` passed 479 Python tests (66 new, with 2 expected failures and the opt-in live EGL test skipped) and 40 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 38 Rust tests. REUSE lint found 250 of 250 files compliant.

**Gaps** — No installed root has been read, because D01 keeps only the raw disk and mounting is out of scope. I02 stays open until D02, D03 and H01 pass and a candidate is qualified.

## I02 · Recovery matrix · Opus

**24 December 2026** on `i02/recovery-plan` from `62e2243`, item 3 of the standing Opus assignment on the coordination board and preparation for I02. [The recovery matrix](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/docs/installation/recovery-matrix.md) maps each credible failure of the D01 disk, the D02 installer and D03 login and state to its evidence, the effect on data, the gaps and a check that repeats on disposable media. It proposes six guest checks for I02 and lists nine gaps for review, led by the lack of any way to reach `/home` after a root verification failure. The [handoff](docs/handoffs/I02-recovery.md) holds the requests for Codex.

**Unit evidence** — 10 new tests cover recovery paths no existing test reached. A retry after an interrupted install completes an exact copy with the same image, and stops before any header with another image or after a partial header write. A first-boot enrollment cut before its commit enrolls again. 11 failed preconditions or damaged account state refuse before any prompt, write or mount. A full or read-only `/var` at first boot fails closed and enrolls after repair, and an enrolled account needs no write to `/var`. Login falls back to defaults when the preference store cannot open its folder. 19 faults were planted in scratch copies of the product code. The new file caught all 19 and the existing D02 and D03 suites caught one.

`make check` passed 423 Python tests (10 new, with 2 expected failures and the opt-in live EGL test skipped) and 40 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 38 Rust tests. REUSE lint found 250 of 250 files compliant.

**Gaps** — No guest ran. The proposed guest checks and the product decisions in the handoff are open. An installed system also keeps no journal after power-off, because it inherits the live setting, and never checks the `/var` and `/home` file systems at boot. I02 stays open until D02, D03 and H01 pass and its own recovery tests run.

## I02 · Installed disk size report · Opus

**24 December 2026** on `i02/size-report` from `62e2243`, a self-identified gap after the standing Opus list. I02 needs a size calculation and ADR 0008 asks for measured installed footprints. [The size report](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/tools/installed_size.py) reads a saved raw disk offline and read-only, checks both GPTs against `build/disk.py`'s plan and reports FAT32, ext4 and dm-verity use per partition. The minimum disk is 18178 MiB. Both saved 20 GiB development disks, D01 `build-myx_miw5` and D03 `build-pjdwm69k`, matched the plan. Their root uses 5861 of 8192 MiB (72 %) and the SHA-256 tree 64.5 of 128 MiB. The [handoff](docs/handoffs/I02-size.md) has the full table and the size formula.

**Unit evidence** — 30 new tests use sparse disks whose GPT, FAT32, ext4 and dm-verity headers the tests write. They cover damaged and inconsistent tables and file systems, 300 random metadata changes, unreadable paths, a read-only open within a fixed read budget and the command line. All 34 faults planted in a scratch copy of the tool were caught, 6 of them after new tests.

`make check` passed 443 Python tests (30 new, with 2 expected failures and the opt-in live EGL test skipped) and 40 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 38 Rust tests. REUSE lint found 250 of 250 files compliant.

**Gaps** — Development disks only. I02's size calculation still needs the qualified candidate's disk and a decision on root headroom for larger profiles.

## I02 · Paired benchmark check · Opus

**24 December 2026** on `i02/benchmark-pairs` from `62e2243`, a self-identified gap after the standing Opus list. I02 compares installed and live performance, and the report validator checks one report at a time. [The paired check](tools/compare_benchmarks.py) validates two groups of Q01 reports with the merged validator. It then requires the same sampler settings, target, hardware, conditions and workload, as [BENCHMARKS.md](BENCHMARKS.md) asks, and one software configuration per group. Report means are compared without thresholds. A metric is marked for investigation only when five or more trials per group separate by over 5 %. The [handoff](docs/handoffs/I02-bench-pairs.md) gives the rules and verdicts.

**Unit evidence** — 37 new tests start from a 120-interval report written by the real sampler on the validator's fake host. They cover each mismatch, gap and note, duplicate and invalid reports, group statistics, escaped hostile text, a single read per report and the command line. All 39 faults planted in a scratch copy of the tool were caught, 4 of them after new tests.

**Saved reports** — The 12 Blender and 10 Wireshark selector reports of the I01 guest run are `UNCONFIRMED` because no control was recorded. The Q01 host run against an I01 guest report is `INCOMPARABLE` on settings, sampler, target and memory. The files were read in place and left unchanged.

`make check` passed 450 Python tests (37 new, with 2 expected failures and the opt-in live EGL test skipped) and 40 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 38 Rust tests. REUSE lint found 250 of 250 files compliant.

**Gaps** — No existing report records the controls, so no pair is comparable yet. No guest or timed run took place, and this is not a performance result.

## I02 · Installed settings · Opus

**24 December 2026** on `i02/installed-settings` from `62e2243`, a self-identified gap after the standing Opus list. I02 compares the installed and live systems. [The settings page](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/docs/installation/live-settings.md) lists all 17 live files, 15 kept and 2 removed, and every change the installed builder makes for the D01 and D03 disks. [The test](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/tests/build/test_installed_settings.py) checks both tables against the real builder code, so a new setting cannot reach an installed disk unlisted.

**Found** — The installed tty1 loses the live restart policy, so six quick Ctrl+D presses end the only console until a restart. The restart prompt still speaks of a live session and says that no disk was changed. Both are expected failures with a proposed change in the [handoff](docs/handoffs/I02-settings.md). The volatile journal and the serial-only boot console need a decision before an installed disk runs on a PC.

**Unit evidence** — 7 new tests, 2 of them expected failures. They caught 23 of 24 faults planted in a scratch copy, and `test_closure.py` catches the other. Five existing suites caught 10 of the 21 product faults. `make check` passed 420 Python tests (7 new, with 4 expected failures and the opt-in live EGL test skipped) and 40 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 38 Rust tests. REUSE lint found 250 of 250 files compliant.

**Gaps** — No guest booted. The findings come from the builder, a saved D03 disk and a host run of the login program. I02 remains open.

## I02 · Installed performance plan · Opus

**24 December 2026** on `i02/performance-plan` from `62e2243`, a self-identified gap after the standing Opus list. I02 asks for the installed performance suite, but `make smoke` adds its workloads and observer through a live overlay that a verified root does not have. [The plan](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/docs/installation/performance-run.md) gives every file a place in the home folder, proposes a run on a private disk copy and moves result checks to after power-off.

**Tried without a guest** — With programs copied read-only from a saved D03 disk and run in an isolated sandbox, Blender built and rendered the A01 project from the home folder and the reviewed colour check passed. Files placed in a copy of the home partition left a clean file system. The observer's user service passed the disk's own systemd check. The [handoff](docs/handoffs/I02-performance.md) lists the runner changes for Codex.

**Gaps** — No guest ran and nothing was measured. The Save As and Wireshark dialogs, the selector and a real login are untested on an installed disk. I02 remains open.

## I02 · Deployment record · Opus

**24 December 2026** on `i02/deployment-record` from `02b81e5`, a self-identified gap. I02 must document a known-good deployment and recovery steps, but nothing said what a deployment is or showed that a build record, its disk and the saved guest runs belong together. [The record](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/docs/installation/deployment-record.md) defines a deployment, says when one is known-good, has a blank sheet for I02 and gives recovery steps for virtual disks. [The check](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/tools/check_deployment.py) compares build records, saved disks and D01, D02 and D03 reports offline and read-only, including every block of the root and hash tree.

**Saved disks** — The D03 login build `build-pjdwm69k` and its D01 sibling `build-myx_miw5` are `CONSISTENT` with the merged lock and three saved runs. Both installed roots hold the lock's 484 packages. Both used D03 installations still hold the exact root, hash tree and boot files they were installed with.

**Found** — No single disk has all three kinds of evidence, because the D01 and D02 runners accept only a storage-check disk. The first boot writes two secret seed files to the ESP, so a used copy is private and its SHA-256 no longer matches the build. A rebuild from the same ISO is a different deployment, so the image itself must be kept. The [handoff](docs/handoffs/I02-deployment.md) asks Codex to decide the first point.

**Recovery** — On private copies, the check named the one damaged root block, the home folder was read without a working root and moved to a fresh copy of the recorded disk, and a home with an erased superblock was repaired. The files were identical each time. The commands were run as the page gives them, but no guest booted a result.

**Unit evidence** — 50 new tests use sparse disks with real FAT32 files, boot file structures and a complete hash tree. They cover every reason, damage on each hash level, used copies, malformed records and reports, and random byte changes. All 98 faults planted in scratch copies of the tool were caught, 4 of them after stricter tests.

`make check-plan`, `make lint` and `make test` passed 703 Python tests (50 new, with 4 expected failures and the opt-in live EGL test skipped) and 40 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 38 Rust tests. REUSE lint found 271 of 271 files compliant.

**Gaps** — Development disks only, so no deployment is known-good. No guest has booted a restored disk, and physical disks have no recovery procedure. I02 remains open.

## I02 · Recovery test runner · Opus

**24 December 2026** on `i02/deployment-record`, a self-identified gap. I02 asks for data recovery tests, and the recovery matrix only proposed them. [The runner](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/tests/vm/recovery.py) sets up an account, preferences and a project on a private copy of a login disk, then restores or damages further copies while no guest runs, boots them and compares the user's files byte for byte.

**Passed in guests on 24 December 2026** — All five cases passed on the first attempt, 16:04 to 16:14, with KVM on private copies of the saved D03 disk. The user's files were identical every time, and the serial logs show the intended cause of each refusal. See `out/i02/recovery-jdzzy7d0/`. Two gaps were confirmed on real screens. After a refused boot the screen shows only the firmware's logo, because messages go only to the serial port. The restart prompt says that no disk was changed, although an installed system does change its disk.

**Cases** — The old home on a fresh disk must ask for a new password and keep the files. Another VM UUID must give no login, and the original one must still work. One changed bit in the hash tree and one changed digit of the boot file's root hash must each stop the boot before `/var` or `/home` is mounted. A home without its superblock must give no login and work again after an offline repair.

**On real disks, before the guest run** — All five cases ran on private copies of the saved 20 GiB D03 disks, with a stand-in for each guest. The deployment check named exactly the damage each case made, the erased home was repaired and the user's files were identical every time. The runner's patterns also match the serial logs of four saved D03 boots and the D01 refusal.

**Unit evidence** — 20 new tests run whole recovery runs on small disks with real ext4 file systems and a stand-in for the QEMU monitor. All 69 faults planted in scratch copies of the runner were caught, 4 of them after stricter tests.

`make check-plan`, `make lint`, `make test` and `make build` passed 723 Python tests (20 new, with 4 expected failures and the opt-in live EGL test skipped) and 40 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 38 Rust tests. REUSE lint found 274 of 274 files compliant.

**Gaps** — A Makefile target and the full `/var`, recorded ext4 error and installer retry checks are open. See the [handoff](docs/handoffs/I02-recovery-runner.md). I02 remains open.

## I02 · Installed performance runner · Opus

**24 December 2026** on `i02/performance-runner` from `7a0d93e`, a self-identified gap. I02 asks for the installed performance suite, but the live runner adds its files through an overlay that an installed disk does not have. [The runner](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/tests/vm/installed_smoke.py) runs the unchanged live suite on a private copy of a login disk. It places the suite's files in the home folder between two boots and reads the results while the guest runs, from a copy of the home partition with its journal applied.

**Passed in a guest on 24 December 2026** — The second attempt passed in 641 seconds with KVM on the saved D03 disk, as long as the saved live run. It made 21 launches and 20 switches with one interrupted launch, one boot and one selector process. The files were unchanged after every launch and after the power-off, and memory use at the selector did not grow. See the [results](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/docs/installation/performance-run.md#first-guest-run) and `out/i02/performance-kg6bp1ow/`. These are guest results on one development disk, not PC performance.

**Failed first attempt** — Tesseract left out the button row of a complete save dialog, because an installed system lists more volumes beside it. The shared reader now reads a screen a second time, in a mode for scattered text, when an expected word is missing.

**Before the guest run** — The runner went from the saved 20 GiB D03 disk to its report, with a stand-in that replayed the screens and files of the saved live I01 run. All 22 launches gave the order and file digests of the live run, and the files were unchanged after the power-off. The reading step also worked on copies of 14 disks that real guests left without a clean shutdown, one of which a plain read could not open.

**Found** — The recovery runner started without Tesseract's English model and would have failed only in the guest. It now stops at once. The shared monitor class could lose a reply that arrives together with an event. That is fixed in `tests/vm/apps.py`. See the [handoff](docs/handoffs/I02-performance-runner.md).

**Unit evidence** — 22 new tests run the whole suite on small disks with real ext4 file systems and stand-ins for the guest and both applications. All 79 faults planted in scratch copies were caught, 5 of them after stricter tests. The recovery runner's 69 faults were caught again.

`make check-plan`, `make lint`, `make test` and `make build` passed 748 Python tests (25 new, with 4 expected failures and the opt-in live EGL test skipped) and 40 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 38 Rust tests. REUSE lint found 277 of 277 files compliant.

**Gaps** — A Makefile target and the sampler controls that a live and installed pair needs to be comparable. An installed guest shows function and trends, not PC performance. I02 remains open until H01 has passed on a PC.

## I02 · Fixes for installed systems · Opus

**24 December 2026** on `i02/installed-fixes`, which starts from `h01/live-ready` with `i02/performance-runner` merged in. The settings and recovery documents listed problems of an installed system and left them to Codex. Codex rests, the maintainer gave Opus the lead, and most of them are fixed. No second person has reviewed this.

- **Login** — The prompt returns after any number of exits, and no key ends the first-boot setup. Before, six quick presses of Ctrl+D took away the only login until a restart, and one Ctrl+C at the password question did the same.
- **Messages** — Failed services, the restart prompt, a kernel panic and the reason for a refused account appear on the screen. Before, they went to a serial port that most PCs do not have.
- **Disk check** — `/var` and `/home` are checked before each mount, and errors that ext4 has recorded are repaired. A new error makes the file system read-only.
- **Disk types** — The boot file has the drivers for NVMe, USB and eMMC disks and for RAID controllers. The kernel already had those for virtio and SATA.
- **Two disks** — While a second disk from the same image is connected, the login is refused. Before, `/var` could come from one disk and `/home` from the other.
- **Smaller ones** — The restart prompt no longer claims that no disk was changed. An interrupted first-boot setup no longer leaves a password hash behind.

**Guests** — All nine cases of `make vm-recovery` passed on 24 December on a login disk built from `049f653`. Every refused start named its reason on the screen, and the disk started as an NVMe, SATA and USB disk. `make vm-state` and `make vm-performance` passed on the same disk, with 20 switches in 652 seconds. `make vm-image` and `make vm-installer` passed on the storage-check disk of the same image. The old disk stayed without a login after 30 quick exits.

**Sheet of the pair** — The [deployment record](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/docs/installation/deployment-record.md#sheet-for-i02) asks for these values. Two cells are empty, so this pair is not known-good.

| Value | Login disk | Storage-check disk |
| --- | --- | --- |
| Date and source revision | 24 December 2026, `049f653` | Same |
| Build folder | `out/d03/build-9o0dvn16` | `out/d01/build-_nkhb94w` |
| ISO SHA-256 | `d276144e5520b63d0c5ef097b6879ad1b32594a06b457b91934a1779dad6d862` | Same |
| Lock SHA-256 | `47f176097f346c243d21f427a3d69240c3cd201bab6c0e8f8de059e4423a859b` | Same |
| Kernel | 7.3.8-arch1-1 | Same |
| Inventory comparison | `MATCH`, 493 packages | `MATCH`, 493 packages |
| Size report, disk size and root space used | `OK`, 20480 MiB, 6228.6 of 8192 MiB | `OK`, 20480 MiB, 6228.6 of 8192 MiB |
| Disk SHA-256, unused | `f14b73bd93b4f06da3b58d8d4d386fcdbeba774f83f2bba8629ddaa2d8f3b720` | `087ac63c1c83c5ef04b646cb2756b7bfc5e876263f26f079f81b1137eabcd0fc` |
| Root hash | `73cb45b3930abdbf682c4ecadbdb38c14e4f5db3d1fe3ea3e3a119152cc7940c` | `6cc4c902b1b18d5ae0e4cc7ca0b84d6bf40889cf4804bebef29ceaeec50bdf3f` |
| Boot file SHA-256 | `a8912efb94c6489f97314105bf4bee7db15a765076e6674e43b16cc576969c2a` | `c0dea47fa105be3817d36adb4cbea4d0562eef7dd0ef5683ed3f861004c77245` |
| Loader SHA-256 | `8245e32af44f780fbc3738222f108a18da35fac8e30a7cc4879428b8346d7554` | `c0234961c71400843ddfd58c5cfa3ca49f9e87414ab8a874265e0f06a725cdd8` |
| Deployment check verdict | `CONSISTENT` | `CONSISTENT` |
| D01, D02 and D03 runs | D03 `out/d03/run-8728578c` | D01 `out/d01/run-sk3xyixd`, D02 `out/d02/run-vk6oqm98` |
| H01 result | | |
| I02 performance and recovery runs | `out/i02/performance-nrn53jfa`, `out/i02/recovery-rrfazzpw` | Not applicable |
| Where the images and reports are kept | Private `out/` of the worktree `/home/alice/softwareos-opus-i02-fixes`, on a second disk | Same |
| Checked by, not the builder | | |


**Tests** — `make check` and `make build` passed 775 Python tests, with 1 opt-in skip, and 54 Rust tests. The independent checks passed, and so did REUSE lint for 285 files. All 79 planted faults were caught, 5 of them after stricter tests.

**Gaps** — No physical disk or PC has been tried. Whether an installed system keeps a small log after a restart is a privacy choice for the maintainer. See the [handoff](docs/handoffs/I02-installed-fixes.md). I02 remains open.

## H01 · First physical run · Opus

**24 December 2026** on `live/first-run` from `6dc48a6`. The maintainer ran the H01 image on an HP ProDesk 600 G3 with an NVIDIA T400 and an Intel HD 530. Opus read the 26 photos into the [result sheet](docs/hardware/h01-2026-12-24.md) and fixed the defect it showed. No second person has reviewed this.

- **Passed on the PC** — Start from USB, hardware rendering on both GPUs, unplugging and replugging the monitor, and saving and reopening files in Blender and Wireshark. It is the first proof that Mesa's Vulkan drivers work on an NVIDIA card.
- **Failed on the PC** — The mouse could not close, move or resize any window. One mouse rule in `tests/graphics/rc.xml` had turned off all of labwc's default rules, and the guest tests used only the keyboard.
- **Fixed** — The file now lists every button, drag and shortcut a person needs, with Alt+Tab to switch windows. The new `make vm-windows` uses a virtual mouse. The tested program fails it in both applications at the same point as the PC. The repaired one passes in both.
- **Left for a second run** — The window buttons, ten counted switches and photos of two file checks. They [passed](#h01--second-physical-run--opus) on the next day.
- **Slow start** — Copying the 3.3 GiB system into memory took 2 minutes and 8 seconds from the USB stick. The [proposal for the first start](docs/proposals/first-run.md) removes that copy and compares the maintainer's other ideas with the plan. The [first parts](#b02-and-u01--own-live-profile-quiet-start-and-text-screens--opus) are built.

**Tests** — All parts of `make check` passed, with 786 Python tests, 1 opt-in skip and 56 Rust tests. The independent checks passed. `make graphics-test` passed its twelve starts with the new rules. REUSE lint passed for 290 files.

**Gaps** — The repaired program has run only in guests, on top of the tested image. See the [handoff](docs/handoffs/H01-first-run.md).

## B02 and U01 · Own live profile, quiet start and text screens · Opus

**24 December 2026** on `live/first-run`, after the [first physical run](#h01--first-physical-run--opus). The maintainer asked for a quiet start, a simple text screen in place of a graphical one, and SoftwareOS's identity in place of Arch's, without duplicates and without layers on top of Arch. No second person has reviewed this, and no PC has run it.

- **Own profile** — [`profiles/live/`](profiles/live/) is complete now. The builder no longer copies Archiso's example and edits it. The boot menu, the definition of the medium and the name record are SoftwareOS's own files. Arch's record and logos are never installed, and the installed disk's boot file uses the same record. `syslinux`, a loader for older firmware, left the lock. All other 502 packages are unchanged.
- **Quiet start** — The first entry of the boot menu shows errors only and leaves the system on the stick, so 3.3 GiB of memory stay free for the application. Two more entries show every message or copy the system into memory.
- **Ready caches** — Every live start used to rebuild a library cache that the image already has, byte for byte the same. The builder now marks this cache and the log catalog as current, and the image audit requires both marks. With the drive limited to 27 MiB/s, like the USB stick, a guest logged the selector in after 6.6 s in place of 18.8 s. Without a limit it was 5.9 s in place of 8.7 s.
- **Text screens** — The selector has a title bar and a highlighted line. The last row shows the keys with arrow signs, and a box names the key for the next step. Arrow keys and one Enter start an application. Before, that took a number and two Enters. Letters act at once. Keys pressed while the system starts or while an application is open are dropped.
- **Software list** — A [trial](crates/selector/src/software.rs) of the list for a later first start, with search, one primary application and more optional ones, and a page to check the choice. It needs 4 MB of memory with 3,396 entries. No image contains it, and it downloads nothing.

**Tests** — All parts of `make check` passed, with 789 Python tests, 1 opt-in skip, 77 Rust tests and 1 ignored. The independent checks and `make graphics-test` passed, and so did REUSE lint for 297 files. A trial image passed its inspection and the guest checks of the start, the hardware report, a failing start, the window buttons, 20 switches between applications, two installations and the recovery of an installed disk. In the quiet start no screen names Arch.

**Gaps** — The trial image lacks the four Vulkan drivers. The network and a source of software are open. The [start picture and the image for the PC](#b02--start-picture--opus) followed on the next day. See the [handoff](docs/handoffs/H01-first-run.md) and the [proposal](docs/proposals/first-run.md).

## B02 · Start picture · Opus

**25 December 2026** on `live/first-run`. The maintainer asked for a start like Fedora's and approved the download of Plymouth, 1.1 MB. No second person has reviewed this. The PC ran it in the [second run](docs/hardware/h01-2026-12-25.md#start).

- **Picture** — The live system starts with the PC maker's logo, a loading circle and the SoftwareOS logo in place of a list of checks. The maker's logo comes from the PC's firmware. A PC without one shows our emblem. The theme, the settings and the list for the start file are SoftwareOS's own, and none of the package's themes is installed. The lock grew by this one package.
- **Errors** — A missing medium, a required service that fails and a stopped kernel end the picture and say what happened. The restart prompt now names the failed service. A service that fails without stopping the start appears in the hardware report. After a minute one line says that Esc shows the messages.
- **Hidden boot menu** — The first entry starts by itself after 3 seconds, and Esc opens the menu before that. The PC maker's logo stays on the screen from the firmware to the picture. For that the builder changes one command in the loader that `mkarchiso` writes. The stock command cleared the screen, and a second Esc led to GRUB's command line.
- **Cost** — 0.06 s in a guest with the drive at 27 MiB/s, like the USB stick. The limit was one second.
- **Fixed on the way** — Plymouth stops systemd's messages too late, so lines like "[ OK ] Finished ..." could flash up before the start screen. A setting for its last unit stops them first.
- **New test** — `make vm-start` compares the screen itself. Its eight cases cover every row of the agreed table.
- **Image for the PC** — `5e3adde0…` contains all of this and the four Vulkan drivers. It also started from a virtual copy of the maintainer's Ventoy stick, with the picture and with messages. That run explained nine lines with `Invalid ELF header magic` from the first run on the PC. They belong to Ventoy. The steps for the short second run were tried in a guest.

**Tests** — All parts of `make check` passed, with 806 Python tests, 1 opt-in skip, 77 Rust tests and 1 ignored. The independent checks and `make graphics-test` passed, and so did REUSE lint for 306 files. The image for the PC passed its inspection and all guest checks.

**Gaps** — Only a real PC can show its maker's logo and the change from the firmware's screen to the graphics driver. An installed disk has no picture yet. Behind Esc, Plymouth writes every message twice once the graphics driver has loaded. See the [handoff](docs/handoffs/H01-first-run.md#start-picture).

## H01 · Second physical run · Opus

**Passed on 25 December 2026** · The maintainer ran the image `5e3adde0…` on the same HP ProDesk 600 G3 with its NVIDIA T400. Opus read the 11 photos and a video into the [result sheet](docs/hardware/h01-2026-12-25.md). H01 is done with it, and the README counts 16 of 26 release tickets. No second person has reviewed the sheet.

- **Passed** — Everything the [first run](docs/hardware/h01-2026-12-24.md#what-is-left) left open: moving, resizing and closing windows with the mouse, ten switches, Blender's seven objects and the bytes of the saved capture. The hardware report passed with 0 errors and 0 warnings.
- **Start** — HP's logo, the loading circle and the SoftwareOS logo appeared, and Esc opened the hidden menu.
- **Evidence** — Four points have no photo and rest on the maintainer's report: closing a window, the number of switches, the list of seven names and the filter on the saved copy.
- **Found** — The box with the next key looked like a selected line. The entry with messages named Archiso, and a file window showed one of its folders. On the T400 the circle stands still for 1.8 s and the screen is then black for at least 1.3 s, probably while the graphics driver takes over.

**Gaps** — One PC and one monitor. AMD, Intel with a monitor, laptops, sound and network have not run.

## B02 · SoftwareOS's own image · Opus

**25 December 2026** on `live/own-names` from `c28dd52`. After the second run the maintainer asked for a key box in the middle that does not look selected, for an end of the entry with messages, and for no trace of Arch wherever a person can look, as far as that is possible. No second person has reviewed this.

- **Builder** — SoftwareOS makes its image itself in place of Archiso's `mkarchiso`. [ADR 0012](docs/adr/0012.md) has the reasons and the layout. The lock has 485 packages, 18 fewer than before and no new one. 458 of them are in the system, 35 fewer.
- **System** — It has no package manager, no tools for start files, no manuals and no development files. A list in `/usr/share/softwareos/packages` gives the catalog its versions. The builder saves the complete database beside each image.
- **Names** — In the image of the second run 621 files named Arch, programs included. Now 315 do, and only through a version, an address for bug reports or a note of the compiler inside a program. No file name and no text says Arch Linux, Archiso or pacman, except license notices and one quoted address in a script of Blender. The audit reads every file and fails on a new one. Version names such as `7.3.8-arch1-1` stay until SoftwareOS builds the kernel, systemd and Mesa itself.
- **Start** — One hook of our own finds the medium and says what to do when that fails. "SoftwareOS (safe graphics)" took the place of the two entries with messages and with a copy in memory. Esc shows the messages of any start.
- **Smaller and faster** — The private test image went from 3.64 to 3.19 GB, its start file from 39.7 to 25.5 MB and the loader for ordinary PCs from 8.2 to 1.8 MB. In a guest the start screen appears after 9.0 s in place of 10.4 s, with the 3 s in which Esc opens the menu. Medians of four starts each, turn by turn.
- **Key box** — In the middle, in brackets and without a color behind it, on the start screen, in the hardware report and in the trial list.
- **Fixed on the way** — Install scripts of some packages use programs that the packages do not ask for, and pacman goes on when one is missing. The builder has these programs ready and stops when a script reports a missing one.

**Tests** — All parts of `make check` passed, with 813 Python tests, 1 opt-in skip and 77 Rust tests. The independent checks and `make graphics-test` passed, and so did REUSE lint for 309 files. The image for the PC, `c0c56418…`, passed its inspection and all guest checks, among them the recovery of an installed disk with nine cases and a start through Ventoy.

**On the PC** — The image started on the HP ProDesk 600 G3 in a short [third run](docs/hardware/h01-2026-12-25.md#third-run-with-softwareoss-own-image), 23.0 s after Ventoy's menu and without any text before the start screen. Its hardware report passed.

**Gaps** — The PC has not run the applications, the menu or safe graphics from this image. Its screen is black for 5.4 s before the start screen. Guests render in software. The loader for 32-bit firmware was built but not started. An installed disk still starts without a picture. Compiled-in version names stay, see the [ADR](docs/adr/0012.md#names-that-stay). See the [handoff](docs/handoffs/H01-own-image.md).

## U01 · One rule for the keys · Opus

**25 December 2026** on `live/keys` from `5dea4c2`. After the third run the maintainer found the bracketed box beside the other keys out of place and asked for one arrangement on every screen. No second person has reviewed this.

- **Rule** — [ADR 0013](docs/adr/0013.md): in the last row Esc leaves on the left, Enter goes on in the middle, and the arrows turn pages on the right. The other keys stand right above. A key that does nothing right now is not shown.
- **Start screen** — `Enter Start` in the look of the other keys. After an error Enter tries again.
- **Hardware report** — The arrow keys turn the pages and Esc leaves. The number of the page is in the title.
- **Software list** — The space bar chooses and Enter continues, with the highlighted application if none was chosen. It is still a trial without a source of software.
- **Restart prompts** — The start file and the recovery program show their key in the same look.

**Tests** — All parts of `make check` and the independent checks passed. An image built from this branch, `7a3c5805…`, passed every guest test: the start with its eight cases, the start screen's keys and the report, the window buttons, 20 switches between Blender and Wireshark, two installations, nine recovery cases and a start through Ventoy. In a guest with a small screen the first page of the report showed only "Next page" and the last one only "Previous page".

**Gaps** — The software list is not in an image yet. The real PC is not needed for this change. See the [handoff](docs/handoffs/U01-keys.md).

## F01 · Pilot with Flathub's applications

**Measured on 25 and 26 December 2026** on `f01/flatpak-pilot`. This is a pilot for the [first-run design](docs/proposals/first-run.md#what-the-pilot-found), so ticket F01 stays open and the release count does not change.

Blender, Wireshark and GIMP from Flathub ran in a SoftwareOS guest and on the test PC. Compared with the image's own builds, a Blender render took 3.9 % longer and starts took 0.2 to 1.5 s longer. Blender needed 4 % less memory while open. Wireshark needed 54 MiB more, which is over the limit of 5 %. Files, closing, starting without a network, an interrupted download, a full disk and GIMP with fewer rights all passed. The [handoff](docs/handoffs/F01-pilot.md) has the numbers, the method and three things the session needs before it can start such applications.

## N01 · Network on request · Opus

**26 December 2026** on `n01/network` from `5e8e3a3`. No second person has reviewed this.

- **Rule** — [ADR 0014](docs/adr/0014.md): nothing connects before a person asks, and nothing accepts connections. Key `N` on the start screen opens the page with the Wi-Fi networks and a plugged-in cable.
- **Parts** — `iwd` joins Wi-Fi networks. systemd's own parts set addresses and names. One root helper takes six fixed requests from the live user. Five packages were added, 9.5 MB.
- **Guests** — Image `aa0e03b0…` passed every guest test, with a cable, a simulated Wi-Fi router, a wrong password, a cancel and a PC without a card among them. A connection needs 5 to 7 MiB of memory, below the limit of 20 MiB, and nothing while the network is off. After disconnecting, no program, port, address or password is left.
- **Test PC** — The [run](docs/hardware/h01-2026-12-26.md) with its Wi-Fi stick connected and reached the internet. It found a wrong message for a wrong password and networks that left the list. Both are fixed and checked in guests, and all text screens now share [one layout](docs/adr/0013.md).

**Gaps** — The message for a wrong password has not been seen again with the real router. An installed disk has the files, but does not offer the network yet. See the [handoff](docs/handoffs/N01-network.md).

## C02 · Software from Flathub · Opus

**27 December 2026** on `c02/software-list` from `962df6b`. No second person has reviewed this.

- **Rule** — [ADR 0015](docs/adr/0015.md): rules decide what can run, nothing loads unasked, and every application gets the same few rights in a sandbox. 2,573 of Flathub's 3,477 applications can be chosen today. A search finds the others too and says why they cannot.
- **First start** — Network, list, check page, download, start screen. One primary application is required, and it comes first. Later `A` on the start screen adds and removes software. Every key of the [design](docs/proposals/first-run.md#while-software-installs) works, with Skip and Cancel among them.
- **Image** — The public image contains no application. It is 0.8 GB in place of 3.2 GB. The private test image keeps Blender and Wireshark for the tests of other tickets.
- **Guests** — A small copy of Flathub in a network of its own tested the first start, later changes, a cut connection, a full disk and a server that fails. The real GIMP, Blender and Wireshark from Flathub opened from the start screen and left nothing behind.
- **Memory** — In a guest the start screen leaves all but 168 MiB to applications, and before all but 236 to 249 MiB. The kernel kept 80 MiB free that no program could use. The programs themselves need as much as before. The guest test fails above the goal of 200 MiB.
- **Found on the way** — Flatpak lets an application talk to services of the system even when it is told not to. Each application now has a message bus that leads nowhere else.
- **Test PC** — In the [run](docs/hardware/h01-2026-12-27.md) of 27 December GIMP and GNOME Calculator were loaded from Flathub at 1.3 MB/s and worked. The graphics check reported a failure, most likely because its window was closed by hand. A guest gives the same words after such a click. The check now accepts it.

**Gaps** — One PC and two applications. The message for a wrong password has not been seen again. There is no sound, no update of installed software and no list on an installed disk yet. See the [handoff](docs/handoffs/C02-software.md).

## I02 · Installation on a disk · Opus

**27 December 2026** on `i02/installed-software` from `5357657`. Everything ran on virtual disks. No second person has reviewed this.

- **Installation** — [ADR 0016](docs/adr/0016.md) replaces the former disk builder, installer and login. A person installs from the start screen of the stick, and the disk gets the same system bit by bit. Installing again keeps the files. The seven cases of the [installer test](tests/vm/installer.py) damage, cut, exchange and repair virtual disks.
- **Inventory** — The builder and the image audit now compare every file with its package, and the installer test compares the disk with the stick. This found 13 damaged driver files in the public images of 27 December, which no earlier test had noticed. The [builder](docs/adr/0012.md) no longer uses the option that caused it.
- **Size, performance and recovery** — See the [record](docs/installation/deployment-record.md), the [performance run](docs/installation/performance-run.md) and the [matrix](docs/installation/recovery-matrix.md).
- **Sound and a terminal** — [ADR 0017](docs/adr/0017.md). Sound runs only while something needs it, with a screen for the output and the volume. `T` opens a terminal, since 28 December as a screen of SoftwareOS and without foot.
- **From the test PC** — The [reported problems](docs/hardware/h01-2026-12-27.md#reported-afterwards) with their causes. An application that cannot open gets a second start without the graphics card and a reason in words, and a hidden window comes back by itself.
- **Real applications** — Ten applications from Flathub opened in guests, Firefox, Brave and LibreOffice among them.
- **Run on the test PC** — On 28 December [Firefox opened there](docs/hardware/h01-2026-12-28.md), and a wrong Wi-Fi password was named. The first download was lost with its connection and showed a wrong progress. That, a list that seemed stuck and a display check without a way out are [changed and passed in guests](docs/handoffs/I02-installation.md#after-the-test-pc-28-december). The PC did not turn off completely the first time, and the cause is not known. The maintainer heard sound.

**Ticket** — I02 is done with this evidence, and the README counts 17 of 26 tickets. Its acceptance asks for a documented known-good deployment, the size calculation and the recovery steps, without unapproved writes to a real disk. It does not ask for an installation on a real disk, which is still open.

**Gaps** — No real disk has been written, and the first one needs the maintainer's approval. Nothing of this has run on the test PC yet. Why Firefox did not open there and why the PC once stayed on is not known. See the [handoff](docs/handoffs/I02-installation.md).

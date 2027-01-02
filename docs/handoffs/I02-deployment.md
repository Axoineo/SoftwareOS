<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# I02 deployment record and check

**24 December 2026** · Opus on `i02/deployment-record` from `02b81e5`, in the worktree `/home/alice/softwareos-opus-i02-deploy`. This is a self-identified gap claimed on the coordination board. I02's acceptance asks for a documented known-good deployment and recovery steps, but nothing said which root, hash tree and boot file make one, and nothing showed that a build record, its disk and the saved D01, D02 and D03 runs belong together. [The deployment record](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/docs/installation/deployment-record.md) defines a deployment, says what makes one known-good, has a blank sheet for I02 and gives recovery steps that were tried on private copies. [The check](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/tools/check_deployment.py) compares the files offline and read-only. **No deployment is known-good yet, and I02 stays open.**

Changed paths: `tools/check_deployment.py`, `tests/build/test_check_deployment.py`, `docs/installation/deployment-record.md`, `docs/installation/recovery-matrix.md`, this handoff and a new section at the end of PROGRESS.md. The builder, installer, runners, lock, README, backlog and Makefile are unchanged.

## For Codex

1. **Decide how one deployment gets all three kinds of evidence.** `make vm-image` waits for the storage-check PASS line, and so does the `install` case of `make vm-installer`. So the refusal of a damaged root and the six installer cases have never been shown on a login disk, and D03 cannot run on a storage-check disk. The record accepts a pair built from the same ISO, lock and kernel. Accept that rule, or let both runners take a login disk.
2. **Treat used disk copies as private.** The first boot writes `loader/random-seed` and `loader/boot-secret-mixin`, 32 bytes each, to the ESP. Both D03 installations have them, with different contents. Their timestamps match the moment each guest started, before a kernel could run, and `random-seed` changes again at the second start. So the boot loader or its stub writes them, not the installed system, which never mounts the ESP. The disk's SHA-256 therefore identifies only an unused copy.
3. **Keep the qualified images.** A rebuild from the same ISO and lock gives new partition IDs, a new salt and a new certificate, so it is a different deployment. The record lists what to keep.
4. **Boot one restored disk when the guest slot is free.** [Step 3 of the recovery steps](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/docs/installation/deployment-record.md#3-return-to-the-recorded-deployment-and-keep-the-home) puts an old home on a fresh copy of the recorded disk. Expect the first-boot password prompt, then the old project and preferences. This would also answer the forgotten password case in the [recovery matrix](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/docs/installation/recovery-matrix.md).

## Interface

```sh
# Licensed under GPL-3.0-or-later
python3 -I -B tools/check_deployment.py out/d03/build-XXXX --sibling out/d01/build-XXXX \
  --lock locks/arch-x86_64.json --evidence out/d01/run-XXXX/report.json \
  --evidence out/d02/run-XXXX/report.json --evidence out/d03/run-XXXX/report.json
python3 -I -B tools/check_deployment.py out/d03/build-XXXX --skip-digest --installed COPY.raw
```

| Exit | Verdict | Meaning |
| --- | --- | --- |
| 0 | `CONSISTENT` | Everything given agrees and nothing needed for the record is missing. Notes may be present. |
| 1 | `INCOMPLETE` | Nothing disagrees, but a build, lock, digest or run is missing |
| 1 | `INCONSISTENT` | A disk, record or run describes something else, or a block is damaged |
| 1 | `INVALID` | A build record, certificate or report is malformed |
| 2 | — | Invalid options |
| 3 | `UNREADABLE` | A path is missing, unreadable or not the expected kind |

`--json` prints the same result for scripts. From Python, `check(build, sibling, lock, evidence, installed, digest)` returns a result and never raises for bad input. `render(result)`, `as_json(result)` and `EXIT[result["verdict"]]` work as in the other I02 tools.

## What it compares

| Source | Compared with |
| --- | --- |
| `build.json` | The lock's SHA-256, the certificate file's SHA-256, the disk's SHA-256 and the values below |
| `gpt.json` and the command line's partition IDs | The partition table on the disk, after the [size report's](I02-size.md) checks of both tables and every file system |
| Boot file on the ESP | The recorded command line and kernel version, read from the file itself |
| Boot file and loader | Each carries the recorded test certificate. No other file is on the ESP. |
| `loader.conf` | Slot A as default and editing off |
| Hash tree | The recorded root hash, then every block against the level above |
| Root file system | Every 4 KiB block against the hash tree. Holes in a sparse file count as zeros. |
| Sibling | Storage-check variant with the same ISO, lock and kernel. All checks above apply to it too. |
| D01, D02 and D03 reports | The disk SHA-256, size and layout they name. D02 needs all six case results, D03 two different identities. |
| A used copy (`--installed`) | The build's partition IDs, boot files, root hash and all blocks. `state`, `home` and the two seed files may differ. |

Disks and records are untrusted. They are opened read-only without following a final symbolic link, and sizes, folder depth and entry counts are bounded. Nothing is mounted, extracted, executed or written. Output holds only digests, the kernel version, numbers and fixed text, never a command line, partition ID, file name or path.

## Reasons

These codes are new. The tool also reports the codes of the [size report](I02-size.md#reasons) and `too-large`, `not-utf8`, `invalid-json` and `lock-malformed` from the [inventory comparison](I02-inventory.md).

| Code | Kind | Message |
| --- | --- | --- |
| `build-malformed` | invalid | build.json lacks a valid digest, kernel or command line. |
| `certificate-malformed` | invalid | test-cert.pem is not one PEM certificate. |
| `evidence-malformed` | invalid | The report is not a complete D01, D02 or D03 report. |
| `certificate-differs` | difference | test-cert.pem differs from the build record. |
| `lock-differs` | difference | The build record names another lock. |
| `gpt-record-differs` | difference | gpt.json differs from the disk's partition table. |
| `partition-ids-differ` | difference | The command line or the build's disk names other partitions. |
| `boot-files-damaged` | difference | The ESP or a boot file on it cannot be parsed. |
| `boot-files-differ` | difference | The ESP lacks a boot file or holds another file. |
| `boot-config-differs` | difference | loader.conf does not select slot A with editing off. |
| `command-line-differs` | difference | The boot file's command line is not the recorded one. |
| `kernel-differs` | difference | The boot file's kernel version is not the recorded one. |
| `signer-differs` | difference | A boot file does not carry the recorded certificate. |
| `boot-digest-differs` | difference | A boot file differs from the build's disk. |
| `hash-tree-unsupported` | difference | The hash tree does not use the builder's settings, so no block was checked. |
| `root-hash-differs` | difference | The hash tree does not give the recorded root hash. |
| `hash-blocks-damaged` | difference | Blocks of the hash tree do not match the level above. |
| `root-blocks-damaged` | difference | Root blocks do not match the hash tree. |
| `boot-seeds-present` | note | The ESP holds seed files from a boot. Do not share this copy. |
| `disk-digest-differs` | difference | The disk's SHA-256 is not the recorded one. |
| `sibling-differs` | difference | The sibling comes from another ISO, lock or kernel. |
| `sibling-same-variant` | difference | The sibling is not a storage-check disk. |
| `evidence-other-disk` | difference | The report is about a disk that was not given. |
| `evidence-layout-differs` | difference | The report's disk size or layout is not the disk's. |
| `not-login-build` | gap | The recorded build is not a login disk. |
| `lock-not-given` | gap | No lock was given. |
| `disk-digest-skipped` | gap | The disk's SHA-256 was not checked. |
| `sibling-missing` | gap | No storage-check disk from the same ISO was given. |
| `evidence-missing` | gap | No passing run of this kind was given for the disks. |
| `evidence-partial` | gap | The installer report does not hold all six cases. |

## Evidence

**Saved disks** — The login build `out/d03/build-pjdwm69k` with its sibling `out/d01/build-myx_miw5`, the lock from `02b81e5` and the reports `out/d01/run-5ewvmgws`, `out/d02/run-6i5m2o8r` and `out/d03/run-zua_0rs2` give `CONSISTENT`. Both whole-disk digests were read and match. No root or hash block is damaged. Both used installations from the D03 run still hold the login disk's exact root, hash tree and boot files. For both roots the inventory comparison gives `MATCH` with 484 packages, read from the installed package database, and the size report gives `OK`. The [record](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/docs/installation/deployment-record.md#development-values) has all values.

**Recovery steps** — Tried on private copies of the first D03 installation, which were deleted afterwards. With one changed root byte, the check named the damaged block, the home folder was read without a working root, and a fresh copy of the recorded disk with the old home passed the check and `e2fsck -fn`. With the first 8 KiB of `home` erased, a repair from the backup superblock worked. All files were identical each time. The root case was run twice, the second time with the page's commands exactly as written. No guest booted any copy.

**Unit evidence** — `tests/build/test_check_deployment.py` has 50 tests in 9 classes. They build two sparse disks with real FAT32 files, boot files with a certificate table and a complete hash tree over the 8192 MiB root, on top of the size report's disk builder. They cover a complete pair, every reason, damage on each hash level and in root blocks, files and names on the ESP, used copies, malformed records, certificates and reports, random byte changes that never raise, unchanged inputs, the command line and an isolated subprocess run. Contract tests tie the expected names, settings and report fields to `build/installed.py` and the three runners, the record's byte offsets to `build/disk.py`, and the reasons to the table above.

**Planted faults** — 98 faults were planted one at a time in scratch copies of the tool. The first full run caught 93. Four misses led to stricter tests, and one fault that did not parse was replaced. All 98 are now caught.

`make check-plan`, `make lint` and `make test` passed 703 Python tests (50 new, with 4 expected failures and the opt-in live EGL test skipped) and 40 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 38 Rust tests. REUSE lint found 271 of 271 files compliant. Logs are in the worktree's private `out/i02-deploy/`.

## Limitations

- `CONSISTENT` means that the files agree. It is not a qualification and does not replace H01 or I02's own runs.
- Signatures are not verified. The tool finds the recorded certificate in each boot file. The builder runs `sbverify`.
- The reports carry no signature or time. The tool trusts that a runner wrote them, and the runners write a report only after every check has passed.
- Only the D01 plan with slot A is understood. A future layout needs its plan in `build/disk.py` and new names here.

## State and review

**Ready for review** as a local commit on `i02/deployment-record`. It is not pushed. No guest or benchmark slot was used or reserved. The saved disks were only read.

| Reviewer | Revision | Verdict |
| --- | --- | --- |
| — | — | Pending |

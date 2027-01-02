<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# I02 installed disk size report

**24 December 2026** · Opus on `i02/size-report` from `62e2243`, in the worktree `/home/alice/softwareos-opus-i02-size`. The standing Opus list is done, so this is a self-identified gap claimed on the coordination board. I02's acceptance asks for a size calculation, and [ADR 0008](../adr/0008.md) calls the slot sizes development limits to revisit "with measured installed footprints". Nothing measured a built disk. [The size report](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/tools/installed_size.py) reads a saved raw disk from `make image` or `make login-image` offline and read-only. It checks the partition table against `build/disk.py`'s plan and reports each partition's use, the root slot's headroom and the space the dm-verity tree needs. **I02 stays open.**

Changed paths: `tools/installed_size.py`, `tests/build/test_installed_size.py`, this handoff and a new section at the end of PROGRESS.md. The layout, image builder, installer, lock, README, backlog and Makefile are unchanged.

## Interface

```sh
# Licensed under GPL-3.0-or-later
python3 -I -B tools/installed_size.py out/d01/build-XXXX/installed.raw
python3 -I -B tools/installed_size.py --json out/d03/build-XXXX/installed.raw
```

| Exit | Verdict | Meaning |
| --- | --- | --- |
| 0 | `OK` | The partition table matches the plan for the disk's size and every file system agrees with it. Notes may be present. |
| 1 | `PROBLEMS` | The size is outside the plan's range, a GPT is missing, damaged or inconsistent, the layout differs, or a file system or the dm-verity tree disagrees |
| 2 | — | Invalid options |
| 3 | `UNREADABLE` | Missing, unreadable, a symbolic link, not a regular file or not a whole number of MiB |

From Python, `measure(path)` returns a result and never raises for bad input. `render(result)` gives text lines, `as_json(result)` a JSON-ready dict with sizes in bytes, and `EXIT[result["verdict"]]` the exit status. The layout comes from `disk.plan`, `disk.MIN_MIB` and `disk.MAX_MIB`, so a change to the plan changes the report without editing the tool.

## What it reads

| Region | Check | Reported |
| --- | --- | --- |
| Both GPT headers and partition arrays | Signature, header and array CRC32, field ranges, backup location, matching backup. Names, types, starts and sizes must equal the plan, in order, with unique IDs. | Partition starts and sizes |
| ESP boot sector and first FAT | FAT32 type, sector and cluster sizes, table large enough for the clusters, size equal to the partition | Used and free bytes from a scan of the allocation table. Reserved high bits are ignored. |
| ext4 superblocks of `system-a`, `state` and `home` | Magic, block size, 64-bit counts, size equal to the partition, label equal to the partition name, free counts not above totals. The root must have no journal. | Used and free bytes, inodes, journal |
| dm-verity superblock on `verity-a` | Version 1, normal format, SHA-1, SHA-256 or SHA-512, power-of-two block sizes, data size equal to `system-a`, tree within the partition | Bytes the superblock and all tree levels need |
| First MiB of `system-b` and `verity-b` | All zero | `empty`, or a note that the slot is in use |

File systems are read only when the partition table matches the plan, so a wrong table cannot cause misleading usage figures. The image is opened once with `O_RDONLY`, `O_NOFOLLOW` and `O_NONBLOCK` after an `lstat` check, and `fstat` confirms it is a regular file. At most 20 reads and about 11 MiB are read, most of it the FAT. Nothing is written. Output holds numbers, partition names from the plan and fixed text. Names read from the disk are compared but never printed.

## Size calculation

From `build/disk.py` on `62e2243`:

| Item | MiB |
| --- | ---: |
| GPT metadata at both ends | 2 |
| ESP | 512 |
| Two root slots of 8192 | 16384 |
| Two hash partitions of 128 | 256 |
| State | 512 |
| Minimum home | 512 |
| **Minimum disk** | **18178** |
| Home on a larger disk | disk − 18178 + 512 |
| Maximum disk the plan accepts | 65536 |

Measured on two saved development disks, both 20480 MiB, using the I01 ISO with 484 live packages:

| Partition | Size MiB | D01 `out/d01/build-myx_miw5` used | D03 `out/d03/build-pjdwm69k` used | Free |
| --- | ---: | ---: | ---: | ---: |
| ESP (FAT32) | 512 | 31.0 MiB | 31.0 MiB | 480.0 MiB |
| `system-a` (ext4, no journal) | 8192 | 5861.2 MiB, 72 % | 5861.3 MiB, 72 % | 2330.8 and 2330.7 MiB |
| `verity-a` (SHA-256 tree) | 128 | 64.5 MiB | 64.5 MiB | 63.5 MiB |
| `system-b`, `verity-b` | 8192, 128 | empty | empty | — |
| `state` (ext4) | 512 | 25.5 MiB | 25.5 MiB | 486.5 MiB |
| `home` (ext4) | 2814 | 117.2 MiB | 117.2 MiB | 2696.8 MiB |

- The root uses 130014 of 524288 inodes on D01 and 130017 on D03.
- "Used" is the file system's own count, so it includes inode tables, bitmaps and, on `state` and `home`, the journal. A fresh `home` therefore shows 117 MiB before any user file.
- The dm-verity tree covers the whole 8192 MiB slot, so its size does not grow with the root's contents. A SHA-256 tree needs 4 KiB plus 16513 blocks. A SHA-512 tree would need about 130 MiB and would not fit the 128 MiB partition. A test records this.
- The disks were read in place in the primary checkout's private `out/` and not modified. D03's disk digest in its `build.json` is `8c0f3d70…`, the one recorded in the D03 progress entry.

## Reasons

| Code | Kind | Message |
| --- | --- | --- |
| `path-missing` | unreadable | The path does not exist. |
| `path-unreadable` | unreadable | The path cannot be opened or read. |
| `not-regular-file` | unreadable | The path is a symbolic link or not a regular file. |
| `not-whole-mib` | unreadable | The size is not a whole number of MiB. |
| `size-out-of-range` | problem | The size is outside the range the D01 plan accepts. |
| `gpt-missing` | problem | No GPT header was found where it belongs. |
| `gpt-header-crc` | problem | A GPT header fails its checksum or has invalid fields. |
| `gpt-entries-crc` | problem | A GPT partition array fails its checksum. |
| `gpt-backup-differs` | problem | The backup GPT does not match the primary GPT. |
| `partition-count` | problem | The disk does not have the planned number of partitions. |
| `partition-differs` | problem | A partition's name, start, size or type differs from the plan. |
| `duplicate-partition-id` | problem | Two partitions share a unique ID. |
| `esp-not-fat32` | problem | The ESP holds no valid FAT32 file system. |
| `esp-size-differs` | problem | The ESP file system size differs from its partition. |
| `ext4-missing` | problem | A partition that should hold ext4 has no valid superblock. |
| `ext4-size-differs` | problem | An ext4 file system size differs from its partition. |
| `ext4-counts-invalid` | problem | An ext4 superblock reports more free space or inodes than it has. |
| `ext4-label-differs` | problem | An ext4 label differs from its partition name. |
| `root-has-journal` | problem | The read-only root file system has a journal. |
| `verity-missing` | problem | The hash partition holds no valid dm-verity superblock. |
| `verity-data-differs` | problem | The dm-verity data size differs from the root partition. |
| `verity-tree-too-large` | problem | The dm-verity tree needs more space than its partition. |
| `slot-b-in-use` | note | An inactive slot partition is not empty. |

## Evidence

**Unit evidence** — `tests/build/test_installed_size.py` has 30 tests in 7 classes. They build sparse disks laid out like `disk.assemble()` leaves them, with GPTs, FAT32, ext4 and dm-verity headers written by the test, at the minimum size and larger. They cover a complete disk, the rendered table, a slot in use, the tree arithmetic, damaged or inconsistent primary and backup GPTs, every layout difference, each file system field, 300 random byte changes in the metadata that never raise, unreadable paths including a pipe and a device that are never opened and a path swapped after the check, sizes outside the plan, the read-only open and read budget, the command line and an isolated subprocess run. Contract tests tie the expected file system options to `build/installed.py`. A coverage test requires every reason to be raised, tested and listed here.

`make check` passed 443 Python tests (30 new, with the 2 expected failures in `test_hardware_edge_cases.py` and the opt-in live EGL test skipped) and 40 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 38 Rust tests. REUSE lint found 250 of 250 files compliant. Logs are in the worktree's private `out/i02-size/`.

**Planted faults** — 34 faults were planted one at a time in a scratch copy of the tool. The first run caught 28. The six misses led to new tests: a primary header with a wrong backup location, reserved FAT bits, a pipe or device opened before it was refused, a path swapped after the check, a partition array placed outside the disk and an impossible ext4 block size. The final run caught all 34.

## Limitations

- It measures saved images. Free counts are those the file system recorded at its last unmount. A disk that is mounted read-write elsewhere can change while it is read.
- Slot B is checked only in its first MiB. File contents, ownership and the ESP's files are not examined.
- Only the D01 plan is understood. A future layout needs its plan in `build/disk.py`.

## For I02

Run the report on the qualified candidate's disk and cite its table, the minimum disk and the home formula in I02's size calculation. Then decide, with ADR 0008, how much root headroom a larger profile needs. The current root fills 72 % of its slot.

## State and review

**Ready for review** as a local commit on `i02/size-report`. It is not pushed. No shared files, guest slots or benchmark slots were used or reserved.

| Reviewer | Revision | Verdict |
| --- | --- | --- |
| — | — | Pending |

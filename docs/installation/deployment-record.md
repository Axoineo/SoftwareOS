<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Record of an installed system

**27 December 2026** · I02. What an installed disk holds, how its size is calculated, and what was checked. [ADR 0016](../adr/0016.md) has the design and the [matrix](recovery-matrix.md) says how to recover. Everything here comes from virtual disks. No real disk has been written.

## What is on the disk

| Partition | Starts at MiB | MiB | Identified by |
| --- | --- | --- | --- |
| `esp` | 1 | 512 | The boot file, which is the file `softwareos/boot.efi` of the stick |
| `system-a` | 513 | 4096 | The root hash in the boot file. It covers every block of the system. |
| `system-b` | 4609 | 4096 | Empty |
| `state` | 8705 | 512 | Belongs to one installation: the password and the log |
| `home` | 9217 | The rest | Belongs to one person: files, software, settings |

The installer copies the system and the boot file and changes neither. Every disk that was installed from one image therefore has the same system, bit by bit, and the SHA-256 of the image identifies it. That was different in the [former design](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/docs/installation/deployment-record.md), where each build of a disk had hashes and keys of its own.

## Size

- **Smallest disk.** 9217 MiB for the first four partitions, 4096 MiB for `home` and 1 MiB for the second partition table make 13314 MiB, which is 13.96 GB. The installer says "at least 14 GB".
- **Space for a person.** The size of the disk minus 9218 MiB. A 256 GB disk leaves about 246 GB.
- **Space for updates.** Each of the two systems has 4096 MiB. The table below shows how much of that the system of today needs.

Measured by the case `whole` on a virtual disk of 16 GiB, right after the installation:

| | MiB | Of its partition |
| --- | --- | --- |
| Image for the stick | 904 | |
| `esp` with the loader and one boot file | 42 | 8 % |
| `system-a` with the hashes | 808 | 20 % |
| `state` | 25 | 5 % |
| `home` without files or software | 210 | ext4's own tables and journal |

A system could grow to five times its size before it no longer fits its partition. Applications do not count here, because they go to `home`.

## What was checked

The installed files are compared with those of the live system in two steps. The [image audit](../../tests/build/inspect_iso.py) compares every file of the live system with the checksum in its package. The [installer test](../../tests/vm/installer.py) then reads the system and the boot file back from the disk and compares them with the stick, bit by bit, before the first start and after use.

Both images come from the same lock and from commit `c5d1c10`. The public one is `66649945…` with 948 MB, and the private test image `24f68a28…` has 3,382 MB. Later commits change only tests and documents.

| Case | Result | What it shows |
| --- | --- | --- |
| Image audit | Passed for both images | Every file of the live system is the file of its package |
| `whole` | Passed, `run-am2vkilt` | From an empty disk to daily use, with another name for the stick in between. The other disks stay as they are. |
| `software` | Passed, `run-4lpn5jcc` | Software, its order and its settings survive a restart and a second installation |
| `keep` | Passed, `run-587pfdml` | A damaged system is installed again and the files stay |
| `cut` | Passed, `run-9fw7yvok` | The power goes while the system is copied. The disk does not start, its files are safe, and the next installation repairs it. |
| `two` | Passed, `run-rx58r5_0` | Two disks with SoftwareOS in one PC stay apart |
| `places` | Passed, `run-91_r7fli` | A SATA disk with old files, and a USB disk that starts in a second PC |
| `refusals` | Passed, `run-lkq6tjox` | Damage to each part is named on the screen or repaired |

## When an image counts as good for a disk

1. The image audit has passed on it.
2. All seven cases of the installer test and the [performance suite](performance-run.md) from a disk have passed on it, on one pair of images from the same lock and revision.
3. The revision is merged.
4. Somebody other than its builder has looked at the results.

The pair of 27 December meets the first two conditions. The third is met once this work is merged. The fourth is open: nobody but Opus, who built the images, has looked at the results. Until then the image counts as good for virtual disks and for a disk that may be lost, and not for a disk with somebody's data.

## Repeat it

```sh
# Licensed under GPL-3.0-or-later
python3 -B tests/build/inspect_iso.py "$(dirname "$ISO")"
make vm-installer ISO="$ISO" ISO_SHA256="$ISO_SHA256" ACCEL=kvm
```

The cases run one after the other. One name after `CASES=` runs that case alone. The test makes its own disks and never opens a device of the computer.

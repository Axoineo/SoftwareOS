<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Installed deployment record

**24 December 2026** · Prepared by Opus for I02 "Validate installed preview" from `02b81e5`. I02 must document a known-good deployment, its size and how to recover from it. This page says what a deployment is, how to check one, what a record needs and which recovery steps have been tried. **No known-good deployment exists yet.** The recorded values come from development disks and qualify nothing.

## What a deployment is

A deployment is the part of an installed disk that never changes while the system runs:

| Part | Where | Identified by |
| --- | --- | --- |
| Root file system | `system-a` | The root hash, which covers every block |
| Hash tree | `verity-a` | The same root hash |
| Boot file (kernel, ramdisk and command line) | `EFI/Linux/softwareos-a.efi` on `esp` | Its SHA-256. Its command line holds the root hash and the partition IDs. |
| Boot loader and its settings | `EFI/BOOT/BOOTX64.EFI`, `loader/loader.conf` on `esp` | The loader's SHA-256, slot A as default and editing off |

The account on `state` and the files on `home` belong to one installation, not to the deployment.

- **A rebuild is another deployment.** Every build makes new partition IDs, a new hash salt and a new signing key, which it then deletes. The two saved login disks have the same ISO, lock and kernel but different root hashes. A lost disk image cannot be built again, so keep the image itself.
- **The disk's SHA-256 identifies only an unused copy.** The first boot already changes `state`, `home` and `esp`. After that, identify the deployment by its root hash and boot files.
- **A used copy is private.** The first boot stores two secrets on `esp`, `loader/random-seed` and `loader/boot-secret-mixin`. They differ between installations. `state` also holds the password hash.

## When a record is known-good

All of these must be true for one pair of disks, a login disk and a storage-check disk built from the same ISO and lock:

1. The lock and builder are merged and reviewed. Both disks were built from them.
2. The [inventory comparison](../handoffs/I02-inventory.md) gives `MATCH` for both roots.
3. The [size report](../handoffs/I02-size.md) gives `OK` for both disks.
4. The [deployment check](../handoffs/I02-deployment.md) gives `CONSISTENT`. This needs passing D01, D02 and D03 runs on these exact disks.
5. H01 has passed, and I02's performance and recovery tests have passed on this pair.
6. Both build folders, the B02 artifacts and the three reports are kept. Someone other than the builder has signed the sheet below.

A pair is needed because the D01 boot check and the D02 installer check accept only a storage-check disk, while only a login disk can pass D03.

## Checking a pair

These commands only read saved files. They need no guest, device or privilege. `LOGIN` and `STORAGE` are the two build folders, `ARTIFACTS` is the B02 folder and `NEW` is an empty private folder.

```sh
# Licensed under GPL-3.0-or-later
for BUILD in "$LOGIN" "$STORAGE"; do
  SAVED="$NEW/$(basename "$BUILD")"
  mkdir -p "$SAVED"
  debugfs -R "dump /usr/share/softwareos/packages $SAVED/packages" "$BUILD/installed.raw?offset=537919488"
  python3 -I -B tools/compare_inventory.py --lock "$ARTIFACTS/arch-x86_64.json" \
    live="$ARTIFACTS/pkglist.x86_64.txt" installed="$SAVED/packages" \
    --build "$BUILD/build.json" --sums "$ARTIFACTS/SHA256SUMS"
  python3 -I -B tools/installed_size.py "$BUILD/installed.raw"
done
python3 -I -B tools/check_deployment.py "$LOGIN" --sibling "$STORAGE" \
  --lock "$ARTIFACTS/arch-x86_64.json" --evidence "$D01_RUN/report.json" \
  --evidence "$D02_RUN/report.json" --evidence "$D03_RUN/report.json"
```

The last command reads both disks in full. It took about 100 seconds for two 20 GiB disks on the development computer. `--skip-digest` leaves out the two whole-disk digests and is enough for a quick look, but not for a record.

## Development values

The newest pair was built from `049f653` on 24 December 2026. Its values are in the [I02 sheet](../../PROGRESS.md#i02--fixes-for-installed-systems--opus). All checks passed on it, and so did I02's recovery and performance tests. It is **not** a known-good deployment: H01 has not passed, the builder is not merged, and only the builder has checked it.

The pair before it, `out/d03/build-pjdwm69k` and `out/d01/build-myx_miw5`, passed the same three checks but has the problems that the [fixes for installed systems](../handoffs/I02-installed-fixes.md) removed. Two installations made from it had each been set up, used and restarted. Both still held exactly the login disk's root, hash tree, boot file and loader.

The minimum disk is 18178 MiB. Home gets the disk size minus 17666 MiB. The [size report](../handoffs/I02-size.md#size-calculation) has the full calculation.

## Sheet for I02

Copy this table into the I02 progress entry and fill in every cell from the commands above. Leave a cell empty rather than guess. An empty cell means the deployment is not known-good.

| Value | Login disk | Storage-check disk |
| --- | --- | --- |
| Date and source revision | | |
| Build folder | | |
| ISO SHA-256 | | |
| Lock SHA-256 | | |
| Kernel | | |
| Inventory comparison | | |
| Size report, disk size and root space used | | |
| Disk SHA-256, unused | | |
| Root hash | | |
| Boot file SHA-256 | | |
| Loader SHA-256 | | |
| Deployment check verdict | | |
| D01, D02 and D03 runs | | |
| H01 result | | |
| I02 performance and recovery runs | | |
| Where the images and reports are kept | | |
| Checked by, not the builder | | |

## Recovery steps

These steps work on raw files of virtual disks, with every virtual machine that uses them powered off. They need no privilege. **They are not approved for a physical disk.** Rescuing files from a PC needs its own reviewed procedure.

`OLD` is a copy of the damaged disk and `LOGIN` is the kept build folder. Always work on a copy, because the damaged disk may be the only place where the files exist. Partition offsets are the same for every disk size: `state` starts at byte 17986224128 and `home` at byte 18523095040.

### 1. Find the damage

```sh
# Licensed under GPL-3.0-or-later
cp --sparse=always "$DAMAGED" "$OLD"
python3 -I -B tools/check_deployment.py "$LOGIN" --skip-digest --installed "$OLD"
python3 -I -B tools/installed_size.py "$OLD"
e2fsck -fn "$OLD?offset=18523095040"
```

The first check says whether the root, hash tree or a boot file is damaged and gives the first damaged root block. Lines that start with `gap` do not matter here. `e2fsck -fn` changes nothing and exits with 0 if `home` is sound.

### 2. Save the files

```sh
# Licensed under GPL-3.0-or-later
mkdir -m 700 "$FILES"
debugfs -R "rdump /live $FILES" "$OLD?offset=18523095040"
```

This does not need a working root or password. If step 1 found errors on `home`, repair the copy first. Add `-b 32768 -B 4096` if `e2fsck` cannot find the file system, so that it uses the backup superblock:

```sh
# Licensed under GPL-3.0-or-later
e2fsck -fy "$OLD?offset=18523095040"
```

### 3. Return to the recorded deployment and keep the home

This replaces the root, hash tree, boot files and account, so it also covers a forgotten password and a damaged `/var`. The old and new disks must have the same size. Otherwise install normally and copy the saved files back.

```sh
# Licensed under GPL-3.0-or-later
cp --sparse=always "$LOGIN/installed.raw" "$FRESH"
SIZE=$(stat -c %s "$OLD")
if [ "$(stat -c %s "$FRESH")" = "$SIZE" ]; then
  dd if="$OLD" of="$FRESH" bs=1M skip=17665 seek=17665 \
    count=$((SIZE / 1048576 - 17666)) conv=notrunc
else
  echo "The sizes differ. Nothing was copied."
fi
python3 -I -B tools/check_deployment.py "$LOGIN" --skip-digest --installed "$FRESH"
e2fsck -fn "$FRESH?offset=18523095040"
```

The new disk has no account, so its first boot asks for a new password and then shows the old projects and preferences. A guest did this on 24 December 2026, in the `restored` case of the [recovery runner](../handoffs/I02-recovery-runner.md#first-guest-run). Never attach the old and new disks to the same virtual machine, because they share partition IDs. The [recovery matrix](recovery-matrix.md) explains why.

### What was tried

On 24 December 2026, on private copies of the first installation from `out/d03/run-zua_0rs2`, which held one project and saved preferences:

| Damage on the copy | Result |
| --- | --- |
| One changed byte in the root, in two runs | Step 1 reported 1 damaged block of 2097152 and named the right one both times. Steps 2 and 3 gave identical files, and the new disk matched the recorded deployment. The second run used the commands exactly as written above. |
| First 8 KiB of `home` erased | Step 1 reported that `home` holds no file system. After the repair from the backup superblock, `e2fsck -fn` passed and the files were identical. |

Not tried: booting the result, damage to file contents, a disk of another size, and any physical disk. ext4 does not check file contents, so a damaged project file is not reported.

## Limits

- The deployment check proves that a disk holds what its build record says. It does not verify the boot file's signature, only that it carries the recorded test certificate. The builder runs `sbverify`, and firmware enforcement is still untested.
- Test disks use a disposable certificate. A real preview needs the release signing policy first.
- There is no second deployment on the disk to fall back to. Slot B stays empty until updates exist.

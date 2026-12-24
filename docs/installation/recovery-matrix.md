<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Installed preview recovery matrix

**24 December 2026** · Prepared by Opus for I02 "Validate installed preview" from `62e2243`. It maps each credible failure of the D01 disk, the D02 installer and D03 login and state to the evidence that exists now, what happens to data, the gaps and a check that can be repeated on disposable media. It qualifies nothing. I02 stays open until D02, D03 and H01 pass and its own recovery tests run. Every check here uses temporary files or disposable virtual disks. None touches a physical disk, a real account or host boot settings.

## Layout

| Partition | MiB | Mounted | Holds | Written by |
| --- | ---: | --- | --- | --- |
| `esp` | 512 | — | Signed systemd-boot and the slot A UKI. `timeout 0`, `editor no`. After the first boot also two secret seed files. | D01 build. The boot loader or its stub adds the seed files at the first boot. |
| `system-a` | 8192 | `/` read-only through `/dev/mapper/root` | The verified root | D01 build |
| `verity-a` | 128 | — | The dm-verity hash tree. The UKI holds the root hash. | D01 build |
| `system-b`, `verity-b` | 8192, 128 | — | Empty. No update writes them yet. | Nothing |
| `state` | 512 | `/var`, `nosuid,nodev` | `/var/lib/softwareos/account` with the password hash and machine ID, login records. No journal, see [gap 9](#gaps-for-review). | First boot |
| `home` | the rest | `/home`, `nosuid,nodev` | `~/.config/softwareos` preferences and projects | The session account |
| tmpfs | 256 | `/tmp` | Ephemeral files | Applications |

The minimum disk is 18178 MiB ([`build/disk.py`](../../build/disk.py)). `/var` and `/home` are found by partition UUID. D02 copies the whole image, so every installation from one image has the same partition UUIDs. The kernel command line sets `panic-on-corruption` and `panic=15`. It masks emergency and rescue mode only until the switch to the installed root. After that both show the same [restart prompt](../../profiles/live/airootfs/usr/lib/softwareos/recovery) as the live system and no shell. The command line names no console, so the prompt, failed services and a kernel panic appear on the screen. Login starts only after the identity service succeeds.

## Reading the matrix

- **Evidence** names the test or guest run that shows the behaviour now. Guest logs are private paths in the primary checkout. Tests in [`test_recovery_gaps.py`](../../tests/build/test_recovery_gaps.py) are new with this document.
- **Data** says what happens to projects and preferences on `/home`, the account on `/var` and the root.
- **Gap** is what no test or procedure covers. "None" means the behaviour is tested and needs no further step.
- **Check** is a repeatable step that needs only temporary files or disposable virtual disks. "Unit" runs in `make check`. "Guest" needs the shared guest slot and the worker setup in [DEVELOPMENT.md](../../DEVELOPMENT.md). "Proposed" does not exist yet.

## Building the disk (D01)

| Failure | Behaviour and evidence | Data | Gap | Check |
| --- | --- | --- | --- | --- |
| ISO digest or package inventory differs | Refused before extraction. [`test_disk.py`](../../tests/build/test_disk.py) `test_untrusted_iso_stops_before_extraction`, `build/image.py` `inventory()` | Nothing written outside a new private build folder | None | Unit |
| Disk below 18178 MiB | Refused before allocation. `test_bounds_before_allocation`, `out/d01/undersized.log` | Nothing allocated | None | Unit. Guest: `make image DISK_MIB=18177` |
| Build interrupted | The next build uses a new private folder. `allocate()` never opens an existing file or link. [D01 progress](../../PROGRESS.md#d01--installed-disk), `test_never_overwrite_an_existing_image_or_follow_a_link` | Earlier disks untouched | Abandoned build folders stay until removed by hand | Unit |

## Installing (D02)

| Failure | Behaviour and evidence | Data | Gap | Check |
| --- | --- | --- | --- | --- |
| Wrong target, mounted, swap or in use | Refused before confirmation. [`test_installer.py`](../../tests/vm/test_installer.py) `IdentityTests`, KVM run in [D02 progress](../../PROGRESS.md#d02--installer-preview) | Target unchanged | None | Unit. Guest: `make vm-installer` |
| Answer is not the exact phrase | Cancelled before the target is opened for writing | Target unchanged | None | Unit and guest |
| Target replaced after preview | Refused by serial, disk sequence and size, again under the exclusive open | Neither disk written | None | Unit and guest |
| Power cut during the body copy | Both GPT regions stay blank, so the disk has no partition table. Retrying with the same image completes an exact copy. Retrying with another image is refused with `readback` before any header is written. Guest `interrupt` case, `test_interrupted_copy_never_reaches_the_gpts`, `test_retry_with_the_same_image_completes_an_exact_copy`, `test_retry_with_another_image_is_refused_before_any_header` | Target incomplete and unbootable. Source unchanged. | The instructions say to discard incomplete disks. No guest retries one. | Unit. Guest: discard and rerun with fresh media |
| Power cut between the two header writes | The backup header is written and the primary is not. A retry is refused with `existing-data`. `test_retry_after_a_partial_header_write_is_refused` | Body complete, primary header blank | No guest interrupts the header phase. A tool that restores GPTs from the backup could make such a disk look complete. | Unit. Proposed guest: stop after the backup header, check `sfdisk` and discard |
| Short write, failed read-back or short source | Refused. `test_short_write_or_failed_readback_stops_installation`, `test_short_source_stops_installation` | Headers withheld | None | Unit |
| Install over an existing installation | Refused with `existing-data`. `test_nonblank_edges_never_overwritten` | Old installation untouched | Reinstalling always needs a blank disk. There is no in-place repair. | Unit |

## Booting (D01)

| Failure | Behaviour and evidence | Data | Gap | Check |
| --- | --- | --- | --- | --- |
| A root block changes | dm-verity reports the block and the kernel panics before switch-root. [`installed_boot.py`](../../tests/vm/installed_boot.py), [`test_installed_boot.py`](../../tests/vm/test_installed_boot.py), `out/d01/run-5ewvmgws/` | `/var` and `/home` are not mounted, so they are untouched | A physical PC shows the reason for 15 seconds, restarts and fails again, until someone switches it off. Slot B is empty, emergency and rescue are masked and nothing exports `/home`. | Guest: `make vm-image` damages a private copy |
| The hash partition or UKI is damaged | dm-verity rejects the changed hash block, or the top of the tree after a change to the root hash in the UKI. The kernel panics before switch-root. [`recovery.py`](../../tests/vm/recovery.py) cases `hash-tree` and `boot-file` | As above. The superblocks of both were unchanged. | Firmware signature enforcement is unqualified, as D01 records. | Guest: `recovery.py hash-tree boot-file` |
| Update fails | No update exists. Slot B is never written. | — | No A/B update or rollback. See the pending [application update proposal](../proposals/application-updates.md). | None yet |
| Two disks from one image attached together | Both carry the same partition UUIDs, so `/var` and `/home` could come from either disk. The identity service sees the shared UUIDs and refuses the login, and the screen asks to remove one disk. `test_a_second_disk_from_the_same_image_is_refused`, [`recovery.py`](../../tests/vm/recovery.py) case `two-disks` | Both file systems have been mounted by then, but nobody can use them | A disk that appears after the check is not seen. An old disk cannot be read on another SoftwareOS PC. | Unit. Guest: `recovery.py two-disks` |

## Account and identity on `/var` (D03)

| Failure | Behaviour and evidence | Data | Gap | Check |
| --- | --- | --- | --- | --- |
| Power cut during first-boot enrollment | The account appears only when a complete staging folder is renamed into place. The next boot asks for a password again. `test_crash_before_commit_enrolls_again_on_next_boot` | No account yet. `/home` untouched. | None. The next setup removes an abandoned staging folder and the password hash in it. | Unit |
| Preconditions fail | Not root, no `softwareos.login`, `/var` not mounted, no console, or an empty, zero, malformed or uppercase machine ID: refused before prompting, writing or mounting. `test_refuses_before_prompting_writing_or_mounting` | Nothing written | The screen names the reason, `test_screen_says_why_there_is_no_login`. A PC whose firmware has no usable UUID cannot be set up at all. | Unit |
| Machine ID changes, such as a new VM UUID | Refused. The screen says "This disk was set up on another computer." `test_reboot_requires_same_machine_and_does_not_reenroll` and [`recovery.py`](../../tests/vm/recovery.py) case `identity`, where neither the screen nor the serial port offers a login | Account and home kept. The original UUID and password work again. | A disk moved to another PC needs the [recovery steps](deployment-record.md#recovery-steps) | Unit. Guest: `recovery.py identity` |
| Account state damaged | A missing machine ID file fails without re-enrolling or mounting. `test_damaged_account_state_is_never_reenrolled_or_mounted`. A missing `shadow` is caught only because the bind mount fails. | Account kept as it is. `/home` untouched. | No repair procedure | Unit. Proposed guest below |
| Password forgotten | No reset. Root is locked, the boot entry cannot be edited and rescue mode opens no shell. | Home intact but unreachable from the installed system | No recovery path | Proposed guest below |
| `/var` full, read-only or its file system damaged | At first boot the identity service fails closed. Nothing is mounted, no password hash is left behind and the next boot after repair enrolls. Getty requires the service, so there is no login meanwhile. A new disk has no `/var/lib/softwareos`, so a read-only `/var`, or one without room for that folder, fails before the password prompt. Any later failure comes after the prompt. `test_full_or_read_only_var_fails_closed_and_enrolls_after_repair`. Once enrolled, the service writes nothing to `/var`. `test_enrolled_account_needs_no_write_to_var` | Kept | The screen names the reason. A `/var` that cannot be mounted is untested. | Unit. Proposed guest: fill a copy's `state` partition before first boot |

## Preferences and projects on `/home` (D03)

| Failure | Behaviour and evidence | Data | Gap | Check |
| --- | --- | --- | --- | --- |
| Home full | `ensure` and `set` return 4, the session continues and writes recover after space is freed. [`test_user_state.py`](../../tests/build/test_user_state.py), [`state_probe.py`](../../tests/vm/state_probe.py), [D03 progress](../../PROGRESS.md#d03--installed-login-and-persistence) | Saved preferences and projects unchanged | None for preferences. Applications' own files are not covered here. | Unit. Guest: `make vm-state` |
| Home read-only | Return 3, then recover after remounting read-write. Same evidence. | Unchanged | None for preferences | Unit and guest |
| Power cut or kill during a preference save | The old or the new document, never a mixture. 70 crash states in `test_user_state.py`. | At most one damaged copy kept | ext4 ordering on a real power cut is not exercised | Unit |
| Damaged preferences | Kept under a damaged name and replaced by the previous copy or empty preferences. The login notice says so. `test_user_state.py`, `test_untrusted_settings_cannot_supply_commands_or_terminal_content` | Damaged bytes kept | Damaged copies accumulate | Unit |
| Newer schema after a rollback | Never modified. Shown read-only when `readable_by` allows. | Unchanged | Migrations use synthetic steps only | Unit |
| Unsafe or unusable preference folder | `ensure` returns `unsafe`. If the store cannot open the folder at all, login still starts the selector with defaults and a fixed notice. `test_lock_or_document_writable_by_others_is_refused`, `test_store_errors_start_the_selector_with_defaults` | Unchanged | None | Unit |
| Projects across reboot | Preserved on both D03 installations. `state_probe.py` | Preserved | No backup or export exists | Guest: `make vm-state` |
| `/var` or `/home` cannot be mounted | Both are required mounts. With an unreadable `/home`, the screen names it and shows the restart prompt of emergency mode. [`recovery.py`](../../tests/vm/recovery.py) case `damaged-home` | Kept, but unreachable from the installed system. `e2fsck` brought every file back from the backup superblock. | `/var` is not tested. The check at startup cannot repair a lost superblock, and nothing on the disk can. | Guest: `recovery.py damaged-home` |
| ext4 records errors on `/var` or `/home` | The next start runs `e2fsck -p` on both before mounting them. It repaired wrong link counts in [`recovery.py`](../../tests/vm/recovery.py) case `disk-errors`. Until then a new error makes the file system read-only. | Kept in that case | It repairs only what ext4 has recorded, and without questions. If it cannot, the start ends at the restart prompt and the disk needs an offline repair. | Guest: `recovery.py disk-errors` |

## Repeatable checks

Unit checks need no device or privilege:

```sh
# Licensed under GPL-3.0-or-later
python3 -B -m unittest tests.build.test_recovery_gaps tests.build.test_installed_login tests.build.test_user_state tests.build.test_disk
python3 -B -m unittest discover -s tests/vm -p 'test_install*.py'
```

Guest checks reserve the guest slot on the coordination board and use the worker setup in [DEVELOPMENT.md](../../DEVELOPMENT.md). Each run creates fresh sparse disks under a private `out/` folder and never writes the source:

```sh
# Licensed under GPL-3.0-or-later
make vm-image DISK="$DISK" DISK_SHA256="$DISK_SHA256" ACCEL=kvm
make vm-installer DISK="$DISK" DISK_SHA256="$DISK_SHA256" ACCEL=kvm
make vm-state DISK="$LOGIN_DISK" DISK_SHA256="$LOGIN_DISK_SHA256" ACCEL=kvm
```

### Proposed guest checks for I02

[`recovery.py`](../../tests/vm/recovery.py) runs checks 1, 5 and 6 and part of check 4 on private copies. They passed in guests on 24 December 2026, first on a disk without the [fixes](../handoffs/I02-installed-fixes.md) and then with them. The other checks have no runner. They can follow the same pattern or that of the D03 maintenance guest.

1. **Forgotten password** — Put the home of an enrolled installation on a fresh copy of the recorded disk. Boot alone and expect the first-boot prompt, a new password and the old project and preferences under `/home/live`. This would document the only account recovery the current code allows. Runner case `restored`.
2. **Interrupted header write** — Stop the installer after the backup header. Expect `sfdisk` to report the state, a retry to fail with `existing-data` and the runner to discard the disk.
3. **Retry after a body interruption** — Retry on the same target with the same image and expect the full-disk digest to match. With another image expect `readback`.
4. **Full or damaged `/var` or `/home` at boot** — Fill or damage the partition on a copy, or mark it as having errors, boot alone and record what the screen shows. The installed journal is in memory only, so nothing of it can be read after power-off. Runner cases `damaged-home` and `disk-errors`. A full partition and a damaged `/var` are still open.
5. **Damaged hash tree or UKI** — Change one block of `verity-a` or one byte of the UKI on a copy and require a refusal before switch-root. Runner cases `hash-tree` and `boot-file`.
6. **Changed VM UUID** — Boot an enrolled copy with another `-uuid` and expect the identity refusal and an intact home. Runner case `identity`.

## Gaps for review

In order of risk to user data:

1. **No home recovery after a root failure.** A changed root block stops every boot, reinstalling needs a blank disk and nothing exports `/home`. Attaching the disk to another system hits the shared partition UUIDs in item 3. For virtual disks, the [recovery steps](deployment-record.md#recovery-steps) read the raw file instead and were tried on private copies. Physical disks have no procedure.
2. **No account recovery.** A forgotten password leaves the home unreachable from the installed system. [Step 3 of the recovery steps](deployment-record.md#3-return-to-the-recorded-deployment-and-keep-the-home) moves the home to a fresh copy of the recorded disk, which then asks for a new password. This passed in a guest, but it needs the powered-off disk and another computer.
3. **Closed: shared partition UUIDs.** Two disks from one image in one PC could mix `/var` and `/home`. The login is now refused until one is removed.
4. **Closed: no file system check at boot.** Both partitions have check order 2 in `/etc/fstab`, so systemd runs `e2fsck` before each mount. It returns at once on a clean file system.
5. **Boot loop on physical hardware.** The reason now stays on the screen for 15 seconds, but the PC still restarts until someone switches it off, and no log survives.
6. **No rollback slot.** Slot B is empty until an update design is accepted.
7. **Partial header installs.** The runner discards them, but a disk with only the backup header is complete apart from the primary header.
8. **Leftovers.** Damaged preference copies and build folders accumulate.
9. **No log after a restart.** Errors now appear on the screen, but nothing keeps them. The installed root has the live system's [`Storage=volatile`](../../profiles/live/airootfs/etc/systemd/journald.conf.d/softwareos.conf). Whether an installed system keeps a small journal is a privacy decision for the maintainer.

Each gap is for Codex or the maintainer to accept, fix or schedule. This document changes no product file.

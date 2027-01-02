<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# I02 fixes for installed systems

**24 December 2026** · Opus on `i02/installed-fixes`, in the worktree `/home/alice/softwareos-opus-i02-fixes`. The branch starts from `h01/live-ready` with `i02/performance-runner` merged in, so that one pull request can cover all three. The maintainer asked Opus to manage the whole project while Codex rests. **No second reviewer has looked at this work.** I02 stays open, because H01 has not passed.

The [settings](I02-settings.md) and [recovery](I02-recovery.md) handoffs listed problems of an installed system and left them to Codex. This branch fixes most of them.

## What changed

| Problem | Before | Now | Shown by |
| --- | --- | --- | --- |
| The only login could end | Six quick exits stopped tty1 until a restart | The prompt returns two seconds after every exit, without a limit | Guest case `left-login` |
| First-boot setup could end | Ctrl+C or Ctrl+D at the password question ended the setup, and login needs it | Ctrl+C does nothing. Ctrl+D is an empty answer, so the question comes again. | Guest case `restored` |
| Failures were invisible | Messages went to a serial port that most PCs do not have. The screen kept the firmware's picture. | The screen shows failed services, the restart prompt, a kernel panic and why the account could not be opened | Guest cases `identity`, `damaged-home`, `hash-tree` and `boot-file` |
| Disk errors were never checked | `/var` and `/home` were mounted without a check, even after ext4 had recorded errors | `e2fsck` checks both before each mount and repairs recorded errors. A new error makes the file system read-only. | Guest case `disk-errors` |
| Many disks could not start | The kernel has the virtio and SATA drivers built in, and the boot file added none | The boot file has every driver of mkinitcpio's `block` hook, for example NVMe, USB and eMMC. It grew from 32 to 48 MB. | Guest case `disk-types` with NVMe, SATA and USB |
| The restart prompt was wrong | "Unsaved work in this live session is lost on restart. No disk was changed." | "Unsaved work is lost on restart." on both systems | Guest case `damaged-home` |
| Two disks from one image could mix | Both have the same partition IDs, so `/var` could come from one and `/home` from the other | The login is refused, and the screen asks to remove one disk | Guest case `two-disks` |
| An interrupted setup left a password hash | Each one stayed in `/var` | The next setup removes it | Unit test |

The Ctrl+C problem was not in the earlier handoffs. It was found while fixing the first one.

Changed paths: `build/installed.py`, `profiles/installed/mkinitcpio.conf`, `profiles/installed/state/identity.py`, the live [restart prompt](../../profiles/live/system/usr/lib/softwareos/recovery), the runners `boot.py`, `state.py` and `recovery.py` with their tests, four build tests, two Makefile targets and the documents that described the old behaviour.

## Choices to review

1. **No console on the command line.** The kernel's default console is the screen. The guest runners still need a log, so they add `console=ttyS0,115200n8` for one boot through the virtual firmware. systemd's UEFI stub accepts that only while Secure Boot is off. A test with Secure Boot on will need another way.
2. **`quiet` with `systemd.show_status=error`.** A good start keeps the firmware's picture until the login prompt. Every failed service is named. On a slow PC nothing else shows progress.
3. **15 seconds before the restart.** After a panic the reason can be read or photographed. `drm.panic_screen=user` shows plain text. The kernel's default here is a QR code that leads to an Arch Linux website.
4. **Repairs without questions.** `e2fsck -p` repairs only what is safe to repair alone. If more is needed, the start ends at the restart prompt, and the disk needs an [offline repair](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/docs/installation/deployment-record.md#recovery-steps). Mounting a damaged home anyway would risk more files.
5. **What the refusal says.** The screen gives a fixed reason or the system's own error text, such as "No space left on device". It never shows a path, a command or its arguments. The full error stays in the journal.
6. **A second SoftwareOS disk blocks the login.** Someone who connects an old disk to rescue files sees the refusal too, although nothing is damaged. The alternative is new partition IDs for every installation. The read-only system and its boot file contain those IDs, so that change belongs to the real installer.

## Evidence

**Before the fixes** — The saved D03 disk `out/d03/build-pjdwm69k` was started with all writes kept in a temporary file. After 30 presses of Ctrl+D its screen stayed empty and offered no login. As a SATA disk it reached the first-boot question after 10 seconds. As an NVMe disk it did not: the start waited for a disk that it could not see. The [first run](I02-recovery-runner.md#first-guest-run) of the recovery runner had already shown the firmware's picture in place of every message.

**In guests, on a trial disk** — The disk `out/d03/build-pdh2g85u`, SHA-256 `d905cf4a21673efd5be1565852de5661fe175d89fbe345623d3d966878b037ec`, was built from this branch before its last changes and from the earlier H01 image `5600b8e7…`. The log of each run is in `out/i02-fixes/`.

| Run | Cases that passed | Remarks |
| --- | --- | --- |
| `recovery-eqs381q6` | `identity`, `damaged-home` | The restart prompt still had its old text, because that comes from the image |
| `recovery-rqos2iic` | `hash-tree`, `boot-file` | It stopped at `left-login`. The case counted prompts, but Linux clears the screen at every exit. |
| `recovery-q2ukarzi` | `left-login` with a corrected check, `disk-errors`, `disk-types`, `restored` | Two seconds after each exit the prompt was back. The disk started as an NVMe, SATA and USB disk. |

**In guests, on the final disks** — The image, a login disk and a storage-check disk were built from `049f653`. Every step passed on 24 December, one guest at a time. The logs are in `out/i02-fixes/final/`, and the values are in the [I02 sheet](../../PROGRESS.md#i02--fixes-for-installed-systems--opus).

| Step | Result |
| --- | --- |
| Image | Checksums, inspection, `make vm-hardware` and `make smoke` with 20 switches |
| `make vm-recovery` | All nine cases, `two-disks` for the first time. The screen says "Another SoftwareOS disk is connected. Switch off and remove it." |
| `make vm-state` | Login, settings and recovery on two installations |
| `make vm-performance` | 20 switches in 652 seconds, files unchanged. See the [numbers](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/docs/installation/performance-run.md#newest-pair). |
| `make vm-image`, `make vm-installer` | The clean start, the refused damaged root, the installer's refusals, its interruption and its verified copy |
| Inventory, size and deployment checks | `MATCH`, `OK` and `CONSISTENT` for both disks |

**The startup check, on small files** — With a wrong link count and ext4's error mark, `e2fsck -p` repaired the count and kept the file. Without the mark it called the same partition clean, so it finds only what ext4 has recorded. A partition without its superblock was not repaired. A computer clock that had fallen five years behind did not stop the check.

**Tests** — `make check-plan`, `make lint`, `make test` and `make build` passed 775 Python tests, with 1 opt-in skip, and 54 Rust tests. `python3 -B tests/build/independent.py` passed 52 Rust tests, and REUSE lint found 285 of 285 files compliant. Logs are in the worktree's private `out/i02-fixes/`.

**Planted faults** — All 79 faults planted in scratch copies of the builder, the profiles and the runners were caught, 5 of them after stricter tests.

## What the runs do not show

- **Real hardware.** QEMU emulated the NVMe, SATA and USB disks. For eMMC, Intel VMD and RAID controllers only the drivers are there. While it built the boot file, `mkinitcpio` named 13 server storage and USB cards that may also need firmware files.
- **Errors that ext4 has not noticed.** The check at startup trusts ext4's own mark. A full check of every start would take minutes on a large disk.
- **A late second disk.** The refusal looks once, before the login prompt. A disk that is plugged in later is not seen.
- **Secure Boot.** Every guest ran without it.
- **Logs.** The messages are on the screen now, but the journal is still lost at power-off. Keeping a small log on the disk is a privacy choice for the maintainer.

## State and review

**Ready for review** on `i02/installed-fixes`. The maintainer allowed its push on 24 December. I02 stays open, because H01 has not passed on a PC.

| Reviewer | Revision | Verdict |
| --- | --- | --- |
| — | — | Pending |

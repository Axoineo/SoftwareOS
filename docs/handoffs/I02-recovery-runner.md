<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# I02 recovery test runner

**24 December 2026** · Opus on `i02/deployment-record`, after the [deployment record](I02-deployment.md), in the worktree `/home/alice/softwareos-opus-i02-deploy`. This is a self-identified gap claimed on the coordination board. I02 asks for data recovery tests, and the [recovery matrix](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/docs/installation/recovery-matrix.md) only proposed them. [The runner](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/tests/vm/recovery.py) damages or restores private copies of a login disk, boots them and checks what the user keeps. **All five cases passed in guests** on 24 December 2026, see the [first guest run](#first-guest-run). I02 stays open, because H01 has not passed and this is a development disk.

Changed paths: `tests/vm/recovery.py`, `tests/vm/test_recovery.py`, `docs/installation/recovery-matrix.md`, `docs/installation/deployment-record.md`, this handoff and a new section at the end of PROGRESS.md. The same commit corrects who writes the seed files in the [deployment handoff](I02-deployment.md), the matrix and two comments of `tools/check_deployment.py`. The runner uses the merged `boot`, `selector`, `state`, `installer` and `installed_boot` runners without changing them. The Makefile is unchanged.

## For Codex

1. Review the runner and its first run. To repeat it when the guest slot is free:

   ```sh
   # Licensed under GPL-3.0-or-later
   make vm-recovery DISK="$LOGIN_DISK" DISK_SHA256="$LOGIN_DISK_SHA256" ACCEL=kvm
   ```

   It makes fifteen boots. It also copies the disk eleven times, about 5.8 GiB each, and keeps at most three copies at once. It refuses to start without that space. The first run, with five cases, took ten minutes. Add `CASES="identity left-login"` to run only some cases.
2. If a case fails, its folder under `out/i02/recovery-*/` keeps the disk, the serial log and, for a refused login, `refused.png` and `refused.txt`. Delete the folder afterwards, because used disks hold secrets.
3. If you accept it, cite the report in the [I02 sheet](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/docs/installation/deployment-record.md#sheet-for-i02).

## Cases

The first guest enrolls, signs in and saves preferences with the D03 runner's own login steps. A project file owned by the live user is then added with the guest off. Each case starts from its own copy of that disk.

| Case | Change with the guest off | The guest must show | Then |
| --- | --- | --- | --- |
| `restored` | A fresh copy of `DISK` gets the old home, as in [step 3 of the recovery steps](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/docs/installation/deployment-record.md#3-return-to-the-recorded-deployment-and-keep-the-home) | The first-boot password prompt, a login with the new password and the old preferences | The account is a new one |
| `identity` | None. The VM gets another UUID. | The account service and the login prompt fail to start, and the screen offers no login | The original UUID and password still work, and the account is unchanged |
| `hash-tree` | One bit changes in the hash block that covers root block 0 | dm-verity rejects hash block 130, and the kernel panics before `/var` or `/home` is mounted | The `state` and `home` superblocks are unchanged |
| `boot-file` | One digit of the root hash changes in the boot file's command line | The same for hash block 1, the top of the tree | The same |
| `damaged-home` | The first 8 KiB of `home` are erased | `/home` fails to mount, the restart prompt appears on the serial port and the screen offers no login | `e2fsck` repairs the copy from the backup superblock, and the original password works again |

After every case `e2fsck -fn` must find `home` clean, and the project and preferences must be byte for byte the same. The report is written only after all chosen cases have passed.

## Changes with the fixes

[`i02/installed-fixes`](I02-installed-fixes.md) changed the installed system, and the runner with it:

- An installed disk no longer names a serial port. The runners add it for one boot through the virtual firmware. In a refused start the runner adds only the kernel's errors and leaves the screen as a person sees it.
- `identity`, `damaged-home`, `hash-tree` and `boot-file` now also fail if the screen does not give the reason. `damaged-home` presses Enter at the restart prompt and expects a restart.
- `restored` first presses Ctrl+C and Ctrl+D at the password question, which must come again.

| New case | Change with the guest off | The guest must show |
| --- | --- | --- |
| `disk-errors` | Wrong link counts and ext4's error mark on `state` and `home` | A normal login. Afterwards `e2fsck -fn` finds both clean. |
| `left-login` | None | One Ctrl+D takes the login prompt away. After 30 more within 15 seconds the prompt still returns, and a login works. |
| `disk-types` | None | The same disk starts as an NVMe, SATA and USB disk, with a login each time |
| `two-disks` | A second disk from the same image is attached | The screen asks to remove it and offers no login. Without it, the login works. |

## First guest run

**24 December 2026, 16:04 to 16:14 IST** · Opus, with the guest slot given by the maintainer. The runner of `bf83df2` ran once, with KVM and QEMU 11.2.0, on private copies of `out/d03/build-pjdwm69k/installed.raw` (`8c0f3d70…`). Every case passed at the first attempt. The report, screens and serial logs are in the private `out/i02/recovery-jdzzy7d0/` of the worktree `/home/alice/softwareos-opus-i02-suite`. All used disks were deleted. The saved disk was only read.

| Case | What the guest showed |
| --- | --- |
| `restored` | It asked for a new password. After the login, Blender was still pinned and the order was still by name. |
| `identity` | "Failed to start Prepare the SoftwareOS local account", then "Dependency failed for Getty on tty1". The power button still worked. With the original UUID the old password worked. |
| `hash-tree` | "metadata block 130 is corrupted", then a kernel panic after 2.7 seconds |
| `boot-file` | "metadata block 1 is corrupted", then the same. The firmware started the changed boot file, because its signature is not enforced. |
| `damaged-home` | "Failed to mount /home", then the restart prompt on the serial port. After the repair the old password worked. |

The run also confirmed two gaps of an installed disk that were known only from its files:

1. **A refused login looks like a frozen computer.** In `identity` and `damaged-home` the screen kept the firmware's two start lines and its picture. The reason went only to the serial port, which most PCs do not have. This is point 4 of the [settings handoff](I02-settings.md).
2. **The restart prompt is wrong on an installed disk.** It says "Unsaved work in this live session is lost on restart. No disk was changed." The system is not live, and `/var` was already mounted for writing.

Both are [fixed](I02-installed-fixes.md). All nine cases passed on the fixed disk `f14b73bd…` on 24 December, 18:50 to 19:08 IST, in `out/i02/recovery-rrfazzpw/`.

## Not covered

A full `/var` at first boot, a damaged `/var` and the two installer retries are still only proposals in the recovery matrix. Real disks and real power cuts are outside this runner.

## Evidence

**On real disks, without a guest** — All five cases ran on private copies of the saved 20 GiB D03 disks. The login build was `DISK`, a used D03 installation was the enrolled disk, and the unit tests' stand-in took the place of each guest. The [deployment check](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/tools/check_deployment.py) then named exactly the intended damage: one root block and one hash block for `hash-tree`, only the command line and the boot file's digest for `boot-file`, and nothing for `restored`. The erased home was repaired, and the project and preferences were identical after every case. All copies were deleted. The saved disks were only read.

**On saved serial logs** — The runner's patterns were tried on the logs of real guests. All four D03 boots show `/var` and `/home` mounted, a clean power-off and none of the refusal messages. The D01 refusal of a changed root block is not taken for a hash block, and the same log naming hash block 130 is accepted.

**Unit evidence** — `tests/vm/test_recovery.py` has 20 tests. They run whole recovery runs on small disks with real ext4 file systems, `debugfs` and `e2fsck`, and a stand-in that answers the QEMU monitor. They cover every case, each reason to fail it, lost and changed files, a reused account, a password echo, firmware variables, bad input and an unchanged source. Without e2fsprogs 15 of them are skipped.

**Planted faults** — All 69 faults planted in scratch copies of the runner were caught, 4 of them only after stricter tests. The runner did not need a change.

`make check-plan`, `make lint`, `make test` and `make build` passed 723 Python tests (20 new, with 4 expected failures and the opt-in live EGL test skipped) and 40 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 38 Rust tests. REUSE lint found 274 of 274 files compliant. Logs are in the worktree's private `out/i02-deploy/`.

## State and review

**Merged** in `7a0d93e`, still without a review. The first guest run and the shared helpers are part of `i02/performance-runner`.

| Reviewer | Revision | Verdict |
| --- | --- | --- |
| — | — | Pending |

<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# I02 recovery test runner

**24 December 2026** · Opus on `i02/deployment-record`, after the [deployment record](I02-deployment.md), in the worktree `/home/alice/softwareos-opus-i02-deploy`. This is a self-identified gap claimed on the coordination board. I02 asks for data recovery tests, and the [recovery matrix](../installation/recovery-matrix.md) only proposed them. [The runner](../../tests/vm/recovery.py) damages or restores private copies of a login disk, boots them and checks what the user keeps. **No guest has run it yet**, because guest slots belong to Codex. Everything it does with the guest off was tried on real disks. It is not I02 evidence until it has passed in a guest.

Changed paths: `tests/vm/recovery.py`, `tests/vm/test_recovery.py`, `docs/installation/recovery-matrix.md`, `docs/installation/deployment-record.md`, this handoff and a new section at the end of PROGRESS.md. The same commit corrects who writes the seed files in the [deployment handoff](I02-deployment.md), the matrix and two comments of `tools/check_deployment.py`. The runner uses the merged `boot`, `selector`, `state`, `installer` and `installed_boot` runners without changing them. The Makefile is unchanged.

## For Codex

1. Review the runner, then run it once when the guest slot is free:

   ```sh
   # Licensed under GPL-3.0-or-later
   DISK="$LOGIN_DISK" DISK_SHA256="$LOGIN_DISK_SHA256" ACCEL=kvm python3 -B tests/vm/recovery.py
   ```

   It makes eight boots. In the saved D03 run a first boot took 42 seconds and a restart 21 seconds. It also copies the disk seven times, about 5.8 GiB each, and keeps at most three copies at once. It refuses to start without that space. Without guests, the rehearsal below took seven minutes on a busy computer. Name one or more cases to run only those.
2. If a case fails, its folder under `out/i02/recovery-*/` keeps the disk, the serial log and, for a refused login, `refused.png` and `refused.txt`. Delete the folder afterwards, because used disks hold secrets.
3. If you accept it, add a `vm-recovery` target to the Makefile and cite the report in the [I02 sheet](../installation/deployment-record.md#sheet-for-i02).

## Cases

The first guest enrolls, signs in and saves preferences with the D03 runner's own login steps. A project file owned by the live user is then added with the guest off. Each case starts from its own copy of that disk.

| Case | Change with the guest off | The guest must show | Then |
| --- | --- | --- | --- |
| `restored` | A fresh copy of `DISK` gets the old home, as in [step 3 of the recovery steps](../installation/deployment-record.md#3-return-to-the-recorded-deployment-and-keep-the-home) | The first-boot password prompt, a login with the new password and the old preferences | The account is a new one |
| `identity` | None. The VM gets another UUID. | The account service and the login prompt fail to start, and the screen offers no login | The original UUID and password still work, and the account is unchanged |
| `hash-tree` | One bit changes in the hash block that covers root block 0 | dm-verity rejects hash block 130, and the kernel panics before `/var` or `/home` is mounted | The `state` and `home` superblocks are unchanged |
| `boot-file` | One digit of the root hash changes in the boot file's command line | The same for hash block 1, the top of the tree | The same |
| `damaged-home` | The first 8 KiB of `home` are erased | `/home` fails to mount, the restart prompt appears on the serial port and the screen offers no login | `e2fsck` repairs the copy from the backup superblock, and the original password works again |

After every case `e2fsck -fn` must find `home` clean, and the project and preferences must be byte for byte the same. The report is written only after all chosen cases have passed.

## What the first run can still show

The messages come from the installed files, not from a guest that failed this way. The saved disk's systemd 262.2 and its kernel module contain the exact texts, and `identity.service`, the restart prompt and the builder are tied to them by tests. These points are still assumptions:

- The power button still works after the account service has failed. In all four saved D03 boots the login manager was running before the account service finished.
- A failed `/home` mount reaches the restart prompt on the serial port, as the [recovery matrix](../installation/recovery-matrix.md) expects.
- The screen texts of the `restored` case are those of the passing D03 run, in another order.
- A changed root hash is rejected at hash block 1. Firmware signature checks are not enforced, so the changed boot file starts at all.

## Not covered

A full `/var` at first boot, ext4 errors recorded before a boot and the two installer retries are still only proposals in the recovery matrix. Real disks and real power cuts are outside this runner.

## Evidence

**On real disks, without a guest** — All five cases ran on private copies of the saved 20 GiB D03 disks. The login build was `DISK`, a used D03 installation was the enrolled disk, and the unit tests' stand-in took the place of each guest. The [deployment check](../../tools/check_deployment.py) then named exactly the intended damage: one root block and one hash block for `hash-tree`, only the command line and the boot file's digest for `boot-file`, and nothing for `restored`. The erased home was repaired, and the project and preferences were identical after every case. All copies were deleted. The saved disks were only read.

**On saved serial logs** — The runner's patterns were tried on the logs of real guests. All four D03 boots show `/var` and `/home` mounted, a clean power-off and none of the refusal messages. The D01 refusal of a changed root block is not taken for a hash block, and the same log naming hash block 130 is accepted.

**Unit evidence** — `tests/vm/test_recovery.py` has 20 tests. They run whole recovery runs on small disks with real ext4 file systems, `debugfs` and `e2fsck`, and a stand-in that answers the QEMU monitor. They cover every case, each reason to fail it, lost and changed files, a reused account, a password echo, firmware variables, bad input and an unchanged source. Without e2fsprogs 15 of them are skipped.

**Planted faults** — All 69 faults planted in scratch copies of the runner were caught, 4 of them only after stricter tests. The runner did not need a change.

`make check-plan`, `make lint`, `make test` and `make build` passed 723 Python tests (20 new, with 4 expected failures and the opt-in live EGL test skipped) and 40 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 38 Rust tests. REUSE lint found 274 of 274 files compliant. Logs are in the worktree's private `out/i02-deploy/`.

## State and review

**Ready for review** as a local commit on `i02/deployment-record`. It is not pushed. No guest or benchmark slot was used or reserved. The saved disks were only read.

| Reviewer | Revision | Verdict |
| --- | --- | --- |
| — | — | Pending |

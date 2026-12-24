<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# I02 installed performance runner

**24 December 2026** · Opus on `i02/performance-runner` from `7a0d93e`, in the worktree `/home/alice/softwareos-opus-i02-suite`. This is a self-identified gap claimed on the coordination board. I02 asks for the installed performance suite, and so far there was only a [plan](I02-performance.md). [The runner](../../tests/vm/installed_smoke.py) runs the unchanged live suite on a private copy of an installed login disk. [The page](../installation/performance-run.md) explains how. **No guest has run it yet**, because guest slots belong to Codex. It is not I02 evidence until it has passed in a guest.

Changed paths: `tests/vm/installed_smoke.py`, `tests/vm/test_installed_smoke.py`, `docs/installation/performance-run.md`, a note in the earlier [performance handoff](I02-performance.md), this handoff and a new section at the end of PROGRESS.md. In `tests/vm/recovery.py` and its test, four steps became helpers that both runners use. `smoke.py`, `apps.py`, the application drivers and the Makefile are unchanged.

## For Codex

1. Review the runner, then run it once when the guest slot is free and the computer is otherwise idle:

   ```sh
   # Licensed under GPL-3.0-or-later
   DISK="$LOGIN_DISK" DISK_SHA256="$LOGIN_DISK_SHA256" ACCEL=kvm python3 -B tests/vm/installed_smoke.py
   ```

   Allow 15 minutes and 8 GiB of free space. This computer has no Tesseract English model installed system-wide. Set `TESSDATA_PREFIX` to the folder that has `eng.traineddata`, which is `out/u01/ocr` in the primary checkout.
2. If it fails, its folder `out/i02/performance-*/` keeps every screen, both serial logs and the used disk. Delete the folder afterwards, because used disks hold secrets.
3. If you accept it, add a `vm-performance` target to the Makefile and cite the report in the [I02 sheet](../installation/deployment-record.md#sheet-for-i02).
4. **`apps.Monitor` can lose a reply.** It reads the socket through a buffer, while `selector.response` waits for the socket itself. If QEMU sends an event and a reply together, the reply stays in the buffer. The run then fails after 15 seconds with "QEMU monitor did not respond". This was reproduced without a guest. No saved log or report shows it. The fix is `self.sock.makefile("rb", buffering=0)` in `apps.py`. The installed runner replaces the reader itself until then.
5. **Comparable pairs need one decision.** `tools/compare_benchmarks.py` calls a pair unconfirmed until the sampler's reports contain their controls. The observer already passes `BENCH_CONTROLS` on to the sampler. Each runner would only have to add one JSON file and one `Environment=` line to the observer's service. The names and values must be the same in both, so neither runner was changed.

## Changes to the recovery runner

- It now stops at once if Tesseract has no English model. Before, it would have copied the disk and started a guest, then failed at the first screen with an unclear error. The live runners already check this.
- `place`, `sign_in`, `power_off` and `prepare` serve both runners. The five recovery cases do the same as before.

## What the first run can still show

- **The observer's service.** It was checked as a file and started by hand, not by a real login.
- **The dialogs.** Blender and Wireshark must accept the relocated files. The longer capture path fits Wireshark's dialog in the saved screenshots, and the driver checks only the file name.
- **Reading during a run.** A real guest writes to its home while the host copies it. A copy with parts of different age is taken again. This was tested with a journal that holds the newest file and with 14 disks that real guests left without a clean shutdown, but not with a guest that keeps writing.
- **Times.** Nothing was measured.

## Evidence

**Whole run without a guest** — The runner went from the saved D03 login disk `out/d03/build-pjdwm69k` to its report in 211 seconds. A stand-in for QEMU replayed the saved screens of a D03 sign-in and of the live run `out/i01/run-ido0yfcf`, and wrote that run's files into the home partition as each launch reached them. The real drivers, Tesseract, `debugfs` and `e2fsck` did everything else on a private 20 GiB copy. All 22 launches had the order and file digests of the live run, and so did the check after the power-off. The copy was deleted. The saved disk was only read.

**Real journals** — The runner's own reading step was used on copies of 14 saved overlay disks. All were sound afterwards. A plain read showed older folders on one of them and could not open another.

**Unit evidence** — 22 new tests, 21 of them in `tests/vm/test_installed_smoke.py`. They run the whole runner on small disks with real ext4 file systems, two stand-in applications and a stand-in guest that writes to the disk while the host reads it. They cover the table of places, a file that only the journal holds, an unreadable home, a restart, missing and extra observer records, changed files, a password echo, an unclean power-off, bad input and a checkout path longer than a socket path may be. Without e2fsprogs only 5 of them run.

**Planted faults** — All 79 faults planted in scratch copies of the new runner and the shared helpers were caught, 5 of them only after stricter tests. The 69 faults of the [recovery runner](I02-recovery-runner.md) were planted again and caught. The tests found one real mistake while the runner was written: it put the files in a folder the guest would not have looked in.

`make check-plan`, `make lint`, `make test` and `make build` passed 745 Python tests (22 new, with 4 expected failures and the opt-in live EGL test skipped) and 40 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 38 Rust tests. REUSE lint found 277 of 277 files compliant. Logs are in the worktree's private `out/i02-suite/`.

## State and review

**Ready for review** as a local commit on `i02/performance-runner`. It is not pushed. No guest or benchmark slot was used or reserved. I02 stays open.

| Reviewer | Revision | Verdict |
| --- | --- | --- |
| — | — | Pending |

<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# I02 installed performance runner

**24 December 2026** · Opus on `i02/performance-runner` from `7a0d93e`, in the worktree `/home/alice/softwareos-opus-i02-suite`. This is a self-identified gap claimed on the coordination board. I02 asks for the installed performance suite, and so far there was only a [plan](I02-performance.md). [The runner](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/tests/vm/installed_smoke.py) runs the unchanged live suite on a private copy of an installed login disk. [The page](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/docs/installation/performance-run.md) explains how. **It passed in a guest on 24 December**, after the maintainer gave Opus the guest slot and then the lead while Codex rests. The [results](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/docs/installation/performance-run.md#first-guest-run) are on the page.

Changed paths: `tests/vm/installed_smoke.py`, `tests/vm/test_installed_smoke.py`, `docs/installation/performance-run.md`, a note in the earlier [performance handoff](I02-performance.md), this handoff and a new section at the end of PROGRESS.md. In `tests/vm/recovery.py` and its test, four steps became helpers that both runners use. `smoke.py`, the application drivers and the Makefile are unchanged. After the first guest runs, `apps.py` got the two changes described below, with tests in `tests/vm/test_apps.py`.

## First guest runs

| Attempt | Result |
| --- | --- |
| 1, 16:14 to 16:20 | Failed at the first launch. Tesseract skipped the button row of Blender's save dialog. The saved screen shows a complete dialog with "Cancel". Cause: an installed system lists more volumes beside the buttons, and the page mode for one block of text then drops that row. |
| 2, 16:27 to 16:39 | Passed. 21 launches, 20 switches, one interrupted launch, one boot, one selector. Files unchanged after every launch and after the power-off. Report SHA-256 `c6bbb24cc5d87e5e8eca88473486701075e1a63b23682716b2f9410944a1f2d5` in `out/i02/performance-kg6bp1ow/`. |

The saved D03 disk had the same size and time stamp afterwards, and its digest was checked at the start. The used disk was deleted after the pass. No QEMU process was left.

**Changes in the shared `apps.py`:**

- **Second reading.** `screen` reads a frame again with page mode 11 if a word is missing in mode 6, and keeps both texts. `listed_number` accepts the same number read twice. All words are still required.
- **Lost replies.** `apps.Monitor` now reads its socket without a buffer. Before, a reply that arrived together with an event could stay in the buffer until the 15-second limit. The installed runner no longer needs its own reader.

Three new tests cover both, and all 8 faults planted in them were caught.

## For the reviewer

1. Review the runner and the changes in `apps.py`. To repeat the run, leave the computer otherwise idle:

   ```sh
   # Licensed under GPL-3.0-or-later
   make vm-performance DISK="$LOGIN_DISK" DISK_SHA256="$LOGIN_DISK_SHA256" ACCEL=kvm
   ```

   Allow 15 minutes and 8 GiB of free space. This computer has no Tesseract English model installed system-wide. Set `TESSDATA_PREFIX` to the folder that has `eng.traineddata`, which is `out/u01/ocr` in the primary checkout.
2. If it fails, its folder `out/i02/performance-*/` keeps every screen, both serial logs and the used disk. Delete the folder afterwards, because used disks hold secrets.
3. The [I02 sheet](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/docs/installation/deployment-record.md#sheet-for-i02) stays empty until H01 has passed.
4. **Comparable pairs need one decision.** `tools/compare_benchmarks.py` calls a pair unconfirmed until the sampler's reports contain their controls. The observer already passes `BENCH_CONTROLS` on to the sampler. Each runner would only have to add one JSON file and one `Environment=` line to the observer's service. The names and values must be the same in both, so neither runner was changed.

## Changes to the recovery runner

- It now stops at once if Tesseract has no English model. Before, it would have copied the disk and started a guest, then failed at the first screen with an unclear error. The live runners already check this.
- `place`, `sign_in`, `power_off` and `prepare` serve both runners. The five recovery cases do the same as before.

## What the runs do not show

- **Other systems.** One development disk with virtio drivers on one host. The release candidate and other application pairs have not run.
- **PC performance.** The guest renders in software. Its times include the test's own typing and screen reading.
- **A comparable pair.** See point 4 above.

## Evidence

**Whole run without a guest, before the first real one** — The runner went from the saved D03 login disk `out/d03/build-pjdwm69k` to its report in 211 seconds. A stand-in for QEMU replayed the saved screens of a D03 sign-in and of the live run `out/i01/run-ido0yfcf`, and wrote that run's files into the home partition as each launch reached them. The real drivers, Tesseract, `debugfs` and `e2fsck` did everything else on a private 20 GiB copy. All 22 launches had the order and file digests of the live run, and so did the check after the power-off. The copy was deleted. The saved disk was only read.

**Real journals** — The runner's own reading step was used on copies of 14 saved overlay disks. All were sound afterwards. A plain read showed older folders on one of them and could not open another.

**Unit evidence** — 22 new tests, 21 of them in `tests/vm/test_installed_smoke.py`. They run the whole runner on small disks with real ext4 file systems, two stand-in applications and a stand-in guest that writes to the disk while the host reads it. They cover the table of places, a file that only the journal holds, an unreadable home, a restart, missing and extra observer records, changed files, a password echo, an unclean power-off, bad input and a checkout path longer than a socket path may be. Without e2fsprogs only 5 of them run.

**Planted faults** — All 79 faults planted in scratch copies of the new runner and the shared helpers were caught, 5 of them only after stricter tests. The 69 faults of the [recovery runner](I02-recovery-runner.md) were planted again and caught. The tests found one real mistake while the runner was written: it put the files in a folder the guest would not have looked in.

`make check-plan`, `make lint`, `make test` and `make build` passed 748 Python tests (25 new, with 4 expected failures and the opt-in live EGL test skipped) and 40 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 38 Rust tests. REUSE lint found 277 of 277 files compliant. Logs are in the worktree's private `out/i02-suite/`.

## State and review

**Ready for review** as part of `i02/installed-fixes`. The guest slot is released for this task. No second person has reviewed the work. I02 stays open, because H01 has not passed on a PC.

| Reviewer | Revision | Verdict |
| --- | --- | --- |
| — | — | Pending |

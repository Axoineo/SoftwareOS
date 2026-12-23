<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# I02 recovery plan

**24 December 2026** · Opus on `i02/recovery-plan` from `62e2243`, in the worktree `/home/alice/softwareos-opus-i02-recovery`. This is item 3 of the standing Opus assignment on the coordination board and preparation for I02 "Validate installed preview". I read the D01 to D03 code, unit tests, guest runners, handoffs and progress entries. [The recovery matrix](../installation/recovery-matrix.md) maps each credible failure to its evidence, the effect on data, the gaps and a check that can be repeated on disposable media. [Eight new tests](../../tests/build/test_recovery_gaps.py) cover the recovery paths that no existing test reached. **I02 stays open.** Nothing here ran a guest, wrote a device or image, or changed a product file.

Changed paths: `docs/installation/recovery-matrix.md`, `tests/build/test_recovery_gaps.py`, this handoff and a new section at the end of PROGRESS.md. The installer, identity service, login shell, preference store, image builder, lock, README, backlog and Makefile are unchanged.

## New tests

| Class | Test | Recovery path |
| --- | --- | --- |
| `InterruptedInstall` | `test_retry_with_the_same_image_completes_an_exact_copy` | After a power cut in the body copy, a retry on the same target with the same image produces an exact copy |
| | `test_retry_with_another_image_is_refused_before_any_header` | A retry with another image stops at `readback`, so the installer never mixes two images, and both header regions stay blank |
| | `test_retry_after_a_partial_header_write_is_refused` | After a cut between the backup and primary header writes, a retry stops at `existing-data` and changes nothing |
| `Enrollment` | `test_first_boot_enrolls_once` | First boot writes exactly the password hash and machine ID, mounts the hash and leaves no staging data in `/run`. A second boot asks nothing. |
| | `test_crash_before_commit_enrolls_again_on_next_boot` | A cut before the staging folder is renamed leaves no account. The next boot enrolls again and ignores an older abandoned staging folder. |
| | `test_refuses_before_prompting_writing_or_mounting` | 11 failed preconditions refuse before any prompt, write or mount |
| | `test_damaged_account_state_is_never_reenrolled_or_mounted` | An account folder without its machine ID fails closed |
| `LoginFallback` | `test_store_errors_start_the_selector_with_defaults` | When the preference store cannot open its folder, login still starts the selector with default order, no pins and a fixed notice |

The transfer tests use the same scaled-down unit and temporary files as `tests/vm/test_installer.py`. The enrollment tests replace the root check, kernel command line, machine ID, mounts, `chpasswd` and the `/run` staging folder, so they never read `/etc/shadow`, write `/run` or mount anything. The login test mocks the account, console and `execv` as the existing login tests do.

**Planted faults** — Each of 11 faults was planted alone in a scratch copy of the product code. The existing suites were `tests/vm/test_installer.py`, `test_installed_login.py` and `test_user_state.py`. They missed all 11, and the new file caught all 11:

- Read back only the chunks that were written, which lets a retry mix two images
- Write the primary header before the backup header
- Enroll straight into the account folder, or copy instead of rename, losing the commit point
- Re-enroll when the machine ID file is missing
- Drop the zero machine ID, `/var` mount, console or exact command-line word check
- Catch the wrong exception, or report `ok`, when the preference store cannot open its folder

## Evidence

```sh
# Licensed under GPL-3.0-or-later
python3 -B -m unittest tests.build.test_recovery_gaps
make check
python3 -B tests/build/independent.py
reuse --no-multiprocessing lint
```

The new file passes 8 tests. `make check` passed 421 Python tests (8 new, with the 2 expected failures in `test_hardware_edge_cases.py` and the opt-in live EGL test skipped) and 40 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 38 Rust tests. REUSE lint found 250 of 250 files compliant. Logs are in the worktree's private `out/i02-recovery/`.

The matrix's links, anchors and the 17 test names it cites were checked against the tree by a script. Every matrix row cites code or a test on `62e2243`, or says that no test exists.

## Requests for Codex

These need product or procedure decisions. Opus did not change product files.

1. **Home recovery after a root failure** — Decide whether I02 documents a procedure for reaching `/home` when the root fails verification, such as reading it from a disposable maintenance guest, or whether an export or repair path is needed first.
2. **Account recovery** — Decide whether removing `/var/lib/softwareos/account` from a maintenance guest is an acceptable reset for a forgotten password. Proposed guest check 1 in the matrix would show whether it keeps the home intact.
3. **Shared partition UUIDs** — Consider refusing to boot or mount when two disks carry the installed UUIDs, or giving each installation new UUIDs before first boot. This also affects any recovery that attaches an old disk.
4. **Physical boot loop** — Consider whether `panic=1` should become a longer delay or a halt on physical hardware so that the dm-verity message can be read.
5. **Leftovers** — Consider removing abandoned enrollment staging folders on the next successful enrollment. Each one keeps a root-only password hash.
6. **Identity errors on screen** — The identity service sends errors to the journal only. Consider a fixed message on tty1.
7. **I02 guest checks** — The six proposed guest checks in the matrix need the guest slot and a probe like `tests/vm/state_probe.py`. They belong with the I02 integration.

## Limitations

- No guest ran. The matrix's guest evidence comes from the D01 to D03 runs recorded in PROGRESS.md and their private logs.
- The enrollment tests check the order and contents of writes with mocks. They do not exercise a real power cut, `chpasswd` or the bind mount.
- Failures the matrix marks as not tested remain unverified, including a damaged hash tree, UKI, `/var` or `/home` at boot.

## State and review

**Ready for review** as a local commit on `i02/recovery-plan`. It is not pushed. No shared files, guest slots or benchmark slots were used or reserved. Opus continues with the next gap on the board.

| Reviewer | Revision | Verdict |
| --- | --- | --- |
| — | — | Pending |

<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# I02 installed settings

**24 December 2026** · Opus on `i02/installed-settings` from `62e2243`, in the worktree `/home/alice/softwareos-opus-i02-settings`. A gap found after the standing Opus list, claimed on the coordination board. I02 compares the installed and live systems. `i02/inventory-compare` covers the packages. Nothing listed which live settings an installed disk keeps or loses.

[The settings page](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/docs/installation/live-settings.md) lists every live file and every change `configure()` makes, for the D03 login disk and the D01 storage check disk. [The test](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/tests/build/test_installed_settings.py) checks both tables against the real builder code.

Changed paths: `docs/installation/live-settings.md`, `tests/build/test_installed_settings.py`, this handoff and a new section at the end of PROGRESS.md. The builder, both profiles, lock, README, backlog and Makefile are unchanged.

## Findings and requests for Codex

**Update, 24 December 2026** — Items 1, 2 and 4 are fixed on [`i02/installed-fixes`](I02-installed-fixes.md), and both expected failures are gone. Item 3 is still open. Item 4 was wrong about the disk drivers: the kernel has those for virtio and SATA built in. NVMe, USB and eMMC were missing.

1. **The only console can end.** The installed tty1 loses the live restart policy together with automatic login. Six exits of `agetty` within ten seconds stop it, and no other console exists. Proposed change in `install_login()`: write `login.conf` with the live values as well.

   ```ini
   # Licensed under GPL-3.0-or-later
   [Unit]
   Requires=softwareos-identity.service
   After=softwareos-identity.service
   StartLimitIntervalSec=0

   [Service]
   RestartSec=2s
   ```

   Keep both values. Without the delay, a login program that fails at once would restart without pause.
2. **The restart prompt describes the live system.** Proposed change in `profiles/live/airootfs/usr/lib/softwareos/recovery`: replace the second line with "Unsaved work is lost on restart." It is true on both systems and needs no second file.
3. **Journal.** Decide whether an installed system keeps a small persistent journal. This is a privacy choice, because the live setting exists to keep projects and captures out of logs. `i02/recovery-plan` asks the same question from the recovery side.
4. **Screen output.** Decide which console an installed disk uses before it can run on a PC. With `console=ttyS0,115200n8` alone, a mount failure leaves the screen without a message while the prompt waits on the serial port. The VM runners read the serial log, so this needs a coordinated change. The boot image also needs drivers for physical disks.

Items 1 and 2 are expected failures in the test. I tried both changes in a scratch copy: each makes its own test pass, together they make both pass, and the five existing suites listed below still pass. **When a change lands, remove its `expectedFailure` mark in the same commit**, or the suite reports an unexpected success. Item 1 needs no table change. Item 2 changes a live file that the table already lists.

## Evidence

```sh
# Licensed under GPL-3.0-or-later
python3 -B -m unittest tests.build.test_installed_settings
make check
python3 -B tests/build/independent.py
reuse --no-multiprocessing lint
```

**Unit evidence** — Seven tests, two of them expected failures. They stage the live root with `image.overlay()` and `image.install_session()` over a small stand-in for the Archiso baseline, run `installed.configure()` for both variants in temporary folders and compare every file and link before and after. `make check` passed 420 Python tests (7 new, with 4 expected failures, 2 of them new, and the opt-in live EGL test skipped) and 40 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 38 Rust tests. REUSE lint found 250 of 250 files compliant. Logs are in the worktree's private `out/i02-settings/`.

**Planted faults** — 24 faults were planted one at a time in a scratch copy, 21 in the builder or live profile and 3 in the tables. The new test caught 23. It missed a builder that keeps the stock Archiso unit policy, which `test_closure.py` catches. `test_disk.py`, `test_installed_login.py`, `test_security.py`, `test_closure.py` and `test_live_roots.py` together caught 10 of the 21. They missed, for example, an unmasked SSH socket generator, a removed coredump policy and a changed sysctl file on the installed root.

**Saved disk** — Read with `debugfs`, without mounting, the D03 disk in `out/d03/build-pjdwm69k` holds the 15 kept live files byte for byte, lacks the two removed ones and has the masks. Its boot image contains neither the live restart hook nor `/usr/lib/softwareos/recovery`, and masks emergency and rescue mode by command line. That mask applies only before the switch to the installed root.

**Restart limit** — On this host (systemd 262.3, util-linux 2.42.4), the real `agetty` ran on a private pseudo-terminal in a temporary user unit and received one Ctrl+D about every second. With the installed policy the unit failed with `start-limit-hit` after five restarts. With the live policy it kept returning. The image has systemd 262.2 and the same `agetty` version.

## Limitations

- No guest booted for this work. The console and prompt findings come from the unit files, the saved disk and the host run above. A guest should confirm them after the change.
- `configure()` is covered, `filesystems()` and the boot image are not. File modes and ownership are not compared. `test_installed_login.py` checks the modes that matter for login.
- Files that packages install in `/etc` or `/usr` are identical in both systems by construction and are not listed.

## State and review

**Ready for review** as a local commit on `i02/installed-settings`. It is not pushed. No shared files, guest slots or benchmark slots were used or reserved. I02 stays open.

| Reviewer | Revision | Verdict |
| --- | --- | --- |
| — | — | Pending |

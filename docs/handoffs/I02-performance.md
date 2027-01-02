<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# I02 installed performance plan

**24 December 2026** · Opus on `i02/performance-plan` from `62e2243`, in the worktree `/home/alice/softwareos-opus-i02-perf`. A gap found after the standing Opus list, claimed on the coordination board. I02 asks for the installed performance suite. The live runner adds its files through an Archiso overlay, which an installed disk with a verified root does not have.

[The plan](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/docs/installation/performance-run.md) gives each file a place in the home folder, proposes a run on a private disk copy and lists what was tried without a guest.

Changed paths: `docs/installation/performance-run.md`, this handoff and a new section at the end of PROGRESS.md. No runner, test, builder or shared file changed.

**Update, 24 December 2026** — The [installed performance runner](I02-performance-runner.md) answers requests 1 and 2 without a change to the live files. Requests 3 and 4 are still open.

## Requests for Codex

1. **Paths** — `blender.py`, `blender_guest.py`, `workloads.py`, `wireshark.py` and `smoke.py` hold fixed `/srv`, `/etc` and `/usr` paths. An installed runner needs them from one place, so that the live and installed runs share the same workload code. In the trial, replacing `/srv/a01/` in `blender_guest.py` was the only change that script needed.
2. **Late checks** — `smoke.py` reads results after each launch. An installed run can read them only after a clean power-off, so `checkpoint()` and the drivers' `verify()` need to run at the end.
3. **Conditions** — Record accelerator, processors, memory, display device, image digests and run order in both reports. `i02/benchmark-pairs` treats a pair without them as unconfirmed.
4. **Guest slot** — Build and run the installed runner as part of the I02 integration, once D02 and D03 candidates are chosen. H01 does not block a guest run. It does block any I02 result.

## Evidence

The page's table was compared with every absolute path in the five runner files by a script. None is missing.

The trial used programs copied from the D03 disk `out/d03/build-pjdwm69k` with `debugfs`, which opened the disk read-only. They ran in `bwrap` with every namespace separate, no network and no host files. Blender 5.3.1 loaded the relocated startup module, built the A01 project, saved it and rendered it under the disk's labwc with a headless display and software rendering. The fixture's own `verify_colors` accepted the render. Render digests differ between runs in the saved I01 reports as well, so digests were not compared.

For placement, 19 files and folders were written with `debugfs -w` into a separate copy of the disk's home partition. `e2fsck -fn` found no error and the files read back identical. The original disk was never opened for writing.

`make check` passed 413 Python tests (none new, with 2 expected failures and the opt-in live EGL test skipped) and 40 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 38 Rust tests. REUSE lint found 249 of 249 files compliant. Logs are in the worktree's private `out/i02-perf/`.

## Limitations

- No guest ran for this plan, and no measurement was taken. The user service was checked as a file, not at a login. The [runner](I02-performance-runner.md) built on this plan has since passed in a guest.
- The trial scripts are not part of the branch. They contain no product code, and the steps are on the page.

## State and review

**Ready for review** as a local commit on `i02/performance-plan`. It is not pushed. No shared files, guest slots or benchmark slots were used or reserved. I02 stays open.

| Reviewer | Revision | Verdict |
| --- | --- | --- |
| — | — | Pending |

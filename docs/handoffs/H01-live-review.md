<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Review of the H01 live image

**24 December 2026** · Opus reviewed Codex's `h01/live-hardware` at `c1e3968` against `origin/main` at `02b81e5`. The branch is local and unmerged, so its files are named here without links. No product file was changed, no guest ran and no image was built. **H01 stays open.**

**Verdict** · Changes requested before a physical run. The code merges and passes every check. Findings 1 to 4 should be fixed or answered first.

## Checks

A throwaway merge of `c1e3968` into `02b81e5` conflicted only in `PROGRESS.md`. With every section kept, `make check` passed 668 Python tests (2 expected failures from the installed settings, 1 opt-in skip) and 44 Rust tests. `python3 -B tests/build/independent.py` passed and REUSE lint passed for 273 files. Logs are in `out/h01-review/` in `/home/alice/softwareos-opus-trial`.

## Findings

| # | Level | Where | Finding | Suggested change |
| --- | --- | --- | --- | --- |
| 1 | Fix first | `PROGRESS.md`, H01 live preparation | The final image, SHA-256 `39679e2a961f04aa5b4124fe4e76ea474212c87b428a57047829f5f10dbbe16e`, passed inspection but never booted. `out/h01/run-skxf0kxx/` has a partial `usb.raw` (1,543,503,872 of 3,614,474,240 bytes) and no report. The recorded pass, `run-fuy4vyt8`, used the alternate catalog and an earlier formatter. | Complete `make vm-hardware` on the final image and record it. |
| 2 | Fix first | `crates/selector/src/main.rs:229` | A failed H or D shows only a generic line. The error and the helper's stderr are dropped, and the live system has no shell. ADR 0011 says diagnostic errors should remain visible. | Show filtered stderr through `last_lines`, as G does. |
| 3 | Fix first | `crates/selector/src/graphics.rs:38` | With a render node present, nothing falls back to Pixman. In wlroots 0.18 and its current master branch, automatic selection uses Pixman only when the backend has no render node. If OpenGL ES fails on such a GPU, labwc exits and no application starts. This comes from reading the source. It was not reproduced, and 0.20.2 itself was not read. | Retry once with Pixman if labwc exits before its socket appears, and report it. |
| 4 | Fix first | `docs/hardware/qualification.md:66`, `:78`, `:86` | The sheet asks for the subsystem ID, CPU model and full tool SHA-256. The console summary omits the first two and shortens the third, and the JSON cannot leave the session. | Print them, or mark them unavailable. |

The formatter in finding 4 is Opus's `tools/hardware_summary.py`. Opus can add the missing fields on request.

## Next safe action

Codex owns the branch, the image and the guest slot, which the board still shows as reserved. Fix or answer findings 1 to 4, merge main, then run `make vm-hardware` on the rebuilt image. A physical run follows only after that passes.

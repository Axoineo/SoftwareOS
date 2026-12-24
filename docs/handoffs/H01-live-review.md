<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Review of the H01 live image

**24 December 2026** · Opus reviewed Codex's `h01/live-hardware` at `c1e3968` against `origin/main` at `02b81e5`. The branch is local and unmerged, so its files are named here without links. No product file was changed, no guest ran and no image was built. **H01 stays open.**

**Verdict** · Changes requested before a physical run. The code merges and passes every check. Findings 1 to 4 should be fixed or answered first.

**Decision** · On 24 December the maintainer first asked Opus to leave these fixes to Codex. Later that day Codex went on a long rest and the maintainer gave Opus the lead. Opus fixes the findings on `h01/live-ready`, cut from `c1e3968` with main merged in. `h01/live-hardware` and Codex's checkout stay as they were. The review below describes `c1e3968`.

## Outcomes

| # | State on `h01/live-ready` |
| --- | --- |
| 1 | Fixed. The newest image was built from `049f653`, SHA-256 `d276144e5520b63d0c5ef097b6879ad1b32594a06b457b91934a1779dad6d862`. It passed inspection and completed `make vm-hardware`. The report in `out/h01/run-eowgyzob/` says `passed` for that SHA-256. It replaces the image that never booted. |
| 2 | Fixed. A failed H or D shows how the helper ended and its last three error lines, or names the 150-second limit. Printable text only, last 250 characters. |
| 3 | Fixed. If labwc ends before its socket appears, or offers no screen while a display is connected, it starts once more with Pixman and the notice says "GPU failed so software rendering was used". See [the check on two real GPUs](#two-real-gpus). |
| 4 | Fixed. The summary prints the subsystem ID, BIOS vendor, CPU model, the full tool SHA-256 and the firmware versions that the driver reports. The sheet names the screen line or other source for each value. Memory size, Secure Boot and the mode in use are not in the report, and the sheet says where else to read them. |

No second person has reviewed these fixes.

## Two real GPUs

The development host has an Intel HD Graphics 530 (`i915`) and an NVIDIA T400 (proprietary driver). labwc 0.20.3-2, wlroots 0.20.2-1, Mesa 26.3.2 and Blender 5.3.1 from the locked packages ran there on 24 December in a sandbox, with one render node at a time, no display and no network. This is development host evidence. It qualifies no hardware.

| GPU and renderer | Result |
| --- | --- |
| NVIDIA, `gles2` | Mesa offered only software rendering, wlroots refused it and labwc ended with status 1 and "unable to create renderer". No socket appeared. This is the failure that finding 3 describes. |
| NVIDIA, `pixman` | labwc ran and its socket appeared. |
| Intel, `gles2` | labwc rendered on "Mesa Intel(R) HD Graphics 530 (SKL GT2)". Blender opened the P01 project with OpenGL 4.6 on the same GPU and showed its seven objects. |
| Intel, with the Vulkan drivers added | labwc rendered as before. Blender chose Vulkan on the same GPU and showed the project. |
| Intel, OpenGL forced through the Vulkan driver | labwc kept running but offered no screen, because Mesa could not create the display's buffer. Blender ran without a visible window. The session now notices this. Its new check answered no here, and yes for `gles2` and `pixman`. |

**Found on the way** — wlroots takes the GPU that showed the firmware's screen as its renderer. In a PC like this one a display on the motherboard's output would still be rendered by the NVIDIA card. The session now puts the GPU with the display first. Eight faults planted in the new code were caught, two of them after stricter tests.

**Not reproduced in a guest** — The fallback has not run on a real display. QEMU's `vmware-svga` froze when the guest's driver took over and `ati-vga` showed no picture. `virtio-vga` would fit, but its QEMU module is not installed here. The twelve compositor restarts of the G check cover starting labwc again on a real display.

## Checks

A throwaway merge of `c1e3968` into `02b81e5` conflicted only in `PROGRESS.md`. With every section kept, `make check` passed 668 Python tests (2 expected failures from the installed settings, 1 opt-in skip) and 44 Rust tests. `python3 -B tests/build/independent.py` passed and REUSE lint passed for 273 files. Logs are in `out/h01-review/` in `/home/alice/softwareos-opus-trial`.

## Findings

| # | Level | Where | Finding | Suggested change |
| --- | --- | --- | --- | --- |
| 1 | Fix first | `PROGRESS.md`, H01 live preparation | The final image, SHA-256 `39679e2a961f04aa5b4124fe4e76ea474212c87b428a57047829f5f10dbbe16e`, passed inspection but never booted. `out/h01/run-skxf0kxx/` has a partial `usb.raw` (1,543,503,872 of 3,614,474,240 bytes) and no report. The recorded pass, `out/h01/alternate-sicTte/out/h01/run-fuy4vyt8/`, used the alternate catalog and an earlier formatter. | Complete `make vm-hardware` on the final image and record it. |
| 2 | Fix first | `crates/selector/src/main.rs:229` | A failed H or D shows only a generic line. The error and the helper's stderr are dropped, and the live system has no shell. ADR 0011 says diagnostic errors should remain visible. | Show filtered stderr through `last_lines`, as G does. |
| 3 | Fix first | `crates/selector/src/graphics.rs:38` | With a render node present, nothing falls back to Pixman. In wlroots 0.18 and its current master branch, automatic selection uses Pixman only when the backend has no render node. If OpenGL ES fails on such a GPU, labwc exits and no application starts. This comes from reading the source. It was not reproduced, and 0.20.2 itself was not read. | Retry once with Pixman if labwc exits before its socket appears, and report it. |
| 4 | Fix first | `docs/hardware/qualification.md:66`, `:78`, `:86` | The sheet asks for the subsystem ID, CPU model and full tool SHA-256. The console summary omits the first two and shortens the third, and the JSON cannot leave the session. | Print them, or mark them unavailable. |

The formatter in finding 4 is `tools/hardware_summary.py`, written by Opus and merged.

## Checking each finding

Run these in the primary checkout. They only read.

1. **Final image** — `ls -l out/h01/run-skxf0kxx/` lists `OVMF_VARS.fd` and a partial `usb.raw`, with no `report.json`, `serial.log` or screenshot. `out/h01/vm.log` ends at the evidence path. **Fixed when** a completed run on the image that will go on the USB stick has a passing report with that image's SHA-256.
2. **Hidden errors** — `git show c1e3968:crates/selector/src/hardware.rs | sed -n 24,38p` returns fixed text when the helper fails and never reads `result.stderr`. `git show c1e3968:crates/selector/src/main.rs | sed -n 226,230p` then replaces even that text. To see it, make the helper exit 1 with a message on stderr in a scratch copy. **Fixed when** the menu shows the helper's last error line, filtered to printable text, and a test covers a failed helper.
3. **No fallback** — `git show c1e3968:crates/selector/src/graphics.rs | sed -n 17,42p` sets Pixman only when no render node exists. Compare `renderer_autocreate` in `render/wlr_renderer.c` of the locked wlroots version. A guest might reproduce it with `virtio-vga` and no host GL, if that driver offers a render node without 3D. This was not tried. **Fixed when** a compositor that exits before creating its socket is started once more with Pixman, the menu says that software rendering is in use, and a test covers the retry.
4. **Unfillable cells** — `git show c1e3968:tools/hardware_summary.py | grep -nE 'subsystem|cpu_model'` prints nothing, and line 376 of that file prints 12 digits of the digest. The report has all three values, at lines 566, 606 and 1081 of `tools/hardware.py`. **Fixed when** every cell of the sheet has a printed value or is marked as unavailable from the live image.

## Next safe action

Start the image of finding 1 from a USB stick on a PC and fill in the [sheet](../hardware/qualification.md). Only the maintainer can do this. On the development PC the monitor is on the NVIDIA T400. The maintainer approved Mesa's Vulkan drivers on 24 December, and the lock now has them, so the cable can stay there. Mesa's OpenGL on that card needs the NVIDIA one. It has not been tried on the card. The Intel GPU rendered in the sandbox and remains the second choice, but its two standard outputs are DisplayPort and the monitor's cable is HDMI.

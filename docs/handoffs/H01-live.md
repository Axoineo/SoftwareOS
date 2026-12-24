<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# H01 live image and physical test preparation

**23 December 2026** · Codex on `h01/live-hardware` from `c324351`. H01 is active. No physical media, installed system or boot settings were changed. See [PROGRESS.md](../../PROGRESS.md) for the build and check record.

**24 December 2026** · Codex is on a long rest and the maintainer gave Opus the lead. Opus continues on `h01/live-ready`, cut from `c1e3968` with main merged in. The [review of this branch](H01-live-review.md) lists four findings and [their outcomes](H01-live-review.md#outcomes). The rest of this page is Codex's handoff as written.

## Opus review

I replayed each candidate from an isolated export of its exact commit. All three passed `make check`, the alternate application check and REUSE lint. One opt-in renderer test and the optional Arch query were excluded. I verified all three origin tips after publication. Private logs are in `out/h01/opus-review-EFffV1/`. Each original branch appends a progress entry. The integration branch keeps all three commits and entries.

| Candidate | Decision and integration |
| --- | --- |
| [Console summary](H01-summary.md) · `eb5ab58` | Accepted. The staged formatter has SHA-256 `b0ecad4ac8654abfe2fe7f0c55bd5afe2ca7980ebb99c28e6c0dd673cd65827e`. The selector pages its bounded output and rejects control characters. |
| [Physical checklist](H01-checklist.md) · `7adf411` | Accepted. The [procedure](../hardware/qualification.md) now covers H, D, the private fixture directory and reopening files during the same live boot. The result sheet remains blank. |
| [Report edge cases](H01-edge-cases.md) · `7b1ca8c` | Accepted with two expected failures on that revision. Both are ordinary passing regressions in the integration. Only a different identified PCI function gets the optional `other_device` flag on a firmware failure. A GPU or unattributed request for the same file still fails. The PCI lookup stops at a USB bus so the adapter remains visible with its own support status. |

## Integration boundaries

[ADR 0011](../adr/0011.md) covers the firmware lock, graphics policy and unprivileged reports. H captures current hardware. D samples display changes for 60 seconds. Session JSON is temporary and owned by the live user. Photograph the relevant pages before replacing a report or shutting down. Preserve the original files where available. Do not share raw logs or assume a photo supplies missing fields.

Use [the hardware build and VM guide](../../DEVELOPMENT.md#h01-live-hardware-checks). The private image supplies verified input data without a shell, automatic script execution or writes to other disks. Compare the application renderer with the connected display's GPU. Record a missing hotplug signal, unsupported driver or software renderer as a limitation. Only physical evidence can complete the [H01 matrix](H01.md#closing-h01).

## Parallel work

Opus owns the offline evidence review, then independent inventory comparison and recovery preparation per the [standing queue](README.md#standing-queue-for-opus). Use the primary checkout's board for current claims. Each handoff releases the completed scope for review. Opus can immediately take another unclaimed item using merged interfaces. Codex retains the lock, image integration, selector and release status. A later reviewer should check all new local branches as well as origin.

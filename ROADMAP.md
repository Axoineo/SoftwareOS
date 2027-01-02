<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# SoftwareOS roadmap

SoftwareOS should run the user's choice of supported applications. The catalog, package checks, session lifecycle, recovery and performance measurements must work with other applications. Keep workload-specific dependencies and tests with each application. Verify the selector with a replacement catalog that omits both reference workloads.

The first demonstration is a disposable x86-64 UEFI live image. A user can save a project, switch to another application and reopen the project without rebooting. The current examples are Blender and Wireshark. Another pair can exercise the same requirements if their qualification records cover graphics, interactive file operations and independent output checks. The longer-term goal is a measurable improvement in application performance across low-end and high-end hardware.

[Progress](https://github.com/GetSoftwareOS/worklog/blob/main/PROGRESS.md) records evidence. The [backlog](SoftwareOS/backlog.json) defines dependencies and acceptance tests for assigned engineering work. Its M numbers group tickets by integration milestone. Product phases below describe what users will be able to do. Some phases still need tickets.

## Foundation and first live image

| Phase | Work | Exit evidence |
| --- | --- | --- |
| 0 · Engineering foundation | S01 sets up the Rust workspace, development commands, safety boundaries and CI. | A fresh checkout passes checks. Pending commands identify their tickets and fail. |
| 1 · Minimal boot | B01 boots a baseline Archiso in QEMU with matched OVMF firmware. B02 freezes the signed package closure and builds the SoftwareOS profile. | UEFI console, serial log, exact commands, ISO digest and matching inventories from two clean builds. |
| 2 · Application sessions · v0.1 | C01 validates the catalog. P01 creates reproducible fixtures. U01 and G01 run the selector and labwc lifecycle. A01 and A02 qualify two different application workflows. Q01 measures performance and Q02 checks safety. | I01 demonstrates 20 alternating launches, clean recovery after a crash and intact files within the same boot. |

After S01 acceptance, **B01, C01 and P01** can proceed independently. U01 requires both B02 and C01. G01 must exercise a test window before integrating either full application. The two qualification tickets also depend on P01.

## When can we share an image?

**v0.1 is an internal live demonstration.** I01 requires 20 switches between qualified applications in one boot, preservation of saved work and recovery after a crash. Record the profile, chosen applications, fixture hashes and results. It also requires recorded performance and safety checks. A bootable selector alone cannot demonstrate that workflow.

**An earlier public live alpha would be a separate release decision.** The current plan has no scheduled alpha. If maintainers choose one after I01, scope it to a disposable live session on tested systems. Document data loss on reboot, known issues, how to exit safely and how to report problems. Apply the [public image checklist](docs/RELEASING.md), including the complete source download, verified notices, SBOM, signed manifest and checksums, independent review and release approval. Keep development signing keys out of publication.

**v1.0 is the first planned stable public release.** It also needs the installed preview, signed upgrade and rollback trials, hardware qualification, distribution review and L03 release approval described below. See [progress](https://github.com/GetSoftwareOS/worklog/blob/main/PROGRESS.md) for the latest tests.

## Application independence across milestones

The selector, installation, updates, recovery, hardware support and performance tools use reviewed application IDs, declared packages and measured capabilities. Keep application names, shortcuts and file formats in manifests, package-specific safeguards and workflow tests. A new application should require no special case in the shared launcher. Every shared change must pass the [replacement catalog check](tests/build/independent.py). Test a different application in a guest when changing the launch path.

## From live demo to release

| Phase | Outcome | Evidence needed |
| --- | --- | --- |
| 3 · Native interface · v0.2 | Text screens for the start, the network and the software, a floating Control Center and hardware controls | Keyboard and mouse operation, restored focus and measured overhead when open and closed |
| 4 · Performance · v0.3 | Activate services on demand and manage workloads with cgroups v2 | Repeated comparisons against equivalent minimal Arch systems |
| 5 · Application management · v0.4 | Reviewed catalog, install, removal and updates | Compatible versions selectable, failures recoverable and user files preserved |
| 6 · Installation · v0.5 | H01, D01–D03 and I02 qualify hardware, storage, login and persistent state | Disposable disk recovery first, then documented results on real hardware |
| 7 · Updates · v0.7 | R01–R05 and I03 stage signed deployments and roll back failed trials | Interrupted transfers, rejected tampering and recovery of the last working system |
| 8 · Production validation · v0.9 | L01 and L02 review source availability, hardware, security, performance and recovery | Reproducible release candidate with support matrix and known limitations |
| 9 · Stable distribution · v1.0 | L03 completes a preview soak, incident drill and release review | Authorized promotion of the tested artifacts, published checksums, sources and recovery instructions |
| 10 · Further work | F01–F03 evaluate independent app delivery, measured optimizations and optional capture. Windows compatibility, Smithay and ARM64 remain research options. | Separate compatibility, performance and security evidence for each proposal |

Feature milestones target a six-month cadence after readiness. Security maintenance, hardware fixes, kernel refreshes and compatible app updates proceed as soon as a coherent snapshot passes validation. No release date or hardware support is implied by this plan.

See the [independent application update proposal](docs/proposals/application-updates.md) for a possible earlier F01 gate, version selection and project safeguards. The current milestone order remains in effect pending review.

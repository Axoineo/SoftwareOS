<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Independent application updates

**Proposed for review on 23 December 2026.** This describes the desired user experience and a candidate release gate. Today the live profile and installed preview still use one package lock. This proposal leaves [ADR 0001](../adr/0001.md), the [backlog](../../SoftwareOS/backlog.json) and the release count unchanged.

## What users should see

Default to the **newest verified compatible stable build** for each catalog ID. Show the installed version, newest upstream stable version known to SoftwareOS, newest eligible build, last successful update check and reason for any delay. An offline machine should show when its information was last verified. Track the time from upstream release to discovery, qualification and availability. Publish measured delays before promising a delivery time.

| Situation | Action |
| --- | --- |
| A compatible update passes | Stage it separately. Keep the running session intact and activate on the next launch, subject to user policy. |
| A newer version is under test | Identify the pending version and leave the current application working. |
| The host needs an update | Explain the missing requirement. Offer a tested system update and keep the current version available when safe. |
| The user chooses an older version | Show supported versions and any security warnings. Pin the selected build until the user changes that choice. Keep checking for fixes. |
| A build fails, is revoked or cannot be verified | Explain the reason. Preserve projects and offer the last verified, compatible, non-revoked build. A pin cannot authorize a revoked build. |

A selector favorite (`pinned` in D03) only changes menu order. Version selection needs a distinct policy keyed by catalog ID and immutable build identity.

## Two release paths

1. Keep the kernel, system services, firmware and graphics stack together in a tested base deployment. Prepare changes in the inactive A/B slot. Urgent security fixes should move as soon as their checks pass.
2. Give each application a signed, immutable build with an explicit runtime dependency closure and host requirements. Check upstream releases independently of the base. Avoid installing isolated packages from a newer Arch repository into an older root. See [Arch system maintenance](https://wiki.archlinux.org/title/System_maintenance#Partial_upgrades_are_unsupported).
3. Compare a versioned runtime such as [Flatpak](https://docs.flatpak.org/en/latest/basic-concepts.html) with the native build. Measure startup, memory, disk, download size, GPU acceleration, device permissions, dialogs and offline launches. A bundled runtime still depends on the host kernel and graphics interfaces. No packaging format has been adopted.
4. Bind compatibility evidence to the application, runtime and base digests and required capabilities. R05 should report compatible, host update needed or unsupported, with a reason. Re-evaluate on every base update and rollback. Keep executable selection within the reviewed catalog. Untrusted metadata and user settings must never select executable paths.
5. Retain authorized artifacts, runtime dependencies, licenses, notices, sources and verification metadata for the declared support window. Keep a local working deployment and rollback candidate. Set and disclose retention limits before offering pins. Never silently evict the selected version. Do not depend on an upstream archive for continued availability.

## Protect user data

Maintain separate settings for incompatible application versions. Migrate a copy, preserve the original and allow side-by-side trials. Treat projects as user data outside deployment rollback. When format compatibility is unknown, explain the risk and offer a separate project copy before a newer release writes to it. Include referenced assets when the workflow requires them. Decline an unsafe automatic conversion when copying fails or there is insufficient space. Switching binaries cannot undo an overwrite or guarantee an older reader can open a newer file.

## Proposed change to the release plan

Move F01 from post-release research into the preview channel after R05 and signed delivery are ready. Require F01 evidence for I03 alongside the system update matrix. This would add one prerequisite to L03. Recalculate the README bar when that decision is adopted.

Test two interchangeable catalog entries, including one outside the example pair. Publish a newer application against an unchanged base digest. Test a pinned old build across restart, an incompatible host, a revoked build, offline restart, interrupted download, insufficient space and rollback of each layer independently. Verify original projects and settings byte for byte after a trial, including an incompatible format change. Record cases where no safe build remains. Production approval needs a retention policy, a supported compatibility matrix and actual measurements.

<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Source distribution for ISO releases

The release manager owns this checklist for each public ISO, recovery image, update and binary mirror. Record a second reviewer's approval against the signed release manifest. Block publication on missing rights, notices, sources or failed downloads.

1. Freeze the Git revision, build environment, package databases and exact dependency closure. Inspect the finished image, including the EFI partition, initramfs, live root, installer payload and offline caches. Reconcile the inventory with an SPDX SBOM. Include firmware, fonts, drivers, artwork and manually copied binaries.
2. Record each file's owning component, architecture, version and package release, binary SHA-256, origin, license expression, notices, modifications, applicable exceptions and redistribution decision. Review combined works separately from independent packages. Remove anything without adequate distribution rights. Include required license texts and credits on the image and alongside downloads.
3. Archive the preferred source for modification for every component requiring source. Capture exact upstream tarballs or VCS snapshots including submodules, Arch PKGBUILDs, local patches, generated-file inputs, interface definitions, required libraries, build and installation scripts, configs and image assembly tools. Include instructions and tool versions for rebuilding and installing from a clean environment. Review any exclusions individually. Supply Installation Information when GPLv3 section 6 requires it for a User Product.
4. Map every covered binary digest to its source archive URL and SHA-256 in the manifest. Host the archives yourself. A rolling upstream URL or a patch alone cannot recover a complete build. Verify signatures, unpack the sources and perform a clean rebuild using the archived inputs. Investigate discrepancies and retain the build log.
5. For network distribution, publish matching source at the same download location as the binaries with equivalent access at no extra charge. Put conspicuous source links beside each download, including mirrors. Test them anonymously before enabling binary downloads. Sign and publish checksums, the manifest, SBOM, notices and build instructions. For physical distribution include matching source on durable media with the binaries. Review other channels separately before use.
6. Keep source online for at least as long as binaries remain available anywhere under project control and longer where applicable obligations require. Monitor links and hashes, retain backups and suspend affected downloads if source disappears. Record takedown dates and any outstanding offers before retiring archives.

Review each package's own terms, including [GPLv3 sections 1 and 4–6](../LICENSE) and [GPLv2 section 3](https://www.gnu.org/licenses/old-licenses/gpl-2.0.html). Repository lint cannot certify an image.

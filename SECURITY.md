<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Security and test boundaries

## Reporting

Send suspected vulnerabilities privately to the [SoftwareOS maintainers](https://github.com/Axoineo/SoftwareOS) using GitHub private vulnerability reporting if enabled. If that channel is unavailable, ask for a private contact in the [project community](https://t.me/software0S) without posting sensitive details. Include the affected revision, impact and minimal reproduction with synthetic data. Remove credentials, personal paths, real captures and machine identifiers.

## Development and CI

- Treat pull requests as untrusted. Use disposable hosted runners with read-only repository access, no persisted checkout credentials, no secrets and no privileged operations. Keep production signing keys, releases and deployment credentials outside these jobs.
- Run privileged Archiso work only on reviewed sources in an isolated, disposable Arch builder. Never expose a personal machine's block devices, host shares or production credentials. Use new virtual disks, private firmware variable copies and isolated networking for VM tests.
- Separate the ordinary user session from maintenance. Never run the Wireshark GUI as root. The first workflow uses generated offline packets. Keep capture privileges outside its default profile.
- Reject unverified packages and deployments. Preserve security mitigations, thermal protections, user data and a known-good recovery path. Record test failures and missing evidence before any promotion.

No supported public release exists yet. See [release procedures](docs/RELEASING.md) for distribution checks.

<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Security and test boundaries

## Reporting

Send suspected vulnerabilities privately to the SoftwareOS maintainers with [GitHub private vulnerability reporting](https://github.com/GetSoftwareOS/SoftwareOS/security/advisories/new). If that channel is unavailable, ask for a private contact in the [project community](https://t.me/software0S) without posting sensitive details. Include the affected revision, impact and minimal reproduction with synthetic data. Remove credentials, personal paths, real captures and machine identifiers.

## Development and CI

- Treat pull requests as untrusted. Use disposable hosted runners with read-only repository access, no persisted checkout credentials, no secrets and no privileged operations. Keep production signing keys, releases and deployment credentials outside these jobs.
- Keep [D01](https://github.com/GetSoftwareOS/documentation/blob/main/adr/0008.md) images private and disposable. The development key signs a test boot chain and never belongs in a firmware trust store. The ordinary OVMF test assumes a trusted EFI partition. Root integrity does not cover mutable state, home, firmware or replacement boot code.
- Run the [D02 installer](https://github.com/GetSoftwareOS/documentation/blob/main/adr/0009.md) only through its isolated VM runner with a trusted D01 or D03 source digest. Never attach an existing destination, a physical disk or a host share. The installer assumes a new empty destination and a trusted hypervisor. Discard interrupted copies.
- Keep the [D03 enrollment console](https://github.com/GetSoftwareOS/documentation/blob/main/adr/0010.md) private. The first operator chooses the local password. Use disposable credentials and unique, stable VM UUIDs. The state partition contains a password verifier and the home partition contains unencrypted data. Protect both disks, logs and console captures. Offline edits and copied VM identities are outside this preview's protection.
- Build images only from reviewed sources in an isolated, disposable Arch builder. Never expose a personal machine's block devices, host shares or production credentials. Use new virtual disks, private firmware variable copies and isolated networking for VM tests.
- Separate the ordinary user session from maintenance. Never run the Wireshark GUI as root. The first workflow uses generated offline packets. Keep capture privileges outside its default profile.
- Reject unverified packages and deployments. Preserve security mitigations, thermal protections, user data and a known-good recovery path. Record test failures and missing evidence before any promotion.

## Live image

The selector offers two fixed H01 actions in a time-limited user scope. Both run the local hardware collector as the session user. D also listens for display changes for 60 seconds. There is no user-supplied program path, probe argument, mount, file destination or shell. Only the bounded console summary goes to the terminal. Treat temporary JSON and photographs as private hardware information. Preserve restricted kernel logging even if a probe reports missing evidence.

[ADR 0006](https://github.com/GetSoftwareOS/documentation/blob/main/adr/0006.md) defines the live policy. The image has no root login, listening network service, set-user-ID program or recovery shell. Boot failures offer only a restart. Changes to enabled units, accounts, recovery or privileges need a security review and matching negative tests. Run the [Q02 checks](https://github.com/GetSoftwareOS/documentation/blob/main/development.md#q02-live-hardening) on every candidate ISO.

The policy does not protect against someone who can edit the boot menu, rewrite the media or control the hypervisor. Applications are not sandboxed from the user's files.

No supported public release exists yet. See [release procedures](https://github.com/GetSoftwareOS/documentation/blob/main/releasing.md) for distribution checks.

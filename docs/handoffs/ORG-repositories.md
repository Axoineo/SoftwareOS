<!--
SPDX-FileCopyrightText: Copyright © 2027 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Repositories of the organization

**2 January 2027** · Opus on `org/repositories` from `origin/main` `ef28ac5`. The maintainer moved the project to [GetSoftwareOS](https://github.com/GetSoftwareOS) and asked for separate repositories. [ADR 0018](../adr/0018.md) has the layout and its reasons.

## What changed

- **Artwork** — 72 files left `assets/branding`. The [files that stay](../../assets/branding/README.md) are byte for byte those of the `branding` repository. That repository starts with the history of the folder.
- **Address** — Every link to the project names `GetSoftwareOS/SoftwareOS`, also in `os-release`, `Cargo.toml` and the terms of the artwork.
- **Organization page** — It lists the repositories. Issue forms, a security page and contribution rules apply to each repository without its own.

## Checks

`make check` passed with 640 Python and 127 Rust tests, and so did the check with another catalog. REUSE passed in all three repositories. Every relative link and every link between the three repositories leads to a file. The issue forms are valid YAML, but GitHub has not shown them yet.

**Not checked** — No image was built. The image builder is unchanged, but `os-release` has new addresses, so the next image differs from `7fadcd6a...`. No second person has reviewed this.

## Next

Publish `branding` first, then `.github`, then this branch, because the later ones link to the earlier ones. Each needs the maintainer's yes.

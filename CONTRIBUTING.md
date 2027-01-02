<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Contributing to SoftwareOS

Thank you for helping. Bug reports, tests on real PCs, documentation and code are all welcome.

## Report or suggest something

[Open an issue](https://github.com/GetSoftwareOS/SoftwareOS/issues/new/choose). All repositories of the project share this one list. Report a [security problem](SECURITY.md) privately.

## Change something

1. For anything larger than a small fix, open an issue first, so that nobody works for nothing.
2. Fork the repository and make a branch from `main`.
3. Run `make setup` once, then `make check`. It needs no administrator rights and no virtual machine. The [development guide](https://github.com/GetSoftwareOS/documentation/blob/main/development.md) lists the tools.
4. Add a test for what you changed.
5. Open a pull request. Say what changed for the user and which checks you ran. GitHub runs the same checks.

## Where things are

| Folder | What is in it |
| --- | --- |
| `crates/` | The programs of SoftwareOS in Rust: start screen, sessions, network and installer |
| `profiles/` | The files and settings of the system |
| `build/`, `locks/` | The image builder and the exact package versions |
| `tools/` | Hardware report, software list, benchmarks and checks |
| `tests/` | All tests. Those in `tests/vm` start a virtual machine |
| `SoftwareOS/` | The ticket list and the catalog of applications |

Guides and decisions are in [documentation](https://github.com/GetSoftwareOS/documentation). If your change makes a guide wrong, open a pull request there as well and link the two. Logos are in [branding](https://github.com/GetSoftwareOS/branding), and the record of past work is in [worklog](https://github.com/GetSoftwareOS/worklog). You do not need the last two to contribute here.

## Licenses

By submitting work you confirm that you can grant the applicable license below. Contributors retain their copyrights. Obtain employer or co-author permission when needed. Identify the actual holder and year on each new file. Keep prior notices and add your own for substantial contributions.

- License first-party software, scripts, tests, configuration and executable examples under GNU GPL version 3 or any later version.
- License documentation, kit prose and roadmaps under CC BY 4.0. Mark code blocks separately. When adapting documentation, credit the creators, link to the source and license, retain notices and describe changes.
- Follow [the branding policy](TRADEMARKS.md) for artwork. Provide provenance and permission for source designs and derivatives.
- Keep imports under vendor/ or third_party/ with upstream terms intact. Update [the inventory](THIRD_PARTY_LICENSES.md). Explain compatibility, distribution obligations and any changes. Flag unknown rights before merging.

Use two leading comment lines, adapted to the file format, immediately after any shebang. Replace the example holder and year.

<!-- REUSE-IgnoreStart -->
```text
# SPDX-FileCopyrightText: 2026 Example Author
# SPDX-License-Identifier: GPL-3.0-or-later
```
<!-- REUSE-IgnoreEnd -->

For Markdown use an HTML comment with CC-BY-4.0. For binary or comment-free formats use a .license sidecar or a narrowly scoped REUSE.toml annotation. Add new formats to tools/check_licenses.py and include matching texts under LICENSES/. Never infer ownership from a commit address or apply the project license to imported code.

Run these checks from the repository root in a virtual environment before opening a pull request.

```sh
# Licensed under GPL-3.0-or-later
python3 -m pip install reuse==6.3.0
reuse --no-multiprocessing lint
python3 tools/check_licenses.py
```

CI checks file metadata and selected license rules. Reviewers must also verify permission evidence and [release obligations](https://github.com/GetSoftwareOS/documentation/blob/main/releasing.md).

<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Contributing to SoftwareOS

Start with the [development guide](DEVELOPMENT.md) and run `make check` on your branch.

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

CI checks file metadata and selected license rules. Reviewers must also verify permission evidence and [release obligations](docs/RELEASING.md).

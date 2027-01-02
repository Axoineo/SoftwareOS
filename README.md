<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# SoftwareOS

An operating system for x86-64 UEFI PCs that gives one application as much of the machine as possible. It starts to a list of your software instead of a desktop. Based on Arch Linux.

**First public ISO · v1.0** `█████████████████░░░░░░░░░` **65%** · 17 of 26 tickets complete

**In development. There is no public ISO yet.**

## Build and test

You need Linux, Git, GNU Make, Python 3.11+, a C linker and Rust. Administrator rights are not needed.

```sh
# Licensed under GPL-3.0-or-later
make setup
make check
```

`make help` lists all commands. The [development guide](https://github.com/GetSoftwareOS/documentation/blob/main/development.md) explains them and how to build an image.

## More

- [Documentation](https://github.com/GetSoftwareOS/documentation) · [Roadmap](https://github.com/GetSoftwareOS/documentation/blob/main/roadmap.md) · [Changelog](CHANGELOG.md)
- [Contributing](CONTRIBUTING.md) · [Report a problem](https://github.com/GetSoftwareOS/SoftwareOS/issues/new/choose) · [Security](SECURITY.md)
- [Discussions](https://github.com/GetSoftwareOS/SoftwareOS/discussions) · [Telegram](https://t.me/software0S)

## License

Code is under [GPL-3.0-or-later](LICENSE). The name and logo follow the [branding policy](TRADEMARKS.md). [Third-party components](THIRD_PARTY_LICENSES.md) keep their own terms.

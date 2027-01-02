<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Artwork in this repository

Only the files that the image, the tests and the README use are here. An image must build from one checkout without a network. The full set, with the originals, colors and rules, is in [GetSoftwareOS/branding](https://github.com/GetSoftwareOS/branding). Change a picture there first, then copy it here unchanged.

| File | Used for |
| --- | --- |
| `boot/plymouth-full-256.png` | The start picture. Made with `rsvg-convert -w 256` from `variants/SoftwareOS-Full-DarkBG.svg` |
| `boot/plymouth-S-128.png` | The start picture of a PC whose firmware has no logo |
| `console/*.pbm` | The logo and signs of the text screens, one file for each size of letters. Their source is `softwareos-console.svg` |
| `desktop/hicolor/scalable/apps/softwareos.svg` | The icon of a window whose program brings none |
| `master/SoftwareOS-Full.svg`, `variants/SoftwareOS-Full-DarkBG.svg` | The README on light and dark pages |

The [builder](../../build/image.py) copies the pictures into the image. The [branding policy](../../TRADEMARKS.md) says what you may do with them.

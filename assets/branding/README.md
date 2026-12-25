<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# SoftwareOS logo assets

Full groups the blue S and outlined wordmark. S uses a square canvas with clear space for the standalone emblem. The vector paths are a close redraw of the first concept. No fonts required. The selected production colors are #0808FF and #0B0B10. Keep the supplied proportions.

- [master](master/) contains transparent SVG originals. Export fresh sizes from these files.
- [png](png/) contains transparent sizes labeled by width in pixels, plus opaque white-background JPEGs.
- [variants](variants/) includes one-color versions and a lighter blue #8094FF with white lettering for dark surfaces.
- [print](print/) includes outlined PDF and EPS artwork in RGB. Ask your printer for the correct CMYK profile.
- [desktop/hicolor](desktop/hicolor/) mirrors the Linux icon theme directory under /usr/share/icons. Package the contents there and reference Icon=softwareos in a desktop entry. The symbolic icon supports recoloring by compatible shells. Use the ICO for Windows and the ICNS for macOS.
- [boot](boot/) holds the two pictures of the start screen, `plymouth-full-256.png` and `plymouth-S-128.png`. The [builder](../../build/image.py) copies them into the image. The first one is `rsvg-convert -w 256` of the full logo for dark surfaces. The folder also includes larger transparent PNGs, a black-backed 24-bit BMP for compatible splash tools, an XPM and an opaque 1080p GRUB background. Keep menu text clear of the center logo. Boot managers require their own theme or configuration. No firmware modifications are required.
- [web](web/) contains a scalable favicon, multi-resolution ICO, Apple touch icon, 192 and 512 px PNGs and lossless WebP files.
- [legacy](legacy/) preserves the earlier PNG and its license notice.

See [SoftwareOS branding policy](../../TRADEMARKS.md) for permitted uses.

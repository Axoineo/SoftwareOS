<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Third-party software and notices

At the initial audit (Git revision 4547b3b plus the local planning kit), no vendored dependency source, packaged applications or ISO was present. The Python checks import only standard library modules. These references describe tools and proposed packages. They grant no permission to redistribute a particular build.

## Arch packages and build inputs

The [B02 lock](locks/arch-x86_64.json) records each package's base, version, architecture, reported licenses, signing fingerprint and hashes. Combine the top-level archive URL, repository name, `os/x86_64/` and filename to retrieve a binary. The `live` flag records installed package membership. Builder tools can also contribute files to the medium, including GRUB boot code. Inspect the complete ISO before distribution.

The [worker](build/worker.sh) and the [live profile](profiles/live/) are SoftwareOS's own. They edit no program and copy nothing from Archiso or its examples. Three parts of the medium come from packages that the running system does not have. The loaders are GRUB, GPL-3.0-or-later. The start file contains mkinitcpio's first program, GPL-2.0-only, and its BusyBox. License notices that a package keeps among its documentation stay in the image, although the rest of the documentation is left out. Retain the upstream licenses and source, local modifications, build scripts, corresponding sources and any required notices for distributed components. Reported package metadata is only the starting point for that review.

## H01 graphics firmware

The private physical test profile adds these packages from the 16 December snapshot. Each is version `20261124-1`. The [lock](locks/arch-x86_64.json) records the package digests, signing fingerprints and license labels. Keep [upstream firmware](https://gitlab.com/kernel-firmware/linux-firmware) and notices intact. The `LicenseRef` labels below refer to the terms supplied with those packages.

| Arch package | Declared terms |
| --- | --- |
| linux-firmware-whence | LicenseRef-WHENCE |
| linux-firmware-intel | LicenseRef-WHENCE, Apache-2.0, GPL-2.0-only, LicenseRef-intel |
| linux-firmware-amdgpu | LicenseRef-WHENCE, LicenseRef-amdgpu, MIT |
| linux-firmware-radeon | LicenseRef-WHENCE, LicenseRef-radeon |
| linux-firmware-nvidia | LicenseRef-WHENCE, LicenseRef-nvidia |

Match each file to `/usr/share/licenses/linux-firmware-whence/WHENCE` and the corresponding notices under `/usr/share/licenses/<package>/`. Vendor packages may also include firmware for other devices. The ISO audit checks the presence of all listed notices. Before public distribution, review each file's redistribution terms and any corresponding source obligations, including copies in the initramfs. No distribution approval follows from the package labels or a passing test.

## G01 graphics check

The [package lock](locks/arch-x86_64.json) contains the complete graphics package selection and exact versions. The GTK test window links dynamically to the system libraries. The supervisor starts labwc as a separate process. Retain all package notices in the image and corresponding source review.

| Component | Use | Declared Arch terms |
| --- | --- | --- |
| labwc | Wayland compositor | GPL-2.0-only |
| wlroots0.20, wayland, seatd, libinput, pixman, libliftoff, xcb-util-errors | Display, input, seat and rendering libraries | MIT |
| libsfdo | Desktop directory handling | BSD-2-Clause |
| gtk3, glib2 | Test window | LGPL-2.1-or-later |
| ttf-dejavu | Test font | Custom terms in `/usr/share/licenses/ttf-dejavu/LICENSE` |

## Sound and terminal

| Component | Use | Declared Arch terms |
| --- | --- | --- |
| pipewire, wireplumber, webrtc-audio-processing-1 | Sound service, choice of the outputs | MIT, LGPL-2.1-or-later and BSD-3-Clause |
| libpulse, alsa-lib, alsa-ucm-conf, alsa-topology-conf, alsa-card-profiles | The interface that applications use, and descriptions of the sound cards | LGPL-2.1-or-later and BSD |
| sof-firmware | Firmware for the sound chips of many laptops | BSD-3-Clause and ISC |
| libfdk-aac, libldac, libfreeaptx, liblc3, sbc, lame, opus and other libraries | Sound formats that PipeWire's package needs | `LicenseRef-Fraunhofer` for libfdk-aac, otherwise Apache-2.0, LGPL, BSD and GPL-2.0-or-later |
| foot, fcft, libutf8proc | Terminal of the start screen | MIT. [Debian's review](https://metadata.ftp-master.debian.org/changelogs/main/f/foot/unstable_copyright) names CC-BY-SA-4.0 for foot's icon |
| grep, gawk, diffutils | Commands for the terminal | GPL-3.0-or-later |

SoftwareOS plays through a cable or the display only. The formats for Bluetooth devices come with PipeWire's package and have no use here yet. Review the terms of libfdk-aac, which also speak of patents, before a public release or leave it out then.

## Start picture

| Component | Use | Declared Arch terms |
| --- | --- | --- |
| plymouth | Picture while the system starts and stops | GPL-2.0-or-later |

The [builder](build/image.py) copies the loading circle and three small pictures from the package's `spinner` theme into [SoftwareOS's own theme](profiles/live/system/usr/share/plymouth/themes/softwareos/softwareos.plymouth). They keep Plymouth's terms. Both logos in the theme are [SoftwareOS artwork](assets/branding/README.md). The PC maker's logo comes from the PC's firmware at every start and is not part of the image.

## Application packages

The default development profile installs both example applications. The Blender manifest adds libdecor (MIT) for Wayland. The Arch Blender package records Apache-2.0, BSD-2-Clause, BSD-3-Clause, GPL-2.0-or-later, GPL-3.0-or-later, LGPL-2.1-or-later, MIT, MPL-2.0 and Zlib for its components.

Before sharing any image, review the actual files and notices for the selected dependency tree. In particular, this lock includes Intel oneAPI packages marked `LicenseRef-Intel-EULA-Developer-Tools` or `LicenseRef-Intel-Simplified`, Qt binding packages with multiple declared terms, and libraries with custom license metadata. Record the redistribution basis and required notices for each component or remove it from the release build. These checks remain open.

## Rust catalog dependencies

[Cargo.lock](Cargo.lock) records exact versions, registries and archive checksums. The following declarations come from the locked crates' package manifests. The catalog enables TOML parsing with the standard library and Serde. Run `cargo tree --locked --offline -p softwareos-catalog` after setup to confirm the active tree.

| Use | Crates | Declared terms |
| --- | --- | --- |
| Direct parser | toml | MIT OR Apache-2.0 |
| Active dependencies | serde_core, serde_spanned, toml_datetime, toml_parser | MIT OR Apache-2.0 |
| Active dependency | winnow | MIT |
| Additional locked dependencies outside the current Linux build tree | equivalent, hashbrown, indexmap, proc-macro2, quote, serde_derive, syn, toml_writer | MIT OR Apache-2.0 |
| Additional locked dependency | unicode-ident | (MIT OR Apache-2.0) AND Unicode-3.0 |

No crate source is vendored. Before shipping a linked runtime, collect the selected upstream license texts, copyright notices and any applicable NOTICE files from the exact source archives. Preserve applicable Unicode notices. Include the matching build inputs and sources in the distribution review.

## Tools and planned applications

| Component | Use | Upstream terms |
| --- | --- | --- |
| [GNU Make](https://www.gnu.org/software/make/) | Development command interface | GPL-3.0-or-later |
| [Rust](https://github.com/rust-lang/rust/tree/1.93.0) and [Cargo](https://github.com/rust-lang/cargo) | Workspace toolchain, rustfmt and Clippy | MIT OR Apache-2.0, individual component notices apply |
| [CPython](https://docs.python.org/3/license.html) | Planning checks, tests and D02 installer guest | PSF-2.0 with additional notices for included components |
| GNU cpio and GNU binutils | D02 worker archive construction and section extraction | Arch declares GPL-3.0-or-later for cpio. Binutils includes GPL-2.0-or-later, GPL-3.0-or-later, LGPL-2.0-or-later, LGPL-3.0-or-later, GFDL-1.3 and FSFAP components. |
| mkinitcpio-busybox | Start file of the live image and temporary D02 guest initramfs | The [Arch lock](locks/arch-x86_64.json) declares GPL without a version. Review the exact BusyBox source, configuration and notices before distributing any copy. |
| [REUSE CLI](https://github.com/fsfe/reuse-tool) | CI and local checks | GPL-3.0-or-later for the CLI. The 6.3.0 package also declares Apache-2.0, CC0-1.0 and CC-BY-SA-4.0 |
| [actions/checkout](https://github.com/actions/checkout/blob/main/LICENSE) | CI checkout | MIT |
| [Blender](https://www.blender.org/about/license/) | A01 live workflow and optional P01 background render | GPL-3.0-or-later for Blender as a whole, component terms vary |
| [Wireshark](https://www.wireshark.org/docs/wsug_html_chunked/ChIntroLicense.html) | A02 offline analysis | GPL-2.0-or-later, review bundled libraries separately |
| TShark from Arch wireshark-cli | Optional offline P01 verification | TShark 5.0.0 reports GPL-2.0-or-later. The Arch 5.0.0-1 package declares GPL-2.0-only. Reconcile the package and component notices before redistribution. |
| [GRUB](https://www.gnu.org/software/grub/) | Loaders of the live image | GPL-3.0-or-later |
| [libisoburn](https://www.libburnia-project.org/) with xorriso, dosfstools | File systems of the live medium | GPL-2.0-or-later for libisoburn, GPL-3.0-or-later for dosfstools |
| Bubblewrap, erofs-utils and mkinitcpio | Live start file and system image, D01 isolated initramfs and root extraction | LGPL-2.1-or-later for Bubblewrap, Apache-2.0 and GPL-2.0-or-later for erofs-utils, GPL-2.0-only for mkinitcpio |
| util-linux, e2fsprogs, cryptsetup and mtools | GPT, ext4, dm-verity and EFI filesystem tools | util-linux carries component-specific GPL, LGPL, BSD, ISC and public domain terms. e2fsprogs carries GPL, LGPL and MIT terms. Arch declares GPL-2.0-or-later for cryptsetup and GPL-3.0-or-later for mtools. |
| systemd-ukify, OpenSSL and sbsigntools | Worker-only UKI assembly and disposable test signatures | LGPL-2.1-or-later, Apache-2.0 and GPL-3.0-or-later respectively |
| systemd-boot, EFI stub and systemd initramfs components | D01 development disk | From the [locked systemd package](locks/arch-x86_64.json). It declares LGPL-2.1-or-later, CC0-1.0, GPL-2.0-or-later and MIT-0. Retain component-specific notices and account for all copies on the EFI partition and in the initramfs. |
| shadow, pam, pambase and libxcrypt | D03 guest enrollment and login using existing [locked packages](locks/arch-x86_64.json) and util-linux | The lock records 0BSD and BSD-3-Clause for shadow, GPL-2.0-only for pam, GPL-3.0-or-later for pambase and the unversioned label LGPL for libxcrypt. Preserve component notices and verify the precise upstream terms before distribution. |
| [Tesseract](https://github.com/tesseract-ocr/tesseract) and [English model](https://github.com/tesseract-ocr/tessdata) | Host-only recognition of VM screenshots | Arch packages report Apache. Preserve model and tool notices if redistributed. |
| [QEMU](https://www.qemu.org/) | Disposable VM tests | GPL-2.0-only and component-specific licenses, including GPL-2.0-or-later, LGPL, BSD and MIT |
| [EDK II OVMF](https://github.com/tianocore/edk2) | UEFI firmware and variable template | Arch package lists BSD-2-Clause-Patent, Apache-2.0 and MIT |
| [Linux kernel](https://docs.kernel.org/process/license-rules.html) | Live and installed images | GPL-2.0-only with file-specific terms and syscall exception where indicated |

Arch Linux packages have individual terms. See [Arch policies](https://terms.archlinux.org/). Remote badges and links in the README are external references. Review any assets before caching or bundling them.

For each import record its path, exact version or revision, origin, digest, holders, SPDX expression, local changes, notice locations and corresponding source here or in a linked manifest. Preserve upstream headers, COPYING, NOTICE, exceptions and attribution files. Include required texts in LICENSES and ship notices with the relevant artifacts. Follow the [release checklist](docs/RELEASING.md).

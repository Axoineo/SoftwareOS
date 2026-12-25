#!/usr/bin/env bash
# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

# Only run in the private root created by isolate.sh. Both keyrings are on tmpfs.
set -euo pipefail
[[ $EUID == 0 && $$ == 1 && -d /packages && -f /profile/pacman.conf ]]
cd /work
ldconfig
systemd-sysusers alpm.conf
pacman-key --init
pacman-key --populate archlinux
export GNUPGHOME=/tmp/repository-key
mkdir -m700 "$GNUPGHOME"
gpg --batch --pinentry-mode loopback --passphrase '' --quick-generate-key \
    'SoftwareOS disposable build <build@softwareos.invalid>' ed25519 sign 0
key=$(gpg --batch --with-colons --list-secret-keys | awk -F: '$1=="fpr" {print $10}')
mkdir /work/out
gpg --batch --export "$key" > /work/out/repository.gpg
pacman-key --add /work/out/repository.gpg
pacman-key --lsign-key "$key"
cd /packages
repo-add --quiet --include-sigs --sign --key "$key" softwareos.db.tar.gz ./*.pkg.tar.zst
gpgv --keyring /work/out/repository.gpg softwareos.db.tar.gz.sig softwareos.db.tar.gz
cp softwareos.db.tar.gz{,.sig} /work/out/
unset GNUPGHOME

# These two edits change only the unpacked builder, never the signed packages.
# pacstrap normally picks devtmpfs for UID 0. Use its user-namespace mounts here too.
grep -qx '  setup=chroot_setup' /usr/bin/pacstrap
sed -i 's/^  setup=chroot_setup$/  setup=unshare_setup/' /usr/bin/pacstrap
# GRUB's configfile clears the PC maker's logo, and a second Esc leaves its menu for a
# command line. With source the logo stays until the start picture, and the menu open.
grep -qFx '    configfile "(${ARCHISO_HINT})/boot/grub/grub.cfg"' /usr/bin/mkarchiso
sed -i 's|^    configfile \("(${ARCHISO_HINT})/boot/grub/grub.cfg"\)$|    source \1|' /usr/bin/mkarchiso

cd /work
export SOURCE_DATE_EPOCH="$1"
mkarchiso -v -r -w /work/tree -o /work/out /profile

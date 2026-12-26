#!/usr/bin/env bash
# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

# Make the image: install the packages, build the start file, write the medium. Only run in the
# private root created by isolate.sh. Both keyrings are on tmpfs. image.py has already put
# SoftwareOS's own files into /work/system.
set -euo pipefail
[[ $EUID == 0 && $$ == 1 && -d /packages && -f /profile/pacman.conf && -d /work/system ]]
name=$2       # Of the image, softwareos or the private test image
compression=("${@:3}")
version=$(date --date="@$1" +%Y.%m.%d)
system=/work/system
medium=/work/medium
out=/work/out
mkdir -p /work/database "$out" "$medium/softwareos" "$medium/boot/grub" "$medium/EFI/BOOT"

# Sign a repository of exactly the reviewed packages with a key that lives for this build only.
ldconfig
systemd-sysusers alpm.conf
pacman-key --init
pacman-key --populate archlinux
export GNUPGHOME=/tmp/repository-key
mkdir -m700 "$GNUPGHOME"
gpg --batch --pinentry-mode loopback --passphrase '' --quick-generate-key \
    'SoftwareOS disposable build <build@softwareos.invalid>' ed25519 sign 0
key=$(gpg --batch --with-colons --list-secret-keys | awk -F: '$1=="fpr" {print $10}')
gpg --batch --export "$key" > "$out/repository.gpg"
pacman-key --add "$out/repository.gpg"
pacman-key --lsign-key "$key"
cd /packages
repo-add --quiet --include-sigs --sign --key "$key" softwareos.db.tar.gz ./*.pkg.tar.zst
gpgv --keyring "$out/repository.gpg" softwareos.db.tar.gz.sig softwareos.db.tar.gz
cp softwareos.db.tar.gz{,.sig} "$out"
unset GNUPGHOME
cd /work
export SOURCE_DATE_EPOCH=$1

# The package manager and its records stay outside the system. The packages' own scripts run
# inside. They need the kernel's file systems there and four programs that the system gets later
# or never. The builder's /run, which holds them, is visible inside for that time.
install -D -t /run/scripts /usr/bin/{find,grep,sed,vercmp}
install -d -m 0555 "$system"/{proc,sys}
install -d -m 1777 "$system/tmp"
install -d "$system"/{dev,run}
for folder in dev proc run sys tmp; do
    mount --rbind "/$folder" "$system/$folder"
done
mapfile -t packages < /profile/packages
# The kernel package asks for a tool that makes start files. Only this builder has one.
PATH=$PATH:/run/scripts pacman --sync --refresh --noconfirm --config /profile/pacman.conf \
    --root "$system" --dbpath /work/database --cachedir /packages --logfile /work/pacman.log \
    --assume-installed initramfs=1 "${packages[@]}"
umount --recursive "$system"/{dev,proc,run,sys,tmp}
# The package manager goes on when a script misses a program. The image must not.
if grep -F 'command not found' /work/pacman.log; then exit 1; fi

# What the packages leave behind and a finished system does not need
/drop-privileges.sh "$system"
rm -rf "$system/usr/share/libalpm"
find "$system/etc" -name '*.pacnew' -delete
find "$system/var/log" -type f -delete
find "$system"/{boot,var/tmp} -mindepth 1 -delete

# What the system says about itself
pacman --query --dbpath /work/database > "$out/pkglist.x86_64.txt"
install -m 0644 "$out/pkglist.x86_64.txt" "$system/usr/share/softwareos/packages"
bsdtar --zstd -cf "$out/database.tar.zst" -C /work/database local
printf 'IMAGE_ID=%s\nIMAGE_VERSION=%s\n' "$name" "$version" >> "$system/etc/os-release"
# Every start is a first start and makes a new number.
rm -f "$system/etc/machine-id"
install -m 0444 <(echo uninitialized) "$system/etc/machine-id"
# A PC with a wrong clock starts at this date at the earliest.
touch --date="@$1" "$system/usr/lib/clock-epoch"
install -d -m 0750 -o 1000 -g 1000 "$system/home/live"
# The image already has the library cache and the log catalog. Without these two marks of
# systemd-update-done(8), newer than /usr, every start builds both again from the slow stick.
touch "$system"/{etc,var}/.updated

# The start file has its programs from this root and the picture from the system.
for folder in etc/plymouth usr/share/plymouth; do
    mount --bind "$system/$folder" "/$folder"
done
kernel=("$system"/usr/lib/modules/*)
install -m 0644 "${kernel[0]}/vmlinuz" "$medium/softwareos/vmlinuz"
mkinitcpio -n --nopost -t /tmp -c /profile/start/mkinitcpio.conf -D /profile/start \
    -D /usr/lib/initcpio -r "$system" -k "${kernel[0]##*/}" -g "$medium/softwareos/initrd.img"

mkfs.erofs --quiet -U 00000000-0000-0000-0000-000000000000 "${compression[@]}" -E ztailpacking \
    "$medium/softwareos/system.erofs" "$system"
# Only this namespace can delete files of other owners.
rm -rf "$system" /work/database

# One loader for ordinary PCs and one for those with a 32-bit firmware. They have only what the two
# files in profiles/live/grub use: the commands, the file systems that a stick can have, and the
# screen as the firmware left it. Nothing signs them yet, so they carry no list for shim either.
install -m 0644 /profile/grub/grub.cfg "$medium/boot/grub/grub.cfg"
modules="all_video configfile echo efifwsetup exfat ext2 fat halt iso9660 linux normal ntfs part_gpt \
part_msdos probe reboot regexp search serial sleep terminal"
for loader in x86_64-efi:BOOTx64 i386-efi:BOOTIA32; do
    grub-mkstandalone -O "${loader%:*}" --modules="$modules" --install-modules="$modules" \
        --fonts= --locales= --themes= --disable-shim-lock \
        -o "$medium/EFI/BOOT/${loader#*:}.EFI" boot/grub/grub.cfg=/profile/grub/loader.cfg
done

# The same loaders on a FAT partition, which the firmware reads. Some PCs refuse FAT file systems
# that mformat makes, so mkfs.fat makes this one, with 8 MiB to spare.
esp=/work/esp.img
kib=$(( ($(du -bcs "$medium/EFI" | awk 'END {print $1}') / 1048576 + 9) * 1024 ))
mkfs.fat -C -n SOFTWAREOS "$esp" "$kib"
mcopy -s -i "$esp" "$medium/EFI" ::/

# One file for sticks and discs. The firmware finds the FAT partition on both. Every date on it is
# the packages' day. Only a CD would need padding, and the image is too large for one.
find "$medium" -exec touch --no-dereference --date="@$SOURCE_DATE_EPOCH" {} +
xorriso -no_rc -as mkisofs -iso-level 3 -full-iso9660-filenames -joliet -joliet-long \
    -rational-rock -volid SOFTWAREOS -appid 'SoftwareOS live image' -publisher SoftwareOS \
    -preparer SoftwareOS -partition_offset 16 \
    -append_partition 2 C12A7328-F81F-11D2-BA4B-00A0C93EC93B "$esp" -appended_part_as_gpt \
    -eltorito-alt-boot -e --interval:appended_partition_2:all:: -no-emul-boot \
    -eltorito-catalog EFI/boot.cat -no-pad \
    -output "$out/$name-$version-x86_64.iso" "$medium"

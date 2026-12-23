#!/busybox sh
# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

# PID 1 in the disposable installer VM. No shell or rescue fallback.
set -eu
trap '/busybox poweroff -f' EXIT
export PATH=/usr/bin
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
modprobe -a virtio_pci virtio_blk ext4
for attempt in 1 2 3 4 5; do
    [ -b /dev/vda2 ] && [ -b /dev/vdb ] && break
    /busybox sleep 1
done
[ "$(/busybox cat /sys/block/vda/ro)" = 1 ]
/busybox mkdir -p /sysroot
mount -t ext4 -o ro,noload /dev/vda2 /sysroot
for dir in proc sys dev; do
    mount --bind "/$dir" "/sysroot/$dir"
done
mount --bind /payload /sysroot/run
if [ -f /payload/mount-test ]; then
    mount -t ext4 -o ro,noload /dev/vdb /sysroot/mnt
fi
/busybox chroot /sysroot /usr/bin/python3 -IBu /run/preview.py

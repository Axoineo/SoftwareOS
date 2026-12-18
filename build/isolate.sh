#!/usr/bin/env bash
# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

# Invoked by image.py only in a new rootless user, mount, network and PID namespace.
set -euo pipefail
[[ $EUID == 0 && $$ == 1 && -f ./worker/build.sh ]]
awk '$1==0 && $2!=0 && $3==1 {found=1} END {exit !found}' /proc/self/uid_map
mount --make-rprivate /
cd worker
mkdir -p dev proc sys run tmp work etc/pacman.d/gnupg
mount -t tmpfs -o nosuid,mode=0755 tmpfs dev
for node in null zero full random urandom tty; do
    touch "dev/$node"
    mount --bind "/dev/$node" "dev/$node"
done
mkdir dev/{pts,shm}
mount -t devpts -o newinstance,ptmxmode=0666 devpts dev/pts
ln -s pts/ptmx dev/ptmx
ln -s /proc/self/fd dev/fd
ln -s /proc/self/fd/0 dev/stdin
ln -s /proc/self/fd/1 dev/stdout
ln -s /proc/self/fd/2 dev/stderr
mount -t proc -o nosuid,nodev,noexec proc proc
mount -t sysfs -o ro,nosuid,nodev,noexec sysfs sys
mount -t tmpfs -o nosuid,nodev tmpfs run
mount -t tmpfs -o nosuid,nodev tmpfs tmp
mount -t tmpfs -o nosuid,nodev,mode=0700 tmpfs etc/pacman.d/gnupg
exec env -i PATH=/usr/bin:/usr/sbin HOME=/root LANG=C.UTF-8 TERM=dumb TZ=UTC \
    chroot . /bin/bash /build.sh "$1"

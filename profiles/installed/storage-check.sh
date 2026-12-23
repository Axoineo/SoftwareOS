#!/usr/bin/bash
# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

set -eu
test "$(id -u)" = 1000
findmnt -n -M / -S /dev/mapper/root -t ext4 -O ro
findmnt -n -M /var -t ext4 -O rw
findmnt -n -M /home -t ext4 -O rw
test "$(stat -c %d /home)" != "$(stat -c %d /var)"
test "$(cat /sys/class/block/dm-0/dm/name)" = root
[[ $(cat /sys/class/block/dm-0/dm/uuid) == CRYPT-VERITY-* ]]
file=$(mktemp /home/live/storage-check.XXXXXXXX)
printf 'SoftwareOS\n' > "$file"
sync "$file"
test "$(cat "$file")" = SoftwareOS
rm -- "$file"
echo 'SoftwareOS D01 PASS verified root ro, state rw, home rw uid=1000'

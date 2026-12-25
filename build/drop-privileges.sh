#!/bin/sh
# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

# Remove set-user-ID bits, set-group-ID bits and file capabilities from every program below the
# folder $1, whichever package brought them. The live session needs none of them. The image audit
# rejects any that are left.
set -eu
root=${1:?}
for dir in "$root/usr" "$root/opt"; do
    [ -d "$dir" ] || continue
    find "$dir" -xdev -type f -perm /6000 -exec chmod ug-s {} +
    # getcap prints "path capabilities". Paths may contain spaces, capabilities do not.
    getcap -r "$dir" 2>/dev/null | while IFS= read -r line; do
        path=${line% *}
        setcap -r "$path"
        echo "removed file capabilities from ${path#"$root"}"
    done
done

#!/usr/bin/env bash
# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later
# shellcheck disable=SC2034

# The live image as mkarchiso builds it. SOURCE_DATE_EPOCH is the day of the package snapshot.
iso_name="softwareos"
iso_label="SOS_$(date --date="@$SOURCE_DATE_EPOCH" +%Y%m%d)"
iso_version="$(date --date="@$SOURCE_DATE_EPOCH" +%Y.%m.%d)"
iso_publisher="SoftwareOS"
iso_application="SoftwareOS development live image"
# The folder on the medium that holds the system, at most eight characters
install_dir="sos"
bootmodes=('uefi.grub')
pacman_conf="pacman.conf"
airootfs_image_type="erofs"
airootfs_image_tool_options=('-zlzma,109' -E 'ztailpacking')
file_permissions=(
  ["/etc/gshadow"]="0:0:400"
  ["/etc/shadow"]="0:0:400"
  ["/usr/lib/softwareos/drop-capabilities"]="0:0:755"
  ["/usr/lib/softwareos/recovery"]="0:0:755"
)

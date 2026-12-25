<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Live settings on an installed disk

**24 December 2026** · Prepared by Opus for I02 "Validate installed preview" from `62e2243`. The installed root is the audited live root with the changes made by `configure()` in [`build/installed.py`](../../build/installed.py). I02 compares the installed and live systems, and this page covers their settings. Package comparison is separate. It qualifies nothing. Three of its four gaps were closed the same day on `i02/installed-fixes`, see the [handoff](../handoffs/I02-installed-fixes.md).

[`test_installed_settings.py`](../../tests/build/test_installed_settings.py) stages the real live profile, configures both installed variants and compares the result with the two tables below. A new live file or a new change in `configure()` fails the test until this page lists it.

## Live files

Every file in [`profiles/live/airootfs`](../../profiles/live/airootfs). "Kept" means byte for byte.

| Live file | Installed | Effect on an installed disk |
| --- | --- | --- |
| `/etc/hostname` | Kept | Every installation is called `softwareos`. |
| `/etc/issue` | Kept | The login screen shows the name and terminal. |
| `/etc/locale.conf` | Kept | The language of messages, `C.UTF-8`. |
| `/etc/os-release` | Kept | The system calls itself SoftwareOS. The boot file carries a copy, as systemd expects. |
| `/etc/initcpio/hooks/softwareos-recovery` | Kept | Unused. The installed boot image has its own [hooks](../../profiles/installed/mkinitcpio.conf) and no restart prompt. |
| `/etc/initcpio/install/plymouth` | Kept | Unused, as above. An installed disk has no start picture yet. |
| `/etc/initcpio/install/softwareos-recovery` | Kept | Unused, as above. |
| `/etc/mkinitcpio.conf.d/archiso.conf` | Removed | Right. The live hooks look for boot media. |
| `/etc/pacman.d/hooks/90-softwareos-privileges.hook` | Kept | Already applied to every file. The root is read-only, so no package changes later. |
| `/etc/pacman.d/hooks/91-softwareos-capabilities.hook` | Kept | As above. |
| `/etc/plymouth/plymouthd.conf` | Kept | Unused. `plymouth.enable=0` on the command line turns the start picture off. |
| `/etc/sysctl.d/60-softwareos.conf` | Kept | Right. The same kernel restrictions apply. |
| `/etc/systemd/coredump.conf.d/softwareos.conf` | Kept | Right. A crash never saves process memory, which matters more on a disk that persists. |
| `/etc/systemd/journald.conf.d/softwareos.conf` | Kept | **Decide.** The journal stays in memory, so no log survives a restart. See [gap 3](#gaps-for-review). |
| `/etc/systemd/logind.conf.d/softwareos.conf` | Kept | Right. It leaves tty1 as the only console, so tty1 must always return. |
| `/etc/systemd/system-preset/00-softwareos.preset` | Kept | Unused at boot. An empty machine ID file does not count as a first boot. Units enabled in the live root stay enabled. |
| `/etc/systemd/system/emergency.service.d/recovery.conf` | Kept | Right. It shows a restart prompt and no shell. |
| `/etc/systemd/system/getty@tty1.service.d/selector.conf` | Removed | Right. It holds the automatic login. `login.conf` below repeats its restart policy. |
| `/etc/systemd/system/rescue.service.d/recovery.conf` | Kept | As for emergency mode. |
| `/usr/lib/softwareos/drop-capabilities` | Kept | Used only by the package hook. |
| `/usr/lib/softwareos/recovery` | Kept | Right. Its text is true on both systems. |
| `/usr/lib/systemd/system/plymouth-quit.service.d/softwareos.conf` | Kept | Off by the same option. |
| `/usr/lib/systemd/system/softwareos-slow-start.service` | Kept | Unused without a start picture. |
| `/usr/lib/systemd/system/softwareos-slow-start.timer` | Kept | Off by the same option. |
| `/usr/lib/systemd/system/sysinit.target.wants/softwareos-slow-start.timer` | Kept | As above. |
| `/usr/share/plymouth/themes/softwareos/softwareos.plymouth` | Kept | Unused without a start picture. The builder adds the pictures beside it. |

The builder's masks are not files in the profile. All masked units and generators in [`build/image.py`](../../build/image.py) stay masked in both variants, and `cloud-init.disabled` stays. So do the two empty `.updated` marks, which say that the image already has its library cache and its log catalog. An installed disk needs only the one in `/var`, because its `/etc` is read-only.

## Changes on the installed root

"Login" is the D03 disk from `make login-image`. "Storage check" is the D01 disk from `make image`.

| Path | Login | Storage check | Purpose |
| --- | --- | --- | --- |
| `/etc/fstab` | Changed | Changed | Read-only verified root, separate `/var` and `/home` with a check before each mount, 256 MiB `/tmp`. Login also mounts the package database read-only. |
| `/etc/machine-id` | Changed | Changed | Empty. The login disk takes its ID from the firmware. |
| `/etc/mkinitcpio.conf.d/archiso.conf` | Removed | Removed | No live boot hooks |
| `/etc/passwd` | Changed | — | The login shell and account name |
| `/etc/shells` | Changed | — | Lists the login shell |
| `/etc/systemd/system/console-getty.service` | Added | Added | Mask |
| `/etc/systemd/system/serial-getty@.service` | Added | Added | Mask |
| `/etc/systemd/system/getty@.service` | — | Added | Mask. This disk has no login. |
| `/etc/systemd/system/getty.target.wants/getty@tty1.service` | — | Removed | No login |
| `/etc/systemd/system/getty@tty1.service.d/selector.conf` | Removed | Removed | No automatic login |
| `/etc/systemd/system/getty@tty1.service.d/login.conf` | Added | — | Login waits for the identity service and always returns |
| `/etc/systemd/system/softwareos-identity.service` | Added | — | First-boot account |
| `/etc/systemd/system/softwareos-storage-check.service` | — | Added | Storage probe, then power off |
| `/etc/systemd/system/multi-user.target.wants/softwareos-storage-check.service` | — | Added | Starts the probe |
| `/usr/bin/softwareos-selector` | Changed | — | Built from the matching checkout |
| `/usr/lib/softwareos/state/identity.py` | Added | — | First-boot account |
| `/usr/lib/softwareos/state/login.py` | Added | — | Login shell |
| `/usr/lib/softwareos/state/preferences.py` | Added | — | Preference store |
| `/usr/lib/softwareos/storage-check.sh` | — | Added | Storage probe |

`filesystems()` later moves `/var`, `/home` and the package database. [D01](../adr/0008.md) and [D03](../adr/0010.md) describe that step, and it is outside this test.

## Gaps for review

1. **Closed: the only console could end.** The live tty1 has no restart limit and waits two seconds between restarts, so that, as [ADR 0006](../adr/0006.md) says, "The selector returns even after repeated exits." The installed disk lost both settings together with automatic login, so six quick presses of Ctrl+D ended its only login until a restart. `login.conf` now repeats them.
2. **Closed: the restart prompt described the live system.** It said "No disk was changed", which is wrong once `/var` has been mounted. Both systems now show "Unsaved work is lost on restart."
3. **Open: no log survives a restart.** The volatile journal keeps projects and captures out of logs, which was the reason for it on the live system. On an installed disk it also removes every trace of a failed boot. A small persistent journal is a privacy decision for the maintainer.
4. **Closed: failure messages went only to the serial port.** The command line named only `ttyS0`, which most PCs do not have. It now names no console, so the kernel, systemd and the restart prompt use the screen. A good start stays quiet. The boot image also gained the drivers for NVMe, USB and eMMC disks and for RAID controllers. The kernel itself has those for virtio and SATA. No physical disk has been tried.

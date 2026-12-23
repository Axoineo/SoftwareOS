<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Live settings on an installed disk

**24 December 2026** · Prepared by Opus for I02 "Validate installed preview" from `62e2243`. The installed root is the audited live root with the changes made by `configure()` in [`build/installed.py`](../../build/installed.py). I02 compares the installed and live systems, and this page covers their settings. Package comparison is separate. It qualifies nothing.

[`test_installed_settings.py`](../../tests/build/test_installed_settings.py) stages the real live profile, configures both installed variants and compares the result with the two tables below. A new live file or a new change in `configure()` fails the test until this page lists it.

## Live files

Every file in [`profiles/live/airootfs`](../../profiles/live/airootfs). "Kept" means byte for byte.

| Live file | Installed | Effect on an installed disk |
| --- | --- | --- |
| `/etc/hostname` | Kept | Every installation is called `softwareos`. |
| `/etc/issue` | Kept | The login screen shows the name, kernel version and terminal. |
| `/etc/initcpio/hooks/softwareos-recovery` | Kept | Unused. The installed boot image has its own [hooks](../../profiles/installed/mkinitcpio.conf) and no restart prompt. |
| `/etc/initcpio/install/softwareos-recovery` | Kept | Unused, as above. |
| `/etc/mkinitcpio.conf.d/archiso.conf` | Removed | Right. The live hooks look for boot media. |
| `/etc/pacman.d/hooks/90-softwareos-privileges.hook` | Kept | Already applied to every file. The root is read-only, so no package changes later. |
| `/etc/pacman.d/hooks/91-softwareos-capabilities.hook` | Kept | As above. |
| `/etc/sysctl.d/60-softwareos.conf` | Kept | Right. The same kernel restrictions apply. |
| `/etc/systemd/coredump.conf.d/softwareos.conf` | Kept | Right. A crash never saves process memory, which matters more on a disk that persists. |
| `/etc/systemd/journald.conf.d/softwareos.conf` | Kept | **Decide.** The journal stays in memory, so no log survives a restart. See [gap 3](#gaps-for-review). |
| `/etc/systemd/logind.conf.d/softwareos.conf` | Kept | Right, but it leaves tty1 as the only console, so gap 1 matters more. |
| `/etc/systemd/system-preset/00-softwareos.preset` | Kept | Unused at boot. An empty machine ID file does not count as a first boot. Units enabled in the live root stay enabled. |
| `/etc/systemd/system/emergency.service.d/recovery.conf` | Kept | Right to show no shell. The prompt itself is **wrong**, see gap 2. |
| `/etc/systemd/system/getty@tty1.service.d/selector.conf` | Removed | Right to drop automatic login. Its restart policy is **lost** with it, see gap 1. |
| `/etc/systemd/system/rescue.service.d/recovery.conf` | Kept | As for emergency mode. |
| `/usr/lib/softwareos/drop-capabilities` | Kept | Used only by the package hook. |
| `/usr/lib/softwareos/recovery` | Kept | **Wrong** text for an installed system, see gap 2. |

The builder's masks are not files in the profile. All masked units and generators in [`build/image.py`](../../build/image.py) stay masked in both variants, and `cloud-init.disabled` stays.

## Changes on the installed root

"Login" is the D03 disk from `make login-image`. "Storage check" is the D01 disk from `make image`.

| Path | Login | Storage check | Purpose |
| --- | --- | --- | --- |
| `/etc/fstab` | Changed | Changed | Read-only verified root, separate `/var` and `/home`, 256 MiB `/tmp`. Login also mounts the package database read-only. |
| `/etc/machine-id` | Changed | Changed | Empty. The login disk takes its ID from the firmware. |
| `/etc/mkinitcpio.conf.d/archiso.conf` | Removed | Removed | No live boot hooks |
| `/etc/passwd` | Changed | — | The login shell and account name |
| `/etc/shells` | Changed | — | Lists the login shell |
| `/etc/systemd/system/console-getty.service` | Added | Added | Mask |
| `/etc/systemd/system/serial-getty@.service` | Added | Added | Mask |
| `/etc/systemd/system/getty@.service` | — | Added | Mask. This disk has no login. |
| `/etc/systemd/system/getty.target.wants/getty@tty1.service` | — | Removed | No login |
| `/etc/systemd/system/getty@tty1.service.d/selector.conf` | Removed | Removed | No automatic login |
| `/etc/systemd/system/getty@tty1.service.d/login.conf` | Added | — | Login waits for the identity service |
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

1. **The only console can end.** The live tty1 has no restart limit and waits two seconds between restarts, so that, as [ADR 0006](../adr/0006.md) says, "The selector returns even after repeated exits." Both settings are in the file that holds the automatic login, so the installed disk loses them. systemd's defaults then stop tty1 at the sixth exit within ten seconds. Six quick presses of Ctrl+D at the login prompt are enough, because each one ends `agetty` at once. There is no other console, so only a restart brings the login back. The expected failure `test_installed_tty1_always_returns` covers it.
2. **The restart prompt describes the live system.** When `/var` or `/home` cannot be mounted, the installed system enters emergency mode and shows "Unsaved work in this live session is lost on restart. No disk was changed." An installed disk has no live session, and its files may well have changed. The expected failure `test_restart_prompt_fits_an_installed_system` covers it.
3. **No log survives a restart.** The volatile journal keeps projects and captures out of logs, which was the reason for it on the live system. On an installed disk it also removes every trace of a failed boot. A small persistent journal is a privacy decision for the maintainer.
4. **Failure messages go only to the serial port.** The installed command line has `console=ttyS0,115200n8` and no `console=tty0`. Kernel errors, the dm-verity message and the restart prompt therefore go to the serial port, not the screen, and the prompt waits there for Enter. The virtual machine tests read that port. Most PCs have none, so this must change before anyone installs on one. The boot image also contains only virtio disk drivers.

Nothing here changes the product. [The handoff](../handoffs/I02-settings.md) proposes a change for each gap.

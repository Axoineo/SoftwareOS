<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# What can go wrong on an installed disk

**27 December 2026** · I02. Every row names the test that shows it. The cases belong to [`installer.py`](../../tests/vm/installer.py), which installs, damages and repairs virtual disks and reads the screen as a person does. No real disk has been used. The [record](deployment-record.md) has the results. The matrix for the former installation is [in Git's history](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/docs/installation/recovery-matrix.md).

## While it is installed

| What happens | What a person sees | The files | Case |
| --- | --- | --- | --- |
| The disk is too small, in use or write-protected | The list says why and does not offer it | Nothing is written | `whole` |
| A wrong name is typed, or Esc | The page stays, or the list comes back | Nothing is written | `whole` |
| The chosen disk was exchanged for another one | "The disk has changed since you chose it" | Nothing is written | `places` |
| The stick is damaged | The first step finds it and names the stick | Nothing is written | Only a unit test, for a damaged description |
| The power goes while the system is copied | The disk does not start. The installation can begin again. | They stay, if the person chose to keep them | `cut` |
| Another disk is in the PC | It is never written | They stay | `whole`, `two` |

## When it starts

| What happens | What a person sees | The files | Case |
| --- | --- | --- | --- |
| The first blocks of the system are damaged | "The system on the disk is damaged", and to install it again from a stick | Not in use at that time. They stay. | `keep` |
| The boot file belongs to another system | "The disk has no system for its boot file", with the same advice | They stay | `refusals` |
| The boot files are missing | The firmware finds nothing to start | They stay | `cut` |
| A partition has errors | Nothing. The start repairs what is safe to repair. | They stay | `refusals` |
| The home partition cannot be read | The name of the service that failed, Enter to restart, and the same advice | The usual repair of ext4 brought them back. SoftwareOS has no tool for that yet. | `refusals` |
| The password file is damaged | The sign-in is named as the service that failed. Nobody gets in. | They stay | `refusals` |
| The password is forgotten | After three tries: install again from a stick, the files can stay | They stay | `whole` for the text, `keep` for the way |
| Two disks have SoftwareOS | Each starts with its own files and its own password | Never mixed | `two` |
| The disk moves to another PC | It starts there. A USB disk has to be chosen in the boot menu. | They stay | `places` |
| The screen stays black | Hold the space bar while the PC starts, and choose "SoftwareOS (safe graphics)" | They stay | The menu was looked at in a guest. No PC has needed it yet. |

## While it runs

| What happens | What a person sees | The files | Case |
| --- | --- | --- | --- |
| A block of the system is damaged later | A read error in the program that needs it. The rest goes on. | They stay | Not tested in a guest |
| The disk is full | Saving fails, and the settings say so. The next start works. | They stay | `refusals` |
| The power goes | ext4 repeats what its journal has. The last seconds can be lost. | They stay, apart from what was being written | `cut` cuts it during an installation only |
| The start screen ends | The password is asked again. Nobody gets in without it. | They stay | `whole` |
| An application fails | The start screen comes back | They stay | [`make vm-performance`](performance-run.md) |

## How to recover

Start the PC from a stick with SoftwareOS, choose "Install on a disk", then the disk, then "Install again and keep my files". The installer first checks the home partition, writes the system, the boot files and an empty `/var`, and leaves `home` alone. The next start asks for a new password. Software, its order and its pins are in `home` and stay as well (case `software`).

If the installer says that the files cannot be kept, the home partition needs a repair by hand first, with another Linux system:

```sh
# Licensed under GPL-3.0-or-later
# HOME_PARTITION is the partition with the name "home". Work on a copy if the files matter.
e2fsck -f "$HOME_PARTITION"
# Only if it does not find the file system:
e2fsck -f -b 32768 -B 4096 "$HOME_PARTITION"
```

## Open

1. **No backup.** The files are on one disk, and SoftwareOS has no way to copy them to another one yet.
2. **No second system.** `system-b` is empty until R02 to R04 bring updates. A damaged system needs a stick.
3. **A repair by hand** for a badly damaged home partition, as above.
4. **Damage inside a file** is not found. ext4 checks its own records and not what the files hold.

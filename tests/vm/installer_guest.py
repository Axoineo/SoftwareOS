# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""What a system says about itself after a start from its own disk.

Test guest only. installer.py hands this to a running guest, and it is never in an ISO.
"""
import json
import os
from pathlib import Path
import shutil
import stat
import struct

from guest_line import memory, output, serve

PERSON, HOME = 1000, Path("/home/live")
FILLER = HOME / ".test-filler"
VARIABLES = Path("/sys/firmware/efi/efivars")
BOOT_SETTINGS = "-8be4df61-93ca-11d2-aa0d-00e098032b8c"


def person(*command):
    """Run a program as the person, without any right of root."""
    return output("setpriv", f"--reuid={PERSON}", f"--regid={PERSON}", "--clear-groups",
                  "env", "-i", f"HOME={HOME}", "PATH=/usr/bin", *command)


def variable(name):
    return VARIABLES / f"{name}{BOOT_SETTINGS}"


def entries():
    """The firmware's own list of systems, the first one first: number, name and place"""
    data = variable("BootOrder").read_bytes()[4:]
    rows = []
    for low, high in zip(data[::2], data[1::2]):
        number = f"{high:02X}{low:02X}"
        text = variable(f"Boot{number}").read_bytes()[10:]
        name = text.decode("utf-16-le", "replace").split("\0")[0]
        rows.append((number, name, text[2 * len(name) + 2:].hex()))
    return rows


def mounts():
    """What the person's folders and the system lie on"""
    found = json.loads(output("findmnt", "--json", "--real", "--output",
                              "TARGET,SOURCE,FSTYPE,OPTIONS"))["filesystems"]
    rows = {}
    while found:
        row = found.pop()
        found += row.pop("children", [])
        rows[row.pop("target")] = row
    return rows


def look():
    password = Path("/var/lib/softwareos/password")
    machine = Path("/etc/machine-id").read_text().strip()
    journal = Path("/var/log/journal") / machine
    return memory() | {
        "options": Path("/proc/cmdline").read_text().split(),
        "mounts": mounts(),
        "check": output("dmsetup", "table", "softwareos").split() if
        Path("/dev/mapper/softwareos").exists() else [],
        "machine": machine,
        "failed": output("systemctl", "--failed", "--plain", "--no-legend").split("\n")[:-1],
        "firmware": entries(),
        # The last fields of the account in the running system and of the saved line
        "account": Path("/etc/shadow").read_text().split("live:")[1].split(":")[0][:3],
        "password": password.read_text().count("\n") if password.exists() else 0,
        "mode": stat.filemode(password.stat().st_mode) if password.exists() else "",
        "log": sorted(path.name for path in journal.iterdir()) if journal.exists() else [],
        "starts": len(json.loads(output("journalctl", "--list-boots", "--output=json"))),
        "version": next(line.split("=")[1] for line in
                        Path("/etc/os-release").read_text().splitlines()
                        if line.startswith("IMAGE_VERSION=")),
        "free": shutil.disk_usage(HOME).free,
        "documents": {path.name: path.read_text() for path in (HOME / "Documents").iterdir()},
    }


def preferences(*words):
    """Use the program of the start screen as the person does. Its exit code is an answer too."""
    return json.loads(person("sh", "-c", 'python3 -IB "$@" 2>/dev/null; true', "sh",
                             "/usr/lib/softwareos/preferences.py", *words))


def answer(command, *words):
    if command == "save":
        name, text = words
        person("sh", "-c", 'printf %s "$2" > "$HOME/Documents/$1"', "sh", name, text)
    elif command == "fill":
        # Leave nothing, as if the person had stored too many files.
        with FILLER.open("wb") as filler:
            while (free := os.statvfs(HOME)).f_bavail:
                size = max(1, free.f_bavail // 2) * free.f_frsize
                os.posix_fallocate(filler.fileno(), filler.seek(0, 2), size)
    elif command == "empty":
        FILLER.unlink()
    elif command == "home":
        output("mount", "-o", f"remount,{words[0]}", "/home")
    elif command == "next":
        # What a person does in the boot menu of a PC: start this entry once
        variable("BootNext").write_bytes(struct.pack("<IH", 7, int(words[0], 16)))
    elif command == "rename":
        # A stick has its number twice. Whichever name the start did not take is the usual one now.
        number = next(word.split("=")[1] for word in Path("/proc/cmdline").read_text().split()
                      if word.startswith("softwareos.medium="))
        used = output("losetup", "--noheadings", "--output", "BACK-MAJ:MIN").strip()
        rows = output("lsblk", "--list", "--noheadings", "--output", "MAJ:MIN,UUID").splitlines()
        other, = (row.split()[0] for row in rows if row.split()[1:] == [number]
                  and row.split()[0] != used)
        link = Path("/dev/disk/by-uuid") / number
        link.unlink()
        link.symlink_to(f"/dev/block/{other}")
    elif command == "leave":
        # As if the start screen and everything of the person had ended
        output("loginctl", "terminate-user", str(PERSON))
    elif command == "preferences":
        return preferences(*words)
    os.sync()
    return look()


if __name__ == "__main__":
    os.chdir(HOME if HOME.exists() else "/")
    serve(answer)

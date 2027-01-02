# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""What software from Flathub leaves in the test guest.

Test guest only. software.py hands this to a running guest, and it is never in an ISO.
"""
import os
from pathlib import Path
import shutil

from guest_line import memory, output, serve, volume

PERSON, HOME = 1000, Path("/home/live")
STORE = HOME / ".local/share/flatpak"
FILLER = HOME / ".test-filler"
# Everything that the person's session runs without an application. Its own message bus starts
# with the first sandbox. The kernel cuts long names.
SESSION = {"(sd-pam)", "dbus-broker", "dbus-broker-lau", "softwareos-sele", "systemd"}


def names(folder, pattern):
    return sorted(str(path.relative_to(folder)) for path in folder.glob(pattern))


def programs():
    """The person's programs that belong to an application or to its installation"""
    found = []
    for folder in Path("/proc").glob("[0-9]*"):
        try:
            if folder.stat().st_uid == PERSON:
                found.append((folder / "comm").read_text().strip())
        except OSError:
            pass  # It has just ended.
    return sorted(name for name in found if name not in SESSION)


def lost():
    """Loaded objects that no installed software needs"""
    if not (STORE / "repo/config").exists():
        return 0
    text = output("setpriv", f"--reuid={PERSON}", f"--regid={PERSON}", "--clear-groups", "ostree",
                  "prune", "--refs-only", "--no-prune", f"--repo={STORE}/repo")
    line = next(line for line in text.splitlines() if "unreachable" in line)
    return 0 if line.startswith("No ") else int(line.split()[-3])


def now():
    """What can be seen while a download runs"""
    return {
        "parts": names(STORE / "repo/tmp", "staging-*"),
        "programs": programs(),
        "free": shutil.disk_usage(HOME).free,
    }


def look():
    """Everything. OSTree answers only after a download has ended."""
    documents = HOME / "Documents"
    primary = HOME / ".local/share/softwareos/primary"
    software = names(STORE / "app", "*")
    slices = Path("/sys/fs/cgroup/user.slice")
    return memory() | now() | {
        "software": software,
        "libraries": names(STORE / "runtime", "*"),
        "lost": lost(),
        # The start screen asks for it only while it is installed.
        "primary": next((name for name in software if primary.read_text() == name), ""),
        # Vim keeps a copy of its own there that is no text.
        "documents": {path.name: path.read_text(errors="replace")
                      for path in documents.iterdir()},
        "scopes": sorted(path.name for path in slices.rglob("*.scope")
                         if path.name.startswith(("app-", "softwareos-"))),
    }


def fill(megabytes):
    """Leave only so much space, as if the person had stored many files."""
    size = shutil.disk_usage(HOME).free - int(megabytes) * 10**6
    with FILLER.open("wb") as filler:
        os.posix_fallocate(filler.fileno(), 0, size)


def answer(command, *words):
    if command == "volume":
        return {"volume": volume()}
    if command == "uptime":
        # A restart would begin again, and a unit that failed would stay in this list.
        return {"boot": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
                "failed": output("systemctl", "--failed", "--plain", "--no-legend").split("\n")[0],
                "jobs": output("systemctl", "list-jobs", "--plain", "--no-legend").strip(),
                "runtime": names(Path("/run/user/1000"), "softwareos-*")}
    if command == "fill":
        fill(*words)
    elif command == "empty":
        FILLER.unlink()
    elif command == "restart":
        # The console as after the next start of the PC. The software stays on the disk.
        output("systemctl", "restart", "getty@tty1.service")
    return look() if command == "look" else now()


if __name__ == "__main__":
    serve(answer)

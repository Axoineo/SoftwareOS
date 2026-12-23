# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Provision the installed VM's single local account before starting its getty."""
import getpass
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import warnings

STATE = Path("/var/lib/softwareos/account")


def password():
    # Refuse getpass's fallback to echoed input.
    warnings.simplefilter("error", getpass.GetPassWarning)
    print("SoftwareOS first boot. Choose a password for live.", flush=True)
    while True:
        first = getpass.getpass("New password: ", stream=sys.stdout)
        if len(first) < 12 or len(first.encode()) > 128 or not first.isprintable() or ":" in first:
            print("Use 12 to 128 printable characters without a colon.", flush=True)
            continue
        if first == getpass.getpass("Repeat password: ", stream=sys.stdout):
            return first
        print("Passwords differ. Try again.", flush=True)


def provision():
    if os.geteuid() or "softwareos.login" not in Path("/proc/cmdline").read_text().split():
        raise RuntimeError("installed guest only")
    if not os.path.ismount("/var") or not os.isatty(0):
        raise RuntimeError("persistent state and local console required")
    machine = Path("/etc/machine-id").read_text().strip()
    if not re.fullmatch("[0-9a-f]{32}", machine) or int(machine, 16) == 0:
        raise RuntimeError("missing machine identity")
    STATE.parent.mkdir(mode=0o700, exist_ok=True)
    if not STATE.exists():
        secret = password()
        with tempfile.TemporaryDirectory(dir="/run") as tmp:
            etc = Path(tmp) / "etc"
            etc.mkdir()
            for name in ("shadow", "passwd", "login.defs"):
                shutil.copyfile(Path("/etc") / name, etc / name)
            subprocess.run(["/usr/bin/chpasswd", "--prefix", tmp, "--crypt-method", "YESCRYPT"],
                           input=f"live:{secret}\n", text=True, check=True)
            del secret
            shadow = (etc / "shadow").read_text()
        if not re.search(r"^live:\$y\$", shadow, re.M) or not re.search(r"^root:!:", shadow, re.M):
            raise RuntimeError("invalid account configuration")
        with tempfile.TemporaryDirectory(dir=STATE.parent) as staging:
            folder = Path(staging)
            for name, data in (("shadow", shadow), ("machine-id", machine + "\n")):
                with (folder / name).open("x") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
            folder.rename(STATE)
            os.sync()
    if (STATE / "machine-id").read_text().strip() != machine:
        raise RuntimeError("VM identity changed. Restore the original VM UUID.")
    subprocess.run(["/usr/bin/mount", "--bind", "-o", "ro", STATE / "shadow", "/etc/shadow"],
                   check=True)


if __name__ == "__main__":
    os.umask(0o077)
    provision()

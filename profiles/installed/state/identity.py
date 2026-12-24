# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Provision the installed VM's single local account before starting its getty."""
import getpass
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import warnings

STATE = Path("/var/lib/softwareos/account")
FSTAB = Path("/etc/fstab")
BLOCK = Path("/sys/class/block")


def ask(prompt):
    try:
        return getpass.getpass(prompt, stream=sys.stdout)
    except EOFError:  # Ctrl+D is an empty answer.
        print(flush=True)
        time.sleep(0.5)
        return ""


def password():
    # Refuse getpass's fallback to echoed input.
    warnings.simplefilter("error", getpass.GetPassWarning)
    print("SoftwareOS first boot. Choose a password for live.", flush=True)
    while True:
        first = ask("New password: ")
        if len(first) < 12 or len(first.encode()) > 128 or not first.isprintable() or ":" in first:
            print("Use 12 to 128 printable characters without a colon.", flush=True)
            continue
        if first == ask("Repeat password: "):
            return first
        print("Passwords differ. Try again.", flush=True)


def connected_twice():
    """Disks made from one image share their partition IDs, so /var and /home could be mixed."""
    connected = "\n".join(path.read_text() for path in BLOCK.glob("*/uevent"))
    found = re.findall(r"^PARTUUID=(\S+)$", connected, re.M)
    needed = re.findall(r"^PARTUUID=(\S+) ", FSTAB.read_text(), re.M)
    return any(found.count(uuid) > 1 for uuid in needed)


def provision():
    if os.geteuid() or "softwareos.login" not in Path("/proc/cmdline").read_text().split():
        raise RuntimeError("This is not an installed system.")
    if not os.path.ismount("/var") or not os.isatty(0):
        raise RuntimeError("The account storage or the console is missing.")
    machine = Path("/etc/machine-id").read_text().strip()
    if not re.fullmatch("[0-9a-f]{32}", machine) or int(machine, 16) == 0:
        raise RuntimeError("This computer has no usable machine ID.")
    if connected_twice():
        raise RuntimeError("Another SoftwareOS disk is connected. Switch off and remove it.")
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
            raise RuntimeError("This system has no valid account settings.")
        for stale in STATE.parent.glob("tmp*"):  # An interrupted setup leaves a password hash.
            shutil.rmtree(stale)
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
        raise RuntimeError("This disk was set up on another computer.")
    subprocess.run(["/usr/bin/mount", "--bind", "-o", "ro", STATE / "shadow", "/etc/shadow"],
                   check=True)


def reason(exc):
    """One line for the screen, without the paths or arguments that some errors carry."""
    if isinstance(exc, RuntimeError):
        return str(exc)
    if isinstance(exc, OSError) and exc.strerror:
        return f"{exc.strerror}."
    return "A system command failed."


def main():
    os.umask(0o077)
    # Login needs this service, so no key may end it.
    for key in (signal.SIGINT, signal.SIGQUIT, signal.SIGTSTP):
        signal.signal(key, signal.SIG_IGN)
    try:
        provision()
    except Exception as exc:
        # The journal is lost at power-off. Only the screen can say what went wrong.
        print("\nSoftwareOS could not prepare the account on this disk.", reason(exc),
              "Your files were not changed. Press the power button to switch off.",
              sep="\n", flush=True)
        raise


if __name__ == "__main__":
    main()

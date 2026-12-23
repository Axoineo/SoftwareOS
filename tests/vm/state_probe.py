# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Maintenance probe run only inside the disconnected D02 test guest."""
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

HOME = Path("/home/live")
PREFS = HOME / ".config/softwareos/preferences.json"
MODULE = Path("/usr/lib/softwareos/state/preferences.py")


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def user(*args):
    return subprocess.run(["/usr/bin/python3", "-IB", *args], user=1000, group=1000,
                          extra_groups=[], env={"HOME": str(HOME), "PATH": "/usr/bin"},
                          capture_output=True, text=True, timeout=60)


def preferences(expected, *args):
    result = user(MODULE, *args)
    require(result.returncode == expected, f"{args[0]} returned {result.returncode}, expected {expected}")
    return json.loads(result.stdout)


def refusal(code, status):
    for args in (("ensure",), ("set", "selector.order", '"catalog"')):
        result = preferences(code, *args)
        require(result["status"] == status, f"{args[0]} missing {status}")
        order = "name" if args[0] == "ensure" else "catalog"
        require(result["preferences"]["values"]["selector.order"] == order, "wrong fallback")
    print(f"{status} ensure and set returned {code}")


def fill():
    path = Path("/home/.d03-fill")
    with path.open("xb") as stream:
        offset = 0
        while True:
            stat = os.statvfs("/home")
            count = stat.f_bavail
            if not count:
                return
            while count:
                try:
                    os.posix_fallocate(stream.fileno(), offset, count * stat.f_frsize)
                    offset += count * stat.f_frsize
                    break
                except OSError as exc:
                    if exc.errno != errno.ENOSPC:
                        raise
                    count //= 2
            else:
                raise RuntimeError("could not consume remaining ext4 blocks")


def mount(*args):
    subprocess.run(["/usr/bin/mount", *args], check=True)


def run():
    require(Path("/sys/class/dmi/id/product_name").read_text().strip() == "SoftwareOS-D02"
            and Path("/sys/block/vda/ro").read_text().strip() == "1", "expected D02 guest")
    plan = json.loads(Path("/run/plan.json").read_text())
    mount("-o", "ro,noload,nosuid,nodev", "/dev/vdb6", "/var")
    mount("-o", "rw,nosuid,nodev", "/dev/vdb7", "/home")
    try:
        machine = Path("/var/lib/softwareos/account/machine-id").read_bytes()
        require(re.fullmatch(rb"[a-f0-9]{32}\n", machine), "no saved identity")
        module = MODULE.stat()
        require(module.st_uid == module.st_gid == 0 and module.st_mode & 0o7777 == 0o644,
                "unexpected module ownership or mode")
        original = PREFS.read_bytes()
        view = preferences(0, "get")["preferences"]
        require(PREFS.stat().st_uid == 1000 and PREFS.stat().st_mode & 0o777 == 0o600,
                "preference ownership")
        require(view["values"]["selector.order"] == "name" and
                any(item.get("pinned") is True for item in view["applications"].values()),
                "menu changes missing")
        project = HOME / "example.project"
        if plan["phase"] == "save":
            require(user("-c", "import sys; open(sys.argv[1], 'x').write(sys.argv[2])",
                         project, plan["project"]).returncode == 0, "project write failed")
        else:
            require(project.read_text() == plan["project"], "project lost after reboot")
            try:
                fill()
                refusal(4, "storage-full")
            finally:
                Path("/home/.d03-fill").unlink(missing_ok=True)
            os.sync()
            mount("-o", "remount,ro", "/home")
            refusal(3, "read-only")
            mount("-o", "remount,rw", "/home")
            require(PREFS.read_bytes() == original, "failed update changed preferences")
            preferences(0, "ensure")
            preferences(0, "set", "selector.order", '"catalog"')
            require(preferences(0, "get")["preferences"]["values"]["selector.order"] == "catalog",
                    "write did not recover")
            preferences(0, "set", "selector.order", '"name"')
        require(project.stat().st_uid == 1000 and project.read_text() == plan["project"],
                "project mismatch")
    finally:
        os.sync()
        subprocess.run(["/usr/bin/umount", "/home", "/var"], check=True)
    print("STATE PASS", hashlib.sha256(machine).hexdigest())


if __name__ == "__main__":
    run()

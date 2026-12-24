# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""I02. Run the live suite of smoke.py on a private copy of an installed login disk.

    DISK=out/d03/build-XXXX/installed.raw DISK_SHA256=... ACCEL=kvm \\
        python3 -B tests/vm/installed_smoke.py

The 20 switches, the interrupted launch, the application drivers and their checks are those of
the live suite, unchanged. Three things differ, because an installed root is read-only:

    Sign-in   The first boot sets a password. The second logs in and runs the suite.
    Files     With the guest off between the boots, the suite's files go into the home folder.
    Reading   The host reads what the running guest saves from a copy of the home partition,
              after applying the file system's journal to that copy.

After a clean power-off the files are checked again. DISK is only read. The used disk holds
secrets. It is deleted after a pass and kept for inspection after a failure. report.json is
written only after a pass. SMOKE_APPS chooses another reviewed pair, as in the live suite.
"""
import argparse
from contextlib import contextmanager
import dataclasses
import errno
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time
import tomllib
from types import SimpleNamespace
import uuid

import apps
import boot
import recovery
import smoke
import state
import wireshark
import workloads

MIB = recovery.disk.MIB
HOME = apps.LIVE_HOME
ROOM = HOME + "/i02"
UNIT = "softwareos-observe.service"
UNITS = HOME + "/.config/systemd/user"
# What enabling the user service would create. It starts with the login and waits.
LINKS = {f"{UNITS}/default.target.wants/{UNIT}": f"../{UNIT}"}


def places(overlay):
    """Move the live suite's files into the home folder. Only paths inside them change."""
    files = {}
    for path, data in overlay.items():
        if path == "/etc/systemd/system/multi-user.target.d/i01.conf":
            continue  # LINKS starts the user service instead.
        if path == f"/etc/systemd/system/{UNIT}":
            place, data = f"{UNITS}/{UNIT}", data.replace(b"User=live\n", b"")
        elif path.startswith("/srv/"):
            place = ROOM + path
        elif path.startswith("/usr/share/blender/"):
            place = path.replace("/usr/share/", HOME + "/.config/", 1)
        else:
            raise ValueError(f"no place on an installed disk for {path}")
        if place.endswith((".py", ".service")):
            data = data.replace(b"/srv/", f"{ROOM}/srv/".encode())
        files[place] = data
    return files


def inside(guest):
    """Return a guest path as the home partition names it. apps.py refuses unsafe names."""
    prefix = f"/{apps.UPPER}/home"
    path = apps.overlay_path(guest)
    if not path.startswith(prefix + "/"):
        raise ValueError(f"{guest} is outside the home partition")
    return path.removeprefix(prefix)


def used(source, start, end):
    """Yield the parts of a sparse file that hold data."""
    while start < end:
        try:
            start = os.lseek(source, start, os.SEEK_DATA)
        except OSError as error:
            if error.errno != errno.ENXIO:
                raise
            return
        stop = min(os.lseek(source, start, os.SEEK_HOLE), end)
        if start < stop:
            yield start, stop
        start = stop


def poll(read, timeout, pause, problem):
    """Return read() once it stops raising. The guest may still be saving."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            return read()
        except (OSError, ValueError, IndexError) as error:
            reason = str(error) or type(error).__name__
        if time.monotonic() >= deadline:
            raise RuntimeError(f"{problem}: {reason}")
        time.sleep(pause)


class Home:
    """The home partition of a running guest, read from the host."""

    def __init__(self, media, folder):
        part = dataclasses.replace(media.parts["home"], start=0)
        self.media, self.copy = media, recovery.Disk(folder / "home.img", {"home": part})

    def refresh(self):
        """Copy the partition and apply its journal, as a boot after a power cut would.

        The guest keeps running, so parts of a copy can be older than others. Such a copy
        fails here or in the check of a file, and poll() takes a new one.
        """
        start = self.media.start("home")
        end = start + self.copy.parts["home"].size * MIB
        with self.media.path.open("rb") as source, \
                self.copy.path.open("wb", buffering=0) as target:
            target.truncate(end - start)
            for begin, stop in used(source.fileno(), start, end):
                target.seek(begin - start)
                while begin < stop:
                    begin += os.sendfile(target.fileno(), source.fileno(), begin, stop - begin)
        replay = subprocess.run(["e2fsck", "-y", "-E", "journal_only", self.copy.path],
                                capture_output=True, timeout=60)
        if replay.returncode not in (0, 1):
            raise ValueError("the home partition changed while it was copied")

    def names(self):
        """List the home folder. Its own entry proves that it could be read."""
        self.refresh()
        rows = self.copy.debugfs("home", f"ls -p {inside(HOME)}").decode().splitlines()
        names = [row.split("/")[5] for row in rows if row.count("/") == 7]
        if "." not in names:
            raise ValueError("the home folder cannot be listed")
        return names

    def present(self, _disk, guest):
        """Stand in for apps.present."""
        folder, _, name = inside(guest).rpartition("/")
        if folder != inside(HOME):
            raise ValueError(f"{guest} is not directly in {HOME}")
        return name in poll(self.names, 30, 1, "cannot read the home partition")

    def read_back(self, _disk, folder, guest, verify, timeout):
        """Stand in for apps.read_back. Keep the file as evidence and return verify(data)."""
        def attempt():
            self.refresh()
            data = self.copy.debugfs("home", f"cat {inside(guest)}")
            if not data:
                raise ValueError("not saved yet")
            (folder / Path(guest).name).write_bytes(data)
            return verify(data)

        return poll(attempt, timeout, 3, f"{guest} not verified")


@contextmanager
def redirected(home):
    """Let the live suite's drivers use this home instead of the Archiso overlay disk."""
    live = apps.present, apps.read_back, wireshark.FIXTURE
    apps.present, apps.read_back = home.present, home.read_back
    wireshark.FIXTURE = ROOM + wireshark.FIXTURE
    try:
        yield
    finally:
        apps.present, apps.read_back, wireshark.FIXTURE = live


@contextmanager
def monitor(folder):
    """Connect to the guest's second monitor. The live suite's drivers greet it themselves."""
    # Linux limits a socket path to 107 characters. This one is short in every checkout.
    handle = os.open(folder, os.O_PATH)
    try:
        connection = apps.Monitor(f"/proc/self/fd/{handle}/qmp.sock", time.monotonic() + 15)
    finally:
        os.close(handle)
    try:
        # Without a buffer, an event that arrives with a reply cannot hide the reply.
        connection.stdout = connection.sock.makefile("rb", buffering=0)
        yield connection
    finally:
        connection.close()


def settled(home, folder, workflows, launches):
    """Check once more after the power-off, when everything has reached the disk."""
    if home.media.fsck("-n"):
        raise RuntimeError("home is damaged after the run")
    scopes = sorted(name for name in home.names() if name.startswith("scope-"))
    if scopes != [f"scope-{number:02d}.json" for number in range(1, len(launches) + 1)]:
        raise RuntimeError("the observer missed a launch or recorded another one")
    folder.mkdir()
    first = {row["id"]: row["result"] for row in reversed(launches)}
    return {driver.app_id: driver.verify(home.media.path, folder, first[driver.app_id])
            for driver in workflows}


def suite(run, media, folder, work, workflows, files):
    machine, secret = str(uuid.uuid4()), state.credentials()
    enroll, session = folder / "enroll", folder / "session"
    print("First boot: set a password", flush=True)
    with recovery.guest(run, enroll, media, machine) as proc:
        recovery.sign_in(proc, enroll, secret, first=True)
        recovery.power_off(proc, enroll, secret)
    media.place({inside(path): data for path, data in files.items()},
                {inside(path): target for path, target in LINKS.items()})
    home = Home(media, work)
    print("Second boot: run the suite", flush=True)
    with redirected(home):
        with recovery.guest(run, session, media, machine, "-qmp",
                            "unix:qmp.sock,server=on,wait=off") as proc:
            recovery.sign_in(proc, session, secret)
            with monitor(session) as connection:
                result = smoke.exercise(workflows, connection, session, media.path,
                                        600 if run.accel == "tcg" else 180)
            recovery.power_off(proc, session, secret)
        result["after_power_off"] = settled(home, folder / "settled", workflows,
                                            result["launches"])
    return result


def main():
    if os.geteuid() == 0:
        raise ValueError("use a disposable unprivileged worker")
    menu, _ = smoke.applications.configuration(smoke.PROFILE)
    installed = tomllib.loads(smoke.PROFILE.read_text())["applications"]
    workflows = smoke.select_pair(installed, os.getenv("SMOKE_APPS", "").split(),
                                  workloads.REVIEWED)
    files = places(smoke.inputs(workflows))
    run = SimpleNamespace(pair=boot.firmware(os.getenv("OVMF_CODE"), os.getenv("OVMF_VARS")),
                          accel=os.getenv("ACCEL", "tcg"))
    recovery.OUT.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=recovery.OUT, prefix="performance-"))
    print(f"Evidence: {folder}", flush=True)
    media, plan = recovery.prepare(Path(os.getenv("DISK", "")).absolute(),
                                   os.getenv("DISK_SHA256", ""), folder, copies=1)
    started = time.monotonic()
    with tempfile.TemporaryDirectory(dir=folder) as work:
        result = suite(run, media, folder, Path(work), workflows, files)
    media.path.unlink()
    report = {"status": "passed", "source": plan, "accel": run.accel,
              "command": shlex.split((folder / "session/command.txt").read_text()),
              "firmware": {str(path): boot.digest(path) for path in run.pair},
              "applications": [menu[driver.app_id] for driver in workflows],
              "profile_sha256": boot.digest(smoke.PROFILE),
              "inputs": {path: hashlib.sha256(data).hexdigest() for path, data in files.items()},
              "elapsed_seconds": round(time.monotonic() - started, 2), **result}
    (folder / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print("I02 passed 20 switches, interrupted launch, file integrity and selector recovery "
          "on an installed disk")


if __name__ == "__main__":
    argparse.ArgumentParser(description=" ".join(__doc__.split("\n\n")[0].split())).parse_args()
    try:
        main()
    except (KeyError, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(f"Installed suite failed: {error}")

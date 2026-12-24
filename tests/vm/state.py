# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Qualify two independent D02 installs of a private D03 login image."""
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import string
import subprocess
import sys
import tempfile
import time
import uuid

import boot
import installer
import selector

OUT = installer.ROOT / "out/d03"


def type_line(proc, line):
    # Send ephemeral passwords only as virtual keypresses, never command line arguments.
    for key in [*line, "ret"]:
        selector.request(proc, "send-key", keys=[{"type": "qcode", "data": key}],
                         **{"hold-time": 45})
        time.sleep(0.12)


def credentials():
    return "".join(secrets.choice(string.ascii_lowercase) for _ in range(18))


def login(folder, target, pair, accel, machine, secret, first, *, rehearsal=False,
          bus="virtio"):
    folder.mkdir()
    variables = folder.parent / "private.fd"
    if first:
        shutil.copyfile(pair[1], variables)
    command = boot.qemu_command(target, pair[0], variables, accel, installed=True,
                                persistent=not rehearsal, bus=bus)
    command[command.index("-serial") + 1] = "file:serial.log"
    command += ["-uuid", machine, "-qmp", "stdio"]
    with (folder / "qemu.log").open("xb") as err, \
            subprocess.Popen(command, cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=err, bufsize=0) as proc:
        def screen(name, *terms, timeout=35, prompt=False):
            selector.screen(proc, folder, name, terms, timeout, last_line=prompt)

        try:
            if "QMP" not in selector.response(proc):
                raise RuntimeError("missing monitor greeting")
            selector.request(proc, "qmp_capabilities")
            if first:
                # The VGA font's w often reads as u. Match the unambiguous prefix.
                screen("enroll", "first boot", "new pass", timeout=100)
                type_line(proc, secret)
                screen("repeat", "repeat pass", prompt=True)
                type_line(proc, secret)
            screen("login", "login:", timeout=90)
            if first:
                type_line(proc, "live")
                screen("challenge", "pass", prompt=True)
                type_line(proc, "wrongpassword")
                screen("denied", "incorrect")
                screen("retry", "login:", prompt=True)
            type_line(proc, "live")
            screen("password", "pass", prompt=True)
            type_line(proc, secret)
            screen("authenticated", "installed", "selector", "choice", timeout=60)
            if first:
                type_line(proc, "o")
                screen("ordered", "preferences saved")
                type_line(proc, "1")
                screen("selected", "selected")
                type_line(proc, "p")
            # OCR can read "name" as "nane". The maintenance guest separately
            # asserts the exact saved value and pin on each side of the reboot.
            screen("preferences", "pinned", "order (na")
            selector.request(proc, "system_powerdown")
            if proc.wait(timeout=60) or b"reboot: Power down" not in (folder / "serial.log").read_bytes():
                raise RuntimeError("guest shutdown failed")
        finally:
            if proc.poll() is None:
                proc.kill()
    for path in folder.glob("*.log"):
        if secret.encode() in path.read_bytes():
            raise RuntimeError("unexpected password echo")


def inspect_home(work, folder, accel, phase, project):
    # Boot the isolated installer kernel. The test payload never enters the installed root.
    payload = work / "payload/preview.py"
    original = payload.read_bytes()
    try:
        shutil.copyfile(Path(__file__).with_name("state_probe.py"), payload)
        installer.ramdisk(work, {"phase": phase, "project": project}, False)
    finally:
        payload.write_bytes(original)
    cmd = installer.command(work, folder, "D02-" + secrets.token_hex(6), accel, False)
    log = folder / f"{phase}.log"
    with log.open("xb") as output:
        subprocess.run(cmd, check=True, stdin=subprocess.DEVNULL, stdout=output,
                       stderr=subprocess.STDOUT, timeout=300)
    match = re.search(rb"STATE PASS ([0-9a-f]{64})", log.read_bytes())
    if not match:
        raise RuntimeError(f"storage probe failed, see {log}")
    print(f"{phase} storage check passed", flush=True)
    return match[1].decode()


def qualify(work, folder, target, pair, accel):
    machine = str(uuid.uuid4())
    (folder / "vm.uuid").write_text(machine + "\n")
    secret, project = credentials(), secrets.token_hex(32)
    login(folder / "first", target, pair, accel, machine, secret, True)
    identity = inspect_home(work, folder, accel, "save", project)
    login(folder / "reboot", target, pair, accel, machine, secret, False)
    if inspect_home(work, folder, accel, "recover", project) != identity:
        raise RuntimeError("machine identity changed across boots")
    return identity


def main():
    if os.geteuid() == 0:
        raise ValueError("use a disposable unprivileged worker")
    OUT.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(dir=OUT, prefix="run-"))
    print(f"Checking login image for {run}", flush=True)
    identities = []
    with tempfile.TemporaryDirectory(dir=run) as tmp:
        work = Path(tmp)
        plan = installer.prepare(work, Path(os.getenv("DISK", "")).absolute(),
                                 os.getenv("DISK_SHA256", ""))
        def verify(folder, target, pair, accel):
            identities.append(qualify(work, folder, target, pair, accel))

        for name in ("first-install", "second-install"):
            installer.exercise(work, run / name, plan, os.getenv("ACCEL", "tcg"), "install",
                               verify_boot=verify)
    if len(set(identities)) != 2:
        raise RuntimeError("installations did not have distinct identities")
    (run / "report.json").write_text(json.dumps({"source": plan, "identity_sha256": identities},
                                                indent=2) + "\n")
    print("Two independent installations passed authentication, persistence and recovery")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(f"D03 failed: {exc}")

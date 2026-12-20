# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check the running live image and its recovery paths in disposable UEFI guests.

The ISO stays read-only and unmodified. Archiso's overlay disk adds one root probe.
"""
import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

import boot

PROBE = Path(__file__).with_name("probe.sh")
UNIT = """[Unit]
After=multi-user.target getty@tty1.service
[Service]
Type=oneshot
ExecStart=/probe.sh
"""
AGENT_SERVICES = ("sshd", "ssh-", "qemu-guest-agent", "vmtoolsd", "vmware", "vboxservice", "hv_",
                  "cloud-", "systemd-networkd", "systemd-resolved", "systemd-homed",
                  "systemd-timesyncd", "avahi", "debug-shell", "systemd-importd",
                  "systemd-sysinstall", "systemd-machined", "systemd-imds", "gpg-agent",
                  "emergency", "rescue")
SHELLS = {"sh", "bash", "zsh", "ash", "sulogin", "sshd", "qemu-ga", "vmtoolsd"}
EXPECTED_SYSCTL = {
    "kernel.dmesg_restrict": "1", "kernel.kptr_restrict": "2",
    "kernel.kexec_load_disabled": "1", "kernel.unprivileged_bpf_disabled": "1",
    "kernel.yama.ptrace_scope": "1", "dev.tty.ldisc_autoload": "0", "dev.tty.legacy_tiocsti": "0",
}
DENIED = ("shadow", "kernel-log", "system-journal", "read-disk", "write-disk", "other-console",
          "sudo", "su", "start-unit", "transient-root", "write-catalog")
ALLOWED = ("control", "process-memory", "cgroup", "pressure")
# Kernel audit records contain uid=0. Only output from id has the parenthesis.
SHELL_PROMPTS = (b"[rootfs ", b"[root@", b"\nsh-5", b"Give root password",
                 b"Press Enter for system maintenance",
                 b"root account is locked", b"uid=0(")
# Missing media, a break request and a forced sulogin shell. Each must only offer restart.
RECOVERY = {
    "missing-media": (b" archisosearchuuid=1999-01-01 archisosearchfilename=/absent",
                      b"could not start from this media"),
    "initramfs-break": (b" break=premount", b"could not start from this media"),
    "emergency": (b" systemd.unit=emergency.target SYSTEMD_SULOGIN_FORCE=1",
                  b"a system service failed"),
}


def sections(text):
    result, name = {}, None
    for line in text.splitlines():
        if line.startswith("[") and line.endswith("]"):
            name = line[1:-1]
            result[name] = []
        elif line.strip() and name:
            result[name].append(line.strip())
    return result


def evaluate(text):
    """Return every difference between a probe report and the live policy."""
    data = sections(text)
    if "end" not in data:
        return ["incomplete probe report"]
    problems = [f"listener {line}" for line in data["network"]]
    problems += [f"generated SSH unit or socket {line}" for line in data["ssh"]]
    problems += [f"active unit {unit}" for unit in data["units"] if unit.startswith(AGENT_SERVICES)]
    problems += [f"failed unit {unit}" for unit in data["failed"]]
    problems += [f"set-ID program {path}" for path in data["setid"]]
    if "live seat0" not in data["sessions"] or any(
            line.split()[0] != "live" for line in data["sessions"]):
        problems.append(f"unexpected sessions {data['sessions']}")
    selector = False
    for line in data["processes"]:
        user, tty, command = line.split(None, 2)
        # The runner's own serial console adds a login prompt on ttyS0 only.
        if tty != "?" and user == "root" and command not in ("agetty", "login"):
            problems.append(f"root process {command} on {tty}")
        if command == "agetty" and tty != "ttyS0":
            problems.append(f"login prompt on {tty}")
        if command in SHELLS and tty != "?":
            problems.append(f"shell {command} on {tty}")
        selector |= (user, tty) == ("live", "tty1") and command.startswith("softwareos-sel")
    if not selector:
        problems.append("selector is not running as live on tty1")
    values = dict(line.split(" = ", 1) for line in data["sysctl"])
    problems += [f"{key} is {values.get(key)}" for key, value in EXPECTED_SYSCTL.items()
                 if values.get(key) != value]
    if data["tty"] not in (["live 620"], ["live 600"]):
        problems.append(f"tty1 permissions {data['tty']}")
    outcomes = dict(line.split() for line in data["live"] + data["sampler"])
    for names, wanted in ((DENIED, "denied"), (ALLOWED, "allowed")):
        problems += [f"live user: {name} {outcomes.get(name, 'missing')}" for name in names
                     if outcomes.get(name) != wanted]
    return problems


def overlay_disk(folder):
    """Build an ext4 overlay owned by the guest's root, without mounting it."""
    upper = folder / "disk/persistent_/x86_64/upperdir"
    wants = upper / "etc/systemd/system/multi-user.target.wants"
    wants.mkdir(parents=True)
    (folder / "disk/persistent_/x86_64/workdir").mkdir()
    shutil.copyfile(PROBE, upper / "probe.sh")
    (upper / "probe.sh").chmod(0o755)
    (wants.parent / "softwareos-probe.service").write_text(UNIT)
    (wants / "softwareos-probe.service").symlink_to("../softwareos-probe.service")
    disk = folder / "overlay.img"
    subprocess.run(["unshare", "--map-root-user", "--", "mke2fs", "-q", "-t", "ext4", "-L",
                    "SOSPROBE", "-d", folder / "disk", disk, "256M"], check=True)
    shutil.rmtree(folder / "disk")
    return disk


def guest(command, folder, options, goal, timeout, restart=False):
    with (folder / "serial.log").open("wb", buffering=0) as log, \
            (folder / "qemu.log").open("wb") as errors, \
            subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=errors) as proc:
        try:
            boot.observe(proc, log, timeout, options, goal, boot.FATAL + SHELL_PROMPTS,
                         menu_timeout=timeout // 4)
            if restart:
                # A shell would run this command. The prompt must treat it as Enter.
                proc.stdin.write(b"id\r")
                proc.stdin.flush()
                output, _ = proc.communicate(timeout=60)
                log.write(output)
                if any(text in output for text in SHELL_PROMPTS) or proc.returncode:
                    raise RuntimeError("recovery prompt accepted a command")
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()


def attempts(name, iso, pair, root, accel):
    """Restart a guest only if its firmware stalled before loading anything from the ISO."""
    for stalls in range(3):
        folder = root / (f"{name}-retry{stalls}" if stalls else name)
        folder.mkdir()
        try:
            return scenario(name, iso, pair, folder, accel), stalls
        except TimeoutError:
            if b"BdsDxe: loading" in (folder / "serial.log").read_bytes():
                raise
            print(f"Firmware stalled before loading the ISO in {folder.name}", flush=True)
    raise RuntimeError("firmware never loaded the ISO in three attempts")


def scenario(name, iso, pair, folder, accel):
    variables = folder / "OVMF_VARS.fd"
    shutil.copyfile(pair[1], variables)
    command = boot.qemu_command(iso, pair[0], variables, accel)
    timeout = 120 if accel == "kvm" else 540
    if name in RECOVERY:
        options, goal = RECOVERY[name]
        (folder / "command.txt").write_text(shlex.join(command) + "\n")
        guest(command, folder, options, goal, timeout, restart=True)
        return []
    report = folder / "probe.txt"
    command += [
        "-drive", f"if=virtio,format=raw,file={overlay_disk(folder)}", "-device", "virtio-serial",
        "-chardev", f"file,id=probe,path={report}",
        "-device", "virtserialport,chardev=probe,name=org.softwareos.probe",
        # Offer the port that makes udev start the QEMU guest agent.
        "-chardev", "null,id=agent",
        "-device", "virtserialport,chardev=agent,name=org.qemu.guest_agent.0",
    ]
    (folder / "command.txt").write_text(shlex.join(command) + "\n")
    guest(command, folder, b" cow_label=SOSPROBE systemd.debug_shell",
          b"SOFTWAREOS-PROBE-DONE", timeout)
    return evaluate(report.read_text())


def main(selected):
    iso = Path(os.environ["ISO"]).resolve()
    checksum = boot.verify_iso(iso, os.environ["ISO_SHA256"])
    pair = boot.firmware(os.getenv("OVMF_CODE"), os.getenv("OVMF_VARS"))
    accel = os.getenv("ACCEL", "tcg")
    base = Path("out/q02").resolve()
    base.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="run-", dir=base))
    print(f"Hardening evidence: {root}", flush=True)
    results = {}
    for name in selected:
        started, stalls = time.monotonic(), None
        try:
            problems, stalls = attempts(name, iso, pair, root, accel)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
            problems = [str(error) or type(error).__name__]
        results[name] = {"problems": problems, "firmware_stalls": stalls,
                         "seconds": round(time.monotonic() - started, 2)}
        print(f"{'Failed' if problems else 'Passed'} {name}", *problems, sep="\n  ", flush=True)
    passed = not any(result["problems"] for result in results.values())
    (root / "report.json").write_text(json.dumps({
        "iso_sha256": checksum, "accel": accel, "status": "passed" if passed else "failed",
        "firmware": {str(path): boot.digest(path) for path in pair}, "scenarios": results,
    }, indent=2) + "\n")
    if not passed:
        raise RuntimeError("live policy violations")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    names = ("live", *RECOVERY)
    parser.add_argument("--scenario", action="append", choices=names, help="default is all")
    try:
        main(parser.parse_args().scenario or names)
    except (KeyError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Hardening VM failed: {error}")

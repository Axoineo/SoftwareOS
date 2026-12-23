# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Preview or qualify installation from a D01 image into a new disposable guest disk."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import secrets
import select
import shutil
import subprocess
import sys
import tempfile
import time

import apps
import boot
import installed_boot
import selector

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "build"))
import disk
import resolve

OUT = ROOT / "out/d02"
CASES = {"wrong": "REFUSED wrong-disk", "mounted": "REFUSED mounted",
         "cancel": "CANCELLED", "changed": "REFUSED changed-id",
         "interrupt": "BODY STARTED", "install": "COPIED"}


def prepare(work, source, expected):
    if (not source.is_file() or source.is_symlink() or source.suffix != ".raw"
            or not re.fullmatch("[0-9a-f]{64}", expected)):
        raise ValueError("supply the D01 DISK and trusted DISK_SHA256")
    size, extra = divmod(source.stat().st_size, disk.MIB)
    parts = disk.plan(size)
    if extra:
        raise ValueError("unaligned image")
    image = work / "source.raw"
    subprocess.run(["cp", "--sparse=always", "--reflink=auto", "--", source, image], check=True)
    resolve.verify_file(image, expected)
    disk.inspect_disk(image)

    # Reuse the reviewed kernel, module set and early userspace. Never edit the UKI.
    uki = work / "source.efi"
    subprocess.run(["mcopy", "-i", f"{image}@@{parts['esp'].start * disk.MIB}",
                    "::/EFI/Linux/softwareos-a.efi", uki], check=True)
    subprocess.run(["objcopy", "--dump-section", f".linux={work}/linux",
                    "--dump-section", f".initrd={work}/initrd", uki, work / "unused.efi"],
                   check=True)
    package, = (p for p in json.loads(resolve.LOCK.read_text())["packages"]
                if p["name"] == "mkinitcpio-busybox")
    archive = resolve.OUT / "cache" / package["filename"]
    resolve.verify_file(archive, package["sha256"])
    with (work / "busybox").open("xb") as out:
        subprocess.run(["bsdtar", "-xOf", archive, "usr/lib/initcpio/busybox"],
                       check=True, stdout=out)
    (work / "busybox").chmod(0o755)
    shutil.copyfile(ROOT / "installer/init.sh", work / "d02-init")
    (work / "d02-init").chmod(0o755)
    (work / "payload").mkdir()
    shutil.copyfile(ROOT / "installer/preview.py", work / "payload/preview.py")
    return {"bytes": size * disk.MIB, "sha256": expected,
            "layout": [[p.name, p.start, p.size] for p in parts.values()]}


def ramdisk(work, plan, mounted):
    (work / "payload/plan.json").write_text(json.dumps(plan))
    names = ["d02-init", "busybox", "payload", "payload/preview.py", "payload/plan.json"]
    if mounted:
        (work / "payload/mount-test").touch()
        names.append("payload/mount-test")
    combined = work / "combined"
    shutil.copyfile(work / "initrd", combined)
    with combined.open("ab") as out:
        subprocess.run(["cpio", "--quiet", "-o", "-H", "newc", "--owner=0:0"],
                       cwd=work, input=("\n".join(names) + "\n").encode(), stdout=out, check=True)


def drive(path, name, readonly=False):
    escaped = str(path).replace(",", ",,")
    mode = "on" if readonly else "off"
    return ["-drive", f"if=none,id={name},format=raw,readonly={mode},file={escaped}"]


def command(work, folder, serial, accel, swap):
    if accel not in ("tcg", "kvm") or not re.fullmatch(r"D02-[0-9a-f]{12}", serial):
        raise ValueError("invalid VM configuration")
    cmd = ["qemu-system-x86_64", "-no-user-config", "-nodefaults", "-no-reboot",
           "-machine", "pc", "-accel", accel, "-cpu", "host" if accel == "kvm" else "max",
           "-m", "1024", "-smp", "2", "-nic", "none", "-display", "none", "-monitor", "none",
           "-smbios", "type=1,product=SoftwareOS-D02", "-serial", "stdio",
           "-sandbox", "on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny",
           "-kernel", str(work / "linux"), "-initrd", str(work / "combined"),
           "-append", "console=ttyS0 rdinit=/d02-init loglevel=4 panic=1",
           *drive(work / "source.raw", "image", True),
           "-device", "virtio-blk-pci,drive=image,serial=D02-source",
           *drive(folder / "target.raw", "target"),
           "-device", f"virtio-blk-pci,drive=target,id=slot,serial={serial}"]
    if swap:
        cmd.extend(drive(folder / "replacement.raw", "replacement"))
        sock = str(folder / "monitor").replace(",", ",,")
        cmd.extend(["-qmp", f"unix:{sock},server=on,wait=off"])
    return cmd


def replace_target(path):
    """Remove the previewed disk and attach another of identical capacity."""
    with closing(apps.Monitor(path, time.monotonic() + 5)) as monitor:
        monitor.sock.settimeout(10)
        selector.response(monitor)
        selector.request(monitor, "qmp_capabilities")
        selector.request(monitor, "device_del", id="slot")
        while True:
            event = json.loads(monitor.stdout.readline())
            if event.get("event") == "DEVICE_DELETED" and event["data"].get("device") == "slot":
                break
        selector.request(monitor, "device_add", driver="virtio-blk-pci", id="newslot",
                         drive="replacement", serial="D02-ffffffffffff")
        # Allow the kernel to register the replacement before answering. Missing
        # devices are errors and cannot satisfy the changed-identity verdict.
        time.sleep(1)


def converse(proc, folder, case, serial, log):
    deadline = time.monotonic() + 1800
    data = b""
    answered = False
    while True:
        if not select.select([proc.stdout], [], [], max(0, deadline - time.monotonic()))[0]:
            raise TimeoutError("installer guest timed out")
        chunk = os.read(proc.stdout.fileno(), 8192)
        if not chunk:
            break
        log.write(chunk)
        data += chunk
        if case == "interactive":
            sys.stdout.buffer.write(chunk)
            sys.stdout.buffer.flush()
        if not answered and b"D02 CONFIRM" in data:
            answered = True
            phrase = f"INSTALL {serial}"
            if case == "changed":
                replace_target(folder / "monitor")
            if case == "interactive":
                answer = sys.stdin.readline(80).removesuffix("\n")
            elif case in ("install", "interrupt", "changed"):
                answer = phrase
            else:
                answer = ""
            proc.stdin.write((phrase + "\n" if answer == phrase else "cancel\n").encode())
            proc.stdin.flush()
        if case == "interrupt" and b"D02 BODY STARTED" in data:
            proc.kill()
            break
    status = proc.wait(timeout=10)
    if case == "interrupt":
        if status != -9:
            raise RuntimeError("guest did not stop during installation")
    elif status or b"reboot: Power down" not in data:
        raise RuntimeError("unclean installer exit")
    return data


def exercise(work, folder, plan, accel, case, *, verify_boot=None):
    folder.mkdir()
    print(f"Installer guest {case}", flush=True)
    serial = "D02-" + secrets.token_hex(6)
    plan = dict(plan, serial=serial)
    target = folder / "target.raw"
    size = plan["bytes"] // disk.MIB
    disk.allocate(target, size)
    disks = [target]
    if case == "mounted":
        subprocess.run(["mkfs.ext4", "-F", "-q", "-b", "4096", target, "8192"], check=True)
    if case == "changed":
        disks.append(folder / "replacement.raw")
        disk.allocate(disks[-1], size)
    before = [p.stat().st_mtime_ns for p in disks]
    ramdisk(work, plan, case == "mounted")
    actual = "D02-000000000000" if case == "wrong" else serial
    cmd = command(work, folder, actual, accel, case == "changed")
    (folder / "command.json").write_text(json.dumps(cmd, indent=2) + "\n")
    with (folder / "serial.log").open("xb", buffering=0) as log, \
            (folder / "qemu.log").open("xb") as errors, \
            subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=errors, bufsize=0) as proc:
        try:
            data = converse(proc, folder, case, serial, log)
        finally:
            if proc.poll() is None:
                proc.kill()
    verdict = CASES.get(case, "CANCELLED" if b"D02 CANCELLED" in data else "COPIED")
    if ("D02 " + verdict).encode() not in data or b"D02 ERROR" in data:
        raise RuntimeError(f"{case} did not produce the expected result in {folder}")
    if case == "interrupt":
        with target.open("rb") as stream:
            primary = stream.read(disk.MIB)
            body = stream.read(disk.MIB)
            stream.seek(-disk.MIB, 2)
            backup = stream.read(disk.MIB)
        if (primary != bytes(disk.MIB) or backup != bytes(disk.MIB)
                or not any(body) or b"D02 COPIED" in data):
            raise RuntimeError("interrupted installation has unexpected headers or body")
    elif verdict == "COPIED":
        print("Checking installed image before UEFI boot", flush=True)
        resolve.verify_file(target, plan["sha256"])
        disk.inspect_disk(target)
        pair = boot.firmware(os.getenv("OVMF_CODE"), os.getenv("OVMF_VARS"))
        if verify_boot is None:
            installed_boot.guest(folder, target, pair, accel, False)
        else:
            verify_boot(folder, target, pair, accel)
    elif (before != [p.stat().st_mtime_ns for p in disks] or b"D02 BODY STARTED" in data
          or b"D02 COPIED" in data):
        raise RuntimeError(f"unexpected target change during {case}")
    return verdict


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true", help="exercise the disposable VM matrix")
    args = parser.parse_args()
    if os.geteuid() == 0:
        raise ValueError("run as an ordinary user")
    OUT.mkdir(exist_ok=True, parents=True)
    run = Path(tempfile.mkdtemp(dir=OUT, prefix="run-"))
    print(f"Checking private D01 source in {run}", flush=True)
    accel = os.getenv("ACCEL", "tcg")
    with tempfile.TemporaryDirectory(dir=run) as tmp:
        work = Path(tmp)
        plan = prepare(work, Path(os.getenv("DISK", "")).absolute(), os.getenv("DISK_SHA256", ""))
        results = {}
        for case in CASES if args.test else ["interactive"]:
            results[case] = exercise(work, run / case, plan, accel, case)
    (run / "report.json").write_text(json.dumps({"source": plan, "results": results}, indent=2) + "\n")
    print("Installer results", results)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(f"Installation check failed: {exc}")

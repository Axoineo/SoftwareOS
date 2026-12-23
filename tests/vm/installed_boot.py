# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Boot a trusted D01 disk twice, with a deliberate root block change on a private copy."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import boot

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "build"))
import disk

PASS = b"SoftwareOS D01 PASS verified root ro, state rw, home rw uid=1000"
CORRUPTION = re.compile(rb"device-mapper: verity: [^\n]*data block 0 is corrupted")
PANIC = b"Kernel panic - not syncing: dm-verity device corrupted"


def check_log(log, damaged):
    if (b"Booting initrd" not in log or b"Integrity Protection Setup for root" not in log
            or b"login:" in log or b"emergency shell" in log):
        raise ValueError("unexpected boot or login prompt")
    if damaged:
        failure = CORRUPTION.search(log)
        if PASS in log or not failure or PANIC not in log[failure.end():]:
            raise ValueError("expected dm-verity rejection of root block zero")
    elif (PASS not in log or CORRUPTION.search(log) or b"Kernel panic" in log
          or b"/ /dev/mapper/root ext4 ro," not in log or b"reboot: Power down" not in log):
        raise ValueError("missing clean storage check")


def guest(folder, media, pair, accel, damaged):
    name = "damaged" if damaged else "clean"
    private = folder / f"{name}.fd"
    shutil.copyfile(pair[1], private)
    command = boot.qemu_command(media, pair[0], private, accel, installed=True)
    print(f"Booting {name} guest", flush=True)
    log = folder / f"{name}.serial.log"
    with log.open("xb") as output, (folder / f"{name}.qemu.log").open("xb") as error:
        subprocess.run(command, stdin=subprocess.DEVNULL, stdout=output, stderr=error,
                       timeout=240, check=True)
    check_log(log.read_bytes(), damaged)
    return command


def qualify(source, expected, accel):
    if (not source.is_file() or source.is_symlink() or source.suffix != ".raw"
            or not re.fullmatch("[a-f0-9]{64}", expected)):
        raise ValueError("provide a regular DISK and its trusted DISK_SHA256")
    size, remainder = divmod(source.stat().st_size, disk.MIB)
    parts = disk.plan(size)
    if remainder:
        raise ValueError("unaligned disk size")
    pair = boot.firmware(os.getenv("OVMF_CODE"), os.getenv("OVMF_VARS"))
    out = ROOT / "out/d01"
    out.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=out, prefix="run-"))
    print(f"Checking private copy in {folder}", flush=True)
    report = {"disk_sha256": expected, "firmware_sha256": [boot.digest(p) for p in pair]}
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        media = Path(tmp) / "copy.raw"
        subprocess.run(["cp", "--sparse=always", "--reflink=auto", "--", source, media],
                       check=True)
        # An archived input may be mode 0444. Only the private copy needs write access.
        media.chmod(0o600)
        if boot.digest(media) != expected:
            raise ValueError("disk SHA-256 mismatch")
        disk.inspect_disk(media)
        report["clean"] = guest(folder, media, pair, accel, False)
        # Flip one bit in the first data block, away from the ext4 magic.
        offset = parts["system-a"].start * disk.MIB + 1024
        with media.open("r+b") as stream:
            stream.seek(offset)
            byte, = stream.read(1)
            stream.seek(offset)
            stream.write(bytes([byte ^ 1]))
        report["changed_byte"] = offset
        report["damaged"] = guest(folder, media, pair, accel, True)
    (folder / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print("D01 storage and dm-verity rejection checks passed")


if __name__ == "__main__":
    try:
        qualify(Path(os.getenv("DISK", "")).absolute(), os.getenv("DISK_SHA256", ""),
                os.getenv("ACCEL", "tcg"))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit(f"Installed VM failed: {exc}")

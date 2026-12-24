# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise tty1 through a private QEMU monitor and the virtual keyboard."""
import argparse
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys
import tempfile
import time

import boot

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "SoftwareOS/tools"))
from applications import reviewed, selected


def response(proc):
    if not select.select([proc.stdout], [], [], 15)[0]:
        raise TimeoutError("QEMU monitor did not respond")
    line = proc.stdout.readline()
    if not line:
        raise RuntimeError("QEMU monitor exited, see qemu.log")
    return json.loads(line)


def request(proc, command, **args):
    proc.stdin.write(json.dumps({"execute": command, "arguments": args}).encode() + b"\n")
    while True:
        reply = response(proc)
        if "error" in reply:
            raise RuntimeError(reply["error"])
        if "return" in reply:
            return reply["return"]


def keys(proc, *codes):
    for code in codes:
        request(proc, "send-key", keys=[{"type": "qcode", "data": code}], **{"hold-time": 80})
        time.sleep(0.25)


def screen(proc, folder, label, expected, timeout, *, last_line=False):
    deadline = time.monotonic() + timeout
    frame = folder / f"{label}.png"
    while time.monotonic() < deadline:
        request(proc, "screendump", filename=frame.name, format="png")
        text = subprocess.check_output(
            ["tesseract", str(frame), "stdout", "-l", "eng", "--psm",
             "4" if label == "ready" else "6"],
            text=True, stderr=subprocess.DEVNULL, timeout=15,
        )
        frame.with_suffix(".txt").write_text(text)
        normalized = " ".join(text.lower().split())
        # Tesseract can read the console font's initial "u" as "w" on this line.
        if label == "availability":
            normalized = normalized.replace("wnavailable - missing packages",
                                            "unavailable - missing packages")
        if label in ("hardware", "display"):
            normalized = normalized.replace("harduare report", "hardware report")
        if "not ready" in normalized or "selection disabled" in normalized:
            raise RuntimeError(f"selector unavailable, see {frame}")
        if "graphics failed" in normalized:
            raise RuntimeError(f"graphics failed, see {frame}")
        if last_line:
            normalized = text.rstrip().split("\n")[-1].lower()
        if all(term in normalized for term in expected):
            print(f"Passed {label}", flush=True)
            return
        time.sleep(4 if label == "ready" else 1)
    raise TimeoutError(f"did not see {expected} in {frame}")


def exercise(proc, folder, graphics=False, fallback=False):
    if "QMP" not in response(proc):
        raise RuntimeError("invalid QMP greeting")
    request(proc, "qmp_capabilities")
    deadline = time.monotonic() + 60
    serial = folder / "serial.log"
    while not serial.exists() or b"SoftwareOS (x86_64, UEFI)" not in serial.read_bytes():
        if time.monotonic() >= deadline or proc.poll() is not None:
            raise TimeoutError("missing UEFI menu")
        time.sleep(0.2)
    keys(proc, "ret")
    catalog = reviewed()
    ids = [p.stem for p in selected(ROOT / "profiles/live/applications.toml")]
    names = [catalog[key]["name"].lower() for key in ids]
    screen(proc, folder, "ready", ["ready", "live", "uid 1000", *names], 540 if graphics else 360)
    lock = json.loads((ROOT / "locks/arch-x86_64.json").read_text())
    installed = {p["name"] for p in lock["packages"] if p["live"]}
    missing = set(catalog[ids[-1]]["packages"]) - installed
    # Enter may launch a real session once packages are installed. Leave that to
    # application qualification, which knows how to close the program safely.
    confirm = ((["ret"], "availability", "unavailable - missing packages") if missing
               else (["c", "ret"], "cancel-installed", "selection cancelled"))
    for command, label, expected in [
        (["1", "ret"], "select", f"selected {ids[0]}"),
        (["c", "ret"], "cancel", "selection cancelled"),
        ([*str(len(ids)), "ret"], "second", f"selected {ids[-1]}"),
        confirm,
        (["r", "ret"], "reload", "reload requested"),
    ]:
        keys(proc, *command)
        screen(proc, folder, label, ["ready", expected], 15)

    if graphics:
        keys(proc, "g", "ret")
        screen(proc, folder, "window", ["test window"], 100)
        # "gpu failed so software rendering was used", without letters OCR confuses
        notice = ["gpu failed so", "rendering"] if fallback else []
        screen(proc, folder, "restored", ["ready", "graphics passed", "scope clean", *notice], 360)
        keys(proc, "r", "ret")
        screen(proc, folder, "keyboard", ["ready", "reload requested"], 25)


def usb_copy(iso, checksum, folder, size=16_000_000_000):
    if iso.stat().st_size > size:
        raise ValueError("image exceeds virtual USB capacity")
    media = folder / "usb.raw"
    with iso.open("rb") as source, media.open("xb") as target:
        shutil.copyfileobj(source, target, 8 * 1024 * 1024)
    if boot.digest(media) != checksum:
        raise ValueError("USB payload mismatch")
    with media.open("r+b") as target:
        target.truncate(size)
    return media


def hardware_checks(proc, folder):
    for key, label, timeout in (("h", "hardware", 90), ("d", "display", 160)):
        keys(proc, key, "ret")
        if key == "d":
            screen(proc, folder, "watch", ["displays for 60 seconds"], 20)
        screen(proc, folder, label, ["hardware report", "enter to return"], timeout)
        text = (folder / f"{label}.txt").read_text().lower()
        if "unreadable" in text:
            raise RuntimeError("hardware report was unreadable")
        # The session copy is reported after the last line of the summary. A
        # first-page screenshot alone cannot show whether saving succeeded.
        for page in range(2, 11):
            if "next page" not in text:
                break
            keys(proc, "ret")
            name = f"{label}-{page}"
            screen(proc, folder, name, [f"{page} of", "enter to return"], 15)
            text = (folder / f"{name}.txt").read_text().lower()
        if "session copy" not in text:
            raise RuntimeError(f"missing evidence of a saved {label} report")
        keys(proc, "q", "ret")
        screen(proc, folder, label + "-closed", ["ready", "report closed"], 20)


def run(graphics=False, hardware=False, fallback=False):
    iso = Path(os.environ["ISO"]).resolve()
    checksum = boot.verify_iso(iso, os.environ["ISO_SHA256"])
    rom, template = boot.firmware(os.getenv("OVMF_CODE"), os.getenv("OVMF_VARS"))
    if "eng" not in subprocess.check_output(["tesseract", "--list-langs"], text=True).splitlines():
        raise RuntimeError("install the Tesseract English model for console checks")
    root = Path("out/h01" if hardware else "out/g01" if graphics else "out/u01").resolve()
    root.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="run-", dir=root))
    print(f"Selector evidence: {folder}", flush=True)
    nvram = folder / "OVMF_VARS.fd"
    shutil.copyfile(template, nvram)
    media = usb_copy(iso, checksum, folder) if hardware else iso
    command = boot.qemu_command(media, rom, nvram, os.getenv("ACCEL", "tcg"), usb=hardware,
                                gpu="vmware-svga" if fallback else "VGA")
    command[command.index("stdio")] = "file:serial.log"
    command.extend(["-qmp", "stdio"])
    report = {
        "iso_sha256": checksum, "command": command, "status": "failed",
        "firmware": {str(p): boot.digest(p) for p in (rom, template)},
    }
    start = time.monotonic()
    try:
        with (folder / "qemu.log").open("wb") as log, subprocess.Popen(
            command, cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=log, bufsize=0,
        ) as proc:
            try:
                exercise(proc, folder, graphics, fallback)
                if hardware:
                    hardware_checks(proc, folder)
                report["status"] = "passed"
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
    except Exception as exc:
        report["error"] = str(exc)
        raise
    finally:
        report["elapsed_seconds"] = round(time.monotonic() - start, 2)
        (folder / "report.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graphics", action="store_true", help="also exercise the labwc session")
    parser.add_argument("--hardware", action="store_true", help="virtual USB and H01 report screens")
    parser.add_argument("--fallback", action="store_true",
                        help="use a graphics card without OpenGL and expect software rendering")
    try:
        args = parser.parse_args()
        run(args.graphics, args.hardware, args.fallback)
    except (KeyError, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(f"Selector VM failed: {error}")

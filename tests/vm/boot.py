# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Boot Archiso or SoftwareOS through OVMF, with only disposable state."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

FIRMWARE = (
    ("/usr/share/edk2/x64/OVMF_CODE.4m.fd", "/usr/share/edk2/x64/OVMF_VARS.4m.fd"),
    ("/usr/share/OVMF/OVMF_CODE_4M.fd", "/usr/share/OVMF/OVMF_VARS_4M.fd"),
    ("/usr/share/edk2-ovmf/x64/OVMF_CODE.fd", "/usr/share/edk2-ovmf/x64/OVMF_VARS.fd"),
    ("/usr/share/OVMF/OVMF_CODE.fd", "/usr/share/OVMF/OVMF_VARS.fd"),
)


def firmware(code, template):
    if bool(code) != bool(template):
        raise ValueError("provide OVMF_CODE and OVMF_VARS together")
    for pair in ([(code, template)] if code else FIRMWARE):
        rom, nvram = (Path(p).resolve() for p in pair)
        if rom.is_file() and nvram.is_file():
            a, b = rom.stat().st_size, nvram.stat().st_size
            if a > b > 0 and a + b in (2 << 20, 4 << 20):
                return rom, nvram
    raise ValueError("no matching x86-64 OVMF CODE/VARS pair found")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_iso(iso, expected):
    if not iso.is_file() or iso.suffix != ".iso":
        raise ValueError("ISO must be a regular .iso file")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", expected):
        raise ValueError("provide ISO_SHA256 from the trusted builder")
    actual = digest(iso)
    if actual != expected.lower():
        raise ValueError("ISO SHA-256 mismatch")
    return actual


# An installed boot file shows its messages on the screen and names no serial port. While Secure
# Boot is off, systemd's UEFI stub also takes boot options from the virtual firmware. SERIAL
# sends every message to the log and nothing to the screen. SCREEN shows what a person sees and
# adds only the kernel's errors, on both.
SERIAL = "console=ttyS0,115200n8 loglevel=4 systemd.show_status=true"
SCREEN = "console=ttyS0,115200n8 console=tty0 loglevel=4"
BUSES = {"virtio": [], "nvme": ["nvme,drive=disk,serial=guest,bootindex=0"],
         "sata": ["ide-hd,drive=disk,bootindex=0"],
         "usb": ["qemu-xhci,id=xhci", "usb-storage,drive=disk,bus=xhci.0,bootindex=0"]}


def drive(path):
    """QEMU parses commas as option separators, even without a shell."""
    return str(path).replace(",", ",,")


def qemu_command(media, rom, variables, accel, *, installed=False, persistent=False, usb=False,
                 options=SERIAL, bus="virtio"):
    if accel not in ("tcg", "kvm"):
        raise ValueError("ACCEL must be tcg or kvm")
    if usb and (installed or persistent):
        raise ValueError("USB tests use only a read-only live image")
    if persistent and not installed:
        raise ValueError("persistent writes require a disposable installed guest")
    if usb:
        target = f"if=none,id=stick,format=raw,readonly=on,file={drive(media)}"
    elif installed:
        snapshot = "off" if persistent else "on"
        slot = "if=virtio" if bus == "virtio" else "if=none,id=disk"
        target = f"{slot},format=raw,snapshot={snapshot},file={drive(media)}"
    else:
        target = f"if=ide,media=cdrom,format=raw,readonly=on,file={drive(media)}"
    return [
        "qemu-system-x86_64", "-no-user-config", "-nodefaults", "-no-reboot",
        "-machine", "q35", "-accel", accel, "-cpu", "host" if accel == "kvm" else "max",
        "-m", "1536", "-smp", "2", "-nic", "none", "-monitor", "none",
        "-device", "VGA", "-display", "none", "-serial", "stdio",
        "-boot", "order=c,strict=on" if installed or usb else "order=d,strict=on",
        "-sandbox", "on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny",
        "-drive", f"if=pflash,unit=0,format=raw,readonly=on,file={drive(rom)}",
        "-drive", f"if=pflash,unit=1,format=raw,file={drive(variables)}",
        *(["-smbios", "type=11,value=io.systemd.stub.kernel-cmdline-extra=" + drive(options)]
          if installed else []),
        *(word for device in (BUSES[bus] if installed else []) for word in ("-device", device)),
        "-drive", target,
    ] + (["-device", "qemu-xhci,id=xhci", "-device",
          "usb-storage,drive=stick,bus=xhci.0,removable=on"] if usb else [])


# Each system's boot menu on the serial port: a text that shows it is ready, the line of the first
# entry that takes kernel options, and how far down it stands. Stock Archiso is the control of B01.
MENUS = {
    "Arch Linux": (b"Arch Linux (x86_64, UEFI)", b"linux /arch/boot/x86_64/vmlinuz-linux", 3),
    "SoftwareOS": (b"SoftwareOS with messages", b"start quiet splash copytoram=n", 2),
}
# The firmware prints this when it starts the loader. SoftwareOS then shows no menu until Esc.
LOADER = b"BdsDxe: starting"
KEY_DELAY = 0.08
SCREEN_DELAY = 0.5
# The menus use the serial port, but the kernel does not without these options.
CONSOLE = b" console=tty0 console=ttyS0,115200n8 loglevel=7"


FATAL = (b"Kernel panic", b"emergency shell", b"Press any key to continue")


def edit(system, options=b""):
    """Keys that add options to the first entry for this boot only. The ISO stays read-only.

    Ctrl-N goes down a line, Ctrl-E to its end and Ctrl-X boots.
    """
    return b"\x0e" * MENUS[system][2] + b"\x05" + CONSOLE + options + b"\x18"


def observe(proc, log, timeout, options=b"", goal=None, fatal=FATAL, menu_timeout=None, hidden=True):
    """Drive GRUB over COM1, keeping one deadline even if the guest goes silent.

    Append kernel options for this boot and wait for goal instead of the serial login. Open a
    hidden menu with Esc. In the visible menu of stock Archiso that key would leave for a prompt.
    """
    started = time.monotonic()
    deadline = started + min(timeout, menu_timeout or timeout)
    tail = b""
    stage = "UEFI menu"
    keys = b""
    next_key = 0
    with selectors.DefaultSelector() as selector:
        selector.register(proc.stdout, selectors.EVENT_READ)
        while (remaining := deadline - time.monotonic()) > 0:
            if keys:
                # Pace keystrokes and keep draining GRUB's screen redraws.
                if time.monotonic() >= next_key:
                    proc.stdin.write(keys[:1])
                    proc.stdin.flush()
                    keys = keys[1:]
                    next_key = time.monotonic() + (SCREEN_DELAY if stage == "UEFI menu" else KEY_DELAY)
                if keys:
                    remaining = min(remaining, max(0, next_key - time.monotonic()))
            if not selector.select(remaining):
                continue
            chunk = os.read(proc.stdout.fileno(), 8192)
            if not chunk:
                raise RuntimeError(f"QEMU exited while waiting for {stage}")
            log.write(chunk)
            tail = (tail + chunk)[-16384:]
            if any(text in tail for text in fatal):
                raise RuntimeError(f"guest failed while waiting for {stage}")
            if stage == "UEFI menu":
                system = next((name for name, menu in MENUS.items() if menu[0] in tail), None)
                if not system:
                    if hidden and not keys and LOADER in tail:
                        # GRUB can miss the first key, so repeat it until the menu shows.
                        keys, next_key = b"\x1b" * 60, time.monotonic() + SCREEN_DELAY
                    continue
                stage, keys, tail = "GRUB editor", b"e", b""
                deadline = started + timeout
                next_key = time.monotonic() + SCREEN_DELAY
            elif stage == "GRUB editor" and MENUS[system][1] in tail:
                stage, keys, tail = "Linux kernel", edit(system, options), b""
                next_key = time.monotonic() + SCREEN_DELAY
            elif stage == "Linux kernel" and not keys and b"Linux version " in tail:
                stage, tail = "serial login", tail.split(b"Linux version ", 1)[1]
            if stage == "serial login" and goal:
                if goal in tail:
                    return system
            elif stage == "serial login" and re.search(
                system.encode() + rb" [^\r\n]*ttyS0[^\r\n]*[\r\n]+.*?login:", tail, re.S
            ):
                return system
    raise TimeoutError(f"no {stage} within {timeout}s")


def run(args):
    if not args.iso:
        raise ValueError("set ISO and ISO_SHA256 from the builder (see DEVELOPMENT.md)")
    iso = Path(args.iso).resolve()
    checksum = verify_iso(iso, args.sha256)
    rom, template = firmware(args.code, args.vars)
    ours = iso.name.startswith("softwareos-")
    root = Path("out/b02" if ours else "out/b01").resolve()
    root.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="run-", dir=root))
    print(f"VM evidence: {folder}", flush=True)
    variables = folder / "OVMF_VARS.fd"
    shutil.copyfile(template, variables)
    command = qemu_command(iso, rom, variables, args.accel)
    (folder / "command.txt").write_text(shlex.join(command) + "\n")
    (folder / "SHA256SUMS").write_text(f"{checksum}  {iso}\n")
    report = {
        "iso": str(iso), "sha256": checksum, "command": command,
        "firmware": {str(p): digest(p) for p in (rom, template)},
        "timeout_seconds": args.timeout, "status": "failed",
    }
    started = time.monotonic()
    try:
        report["qemu"] = subprocess.check_output([command[0], "--version"], text=True).splitlines()[0]
        with (folder / "serial.log").open("wb", buffering=0) as log, (folder / "qemu.log").open("wb") as errors:
            with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors) as proc:
                try:
                    report["system"] = observe(proc, log, args.timeout, hidden=ours)
                    report["grub_input_hex"] = (b"e" + edit(report["system"])).hex()
                    report["status"] = "passed"
                finally:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        report["error"] = str(exc)
        raise
    finally:
        report["elapsed_seconds"] = round(time.monotonic() - started, 2)
        (folder / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"VM passed: {report['system']} serial login reached")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iso", default=os.getenv("ISO"))
    parser.add_argument("--sha256", default=os.getenv("ISO_SHA256", ""))
    parser.add_argument("--code", default=os.getenv("OVMF_CODE"))
    parser.add_argument("--vars", default=os.getenv("OVMF_VARS"))
    parser.add_argument("--accel", choices=("tcg", "kvm"), default=os.getenv("ACCEL", "tcg"))
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()
    if args.timeout < 1:
        parser.error("timeout must be positive")
    try:
        run(args)
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f"VM boot failed: {exc}")


if __name__ == "__main__":
    main()

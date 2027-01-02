# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Boot the live image through OVMF, with only disposable state."""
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
BUSES = {"virtio": "virtio-blk-pci", "nvme": "nvme", "sata": "ide-hd",
         "usb": "usb-storage,bus=xhci.0"}


def drive(path):
    """QEMU parses commas as option separators, even without a shell."""
    return str(path).replace(",", ",,")


def disk_words(number, path, bus):
    """A private disk that the guest may change. Its file grows only with what is written."""
    name = f"disk{number}"
    return ["-drive", f"if=none,id={name},format=raw,discard=unmap,detect-zeroes=unmap,"
                      f"file={drive(path)}",
            "-device", f"{BUSES[bus]},id={name},drive={name},serial={name}"]


def qemu_command(media, rom, variables, accel, *, usb=False, disks=(), options=SERIAL):
    """The words for a PC with the read-only image in its drive or on a stick. disks are pairs of a
    file and a bus. Without an image the PC starts from them and gets the options."""
    if accel not in ("tcg", "kvm"):
        raise ValueError("ACCEL must be tcg or kvm")
    if not media and not disks:
        raise ValueError("the PC has nothing to start from")
    image = f"format=raw,readonly=on,file={drive(media)}"
    # KVM's own interrupt controller sometimes loses the timer of the firmware, which then waits
    # for it forever: about one start of five on Linux 7.3. QEMU's controller lost none of 69.
    engine, processor = ("kvm,kernel-irqchip=split", "host") if accel == "kvm" else (accel, "max")
    return [
        "qemu-system-x86_64", "-no-user-config", "-nodefaults", "-no-reboot",
        "-run-with", "exit-with-parent=on",  # A test that is stopped leaves no guest behind.
        "-machine", "q35", "-accel", engine, "-cpu", processor,
        "-m", "1536", "-smp", "2", "-nic", "none", "-monitor", "none",
        "-device", "VGA", "-display", "none", "-serial", "stdio",
        "-sandbox", "on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny",
        "-drive", f"if=pflash,unit=0,format=raw,readonly=on,file={drive(rom)}",
        "-drive", f"if=pflash,unit=1,format=raw,file={drive(variables)}",
        "-device", "qemu-xhci,id=xhci",
        *([] if not media else ["-drive", f"if=none,id=stick,{image}", "-device",
                                "usb-storage,drive=stick,bus=xhci.0,removable=on"] if usb
          else ["-drive", f"if=ide,media=cdrom,{image}"]),
        *(word for number, disk in enumerate(disks) for word in disk_words(number, *disk)),
        *(["-smbios", "type=11,value=io.systemd.stub.kernel-cmdline-extra=" + drive(options)]
          if disks else []),
    ]


# The firmware prints this when it starts the loader, which then shows no menu until Esc.
LOADER = b"BdsDxe: starting"
# The boot menu on the serial port: a text that shows it is ready, the line of the first entry that
# takes kernel options, and how far down it stands.
MENU = b"SoftwareOS (safe graphics)"
ENTRY, ENTRY_LINE = b"start quiet splash", 2
KEY_DELAY = 0.08
SCREEN_DELAY = 0.5
# The firmware reads the serial port as well and can hand over an Esc two seconds late. The menu
# ignores it, but the editor would close.
LATE_ESC = 2.5
# The menu uses the serial port, but the kernel does not without these options.
CONSOLE = b" console=tty0 console=ttyS0,115200n8 loglevel=7"
LOGIN = re.compile(rb"SoftwareOS [^\r\n]*ttyS0[^\r\n]*[\r\n]+.*?login:", re.S)


FATAL = (b"Kernel panic", b"emergency shell", b"Press any key to continue")


def edit(options=b""):
    """Keys that add options to the first entry for this boot only. The ISO stays read-only.

    Ctrl-N goes down a line, Ctrl-E to its end and Ctrl-X boots.
    """
    return b"\x0e" * ENTRY_LINE + b"\x05" + CONSOLE + options + b"\x18"


def observe(proc, log, timeout, options=b"", goal=None, fatal=FATAL, *, installed=False):
    """Drive GRUB over COM1, keeping one deadline even if the guest goes silent.

    Open the hidden menu with Esc. Append kernel options for this boot and wait for goal instead of
    the serial login. An installed disk shows no menu.
    """
    deadline = time.monotonic() + timeout
    tail = b""
    stage = "boot file" if installed else "UEFI menu"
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
            if stage == "boot file" and LOADER in tail:
                stage = "serial login"
            if stage == "UEFI menu":
                if MENU not in tail:
                    if not keys and LOADER in tail:
                        # GRUB can miss the first key, so repeat it until the menu shows.
                        keys, next_key = b"\x1b" * 60, time.monotonic() + SCREEN_DELAY
                    continue
                stage, keys, tail = "GRUB editor", b"e", b""
                next_key = time.monotonic() + LATE_ESC
            elif stage == "GRUB editor" and ENTRY in tail:
                stage, keys, tail = "Linux kernel", edit(options), b""
                next_key = time.monotonic() + SCREEN_DELAY
            elif stage == "Linux kernel" and not keys and b"Linux version " in tail:
                stage, tail = "serial login", tail.split(b"Linux version ", 1)[1]
            if (installed or stage == "serial login") and (goal in tail if goal
                                                           else LOGIN.search(tail)):
                return
    raise TimeoutError(f"no {stage} within {timeout}s")


def run(args):
    if not args.iso:
        raise ValueError("set ISO and ISO_SHA256 from the builder (see the development guide in GetSoftwareOS/documentation)")
    iso = Path(args.iso).resolve()
    checksum = verify_iso(iso, args.sha256)
    rom, template = firmware(args.code, args.vars)
    root = Path("out/b02").resolve()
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
                    report["grub_input_hex"] = (b"e" + edit()).hex()
                    observe(proc, log, args.timeout)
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
    print("VM passed: serial login reached")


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

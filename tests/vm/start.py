# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Show each way a start can look, as a person at the screen sees it.

proposals/first-run.md of the documentation lists what the screen has to show. Each case here boots the ISO once
and checks one line of that table. The kernel gets no serial console, unlike in the other tests,
because Plymouth shows no picture beside one. A disk for changes adds the services that fail or
take long. The ISO stays read-only.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

import apps
import boot
import wireshark

LABEL = "SOSSTART"
CHANGES = f" {apps.CHANGES}={LABEL}"
READY = ["details", "ready to start"]
# Where the theme in profiles/live puts each picture: its size and its place from 0 to 1. Plymouth
# places the logo inside the free space, and the circle by its center.
LOGO, CIRCLE = ((256, 56), (0.5, 0.96)), ((32, 32), (0.5, 0.7))
# The S of the logo and the title bar of the start screen. Nothing else in a start has these colors.
BLUE, BAR = bytes.fromhex("8094ff"), bytes.fromhex("0808ff")
# The logo in the title bar, in white. The signs of the software list lie below it.
TITLE = Path(__file__).resolve().parents[2] / "assets/branding/console/softwareos-8x16.pbm"
TITLE_HEIGHT = 48


def service(target, need, purpose, command, options="DefaultDependencies=no"):
    """The files of one service that a target of the start wants or requires.

    More settings can follow the command, each on a line of its own.
    """
    unit = f"example-{purpose.split()[-1]}.service"
    folder = "/etc/systemd/system"
    return {f"{folder}/{unit}": (f"[Unit]\nDescription=Example that is {purpose}\n{options}\n"
                                 f"[Service]\nType=oneshot\nExecStart={command}\n").encode(),
            f"{folder}/{target}.d/{unit}.conf": f"[Unit]\n{need}={unit}\nAfter={unit}\n".encode()}


def crowd():
    """Services that end one after the other while the picture does, each with a message."""
    units = [service("multi-user.target", "Wants", f"number {number}", f"/usr/bin/sleep {number / 50}",
                     "After=systemd-user-sessions.service") for number in range(1, 41)]
    return {path: data for unit in units for path, data in unit.items()}


def kind(data):
    """Tell the picture, the start screen, other text and an empty screen apart in a PPM screenshot.

    Return the area of the PC maker's logo and the circle as well.
    """
    width, height = screen = tuple(map(int, data.split(maxsplit=3)[1:3]))
    pixels = data[-3 * width * height:]
    rows = [bytearray(pixels[start:start + 3 * width]) for start in range(0, len(pixels), 3 * width)]

    def cut(size, left, top):
        """Take one area out of the screenshot, so that only what is outside is left."""
        lines, part = rows[int(top):int(top) + size[1]], slice(3 * int(left), 3 * (int(left) + size[0]))
        found = b"".join(bytes(row[part]) for row in lines)
        for row in lines:
            row[part] = bytes(3 * size[0])
        return found

    logo = cut(LOGO[0], *((full - part) * at for full, part, at in zip(screen, *LOGO)))
    circle = cut(CIRCLE[0], *(full * at - part / 2 for full, part, at in zip(screen, *CIRCLE)))
    # The PC maker's logo can have any size. It is above the circle, in the middle.
    maker = cut((width * 3 // 5, height // 2), width / 5, height * 0.15)
    # The only text beside the pictures is one line under the circle.
    cut((width * 3 // 5, height // 20), width / 5, height * CIRCLE[1][1] + CIRCLE[0][1] / 2)
    if pixels.startswith(BAR * width):
        return "selector", maker, circle
    # QEMU's card shows stripes from top to bottom for a moment when its driver takes it over.
    if any(map(any, rows)) and pixels != pixels[:3 * width] * height:
        return "text", maker, circle
    return "picture" if BLUE in logo else "empty", maker, circle


def has_logo(data):
    """Whether a PPM screenshot shows the logo in its title bar. A plain font has letters there."""
    width, height = map(int, data.split(maxsplit=3)[1:3])
    pixels = data[-3 * width * height:]
    size, bits = TITLE.read_bytes().split(b"\n", 2)[1:]
    across = int(size.split()[0])
    for line in range(TITLE_HEIGHT):
        letters = "".join(f"{byte:08b}" for byte in bits[line * across // 8:(line + 1) * across // 8])
        first = 3 * (line * width + (width - across) // 2)
        wanted = b"".join(b"\xff" * 3 if bit == "1" else BAR for bit in letters)
        if pixels[first:first + 3 * across] != wanted:
            return False
    return True


class Guest:
    """One start of the ISO, driven through the virtual keyboard and the boot menu's serial port."""

    def __init__(self, proc, folder, timeout):
        self.proc, self.folder, self.timeout = proc, folder, timeout
        self.stages, self.last = [], None
        self.monitor = apps.Monitor(folder / "qmp.sock", time.monotonic() + 15)
        apps.handshake(self.monitor)

    def request(self, command, **arguments):
        return apps.selector.request(self.monitor, command, **arguments)

    def press(self, *names):
        apps.press(self.monitor, *names)

    def serial(self, text, timeout, *keys):
        """Wait until the serial port says this. Press the keys again and again until then."""
        deadline = time.monotonic() + timeout
        while text not in (self.folder / "serial.log").read_bytes():
            if time.monotonic() >= deadline or self.proc.poll() is not None:
                raise TimeoutError(f"the serial port never said {text.decode()}")
            if keys:
                self.press(*keys)
            time.sleep(0.1)

    def menu(self):
        """Open the hidden menu as a person does, with Esc more than once. It must stay open."""
        self.serial(boot.MENU, 15, "esc")
        for _ in range(2):
            self.press("esc")
        time.sleep(boot.SCREEN_DELAY)
        if b"grub>" in (self.folder / "serial.log").read_bytes():
            raise RuntimeError("Esc leaves the boot menu for a command line")

    def start(self, options="", down=0):
        """Let the first entry start by itself, or pick another one or more kernel options."""
        self.serial(boot.LOADER, self.timeout // 4)
        self.begin = time.monotonic()
        if not options and not down:
            return
        self.menu()
        for _ in range(down):
            self.press("down")
        if options:
            self.press("e")
            self.serial(boot.ENTRY, 15)
            time.sleep(boot.SCREEN_DELAY)
            for _ in range(boot.ENTRY_LINE):
                self.press("ctrl", "n")
            self.press("ctrl", "e")
            apps.type_text(self.monitor, options)
            self.press("ctrl", "x")
        else:
            self.press("ret")
        self.begin = time.monotonic()

    def keep(self, label):
        self.request("screendump", filename=str((self.folder / f"{label}.png").resolve()), format="png")

    def look(self):
        """Look until two screens in a row agree. One alone can hit a change of the graphics driver."""
        shot = self.folder / "screen.ppm"
        previous = None
        while previous != self.last or previous is None:
            previous = self.last
            self.request("screendump", filename=str(shot.resolve()))
            self.last, maker, circle = kind(shot.read_bytes())
        if not self.stages or self.stages[-1][0] != self.last:
            self.stages.append((self.last, round(time.monotonic() - self.begin, 1)))
            self.keep(f"{len(self.stages):02}-{self.last}")
        return self.last, maker, circle

    def wait(self, wanted, timeout):
        """Wait until the screen shows one kind."""
        deadline = time.monotonic() + timeout
        while self.look()[0] != wanted:
            if time.monotonic() >= deadline:
                raise TimeoutError(f"no {wanted}")
            time.sleep(0.1)

    def picture(self, label="picture"):
        """The start picture with a circle that turns. Return the area of the PC maker's logo."""
        self.wait("picture", self.timeout)
        circles, deadline = set(), time.monotonic() + 5
        while len(circles) < 3:
            found, maker, circle = self.look()
            if found not in ("picture", "empty") or time.monotonic() >= deadline:
                raise RuntimeError("the loading circle stands still")
            if any(circle):
                circles.add(circle)
            time.sleep(0.1)
        self.keep(label)
        print(f"Passed {label} after {self.stages[-1][1]} s", flush=True)
        return maker

    def text(self, label, *expected, timeout=None, reject=()):
        apps.screen(self.monitor, self.folder, label, expected, timeout or self.timeout, reject)

    def ends(self, how):
        """The guest leaves by itself. QEMU ends in place of a restart."""
        if self.proc.wait(timeout=self.timeout):
            raise RuntimeError(f"the guest did not {how}")
        print(f"Passed {how}", flush=True)


def finish(guest):
    """From the picture straight to the start screen, with no list of messages in between."""
    guest.wait("selector", guest.timeout)
    kinds = [stage for stage, _ in guest.stages]
    if "text" in kinds[kinds.index("picture"):]:
        raise RuntimeError("messages appear between the picture and the start screen")
    guest.text("ready", *READY)
    guest.look()
    if not has_logo((guest.folder / "screen.ppm").read_bytes()):
        raise RuntimeError("the start screen has no logo")


def normal(guest):
    """Nobody presses a key. The PC maker's logo stays from the firmware to the picture."""
    guest.start()
    deadline = time.monotonic() + guest.timeout
    while (screen := guest.look())[0] != "picture":
        if not any(screen[1]):
            raise RuntimeError("the firmware's logo goes away before the picture")
        if time.monotonic() >= deadline:
            raise TimeoutError("no picture")
        time.sleep(0.1)
    maker = guest.picture()
    if not any(maker) or BLUE in maker:
        raise RuntimeError("the firmware's logo is missing")
    finish(guest)


def safe(guest):
    """Without a graphics driver the picture, the start screen and applications still work."""
    guest.start(down=1)
    guest.picture()
    finish(guest)
    guest.press("g")
    guest.text("graphics", "graphics passed")
    guest.press("down")
    guest.press("ret")
    guest.text("application", *wireshark.START)


def no_maker(guest):
    guest.start(" bgrt_disable")
    if BLUE not in guest.picture():
        raise RuntimeError("the emblem is missing")
    finish(guest)


def slow(guest):
    guest.start(CHANGES)
    guest.picture()
    guest.press("esc")  # The start file prints nothing, so messages follow with those of the system.
    guest.text("messages", "example that is slow", timeout=30)
    guest.press("esc")
    guest.picture("picture again")
    guest.text("one minute", "still starting", "press esc for details", timeout=90)
    guest.press("esc")
    guest.text("details", "example that is slow", timeout=15)
    guest.text("ready", *READY)
    guest.request("system_powerdown")
    guest.picture("shutdown")
    guest.ends("shut down")


def missing(guest):
    guest.start(" softwareos.medium=1999-01-01-00-00-00-00")
    guest.picture()
    guest.text("no medium", "could not start", "cannot find the usb stick", "stick again and compare", "restart")
    guest.press("ret")
    guest.ends("restart")


def required(guest):
    guest.start(CHANGES)
    guest.picture()
    guest.text("failure", "a system service failed", "example-required", "lost on restart")
    guest.press("ret")
    guest.ends("restart")


def optional(guest):
    guest.start(CHANGES)
    guest.picture()
    finish(guest)
    guest.press("h")
    guest.text("report", "service-failed", "example-optional", timeout=90)


def panic(guest):
    guest.start(CHANGES)
    guest.picture()
    guest.text("panic", "kernel panic", "reboot your computer")


# Each case with what the disk for changes adds to the system
CASES = {
    "normal": (normal, None),
    "safe-graphics": (safe, None),
    "no-maker-logo": (no_maker, None),
    "slow": (slow, {
        **service("sysinit.target", "Wants", "slow", "/usr/bin/sleep 80"),
        **service("multi-user.target", "Wants", "slow to stop",
                  "/usr/bin/true\nExecStop=/usr/bin/sleep 4\nRemainAfterExit=yes", "")}),
    "missing-medium": (missing, None),
    "required-service": (required, service("local-fs.target", "Requires", "required", "/usr/bin/false")),
    "other-service": (optional, {
        **service("multi-user.target", "Wants", "optional", "/usr/bin/false"), **crowd()}),
    "kernel-stop": (panic, service("sysinit.target", "Wants", "a panic",
                                   "/usr/bin/sh -c 'sleep 3; echo c >/proc/sysrq-trigger'")),
}


def run(name, iso, pair, folder, accel):
    folder.mkdir()
    steps, inputs = CASES[name]
    shutil.copyfile(pair[1], folder / "OVMF_VARS.fd")
    command = boot.qemu_command(iso, pair[0], folder / "OVMF_VARS.fd", accel)
    command[command.index("stdio")] = "file:serial.log"
    command += ["-qmp", "unix:qmp.sock,server=on,wait=off"]
    if inputs:
        disk = apps.overlay_disk(folder, LABEL, inputs)
        command += ["-drive", f"if=virtio,format=raw,file={boot.drive(disk)}"]
    with (folder / "qemu.log").open("wb") as errors, \
            subprocess.Popen(command, cwd=folder, stderr=errors) as proc:
        guest = None
        try:
            guest = Guest(proc, folder, 120 if accel == "kvm" else 540)
            result = steps(guest) or {}
            return {**result, "stages": guest.stages}
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
            return {"error": str(error) or type(error).__name__, "stages": guest and guest.stages}
        finally:
            if guest:
                guest.monitor.close()
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


def main(names):
    if not set(names) <= set(CASES):
        raise ValueError(f"choose from {' '.join(CASES)}")
    iso = Path(os.environ["ISO"]).resolve()
    checksum = boot.verify_iso(iso, os.environ["ISO_SHA256"])
    pair = boot.firmware(os.getenv("OVMF_CODE"), os.getenv("OVMF_VARS"))
    accel = os.getenv("ACCEL", "tcg")
    base = Path("out/start").resolve()
    base.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="run-", dir=base))
    print(f"Start evidence: {root}", flush=True)
    results = {}
    for name in names:
        print(f"Case {name}", flush=True)
        results[name] = run(name, iso, pair, root / name, accel)
        if "error" in results[name]:
            print(f"Failed {name}: {results[name]['error']}", flush=True)
    passed = not any("error" in result for result in results.values())
    (root / "report.json").write_text(json.dumps({
        "iso_sha256": checksum, "accel": accel, "status": "passed" if passed else "failed",
        "firmware": {str(path): boot.digest(path) for path in pair}, "cases": results,
    }, indent=2) + "\n")
    if not passed:
        raise RuntimeError(f"see {root}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", nargs="*", help=f"{', '.join(CASES)}. Default: all")
    try:
        main(parser.parse_args().case or list(CASES))
    except (KeyError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Start VM failed: {error}")
    print("Every start shows what the plan says")

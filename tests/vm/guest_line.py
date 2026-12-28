# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Runs in a test guest and answers its runner over a line that is not a network card.

Test guests only. apps.run() hands this to a running guest, and it is never in an ISO.
"""
import json
from pathlib import Path
import subprocess
import time

NAME = "org.softwareos.look"


def output(*command, **options):
    result = subprocess.run(command, capture_output=True, text=True, **options)
    if result.returncode:
        raise RuntimeError(f"{command[0]}: {result.stderr.strip()}")
    return result.stdout


def until(check, seconds=20):
    end, problem = time.monotonic() + seconds, "nothing yet"
    while time.monotonic() < end:
        try:
            if value := check():
                return value
        except (OSError, RuntimeError) as error:
            problem = error
        time.sleep(0.2)
    raise TimeoutError(f"{check.__name__}: {problem}")


def memory():
    """The memory of the PC and what programs could still use of it, in KiB"""
    rows = dict(line.split(":") for line in Path("/proc/meminfo").read_text().splitlines())
    return {"total_kib": int(rows["MemTotal"].split()[0]),
            "available_kib": int(rows["MemAvailable"].split()[0])}


def volume():
    """What the person's sound service says, which starts for the question"""
    return output("/usr/bin/wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@", user=1000, group=1000,
                  extra_groups=[], env={"XDG_RUNTIME_DIR": "/run/user/1000"}).strip()


def console():
    """The text of the first console, without its frames and without the letters of its keys, which
    the start screen draws itself"""
    with open("/dev/vcsa1", "rb", buffering=0) as screen:
        _, columns = screen.read(2)
    with open("/dev/vcsu1", "rb", buffering=0) as screen:
        lines = iter(lambda: screen.read(4 * columns), b"")
        text = "\n".join(line.decode("utf-32-le").rstrip() for line in lines)
    own = (("\u2500", "\u257f"), ("\uf000", "\uf0ff"))
    return "".join(" " if any(first <= letter <= last for first, last in own) else letter
                   for letter in text)


def serve(answer):
    """Answer every line of the runner with one line of JSON until the guest ends."""
    with open(f"/dev/virtio-ports/{NAME}", "r+b", buffering=0) as port:
        while True:
            command = port.readline().decode().split()
            if not command:
                time.sleep(0.2)
                continue
            try:
                reply = {"text": console()} if command == ["console"] else answer(*command)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
                reply = {"error": str(error)}
            rest = memoryview(json.dumps(reply).encode() + b"\n")
            while rest:  # The port takes only so much at once.
                rest = rest[port.write(rest):]

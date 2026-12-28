# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""What runs for sound in the test guest, and with which rights.

Test guest only. sound.py hands this to a running guest, and it is never in an ISO.
"""
import os
from pathlib import Path

from guest_line import memory, output, serve

SERVICES = {"pipewire", "pipewire-pulse", "wireplumber"}


def services():
    """The person's sound services, and which of them have a thread that the kernel runs first"""
    found = {}
    for folder in Path("/proc").glob("[0-9]*"):
        try:
            # Two of them are the same program.
            unit = (folder / "cgroup").read_text().strip().rpartition("/")[2]
            name = unit.removesuffix(".service")
            if name in SERVICES:
                found[name] = any(os.sched_getscheduler(int(thread.name)) != os.SCHED_OTHER
                                  for thread in (folder / "task").iterdir())
        except OSError:
            pass  # It has just ended, or it is a thread of the kernel.
    return found


def volume():
    """What the person's sound service says, which starts for the question"""
    return output("/usr/bin/wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@", user=1000, group=1000,
                  extra_groups=[], env={"XDG_RUNTIME_DIR": "/run/user/1000"}).strip()


def bar():
    """Whether the first console starts with the bar: the letters of the logo, or the name"""
    with open("/dev/vcsa1", "rb", buffering=0) as screen:
        _, columns = screen.read(2)
    with open("/dev/vcsu1", "rb", buffering=0) as screen:
        text = b"".join(screen.read(4 * columns) for _ in range(3)).decode("utf-32-le")
    return "SoftwareOS" in text or any("\uf000" <= letter <= "\uf0ff" for letter in text)


def running(word):
    """Whether a program with this word in its command runs"""
    for folder in Path("/proc").glob("[0-9]*"):
        try:
            if word.encode() in (folder / "cmdline").read_bytes().split(b"\0"):
                return True
        except OSError:
            pass  # It has just ended.
    return False


def answer(command, *words):
    if command == "volume":
        return {"volume": volume()}
    if command == "running":
        return {"running": running(*words)}
    if command == "read":
        path = Path("/home/live", *words)
        return {"file": path.read_text() if path.exists() else ""}
    return memory() | {"services": services(), "bar": bar()}


if __name__ == "__main__":
    serve(answer)

# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Listen to a guest's sound card while a person uses the sound screen and the terminal.

QEMU writes what the card plays into a file. The runner looks for the tone in it, compares how loud
it is, and checks that nothing of the sound services stays behind. The guest has no network.
"""
from array import array
from pathlib import Path
import subprocess
import sys
import time
from typing import NamedTuple

import apps
import sound_guest

RECORD, HEAD = "sound.wav", 44  # QEMU completes the head of the file only at the end.
RATE, CHANNELS = 44_100, 2
PITCH = 440  # The test tone, in Hz
QUIET = 60   # of 32,767. The card itself adds no noise.
# Typing takes a quarter of a second for each letter, so the long command is in a file.
VOLUME = "wpctl get-volume @DEFAULT_AUDIO_SINK@\n"
# What the services and the sound screen may need together
LIMIT_MIB = 40


class Tone(NamedTuple):
    seconds: float
    pitch: float
    height: int
    pauses: int  # A busy computer can stop its guest for a moment while the card plays on.


def tone(data):
    """The part of a recording that can be heard, or None for silence"""
    left = array("h", data[:len(data) // 4 * 4])[::CHANNELS]
    loud = [place for place, value in enumerate(left) if abs(value) > QUIET]
    if not loud:
        return None
    part = left[loud[0]:loud[-1] + 1]
    rises = sum(before < 0 <= after for before, after in zip(part, part[1:]))
    # A wave of the tone has silence for a few samples only, where it crosses zero.
    pauses = [after - before for before, after in zip(loud, loud[1:]) if after - before > RATE // 200]
    seconds = (len(part) - sum(pauses)) / RATE
    return Tone(round(seconds, 2), round(rises / seconds, 1), max(map(abs, part)), len(pauses))


class Guest(apps.Guest):
    def __init__(self, monitor, folder):
        super().__init__(monitor, folder)
        self.place = HEAD

    def listen(self, label, wanted=True):
        """What the card has played since the last time. It has to be the tone, or silence."""
        path, size = self.folder / RECORD, 0
        for _ in range(60):
            time.sleep(0.5)
            before, size = size, path.stat().st_size
            if size != before:
                continue
            # A card that has just been opened plays a moment of silence first.
            found = tone(path.read_bytes()[self.place:size])
            if found or not wanted:
                break
        self.place = max(size, HEAD)
        if wanted and not (found and found.seconds > 0.8 and abs(found.pitch - PITCH) < 5
                           and found.pauses < 3):
            shown = self.folder / "no-tone.png"
            apps.selector.request(self.monitor, "screendump", filename=str(shown.resolve()),
                                  format="png")
            raise RuntimeError(f"{label}: the card played {found}, not the tone, see {shown}")
        if not wanted and found:
            raise RuntimeError(f"{label}: the card played {found}, not silence")
        print(f"Passed {label}: {found or 'silence'}", flush=True)
        return found

    def rests(self, label):
        """Without an application nothing of the sound services runs."""
        for _ in range(20):
            if not (state := self.look(label, "state"))["services"]:
                return state
            time.sleep(0.5)
        raise RuntimeError(f"{label}: {', '.join(state['services'])} still runs")

    def types(self, command, result):
        """Type a command into the terminal and wait until it has written its last word."""
        apps.type_text(self.monitor, f"({command}) > {result} 2>&1\n")
        for _ in range(60):
            if text := self.ask(f"read {result}")["file"]:
                return text.strip()
            time.sleep(0.5)
        raise RuntimeError(f"the terminal never ran {command}")


def runs(state, *names):
    """Exactly these services run, each with a thread that the kernel runs first."""
    if state["services"] != dict.fromkeys(names, True):
        raise RuntimeError(f"the sound services run like this: {state['services']}")


def needs(before, after):
    """How much less memory programs can still use, in MiB"""
    return round((before["available_kib"] - after["available_kib"]) / 1024, 1)


def screen(guest, before):
    """Volume, mute and the test tone"""
    guest.press("s")
    guest.sees("sound", "sound", "output", "volume", "40 %", "in use", "mute", "test tone")
    state = guest.look("sound", "state")
    runs(state, "pipewire", "wireplumber")
    if (needed := needs(before, state)) > LIMIT_MIB:
        raise RuntimeError(f"sound needs {needed} MiB, more than {LIMIT_MIB}")
    print(f"Passed sound needs {needed} MiB while it is used", flush=True)
    guest.press("t")
    first = guest.listen("test tone")
    guest.press("right", "right", "right", "right")
    guest.sees("louder", "60 %")
    guest.press("t")
    second = guest.listen("louder")
    if second.height < 2 * first.height:
        raise RuntimeError(f"the louder tone is {second.height} high after {first.height}")
    guest.press("m")
    guest.sees("muted", "muted", "sound on")
    guest.press("t")
    guest.listen("muted", wanted=False)
    guest.press("m")
    guest.sees("sound-on", "60 %")
    guest.press("esc")
    guest.sees("start", "sound", "terminal")
    guest.rests("after the sound screen")
    return {"needs_mib": needed, "tone": first, "louder": second}


def terminal(guest, before):
    """The terminal stays below the bar, ends with everything it started, and plays sound."""
    guest.press("t")
    guest.sees("terminal", "type exit to go back", "live@softwareos")
    state = guest.look("terminal", "state")
    needed = needs(before, state)
    print(f"Passed the terminal needs {needed} MiB while it is open", flush=True)
    if (found := guest.types("id -un; tty", "who")) != "live\n/dev/pts/0":
        raise RuntimeError(f"the terminal says {found}")
    print("Passed the terminal runs commands of the account", flush=True)
    # The last one resets the whole console, and then the bar comes back with the next line.
    for label, command in (("filled", "seq 200"), ("cleared", "clear"), ("reset", "printf '\\033c'")):
        guest.type(f"{command}\n")
        guest.sees(label, "live@softwareos")
        time.sleep(0.5)
        if not guest.look(label, "state")["bar"]:
            raise RuntimeError(f"the bar with the logo is gone after {command}")
    print("Passed the bar with the logo stays", flush=True)
    guest.type("sudo true\n")
    guest.sees("sudo", "softwareos has no sudo", "press a on the start screen")
    # It uses the interface of PulseAudio, as nearly all applications do.
    guest.type("paplay /srv/tone.wav\n")
    guest.listen("a program plays")
    runs(guest.look("playing", "state"), "pipewire", "pipewire-pulse", "wireplumber")
    if (found := guest.types(". /srv/volume", "v0")) != "Volume: 0.60":
        raise RuntimeError(f"the volume did not stay: {found}")
    print("Passed the volume of the sound screen stayed", flush=True)
    guest.type("sleep 987 &\n")
    if not guest.ask("running 987")["running"]:
        raise RuntimeError("the program in the background never ran")
    guest.type("exit\n")
    guest.sees("closed", "terminal closed", "sound")
    if guest.ask("running 987")["running"]:
        raise RuntimeError("a program in the background outlived the terminal")
    guest.rests("after the terminal")
    print("Passed nothing stays behind", flush=True)
    return needed


def volume_keys(guest):
    """They work while a window is open. The one of the graphics check closes after 8 seconds."""
    guest.press("g")
    apps.screen(guest.monitor, guest.folder, "window", ("graphics check is running",), 60)
    found = [guest.look("volume", "volume")["volume"]]
    for key in ("volumeup", "volumedown", "audiomute", "audiomute"):
        guest.press(key)
        time.sleep(0.3)
        found.append(guest.look(key, "volume")["volume"])
    guest.sees("window-closed", "graphics passed")
    if found != [f"Volume: {value}" for value in ("0.60", "0.65", "0.60", "0.60 [MUTED]", "0.60")]:
        raise RuntimeError(f"the volume keys gave {found}")
    print("Passed the volume keys", flush=True)
    # The question for the volume started the services. The sound screen stops them again.
    guest.press("s")
    guest.sees("sound-again", "60 %")
    guest.press("esc")
    guest.rests("after the volume keys")


def wav():
    """The tone for the program in the terminal, one second with 48,000 Hz"""
    from math import sin, tau
    data = array("h", (round(9000 * sin(tau * PITCH * n / 48_000)) for n in range(48_000))).tobytes()
    number = lambda value, size=4: value.to_bytes(size, "little")
    return (b"RIFF" + number(36 + len(data)) + b"WAVEfmt " + number(16) + number(1, 2) * 2
            + number(48_000) + number(96_000) + number(2, 2) + number(16, 2)
            + b"data" + number(len(data)) + data)


def workflow(monitor, folder, _disk, timeout):
    guest = Guest(monitor, folder)
    guest.starts(timeout)
    before = guest.rests("start")
    report = screen(guest, before)
    report["terminal_mib"] = terminal(guest, before)
    volume_keys(guest)
    return report | {"before": before, "after": guest.rests("end")}


def devices(folder):
    # QEMU's mixer counts a decibel as a fixed part of the height. Without it the guest does the
    # volume itself, as it does for cards without a mixer.
    return ["-audiodev", f"wav,id=sound,path={folder}/{RECORD}", "-device", "intel-hda",
            "-device", "hda-output,audiodev=sound,mixer=off", *apps.line(folder)]


if __name__ == "__main__":
    try:
        inputs = {"/srv/tone.wav": wav(), "/srv/volume": VOLUME.encode()}
        apps.run("sound", "SOSSOUND", apps.helper(sound_guest) | inputs, workflow, devices=devices)
    except (KeyError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Sound VM failed: {error}")
    print("The sound card plays what applications play, and the terminal works")

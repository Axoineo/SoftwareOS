# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Use the window buttons of every live application with a mouse, as a person does.

Every application opens a second window with Ctrl+O. Alt+Tab must switch to the main window and
back in at least one of them. The close button must close the second window alone. A window that
hides itself must come back with a click on the empty screen. The main window must then maximize,
move and change its size, and its own close button must end the session. The other runners use
only the keyboard, so they passed while every button was dead on the H01 test PC.
"""
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import NamedTuple

import apps
import window_guest

ROOT = Path(__file__).resolve().parents[2]
# labwc's default theme: the title bar colour of the window in use, and the size of a button.
TITLE = re.compile(b"(?:%b){64,}" % re.escape(bytes.fromhex("e1dedb")))
BUTTON = 26
# What each application shows once it takes input. Others only need their name on the screen.
READY = {"blender": ["blender", "render", "animation"],
         "wireshark": ["ready to load or capture", "no packets"]}


class Bar(NamedTuple):
    """The title bar of the window in use, in pixels, and the size of the display."""
    left: int
    top: int
    right: int
    display: tuple

    @property
    def width(self):
        return self.right - self.left


def title_bar(data):
    """Find the title bar in a PPM screenshot, or None while no window is in use."""
    width, height = map(int, data.split(maxsplit=3)[1:3])
    stride = 3 * width
    pixels = data[-stride * height:]
    runs = [(y, match.start() % stride // 3, (match.end() - y * stride) // 3)
            for y in range(height)
            for match in TITLE.finditer(pixels, y * stride, (y + 1) * stride)
            if match.start() % 3 == 0]
    if not runs:
        return None
    # Round corners shorten the first rows. The title and the icons divide the later ones.
    top = runs[0][0]
    rows = [run for run in runs if run[0] < top + BUTTON]
    return Bar(min(r[1] for r in rows), top, max(r[2] for r in rows), (width, height))


def look(monitor, folder):
    shot = folder / "screen.ppm"
    apps.selector.request(monitor, "screendump", filename=str(shot.resolve()))
    return title_bar(shot.read_bytes())


def expect(monitor, folder, label, timeout, wanted):
    """Wait until the window in use is where wanted(bar) accepts it, and stays there."""
    deadline = time.monotonic() + timeout
    before = None
    while True:
        bar = look(monitor, folder)
        if bar and bar == before and wanted(bar):
            apps.selector.request(monitor, "screendump", format="png",
                                  filename=str((folder / f"{label}.png").resolve()))
            print(f"Passed {label} at {tuple(bar[:3])}", flush=True)
            return bar
        before = bar
        if time.monotonic() >= deadline:
            raise TimeoutError(f"no {label}, the window in use is at {bar}, see {folder}/screen.ppm")
        time.sleep(0.5)


def expect_empty(monitor, folder):
    for _ in range(20):
        if look(monitor, folder) is None:
            return print("Passed hidden", flush=True)
        time.sleep(0.5)
    raise TimeoutError(f"the window never went away, see {folder}/screen.ppm")


def send(monitor, *events):
    apps.selector.request(monitor, "input-send-event", events=list(events))
    time.sleep(0.1)


def move(monitor, display, x, y):
    # QEMU counts from 0 to 32767 across the display.
    send(monitor, *({"type": "abs", "data": {"axis": axis, "value": round((at + 0.5) * 32767 / size)}}
                    for axis, at, size in zip("xy", (x, y), display)))


def button(monitor, down):
    send(monitor, {"type": "btn", "data": {"button": "left", "down": down}})


def click(monitor, display, x, y, times=1):
    move(monitor, display, x, y)
    for _ in range(times):
        button(monitor, True)
        button(monitor, False)
    # A button under the pointer changes its color, and the title bar would measure shorter.
    move(monitor, display, display[0] // 2, display[1] // 2)


def drag(monitor, display, start, by):
    """Press, move in small steps as a hand does, and release."""
    move(monitor, display, *start)
    button(monitor, True)
    for step in range(1, 11):
        move(monitor, display, *(at + way * step / 10 for at, way in zip(start, by)))
    button(monitor, False)


def exercise(guest, folder, app_id, name, timeout):
    monitor = guest.monitor
    folder.mkdir()
    apps.select(monitor, folder, name)
    apps.screen(monitor, folder, "started", READY.get(app_id, [name.lower()]), timeout)
    main = expect(monitor, folder, "main window", 30, bool)
    display = main.display

    def title(bar):
        return (bar.left + bar.right) // 2, bar.top + BUTTON // 2

    def click_button(bar, from_right):
        click(monitor, display, bar.right - BUTTON * from_right + BUTTON // 2, title(bar)[1])

    # Blender sends keys to the area under the pointer. It starts with an open splash, and
    # without a GPU with a message about Vulkan on top of it. Escape closes one at a time.
    move(monitor, display, main.left + main.width // 2, (main.top + display[1]) // 2)
    for _ in range(2):
        apps.press(monitor, "esc")
        time.sleep(1)
    apps.press(monitor, "ctrl", "o")
    second = expect(monitor, folder, "second window", 60, lambda bar: bar != main)
    # A dialog that needs an answer keeps the focus, so not every application can switch here.
    apps.press(monitor, "alt", "tab")
    switched = expect(monitor, folder, "alt tab", 20, lambda bar: bar in (main, second)) == main
    if switched:
        apps.press(monitor, "alt", "tab")
        expect(monitor, folder, "alt tab back", 20, lambda bar: bar == second)
    click_button(second, 1)
    expect(monitor, folder, "second window closed", 20, lambda bar: bar == main)

    guest.look(f"{app_id} hidden", "hide")
    expect_empty(monitor, folder)
    click(monitor, display, display[0] // 2, display[1] // 2)
    expect(monitor, folder, "back after a click", 20, lambda bar: bar == main)

    click(monitor, display, *title(main), times=2)
    other = expect(monitor, folder, "double click", 20, lambda bar: bar.width != main.width)
    click_button(other, 2)
    expect(monitor, folder, "maximize button", 20, lambda bar: bar.width == main.width)
    small = min(main, other, key=lambda bar: bar.width)
    if small is other:
        click_button(main, 2)
        small = expect(monitor, folder, "smaller window", 20, lambda bar: bar.width == other.width)

    # The left side may leave the display, so only the top and the right side count.
    drag(monitor, display, title(small), (-60, 40))
    moved = expect(monitor, folder, "moved", 20,
                   lambda bar: bar.top > small.top + 20 and bar.right < small.right - 20)
    # Outwards, because an application can refuse to get smaller. The move made room for it.
    drag(monitor, display, (moved.right, moved.top + 200), (50, 0))
    wide = expect(monitor, folder, "resized", 20, lambda bar: bar.right > moved.right)
    click_button(wide, 1)
    apps.returned(monitor, folder, name)
    return {"main": main, "second": second, "switched": switched, "moved": moved, "resized": wide}


def workflow(monitor, folder, _disk, timeout):
    guest = apps.Guest(monitor, folder)
    catalog = apps.selector.reviewed()
    ids = [path.stem for path in apps.selector.selected(ROOT / "profiles/live/applications.toml")]
    seen = {key: exercise(guest, folder / key, key, catalog[key]["name"], timeout) for key in ids}
    if not any(result["switched"] for result in seen.values()):
        raise RuntimeError("Alt+Tab did not reach another window in any application")
    return {"windows": seen}


if __name__ == "__main__":
    try:
        apps.run("windows", "SOSWIN", apps.helper(window_guest), workflow, devices=apps.line)
    except (KeyError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Window VM failed: {error}")
    print("Every window button works with a mouse")

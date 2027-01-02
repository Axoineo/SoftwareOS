# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Install software from a small copy of Flathub in a disposable guest, as a person would.

Everything happens on the console, from the first start to removing software later. The copy lies
in a network that only this test and the guest share, so nothing goes to Flathub or anywhere else.
"""
import argparse
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

import apps
import flathub_copy as flathub
import software_guest
import sound_guest

LABEL = "SOFTWAREOSC02"
THIS_PC = "10.0.2.2"  # What QEMU calls the computer around the guest
FOLDERS = ["Documents", "Downloads", "Music", "Pictures", "Videos"]
OWN = {"cache", "config", "data"}  # Folders of the application itself
# What every sandbox of Flatpak has, and what belongs to the graphics card and to sound
DEVICES = {"console", "core", "fd", "full", "null", "ptmx", "pts", "random", "shm", "stderr",
           "stdin", "stdout", "tty", "urandom", "zero"} | {"dri", "udmabuf", "snd"}
# Programs outside the sandbox: only the portal, which puts parts of it into a smaller one, and
# the sound service
OUTSIDE = {"logind": "no", "manager": "no", "outside": "no", "portal": "yes", "sound": "yes"}
LIBRARIES = [flathub.PLATFORM, f"{flathub.PLATFORM}.GL.default"]
# The goal of the benchmark guide for the start screen
LIMIT_MIB = 200


def devices(folder):
    if not flathub.is_alone():
        raise RuntimeError("the guest would reach the network of this computer")
    return ["-netdev", "user,id=net", "-device", "e1000e,netdev=net,id=cable",
            "-audiodev", "none,id=sound", "-device", "intel-hda",
            "-device", "hda-output,audiodev=sound", *apps.line(folder)]


def rights(report):
    """What an application can reach beyond the decision in ADR 0015"""
    rows = {name: words for name, *words in (line.split() for line in report.splitlines())}
    visible = {name for name in rows["home"] if not name.startswith(".")}
    wanted = {"LANG": ["en_US.UTF-8"], "DISPLAY": []}
    wanted |= {name: [answer] for name, answer in OUTSIDE.items()}
    return ([f"the folder {name}" for name in sorted(visible ^ {*FOLDERS, *OWN})]
            + [f"the device {name}" for name in rows["dev"] if name not in DEVICES]
            + [f"{name}: {rows[name]}" for name, value in wanted.items() if rows[name] != value])


class Guest(apps.Guest):
    def __init__(self, monitor, folder, server):
        super().__init__(monitor, folder)
        self.server = server

    def mark(self, *names):
        """Search for each application, change its mark and leave the search again."""
        for name in names:
            apps.type_text(self.monitor, name.lower())
            self.press("spc", "esc")

    def until(self, label, happened):
        """Look again until something has happened in the guest, however slow this computer is."""
        for _ in range(60):
            if happened(self.look(label, "now")):
                return
            time.sleep(0.5)
        raise RuntimeError(f"{label}: nothing happened")

    def has(self, label, *names, primary="", parts=False, programs=(), command="look"):
        """Compare what is really there with what should be there."""
        for _ in range(20):
            state = self.look(label, command)
            # They stay for a moment after the last program that can play sound.
            if programs or not sound_guest.SERVICES.intersection(state["programs"]):
                break
            time.sleep(0.5)
        wanted = {"software": sorted(map(flathub.ident, names)),
                  "libraries": LIBRARIES if names else [],
                  "primary": flathub.ident(primary) if primary else "",
                  "programs": sorted(programs), "lost": 0}
        found = [f"{key} is {state[key]}, not {value}" for key, value in wanted.items()
                 if state[key] != value and not (parts and key in ("lost", "libraries"))]
        if bool(state["parts"]) != parts:
            found.append(f"parts of downloads: {state['parts']}")
        if state["scopes"]:
            found.append(f"still open: {state['scopes']}")
        if found:
            raise RuntimeError(f"{label}: {', '.join(found)}")
        print(f"Passed {label}: {', '.join(names) or 'nothing'} installed", flush=True)
        return state

    def connect(self):
        """The first start begins with the network, and connects only when a person asks."""
        self.sees("network", "not connected", "ethernet")
        self.press("home", "ret")

    def choose(self, name):
        """Highlight an installed application on the start screen."""
        self.press("home")
        for _ in range(8):
            try:
                return self.sees("choice", f"{name} is ready to start", timeout=1)
            except TimeoutError:
                self.press("down")
        raise RuntimeError(f"{name} is not on the start screen")

    def opens_list(self, *texts, first=True):
        how = ("your first choice is the primary" if first
               else "remove the mark of what shall go")
        self.sees("list", how, "album", "book", "chess", "draw", *texts)


def progress(text):
    """The two numbers of a line such as "140 MB of 300 MB", in kB"""
    size = r"(\d+(?:\.\d+)?) (kB|MB|GB)"
    found = re.search(f"{size} of {size}", text)
    if not found:
        raise RuntimeError("the page has no progress")
    here, unit, whole, other = found.groups()
    factor = {"kB": 1, "MB": 1_000, "GB": 1_000_000}
    return float(here) * factor[unit], float(whole) * factor[other]


def observed(server, steps):
    """Keep what the guest says about itself when a step fails."""
    def workflow(monitor, folder, _disk, timeout):
        server.heal()
        guest = Guest(monitor, folder, server)
        try:
            guest.welcome(timeout)
            guest.sees("network", "not connected", "ethernet")
            return steps(guest) or {}
        except (RuntimeError, TimeoutError):
            guest.look("failed")
            raise
    return workflow


def first(guest):
    """Choose, cancel, skip and start while something still loads."""
    server = guest.server
    state = guest.has("start")
    used = (state["total_kib"] - state["available_kib"]) // 1024
    if used > LIMIT_MIB:
        raise RuntimeError(f"programs cannot use {used} MiB of the memory")
    print(f"Passed programs can use all but {used} MiB of the memory", flush=True)
    guest.connect()
    guest.opens_list()
    guest.mark("draw", "book", "album")
    guest.sees("chosen", "primary: draw", "also: book, album")
    guest.press("ret")
    guest.sees("check", "nothing changes before you confirm", "3 to install")

    # Cancel goes back to the same choice. What has arrived stays until the person leaves.
    server.hold("Draw", "Book", "Album")
    guest.press("ret")
    guest.sees("loading", "draw", "primary", "downloading", "waiting", "progress")
    guest.until("loading", lambda state: state["parts"])
    guest.press("esc")
    guest.sees("canceled", "primary: draw", "also: book, album")
    guest.has("canceled", parts=True)
    guest.press("esc")
    guest.sees("without", "no software is installed yet")
    # The keys of the empty start screen work as well.
    guest.press("h")
    guest.sees("report", "hardware report", "computer", timeout=60)
    guest.press("esc")
    guest.sees("report-closed", "no software is installed yet")
    # Pressed by mistake, the display check ends at once and not after its minute.
    guest.press("d")
    guest.sees("watch", "displays for 60 seconds", "5", "seconds left", "cancel")
    guest.press("esc")
    guest.sees("watch-canceled", "display check canceled", timeout=5)
    guest.press("g")
    guest.sees("graphics", "graphics passed", timeout=60)
    guest.has("without")

    # Skip goes on with the next one, and nothing stays of the skipped one.
    server.hold("Book", "Album")
    guest.press("ret")
    guest.opens_list()
    guest.mark("draw", "book", "album")
    guest.press("ret", "ret")
    guest.sees("second", "draw", "primary ready", "downloading", "waiting", timeout=90)
    guest.press("s")
    guest.sees("skipped", "primary ready", "skipped", "downloading")

    # The primary application starts at once. The download waits for its end and then goes on.
    guest.press("ret")
    guest.until("running", lambda state: "app" in state["programs"])
    before = server.sent
    time.sleep(3)
    if server.sent != before:
        raise RuntimeError("the download did not wait for the running application")
    print("Passed the download waits for the primary application", flush=True)
    guest.sees("back", "draw ended", "skipped", "downloading")
    server.hold()
    guest.sees("done", "everything is done", "skipped", "ready")
    guest.press("ret")
    guest.sees("closed", "draw ended", "album", "ready to start")
    state = guest.has("closed", "Album", "Draw", primary="Draw")
    if found := rights(state["documents"][flathub.ident("Draw")]):
        raise RuntimeError(f"an application has other rights: {', '.join(found)}")
    print("Passed an application reaches only what it may", flush=True)
    return {"unavailable_mib": used}


def volume_keys(guest):
    """They work while an application is open. The one of this test stays for ten seconds."""
    ask = lambda: guest.look("volume", "volume")["volume"]
    guest.until("open", lambda state: "app" in state["programs"])
    # The first question starts the sound service, which needs a moment.
    guest.until("sound", lambda _: ask())
    before = float(ask().split()[1])
    found = []
    for key in ("volumeup", "volumedown", "audiomute", "audiomute"):
        guest.press(key)
        time.sleep(0.4)
        found.append(ask())
    wanted = [f"Volume: {before + 0.05:.2f}", f"Volume: {before:.2f}",
              f"Volume: {before:.2f} [MUTED]", f"Volume: {before:.2f}"]
    if found != wanted:
        raise RuntimeError(f"the volume keys gave {found}, not {wanted}")
    print("Passed the volume keys", flush=True)


def later(guest):
    """The next start of the PC, more software, another primary application and none at all."""
    guest.connect()
    guest.opens_list()
    guest.mark("draw", "book")
    guest.press("ret", "ret")
    guest.sees("done", "everything is done", "draw primary ready", "book ready")
    guest.press("ret")
    volume_keys(guest)
    guest.sees("closed", "draw ended", "draw is ready to start")
    guest.has("closed", "Book", "Draw", primary="Draw")
    guest.look("restart", "restart")
    guest.sees("next-start", "draw is ready to start", "add or remove", "book")

    guest.press("a")
    guest.opens_list("primary: draw also: book", first=False)
    guest.mark("book", "chess")
    guest.sees("exchange", "primary: draw also: chess")
    guest.press("ret")
    guest.sees("check", "1 to install", "1 to remove")
    guest.press("ret")
    guest.sees("exchanged", "everything is done", "chess ready")
    guest.press("esc")
    guest.sees("menu", "draw is ready to start", "chess")
    guest.has("exchanged", "Chess", "Draw", primary="Draw")

    guest.press("a")
    guest.opens_list("primary: draw also: chess", first=False)
    guest.press("ret")
    guest.sees("order", "[p] draw", "[x] chess", "nothing to install or remove")
    guest.press("down", "p")
    guest.sees("new-order", "[p] chess", "[x] draw")
    guest.press("ret")
    guest.sees("primary", "chess is ready to start", "draw")
    guest.has("primary", "Chess", "Draw", primary="Chess")

    guest.press("a")
    guest.opens_list(first=False)
    guest.mark("chess", "draw")
    guest.sees("nothing-chosen", "all software will be removed")
    guest.press("ret")
    guest.sees("check-removal", "2 to remove")
    guest.press("ret")
    guest.sees("removed", "removed: chess, draw", "no software is installed yet")
    state = guest.has("removed")
    if flathub.ident("Draw") not in state["documents"]:
        raise RuntimeError("a file that an application saved is gone")
    # Without software the next start asks again.
    guest.look("empty-start", "restart")
    guest.welcome()
    guest.opens_list()


def failures(guest):
    """No answer, a full disk, a lost part and a cable that comes loose"""
    server = guest.server
    server.still = True
    guest.connect()
    guest.sees("no-data", "waiting for data from flathub")
    server.silent, server.still = True, False
    guest.sees("no-list", "flathub does not answer", "continue without software", "try again")
    guest.look("full", "fill 610")
    server.heal()
    guest.press("ret")
    guest.opens_list()
    apps.type_text(guest.monitor, "draw ")
    guest.sees("no-room", "draw does not fit", "10 mb is free")
    guest.look("empty", "empty")
    guest.press("esc", "esc")
    guest.sees("without", "no software is installed yet")

    guest.press("ret")
    guest.opens_list()
    guest.mark("draw", "chess", "book")
    server.lose("Draw")
    guest.press("ret", "ret")
    guest.sees("no-primary", "failed: missing on flathub",
               "without the primary application nothing else is installed", "try again")
    if (state := guest.look("no-primary"))["software"] or state["parts"]:
        raise RuntimeError("something is left of the primary application that failed")
    guest.press("esc")
    guest.sees("chosen", "primary: draw also: chess, book")
    server.heal()
    server.hold("Chess")
    guest.press("ret", "ret")
    guest.sees("loading", "draw primary ready", "chess downloading")
    before, whole = progress(guest.text())

    # The download waits for the cable and goes on by itself. Meanwhile it promises nothing.
    guest.plug(False)
    guest.sees("offline", "the connection is gone", "draw primary ready", "network")
    text = guest.text()
    if progress(text)[1] != whole or "B/s" in text or " left" in text:
        raise RuntimeError("the page without a connection still promises something")
    guest.press("n")
    guest.sees("no-cable", "not connected")
    guest.press("esc")
    guest.sees("still-offline", "the connection is gone")
    guest.plug(True)
    guest.sees("online", "chess downloading")
    here, after = progress(guest.text())
    if after != whole or not before <= here <= whole:
        raise RuntimeError(f"{here} of {after} kB after the connection, {before} of {whole} before")
    print("Passed the progress stays true without a connection", flush=True)

    # One that fails does not stop the others, and another try helps.
    guest.look("little-room", "fill 540")  # 500 MB always stay free.
    server.heal()
    guest.sees("one-failed", "chess ready", "book failed: there is not enough space",
               "not everything could be installed", "try again")
    guest.look("room", "empty")
    guest.press("r")
    guest.sees("done", "everything is done", "book ready")
    guest.press("esc")
    guest.sees("menu", "draw is ready to start")
    guest.has("menu", "Book", "Chess", "Draw", primary="Draw")


def memory(guest):
    """A USB stick keeps nothing, so every page about software says so."""
    guest.connect()
    guest.opens_list()
    guest.mark("draw", "chess")
    guest.sees("chosen", "primary: draw also: chess", "in memory")
    guest.press("ret")
    warning = "software and files are only in memory. they are gone after a shutdown."
    guest.sees("check", "2 to install", warning)
    guest.press("ret")
    guest.sees("done", "everything is done", "chess ready", warning)
    guest.press("ret")
    guest.sees("closed", "draw ended", warning)
    guest.has("closed", "Chess", "Draw", primary="Draw")


ENDED = "ended with ctrl+alt+del"


def ends(guest):
    """Ctrl+Alt+Del leads back from everything that is open, and never restarts the PC."""
    guest.connect()
    guest.opens_list()
    start = guest.look("before", "uptime")
    # Without anything open the keys do nothing, also while software loads.
    for _ in range(3):
        guest.end()
    guest.mark("edit", "hang", "draw", "vim")
    guest.sees("chosen", "primary: edit also: hang, draw, vim")
    guest.server.hold("Vim")
    guest.press("ret", "ret")
    guest.sees("loading", "edit primary ready", "vim", "downloading", timeout=90)
    guest.end()
    guest.server.heal()
    guest.sees("done", "everything is done. ctrl+alt+del ends", "vim ready")

    # The program for a terminal has the whole console and no window. Older keys do not end it.
    guest.press("ret")
    guest.sees("edit", "first row linux console", "last row")
    rows = guest.text().split("\n")
    if not rows[0].startswith("FIRST ROW") or f"LAST ROW {len(rows)}" not in rows[-1]:
        raise RuntimeError(f"the program does not have all {len(rows)} rows: {rows[0]} {rows[-1]}")
    guest.press("q")
    guest.sees("edit-closed", "edit closed", "edit is ready to start", "ctrl+alt+del ends it")
    installed = ("Draw", "Edit", "Hang", "Vim")
    guest.has("edit-closed", *installed, primary="Edit")
    guest.press("ret")
    guest.sees("edit-again", "first row")
    guest.press("x")
    guest.sees("edit-failed", "edit stopped with error 7")
    for number in range(2):
        guest.press("ret")
        guest.sees(f"edit-open-{number}", "first row")
        guest.end()
        guest.sees(f"edit-ended-{number}", f"edit {ENDED}", timeout=10)
        guest.has(f"edit-ended-{number}", *installed, primary="Edit")
    print("Passed a program for a terminal", flush=True)

    # The real one. Ctrl+Z must not leave it asleep, since nobody could wake it again.
    guest.choose("vim")
    guest.press("ret")
    guest.sees("vim", "~", "all")
    guest.press("i")
    guest.type("good morning")
    guest.press("esc")
    apps.press(guest.monitor, "ctrl", "z")
    guest.type(":w Documents/note\n")
    guest.sees("vim-saved", "good morning", "written")
    guest.end()
    guest.sees("vim-ended", f"vim {ENDED}", timeout=10)
    guest.press("ret")
    guest.sees("vim-again", "~", "all")
    guest.type(":q\n")
    guest.sees("vim-closed", "vim closed")
    state = guest.has("vim-closed", *installed, primary="Edit")
    print("Passed Vim", flush=True)

    # Its window never comes, and it ignores every signal.
    guest.choose("hang")
    for number in range(2):
        guest.press("ret")
        guest.until("hangs", lambda state: "app" in state["programs"])
        time.sleep(2)
        guest.end()
        guest.sees(f"hang-ended-{number}", f"hang {ENDED}", timeout=15)
        guest.has(f"hang-ended-{number}", *installed, primary="Edit")
    # While the keyboard goes from the console to labwc, nobody may hear the keys. Whoever presses
    # them again gets out.
    guest.press("ret")
    for presses in range(1, 11):
        guest.end(pause=1)
        if ENDED in guest.text().lower():
            break
    guest.sees("hang-early", f"hang {ENDED}")
    print(f"Passed the keys right after the start, pressed {presses} times", flush=True)
    print("Passed an application that hangs without a window", flush=True)

    guest.press("t")
    guest.sees("terminal", "type exit to go back")
    guest.type("sleep 987\n")
    guest.end()
    guest.sees("terminal-ended", f"terminal {ENDED}", timeout=10)
    guest.has("terminal-ended", *installed, primary="Edit")
    guest.press("t")
    guest.sees("terminal-again", "type exit to go back")
    guest.type("exit\n")
    guest.sees("terminal-closed", "terminal closed")
    print("Passed the terminal", flush=True)

    # The window of the graphics check has the keyboard. It is the only window in this image.
    guest.press("g")
    guest.until("window", lambda state: "softwareos-wind" in state["programs"])
    time.sleep(1)
    guest.end()
    guest.sees("window-end", "graphics failed", timeout=10)
    guest.press("r")
    guest.sees("window-ended", "reload requested")
    guest.has("window-ended", *installed, primary="Edit")
    print("Passed a window with the keyboard", flush=True)

    # By default systemd restarts the PC at once after seven times in two seconds.
    for _ in range(14):
        guest.end(pause=0.1)
    time.sleep(5)
    guest.sees("still-here", "hang is ready to start")
    after = guest.look("after", "uptime")
    wanted = start | {"runtime": ["softwareos-end"]}
    if after != wanted:
        raise RuntimeError(f"the keys have left {after}, not {wanted}")
    print("Passed the PC never restarted", flush=True)


SCENARIOS = {"first": first, "later": later, "failures": failures, "memory": memory, "ends": ends}


def main(selected):
    base = Path("out/c02").resolve()
    base.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="copy-", dir=base))
    copy = flathub.Copy(folder, vim="ends" in selected)
    inputs = apps.helper(software_guest) | apps.hosts(THIS_PC) | copy.trust()
    flathub.alone()
    server = flathub.Server(copy)
    for name in selected:
        apps.run("c02", None if name == "memory" else LABEL, inputs,
                 observed(server, SCENARIOS[name]), devices=devices, size="2G")
        print(f"Passed {name}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", action="append", choices=SCENARIOS, help="default is all")
    try:
        main(parser.parse_args().scenario or SCENARIOS)
    except (KeyError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Software VM failed: {error}")

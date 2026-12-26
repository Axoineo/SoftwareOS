# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Connect a disposable guest by cable and by Wi-Fi from the start screen, without the internet.

QEMU plays a router at the end of the cable. network_guest.py plays one with Wi-Fi. Both answer
for Flathub's server, so the test does not depend on it and sends nothing to it.
"""
import argparse
import json
from pathlib import Path
import socket
import subprocess
import sys
import time

import apps
import network_guest as router
import selector

LABEL = "SOFTWAREOSN01"
UNITS = "/etc/systemd/system"
LIMIT_MIB = 20  # ADR 0014
# Where the two routers are. Each guest finds Flathub's server behind one of them.
CABLE, WIFI = "10.0.2", router.ROUTER.rsplit(".", 1)[0]
INPUTS = {
    "/srv/network_guest.py": Path(router.__file__).read_bytes(),
    f"{UNITS}/network-test.service":
        b"[Service]\nExecStart=/usr/bin/python3 -IB /srv/network_guest.py\n",
    f"{UNITS}/multi-user.target.d/network-test.conf": b"[Unit]\nWants=network-test.service\n",
}


def inputs(server):
    return INPUTS | {"/etc/hosts": f"127.0.0.1 localhost\n{server} dl.flathub.org\n".encode()}


def devices(folder):
    """A cable to a router without internet, and a line to network_guest.py that is no card."""
    return ["-chardev", "null,id=flathub",
            "-netdev", f"user,id=net,restrict=on,guestfwd=tcp:{CABLE}.100:443-chardev:flathub",
            "-device", "e1000e,netdev=net,id=cable",
            "-chardev", f"socket,id=look,path={folder}/look.sock,server=on,wait=off",
            "-device", "virtio-serial",
            "-device", "virtserialport,chardev=look,name=org.softwareos.network"]


class Guest:
    def __init__(self, monitor, folder):
        self.monitor, self.folder, self.looks = monitor, folder, {}
        self.line = socket.socket(socket.AF_UNIX)
        self.line.settimeout(30)
        self.line.connect(str(folder / "look.sock"))
        self.answers = self.line.makefile("rb")

    def look(self, label, command="look"):
        self.line.sendall(command.encode() + b"\n")
        state = json.loads(self.answers.readline())
        self.looks[label] = state
        (self.folder / "looks.json").write_text(json.dumps(self.looks, indent=1) + "\n")
        if "error" in state:
            raise RuntimeError(f"{label}: {state['error']}")
        return state

    def until_router(self, label, word):
        for _ in range(30):
            state = self.look(label)
            if word in state["router"]:
                return state
            if any(line.startswith("Traceback") for line in state["router"]):
                break
            time.sleep(1)
        raise TimeoutError(f"the test's router never said {word}: {state['router']}")

    def press(self, *keys):
        for key in keys:
            apps.press(self.monitor, key)

    def sees(self, label, *texts, timeout=60, reject=()):
        apps.screen(self.monitor, self.folder, label, texts, timeout, reject)

    def plug(self, connected):
        selector.request(self.monitor, "set_link", name="cable", up=connected)


def problems(state, place=None):
    """Every difference between the guest and the network policy of ADR 0014."""
    wanted = {None: (), CABLE: router.UNITS[1:], WIFI: router.UNITS}[place]
    found = [f"{unit} is {now}" for unit, now in state["units"].items()
             if (now == "active") != (unit in wanted)]
    if state["places"] != ([place] if place else []):
        found.append(f"addresses in {state['places']}")
    if not place:
        found += [f"still on: {line}" for line in state["sockets"]]
    if place != WIFI:
        found += [f"stored: {name}" for name in state["passwords"]]
    found += [f"{name} has mode {mode}" for name, mode in state["passwords"].items()
              if mode != "0o600"]
    # The DHCP client keeps its own port open to renew the address.
    found += [f"open port: {line}" for line in state["ports"]
              if not (place and line.startswith("udp") and line.endswith((":0044", ":0222")))]
    if state["password_logged"]:
        found.append("the password is in the log")
    return found


def check(state, label, place=None):
    if found := problems(state, place):
        raise RuntimeError(f"{label}: {', '.join(found)}")
    print(f"Passed {label}", flush=True)


def memory(before, state):
    used = round((before["available_kib"] - state["available_kib"]) / 1024, 1)
    if used > LIMIT_MIB:
        raise RuntimeError(f"the network needs {used} MiB")
    return used


def observed(steps):
    """Keep what the guest says about itself when a step fails."""
    def workflow(monitor, folder, _disk, timeout):
        guest = Guest(monitor, folder)
        apps.handshake(monitor)
        try:
            guest.sees("ready", "ready", "uid 1000", timeout=timeout)
            before = guest.until_router("before", "ready")
            check(before, "nothing runs before a person asks")
            guest.press("n")
            guest.sees("list", "you choose it", "cable", router.NAME)
            return steps(guest, before)
        except (RuntimeError, TimeoutError):
            guest.look("failed")
            raise
    return workflow


def by_cable(guest, before):
    guest.plug(False)
    guest.press("home", "ret")
    guest.sees("unplugged", "no cable is plugged in")
    # A cable that is plugged in later must not connect by itself.
    guest.plug(True)
    time.sleep(3)
    if places := guest.look("plugged")["places"]:
        raise RuntimeError(f"connected without being asked: {places}")
    guest.press("ret")
    guest.sees("cable", "connected by cable", "the internet works")
    state = guest.look("cable")
    check(state, "the cable alone is in use", CABLE)
    guest.press("ret")
    guest.sees("disconnected", "not connected", "disconnected")
    check(guest.look("disconnected"), "nothing is left of the cable")
    guest.press("esc")
    guest.sees("end", "ready", "network off")
    return {"memory_mib": memory(before, state)}


def canceled(guest, _before):
    guest.press("end", "ret")
    apps.type_text(guest.monitor, "wrong horse 77")
    # The router needs five seconds to refuse the password.
    guest.press("ret")
    time.sleep(1)
    guest.press("esc")
    guest.sees("wifi", "canceled", "nothing is connected")
    check(guest.look("wifi"), "nothing is left of a canceled Wi-Fi connection")
    guest.plug(False)
    guest.press("home", "ret")
    time.sleep(1)
    guest.press("esc")
    guest.sees("cable", "canceled", "nothing is connected")
    guest.plug(True)
    time.sleep(3)
    check(guest.look("cable"), "nothing is left of a canceled cable connection")
    return {}


def by_wifi(guest, before):
    wrong = "wrong horse 77"
    guest.press("end", "ret")
    guest.sees("password", f"password for {router.NAME}")
    apps.type_text(guest.monitor, wrong)
    guest.press("ret")
    guest.sees("wrong", "refused the password")
    # iwd also notes the radio channels that it has used, until the network is off.
    if any(name.endswith(".psk") for name in guest.look("wrong")["passwords"]):
        raise RuntimeError("the wrong password is still stored")
    guest.press(*["backspace"] * len(wrong))
    apps.type_text(guest.monitor, router.PASSWORD)
    guest.press("tab")
    # OCR does not read the highlighted line. The connection proves what is in it.
    guest.sees("shown", f"password for {router.NAME}")
    guest.press("ret")
    guest.sees("without-internet", f"connected to {router.NAME}", "no internet behind it")
    state = guest.look("wifi")
    check(state, "Wi-Fi alone is in use", WIFI)
    guest.press("ret")
    guest.sees("disconnected", "not connected", "disconnected")
    check(guest.look("disconnected", "internet"), "nothing is left of Wi-Fi")
    guest.until_router("internet", "internet")
    guest.press("r")
    guest.sees("again", "you choose it", router.NAME)
    guest.press("end", "ret")
    apps.type_text(guest.monitor, router.PASSWORD)
    guest.press("ret")
    guest.sees("connected", f"connected to {router.NAME}", "the internet works")
    # The connection stays when the person leaves the screen, and ends when they say so.
    guest.press("esc")
    guest.sees("menu", "ready", f"connected to {router.NAME}")
    check(guest.look("menu"), "the connection stays", WIFI)
    guest.press("n")
    guest.sees("back", f"connected to {router.NAME}", "disconnect")
    guest.press("ret")
    guest.sees("off", "not connected", "disconnected")
    guest.press("esc")
    guest.sees("end", "ready", "network off")
    check(guest.look("after"), "nothing is left at the end")
    return {"memory_mib": memory(before, state)}


def without_card(monitor, folder, _disk, timeout):
    apps.handshake(monitor)
    apps.screen(monitor, folder, "ready", ["ready", "uid 1000"], timeout)
    apps.press(monitor, "n")
    apps.screen(monitor, folder, "no-card", ["no network card"], 60)
    apps.press(monitor, "esc")
    apps.screen(monitor, folder, "end", ["ready", "network off"], 60)
    return {}


SCENARIOS = {
    "cable": lambda: apps.run("n01", LABEL, inputs(f"{CABLE}.100"), observed(by_cable),
                              devices=devices),
    "wifi": lambda: apps.run("n01", LABEL, inputs(router.ROUTER), observed(by_wifi),
                             devices=devices),
    "cancel": lambda: apps.run("n01", LABEL, inputs(router.ROUTER), observed(canceled),
                               devices=devices),
    "no-card": lambda: apps.run("n01", LABEL, {}, without_card),
}


def main(selected):
    for name in selected:
        SCENARIOS[name]()
        print(f"Passed {name}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", action="append", choices=SCENARIOS, help="default is all")
    try:
        main(parser.parse_args().scenario or SCENARIOS)
    except (KeyError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Network VM failed: {error}")

# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Connect a disposable guest by cable and by Wi-Fi from the start screen, without the internet.

QEMU plays a router at the end of the cable. network_guest.py plays one with Wi-Fi. Both answer
for Flathub's server, so the test does not depend on it and sends nothing to it.
"""
import argparse
import subprocess
import sys
import time

import apps
import network_guest as router

LABEL = "SOFTWAREOSN01"
LIMIT_MIB = 20  # ADR 0014
# Where the two routers are. Each guest finds Flathub's server behind one of them.
CARD = "52:54:00:12:34:56"
CABLE, WIFI = "10.0.2", router.ROUTER.rsplit(".", 1)[0]


def inputs(server):
    return apps.helper(router) | apps.hosts(server)


def devices(folder):
    """A cable to a router without internet, and a line to network_guest.py that is no card."""
    return ["-chardev", "null,id=flathub",
            "-netdev", f"user,id=net,restrict=on,guestfwd=tcp:{CABLE}.100:443-chardev:flathub",
            "-object", f"filter-dump,id=wire,netdev=net,file={folder}/cable.pcap",
            "-device", f"e1000e,netdev=net,id=cable,mac={CARD}", *apps.line(folder)]


class Guest(apps.Guest):
    # The firmware also uses the cable, before SoftwareOS starts.
    start = 24

    def capture(self):
        return (self.folder / "cable.pcap").read_bytes()

    def sent(self):
        """Count what went out through the cable since the start screen."""
        return sent(self.capture(), self.start)

    def until_router(self, label, word):
        for _ in range(30):
            state = self.look(label)
            if word in state["router"]:
                return state
            if any(line.startswith("Traceback") for line in state["router"]):
                break
            time.sleep(1)
        raise TimeoutError(f"the test's router never said {word}: {state['router']}")


def problems(state, place=None, page=False):
    """Every difference between the guest and the network policy of ADR 0014.

    While the network page is open, two services look for networks and for a plugged-in cable.
    """
    wanted = {None: (), CABLE: router.UNITS[1:], WIFI: router.UNITS}[place]
    if page:
        wanted = {*wanted, *router.UNITS[:2]}
    found = [f"{unit} is {now}" for unit, now in state["units"].items()
             if (now == "active") != (unit in wanted)]
    if state["places"] != ([place] if place else []):
        found.append(f"addresses in {state['places']}")
    if not (place or page):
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


def check(state, label, place=None, page=False):
    if found := problems(state, place, page):
        raise RuntimeError(f"{label}: {', '.join(found)}")
    print(f"Passed {label}", flush=True)


def sent(capture, at=24):
    """Count the packets of the guest's card in a pcap file. The other ones come from the router."""
    count = 0
    while at + 16 <= len(capture):
        size = int.from_bytes(capture[at + 8:at + 12], "little")
        count += capture[at + 22:at + 28] == bytes.fromhex(CARD.replace(":", ""))
        at += 16 + size
    return count


def settled(guest, label, text, place=None, page=False):
    """Check the guest after its services have started or stopped in the background."""
    for _ in range(20):
        state = guest.look(label)
        if not problems(state, place, page):
            break
        time.sleep(0.5)
    check(state, text, place, page)
    return state


def memory(before, state):
    used = round((before["available_kib"] - state["available_kib"]) / 1024, 1)
    if used > LIMIT_MIB:
        raise RuntimeError(f"the network needs {used} MiB")
    return used


def observed(steps):
    """Keep what the guest says about itself when a step fails."""
    def workflow(monitor, folder, _disk, timeout):
        guest = Guest(monitor, folder)
        try:
            guest.sees("ready", "details", "ready to start", timeout=timeout)
            guest.start = len(guest.capture())
            before = guest.until_router("before", "ready")
            check(before, "nothing runs before a person asks")
            guest.press("n")
            guest.sees("list", "not connected", "ethernet", router.NAME, "secured", "strong")
            check(guest.look("list"), "the page alone connects nothing", page=True)
            return steps(guest, before)
        except (RuntimeError, TimeoutError):
            guest.look("failed")
            raise
    return workflow


def by_cable(guest, before):
    guest.plug(False)
    guest.loses("unplugged", "ethernet", "not connected", router.NAME)
    # A cable that is plugged in later must not connect by itself.
    guest.plug(True)
    guest.sees("plugged", "not connected", "ethernet", router.NAME)
    check(guest.look("plugged"), "a cable alone connects nothing", page=True)
    guest.press("home", "ret")
    guest.sees("cable", "connected to ethernet", "the internet works")
    # The page searches for Wi-Fi networks again after it has connected.
    settled(guest, "cable", "the cable is in use", CABLE, page=True)
    guest.press("esc")
    guest.sees("menu", "ready to start", "connected to ethernet")
    state = settled(guest, "menu", "the cable alone is in use", CABLE)
    if not guest.sent():
        raise RuntimeError("the record of the cable is empty")
    # It stays the person's connection while the cable is loose, also after a look at the page.
    guest.plug(False)
    guest.press("n")
    guest.sees("loose", "not connected")
    guest.press("esc")
    guest.sees("waits", "ready to start", "not connected")
    guest.plug(True)
    settled(guest, "again", "the cable is in use again", CABLE)
    # The Wi-Fi networks are there again as well.
    guest.press("n")
    guest.sees("back", "connected to ethernet", "disconnect", router.NAME)
    guest.press("ret")
    guest.sees("disconnected", "not connected", "disconnected", "ethernet", router.NAME)
    guest.press("esc")
    guest.sees("end", "ready to start", "network off")
    settled(guest, "end", "nothing is left of the cable")
    return {"memory_mib": memory(before, state)}


def canceled(guest, _before):
    guest.press("end", "ret")
    apps.type_text(guest.monitor, "wrong horse 77")
    # The router needs five seconds to refuse the password.
    guest.press("ret")
    time.sleep(1)
    guest.press("esc")
    guest.sees("wifi", "canceled", "not connected", "ethernet", router.NAME)
    # Without the other end of the cable no address can arrive.
    guest.press("home", "ret")
    guest.plug(False)
    time.sleep(1)
    guest.press("esc")
    guest.sees("cable", "canceled", "not connected", router.NAME)
    guest.plug(True)
    guest.sees("plugged", "not connected", "ethernet", router.NAME)
    check(guest.look("plugged"), "a canceled connection does not come back", page=True)
    guest.press("esc")
    guest.sees("end", "ready to start", "network off")
    settled(guest, "end", "nothing is left of both canceled connections")
    return {}


def by_wifi(guest, before):
    wrong = "wrong horse 77"
    guest.press("end", "ret")
    guest.sees("password", f"connect to {router.NAME}", "password", "delete")
    apps.type_text(guest.monitor, wrong)
    guest.press("ret")
    guest.sees("connecting", f"connecting to {router.NAME}")
    guest.sees("wrong", f"incorrect password for {router.NAME}")
    # iwd also notes the radio channels that it has used, until the network is off.
    if any(name.endswith(".psk") for name in guest.look("wrong")["passwords"]):
        raise RuntimeError("the wrong password is still stored")
    # The network stays in the list after a failure.
    guest.press("esc")
    guest.sees("still-there", "not connected", router.NAME, "secured")
    guest.press("ret")
    apps.type_text(guest.monitor, wrong)
    guest.press(*["backspace"] * len(wrong))
    apps.type_text(guest.monitor, router.PASSWORD)
    guest.press("tab")
    guest.sees("shown", f"connect to {router.NAME}", router.PASSWORD)
    guest.press("ret")
    guest.sees("without-internet", f"connected to {router.NAME}", "there is no internet")
    state = guest.look("wifi")
    check(state, "Wi-Fi alone is in use", WIFI)
    guest.press("ret")
    # It is there again without a key, also right after the connection has ended.
    guest.sees("disconnected", "not connected", "disconnected", router.NAME)
    guest.look("internet", "internet")
    guest.until_router("internet", "internet")
    guest.press("r")
    guest.sees("again", "not connected", router.NAME, "strong")
    guest.press("end", "ret")
    apps.type_text(guest.monitor, router.PASSWORD)
    guest.press("ret")
    guest.sees("connected", f"connected to {router.NAME}", "the internet works")
    # The connection stays when the person leaves the screen, and ends when they say so.
    guest.press("esc")
    guest.sees("menu", "ready to start", f"connected to {router.NAME}")
    settled(guest, "menu", "the connection stays", WIFI)
    guest.press("n")
    guest.sees("back", f"connected to {router.NAME}", "disconnect")
    guest.press("ret")
    guest.sees("off", "not connected", "disconnected")
    guest.press("esc")
    guest.sees("end", "ready to start", "network off")
    settled(guest, "after", "nothing is left at the end")
    if count := guest.sent():
        raise RuntimeError(f"{count} packets went out through a cable that nobody chose")
    print("Passed nothing went out through the cable", flush=True)
    return {"memory_mib": memory(before, state)}


def without_card(monitor, folder, _disk, timeout):
    apps.handshake(monitor)
    apps.screen(monitor, folder, "ready", ["details", "ready to start"], timeout)
    apps.press(monitor, "n")
    apps.screen(monitor, folder, "no-card", ["plug in a network cable"], 60)
    apps.press(monitor, "esc")
    apps.screen(monitor, folder, "end", ["ready to start", "network off"], 60)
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

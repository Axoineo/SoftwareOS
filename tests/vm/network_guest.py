# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""A Wi-Fi router inside the test guest, and what the network looks like from there.

Test guest only. network.py puts this on a disposable disk with changes, never in an ISO. The
kernel makes two radios that hear only each other. One moves to a network namespace of its own,
where a second iwd plays the router. The other is the card that SoftwareOS sees.
"""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time

PORT = "/dev/virtio-ports/org.softwareos.network"
NAME, PASSWORD = "Lab Guest", "correct horse 7"
# Also the address that /etc/hosts gives Flathub's server there. No packet leaves the guest.
ROUTER = "192.168.77.1"
UNITS = ("iwd", "systemd-networkd", "systemd-resolved")
BUS = """<busconfig><type>system</type><listen>unix:path={}</listen><auth>EXTERNAL</auth>
<policy context="default"><allow user="*"/><allow own="*"/><allow send_destination="*"/>
<allow eavesdrop="true"/></policy></busconfig>"""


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


def router():
    """Run as the only program of the router's namespace until the guest ends."""
    folder = Path(tempfile.mkdtemp(prefix="router-", dir="/run"))
    bus = folder / "bus"
    (folder / "bus.conf").write_text(BUS.format(bus))
    (folder / "main.conf").write_text("[General]\nEnableNetworkConfiguration=true\n"
                                      "[Network]\nNameResolvingService=none\n")
    (folder / "ap").mkdir()
    (folder / f"ap/{NAME}.ap").write_text(
        f"[Security]\nPassphrase={PASSWORD}\n[IPv4]\nAddress={ROUTER}\n"
        f"Netmask=255.255.255.0\nGateway={ROUTER}\n"
        f"DNSList={ROUTER}\n")
    sys.stdin.readline()  # The radio is here now, but the old /sys shows only the other one.
    output("mount", "-t", "sysfs", "sysfs", "/sys")
    subprocess.Popen(["dbus-daemon", f"--config-file={folder}/bus.conf", "--nofork"])
    until(bus.exists)
    env = dict(os.environ, DBUS_SYSTEM_BUS_ADDRESS=f"unix:path={bus}",
               STATE_DIRECTORY=str(folder), CONFIGURATION_DIRECTORY=str(folder))
    subprocess.Popen(["/usr/lib/iwd/iwd"], env=env)

    def iwd(verb, *words):
        return output("busctl", f"--address=unix:path={bus}", verb, "net.connman.iwd", *words)

    def card():
        paths = iwd("tree", "--list").split()
        return next((path for path in paths if path.count("/") == 5), None)

    path = until(card)
    iwd("set-property", path, "net.connman.iwd.Device", "Mode", "s", "ap")

    def started():
        iwd("call", path, "net.connman.iwd.AccessPoint", "StartProfile", "s", NAME)
        return True

    until(started)
    print("ready", flush=True)
    sys.stdin.readline()  # The runner asks for a server behind the router.
    server = socket.create_server((ROUTER, 443))
    print("internet", flush=True)
    while True:
        server.accept()[0].close()


def look():
    """What runs, listens and is stored, as the runner compares it."""
    def files(name):
        folder = Path(name)
        return {path.name: oct(path.stat().st_mode & 0o777)
                for path in (folder.iterdir() if folder.is_dir() else ()) if path.is_file()}

    def ports(name):
        rows = [line.split() for line in Path(f"/proc/net/{name}").read_text().splitlines()[1:]]
        return [f"{name} {row[1]}" for row in rows if name.startswith("udp") or row[3] == "0A"]

    addresses = [line.split()[-1] for line in Path("/proc/net/fib_trie").read_text().splitlines()
                 if "|--" in line and not line.split()[-1].startswith(("0.", "127.", "255."))]
    memory = dict(line.split(":") for line in Path("/proc/meminfo").read_text().splitlines())
    journal = output("journalctl", "-b", "--no-pager", "-o", "cat")
    return {
        "units": {unit: subprocess.run(["systemctl", "is-active", unit], capture_output=True,
                                       text=True).stdout.strip() for unit in UNITS},
        "sockets": output("systemctl", "list-units", "--no-legend", "--plain", "--state=active",
                          "systemd-networkd*", "systemd-resolved*").split("\n")[:-1],
        "passwords": files("/var/lib/iwd"),
        "ports": [port for name in ("tcp", "tcp6", "udp", "udp6") for port in ports(name)],
        "places": sorted({address.rsplit(".", 1)[0] for address in addresses}),
        "available_kib": int(memory["MemAvailable"].split()[0]),
        "password_logged": PASSWORD in journal,
        "journal": [line for line in output(
            "journalctl", "-b", "--no-pager", "-o", "short-monotonic", "-n", "60", "-u", "iwd",
            "-u", "systemd-networkd", "-u", "softwareos-network@*").splitlines()],
    }


def main():
    output("modprobe", "mac80211_hwsim", "radios=2")
    phys = until(lambda: sorted(Path("/sys/class/ieee80211").iterdir()))
    access = subprocess.Popen(["unshare", "--net", "--mount", sys.executable, "-IB", __file__, "router"],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True)
    time.sleep(0.5)  # unshare has to be inside its namespace.
    output("iw", "phy", phys[1].name, "set", "netns", str(access.pid))
    access.stdin.write("go\n")
    access.stdin.flush()
    answers = []
    threading.Thread(target=lambda: answers.extend(iter(access.stdout.readline, "")),
                     daemon=True).start()
    with open(PORT, "r+b", buffering=0) as port:
        while True:
            command = port.readline().decode().strip()
            if not command:
                time.sleep(0.2)
                continue
            try:
                if command == "internet":
                    access.stdin.write("go\n")
                    access.stdin.flush()
                reply = look() | {"router": [line.strip() for line in answers]}
            except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                reply = {"error": str(error)}
            port.write(json.dumps(reply).encode() + b"\n")


if __name__ == "__main__":
    router() if sys.argv[1:] == ["router"] else main()

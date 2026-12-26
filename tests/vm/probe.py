# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Report what runs, listens and is allowed in the running live system.

Test guest only. hardening.py puts this on a disposable disk with changes, never in an ISO. It
runs as root and needs no program that the image does not have anyway.
"""
import os
from pathlib import Path
import pwd
import socket
import stat
import struct
import subprocess
import time

PORT = "/dev/virtio-ports/org.softwareos.probe"
SELECTOR = "softwareos-sele"  # The kernel keeps 15 letters of a program's name.
SYSCTL = ("kernel.dmesg_restrict", "kernel.kptr_restrict", "kernel.kexec_load_disabled",
          "kernel.unprivileged_bpf_disabled", "kernel.yama.ptrace_scope",
          "dev.tty.ldisc_autoload", "dev.tty.legacy_tiocsti", "vm.min_free_kbytes")
# What the live user must not be able to do, except for the first one
LIVE = {
    "control": ("/usr/bin/true",),
    "shadow": ("cat", "/etc/shadow"),
    "kernel-log": ("dmesg",),
    # logind gives the seat user the optical drive. Its contents are public. Disks are not.
    "read-disk": ("dd", "if=/dev/vda", "of=/dev/null", "bs=512", "count=1"),
    "write-disk": ("sh", "-c", ": >>/dev/vda"),
    "other-console": ("sh", "-c", ": </dev/tty2"),
    "sudo": ("sudo", "-n", "true"),
    "su": ("su", "-c", "true"),
    "start-unit": ("systemctl", "--no-ask-password", "start", "debug-shell.service"),
    "transient-root": ("systemd-run", "--no-ask-password", "--wait", "true"),
    "write-catalog": ("touch", "/usr/share/softwareos/catalog/extra.toml"),
}
# What measurements of the applications need
SAMPLER = {
    "process-memory": ("cat", "/proc/self/smaps_rollup", "/proc/self/stat"),
    "cgroup": ("cat", "/sys/fs/cgroup/user.slice/memory.current",
               "/sys/fs/cgroup/user.slice/cpu.stat"),
    "pressure": ("cat", "/proc/pressure/cpu"),
}


def output(*command):
    return subprocess.run(command, capture_output=True, text=True).stdout.splitlines()


def user_name(uid):
    try:
        return pwd.getpwuid(uid).pw_name
    except KeyError:
        return str(uid)


def terminals(devices="/dev"):
    """The number and the name of every terminal, as tty1 or pts/0."""
    folder = Path(devices)
    paths = [*folder.glob("tty*"), *folder.glob("hvc*"), *folder.glob("pts/*")]
    return {path.stat().st_rdev: str(path.relative_to(folder)) for path in paths}


def processes(names, proc="/proc"):
    """The user, terminal and program of every process, like ps."""
    for folder in Path(proc).glob("[0-9]*"):
        try:
            text, uid = (folder / "stat").read_text(), folder.stat().st_uid
        except OSError:  # It ended meanwhile.
            continue
        program, _, rest = text.partition("(")[2].rpartition(")")
        terminal = int(rest.split()[4])
        yield f"{user_name(uid)} {names.get(terminal, terminal) if terminal else '?'} {program}"


def listeners(proc="/proc/net"):
    """Every socket that takes something from outside: TCP servers and all UDP and raw sockets."""
    for name in ("tcp", "tcp6", "udp", "udp6", "raw", "raw6"):
        path = Path(proc, name)
        for row in path.read_text().splitlines()[1:] if path.exists() else ():
            address, state = row.split()[1], row.split()[3]
            if not name.startswith("tcp") or state == "0A":
                yield f"{name} {address}"
    path = Path(proc, "packet")
    for row in path.read_text().splitlines()[1:] if path.exists() else ():
        yield f"packet {row}"


def vsock_listeners():
    """Servers that a virtual PC's host can reach. The kernel lists them only over netlink."""
    request = struct.pack("=BBHIIIQ", socket.AF_VSOCK, 0, 0, 1 << 10, 0, 0, 0)
    header = struct.pack("=IHHII", 16 + len(request), 20, 0x301, 1, 0)
    with socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, 4) as link:
        link.settimeout(5)
        link.send(header + request)
        while data := link.recv(65536):
            while data:
                length, kind = struct.unpack_from("=IH", data)
                if kind == 3:  # The end
                    return
                if kind == 2:
                    code = -struct.unpack_from("=i", data, 16)[0]
                    if code != 2:  # The kernel has no such sockets at all.
                        yield f"vsock unknown, {os.strerror(code)}"
                    return
                yield "vsock port {1}".format(*struct.unpack_from("=II", data, 20))
                data = data[(length + 3) & ~3:]


def privileged(root="/"):
    """Programs that run with more rights than the person who starts them has."""
    device = os.lstat(root).st_dev
    for folder, folders, names in os.walk(root):
        folders[:] = [name for name in folders if os.lstat(f"{folder}/{name}").st_dev == device]
        for name in names:
            path = os.path.join(folder, name)
            mode = os.lstat(path).st_mode
            if stat.S_ISREG(mode) and mode & 0o6000:
                yield path


def attempt(name, command, needs_output=False):
    """Run a command as the live user, without a terminal."""
    try:
        done = subprocess.run(command, user=1000, group=1000, extra_groups=[], timeout=60,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL)
        allowed = done.returncode == 0 and (done.stdout or not needs_output)
    except (OSError, subprocess.TimeoutExpired):
        allowed = False
    return f"{name} {'allowed' if allowed else 'denied'}"


def first_words(rows, *positions):
    return [" ".join(row.split()[position] for position in positions) for row in rows]


def report():
    names = terminals()
    units = ("systemctl", "list-units", "--plain", "--no-legend")
    yield "network", [*listeners(), *vsock_listeners()]
    yield "ssh", [str(path) for path in (
        *Path("/run").glob("ssh-unix-local"), *Path("/run/systemd").glob("generator*/**/*ssh*"))]
    yield "units", first_words(output(*units, "--state=active,activating",
                                      "--type=service,socket,timer"), 0)
    yield "failed", first_words(output(*units, "--state=failed"), 0)
    yield "sessions", first_words(output("loginctl", "list-sessions", "--no-legend"), 2, 3)
    yield "processes", processes(names)
    yield "setid", privileged()
    yield "sysctl", [f"{key} = {Path('/proc/sys', *key.split('.')).read_text().strip()}"
                     for key in SYSCTL]
    screen = os.stat("/dev/tty1")
    yield "tty", [f"{user_name(screen.st_uid)} {stat.S_IMODE(screen.st_mode):o}"]
    yield "live", [*(attempt(name, command) for name, command in LIVE.items()),
                   attempt("system-journal", ("journalctl", "-b", "_PID=1", "-n", "1", "-q"), True)]
    yield "sampler", [attempt(name, command) for name, command in SAMPLER.items()]


def main():
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline and not any(
            row.startswith("live ") and row.endswith(SELECTOR) for row in processes({})):
        time.sleep(1)
    with open(PORT, "w") as port:
        for name, rows in report():
            print(f"\n[{name}]", *rows, sep="\n", file=port)
        print("[end]", file=port)
    with open("/dev/ttyS0", "w") as serial:
        print("SOFTWAREOS-PROBE-DONE", file=serial)


if __name__ == "__main__":
    main()

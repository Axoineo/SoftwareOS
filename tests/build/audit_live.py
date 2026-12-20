# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check an extracted live root and initramfs against the Q02 security policy.

Reads files only. Run by inspect_iso.py in a user namespace that maps the image owners.
"""
import os
from pathlib import Path
import re
import stat
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "build"))
import image

SELECTOR = "/usr/bin/softwareos-selector"
NO_LOGIN = {"/usr/bin/nologin", "/usr/bin/false"}
# Units started through a *.wants or *.requires link that listen, recur or were enabled
# under /etc. A package adding another one fails here until somebody reviews it.
REVIEWED = {
    "getty@tty1.service", "remote-fs.target", "systemd-tmpfiles-clean.timer",
    "dbus.socket", "dm-event.socket", "systemd-ask-password.socket",
    "systemd-coredump.socket", "systemd-creds.socket", "systemd-hostnamed.socket",
    "systemd-journalctl.socket", "systemd-journald-dev-log.socket", "systemd-journald.socket",
    "systemd-logind-varlink.socket", "systemd-mute-console.socket",
    "systemd-pcrextend.socket", "systemd-udevd-kernel.socket",
    "systemd-udevd-varlink.socket", "systemd-userdbd.socket",
}
SECRET_NAMES = re.compile(
    r"ssh_host_.*_key|id_(rsa|dsa|ecdsa|ed25519)(_sk)?|authorized_keys2?|secring\.gpg"
    r"|private-keys-v1\.d|\.netrc|\.(bash|zsh|python)_history|.*\.(p12|pfx|jks|kdbx|cred)"
    r"|random-seed|credential\.secret|.*\.nmconnection"
)
# Require key data after the marker. Parsers and file type databases contain only the marker.
PRIVATE_KEY = re.compile(
    rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----[\s\S]{0,300}?[A-Za-z0-9+/]{40}"
)
# Published samples, the GnuTLS self-test keys and the public CA list in Java format.
PUBLIC = ("usr/share/doc/cloud-init/examples/", "usr/lib/libgnutls.so.", "usr/bin/gnutls-cli",
          "etc/ca-certificates/extracted/java-cacerts.jks")
KERNEL_OPTIONS = re.compile(
    rb"\b(init|rdinit|break|systemd\.(unit|run|debug[-_]shell|wants|break)|"
    rb"SYSTEMD_SULOGIN_FORCE|rd\.systemd\.\w+)\b(?:=|\s|$)|\b(single|emergency|rescue)\b"
)


def rows(path):
    return [line.split(":") for line in path.read_text().splitlines() if line]


def accounts(root):
    users = rows(root / "etc/passwd")
    if [row[0] for row in users if row[2] == "0"] != ["root"]:
        yield "only root may have UID 0"
    for name, *_rest, shell in users:
        if shell not in ({SELECTOR} if name == "live" else NO_LOGIN):
            yield f"{name} has login shell {shell}"
    for row in rows(root / "etc/shadow"):
        if not row[1].startswith(("!", "*")):
            yield f"{row[0]} is not password locked"
    for row in rows(root / "etc/group"):
        if "live" in row[3].split(","):
            yield f"live belongs to group {row[0]}"
        if row[0] in ("wheel", "empower") and row[3]:
            yield f"administrative group {row[0]} has members"


def services(root):
    etc = root / "etc/systemd"
    masked = set()
    for folder, names in (("system", image.MASKED_UNITS),
                          ("system-generators", image.MASKED_GENERATORS)):
        for name in names:
            path = etc / folder / name
            if not path.is_symlink() or os.readlink(path) != "/dev/null":
                yield f"{name} is not masked"
            masked.add(name)
    for base in (etc / "system", root / "usr/lib/systemd/system"):
        local = base == etc / "system"
        for pattern in ("*.wants/*", "*.requires/*"):
            for link in base.glob(pattern):
                name = link.name
                if link.parent.name.startswith(("initrd", "factory-reset", "system-update")):
                    continue
                watched = local or name.endswith((".socket", ".timer"))
                if watched and name not in masked | REVIEWED:
                    yield f"unreviewed unit {name} in {link.parent.name}"
    # systemd applies presets on each live boot. The first match across sorted names wins.
    presets = {path.name: path for base in (root / "usr/lib/systemd/system-preset",
                                            etc / "system-preset")
               for path in base.glob("*.preset")}
    first = presets[min(presets)].read_text() if presets else ""
    rules = [line.split() for line in first.splitlines() if line and line[0] not in "#;"]
    if rules[-1:] != [["disable", "*"]]:
        yield "vendor presets can enable services at first boot"
    for action, name, *_ in rules[:-1]:
        if action != "disable" and name.replace("@.", "@tty1.") not in REVIEWED:
            yield f"unreviewed preset {name}"
    for path in etc.rglob("*.conf"):
        text = path.read_text()
        if "autologin" in text and path != etc / "system/getty@tty1.service.d/selector.conf":
            yield f"automatic login in {path.relative_to(root)}"
        if re.search(r"^\s*Exec\w+\s*=.*\b(sulogin|bash|zsh)\b", text, re.M):
            yield f"interactive shell in {path.relative_to(root)}"
    for unit in ("emergency", "rescue"):
        path = etc / f"system/{unit}.service.d/recovery.conf"
        commands = re.findall(r"^ExecStart=(.*)$", path.read_text(), re.M) if path.is_file() else []
        if commands != ["", "/usr/lib/softwareos/recovery"]:
            yield f"{unit} mode does not use the restart prompt"


def files(root, uid):
    """One pass over the whole tree for modes, owners and secrets."""
    for folder, directories, names in os.walk(root):
        for name in directories + names:
            path = Path(folder) / name
            relative = path.relative_to(root)
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode):
                continue
            mode, regular = info.st_mode, stat.S_ISREG(info.st_mode)
            if regular and mode & 0o6000:
                yield f"set-ID program {relative}"
            if regular and "security.capability" in os.listxattr(path, follow_symlinks=False):
                yield f"file capabilities on {relative}"
            if mode & 0o002 and not mode & stat.S_ISVTX:
                yield f"world-writable {relative}"
            if relative.parts[0] in ("etc", "usr", "opt", "boot"):
                if info.st_uid != uid or mode & 0o020:
                    yield f"system path {relative} is not exclusively writable by root"
            if str(relative).startswith(PUBLIC):
                continue
            if SECRET_NAMES.fullmatch(name):
                yield f"credential or key file {relative}"
            if regular and PRIVATE_KEY.search(path.read_bytes()):
                yield f"private key in {relative}"
    if (root / "etc/pacman.d/gnupg").exists():
        yield "pacman keyring with a local master key"
    for name in ("etc/credstore", "etc/credstore.encrypted", "root/.ssh", "var/log/journal"):
        folder = root / name
        if folder.is_dir() and any(folder.iterdir()):
            yield f"unexpected content in {name}"
    if (root / "etc/machine-id").read_text().strip() not in ("", "uninitialized"):
        yield "machine ID is shared by every copy"
    for name in ("etc/shadow", "etc/gshadow"):
        if stat.S_IMODE((root / name).stat().st_mode) & 0o077:
            yield f"{name} is readable by other accounts"


def initramfs(root):
    config = dict(re.findall(r'^(\w+)="(.*)"$', (root / "config").read_text(), re.M))
    if config.get("EARLYHOOKS", "").split()[:1] != ["softwareos-recovery"]:
        yield "the initramfs recovery hook does not load first"
    hook = root / "hooks/softwareos-recovery"
    source = image.PROFILE / "airootfs/etc/initcpio/hooks/softwareos-recovery"
    if (not hook.is_file() or hook.read_bytes() != source.read_bytes()
            or not os.access(hook, os.X_OK)):
        yield "the initramfs recovery hook is missing or changed"
    for path in root.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        if SECRET_NAMES.fullmatch(path.name) or "gpg" in path.relative_to(root).parts:
            yield f"credential or key file initramfs/{path.relative_to(root)}"
        elif PRIVATE_KEY.search(path.read_bytes()):
            yield f"private key in initramfs/{path.relative_to(root)}"


def boot_menu(text):
    for line in text.splitlines():
        if re.match(rb"\s*(linux|append)\s", line, re.I) and KERNEL_OPTIONS.search(line):
            yield f"boot entry requests a shell: {line.decode(errors='replace').strip()}"


def audit(root, uid=0):
    return sorted({*accounts(root), *services(root), *files(root, uid)})


def catalog_matches(root, expected):
    catalog = root / "usr/share/softwareos/catalog"
    return (bool(expected) and catalog.is_dir() and not catalog.is_symlink()
            and sorted(p.name for p in catalog.iterdir()) == sorted(expected)
            and all(p.is_file() and not p.is_symlink() for p in catalog.iterdir()))


if __name__ == "__main__":
    live, early = map(Path, sys.argv[1:3])
    problems = audit(live) + sorted(set(initramfs(early)))
    if not catalog_matches(live, sys.argv[3:]):
        problems.append("installed catalog differs from selected applications")
    if problems:
        sys.exit("\n".join(problems))

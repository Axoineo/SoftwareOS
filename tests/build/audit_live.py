# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check an extracted live root and its start file against the Q02 security policy.

Also requires SoftwareOS's own name everywhere (ADR 0012). Reads files only.
Run by inspect_iso.py in a user namespace that maps the image owners.
"""
from fnmatch import fnmatch
import gzip
import hashlib
import os
from pathlib import Path
import re
import stat
import sys
import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "build"))
import image

SELECTOR = "/usr/bin/softwareos-selector"
NO_LOGIN = {"/usr/bin/nologin", "/usr/bin/false"}
# Units started through a *.wants or *.requires link that listen, recur or were enabled
# under /etc. A package adding another one fails here until somebody reviews it.
REVIEWED = {
    "fstrim.timer", "getty@tty1.service", "remote-fs.target", "softwareos-installer.socket",
    "softwareos-network.socket", "softwareos-slow-start.timer", "systemd-tmpfiles-clean.timer",
    "dbus.socket", "dm-event.socket", "systemd-ask-password.socket",
    "systemd-coredump.socket", "systemd-creds.socket", "systemd-hostnamed.socket",
    "systemd-journalctl.socket", "systemd-journald-dev-log.socket", "systemd-journald.socket",
    "systemd-logind-varlink.socket", "systemd-mute-console.socket",
    "systemd-pcrextend.socket", "systemd-udevd-kernel.socket",
    "systemd-udevd-varlink.socket", "systemd-userdbd.socket",
}
# The same for the services of the person's account. Those of systemd itself only listen in the
# person's own folder.
REVIEWED_USER = {
    "pipewire-pulse.socket", "pipewire.socket", "wireplumber.service", "dbus.socket",
    "systemd-ask-password.socket", "systemd-importd.socket", "systemd-journalctl.socket",
    "systemd-machined.socket", "systemd-storage-fs.socket",
}
# Whoever may send a message to one of these names starts its program as root.
REVIEWED_BUS_NAMES = {
    "net.connman.ead", "net.connman.iwd", "org.freedesktop.Avahi", *(
        f"org.freedesktop.{name}1" for name in (
            "home", "hostname", "import", "locale", "login", "machine", "network", "oom",
            "portable", "resolve", "systemd", "sysupdate", "timedate", "timesync"))}
# What the software list needs of the packages, apart from libraries
SOFTWARE = ("etc/ssl/certs/ca-certificates.crt", "usr/bin/bwrap", "usr/bin/dbus-run-session",
            "usr/bin/flatpak", "usr/bin/gpg", "usr/lib/flatpak-portal",
            "usr/share/dbus-1/services/org.freedesktop.portal.Flatpak.service")
SECRET_NAMES = re.compile(
    r"ssh_host_.*_key|id_(rsa|dsa|ecdsa|ed25519)(_sk)?|authorized_keys2?|secring\.gpg"
    r"|private-keys-v1\.d|\.netrc|\.(bash|zsh|python)_history|.*\.(p12|pfx|jks|kdbx|cred)"
    r"|random-seed|credential\.secret|.*\.nmconnection"
)
# Require key data after the marker. Parsers and file type databases contain only the marker.
# Compiled string constants end in NUL, so key data never crosses one. Without that rule a
# library's PEM header constants matched unrelated base64 text further on.
PRIVATE_KEY = re.compile(
    rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----[^\x00]{0,300}?[A-Za-z0-9+/]{40}"
)
# SHA-256 of the base64 body of published test keys that packages build into self-tests and
# sample programs. They protect nothing. An exact match passes in any package and any path.
# Every other key fails, so review and extend this list when a package update changes one.
PUBLIC_TEST_KEYS = frozenset((
    # GnuTLS 3.8.14 library and gnutls-cli self-test data
    "018cf229766ddc025f394475da197c4eed65eff133b87bbbb5c2026e862262da",
    "0abce0c5fd3b863ee4d881dcc5382b334393868cef4c32e687d87ce334d456b8",
    "24a2416c5abbb67327599619c25906553b849d79cbc413e2a061f12de6718838",
    "30db3ea6d728b88c03c56388f64efb5bfe5e8d0ed3640482108ac79645304e6f",
    "47382ff9d653f755cef7040ebb464eb41708c579a612013ef6a425d80fa4116f",
    "518a21fe5a8a54f8f31d8913c3aa5be433ba94871630b3f85009c146bd3b844e",
    "6539fa29fe140050dca313400dee000989a0f77931f88fca61ba63a4b49b1706",
    "6d03bbf47115fad00d6f990593a6465ca693d0f6d797721cfc94b0190349b50d",
    "857ba1c844d476c858757d481a6dc50b519db42d4f04ed4727f853d729333fd1",
    "8f642f0351e1761dd3f7d8934a2da0a5eacd7f8a2c0440d8e2bf58ff2a6e847d",
    "9ab6db67523ba6071fdb948b3ce38349ec08fb726f359abbbca33a3a84238ba2",
    "bbe1aa11658d78c055f3d4ea85c76fa05c5728b7ad033122f87ff5948b2a5123",
    "bf552d2ff30b20f0b0ee2bcc357a5ab68dbe899ae09a0071b097bee2d2434332",
    "c780c483da21d36753a9662fc03234d3fda795fe0bad451fbfa01dab43321ac5",
    "cadf1e62661d5d21a7fce2c80b3319022ee366137e4b302a7ea78b7f17d6f599",
    "f287c70b1db074fe73f73bfb1f09a8b0231e0d951d5bfd30a742bcb9de9195ab",
    # mbedtls3 3.6.8 sample programs
    "257f6cb1c2c785ace55701e0a546d7066f79ac09726327bc542606928184bd7d",
    "8634523e4f148cf9dbba6fba6d47b3233b088a6f561a1146233b5ef976a6403f",
    "8e871395e4b90d4bb58035686824ed06a47a57d1c6546ec8fd9ce9648f86ca88",
))
# The public CA list in Java format has a keystore file name.
PUBLIC = ("etc/ca-certificates/extracted/java-cacerts.jks",)
START_HOOK = "softwareos-iso"
# Files of packages that the build changes: the accounts, the list of shells and what the profile
# has its own version of
CHANGED = frozenset((image.KEYRING, "etc/group", "etc/gshadow", "etc/issue", "etc/login.defs", "etc/passwd",
                     "etc/plymouth/plymouthd.conf", "etc/shadow", "etc/shells"))
# The system whose packages SoftwareOS uses, by its names and its package manager's
OTHER_SYSTEM = re.compile(rb"arch[ _-]?linux|archiso|\bpacman\b|\blibalpm\b|^arch\.conf$",
                          re.IGNORECASE)
# License notices name the authors and have to stay. Blender's own file quotes its source.
OTHER_SYSTEM_REVIEWED = (
    "usr/share/licenses/*", "usr/share/blender/*/_bpy_internal/platform/freedesktop.py")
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


def enabled(root, scope, reviewed):
    """What starts by itself, and what the packages' own presets could add"""
    etc, vendor = root / "etc/systemd", root / "usr/lib/systemd"
    for base in (etc / scope, vendor / scope):
        for pattern in ("*.wants/*", "*.requires/*"):
            for link in base.glob(pattern):
                name = link.name
                if link.parent.name.startswith(("initrd", "factory-reset", "system-update")):
                    continue
                if not link.is_symlink():
                    yield f"systemd ignores {name} in {link.parent.name}, because it is not a link"
                watched = base == etc / scope or name.endswith((".socket", ".timer"))
                if watched and name not in reviewed:
                    yield f"unreviewed unit {name} in {link.parent.name}"
    # The builder applies the presets, and systemd does it again at every start from a stick. The
    # first match across sorted names wins.
    presets = {path.name: path for base in (vendor, etc)
               for path in (base / f"{scope}-preset").glob("*.preset")}
    first = presets[min(presets)].read_text() if presets else ""
    rules = [line.split() for line in first.splitlines() if line and line[0] not in "#;"]
    if rules[-1:] != [["disable", "*"]]:
        yield f"vendor presets can enable {scope} services at first boot"
    for action, name, *_ in rules[:-1]:
        if action != "disable" and name.replace("@.", "@tty1.") not in reviewed:
            yield f"unreviewed preset {name}"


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
    yield from enabled(root, "system", masked | REVIEWED)
    yield from enabled(root, "user", REVIEWED_USER)
    for path in (root / "usr/share/dbus-1/system-services").glob("*"):
        if path.stem not in REVIEWED_BUS_NAMES:
            yield f"unreviewed service {path.stem} on the system's message bus"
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
    if not os.access(root / "usr/lib/softwareos/recovery", os.X_OK):
        yield "the restart prompt is not a program"


def key_fingerprints(data):
    """Yield the SHA-256 of each embedded private key's base64 body."""
    for match in PRIVATE_KEY.finditer(data):
        start = data.index(b"-----", match.start() + 5) + 5
        end = data.find(b"-----END", start)
        stop = data.find(b"\x00", start)
        if end == -1 or (stop != -1 and stop < end):
            end = stop if stop != -1 else len(data)
        # Ignore line breaks, including escaped ones in JSON or C string literals.
        body = re.sub(rb"\\[rn]|[^A-Za-z0-9+/=]", b"", data[start:end])
        yield hashlib.sha256(body).hexdigest()


def unknown_keys(data):
    return [key for key in key_fingerprints(data) if key not in PUBLIC_TEST_KEYS]


def names_other_system(relative, data):
    """Tell whether a text file names the system whose packages SoftwareOS uses.

    Programs carry such notes from their build in every distribution. Nobody reads them there.
    """
    return (b"\0" not in data and bool(OTHER_SYSTEM.search(data))
            and not any(fnmatch(relative, pattern) for pattern in OTHER_SYSTEM_REVIEWED))


def files(root, uid):
    """One pass over the whole tree for modes, owners, secrets and names."""
    for folder, directories, names in os.walk(root):
        for name in directories + names:
            path = Path(folder) / name
            relative = path.relative_to(root)
            info = path.lstat()
            if OTHER_SYSTEM.search(name.encode()):
                yield f"another system's name in the file name {relative}"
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
            if not regular:
                continue
            data = path.read_bytes()
            if unknown_keys(data):
                yield f"private key in {relative}"
            if names_other_system(relative, data):
                yield f"another system's name in {relative}"
    for name in ("etc/credstore", "etc/credstore.encrypted", "root/.ssh", "var/log/journal"):
        folder = root / name
        if folder.is_dir() and any(folder.iterdir()):
            yield f"unexpected content in {name}"
    if (root / "etc/machine-id").read_text().strip() not in ("", "uninitialized"):
        yield "machine ID is shared by every copy"
    for name in ("etc/shadow", "etc/gshadow"):
        if stat.S_IMODE((root / name).stat().st_mode) & 0o077:
            yield f"{name} is readable by other accounts"


def start_file(root):
    config = dict(re.findall(r'^(\w+)="(.*)"$', (root / "config").read_text(), re.M))
    if config.get("EARLYHOOKS", "").split()[:1] != [START_HOOK]:
        yield "SoftwareOS's own part of the start file does not load first"
    hook = root / "hooks" / START_HOOK
    source = image.PROFILE / "start/hooks" / START_HOOK
    if (not hook.is_file() or hook.read_bytes() != source.read_bytes()
            or not os.access(hook, os.X_OK)):
        yield "SoftwareOS's own part of the start file is missing or changed"
    for path in root.rglob("*"):
        relative = path.relative_to(root)
        if OTHER_SYSTEM.search(path.name.encode()):
            yield f"another system's name in the file name {relative} of the start file"
        if path.is_symlink() or not path.is_file():
            continue
        data = path.read_bytes()
        if SECRET_NAMES.fullmatch(path.name) or "gpg" in relative.parts:
            yield f"credential or key file {relative} in the start file"
        elif unknown_keys(data):
            yield f"private key in {relative} in the start file"
        if names_other_system(relative, data):
            yield f"another system's name in {relative} of the start file"


def start_picture(live, early):
    """Require SoftwareOS's start picture and no other, the same in the system and the start file."""
    def files(root):
        theme = root / image.THEME
        return {path.name: path.read_bytes() for path in theme.glob("*") if path.is_file()}

    found = files(live)
    for name, source in image.THEME_LOGOS.items():
        if found.get(name) != (image.ROOT / "assets/branding/boot" / source).read_bytes():
            yield f"{name} of the start picture is not SoftwareOS's logo"
    for pattern in image.THEME_CIRCLE:
        if not any(fnmatch(name, pattern) for name in found):
            yield f"the start picture has no {pattern}"
    if files(early) != found:
        yield "the start file has another start picture than the system"
    config = dict(re.findall(r'^(\w+)="(.*)"$', (early / "config").read_text(), re.M))
    if "plymouth" not in config.get("HOOKS", "").split():
        yield "the start file does not show the start picture"
    for where, root in (("system", live), ("start file", early)):
        for name in ("etc/plymouth/plymouthd.conf", f"{image.THEME}/softwareos.plymouth"):
            path = root / name
            if not path.is_file() or path.read_bytes() != (image.PROFILE / "system" / name).read_bytes():
                yield f"{name} in the {where} differs from the profile"
        for path in (root / image.THEME).parent.glob("*"):
            if path.name != Path(image.THEME).name:
                yield f"the {where} has the start theme {path.name}"


def boot_menu(text):
    for line in text.splitlines():
        if re.match(rb"\s*(linux|start)\s", line) and KERNEL_OPTIONS.search(line):
            yield f"boot entry requests a shell: {line.decode(errors='replace').strip()}"


def update_keys(root):
    """Require that an update can only come from SoftwareOS."""
    path, local = root / image.KEYRING, root / "etc/systemd"
    expected = image.update_keys()
    if expected != (path.read_bytes() if path.is_file() else b""):
        yield "the system trusts other keys for updates than the profile has"
    if any(local.glob("import-pubring.*")):
        yield "the system has a second list of keys for updates"


def audit(root, uid=0):
    return sorted({*accounts(root), *services(root), *update_keys(root), *files(root, uid)})


def software(root):
    """Require the programs and files that the software list uses."""
    for name in SOFTWARE:
        # The certificates are a link inside the system.
        path = root / name
        if path.is_symlink():
            path = root / os.path.normpath(Path("/", name).parent / os.readlink(path)).lstrip("/")
        if not path.is_file() or not path.stat().st_size:
            yield f"the software list needs /{name}"


def catalog_matches(root, expected):
    catalog = root / "usr/share/softwareos/catalog"
    return (catalog.is_dir() and not catalog.is_symlink()
            and sorted(p.name for p in catalog.iterdir()) == sorted(expected)
            and all(p.is_file() and not p.is_symlink() for p in catalog.iterdir()))


def package_files(database):
    """Return the files of every package in the builder's records, by the package's name."""
    packages = {}
    for record in (database / "local").glob("*/files"):
        name = record.parent.name.rsplit("-", 2)[0]
        packages[name] = [line for line in record.read_text().splitlines()
                          if "/" in line and not line.endswith("/")]
    return packages


def altered(root, database):
    """Compare each file with the checksum that its package has for it. A tool that writes the
    image can damage files, and nothing would say so before somebody needs them."""
    compared = 0
    for record in (database / "local").glob("*/mtree"):
        for line in gzip.decompress(record.read_bytes()).splitlines():
            found = re.match(rb"\./(\S+) .*\bsha256digest=([0-9a-f]{64})\b", line)
            if not found:
                continue
            # Unusual characters stand there as three octal digits.
            name = os.fsdecode(re.sub(rb"\\([0-7]{3})", lambda code: bytes([int(code[1], 8)]),
                                      found[1]))
            path = root / name
            if name in CHANGED or path.is_symlink() or not path.is_file():
                continue
            compared += 1
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != found[2].decode():
                    yield f"/{name} differs from its package"
    if not compared:
        yield "no file could be compared with its package"


def application_owners(packages, manifests):
    """Require each application's program to come from its main package."""
    for path in manifests:
        manifest = tomllib.loads(path.read_text())
        package, program = manifest["packages"][0], manifest["executable"].lstrip("/")
        if program not in packages.get(package, ()):
            yield f"/{program} does not come from the package {package}"


def firmware_notices(root, packages):
    """Require all notices listed by the installed firmware packages."""
    for family in ("amdgpu", "intel", "nvidia", "radeon", "realtek", "whence"):
        package = f"linux-firmware-{family}"
        if package not in packages:
            yield f"missing package record for {package}"
            continue
        prefix = f"usr/share/licenses/{package}/"
        names = [line for line in packages[package] if line.startswith(prefix)]
        if not names:
            yield f"no notices listed for {package}"
        for name in names:
            path = root / name
            if (".." in Path(name).parts or path.is_symlink()
                    or not path.is_file() or not path.stat().st_size):
                yield f"missing firmware notice {name}"


def caches(root):
    """Require the caches that a start does not build again, because their mark is current."""
    for mark, cache in (("etc/.updated", "etc/ld.so.cache"),
                        ("var/.updated", "var/lib/systemd/catalog/database")):
        if not (root / cache).is_file() or not (root / cache).stat().st_size:
            yield f"missing cache /{cache}"
        # systemd compares the same two dates.
        if (not (root / mark).is_file()
                or (root / mark).stat().st_mtime_ns < (root / "usr").stat().st_mtime_ns):
            yield f"every start builds /{cache} again, because /{mark} is missing or too old"


def test_data_matches(root, inventory, uid=0):
    """Check the exact data set in private images and its absence in ordinary builds."""
    folder = root / "usr/share/softwareos/fixtures"
    if inventory is None:
        return not os.path.lexists(folder)
    if folder.is_symlink() or not folder.is_dir():
        return False
    entries = []
    for path in sorted(folder.iterdir()):
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != uid or not info.st_size
                or stat.S_IMODE(info.st_mode) != 0o644):
            return False
        with path.open("rb") as stream:
            checksum = hashlib.file_digest(stream, "sha256").hexdigest()
        entries.append(f"{checksum}  {path.name}\n")
    return bool(entries) and "".join(entries) == inventory.read_text()


if __name__ == "__main__":
    live, early, database = map(Path, sys.argv[1:4])
    private = sys.argv[4] != "-"
    packages, manifests = package_files(database), image.live_manifests(private)
    problems = audit(live) + sorted(set(start_file(early)))
    problems += [*firmware_notices(live, packages), *application_owners(packages, manifests),
                 *caches(live), *start_picture(live, early), *software(live),
                 *sorted(altered(live, database))]
    if not test_data_matches(live, Path(sys.argv[4]) if private else None):
        problems.append("unexpected or altered test data")
    if not catalog_matches(live, [path.name for path in manifests]):
        problems.append("installed catalog differs from selected applications")
    if problems:
        sys.exit("\n".join(problems))

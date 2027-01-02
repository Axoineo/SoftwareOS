# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Build from the reviewed, verified local cache in a fresh networkless namespace."""
import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile

from resolve import LOCK, OUT, PROFILE, ROOT, digest, package_roots, resolve, verify_file
from applications import selected

HELPERS = ("flathub.py", "hardware.py", "hardware_console.py", "hardware_summary.py",
           "preferences.py")
# The image for everybody has no applications. The private test image also has those of
# applications.toml and test data. It is large and written only once to a stick, so it trades size
# for speed.
PUBLIC, PRIVATE = "softwareos", "softwareos-hardware-test"
# An update has to have a higher version, and the version is the day of the packages. Raise this
# number for another release with the packages of the same day, and go back to 0 with a new day.
AGAIN = 0
# The public keys of SoftwareOS's releases, one exported file for each. The update tool looks for
# them in the second place. The systemd package has keys of other distributions there.
KEYS = PROFILE / "keys"
KEYRING = "usr/lib/systemd/import-pubring.pgp"
COMPRESSION = {PUBLIC: ("-zlzma,109", "-C65536"), PRIVATE: ("-zlz4",)}
# On the medium. build/worker.sh writes both, and the start file's hook looks for the first one.
SYSTEM_FILE = "softwareos/system.erofs"
START_FILE = "softwareos/initrd.img"
# In the system: the name and version of each package, one per line
PACKAGE_LIST = "usr/share/softwareos/packages"
THEME = "usr/share/plymouth/themes/softwareos"
# The names that Plymouth's two-step module looks for. The second one takes the place of the
# PC maker's logo when the firmware has none.
THEME_LOGOS = {"watermark.png": "plymouth-full-256.png", "bgrt-fallback.png": "plymouth-S-128.png"}
# Pictures of the package's spinner theme. The module does not load without the last three,
# although nothing here asks for a password.
THEME_CIRCLE = ("throbber-*.png", "bullet.png", "entry.png", "lock.png")


def live_manifests(private=True):
    """The applications that an image brings along."""
    return selected(PROFILE / "applications.toml") if private else []


def is_private(iso):
    return iso.name.startswith(f"{PRIVATE}-")


def contents(packages, private):
    """The locked packages of one of the two images."""
    return [p for p in packages if p["live"] or (private and p["test"])]


# Everything here is either remote access, a hypervisor or cloud control channel, or
# disk, deployment and key management. SoftwareOS needs none of it. The one of systemd-networkd
# only keeps the list of a DHCP server, and it fails if the network goes off while it starts.
MASKED_UNITS = (
    "avahi-daemon.service", "avahi-daemon.socket", "cloud-init.target", "debug-shell.service",
    "hv_kvp_daemon.service", "hv_vss_daemon.service", "qemu-guest-agent.service", "shadow.timer",
    "sshd.service", "sshd.socket", "sshdgenkeys.service", "systemd-bootctl.socket",
    "systemd-cryptenroll.socket",
    "systemd-factory-reset.socket", "systemd-firstboot.service", "systemd-importd.service",
    "systemd-importd.socket", "systemd-machined.service", "systemd-machined.socket",
    "systemd-networkd-persistent-storage.service", "systemd-pcrlock.socket",
    "systemd-portabled.service", "systemd-repart.service", "systemd-repart.socket",
    "systemd-storage-block.socket", "systemd-storage-fs.socket", "systemd-sysext.socket",
    "systemd-sysinstall.service", "systemd-sysinstall.socket", "systemd-sysupdate.socket",
    "systemd-sysupdated.service", "vboxservice.service", "vmtoolsd.service",
    "vmware-vmblock-fuse.service",
)
# Generators run before units load, so masking sshd.service alone leaves the vsock and
# local SSH sockets. The others accept units, images or credentials from the host.
MASKED_GENERATORS = (
    "cloud-init-generator", "systemd-debug-generator", "systemd-gpt-auto-generator",
    "systemd-imds-generator", "systemd-import-generator", "systemd-ssh-generator",
)


def version(day, again=AGAIN):
    return f"{day:%Y.%m.%d}" + (f".{again}" if again else "")


def update_keys(folder=None):
    """All public keys in one file, as gpg reads them. Without one the system takes no update."""
    return b"".join(path.read_bytes() for path in sorted((folder or KEYS).glob("*.pgp")))


def prepare(tree):
    """Put SoftwareOS's own files into an empty tree. The packages follow in build/worker.sh."""
    # systemd ignores a unit in a *.wants folder that is not a link.
    shutil.copytree(PROFILE / "system", tree, symlinks=True,
                    ignore=shutil.ignore_patterns("*.license"))
    etc = tree / "etc"
    for folder, names in (("system", MASKED_UNITS), ("system-generators", MASKED_GENERATORS)):
        (etc / "systemd" / folder).mkdir(exist_ok=True)
        for name in names:
            (etc / "systemd" / folder / name).symlink_to("/dev/null")
    (etc / "cloud").mkdir(exist_ok=True)
    (etc / "cloud/cloud-init.disabled").touch()
    if keys := update_keys():
        (tree / KEYRING).parent.mkdir(parents=True, exist_ok=True)
        (tree / KEYRING).write_bytes(keys)


def start_picture(tree, package):
    """Complete the start theme with SoftwareOS's logos and Plymouth's loading circle.

    The image has no theme of the package, so the circle comes from the verified package itself.
    """
    theme = tree / THEME
    for name, source in THEME_LOGOS.items():
        shutil.copyfile(ROOT / "assets/branding/boot" / source, theme / name)
    spinner = "usr/share/plymouth/themes/spinner"
    subprocess.run(["bsdtar", "--no-same-owner", "--no-same-permissions",
                    f"--strip-components={len(Path(spinner).parts)}", "-xf", package, "-C", theme,
                    *(f"{spinner}/{name}" for name in THEME_CIRCLE)], check=True)


# SoftwareOS's logo for the text screens, and the icon of a window whose program brings none.
# crates/selector/src/logo.rs and tests/graphics/rc.xml look for them.
PICTURES = {
    "usr/share/softwareos/console/softwareos-8x16.pbm": "console/softwareos-8x16.pbm",
    "usr/share/softwareos/console/softwareos-16x32.pbm": "console/softwareos-16x32.pbm",
    "usr/share/icons/hicolor/scalable/apps/softwareos.svg":
        "desktop/hicolor/scalable/apps/softwareos.svg",
}
SESSION_PROGRAMS = ("softwareos-selector", "softwareos-graphics", "softwareos-installer",
                    "softwareos-network", "softwareos-session", "softwareos-sign-in",
                    "softwareos-window")


def install_session(tree, bindir, manifests):
    etc = tree / "etc"
    (etc / "passwd").write_text(
        "root:x:0:0::/root:/usr/bin/nologin\n"
        "live:x:1000:1000:SoftwareOS Live:/home/live:/usr/bin/softwareos-selector\n"
    )
    (etc / "group").write_text("root:x:0:root\nlive:x:1000:\n")
    (etc / "gshadow").write_text("root:::root\nlive:!::\n")
    (etc / "shadow").write_text("root:!:::::::\nlive:!:::::::\n")
    (tree / "usr/bin").mkdir(parents=True, exist_ok=True)
    for name in SESSION_PROGRAMS:
        shutil.copy(bindir / name, tree / "usr/bin" / name)
    catalog = tree / "usr/share/softwareos/catalog"
    catalog.mkdir(parents=True)
    for manifest in manifests:
        shutil.copyfile(manifest, catalog / manifest.name)
    for name, source in PICTURES.items():
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "assets/branding" / source, tree / name)
    tools = tree / "usr/lib/softwareos"
    tools.mkdir(parents=True, exist_ok=True)
    for name in HELPERS:
        shutil.copyfile(ROOT / "tools" / name, tools / name)


def set_modes(tree):
    """Give every file fixed permissions. Only the right to run one comes from the checkout."""
    for folder, _, names in os.walk(tree):
        os.chmod(folder, 0o755)
        for path in (Path(folder) / name for name in names):
            if not path.is_symlink():
                path.chmod(0o755 if path.stat().st_mode & 0o100 else 0o644)
    for name in ("shadow", "gshadow"):
        (tree / "etc" / name).chmod(0o400)


def unpack(package, folder):
    """Unpack one locked package from the cache, without the package manager's own records."""
    path = OUT / "cache" / package["filename"]
    verify_file(path, package["sha256"])
    subprocess.run([
        "bsdtar", "--no-same-owner", "--no-same-permissions", "--exclude=.MTREE",
        "--exclude=.PKGINFO", "--exclude=.BUILDINFO", "--exclude=.INSTALL", "-xf", path,
        "-C", folder], check=True)


def stage(worker, packages, bindir, test_inputs):
    """Unpack the builder's tools, collect the image's packages and prepare the system's tree."""
    private = test_inputs is not None
    repo = worker / "packages"
    repo.mkdir(parents=True)
    for package in packages:
        if package["tool"]:
            unpack(package, worker)
    for package in contents(packages, private):
        for suffix, field in (("", "sha256"), (".sig", "signature_sha256")):
            dest = repo / (package["filename"] + suffix)
            shutil.copyfile(OUT / "cache" / dest.name, dest)
            verify_file(dest, package[field])
    tree = worker / "work/system"
    prepare(tree)
    plymouth, = (p["filename"] for p in packages if p["name"] == "plymouth")
    start_picture(tree, repo / plymouth)
    install_session(tree, bindir, live_manifests(private))
    checksums = install_test_inputs(tree, test_inputs) if private else None
    set_modes(tree)
    for name in ("grub", "start"):
        shutil.copytree(PROFILE / name, worker / "profile" / name)
    shutil.copyfile(PROFILE / "pacman.conf", worker / "profile/pacman.conf")
    system, test = package_roots(PROFILE)
    (worker / "profile/packages").write_text("\n".join(system + test * private) + "\n")
    shutil.copyfile(ROOT / "build/worker.sh", worker / "build.sh")
    shutil.copyfile(ROOT / "build/uki.py", worker / "uki.py")
    shutil.copy(ROOT / "build/drop-privileges.sh", worker)
    return checksums


def inventory(listing, packages):
    """Return the image's package list if it holds exactly these packages of the lock."""
    expected = sorted(f"{p['name']} {p['version']}" for p in packages)
    if not expected or sorted(listing.decode().splitlines()) != expected:
        raise ValueError("the image's package inventory differs from the lock")
    return listing


def install_test_inputs(tree, inputs):
    """Add inert, generated data only to a separately named private test ISO."""
    folder = tree / "usr/share/softwareos/fixtures"
    folder.mkdir(parents=True)
    checksums = []
    if not inputs:
        raise ValueError("empty test inputs")
    for name, data in sorted(inputs.items()):
        if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,79}", name) or not data:
            raise ValueError("invalid test input")
        path = folder / name
        path.write_bytes(data)
        path.chmod(0o644)
        checksums.append(f"{digest(path)}  {name}\n")
    return "".join(checksums)


def build(lock, *, test_inputs=None):
    day = datetime.fromisoformat(lock["snapshot"]["core"]["date"]).replace(tzinfo=timezone.utc)
    folder = Path(tempfile.mkdtemp(prefix="build-", dir=OUT))
    print(f"Building in {folder}, see build.log", flush=True)
    name = PUBLIC if test_inputs is None else PRIVATE
    command = ["unshare", "--map-auto", "--map-root-user", "--mount", "--net", "--pid",
               "--fork", "--kill-child", "--uts", "--ipc", "--", "bash",
               str(ROOT / "build/isolate.sh"), str(int(day.timestamp())), version(day), name,
               *COMPRESSION[name]]
    (folder / "command.txt").write_text(shlex.join(command) + "\n")
    worker = folder / "worker"
    target = folder / "cargo"
    subprocess.run(["cargo", "build", "--release", "--locked", "--offline",
                    "--target-dir", target, "-p", "softwareos-selector"], cwd=ROOT, check=True)
    bindir = target / "release"
    gtk = subprocess.check_output(["pkg-config", "--cflags", "--libs", "gtk+-3.0"], text=True)
    subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", ROOT / "tests/graphics/window.c",
                    "-o", bindir / "softwareos-window", *shlex.split(gtk)], check=True)
    checksums = stage(worker, lock["packages"], bindir, test_inputs)
    with (folder / "build.log").open("wb") as log:
        subprocess.run(command, cwd=folder, check=True, stdout=log, stderr=subprocess.STDOUT)
    artifacts = folder / "artifacts"
    (worker / "work/out").rename(artifacts)
    shutil.rmtree(worker)
    iso, = artifacts.glob("softwareos-*-x86_64.iso")
    listing = inventory((artifacts / "pkglist.x86_64.txt").read_bytes(),
                        contents(lock["packages"], is_private(iso)))
    if checksums is not None:
        (artifacts / "fixtures.sha256").write_text(checksums)
    shutil.copyfile(LOCK, artifacts / LOCK.name)
    (artifacts / "selector.sha256").write_text(
        "".join(f"{digest(bindir / name)}  usr/bin/{name}\n" for name in SESSION_PROGRAMS)
    )
    shutil.copyfile(ROOT / "Cargo.lock", artifacts / "Cargo.lock")
    checksum = digest(iso)
    (artifacts / "SHA256SUMS").write_text(
        "".join(f"{digest(path)}  {path.name}\n" for path in sorted(artifacts.iterdir()))
    )
    print(f"ISO={iso}\nISO_SHA256={checksum}", flush=True)
    return listing


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", action="store_true", help="build twice from empty roots")
    args = parser.parse_args()
    if os.geteuid() == 0:
        raise ValueError("run as an ordinary user on a disposable Arch worker")
    os.umask(0o022)
    lock = resolve()
    listing = build(lock)
    if args.compare:
        if listing != build(resolve()):
            raise ValueError("clean build inventories differ")
        print(f"Clean builds match ({len(listing.splitlines())} live packages)")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, tarfile.TarError, subprocess.CalledProcessError) as exc:
        sys.exit(f"B02 build failed: {exc}")

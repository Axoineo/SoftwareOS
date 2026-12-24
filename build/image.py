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

HARDWARE_TOOLS = ("hardware.py", "hardware_console.py", "hardware_summary.py")


def live_manifests():
    return selected(PROFILE / "applications.toml")


# Everything here is either remote access, a hypervisor or cloud control channel, or
# disk, deployment and key management. An ordinary live session needs none of it.
MASKED_UNITS = (
    "archlinux-keyring-wkd-sync.timer", "avahi-daemon.service", "avahi-daemon.socket",
    "cloud-init.target", "debug-shell.service", "dirmngr@etc-pacman.d-gnupg.socket",
    "gpg-agent-browser@etc-pacman.d-gnupg.socket", "gpg-agent-extra@etc-pacman.d-gnupg.socket",
    "gpg-agent-ssh@etc-pacman.d-gnupg.socket", "gpg-agent@etc-pacman.d-gnupg.socket",
    "hv_kvp_daemon.service", "hv_vss_daemon.service", "keyboxd@etc-pacman.d-gnupg.socket",
    "qemu-guest-agent.service", "shadow.timer", "sshd.service", "sshd.socket",
    "sshdgenkeys.service", "systemd-bootctl.socket", "systemd-cryptenroll.socket",
    "systemd-factory-reset.socket", "systemd-firstboot.service", "systemd-importd.service",
    "systemd-importd.socket", "systemd-machined.service", "systemd-machined.socket",
    "systemd-pcrlock.socket", "systemd-portabled.service", "systemd-repart.service",
    "systemd-repart.socket", "systemd-storage-block.socket", "systemd-storage-fs.socket",
    "systemd-sysext.socket", "systemd-sysinstall.service", "systemd-sysinstall.socket",
    "systemd-sysupdate.socket", "systemd-sysupdated.service", "vboxservice.service",
    "vmtoolsd.service", "vmware-vmblock-fuse.service",
)
# Generators run before units load, so masking sshd.service alone leaves the vsock and
# local SSH sockets. The others accept units, images or credentials from the host.
MASKED_GENERATORS = (
    "cloud-init-generator", "systemd-debug-generator", "systemd-gpt-auto-generator",
    "systemd-imds-generator", "systemd-import-generator", "systemd-ssh-generator",
)


def overlay(worker):
    """Start from the locked Archiso profile, retaining upstream hooks and permissions."""
    profile = worker / "profile"
    shutil.copytree(worker / "usr/share/archiso/configs/baseline", profile, symlinks=True)
    etc = profile / "airootfs/etc"
    # The baseline enables networking, SSH with root passwords and guest agents. Drop its
    # whole service policy so an Archiso update cannot add another one unnoticed.
    shutil.rmtree(etc / "systemd")
    shutil.rmtree(etc / "ssh")
    shutil.copytree(PROFILE, profile, dirs_exist_ok=True, ignore=shutil.ignore_patterns("*.license"))
    (profile / "packages.x86_64").write_text("\n".join(package_roots(PROFILE)) + "\n")
    definition = profile / "profiledef.sh"
    with definition.open("a") as stream:
        stream.write('\niso_name="softwareos"\n')
        stream.write('file_permissions["/usr/lib/softwareos/recovery"]="0:0:755"\n')
        stream.write('file_permissions["/usr/lib/softwareos/drop-capabilities"]="0:0:755"\n')
    for name in ("grub/grub.cfg", "grub/loopback.cfg", "syslinux/syslinux-linux.cfg"):
        menu = profile / name
        menu.write_text(menu.read_text().replace("Arch Linux (", "SoftwareOS ("))
    # The baseline has an empty root password.
    (etc / "shadow").write_text("root:!:::::::\n")
    for folder, names in (("system", MASKED_UNITS), ("system-generators", MASKED_GENERATORS)):
        (etc / "systemd" / folder).mkdir(exist_ok=True)
        for name in names:
            (etc / "systemd" / folder / name).symlink_to("/dev/null")
    (etc / "cloud").mkdir(exist_ok=True)
    (etc / "cloud/cloud-init.disabled").touch()


SESSION_PROGRAMS = ("softwareos-selector", "softwareos-graphics", "softwareos-session",
                    "softwareos-window")


def install_session(profile, bindir):
    root = profile / "airootfs"
    etc = root / "etc"
    # Archiso populates the home directory from this preinstalled account.
    (etc / "passwd").write_text(
        "root:x:0:0::/root:/usr/bin/nologin\n"
        "live:x:1000:1000:SoftwareOS Live:/home/live:/usr/bin/softwareos-selector\n"
    )
    (etc / "group").write_text("root:x:0:root\nlive:x:1000:\n")
    (etc / "gshadow").write_text("root:::root\nlive:!::\n")
    (etc / "shadow").write_text("root:!:::::::\nlive:!:::::::\n")
    (root / "usr/bin").mkdir(parents=True, exist_ok=True)
    with (profile / "profiledef.sh").open("a") as stream:
        for name in SESSION_PROGRAMS:
            shutil.copyfile(bindir / name, root / "usr/bin" / name)
            stream.write(f'file_permissions["/usr/bin/{name}"]="0:0:755"\n')
        stream.write('file_permissions["/etc/gshadow"]="0:0:400"\n')
    catalog = root / "usr/share/softwareos/catalog"
    catalog.mkdir(parents=True)
    for manifest in live_manifests():
        shutil.copyfile(manifest, catalog / manifest.name)
    tools = root / "usr/lib/softwareos"
    tools.mkdir(parents=True, exist_ok=True)
    for name in HARDWARE_TOOLS:
        shutil.copyfile(ROOT / "tools" / name, tools / name)
        (tools / name).chmod(0o644)


def stage(worker, packages, bindir):
    repo = worker / "packages"
    repo.mkdir(parents=True)
    for package in packages:
        name = package["filename"]
        path = OUT / "cache" / name
        if package["live"]:
            for suffix, field in (("", "sha256"), (".sig", "signature_sha256")):
                dest = repo / (name + suffix)
                shutil.copyfile(OUT / "cache" / dest.name, dest)
                verify_file(dest, package[field])
            path = repo / name
        # The host kernel runs the namespace. Only the live root needs Linux.
        if package["name"] != "linux":
            subprocess.run([
                "bsdtar", "--no-same-owner", "--no-same-permissions",
                "--exclude=.MTREE", "--exclude=.PKGINFO", "--exclude=.BUILDINFO",
                "--exclude=.INSTALL", "-xf", path, "-C", worker,
            ], check=True)
    overlay(worker)
    install_session(worker / "profile", bindir)
    shutil.copyfile(ROOT / "build/worker.sh", worker / "build.sh")


def inventory(iso, packages):
    listing = subprocess.check_output(["bsdtar", "-xOf", iso, "arch/pkglist.x86_64.txt"])
    expected = sorted(f"{p['name']} {p['version']}" for p in packages if p["live"])
    if not expected or sorted(listing.decode().splitlines()) != expected:
        raise ValueError(f"{iso.name} package inventory differs from the lock")
    return listing


def install_test_inputs(profile, inputs):
    """Add inert, generated data only to a separately named private test ISO."""
    folder = profile / "airootfs/usr/share/softwareos/fixtures"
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
    with (profile / "profiledef.sh").open("a") as stream:
        stream.write('\niso_name="softwareos-hardware-test"\n')
        stream.write("airootfs_image_tool_options=('-zlz4' -E 'ztailpacking')\n")
    return "".join(checksums)


def build(lock, *, test_inputs=None):
    day = datetime.fromisoformat(lock["snapshot"]["core"]["date"]).replace(tzinfo=timezone.utc)
    folder = Path(tempfile.mkdtemp(prefix="build-", dir=OUT))
    print(f"Building in {folder}, see build.log", flush=True)
    command = ["unshare", "--map-auto", "--map-root-user", "--mount", "--net", "--pid",
               "--fork", "--kill-child", "--uts", "--ipc", "--", "bash",
               str(ROOT / "build/isolate.sh"), str(int(day.timestamp()))]
    (folder / "command.txt").write_text(shlex.join(command) + "\n")
    worker = folder / "worker"
    target = folder / "cargo"
    subprocess.run(["cargo", "build", "--release", "--locked", "--offline",
                    "--target-dir", target, "-p", "softwareos-selector"], cwd=ROOT, check=True)
    bindir = target / "release"
    gtk = subprocess.check_output(["pkg-config", "--cflags", "--libs", "gtk+-3.0"], text=True)
    subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", ROOT / "tests/graphics/window.c",
                    "-o", bindir / "softwareos-window", *shlex.split(gtk)], check=True)
    stage(worker, lock["packages"], bindir)
    if test_inputs is not None:
        checksums = install_test_inputs(worker / "profile", test_inputs)
    with (folder / "build.log").open("wb") as log:
        subprocess.run(command, cwd=folder, check=True, stdout=log, stderr=subprocess.STDOUT)
    artifacts = folder / "artifacts"
    (worker / "work/out").rename(artifacts)
    shutil.rmtree(worker)
    iso, = artifacts.glob("softwareos-*-x86_64.iso")
    listing = inventory(iso, lock["packages"])
    (artifacts / "pkglist.x86_64.txt").write_bytes(listing)
    if test_inputs is not None:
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
    # mkarchiso gives overlay files umask permissions. Never ship group-writable ones.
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

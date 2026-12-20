# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Build from the reviewed, verified local cache in a fresh networkless namespace."""
import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile

from resolve import LOCK, OUT, PROFILE, ROOT, digest, resolve, verify_file


def overlay(worker):
    """Start from the locked Archiso profile, retaining upstream hooks and permissions."""
    profile = worker / "profile"
    shutil.copytree(worker / "usr/share/archiso/configs/baseline", profile, symlinks=True)
    shutil.copytree(PROFILE, profile, dirs_exist_ok=True, ignore=shutil.ignore_patterns("*.license"))
    definition = profile / "profiledef.sh"
    with definition.open("a") as stream:
        stream.write('\niso_name="softwareos"\n')
    for name in ("grub/grub.cfg", "grub/loopback.cfg", "syslinux/syslinux-linux.cfg"):
        menu = profile / name
        menu.write_text(menu.read_text().replace("Arch Linux (", "SoftwareOS ("))
    etc = profile / "airootfs/etc"
    # The baseline has an empty root password and starts remote services.
    (etc / "shadow").write_text("root:!:::::::\n")
    (etc / "ssh/sshd_config.d/10-archiso.conf").unlink()
    system = etc / "systemd/system"
    (system / "multi-user.target.wants/sshd.service").unlink()
    for unit in ("sshd.service", "sshd.socket", "cloud-init.target"):
        (system / unit).symlink_to("/dev/null")
    (etc / "cloud").mkdir(exist_ok=True)
    (etc / "cloud/cloud-init.disabled").touch()


SESSION_PROGRAMS = ("softwareos-selector", "softwareos-graphics", "softwareos-window")


def install_session(profile, bindir):
    root = profile / "airootfs"
    etc = root / "etc"
    # Archiso populates the home directory from this preinstalled account.
    (etc / "passwd").write_text(
        "root:x:0:0::/root:/usr/bin/bash\n"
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
    for name in ("blender", "wireshark"):
        shutil.copyfile(ROOT / "SoftwareOS/catalog" / f"{name}.toml", catalog / f"{name}.toml")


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


def build(lock):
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
    with (folder / "build.log").open("wb") as log:
        subprocess.run(command, cwd=folder, check=True, stdout=log, stderr=subprocess.STDOUT)
    artifacts = folder / "artifacts"
    (worker / "work/out").rename(artifacts)
    shutil.rmtree(worker)
    iso, = artifacts.glob("softwareos-*-x86_64.iso")
    listing = inventory(iso, lock["packages"])
    (artifacts / "pkglist.x86_64.txt").write_bytes(listing)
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

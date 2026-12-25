# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check a local live build against the checkout without mounting the ISO."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "build"))
import audit_live
import image
from resolve import LOCK, PROFILE, ROOT

BOOT_MENU = "boot/grub/grub.cfg"
LOADERS = "EFI/BOOT/BOOTx64.EFI", "EFI/BOOT/BOOTIA32.EFI"


def check_repository(folder, packages):
    db = folder / "softwareos.db.tar.gz"
    subprocess.run(["gpgv", "--keyring", folder / "repository.gpg",
                    folder / "softwareos.db.tar.gz.sig", db], check=True)
    pending = {p["name"]: p for p in packages if p["live"]}
    with tarfile.open(db, "r:gz") as archive:
        for entry in archive:
            if not entry.isfile() or not entry.name.endswith("/desc"):
                continue
            fields = {}
            for block in archive.extractfile(entry).read().decode().strip().split("\n\n"):
                key, *values = block.splitlines()
                fields[key.strip("%")] = values
            name, = fields["NAME"]
            package = pending.pop(name, None)
            if package is None:
                raise ValueError(f"unexpected or duplicate repository package {name}")
            for key, field in (("SHA256SUM", "sha256"), ("VERSION", "version"),
                               ("FILENAME", "filename")):
                if fields[key] != [package[field]]:
                    raise ValueError(f"{key} mismatch for {name}")
            encoded, = fields["PGPSIG"]
            signature = base64.b64decode(encoded, validate=True)
            if hashlib.sha256(signature).hexdigest() != package["signature_sha256"]:
                raise ValueError(f"signature differs from lock for {name}")
    if pending:
        raise ValueError(f"missing repository packages {sorted(pending)}")


def check_overlay(iso):
    with tempfile.TemporaryDirectory(dir=iso.parent) as directory:
        filesystem = Path(directory) / "airootfs.erofs"
        with filesystem.open("wb") as output:
            subprocess.run(["bsdtar", "-xOf", iso, f"{image.medium()}/x86_64/airootfs.erofs"],
                           stdout=output, check=True)

        def read(name):
            return subprocess.check_output(
                ["dump.erofs", "--cat", f"--path=/{name}", filesystem]
            )

        for name in ("hostname", "issue"):
            if read(f"etc/{name}") != (PROFILE / "airootfs/etc" / name).read_bytes():
                raise ValueError(f"unexpected /etc/{name}")
        # Archiso adds the image name and version at the end.
        if not read("etc/os-release").startswith((PROFILE / "airootfs/etc/os-release").read_bytes()):
            raise ValueError("the image does not call itself SoftwareOS")
        shadow = read("etc/shadow").splitlines()
        for user in (b"root", b"live"):
            if not any(line.startswith(user + b":!:") for line in shadow):
                raise ValueError("expected locked root and live accounts")
        login = b"live:x:1000:1000:SoftwareOS Live:/home/live:/usr/bin/softwareos-selector"
        if login not in read("etc/passwd").splitlines():
            raise ValueError("live user must log in to the selector")
        override = "etc/systemd/system/getty@tty1.service.d/selector.conf"
        if read(override) != (PROFILE / "airootfs" / override).read_bytes():
            raise ValueError("unexpected tty1 configuration")
        for manifest in image.live_manifests():
            name = manifest.name
            if read(f"usr/share/softwareos/catalog/{name}") != manifest.read_bytes():
                raise ValueError(f"catalog mismatch for {name}")
        for name in image.HARDWARE_TOOLS:
            if read(f"usr/lib/softwareos/{name}") != (ROOT / "tools" / name).read_bytes():
                raise ValueError(f"hardware helper differs from checkout: {name}")
        programs = [f"usr/bin/{name}" for name in image.SESSION_PROGRAMS]
        expected = "".join(f"{hashlib.sha256(read(path)).hexdigest()}  {path}\n"
                           for path in programs)
        if (iso.parent / "selector.sha256").read_text() != expected:
            raise ValueError("session program digest mismatch")
        if (iso.parent / "Cargo.lock").read_bytes() != (ROOT / "Cargo.lock").read_bytes():
            raise ValueError("Rust inputs differ from checkout")
        if read("etc/cloud/cloud-init.disabled") != b"":
            raise ValueError("unexpected cloud-init marker")
        check_security(iso, filesystem, Path(directory))


def main_archive(data):
    """Skip the uncompressed early cpio that mkinitcpio puts before the main image."""
    offset = 0
    while data[offset:offset + 6] == b"070701":
        size, length = (int(data[offset + at:offset + at + 8], 16) for at in (54, 94))
        name = data[offset + 110:offset + 109 + length]
        offset = (offset + 110 + length + 3) & ~3
        offset = (offset + size + 3) & ~3
        if name == b"TRAILER!!!":
            while data[offset:offset + 1] == b"\0":
                offset += 1
            return data[offset:]
    raise ValueError("unexpected initramfs layout")


def check_loaders(iso):
    """build/worker.sh explains why the loaders must not use configfile."""
    for name in LOADERS:
        loader = subprocess.check_output(["bsdtar", "-xOf", iso, name])
        if f'\n    source "(${{ARCHISO_HINT}})/{BOOT_MENU}"\n'.encode() not in loader:
            raise ValueError(f"{name} does not load the boot menu with source")


def check_security(iso, filesystem, folder):
    fixtures = iso.parent / "fixtures.sha256"
    hardware = iso.name.startswith("softwareos-hardware-test-")
    if hardware != fixtures.is_file():
        raise ValueError("private image name and test data inventory disagree")
    menu = subprocess.check_output(["bsdtar", "-xOf", iso, BOOT_MENU])
    if problems := list(audit_live.boot_menu(menu)):
        raise ValueError("\n".join(problems))
    early = folder / "initramfs"
    early.mkdir()
    packed = subprocess.check_output(
        ["bsdtar", "-xOf", iso, f"{image.medium()}/boot/x86_64/initramfs-linux.img"])
    subprocess.run(["bsdtar", "-xf", "-", "-C", early], input=main_archive(packed), check=True)
    # Map subordinate IDs to keep the image owners without any host privilege. Extract and
    # delete inside the namespace because ordinary users cannot remove those files.
    script = '''
trap 'rm -rf -- "$2"' EXIT
fsck.erofs --extract="$2" --preserve --xattrs "$1" >/dev/null && python3 -B "$3" "$2" "$4" "${@:5}"
'''
    result = subprocess.run(
        ["unshare", "--map-auto", "--map-root-user", "--", "bash", "-c", script, "audit",
         filesystem, folder / "root", audit_live.__file__, early, fixtures if hardware else "-",
         *(p.name for p in image.live_manifests())],
        stderr=subprocess.PIPE, text=True)
    if result.returncode:
        raise ValueError(f"live security policy\n{result.stderr.strip()}")


def inspect(folder):
    if (folder / LOCK.name).read_bytes() != LOCK.read_bytes():
        raise ValueError("artifact lock differs from checkout")
    packages = json.loads(LOCK.read_text())["packages"]
    iso, = folder.glob("softwareos-*-x86_64.iso")
    listing = image.inventory(iso, packages)
    if listing != (folder / "pkglist.x86_64.txt").read_bytes():
        raise ValueError("saved inventory differs from ISO")
    check_repository(folder, packages)
    check_overlay(iso)
    check_loaders(iso)
    print(f"{iso.name} passed inventory, repository, live root, loader and security checks")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifacts", type=Path, help="trusted local build artifacts directory")
    try:
        inspect(parser.parse_args().artifacts.resolve())
    except (OSError, KeyError, ValueError, subprocess.CalledProcessError, tarfile.TarError) as exc:
        sys.exit(f"Image inspection failed: {exc}")

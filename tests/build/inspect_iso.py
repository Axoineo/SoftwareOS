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
import uki
from resolve import LOCK, PROFILE, ROOT

BOOT_MENU = "boot/grub/grub.cfg"
LOADERS = "EFI/BOOT/BOOTx64.EFI", "EFI/BOOT/BOOTIA32.EFI"
KERNEL = "softwareos/vmlinuz"
# The installer copies the first one and the system to a disk, and reads the hash in the second one.
BOOT_FILE, HASH = "softwareos/boot.efi", "softwareos/system.txt"
# boot.cat belongs to the start from a disc.
MEDIUM = {BOOT_MENU, *LOADERS, KERNEL, image.START_FILE, image.SYSTEM_FILE, BOOT_FILE, HASH,
          "EFI/boot.cat"}


def check_repository(folder, packages):
    """Require exactly these packages of the lock in the builder's signed repository."""
    db = folder / "softwareos.db.tar.gz"
    subprocess.run(["gpgv", "--keyring", folder / "repository.gpg",
                    folder / "softwareos.db.tar.gz.sig", db], check=True)
    pending = {p["name"]: p for p in packages}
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


def check_medium(iso):
    """Require SoftwareOS's name on the medium, only the known files and the reviewed menu."""
    with iso.open("rb") as stream:
        stream.seek(16 * 2048)
        header = stream.read(2048)
    # The label, the publisher and the preparer. This header has capital letters only.
    names = [header[start:end].decode("ascii").strip()
             for start, end in ((40, 72), (318, 446), (446, 574))]
    if names != ["SOFTWAREOS"] * 3:
        raise ValueError(f"unexpected names of the medium: {', '.join(names)}")
    listing = subprocess.check_output(["bsdtar", "-tf", iso], text=True).splitlines()
    folders = {str(parent) for name in MEDIUM for parent in Path(name).parents}
    files = {name.strip("./") for name in listing} - folders - {""}
    if files != MEDIUM:
        raise ValueError(f"unexpected files on the medium: {sorted(files ^ MEDIUM)}")
    if read_medium(iso, BOOT_MENU) != (PROFILE / "grub/grub.cfg").read_bytes():
        raise ValueError("the boot menu differs from the profile")
    # Each loader has its settings built in.
    settings = (PROFILE / "grub/loader.cfg").read_bytes()
    for name in LOADERS:
        loader = read_medium(iso, name)
        if settings not in loader:
            raise ValueError(f"{name} does not have the settings of the profile")
        if audit_live.OTHER_SYSTEM.search(loader):
            raise ValueError(f"{name} names another system")


def read_medium(iso, name):
    return subprocess.check_output(["bsdtar", "-xOf", iso, name])


def check_boot_file(iso, filesystem, read):
    """Make the boot file of an installed system again from the parts on the medium. It has to know
    the hash of exactly this system."""
    line = read_medium(iso, HASH).decode().strip()
    known = dict(word.split("=") for word in line.split())
    offset = int(known["softwareos.blocks"]) * 4096
    subprocess.run(["veritysetup", "verify", filesystem, filesystem, known["softwareos.system"],
                    f"--hash-offset={offset}"], check=True)
    settings = f"{line} drm.panic_screen=user quiet splash"
    parts = (read("usr/lib/systemd/boot/efi/linuxx64.efi.stub"), read_medium(iso, KERNEL),
             read_medium(iso, image.START_FILE), read("etc/os-release"))
    if read_medium(iso, BOOT_FILE) != uki.build(
            *parts, [settings, ("safe graphics", f"{settings} nomodeset")]):
        raise ValueError("the boot file of an installed system differs from its parts")


def check_system(iso, listing):
    with tempfile.TemporaryDirectory(dir=iso.parent) as directory:
        filesystem = Path(directory) / "system.erofs"
        with filesystem.open("wb") as output:
            subprocess.run(["bsdtar", "-xOf", iso, image.SYSTEM_FILE], stdout=output, check=True)

        def read(name):
            return subprocess.check_output(
                ["dump.erofs", "--cat", f"--path=/{name}", filesystem]
            )

        if read(image.PACKAGE_LIST) != listing:
            raise ValueError("the system's package list differs from the saved inventory")
        for name in ("hostname", "issue"):
            if read(f"etc/{name}") != (PROFILE / "system/etc" / name).read_bytes():
                raise ValueError(f"unexpected /etc/{name}")
        # The builder adds the image's name and version at the end.
        if not read("etc/os-release").startswith((PROFILE / "system/etc/os-release").read_bytes()):
            raise ValueError("the image does not call itself SoftwareOS")
        shadow = read("etc/shadow").splitlines()
        for user in (b"root", b"live"):
            if not any(line.startswith(user + b":!:") for line in shadow):
                raise ValueError("expected locked root and live accounts")
        login = b"live:x:1000:1000:SoftwareOS Live:/home/live:/usr/bin/softwareos-selector"
        if login not in read("etc/passwd").splitlines():
            raise ValueError("live user must log in to the selector")
        override = "etc/systemd/system/getty@tty1.service.d/selector.conf"
        if read(override) != (PROFILE / "system" / override).read_bytes():
            raise ValueError("unexpected tty1 configuration")
        for manifest in image.live_manifests(image.is_private(iso)):
            name = manifest.name
            if read(f"usr/share/softwareos/catalog/{name}") != manifest.read_bytes():
                raise ValueError(f"catalog mismatch for {name}")
        for name in image.HELPERS:
            if read(f"usr/lib/softwareos/{name}") != (ROOT / "tools" / name).read_bytes():
                raise ValueError(f"helper differs from checkout: {name}")
        programs = [f"usr/bin/{name}" for name in image.SESSION_PROGRAMS]
        expected = "".join(f"{hashlib.sha256(read(path)).hexdigest()}  {path}\n"
                           for path in programs)
        if (iso.parent / "selector.sha256").read_text() != expected:
            raise ValueError("session program digest mismatch")
        if (iso.parent / "Cargo.lock").read_bytes() != (ROOT / "Cargo.lock").read_bytes():
            raise ValueError("Rust inputs differ from checkout")
        if read("etc/cloud/cloud-init.disabled") != b"":
            raise ValueError("unexpected cloud-init marker")
        check_boot_file(iso, filesystem, read)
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


def check_security(iso, filesystem, folder):
    fixtures = iso.parent / "fixtures.sha256"
    private = image.is_private(iso)
    if private != fixtures.is_file():
        raise ValueError("private image name and test data inventory disagree")
    if problems := list(audit_live.boot_menu(read_medium(iso, BOOT_MENU))):
        raise ValueError("\n".join(problems))
    early, database = folder / "start-file", folder / "database"
    early.mkdir()
    database.mkdir()
    subprocess.run(["bsdtar", "-xf", "-", "-C", early],
                   input=main_archive(read_medium(iso, image.START_FILE)), check=True)
    subprocess.run(["bsdtar", "-xf", iso.parent / "database.tar.zst", "-C", database], check=True)
    # Map subordinate IDs to keep the image owners without any host privilege. Extract and
    # delete inside the namespace because ordinary users cannot remove those files.
    script = '''
trap 'rm -rf -- "$2"' EXIT
fsck.erofs --extract="$2" --preserve --xattrs "$1" >/dev/null && python3 -B "$3" "$2" "${@:4}"
'''
    result = subprocess.run(
        ["unshare", "--map-auto", "--map-root-user", "--", "bash", "-c", script, "audit",
         filesystem, folder / "root", audit_live.__file__, early, database,
         fixtures if private else "-"],
        stderr=subprocess.PIPE, text=True)
    if result.returncode:
        raise ValueError(f"live security policy\n{result.stderr.strip()}")


def inspect(folder):
    if (folder / LOCK.name).read_bytes() != LOCK.read_bytes():
        raise ValueError("artifact lock differs from checkout")
    iso, = folder.glob("softwareos-*-x86_64.iso")
    packages = image.contents(json.loads(LOCK.read_text())["packages"], image.is_private(iso))
    listing = image.inventory((folder / "pkglist.x86_64.txt").read_bytes(), packages)
    check_repository(folder, packages)
    check_medium(iso)
    check_system(iso, listing)
    print(f"{iso.name} passed inventory, repository, medium, live root and security checks")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifacts", type=Path, help="trusted local build artifacts directory")
    try:
        inspect(parser.parse_args().artifacts.resolve())
    except (OSError, KeyError, ValueError, subprocess.CalledProcessError, tarfile.TarError) as exc:
        sys.exit(f"Image inspection failed: {exc}")

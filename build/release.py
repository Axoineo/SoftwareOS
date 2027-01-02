# SPDX-FileCopyrightText: Copyright © 2027 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Make the folder that updates come from, sign it and check it (ADR 0020).

A release has the system and the boot file of a public image, a list of their checksums and a
signature of that list. systemd-sysupdate reads it. Making and checking need no private key, and
signing needs no image, so the key can stay on another computer.
"""
import argparse
from datetime import date, datetime, timedelta, timezone
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import image
from resolve import digest

LIST, SIGNATURE = "SHA256SUMS", "SHA256SUMS.gpg"
# After this time a PC refuses the list, so nobody can hide a newer release behind it for longer.
# The same image can go into a new folder with a new date.
DAYS = 90
VERSION = r"\d{4}\.\d{2}\.\d{2}(?:\.[1-9]\d*)?"
# The number between version and architecture becomes the number of the partition. The boot file
# finds its system that way.
SYSTEM = re.compile(rf"softwareos_({VERSION})_([0-9a-f]{{32}})_x86-64\.erofs")
BOOT = re.compile(rf"softwareos_({VERSION})_x86-64\.efi")
DATE = re.compile(r"BEST-BEFORE-(\d{4}-\d{2}-\d{2})")
NOTHING = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def today():
    """systemd-sysupdate counts in UTC as well."""
    return datetime.now(timezone.utc).date()


def extract(iso, name, place):
    with place.open("xb") as output:
        subprocess.run(["bsdtar", "-xOf", iso, name], stdout=output, check=True)


def about(boot):
    """Return the version and the hash of the system from the boot file of an installed system."""
    data = boot.read_bytes()
    found = []
    for word in (rb"^IMAGE_ID=(.+)$", rb"^IMAGE_VERSION=(.+)$",
                 rb"\bsoftwareos\.system=([0-9a-f]{64}) softwareos\.blocks=(\d+)\b"):
        values = set(re.findall(word, data, re.M))
        if len(values) != 1:
            raise ValueError("the boot file does not say clearly which system it starts")
        found.append(values.pop())
    name, version, (root, blocks) = found
    if name.decode() != image.PUBLIC:
        raise ValueError("only a public image can become a release")
    if not re.fullmatch(VERSION, version.decode()):
        raise ValueError(f"unexpected version {version.decode()}")
    return version.decode(), root.decode(), int(blocks)


def write_list(folder, day):
    """List the files of a release and the day on which it ends."""
    marker = folder / f"BEST-BEFORE-{day.isoformat()}"
    marker.touch(exist_ok=False)
    lines = [f"{digest(path)}  {path.name}\n" for path in sorted(folder.iterdir())]
    (folder / LIST).write_text("".join(lines))


def make(iso, folder):
    """Put the files of a public image into a new folder."""
    folder.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".release-", dir=folder.parent))
    try:
        system, boot = work / "system", work / "boot"
        extract(iso, "softwareos/boot.efi", boot)
        version, root, blocks = about(boot)
        extract(iso, image.SYSTEM_FILE, system)
        subprocess.run(["veritysetup", "verify", system, system, root,
                        f"--hash-offset={blocks * 4096}"], check=True)
        system.rename(work / f"softwareos_{version}_{root[:32]}_x86-64.erofs")
        boot.rename(work / f"softwareos_{version}_x86-64.efi")
        write_list(work, today() + timedelta(DAYS))
        check(work)
        work.chmod(0o755)
        # Fails if the folder has files already.
        work.rename(folder)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return version


def verify(folder, keys):
    """Check the signature with the public keys that an image of this checkout has."""
    ring = image.update_keys(keys)
    if not ring:
        raise ValueError(f"there is no public key in {keys}")
    with tempfile.NamedTemporaryFile(suffix=".pgp") as file:
        file.write(ring)
        file.flush()
        if subprocess.run(["gpgv", "--quiet", "--keyring", file.name, folder / SIGNATURE,
                           folder / LIST], stderr=subprocess.DEVNULL).returncode:
            raise ValueError("no key of SoftwareOS has signed this list")


def check(folder, keys=None):
    """Refuse a folder that is not exactly one complete release. With keys it must be signed."""
    if keys:
        verify(folder, keys)
    lines = (folder / LIST).read_text().splitlines()
    rows = [re.fullmatch(r"([0-9a-f]{64})  ([A-Za-z0-9._-]+)", line) for line in lines]
    if not all(rows) or len(rows) != 3:
        raise ValueError("the list needs a system, a boot file and a date, and nothing else")
    sums = {row[2]: row[1] for row in rows}
    found = [[match for name in sums if (match := kind.fullmatch(name))]
             for kind in (SYSTEM, BOOT, DATE)]
    if [len(matches) for matches in found] != [1, 1, 1]:
        raise ValueError("the list needs a system, a boot file and a date, and nothing else")
    (system,), (boot,), (end,) = found
    if system[1] != boot[1]:
        raise ValueError("the system and the boot file have different versions")
    left = (date.fromisoformat(end[1]) - today()).days
    if not 0 < left <= DAYS:
        raise ValueError(f"the release ends on {end[1]}, allowed are 1 to {DAYS} days")
    if sums[end[0]] != NOTHING:
        raise ValueError("the file with the date is not empty")
    expected = {*sums, LIST} | ({SIGNATURE} if keys else set())
    if {path.name for path in folder.iterdir()} != expected:
        raise ValueError("the folder has other files than the list")
    for name, value in sums.items():
        path = folder / name
        if path.is_symlink() or not path.is_file() or digest(path) != value:
            raise ValueError(f"{name} differs from the list")
    version, root, _blocks = about(folder / boot[0])
    if (version, root[:32]) != (system[1], system[2]):
        raise ValueError("the boot file belongs to another system")
    return version


def sign(folder, key, keys):
    """Sign a complete release. Images that do not know the key would refuse it, so this does too."""
    check(folder)
    signature = folder / SIGNATURE
    try:
        subprocess.run(["gpg", "--quiet", "--local-user", f"{key}!", "--output", signature,
                        "--detach-sign", folder / LIST], check=True)
        return check(folder, keys)
    except BaseException:
        signature.unlink(missing_ok=True)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("make", help="put the files of a public image into a new folder")
    add.add_argument("iso", type=Path)
    add.add_argument("folder", type=Path)
    add = commands.add_parser("sign", help="sign the folder with a key that gpg has")
    add.add_argument("folder", type=Path)
    add.add_argument("--key", required=True, help="the whole fingerprint")
    add.add_argument("--keys", type=Path, default=image.KEYS, help="folder of the public keys")
    add = commands.add_parser("check", help="check a signed folder")
    add.add_argument("folder", type=Path)
    add.add_argument("--keys", type=Path, default=image.KEYS, help="folder of the public keys")
    args = parser.parse_args()
    if args.command == "make":
        version = make(args.iso, args.folder)
        print(f"{args.folder} has SoftwareOS {version} without a signature")
    elif args.command == "sign":
        if not re.fullmatch(r"[0-9A-Fa-f]{40}|[0-9A-Fa-f]{64}", args.key):
            raise ValueError("name the key with its whole fingerprint")
        print(f"Signed SoftwareOS {sign(args.folder, args.key, args.keys)}")
    else:
        print(f"SoftwareOS {check(args.folder, args.keys)} is complete and signed")


if __name__ == "__main__":
    os.umask(0o022)
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"Release failed: {error}")

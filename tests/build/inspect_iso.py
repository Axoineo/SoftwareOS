# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check a local B02 build against the checkout without mounting the ISO."""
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
import image
from resolve import LOCK, PROFILE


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
            subprocess.run(["bsdtar", "-xOf", iso, "arch/x86_64/airootfs.erofs"],
                           stdout=output, check=True)

        def read(name):
            return subprocess.check_output(
                ["dump.erofs", "--cat", f"--path=/etc/{name}", filesystem]
            )

        for name in ("hostname", "issue"):
            if read(name) != (PROFILE / "airootfs/etc" / name).read_bytes():
                raise ValueError(f"unexpected /etc/{name}")
        if not read("shadow").startswith(b"root:!:"):
            raise ValueError("expected locked root account")
        if read("cloud/cloud-init.disabled") != b"":
            raise ValueError("unexpected cloud-init marker")
        for unit in ("sshd.service", "sshd.socket", "cloud-init.target"):
            if read(f"systemd/system/{unit}") != b"/dev/null":
                raise ValueError(f"missing mask for {unit}")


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
    print(f"{iso.name} passed inventory, repository and live root checks")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifacts", type=Path, help="trusted local build artifacts directory")
    try:
        inspect(parser.parse_args().artifacts.resolve())
    except (OSError, KeyError, ValueError, subprocess.CalledProcessError, tarfile.TarError) as exc:
        sys.exit(f"Image inspection failed: {exc}")

# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Resolve a single Arch snapshot using an empty pacman state and verify its packages."""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out/b02"
PROFILE = ROOT / "profiles/live"
LOCK = ROOT / "locks/arch-x86_64.json"
KEYS = Path("/usr/share/pacman/keyrings")
# What the builder's own root needs. The start file takes its programs from there, so plymouth is
# one of them. The package manager and the tools for start files are not in the image.
BUILD_TOOLS = ["archlinux-keyring", "cryptsetup", "dosfstools", "erofs-utils", "grub",
               "libisoburn", "mkinitcpio", "mtools", "pacman", "plymouth", "python"]

sys.path.insert(0, str(ROOT / "SoftwareOS/tools"))
from applications import configuration


def package_roots(profile=PROFILE):
    """The packages of the system, and those that applications.toml adds to the test image."""
    system = shlex.split((profile / "packages.x86_64").read_text(), comments=True)
    _, packages = configuration(profile / "applications.toml")
    test = sorted(packages.difference(system))
    if not system or any(not re.fullmatch("[a-z0-9][a-z0-9@+_.-]*", name) for name in system + test):
        raise ValueError("expected explicit Arch package names")
    return system, test


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def snapshot_url(pins):
    if set(pins) != {"core", "extra"} or pins["core"]["date"] != pins["extra"]["date"]:
        raise ValueError("core and extra must use the same snapshot date")
    day = date.fromisoformat(pins["core"]["date"])
    for pin in pins.values():
        if not re.fullmatch("[a-f0-9]{64}", pin["sha256"]):
            raise ValueError("invalid database digest")
    return f"https://archive.archlinux.org/repos/{day:%Y/%m/%d}"


def verify_file(path, expected):
    if path.is_symlink() or not path.is_file() or digest(path) != expected:
        raise ValueError(f"missing or mismatched SHA-256 for {path.name}")


def obtain(path, expected, url, online):
    if online and not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as directory:
            tmp = Path(directory) / path.name
            subprocess.run(["curl", "-q", "--proto", "=https", "--retry", "3",
                            "--fail", "--location", "--silent", "--show-error",
                            "--output", tmp, url], check=True)
            verify_file(tmp, expected)
            tmp.replace(path)
    verify_file(path, expected)


def closure(work, pins, url, groups, online):
    """Use pacman's own provider selection without reading installed host packages."""
    sync = work / "sync"
    sync.mkdir()
    (work / "local").mkdir()
    conf = work / "pacman.conf"
    config = "[options]\nArchitecture = x86_64\nSigLevel = Required DatabaseOptional\n"
    for repo, pin in pins.items():
        db = OUT / "inputs" / f"{repo}.db"
        obtain(db, pin["sha256"], f"{url}/{repo}/os/x86_64/{db.name}", online)
        shutil.copyfile(db, sync / db.name)
        verify_file(sync / db.name, pin["sha256"])
        config += f"[{repo}]\nServer = {url}/$repo/os/$arch\n"
    conf.write_text(config)

    def select(packages):
        lines = subprocess.check_output([
            "pacman", "--config", conf, "--dbpath", work, "--cachedir", work,
            # The kernel package asks for a tool that makes start files. The image has none.
            "--assume-installed", "initramfs=1",
            "-Sp", "--noconfirm", "--print-format", "%r/%f", *packages
        ], text=True)
        return set(lines.splitlines())

    # Each group on its own, so a package of one can never bring anything into another.
    return [select(roots) for roots in groups]


def package_metadata(sync, pins, selected):
    remaining = selected.copy()
    for repo in pins:
        with tarfile.open(sync / f"{repo}.db", "r|*") as db:
            for member in db:
                if not member.isfile() or not member.name.endswith("/desc"):
                    continue
                data = db.extractfile(member).read().decode()
                fields = {}
                for block in data.strip().split("\n\n"):
                    key, *values = block.splitlines()
                    fields[key.strip("%")] = values
                filename, = fields["FILENAME"]
                key = f"{repo}/{filename}"
                if key not in remaining:
                    continue
                if not re.fullmatch(r"[a-zA-Z0-9@+_.:-]+\.pkg\.tar\.zst", filename):
                    raise ValueError(f"unsafe filename {filename!r}")
                remaining.remove(key)
                yield key, fields
    if remaining:
        raise ValueError(f"missing package metadata for {sorted(remaining)}")


def verify_signature(ring, revoked, package, signature):
    result = subprocess.run(
        ["gpgv", "--status-fd", "1", "--keyring", ring, "-", package],
        input=signature, capture_output=True,
    )
    valid = [line.split() for line in result.stdout.decode().splitlines()
             if line.startswith("[GNUPG:] VALIDSIG ")]
    if result.returncode or len(valid) != 1:
        raise ValueError(f"bad or untrusted Arch signature for {package.name}")
    signing, primary = valid[0][2], valid[0][-1]
    if signing in revoked or primary in revoked:
        raise ValueError(f"revoked Arch signer for {package.name}")
    return signing


def resolve(online=False, update=False):
    pins = tomllib.loads((ROOT / "locks/snapshot.toml").read_text())
    url = snapshot_url(pins)
    roots, test_roots = package_roots()
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUT) as directory:
        work = Path(directory)
        live, private, tools = closure(
            work, pins, url, (roots, roots + test_roots, BUILD_TOOLS), online)
        if missing := live - private:
            raise ValueError(f"the test image would miss {sorted(missing)}")
        total = private | tools
        ring = work / "arch.gpg"
        subprocess.run(["gpg", "--no-options", "--homedir", work, "--batch", "--dearmor",
                        "-o", ring, KEYS / "archlinux.gpg"], check=True)
        revoked = set((KEYS / "archlinux-revoked").read_text().splitlines())

        def verify(item):
            key, meta = item
            repo, filename = key.split("/")
            package = OUT / "cache" / filename
            sha, = meta["SHA256SUM"]
            obtain(package, sha, f"{url}/{repo}/os/x86_64/{filename}", online)
            sig = base64.b64decode(meta["PGPSIG"][0], validate=True)
            signer = verify_signature(ring, revoked, package, sig)
            detached = package.with_name(filename + ".sig")
            if online and not detached.exists():
                with detached.open("xb") as stream:
                    stream.write(sig)
            verify_file(detached, hashlib.sha256(sig).hexdigest())
            return {
                "name": meta["NAME"][0], "version": meta["VERSION"][0],
                "base": meta["BASE"][0], "arch": meta["ARCH"][0],
                "repo": repo, "filename": filename, "sha256": sha, "signer": signer,
                "signature_sha256": hashlib.sha256(sig).hexdigest(),
                "licenses": meta["LICENSE"], "live": key in live,
                "test": key in private and key not in live, "tool": key in tools,
            }

        print(f"Verifying {len(total)} packages ({len(live)} live, {len(private - live)} only in "
              f"the test image, {len(tools)} tools)", flush=True)
        with ThreadPoolExecutor(max_workers=6) as pool:
            packages = list(pool.map(verify, package_metadata(work / "sync", pins, total)))
    lock = {"schema": 1, "snapshot": pins, "archive": url, "roots": roots,
            "test_roots": test_roots, "builder": BUILD_TOOLS, "packages": sorted(packages, key=lambda p: p["name"])}
    encoded = json.dumps(lock, indent=2) + "\n"
    if update:
        LOCK.write_text(encoded)
    elif not LOCK.exists() or LOCK.read_text() != encoded:
        raise ValueError("closure differs from reviewed lock. Review inputs before updating it")
    print(f"Verified {LOCK.name} SHA-256 {digest(LOCK)}", flush=True)
    return lock


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--update", action="store_true", help="write a new lock for review")
    args = parser.parse_args()
    try:
        resolve(online=True, update=args.update)
    except (OSError, ValueError, KeyError, tarfile.TarError, subprocess.CalledProcessError) as exc:
        sys.exit(f"B02 resolution failed: {exc}")

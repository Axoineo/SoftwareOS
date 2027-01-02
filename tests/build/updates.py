# SPDX-FileCopyrightText: Copyright © 2027 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Offer good and bad releases to the update tool of a finished image (ADR 0020).

It runs the tool from the image's own files in a sandbox, with keys made for this run. It starts no
PC and writes only below out/r01. Needs bsdtar, erofs-utils, cryptsetup, Bubblewrap and GnuPG.
"""
from datetime import timedelta
import functools
import http.server
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "build"))
import image
import release

NUMBER = "0123456789abcdef" * 2
TRANSFER = """[Transfer]
Verify=yes
[Source]
Type=url-file
Path={address}
MatchPattern=softwareos_@v_{number}%a.{kind}
[Target]
Type=regular-file
Path={disk}
MatchPattern=softwareos_@v.{kind}
InstancesMax=2
"""


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass


class Trial:
    def __init__(self, iso, folder):
        self.folder, self.root = folder, folder / "root"
        self.shop, self.disk, self.rules = (folder / name for name in ("shop", "disk", "rules"))
        system = folder / "system.erofs"
        release.extract(iso, image.SYSTEM_FILE, system)
        subprocess.run(["fsck.erofs", f"--extract={self.root}", "--no-preserve", system],
                       check=True, stdout=subprocess.DEVNULL)
        system.unlink()
        self.shipped = self.ring()
        os.environ["GNUPGHOME"] = str(folder / "gpg")
        (folder / "gpg").mkdir(mode=0o700)
        (folder / "gpg/gpg.conf").write_text("trust-model always\n")
        self.keys = {name: self.new_key(name) for name in ("first", "second", "stranger")}
        self.server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), functools.partial(Quiet, directory=str(self.shop)))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def ring(self):
        path = self.root / image.KEYRING
        return path.read_bytes() if path.is_file() else b""

    def new_key(self, name):
        user = f"SoftwareOS {name} key of a test"
        subprocess.run(["gpg", "--batch", "--quiet", "--passphrase", "", "--quick-generate-key",
                        user, "ed25519", "sign", "1d"], check=True, stderr=subprocess.DEVNULL)
        listing = subprocess.check_output(["gpg", "--batch", "--with-colons", "--list-keys", user],
                                          text=True)
        place = self.folder / "keys" / name
        place.mkdir(parents=True)
        (place / f"{name}.pgp").write_bytes(subprocess.check_output(["gpg", "--export", user]))
        return next(line.split(":")[9] for line in listing.splitlines() if line.startswith("fpr"))

    def trust(self, *names):
        """The public keys that the image on this PC has."""
        path = self.root / image.KEYRING
        path.unlink(missing_ok=True)
        if data := b"".join(image.update_keys(self.folder / "keys" / n) for n in names):
            path.write_bytes(data)

    def clean(self, has="2027.01.01"):
        for folder in (self.shop, self.disk, self.rules):
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir()
        for kind in ("erofs", "efi"):
            (self.disk / f"softwareos_{has}.{kind}").write_text("old")
        for order, kind, number in ((50, "erofs", "@u_"), (90, "efi", "")):
            (self.rules / f"{order}-{kind}.transfer").write_text(TRANSFER.format(
                address=f"http://127.0.0.1:{self.server.server_port}/", disk=self.disk,
                kind=kind, number=number))

    def offer(self, version="2027.01.02", *, key="first", days=30, architecture="x86-64"):
        """A small release with the names of a real one"""
        for name in (f"{version}_{NUMBER}_{architecture}.erofs", f"{version}_{architecture}.efi"):
            (self.shop / f"softwareos_{name}").write_bytes(os.urandom(50_000))
        release.write_list(self.shop, release.today() + timedelta(days))
        self.sign(key)

    def sign(self, key):
        subprocess.run(["gpg", "--batch", "--yes", "--quiet", "--local-user", self.keys[key],
                        "--output", self.shop / release.SIGNATURE, "--detach-sign",
                        self.shop / release.LIST], check=True)

    def update(self):
        """Run the tool as SoftwareOS will, without the name of a version."""
        command = ["bwrap", "--unshare-user", "--unshare-pid", "--uid", "0", "--gid", "0",
                   "--clearenv", "--setenv", "PATH", "/usr/bin", "--ro-bind", self.root, "/",
                   "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/run", "--tmpfs", "/tmp",
                   "--tmpfs", "/var", "--dir", "/var/tmp", "--dir", "/var/lib",
                   "--tmpfs", "/home", "--bind", self.disk, self.disk,
                   "--ro-bind", self.rules, self.rules,
                   "/usr/lib/systemd/systemd-sysupdate", "--no-pager",
                   f"--definitions={self.rules}", "update"]
        done = subprocess.run(command, capture_output=True, text=True, timeout=120)
        return done.returncode, done.stderr + done.stdout

    def versions(self):
        return {path.name for path in self.disk.iterdir() if not path.name.startswith(".")}

    def expect(self, label, taken, *words):
        """Require that the release came to the disk completely, or nothing of it."""
        before = self.versions()
        code, text = self.update()
        new = self.versions() - before
        wanted = {f"softwareos_{taken}.{kind}" for kind in ("erofs", "efi")} if taken else set()
        if new != wanted or any(word not in text for word in words) or (taken and code):
            raise RuntimeError(f"{label}: exit {code}, new on the disk: {sorted(new)}\n{text}")
        for path in new:
            kind = path.rsplit(".", 1)[1]
            source, = self.shop.glob(f"*.{kind}")
            if (self.disk / path).read_bytes() != source.read_bytes():
                raise RuntimeError(f"{label}: {path} is not what was offered")
        print(f"Passed {label}: {'installed' if taken else 'refused'}", flush=True)


def small(trial):
    trial.trust("first")
    trial.clean()
    trial.offer()
    trial.expect("a correct release", "2027.01.02")
    trial.clean()
    trial.offer("2027.01.01.1")
    trial.expect("another release of the same day", "2027.01.01.1")

    trial.clean()
    trial.offer(days=-1)
    trial.expect("an expired release", None, "Best before marker")
    trial.clean(has="2027.01.03")
    trial.offer()
    trial.expect("an older release again", None, "No update needed")
    trial.clean()
    trial.offer(architecture="arm64")
    trial.expect("another architecture", None, "No update needed")

    for kind in ("erofs", "efi"):
        trial.clean()
        trial.offer()
        path, = trial.shop.glob(f"*.{kind}")
        data = bytearray(path.read_bytes())
        data[1000] ^= 1
        path.write_bytes(data)
        trial.expect(f"one changed bit in the {kind} file", None, "does not match")
    signed = trial.shop / release.LIST
    for label, change in (("a changed list", lambda text: text.replace("2027.01.02", "2027.01.04")),
                          ("a list that was cut", lambda text: text[:100]),
                          ("an empty list", lambda text: "")):
        trial.clean()
        trial.offer()
        signed.write_text(change(signed.read_text()))
        trial.expect(label, None, "Signature verification failed")
    trial.clean()
    trial.offer()
    signed.write_text("this is no list\n")
    trial.sign("first")
    trial.expect("a signed file that is no list", None, "Corrupt manifest")
    trial.clean()
    trial.offer()
    (trial.shop / release.SIGNATURE).unlink()
    trial.expect("a list without a signature", None, "cannot verify")
    trial.clean()
    trial.offer()
    (trial.shop / release.SIGNATURE).write_bytes(b"no signature")
    trial.expect("a damaged signature", None, "Signature verification failed")
    trial.clean()
    trial.offer(key="stranger")
    trial.expect("the key of a stranger", None, "Signature verification failed")
    trial.trust()
    trial.clean()
    trial.offer()
    trial.expect("an image without a key", None, "No OpenPGP keyrings found")

    # The old key signs an image that has both. After that the new key is enough, and an image
    # without the old key refuses it.
    trial.trust("first")
    trial.clean()
    trial.offer(key="second")
    trial.expect("a new key too early", None, "Signature verification failed")
    trial.trust("first", "second")
    for key in ("first", "second"):
        trial.clean()
        trial.offer(key=key)
        trial.expect(f"the {key} key while both count", "2027.01.02")
    trial.trust("second")
    trial.clean()
    trial.offer(key="first")
    trial.expect("the old key after the change", None, "Signature verification failed")
    trial.clean()
    trial.offer(key="second")
    trial.expect("the new key alone", "2027.01.02")


def complete(trial, iso):
    """The whole way of a real image: make, sign, check, download, compare."""
    trial.trust("first")
    trial.clean(has="2000.01.01")
    trial.shop.rmdir()
    version = release.make(iso, trial.shop)
    release.sign(trial.shop, trial.keys["first"], trial.folder / "keys/first")
    trial.expect("the real image as a release", version)


def main(iso):
    if os.geteuid() == 0:
        raise ValueError("use an ordinary user")
    base = Path("out/r01").resolve()
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="run-", dir=base) as folder:
        trial = Trial(iso, Path(folder))
        if trial.shipped != image.update_keys():
            raise RuntimeError("the image trusts other keys for updates than the profile has")
        print("Passed the keys of the image", flush=True)
        small(trial)
        complete(trial, iso)


if __name__ == "__main__":
    try:
        main(Path(os.environ["ISO"]).resolve())
    except (KeyError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Update test failed: {error}")

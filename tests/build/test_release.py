# SPDX-FileCopyrightText: Copyright © 2027 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Make, sign and check small releases with keys made for the test. updates.py tries them on the
update tool of a real image."""
from datetime import date, timedelta
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "build"))
import audit_live
import image
import release

ROOT_HASH = "ab" * 32


def boot_file(name=image.PUBLIC, version="2026.12.16", root=ROOT_HASH):
    return (f"MZ\0ID=softwareos\nIMAGE_ID={name}\nIMAGE_VERSION={version}\n\0\0"
            f"softwareos.system={root} softwareos.blocks=2 quiet splash\0"
            f"softwareos.system={root} softwareos.blocks=2 nomodeset\0").encode()


class Keys:
    """Two keys in a folder of their own. Only the first one counts."""

    def __init__(self, folder):
        self.home = folder / "gpg"
        self.home.mkdir(mode=0o700)
        self.known = folder / "known"
        self.known.mkdir()
        self.names = [self.new(f"SoftwareOS test {number}") for number in (1, 2)]
        (self.known / "first.pgp").write_bytes(self.gpg("--export", self.names[0]))

    def gpg(self, *args):
        return subprocess.run(["gpg", "--batch", "--quiet", *args], check=True,
                              env={**os.environ, "GNUPGHOME": str(self.home)},
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout

    def new(self, user):
        self.gpg("--passphrase", "", "--quick-generate-key", user, "ed25519", "sign", "1d")
        rows = self.gpg("--with-colons", "--list-keys", user).decode().splitlines()
        return next(row.split(":")[9] for row in rows if row.startswith("fpr"))


class ReleaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.place = tempfile.TemporaryDirectory()
        cls.keys = Keys(Path(cls.place.name))

    @classmethod
    def tearDownClass(cls):
        subprocess.run(["gpgconf", "--homedir", cls.keys.home, "--kill", "all"], check=False)
        cls.place.cleanup()

    def setUp(self):
        self.base = Path(tempfile.mkdtemp(dir=self.place.name))
        self.folder = self.base / "release"
        home = patch.dict(os.environ, {"GNUPGHOME": str(self.keys.home)})
        home.start()
        self.addCleanup(home.stop)

    def make(self, boot=None, bad_hash=False):
        files = {"softwareos/boot.efi": boot or boot_file(), image.SYSTEM_FILE: b"the system"}
        real, commands = subprocess.run, []

        def run(command, **options):
            if command[0] != "veritysetup":
                return real(command, **options)
            commands.append(command)
            if bad_hash:
                raise subprocess.CalledProcessError(1, command)

        with (patch.object(release, "extract",
                           lambda _iso, name, place: place.write_bytes(files[name])),
              patch.object(release.subprocess, "run", run)):
            version = release.make(Path("any.iso"), self.folder)
        self.assertEqual(commands[0][-2:], [ROOT_HASH, "--hash-offset=8192"])
        return version

    def sign(self, key=0):
        return release.sign(self.folder, self.keys.names[key], self.keys.known)

    def refuses(self, words, keys=True):
        with self.assertRaisesRegex(ValueError, words):
            release.check(self.folder, self.keys.known if keys else None)

    def relist(self):
        """A list that is right about changed files, signed again with the right key"""
        names = sorted(p for p in self.folder.iterdir()
                       if p.name not in (release.LIST, release.SIGNATURE))
        (self.folder / release.LIST).write_text(
            "".join(f"{release.digest(path)}  {path.name}\n" for path in names))
        self.keys.gpg("--yes", "--local-user", self.keys.names[0], "--output",
                      self.folder / release.SIGNATURE, "--detach-sign", self.folder / release.LIST)

    def test_a_public_image_becomes_a_signed_release(self):
        self.assertEqual(self.make(), "2026.12.16")
        end = (release.today() + timedelta(90)).isoformat()
        self.assertEqual({path.name for path in self.folder.iterdir()}, {
            f"softwareos_2026.12.16_{'ab' * 16}_x86-64.erofs", "softwareos_2026.12.16_x86-64.efi",
            f"BEST-BEFORE-{end}", "SHA256SUMS"})
        self.refuses("no key of SoftwareOS")
        self.assertEqual(self.sign(), "2026.12.16")
        self.assertEqual(release.check(self.folder, self.keys.known), "2026.12.16")
        # A folder that has a release already stays as it is.
        before = (self.folder / release.SIGNATURE).read_bytes()
        with self.assertRaises(OSError):
            self.make()
        self.assertEqual((self.folder / release.SIGNATURE).read_bytes(), before)
        self.assertEqual([path.name for path in self.base.iterdir()], ["release"])

    def test_only_a_whole_public_image_is_accepted(self):
        for boot, words in ((boot_file(name=image.PRIVATE), "only a public image"),
                            (boot_file(version="16"), "unexpected version"),
                            (b"MZ", "does not say clearly"),
                            (boot_file() + boot_file(version="2026.12.17"), "clearly")):
            with self.subTest(words), self.assertRaisesRegex(ValueError, words):
                self.make(boot)
        with self.assertRaises(subprocess.CalledProcessError):
            self.make(bad_hash=True)
        self.assertEqual(list(self.base.iterdir()), [])

    def test_a_key_that_no_image_knows_leaves_no_signature(self):
        self.make()
        with self.assertRaisesRegex(ValueError, "no key of SoftwareOS"):
            self.sign(key=1)
        self.assertFalse((self.folder / release.SIGNATURE).exists())
        with self.assertRaisesRegex(ValueError, "no public key"):
            release.sign(self.folder, self.keys.names[0], self.base)
        self.assertFalse((self.folder / release.SIGNATURE).exists())
        with self.assertRaises(subprocess.CalledProcessError), \
                patch.object(release.subprocess, "run",
                             side_effect=subprocess.CalledProcessError(2, "gpg")):
            release.sign(self.folder, "0" * 40, self.keys.known)

    def test_changed_files_and_lists_are_refused(self):
        self.make()
        self.sign()
        good = self.base / "good"
        self.folder.rename(good)
        system, boot = (f"softwareos_2026.12.16_{'ab' * 16}_x86-64.erofs",
                        "softwareos_2026.12.16_x86-64.efi")

        def again():
            shutil.rmtree(self.folder, ignore_errors=True)
            shutil.copytree(good, self.folder)

        for name in (system, boot):
            again()
            with (self.folder / name).open("ab") as file:
                file.write(b"x")
            self.refuses("differs from the list")
        again()
        listing = self.folder / release.LIST
        listing.write_text(listing.read_text().replace("a", "b", 1))
        self.refuses("no key of SoftwareOS")
        again()
        (self.folder / release.SIGNATURE).write_bytes(b"")
        self.refuses("no key of SoftwareOS")
        again()
        (self.folder / release.SIGNATURE).unlink()
        self.refuses("no key of SoftwareOS")
        again()
        (self.folder / system).unlink()
        self.refuses("other files")
        again()
        (self.folder / "notes.txt").touch()
        self.refuses("other files")
        for text in ("", "no list\n", listing.read_text() * 2, "0" * 64 + "  ../system\n"):
            again()
            listing.write_text(text)
            self.refuses("no key of SoftwareOS")
            self.refuses("and nothing else", keys=False)

    def test_a_right_signature_does_not_excuse_a_wrong_release(self):
        def change(old, new, words):
            shutil.rmtree(self.folder, ignore_errors=True)
            self.make()
            path, = self.folder.glob(old)
            path.rename(self.folder / new(path.name))
            self.relist()
            self.refuses(words)

        change("*.efi", lambda name: name.replace("16_", "17_"), "different versions")
        change("*.efi", lambda name: name.replace("x86-64", "arm64"), "nothing else")
        change("*.erofs", lambda name: name.replace("abab", "cdcd"), "another system")
        for days in (-1, 0, 91):
            day = (release.today() + timedelta(days)).isoformat()
            change("BEST*", lambda _name: f"BEST-BEFORE-{day}", "allowed are 1 to 90 days")
        shutil.rmtree(self.folder)
        self.make()
        next(self.folder.glob("BEST*")).unlink()
        self.relist()
        self.refuses("nothing else")
        shutil.rmtree(self.folder)
        self.make()
        next(self.folder.glob("BEST*")).write_text("x")
        self.relist()
        self.refuses("not empty")


class ImageKeyTests(unittest.TestCase):
    def test_the_version_can_rise_on_the_same_day(self):
        day = date(2026, 12, 16)
        versions = [image.version(day, again) for again in (0, 1, 10)]
        self.assertEqual(versions, ["2026.12.16", "2026.12.16.1", "2026.12.16.10"])
        for version in versions:
            self.assertRegex(version, f"^{release.VERSION}$")

    def test_only_the_keys_of_the_profile_reach_the_image(self):
        rules = (image.PROFILE / "pacman.conf").read_text()
        self.assertIn(f"\nNoExtract = {image.KEYRING}\n", rules)
        with tempfile.TemporaryDirectory() as place:
            keys = Path(place) / "keys"
            keys.mkdir()
            for files in ({}, {"2.pgp": b"second", "1.pgp": b"first", "README.md": b"no key"}):
                for name, data in files.items():
                    (keys / name).write_bytes(data)
                root = Path(place) / f"root{len(files)}"
                with patch.object(image, "KEYS", keys):
                    image.prepare(root)
                    ring = root / image.KEYRING
                    self.assertEqual(ring.read_bytes() if ring.exists() else b"",
                                     b"firstsecond" if files else b"")
                    self.assertEqual(list(audit_live.update_keys(root)), [])
                    ring.parent.mkdir(parents=True, exist_ok=True)
                    ring.write_bytes(b"first")
                    self.assertEqual(len(list(audit_live.update_keys(root))), 1)
                    (root / "etc/systemd/import-pubring.gpg").touch()
                    self.assertEqual(len(list(audit_live.update_keys(root))), 2)


if __name__ == "__main__":
    unittest.main()

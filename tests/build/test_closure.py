# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Offline checks for the snapshot, signature policy and image inventory."""
import configparser
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "build"))
import image
import inspect_iso
import resolve


class ClosureTests(unittest.TestCase):
    def setUp(self):
        self.pins = tomllib.loads((resolve.ROOT / "locks/snapshot.toml").read_text())

    def test_reviewed_snapshot_matches_profile(self):
        lock = json.loads(resolve.LOCK.read_text())
        self.assertEqual(lock["schema"], 1)
        self.assertEqual(lock["snapshot"], self.pins)
        self.assertEqual(lock["archive"], resolve.snapshot_url(self.pins))
        roots, test_roots = resolve.package_roots()
        self.assertEqual((lock["roots"], lock["test_roots"]), (roots, test_roots))
        self.assertEqual(lock["builder"], resolve.BUILD_TOOLS)
        packages = lock["packages"]
        names = [p["name"] for p in packages]
        self.assertEqual(names, sorted(set(names)))
        live, test, tools = ({p["name"] for p in packages if p[flag]}
                             for flag in ("live", "test", "tool"))
        self.assertLessEqual(set(roots), live)
        self.assertLessEqual(set(test_roots), live | test)
        self.assertLessEqual(set(lock["builder"]), tools)
        self.assertFalse(live & test)
        self.assertEqual(live | test | tools, set(names))
        # No image has a package manager or a tool that makes start files, and only the private
        # one has applications.
        self.assertFalse({"base", "pacman", "mkinitcpio", "archlinux-keyring"} & (live | test))
        self.assertLessEqual({"blender", "wireshark-qt"}, test)
        for package in packages:
            self.assertIn(package["repo"], self.pins)
            self.assertIn(package["arch"], ("any", "x86_64"))
            self.assertTrue(package["licenses"] and package["base"])
            self.assertRegex(package["sha256"], "^[a-f0-9]{64}$")
            self.assertRegex(package["signature_sha256"], "^[a-f0-9]{64}$")
            self.assertRegex(package["signer"], "^[A-F0-9]{40}$")

    def test_mixed_dates_and_partial_snapshots_fail(self):
        self.pins["extra"]["date"] = "2001-01-01"
        with self.assertRaisesRegex(ValueError, "same snapshot date"):
            resolve.snapshot_url(self.pins)
        del self.pins["extra"]
        with self.assertRaises(ValueError):
            resolve.snapshot_url(self.pins)

    def test_image_uses_only_trusted_local_packages_and_database(self):
        config = configparser.ConfigParser(strict=False)  # NoExtract may stand there twice.
        config.read(resolve.PROFILE / "pacman.conf")
        self.assertEqual(config.sections(), ["options", "softwareos"])
        self.assertEqual(config["options"]["SigLevel"], "Required TrustedOnly")
        self.assertNotIn("Include", config["options"])
        self.assertEqual(dict(config["softwareos"]), {"server": "file:///packages"})

    def test_system_has_our_files_masks_and_fixed_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            programs = Path(tmp)
            for name in image.SESSION_PROGRAMS:
                (programs / name).write_bytes(name.encode())
                (programs / name).chmod(0o775)
            root = programs / "system"
            image.prepare(root)
            image.install_session(root, programs, image.live_manifests())
            # The checkout may be group-writable or hold a script without the right to run it.
            (root / "etc/issue").chmod(0o664)
            image.set_modes(root)
            etc = root / "etc"
            for name in ("etc/os-release", "etc/issue", "usr/lib/softwareos/recovery"):
                self.assertEqual((root / name).read_bytes(),
                                 (resolve.PROFILE / "system" / name).read_bytes())
            self.assertEqual((etc / "hostname").read_text().strip(), "softwareos")
            self.assertEqual((etc / "cloud/cloud-init.disabled").read_bytes(), b"")
            self.assertFalse(list(root.rglob("*.license")))
            self.assertLessEqual({"sshd.service", "sshd.socket", "cloud-init.target"},
                                 set(image.MASKED_UNITS))
            for folder, names in (("system", image.MASKED_UNITS),
                                  ("system-generators", image.MASKED_GENERATORS)):
                for name in names:
                    self.assertEqual((etc / "systemd" / folder / name).readlink(), Path("/dev/null"))
            for name in image.HELPERS:
                helper = root / "usr/lib/softwareos" / name
                self.assertEqual(helper.read_bytes(), (image.ROOT / "tools" / name).read_bytes())
                self.assertEqual(helper.stat().st_mode & 0o777, 0o644)
            for name, source in image.PICTURES.items():
                self.assertEqual((root / name).read_bytes(),
                                 (image.ROOT / "assets/branding" / source).read_bytes())
            self.assertIn("live:x:1000:1000:SoftwareOS Live:/home/live:/usr/bin/softwareos-selector",
                          (etc / "passwd").read_text().splitlines())
            self.assertEqual((etc / "shadow").read_text().splitlines(),
                             ["root:!:::::::", "live:!:::::::"])
            self.assertEqual((etc / "group").read_text().splitlines(), ["root:x:0:root", "live:x:1000:"])
            override = etc / "systemd/system/getty@tty1.service.d/selector.conf"
            self.assertIn("--autologin live ", override.read_text())
            self.assertFalse(list(etc.rglob("serial-getty*")))
            for name in image.SESSION_PROGRAMS:
                self.assertEqual((root / "usr/bin" / name).read_bytes(), name.encode())
            for name, mode in (("usr/bin/softwareos-selector", 0o755), ("etc/issue", 0o644),
                               ("usr/lib/softwareos/recovery", 0o755), ("etc", 0o755),
                               ("etc/shadow", 0o400), ("etc/gshadow", 0o400)):
                self.assertEqual((root / name).stat().st_mode & 0o7777, mode, name)
            catalog = root / "usr/share/softwareos/catalog"
            self.assertEqual(sorted(p.name for p in catalog.iterdir()), [p.name for p in image.live_manifests()])

    def test_the_logo_fits_into_the_free_letters_of_the_console(self):
        # crates/selector/src/logo.rs has 102 places for 28 by 4 letters of each size.
        for across, height in ((1, 16), (2, 32)):
            name = f"usr/share/softwareos/console/softwareos-{8 * across}x{height}.pbm"
            data = (image.ROOT / "assets/branding" / image.PICTURES[name]).read_bytes()
            line = 28 * across
            self.assertRegex(data, rb"\AP4\s%d %d\s" % (8 * line, 4 * height))
            pixels = data[-4 * height * line:]
            used = sum(any(pixels[(row * height + y) * line + column * across + byte]
                           for y in range(height) for byte in range(across))
                       for row in range(4) for column in range(28))
            self.assertIn(used, range(40, 103), name)

    def test_first_start_entry_is_quiet_and_no_entry_shows_messages(self):
        menu = (resolve.PROFILE / "grub/grub.cfg").read_text()
        self.assertIn("\nset default=0\nset timeout=3\nset timeout_style=hidden\n", menu)
        entries = re.findall(r'^menuentry "(.*?)" \{\n    (.*?)\n\}$', menu, re.M)
        self.assertEqual(entries, [
            ("SoftwareOS", "start quiet splash"),
            ("SoftwareOS (safe graphics)", "start quiet splash nomodeset"),
            ("Firmware settings", "fwsetup"), ("Restart", "reboot"), ("Shut down", "halt")])
        self.assertEqual(len(entries), menu.count("menuentry"))
        # A stopped kernel shows its own message, not a code for another system's website.
        self.assertRegex(menu, r"(?m)^ +linux .* drm\.panic_screen=user ")
        kernel, = re.findall(r"^ +linux (.*)$", menu, re.M)
        self.assertTrue(kernel.endswith(' "$@"'), "the options of an entry must reach the kernel")
        # Ventoy looks for this line in the menu and does not follow variables.
        initrd, = re.findall(r"^ +initrd (.*)$", menu, re.M)
        self.assertEqual(initrd, f"/{image.START_FILE}")

    def test_loader_keeps_the_logo_and_the_menu(self):
        # configfile would clear the PC maker's logo and let a second Esc leave the menu.
        settings = (resolve.PROFILE / "grub/loader.cfg").read_text()
        self.assertIn('\n    source "($root)/boot/grub/grub.cfg"\n', settings)
        self.assertNotRegex(settings, r"(?m)^\s*configfile")
        self.assertIn(f"--file /{image.SYSTEM_FILE} ", settings)

    def test_start_file_reads_what_the_builder_writes(self):
        hook = (resolve.PROFILE / "start/hooks/softwareos-iso").read_text()
        self.assertIn(f"/medium/{image.SYSTEM_FILE} ", hook)
        menu = (resolve.PROFILE / "grub/grub.cfg").read_text()
        for option in re.findall(r"getarg (\S+)\)", hook):
            self.assertTrue(option.startswith("softwareos."), option)
        self.assertIn(' softwareos.medium="$medium" ', menu)
        worker = (image.ROOT / "build/worker.sh").read_text()
        for name in (image.SYSTEM_FILE, image.START_FILE, inspect_iso.BOOT_FILE, inspect_iso.HASH):
            self.assertRegex(worker, rf'[" =]\$medium/{re.escape(name)}\b')
        # Both name the system on a disk by its hash and by the number of its blocks.
        for option in ("system", "blocks"):
            self.assertIn(f"getarg softwareos.{option})", hook)
            self.assertIn(f"softwareos.{option}=$", worker)
        self.assertIn(f'"$system/{image.PACKAGE_LIST}"', worker)

    def test_private_test_data_is_separate_and_checksummed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output = image.install_test_inputs(root, {"sample.data": b"reviewed"})
            path = root / "usr/share/softwareos/fixtures/sample.data"
            self.assertEqual(path.read_bytes(), b"reviewed")
            self.assertEqual(path.stat().st_mode & 0o777, 0o644)
            self.assertEqual(output, f"{resolve.digest(path)}  sample.data\n")

    def test_private_test_data_rejects_paths_and_empty_files(self):
        for files in ({}, {"a": b""}, {"../x": b"1"}, {"/x": b"1"}, {"x\ny": b"2"}):
            with self.subTest(files=files), tempfile.TemporaryDirectory() as tmp:
                with self.assertRaises(ValueError):
                    image.install_test_inputs(Path(tmp), files)

    def test_install_alternate_menu(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp)
            (profile / "etc").mkdir()
            manifest = next((image.ROOT / "SoftwareOS/catalog").glob("*.toml"))
            (profile / "applications.toml").write_text(f'applications = ["{manifest.stem}"]')
            (profile / "packages.x86_64").write_text("linux\n")
            packages = tomllib.loads(manifest.read_text())["packages"]
            self.assertEqual(resolve.package_roots(profile), (["linux"], sorted(set(packages) - {"linux"})))
            for name in image.SESSION_PROGRAMS:
                (profile / name).touch()
            with patch.object(image, "PROFILE", profile):
                image.install_session(profile, profile, image.live_manifests())
                self.assertEqual(image.live_manifests(private=False), [])
            catalog = profile / "usr/share/softwareos/catalog"
            self.assertEqual([p.name for p in catalog.iterdir()], [manifest.name])
            self.assertEqual((catalog / manifest.name).read_bytes(), manifest.read_bytes())

    @patch("resolve.subprocess.run")
    def test_modified_package_fails_even_when_downloads_are_enabled(self, run):
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp) / "fixture.pkg.tar.zst"
            package.write_bytes(b"reviewed")
            expected = resolve.digest(package)
            resolve.obtain(package, expected, "unused", False)
            package.write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                resolve.obtain(package, expected, "unused", True)
            package.unlink()
            with self.assertRaisesRegex(ValueError, "missing"):
                resolve.obtain(package, expected, "unused", False)
        run.assert_not_called()

    @patch("resolve.subprocess.run")
    def test_signature_must_be_valid_and_not_revoked(self, run):
        status = b"[GNUPG:] VALIDSIG SIGNER 2026-01-01 1 0 4 0 22 8 00 PRIMARY\n"
        run.return_value = subprocess.CompletedProcess([], 0, status)
        args = (Path("test.pkg.tar.zst"), b"signature")
        self.assertEqual(resolve.verify_signature("ring", set(), *args), "SIGNER")
        for revoked in ("PRIMARY", "SIGNER"):
            with self.assertRaisesRegex(ValueError, "revoked"):
                resolve.verify_signature("ring", {revoked}, *args)
        for code, output in ((1, status), (0, b""), (0, status * 2)):
            run.return_value = subprocess.CompletedProcess([], code, output)
            with self.assertRaisesRegex(ValueError, "untrusted"):
                resolve.verify_signature("ring", set(), *args)

    def test_inventory_must_match_exact_live_versions(self):
        packages = [{"name": "blender", "version": "3", "live": False, "test": True},
                    {"name": "linux", "version": "1", "live": True, "test": False},
                    {"name": "pacman", "version": "2", "live": False, "test": False}]
        public, private = (image.contents(packages, private) for private in (False, True))
        self.assertEqual(image.inventory(b"linux 1\n", public), b"linux 1\n")
        self.assertEqual(image.inventory(b"blender 3\nlinux 1\n", private), b"blender 3\nlinux 1\n")
        for listing in (b"", b"linux 2\n", b"linux 1\npacman 2\n", b"linux 1\nlinux 1\n",
                        b"blender 3\nlinux 1\n"):
            with self.assertRaisesRegex(ValueError, "inventory"):
                image.inventory(listing, public)
        with self.assertRaisesRegex(ValueError, "inventory"):
            image.inventory(b"linux 1\n", private)

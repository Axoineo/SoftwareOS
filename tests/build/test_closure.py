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
import resolve


class ClosureTests(unittest.TestCase):
    def setUp(self):
        self.pins = tomllib.loads((resolve.ROOT / "locks/snapshot.toml").read_text())

    def test_reviewed_snapshot_matches_profile(self):
        lock = json.loads(resolve.LOCK.read_text())
        self.assertEqual(lock["schema"], 1)
        self.assertEqual(lock["snapshot"], self.pins)
        self.assertEqual(lock["archive"], resolve.snapshot_url(self.pins))
        roots = resolve.package_roots()
        self.assertEqual(lock["roots"], roots)
        self.assertEqual(lock["builder"], resolve.BUILD_TOOLS)
        packages = lock["packages"]
        names = [p["name"] for p in packages]
        self.assertEqual(names, sorted(set(names)))
        self.assertTrue(set(roots) <= {p["name"] for p in packages if p["live"]})
        self.assertTrue(set(lock["builder"]) <= set(names))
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

    def test_profile_is_our_own_and_the_checkout_stays_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            worker = Path(tmp)
            stock = worker / "usr/share/archiso/configs/baseline/airootfs/etc/motd"
            stock.parent.mkdir(parents=True)
            stock.write_text("Arch Linux")
            image.overlay(worker)
            live = worker / "profile"
            etc = live / "airootfs/etc"
            staged = (live / "packages.x86_64").read_text().splitlines()
            self.assertEqual(staged, resolve.package_roots())
            self.assertFalse((etc / "motd").exists())
            for name in ("profiledef.sh", "pacman.conf", "grub/grub.cfg", "airootfs/etc/os-release"):
                self.assertEqual((live / name).read_bytes(), (resolve.PROFILE / name).read_bytes())
            self.assertEqual((etc / "hostname").read_text().strip(), "softwareos")
            for mark in ("etc/cloud/cloud-init.disabled", "etc/.updated", "var/.updated"):
                self.assertEqual((live / "airootfs" / mark).read_bytes(), b"")
            self.assertFalse(list(etc.rglob("*.license")))
            self.assertLessEqual({"sshd.service", "sshd.socket", "cloud-init.target"},
                                 set(image.MASKED_UNITS))
            for folder, names in (("system", image.MASKED_UNITS),
                                  ("system-generators", image.MASKED_GENERATORS)):
                for name in names:
                    self.assertEqual((etc / "systemd" / folder / name).readlink(), Path("/dev/null"))
            for name in image.SESSION_PROGRAMS:
                (worker / name).write_bytes(name.encode())
            image.install_session(live, worker)
            for name in ("hardware.py", "hardware_summary.py", "hardware_console.py"):
                helper = live / "airootfs/usr/lib/softwareos" / name
                self.assertEqual(helper.read_bytes(), (image.ROOT / "tools" / name).read_bytes())
                self.assertEqual(helper.stat().st_mode & 0o777, 0o644)
            self.assertIn("live:x:1000:1000:SoftwareOS Live:/home/live:/usr/bin/softwareos-selector",
                          (etc / "passwd").read_text().splitlines())
            self.assertEqual((etc / "shadow").read_text().splitlines(),
                             ["root:!:::::::", "live:!:::::::"])
            self.assertEqual((etc / "group").read_text().splitlines(), ["root:x:0:root", "live:x:1000:"])
            override = etc / "systemd/system/getty@tty1.service.d/selector.conf"
            self.assertIn("--autologin live ", override.read_text())
            self.assertFalse(list(etc.rglob("serial-getty*")))
            for name in ("softwareos-selector", "softwareos-graphics", "softwareos-session",
                         "softwareos-window"):
                self.assertEqual((live / "airootfs/usr/bin" / name).read_bytes(), name.encode())
                self.assertIn(f'file_permissions["/usr/bin/{name}"]="0:0:755"',
                              (live / "profiledef.sh").read_text())
            catalog = live / "airootfs/usr/share/softwareos/catalog"
            self.assertEqual(sorted(p.name for p in catalog.iterdir()), [p.name for p in image.live_manifests()])

    def test_first_start_entry_is_quiet_and_leaves_the_memory_free(self):
        menu = (resolve.PROFILE / "grub/grub.cfg").read_text()
        self.assertIn("\nset default=0\nset timeout=3\nset timeout_style=hidden\n", menu)
        entries = re.findall(r'^menuentry "(.*?)" \{\n    (.*?)\n\}$', menu, re.M)
        without = "start plymouth.enable=0 disablehooks=plymouth"
        self.assertEqual(entries[:3], [("SoftwareOS", "start quiet splash copytoram=n"),
                                       ("SoftwareOS with messages", f"{without} copytoram=n"),
                                       ("SoftwareOS in memory", f"{without} copytoram=y")])
        # A stopped kernel shows its own message, not a code for another system's website.
        self.assertRegex(menu, r"(?m)^ +linux .* drm\.panic_screen=user ")
        self.assertEqual(len(entries), menu.count("menuentry"))
        kernel, = re.findall(r"^ +linux (.*)$", menu, re.M)
        self.assertTrue(kernel.endswith(' "$@"'), "the options of an entry must reach the kernel")
        # Ventoy looks for this line in the menu and does not follow variables.
        initrd, = re.findall(r"^ +initrd (.*)$", menu, re.M)
        self.assertNotIn("$", initrd)

    def test_image_names_come_from_the_profile(self):
        definition = (resolve.PROFILE / "profiledef.sh").read_text()
        self.assertEqual(image.medium(), "sos")
        script = 'printf "%s\\n" "$iso_name" "$iso_label" "$iso_version" "${bootmodes[@]}"'
        # mkarchiso declares the table of permissions before it reads the profile.
        result = subprocess.run(
            ["bash", "-euc", "declare -A file_permissions\n" + definition + script],
            check=True, text=True, capture_output=True,
            env={"PATH": "/usr/bin", "SOURCE_DATE_EPOCH": "1797379200", "TZ": "UTC"})
        self.assertEqual(result.stdout.split(), ["softwareos", "SOS_20261216", "2026.12.16", "uefi.grub"])

    def test_private_test_data_is_separate_and_checksummed(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp)
            output = image.install_test_inputs(profile, {"sample.data": b"reviewed"})
            path = profile / "airootfs/usr/share/softwareos/fixtures/sample.data"
            self.assertEqual(path.read_bytes(), b"reviewed")
            self.assertEqual(path.stat().st_mode & 0o777, 0o644)
            self.assertEqual(output, f"{resolve.digest(path)}  sample.data\n")
            self.assertIn('iso_name="softwareos-hardware-test"', (profile / "profiledef.sh").read_text())

    def test_private_test_data_rejects_paths_and_empty_files(self):
        for files in ({}, {"a": b""}, {"../x": b"1"}, {"/x": b"1"}, {"x\ny": b"2"}):
            with self.subTest(files=files), tempfile.TemporaryDirectory() as tmp:
                with self.assertRaises(ValueError):
                    image.install_test_inputs(Path(tmp), files)

    def test_install_alternate_menu(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp)
            (profile / "airootfs/etc").mkdir(parents=True)
            manifest = next((image.ROOT / "SoftwareOS/catalog").glob("*.toml"))
            (profile / "applications.toml").write_text(f'applications = ["{manifest.stem}"]')
            (profile / "packages.x86_64").write_text("base\n")
            packages = tomllib.loads(manifest.read_text())["packages"]
            self.assertEqual(resolve.package_roots(profile), ["base"] + sorted(set(packages) - {"base"}))
            for name in image.SESSION_PROGRAMS:
                (profile / name).touch()
            with patch.object(image, "PROFILE", profile):
                image.install_session(profile, profile)
            catalog = profile / "airootfs/usr/share/softwareos/catalog"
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

    @patch("image.subprocess.check_output")
    def test_iso_inventory_must_match_exact_live_versions(self, read):
        packages = [{"name": "linux", "version": "1", "live": True},
                    {"name": "archiso", "version": "2", "live": False}]
        iso = Path("image.iso")
        read.return_value = b"linux 1\n"
        self.assertEqual(image.inventory(iso, packages), read.return_value)
        for listing in (b"", b"linux 2\n", b"linux 1\narchiso 2\n", b"linux 1\nlinux 1\n"):
            read.return_value = listing
            with self.assertRaisesRegex(ValueError, "inventory"):
                image.inventory(iso, packages)

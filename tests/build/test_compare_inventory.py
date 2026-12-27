# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tests for the offline inventory comparison. Synthetic files only: no mounts, guest or build."""

import ast
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import random
import re
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import compare_inventory as tool

TOOL = ROOT / "tools/compare_inventory.py"
HANDOFF = ROOT / "docs/handoffs/I02-inventory.md"
PRINTABLE = re.compile(r"[\x20-\x7e]*")
PAYLOAD = "\x1b]0;owned\x07\x1b[2J\x9b31m\r\b‮﻿\U0001f600\x7f"
LIVE = {"acl": "2.4.0-1", "bash": "5.3.9-1", "glibc": "2.43+r5-1", "linux": "7.3.8.arch1-1",
        "mesa": "1:26.0.1-2", "zstd": "1.5.7-3"}
BUILD_ONLY = {"base-devel": "1-2", "rust": "1:1.92.0-1"}


def lock_document(live=LIVE, build_only=BUILD_ONLY):
    packages = [{"name": name, "version": version, "filename": f"{name}-{version}.pkg.tar.zst",
                 "sha256": "0" * 64, "signature_sha256": "1" * 64, "live": True}
                for name, version in live.items()]
    packages += [{"name": name, "version": version, "filename": f"{name}-{version}.pkg.tar.zst",
                  "sha256": "2" * 64, "signature_sha256": "3" * 64, "live": False}
                 for name, version in build_only.items()]
    return {"snapshot": {"core": {"date": "2026-12-16"}}, "packages": packages}


def listing(entries, order=None):
    """The B02 format: what build/image.py checks and saves as pkglist.x86_64.txt."""
    names = order or sorted(entries)
    return "".join(f"{name} {entries[name]}\n" for name in names)


def desc(name, version, **extra):
    fields = {"NAME": [name], "VERSION": [version], "BASE": [name],
              "DESC": ["A synthetic package"], "URL": ["https://example.org/"],
              "ARCH": ["x86_64"], "BUILDDATE": ["1765000000"], "INSTALLDATE": ["1766000000"],
              "PACKAGER": ["Example Packager <packager@example.org>"], "SIZE": ["345678"],
              "REASON": ["1"], "LICENSE": ["LGPL-2.1-or-later"], "VALIDATION": ["pgp"],
              "DEPENDS": ["glibc", "attr"]}
    fields.update(extra)
    return "".join(f"%{key}%\n" + "".join(f"{value}\n" for value in values) + "\n"
                   for key, values in fields.items())


class Case(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="inventory-"))
        self.addCleanup(subprocess.run, ["rm", "-rf", "--", str(self.folder)], check=True)

    def write(self, name, content):
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, str):
            content = content.encode()
        path.write_bytes(content)
        return path

    def lock(self, document=None, name="arch-x86_64.json"):
        return self.write(name, json.dumps(lock_document() if document is None else document,
                                           indent=2))

    def pkglist(self, entries=LIVE, name="pkglist.x86_64.txt", order=None):
        return self.write(name, listing(entries, order))

    def database(self, entries=LIVE, root="database"):
        """A pacman database as the builder saves it in database.tar.zst."""
        local = self.folder / root / "local"
        local.mkdir(parents=True)
        (local / "ALPM_DB_VERSION").write_text("9\n")
        for name, version in entries.items():
            entry = local / f"{name}-{version}"
            entry.mkdir()
            (entry / "desc").write_text(desc(name, version))
            (entry / "files").write_text("%FILES%\nusr/\n\n")
            (entry / "mtree").write_bytes(b"\x1f\x8b")
        return self.folder / root

    def compare(self, inventories, lock=None, **links):
        inventories = {label: str(path) for label, path in inventories.items()}
        return tool.compare(inventories, str(lock) if lock else None,
                            **{key: str(value) for key, value in links.items()})

    def codes(self, result):
        return [code for code, _ in tool.reasons(result)]

    def rows(self, result, label):
        item, = [item for item in result["inventories"] if item["label"] == label]
        return item["differences"]

    def assertSafe(self, result):
        for line in tool.render(result):
            self.assertRegex(line, PRINTABLE)
        text = "\n".join(tool.render(result)) + json.dumps(tool.as_json(result))
        for fragment in ("\x1b", "owned", "‮", "\x9b", "\x7f", "\\u"):
            self.assertNotIn(fragment, text)


class Match(Case):
    def test_saved_live_list_matches_lock(self):
        result = self.compare({"live": self.pkglist()}, self.lock())
        self.assertEqual(result["verdict"], "MATCH")
        self.assertEqual(result["lock"], {"live": 6, "test": 0, "build_only": 2})
        self.assertEqual(self.codes(result), [])
        self.assertEqual(tool.EXIT[result["verdict"]], 0)

    def test_each_image_is_compared_with_its_own_packages(self):
        document = lock_document()
        document["packages"] += [
            {"name": name, "version": "1-1", "live": False, "test": True} for name in ("draw", "qt")]
        lock, both = self.lock(document), {**LIVE, "draw": "1-1", "qt": "1-1"}
        for entries, wrong in ((LIVE, []), (both, []),
                               ({**LIVE, "draw": "1-1"}, [("missing", "qt", None, "1-1")]),
                               ({**LIVE, "rust": "1:1.92.0-1"},
                                [("build-only-package", "rust", "1:1.92.0-1", None)])):
            result = self.compare({"live": self.pkglist(entries)}, lock)
            self.assertEqual(self.rows(result, "live"), wrong)
            self.assertEqual(result["lock"], {"live": 6, "test": 2, "build_only": 2})

    def test_installed_database_matches_lock(self):
        result = self.compare({"installed": self.database()}, self.lock())
        self.assertEqual(result["verdict"], "MATCH")
        self.assertEqual(result["inventories"][0]["format"], "pacman-db")

    def test_live_and_installed_match_lock_and_each_other(self):
        result = self.compare({"live": self.pkglist(), "installed": self.database()},
                              self.lock())
        self.assertEqual(result["verdict"], "MATCH")
        self.assertEqual(result["pairs"], [{"labels": ["live", "installed"],
                                            "differences": []}])

    def test_local_folder_itself_is_accepted(self):
        root = self.database()
        self.assertEqual(self.compare({"db": root / "local"}, self.lock())["verdict"], "MATCH")

    def test_list_order_never_matters(self):
        order = sorted(LIVE)
        random.Random(7).shuffle(order)
        result = self.compare({"live": self.pkglist(order=order), "sorted":
                               self.pkglist(name="sorted.txt")}, self.lock())
        self.assertEqual(result["verdict"], "MATCH")
        self.assertEqual(self.codes(result), ["order-differs"])
        self.assertIn("note order-differs live:", "\n".join(tool.render(result)))

    def test_two_inventories_without_lock(self):
        result = self.compare({"live": self.pkglist(), "installed": self.database()})
        self.assertEqual(result["verdict"], "MATCH")
        self.assertEqual(result["reference"], "live")
        self.assertEqual(self.codes(result), ["lock-not-given"])

    def test_final_newline_is_optional(self):
        path = self.write("live.txt", listing(LIVE).rstrip("\n"))
        self.assertEqual(self.compare({"live": path}, self.lock())["verdict"], "MATCH")

    def test_database_reads_ignore_other_package_files(self):
        root = self.database()
        (root / "local/acl-2.4.0-1/install").write_text("post_install() { :; }\n")
        (root / "sync").mkdir()
        self.assertEqual(self.compare({"db": root}, self.lock())["verdict"], "MATCH")


class Differences(Case):
    def test_missing_package(self):
        entries = dict(LIVE)
        del entries["mesa"]
        result = self.compare({"live": self.pkglist(entries)}, self.lock())
        self.assertEqual(result["verdict"], "DIFFERENT")
        self.assertEqual(self.rows(result, "live"), [("missing", "mesa", None, "1:26.0.1-2")])
        self.assertIn("    missing mesa 1:26.0.1-2", tool.render(result))

    def test_extra_package(self):
        result = self.compare({"live": self.pkglist({**LIVE, "nano": "8.7-1"})}, self.lock())
        self.assertEqual(self.rows(result, "live"), [("extra", "nano", "8.7-1", None)])
        self.assertEqual(tool.EXIT[result["verdict"]], 1)

    def test_build_only_package_is_named_as_such(self):
        result = self.compare({"db": self.database({**LIVE, "rust": "1:1.92.0-1"})},
                              self.lock())
        self.assertEqual(self.rows(result, "db"),
                         [("build-only-package", "rust", "1:1.92.0-1", None)])

    def test_version_drift(self):
        for drifted in ("26.0.1-2", "1:26.0.1-3", "1:26.0.2-2", "1:26.0.1-2.1"):
            with self.subTest(drifted=drifted):
                result = self.compare({"live": self.pkglist({**LIVE, "mesa": drifted})},
                                      self.lock())
                self.assertEqual(self.rows(result, "live"),
                                 [("version-drift", "mesa", drifted, "1:26.0.1-2")])
                self.assertIn(f"    version-drift mesa {drifted}, reference 1:26.0.1-2",
                              tool.render(result))

    def test_installed_differs_from_live_and_lock(self):
        installed = dict(LIVE, bash="5.3.9-2")
        del installed["zstd"]
        result = self.compare({"live": self.pkglist(), "installed": self.database(installed)},
                              self.lock())
        self.assertEqual(result["verdict"], "DIFFERENT")
        self.assertEqual(self.rows(result, "live"), [])
        expected = [("missing", "zstd", None, "1.5.7-3"),
                    ("version-drift", "bash", "5.3.9-2", "5.3.9-1")]
        self.assertEqual(self.rows(result, "installed"), expected)
        self.assertEqual(result["pairs"][0]["differences"], expected)
        text = tool.render(result)
        self.assertIn("installed against lock: 2 differences", text)
        self.assertIn("installed against live: 2 differences", text)

    def test_differences_without_lock_use_the_first_inventory(self):
        result = self.compare({"live": self.pkglist(),
                               "installed": self.database({**LIVE, "nano": "8.7-1"})})
        self.assertEqual(result["verdict"], "DIFFERENT")
        self.assertEqual(self.rows(result, "installed"), [("extra", "nano", "8.7-1", None)])
        self.assertEqual(result["pairs"], [])

    def test_long_lists_are_shortened(self):
        many = {f"lib{index:03d}": "1.0-1" for index in range(tool.SHOWN + 10)}
        result = self.compare({"live": self.pkglist()}, self.lock(lock_document({**LIVE,
                                                                                 **many})))
        text = tool.render(result)
        self.assertEqual(sum(line.startswith("    missing lib") for line in text), tool.SHOWN)
        self.assertIn("    missing and 10 more", text)
        self.assertEqual(len(tool.as_json(result)["inventories"][0]["differences"]),
                         tool.SHOWN + 10)


class MalformedList(Case):
    def check(self, text, code, where="live line 2"):
        result = self.compare({"live": self.write("live.txt", text)}, self.lock())
        self.assertEqual(result["verdict"], "INVALID", repr(text))
        self.assertIn((code, where), tool.reasons(result), repr(text))
        return result

    def test_malformed_lines(self):
        for line in ("bash", "bash 5.3.9-1 extra", "bash  5.3.9-1", "bash\t5.3.9-1",
                     "bash 5.3.9-1 ", " bash 5.3.9-1", "bash 5.3.9-1\r", "",
                     "Bash 5.3.9-1", "-bash 5.3.9-1", ".bash 5.3.9-1", "bash 5.3.9",
                     "bash 5.3-9-1", "bash -1", "bash 5.3.9-x", "bash :5.3.9-1",
                     "ba/sh 5.3.9-1", "bash 5.3.9-1-"):
            with self.subTest(line=line):
                self.check(f"acl 2.4.0-1\n{line}\nglibc 2.43+r5-1\n", "malformed-entry")

    def test_byte_order_mark(self):
        self.check("﻿" + listing(LIVE), "malformed-entry", "live line 1")

    def test_duplicate_entry(self):
        self.check(listing(LIVE) + "bash 5.3.9-1\n", "duplicate-entry", "live bash")

    def test_duplicate_name(self):
        self.check(listing(LIVE) + "bash 5.3.9-2\n", "duplicate-name", "live bash")

    def test_empty_list(self):
        self.check("", "empty-inventory", "live")
        self.check("\n", "malformed-entry", "live line 1")

    def test_malformed_lines_are_numbered(self):
        result = self.check("acl 2.4.0-1\n\n\nbash\n", "malformed-entry", "live line 4")
        self.assertIn(("malformed-entry", "live line 2"), tool.reasons(result))

    def test_not_utf8(self):
        result = self.compare({"live": self.write("live.txt", b"acl 2.4.0-1\n\xff\xfe\n")},
                              self.lock())
        self.assertEqual(result["verdict"], "UNREADABLE")
        self.assertEqual(self.codes(result), ["not-utf8"])
        self.assertEqual(tool.EXIT["UNREADABLE"], 3)

    def test_too_many_entries(self):
        with mock.patch.object(tool, "ENTRY_LIMIT", 3):
            result = self.compare({"live": self.pkglist()}, self.lock())
        self.assertEqual(tool.reasons(result), [("too-many-entries", "live")])

    def test_too_large(self):
        path = self.write("live.txt", "")
        os.truncate(path, tool.FILE_LIMIT + 1)
        lock = self.lock()
        with recorded() as calls:
            result = self.compare({"live": path}, lock)
        self.assertEqual(tool.reasons(result), [("too-large", "live")])
        self.assertEqual([kind for kind, _ in calls], ["open", "open", "read", "read"])


class MalformedDatabase(Case):
    def check(self, root, code, where):
        result = self.compare({"db": root}, self.lock())
        self.assertIn(result["verdict"], ("INVALID", "UNREADABLE"))
        self.assertIn((code, where), tool.reasons(result))
        return result

    def test_missing_desc(self):
        root = self.database()
        os.remove(root / "local/bash-5.3.9-1/desc")
        result = self.check(root, "malformed-entry", "db bash-5.3.9-1")
        self.assertIn(("missing", "bash", None, "5.3.9-1"), self.rows(result, "db"))

    def test_desc_disagrees_with_folder(self):
        root = self.database()
        (root / "local/bash-5.3.9-1/desc").write_text(desc("bash", "5.3.9-2"))
        self.check(root, "entry-name-mismatch", "db bash-5.3.9-1")

    def test_malformed_desc(self):
        for text in (desc("bash", "5.3.9-1", VERSION=[]),
                     desc("bash", "5.3.9-1", NAME=["bash", "sh"]),
                     "%NAME%\nbash\n\n%NAME%\nbash\n\n%VERSION%\n5.3.9-1\n",
                     "NAME\nbash\n\n%VERSION%\n5.3.9-1\n",
                     "%NAME%\nbash\n%VERSION%\n5.3.9-1\n",
                     "", "\n\n", "%name%\nbash\n\n%VERSION%\n5.3.9-1\n",
                     desc("bash", "5.3.9-1", xdata=["pkgtype=pkg"])):
            with self.subTest(text=text):
                root = self.database(root=f"db-{len(os.listdir(self.folder))}")
                (root / "local/bash-5.3.9-1/desc").write_text(text)
                self.check(root, "malformed-entry", "db bash-5.3.9-1")

    def test_desc_not_utf8_or_too_large(self):
        root = self.database()
        (root / "local/bash-5.3.9-1/desc").write_bytes(desc("bash", "5.3.9-1").encode()
                                                       .replace(b"synthetic", b"synth\xe9tic"))
        os.truncate(root / "local/acl-2.4.0-1/desc", tool.DESC_LIMIT + 1)
        with recorded() as calls:
            result = self.check(root, "malformed-entry", "db bash-5.3.9-1")
        self.assertIn(("malformed-entry", "db acl-2.4.0-1"), tool.reasons(result))
        self.assertNotIn(("read", "acl"), calls)

    def test_invalid_name_in_desc(self):
        root = self.database()
        entry = root / "local/bash-5.3.9-1"
        entry.rename(root / "local/Bash-5.3.9-1")
        (root / "local/Bash-5.3.9-1/desc").write_text(desc("Bash", "5.3.9-1"))
        self.check(root, "malformed-entry", "db Bash-5.3.9-1")

    def test_two_versions_of_one_package(self):
        root = self.database()
        entry = root / "local/bash-5.3.9-2"
        entry.mkdir()
        (entry / "desc").write_text(desc("bash", "5.3.9-2"))
        self.check(root, "duplicate-name", "db bash")

    def test_symbolic_links_are_never_followed(self):
        root = self.database()
        outside = self.folder / "outside"
        outside.mkdir()
        (outside / "desc").write_text(desc("nano", "8.7-1"))
        os.symlink(outside, root / "local/nano-8.7-1")
        desc_path = root / "local/bash-5.3.9-1/desc"
        os.remove(desc_path)
        os.symlink(outside / "desc", desc_path)
        result = self.check(root, "unsafe-entry", "db nano-8.7-1")
        self.assertIn(("unsafe-entry", "db bash-5.3.9-1"), tool.reasons(result))
        self.assertNotIn("nano", [row[1] for row in self.rows(result, "db")])

    def test_special_files_are_never_opened(self):
        root = self.database()
        os.mkfifo(root / "local/fifo-1.0-1")
        desc_path = root / "local/bash-5.3.9-1/desc"
        os.remove(desc_path)
        os.mkfifo(desc_path)
        (root / "local/stray").write_text("x")
        with deadline(), recorded() as calls:
            result = self.check(root, "unsafe-entry", "db fifo-1.0-1")
        self.assertIn(("unsafe-entry", "db bash-5.3.9-1"), tool.reasons(result))
        self.assertNotIn(("open", "fifo-1.0-1"), calls)
        self.assertIn(("open", "acl-2.4.0-1"), calls)
        self.assertEqual([path for kind, path in calls if kind == "open" and path == "desc"],
                         ["desc"] * (len(LIVE) - 1))
        self.assertIn(("unsafe-entry", "db stray"), tool.reasons(result))

    def test_unprintable_folder_names_are_not_shown(self):
        root = self.database()
        (root / f"local/x{PAYLOAD.replace(chr(0), '')}-1").mkdir()
        result = self.check(root, "malformed-entry", "db")
        self.assertSafe(result)

    def test_not_a_database(self):
        empty = self.folder / "empty"
        empty.mkdir()
        self.check(empty, "not-a-database", "db")
        only_version = self.folder / "pacman/local"
        only_version.mkdir(parents=True)
        (only_version / "ALPM_DB_VERSION").write_text("9\n")
        self.check(only_version.parent, "not-a-database", "db")
        linked = self.folder / "linked"
        linked.mkdir()
        os.symlink(self.database() / "local", linked / "local")
        self.check(linked, "not-a-database", "db")
        file_local = self.folder / "file-local"
        file_local.mkdir()
        (file_local / "local").write_text("")
        self.check(file_local, "not-a-database", "db")

    def test_too_many_entries(self):
        with mock.patch.object(tool, "ENTRY_LIMIT", 3):
            self.check(self.database(), "too-many-entries", "db")


class LockFile(Case):
    def test_unreadable_lock(self):
        for content, code in ((b"{", "invalid-json"), (b"[]", "invalid-json"),
                              (b'{"packages": [], "packages": []}', "invalid-json"),
                              (b'{"packages": NaN}', "invalid-json"),
                              (b"\xff", "not-utf8")):
            with self.subTest(content=content):
                result = self.compare({"live": self.pkglist()}, self.write("lock.json", content))
                self.assertEqual(result["verdict"], "UNREADABLE")
                self.assertEqual(tool.reasons(result), [(code, "lock")])
                self.assertEqual(result["inventories"][0]["differences"], [])
        result = self.compare({"live": self.pkglist()}, self.folder / "absent.json")
        self.assertEqual(tool.reasons(result), [("path-missing", "lock")])

    def test_malformed_entries(self):
        good = lock_document()["packages"]
        for bad, where in (({"name": "nano", "version": "8.7-1"}, "package 9"),
                           ({"name": "nano", "version": "8.7-1", "live": "true"}, "package 9"),
                           ({"name": "Nano", "version": "8.7-1", "live": True}, "package 9"),
                           ({"name": "nano", "version": "8.7", "live": True}, "package 9"),
                           ({"name": 1, "version": "8.7-1", "live": True}, "package 9"),
                           ("nano 8.7-1", "package 9"),
                           (dict(good[0], version="2.4.0-2"), "acl"),
                           (dict(good[7], live=True), "rust")):
            with self.subTest(bad=bad):
                document = {"packages": good + [bad]}
                result = self.compare({"live": self.pkglist()}, self.lock(document))
                self.assertEqual(result["verdict"], "INVALID")
                self.assertEqual(tool.reasons(result), [("lock-malformed", where)])
                self.assertEqual(result["inventories"][0]["differences"], [])

    def test_no_live_packages(self):
        for document in ({}, {"packages": {}}, {"packages": []},
                         lock_document(live={})):
            with self.subTest(document=document):
                result = self.compare({"live": self.pkglist()}, self.lock(document))
                self.assertIn(("lock-malformed", "packages"), tool.reasons(result))
                self.assertEqual(result["verdict"], "INVALID")

    def test_checked_in_lock_is_valid(self):
        lock = tool.Lock(str(ROOT / "locks/arch-x86_64.json"))
        self.assertEqual(lock.problems, [])
        self.assertTrue(lock.live)

    def test_b02_listing_of_checked_in_lock_matches(self):
        """Build the listing the way build/image.py expects it from the real lock."""
        packages = json.loads((ROOT / "locks/arch-x86_64.json").read_text())["packages"]
        expected = sorted(f"{p['name']} {p['version']}" for p in packages if p["live"])
        path = self.write("pkglist.x86_64.txt", "\n".join(expected) + "\n")
        result = self.compare({"live": path}, ROOT / "locks/arch-x86_64.json")
        self.assertEqual(result["verdict"], "MATCH")
        self.assertEqual(self.codes(result), [])


class Links(Case):
    def artifacts(self, iso_digest="a" * 64, lock_bytes=None):
        lock = self.lock(name="artifacts/arch-x86_64.json")
        if lock_bytes is not None:
            lock.write_bytes(lock_bytes)
        live = self.pkglist(name="artifacts/pkglist.x86_64.txt")
        digests = {"Cargo.lock": "c" * 64, "arch-x86_64.json": sha(lock),
                   "pkglist.x86_64.txt": sha(live),
                   "softwareos-2026.12.16-x86_64.iso": iso_digest}
        sums = self.write("artifacts/SHA256SUMS", "".join(f"{value}  {name}\n" for name, value
                                                          in sorted(digests.items())))
        return lock, live, sums

    def build(self, lock, iso="a" * 64, **changes):
        record = {"iso_sha256": iso, "lock_sha256": sha(lock), "cmdline": "quiet",
                  "kernel": "7.3.8-arch1-1", "disk_sha256": "d" * 64}
        record.update(changes)
        return self.write("d01/build.json", json.dumps(record))

    def test_b02_artifacts_and_d01_record_link(self):
        lock, live, sums = self.artifacts()
        result = self.compare({"live": live}, lock, build=self.build(lock), sums=sums)
        self.assertEqual(result["verdict"], "MATCH")
        self.assertEqual(self.codes(result), [])

    def test_build_names_another_lock(self):
        lock, live, sums = self.artifacts()
        build = self.build(lock, lock_sha256="b" * 64)
        result = self.compare({"live": live}, lock, build=build)
        self.assertEqual(tool.reasons(result), [("lock-digest-differs", "build")])
        self.assertEqual(result["verdict"], "DIFFERENT")

    def test_build_names_another_iso(self):
        lock, live, sums = self.artifacts()
        result = self.compare({"live": live}, lock, build=self.build(lock, iso="e" * 64),
                              sums=sums)
        self.assertEqual(tool.reasons(result), [("iso-not-in-sums", "build")])

    def test_malformed_build_record(self):
        lock, live, sums = self.artifacts()
        for changes in ({"iso_sha256": None}, {"lock_sha256": "A" * 64},
                        {"iso_sha256": "a" * 63}, {"lock_sha256": 1}):
            with self.subTest(changes=changes):
                result = self.compare({"live": live}, lock, build=self.build(lock, **changes),
                                      sums=sums)
                self.assertEqual(tool.reasons(result), [("build-malformed", "build")])
                self.assertEqual(result["verdict"], "INVALID")
        result = self.compare({"live": live}, lock, build=self.folder / "absent.json")
        self.assertEqual(tool.reasons(result), [("path-missing", "build")])

    def test_files_must_match_their_listed_digests(self):
        lock, live, sums = self.artifacts()
        live.write_text(listing(LIVE, sorted(LIVE, reverse=True)))
        result = self.compare({"live": live}, lock, sums=sums)
        self.assertEqual(tool.reasons(result), [("digest-mismatch", "live"),
                                                ("order-differs", "live")])
        self.assertEqual(result["verdict"], "DIFFERENT")
        checkout = self.lock(name="checkout/arch-x86_64.json",
                             document=lock_document(build_only={}))
        result = self.compare({"live": self.pkglist(name="copy/pkglist.x86_64.txt")}, checkout,
                              sums=sums)
        self.assertEqual(tool.reasons(result), [("digest-mismatch", "lock")])

    def test_malformed_sums(self):
        lock, live, _ = self.artifacts()
        good = f"{sha(live)}  pkglist.x86_64.txt\n"
        for text, where in ((good + f"{'a' * 64} *softwareos.iso\n", "line 2"),
                            (good + f"{'a' * 64} softwareos.iso\n", "line 2"),
                            (good + f"{'A' * 64}  softwareos.iso\n", "line 2"),
                            (good + f"{'a' * 64}  dir/softwareos.iso\n", "line 2"),
                            (good + f"{'a' * 64}  pkglist.x86_64.txt\n", "line 2"),
                            ("\n" + good, "line 1"), ("", "line 1")):
            with self.subTest(text=text):
                sums = self.write("SHA256SUMS", text)
                result = self.compare({"live": live}, lock, sums=sums)
                self.assertIn(("sums-malformed", where), tool.reasons(result))
                self.assertEqual(result["verdict"], "INVALID")

    def test_unused_sums_are_noted(self):
        lock, live, sums = self.artifacts()
        result = self.compare({"live": self.pkglist(name="saved.txt")},
                              self.lock(name="other.json"), sums=sums)
        self.assertEqual(tool.reasons(result), [("sums-unused", "sums")])
        self.assertEqual(result["verdict"], "MATCH")
        result = self.compare({"live": live}, lock, sums=self.folder / "absent")
        self.assertEqual(tool.reasons(result), [("path-missing", "sums")])

    def test_database_is_not_checked_against_sums(self):
        lock, _, sums = self.artifacts()
        result = self.compare({"installed": self.database()}, lock, sums=sums)
        self.assertEqual(result["verdict"], "MATCH")


class Unreadable(Case):
    def test_missing_and_linked_paths(self):
        live = self.pkglist()
        os.symlink(live, self.folder / "link.txt")
        os.symlink(self.database(), self.folder / "db-link")
        result = self.compare({"absent": self.folder / "absent.txt",
                               "link": self.folder / "link.txt",
                               "dblink": self.folder / "db-link", "live": live}, self.lock())
        self.assertEqual(result["verdict"], "UNREADABLE")
        self.assertEqual(tool.reasons(result)[:3], [("path-missing", "absent"),
                                                    ("not-regular-file", "link"),
                                                    ("not-regular-file", "dblink")])
        self.assertEqual([item["label"] for item in result["inventories"]], ["live"])

    def test_devices_and_pipes_are_never_opened(self):
        fifo = self.folder / "fifo"
        os.mkfifo(fifo)
        with deadline(), recorded() as calls:
            result = self.compare({"fifo": fifo, "null": "/dev/null"}, self.lock())
        self.assertEqual(tool.reasons(result), [("not-regular-file", "fifo"),
                                                ("not-regular-file", "null")])
        self.assertEqual([path for kind, path in calls if kind == "open"], [str(self.lock())])

    def test_swapped_after_check(self):
        """A path replaced by a link or pipe between the check and the open is still refused."""
        regular = os.stat(self.pkglist())
        fifo = self.folder / "fifo"
        os.mkfifo(fifo)
        os.symlink(self.pkglist(name="target.txt"), self.folder / "link")
        real = os.stat
        with mock.patch.object(tool.os, "stat", lambda *args, **kwargs: regular
                               if str(args[0]).endswith(("fifo", "link")) else
                               real(*args, **kwargs)), deadline():
            result = self.compare({"fifo": fifo, "link": self.folder / "link"}, self.lock())
        self.assertEqual(tool.reasons(result), [("not-regular-file", "fifo"),
                                                ("not-regular-file", "link")])

    @unittest.skipIf(os.geteuid() == 0, "root reads any file")
    def test_permission_denied(self):
        live = self.pkglist()
        live.chmod(0)
        result = self.compare({"live": live}, self.lock())
        self.assertEqual(tool.reasons(result), [("path-unreadable", "live")])


class Output(Case):
    def test_untrusted_text_never_reaches_output(self):
        lock = lock_document()
        lock["packages"].append({"name": "x" + PAYLOAD, "version": PAYLOAD, "live": True})
        lock["snapshot"] = PAYLOAD
        live = self.write("live.txt", listing(LIVE) + f"{PAYLOAD} 1.0-1\nnano {PAYLOAD}\n"
                          + PAYLOAD + "\n")
        root = self.database()
        (root / "local/bash-5.3.9-1/desc").write_text(desc("bash", PAYLOAD))
        entry = root / f"local/nano-{PAYLOAD.replace(chr(0), '')}"
        entry.mkdir()
        (entry / "desc").write_text(desc("nano", PAYLOAD))
        build = self.write("build.json", json.dumps({"iso_sha256": PAYLOAD,
                                                     "lock_sha256": PAYLOAD}))
        sums = self.write("SHA256SUMS", f"{'a' * 64}  {PAYLOAD}\n{PAYLOAD}\n")
        result = self.compare({"live": live, "db": root}, self.lock(lock), build=build,
                              sums=sums)
        self.assertEqual(result["verdict"], "INVALID")
        self.assertSafe(result)

    def test_worst_kind_sets_the_verdict(self):
        live, lock = self.pkglist({**LIVE, "bash": "5.3.9-2"}), self.lock()
        bad = self.write("bad.txt", "bash\n")
        note = self.pkglist(order=sorted(LIVE)[::-1], name="shuffled.txt")
        for inventories, expected in (({"note": note}, "MATCH"),
                                      ({"note": note, "live": live}, "DIFFERENT"),
                                      ({"live": live, "bad": bad}, "INVALID"),
                                      ({"bad": bad, "absent": self.folder / "absent",
                                        "live": live}, "UNREADABLE")):
            with self.subTest(expected=expected):
                self.assertEqual(self.compare(inventories, lock)["verdict"], expected)

    def test_messages_are_fixed_ascii(self):
        for code, (kind, message) in tool.REASONS.items():
            self.assertIn(kind, tool.KINDS)
            self.assertRegex(code, r"[a-z0-9-]+")
            self.assertRegex(message, r"[A-Z][\x20-\x7e]+\.")

    def test_json_is_complete(self):
        entries = dict(LIVE, bash="5.3.9-2")
        result = self.compare({"live": self.pkglist(entries, order=sorted(entries)[::-1])},
                              self.lock())
        document = tool.as_json(result)
        self.assertEqual(document["verdict"], "DIFFERENT")
        self.assertEqual(document["reasons"], [{"code": "order-differs", "kind": "note",
                                                "where": "live",
                                                "message": tool.REASONS["order-differs"][1]}])
        self.assertEqual(document["inventories"][0]["differences"], [
            {"code": "version-drift", "name": "bash", "version": "5.3.9-2",
             "reference": "5.3.9-1"}])
        json.dumps(document, allow_nan=False)


class CommandLine(Case):
    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stderr(err):
            try:
                status = tool.main([str(arg) for arg in argv], out)
            except SystemExit as exit:
                status = exit.code
        return status, out.getvalue(), err.getvalue()

    def test_exit_status(self):
        lock = self.lock()
        self.assertEqual(self.run_main("--lock", lock, f"live={self.pkglist()}")[0], 0)
        drifted = self.pkglist({**LIVE, "bash": "5.3.9-2"}, name="drifted.txt")
        self.assertEqual(self.run_main("--lock", lock, f"live={drifted}")[0], 1)
        self.assertEqual(self.run_main("--lock", lock, f"live={self.write('bad', 'x')}")[0], 1)
        self.assertEqual(self.run_main("--lock", lock, f"live={self.folder / 'absent'}")[0], 3)

    def test_usage_errors(self):
        live = self.pkglist()
        for argv in ((), (f"live={live}",), ("--lock", live, "live"), ("--lock", live, "=x"),
                     ("--lock", live, f"lock={live}"), ("--lock", live, f"1live={live}"),
                     ("--lock", live, f"live={live}", f"live={live}"),
                     ("--build", live, f"a={live}", f"b={live}"),
                     ("--lock", live, f"{'a' * 33}={live}")):
            with self.subTest(argv=argv):
                status, out, err = self.run_main(*argv)
                self.assertEqual(status, 2)
                self.assertEqual(out, "")

    def test_json_option(self):
        status, out, _ = self.run_main("--json", "--lock", self.lock(), f"live={self.pkglist()}")
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(out)["verdict"], "MATCH")

    def test_isolated_run(self):
        lock, live = self.lock(), self.pkglist()
        result = subprocess.run([sys.executable, "-I", "-B", str(TOOL), "--lock", str(lock),
                                 f"installed={self.database()}", f"live={live}"],
                                cwd=self.folder, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[:2],
                         ["Inventory comparison: MATCH", "Reference: lock"])
        self.assertEqual(result.stderr, "")

    def test_api_rejects_bad_calls(self):
        live = str(self.pkglist())
        for inventories, lock in (({}, live), ({"live": live}, None),
                                  ({"lock": live}, live), ({"1": live}, live)):
            with self.subTest(inventories=inventories):
                with self.assertRaises(ValueError):
                    tool.compare(inventories, lock)


class Boundaries(unittest.TestCase):
    def test_standard_library_only(self):
        tree = ast.parse(TOOL.read_text())
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported |= {alias.name for alias in node.names}
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module)
        self.assertEqual(imported, {"argparse", "errno", "hashlib", "json", "os", "re", "stat",
                                    "sys"})

    def test_reads_only(self):
        tree = ast.parse(TOOL.read_text())
        forbidden = {"system", "popen", "remove", "unlink", "rmdir", "rename", "replace",
                     "mkdir", "makedirs", "symlink", "link", "chmod", "chown", "truncate",
                     "write", "mknod", "mkfifo", "utime", "O_WRONLY", "O_RDWR", "O_CREAT",
                     "O_TRUNC", "O_APPEND"}
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and \
                    node.value.id == "os":
                self.assertNotIn(node.attr, forbidden)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                self.assertNotIn(node.func.id, {"open", "exec", "eval", "compile",
                                                "__import__"})

    def test_inputs_are_unchanged(self):
        case = Match("test_saved_live_list_matches_lock")
        case.setUp()
        try:
            lock, live, root = case.lock(), case.pkglist(), case.database()
            before = snapshot(case.folder)
            tool.compare({"live": str(live), "db": str(root)}, str(lock))
            self.assertEqual(snapshot(case.folder), before)
        finally:
            case.doCleanups()

    def test_existing_formats(self):
        """The formats this tool reads are still the ones the builders write."""
        image = (ROOT / "build/image.py").read_text()
        self.assertIn('artifacts / "pkglist.x86_64.txt"', image)
        self.assertIn("expected = sorted(f\"{p['name']} {p['version']}\" for p in packages)", image)
        self.assertIn('if p["live"] or (private and p["test"])]', image)
        installed = (ROOT / "build/installed.py").read_text()
        self.assertIn("inventory((tree / PACKAGE_LIST).read_bytes()", installed)
        self.assertIn('"lock_sha256": digest(LOCK)', installed)
        self.assertIn('report = {"iso_sha256": expected', installed)

    def test_every_reason_is_raised_tested_and_documented(self):
        source = TOOL.read_text()
        tests = Path(__file__).read_text()
        handoff = HANDOFF.read_text()
        for code in tool.REASONS:
            with self.subTest(code=code):
                self.assertGreaterEqual(source.count(f'"{code}"'), 2)
                self.assertIn(f'"{code}"', tests.replace("'", '"'))
                self.assertIn(f"`{code}`", handoff)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def snapshot(folder):
    state = {}
    for path in sorted(Path(folder).rglob("*")):
        info = os.lstat(path)
        content = path.read_bytes() if path.is_file() and not path.is_symlink() else None
        state[str(path)] = (info.st_mode, info.st_mtime_ns, info.st_size, content)
    return state


@contextlib.contextmanager
def recorded():
    """Record ("open", path) and ("read", folder of the file) calls the tool makes."""
    calls, descriptors = [], {}
    real_open, real_read = os.open, os.read

    def opened(path, flags, *args, **kwargs):
        fd = real_open(path, flags, *args, **kwargs)
        calls.append(("open", str(path)))
        # A desc file is named after its package folder.
        descriptors[fd] = descriptors.get(kwargs.get("dir_fd"), "") if path == "desc" \
            else str(path)
        return fd

    def read(fd, size):
        calls.append(("read", descriptors.get(fd, "").rsplit("-", 2)[0]))
        return real_read(fd, size)

    with mock.patch.object(tool.os, "open", opened), mock.patch.object(tool.os, "read", read):
        yield calls


@contextlib.contextmanager
def deadline(seconds=5):
    def expired(signum, frame):
        raise TimeoutError("blocked on a special file")

    previous = signal.signal(signal.SIGALRM, expired)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


if __name__ == "__main__":
    unittest.main()

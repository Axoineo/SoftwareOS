# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tests of the saved preferences. Temporary homes, injected I/O errors and killed child processes.

Nothing here reads or writes a real user profile. HOME and XDG_CONFIG_HOME point into a
temporary folder for the whole module. The optional kernel test mounts a small tmpfs inside
a private user and mount namespace, which disappears with the child process.
"""

import contextlib
import errno
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import tomllib
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
MODULE = ROOT / "tools/preferences.py"
sys.path.insert(0, str(MODULE.parent))
import preferences

NAME, PREVIOUS, LOCK = preferences.NAME, preferences.PREVIOUS, preferences.LOCK
TEMP = preferences.TEMP
OWN = re.compile(r"lock|softwareos|preferences\.json(?:\.previous|\.schema-[0-9]+"
                 r"|\.damaged-[0-9]{8}T[0-9]{6}Z(?:-[0-9]+)?|\.tmp-[0-9a-f]{16})?")
CHANGES = ("open", "write", "fsync", "link", "rename", "unlink", "mkdir")
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT
PROJECTS = {"Projects/report.txt": b"quarterly figures\n",
            "Projects/scene/data.bin": bytes(range(256)) * 64,
            ".config/other-program/settings.json": b'{"theme": "dark"}\n'}
ODD_IDS = ["code", "sample-editor", "../../Projects/report.txt", "/etc/passwd", ".", "..",
           "a/b", "with space", "UPPER-case", "名前", "__proto__", "constructor", "x" * 128,
           "\x1b[31mred", "‮evil", "preferences.json", "lock", "-", "--app", "0", "true",
           "null", "{}", "\\"]
AUDITED = {"open", "os.mkdir", "os.rename", "os.link", "os.remove", "os.listdir", "os.rmdir",
           "os.symlink", "os.chmod", "os.chown", "os.truncate", "os.utime", "os.system",
           "os.exec", "os.posix_spawn", "os.fork", "subprocess.Popen", "shutil.rmtree",
           "shutil.copyfile", "shutil.move", "socket.connect", "ctypes.dlopen"}
PATHS = {"open": (0,), "os.mkdir": (0,), "os.rename": (0, 1), "os.link": (0, 1),
         "os.remove": (0,), "os.listdir": (0,)}
FAILURES = {errno.EROFS: "read-only", errno.EACCES: "read-only", errno.EPERM: "read-only",
            errno.ENOSPC: "storage-full", errno.EDQUOT: "storage-full", errno.EIO: "failed"}
# One injection point for each step of a save, matched on the arguments of the os call.
SAVE_STEPS = {
    "lock": ("open", lambda *a: a[0] == LOCK),
    "temporary file": ("open", lambda *a: bool(TEMP.fullmatch(a[0]))),
    "write": ("write", lambda *a: True),
    "flush": ("fsync", lambda *a: stat.S_ISREG(os.fstat(a[0]).st_mode)),
    "backup": ("link", lambda *a: bool(TEMP.fullmatch(a[1]))),
    "rename": ("rename", lambda *a: a[1] == NAME),
}


class Audit:
    """Record file and process events while preferences code runs."""
    events = None

    @classmethod
    def hook(cls, event, args):
        if cls.events is not None and event in AUDITED:
            cls.events.append((event, args))


def setUpModule():
    sandbox = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(sandbox.cleanup)
    # A mistaken default location lands in this sandbox, never in the real profile.
    environment = patch.dict(os.environ, {"HOME": os.path.join(sandbox.name, "home"),
                                          "XDG_CONFIG_HOME": os.path.join(sandbox.name, "xdg")})
    environment.start()
    unittest.addModuleCleanup(environment.stop)
    mask = os.umask(0o022)
    unittest.addModuleCleanup(os.umask, mask)
    sys.addaudithook(Audit.hook)


def application_ids():
    """The project catalog's IDs, whatever they are, and IDs chosen to break naive code."""
    return sorted(tomllib.loads(path.read_text())["id"]
                  for path in (ROOT / "SoftwareOS/catalog").glob("*.toml")) + ODD_IDS


def doc(values=None, applications=None, schema=1, **extra):
    return {"applications": applications or {}, "format": preferences.FORMAT,
            "schema": schema, "values": values or {}, **extra}


def raw(document):
    return json.dumps(document).encode()


def mode(path):
    return stat.S_IMODE(os.lstat(path).st_mode)


def snapshot(root, skip):
    """Every entry below root except skip: type, mode, and for files inode, time and digest."""
    found = {}
    for top, folders, files in os.walk(root):
        for name in folders + files:
            path = os.path.join(top, name)
            relative = os.path.relpath(path, root)
            if any(relative == s or relative.startswith(s + os.sep) for s in skip):
                continue
            info = os.lstat(path)
            entry = (stat.S_IFMT(info.st_mode), stat.S_IMODE(info.st_mode))
            if stat.S_ISREG(info.st_mode):
                entry += (info.st_ino, info.st_mtime_ns,
                          hashlib.sha256(Path(path).read_bytes()).hexdigest())
            elif stat.S_ISLNK(info.st_mode):
                entry += (os.readlink(path),)
            found[relative] = entry
    return found


def fail(name, number, when=lambda *args: True, after=0):
    """Make one os function raise an OSError for matching calls after `after` successes."""
    real, calls = getattr(os, name), [0]

    def call(*args, **kwargs):
        if when(*args):
            calls[0] += 1
            if calls[0] > after:
                raise OSError(number, os.strerror(number))
        return real(*args, **kwargs)
    return patch.object(preferences.os, name, call)


def killed_at(step, function, torn=False):
    """Run function in a child killed by SIGKILL before its step-th change to the disk.

    With torn, a write at that step stores half of its bytes first. Returns True if the
    function finished before reaching the step.
    """
    pid = os.fork()
    if pid == 0:
        code = 1
        try:
            count = [0]

            def wrap(name, real):
                def call(*args, **kwargs):
                    if name != "open" or args[1] & WRITE_FLAGS:
                        count[0] += 1
                        if count[0] == step:
                            if torn and name == "write":
                                real(args[0], bytes(args[1])[:len(args[1]) // 2])
                            os.kill(os.getpid(), signal.SIGKILL)
                    return real(*args, **kwargs)
                return call
            with contextlib.ExitStack() as stack:
                for name in CHANGES:
                    stack.enter_context(patch.object(preferences.os, name,
                                                     wrap(name, getattr(os, name))))
                function()
            code = 0
        finally:
            os._exit(code)
    _, status = os.waitpid(pid, 0)
    if os.WIFSIGNALED(status):
        return False
    if os.WEXITSTATUS(status):
        raise AssertionError(f"child failed with status {os.WEXITSTATUS(status)}")
    return True


def rename_scale(document):
    document["values"] = {("display.size" if key == "display.scale" else key): value
                          for key, value in document["values"].items()}
    document["schema"] = 2
    return document


def mark_migrated(document):
    document["values"]["migrated.from"] = "schema-2"
    document["schema"] = 3
    return document


STEPS = {1: rename_scale, 2: mark_migrated}
OLD = doc({"display.scale": 1.25}, {"sample-editor": {"pinned": True}})
MIGRATED = doc({"display.size": 1.25, "migrated.from": "schema-2"},
               {"sample-editor": {"pinned": True}}, schema=3)


class Fixture(unittest.TestCase):
    """A temporary home with project files and another program's settings."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name, "home")
        self.home.mkdir(mode=0o700)
        self.state = self.home / ".config/softwareos"
        for name, data in PROJECTS.items():
            (self.home / name).parent.mkdir(parents=True, exist_ok=True)
            (self.home / name).write_bytes(data)
        self.mark()

    def mark(self, skip=(".config/softwareos",)):
        self.skip = skip
        self.before = snapshot(self.home, skip)

    def tearDown(self):
        # Whatever the test did, user work and other programs' files are exactly as they were.
        self.assertEqual(snapshot(self.home, self.skip), self.before)

    def store(self, **options):
        options.setdefault("allow_root", os.geteuid() == 0)
        return preferences.Store(self.state, **options)

    def put(self, data, name=NAME):
        self.state.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = self.state / name
        path.write_bytes(data if isinstance(data, bytes) else preferences.encode(data))
        return path

    def saved(self, name=NAME):
        return (self.state / name).read_bytes()

    def document(self, name=NAME):
        return json.loads(self.saved(name))

    def on_disk(self):
        """The saved document as stored, None if absent, or "damaged"."""
        try:
            return preferences.decode(self.saved().decode())
        except FileNotFoundError:
            return None
        except (UnicodeDecodeError, ValueError):
            return "damaged"

    def listing(self):
        return sorted(os.listdir(self.state))

    def files(self):
        """Names and bytes of every file in the folder."""
        return {name: (self.state / name).read_bytes() for name in self.listing()}

    def leftovers(self):
        return [name for name in self.listing() if TEMP.fullmatch(name)]

    def damaged(self):
        return [name for name in self.listing() if name.startswith(preferences.DAMAGED)]

    def reset(self, document=OLD, previous=None):
        shutil.rmtree(self.state, ignore_errors=True)
        if document is not None:
            self.put(document)
        if previous is not None:
            self.put(previous, PREVIOUS)


class FirstUseTests(Fixture):
    def test_first_use_creates_a_private_folder_and_empty_document(self):
        outcome = self.store().ensure()
        self.assertEqual((outcome["status"], outcome["actions"]), ("ok", ["created"]))
        self.assertEqual(outcome["preferences"], {"applications": {}, "values": {}})
        self.assertEqual(self.document(), preferences.empty())
        self.assertEqual(self.listing(), [LOCK, NAME])
        self.assertEqual([mode(self.state), mode(self.state / NAME), mode(self.state / LOCK)],
                         [0o700, 0o600, 0o600])

    def test_missing_configuration_folder_is_created_private(self):
        shutil.rmtree(self.home / ".config")
        self.mark(skip=(".config",))
        self.assertEqual(self.store().ensure()["status"], "ok")
        self.assertEqual(mode(self.home / ".config"), 0o700)

    def test_simultaneous_first_uses_all_succeed(self):
        shutil.rmtree(self.home / ".config")
        self.mark(skip=(".config",))
        real = os.mkdir

        def lose_race(path, *args, **kwargs):
            real(path, *args, **kwargs)  # Another process creates the folder first.
            return real(path, *args, **kwargs)
        with patch.object(preferences.os, "mkdir", lose_race):
            outcome = self.store().ensure()
        self.assertEqual((outcome["status"], outcome["actions"]), ("ok", ["created"]))
        children = []
        shutil.rmtree(self.home / ".config")
        for _ in range(6):
            pid = os.fork()
            if pid == 0:
                os._exit(0 if self.store(wait=30).ensure()["status"] == "ok" else 1)
            children.append(pid)
        self.assertEqual([os.waitpid(pid, 0)[1] for pid in children], [0] * 6)
        self.assertEqual(self.document(), preferences.empty())

    def test_new_folder_entry_is_flushed(self):
        flushed, real = [], os.fsync

        def fsync(handle):
            flushed.append(os.fstat(handle).st_ino)
            return real(handle)
        with patch.object(preferences.os, "fsync", fsync):
            self.store().ensure()
        self.assertEqual(flushed[0], os.stat(self.state.parent).st_ino)
        self.assertEqual(flushed[-1], os.stat(self.state).st_ino)

    def test_missing_home_fails_and_creates_nothing(self):
        store = preferences.Store(self.home / "absent/.config/softwareos",
                                  allow_root=os.geteuid() == 0)
        outcome = store.ensure()
        self.assertEqual(outcome["status"], "failed")
        self.assertIn("No such file", outcome["message"])
        self.assertFalse((self.home / "absent").exists())

    def test_repeated_runs_change_nothing(self):
        store = self.store()
        store.ensure()
        store.update({"display.scale": 1.5})
        before = snapshot(self.state, ())
        for _ in range(3):
            outcome = store.ensure()
            self.assertEqual((outcome["status"], outcome["actions"]), ("ok", []))
            self.assertEqual(outcome["message"], "The preferences are current.")
        self.assertEqual(snapshot(self.state, ()), before)

    def test_reading_never_writes(self):
        shutil.rmtree(self.home / ".config")
        self.mark(skip=())
        outcome = self.store().read()
        self.assertEqual((outcome["status"], outcome["pending"]), ("ok", ["created"]))
        self.assertEqual(outcome["preferences"], {"applications": {}, "values": {}})
        self.assertFalse((self.home / ".config").exists())

    def test_default_location_follows_xdg(self):
        home, xdg = str(self.home), str(self.home / "xdg")
        default = preferences.default_directory
        self.assertEqual(default({"HOME": home, "XDG_CONFIG_HOME": xdg}),
                         self.home / "xdg/softwareos")
        for relative in ("", "relative/config", "."):
            self.assertEqual(default({"HOME": home, "XDG_CONFIG_HOME": relative}), self.state)
        account = SimpleNamespace(pw_dir=home)
        with patch.object(preferences.pwd, "getpwuid", return_value=account):
            self.assertEqual(default({"HOME": "relative"}), self.state)
            self.assertEqual(default({}), self.state)
        with patch.object(preferences.pwd, "getpwuid", side_effect=KeyError(0)), \
                self.assertRaises(preferences.StateError):
            default({})

    def test_root_account_is_refused(self):
        with patch.object(preferences.os, "geteuid", return_value=0):
            for outcome in (preferences.Store(self.state).ensure(),
                            preferences.Store(self.state).read()):
                self.assertEqual(outcome["status"], "unsafe")
                self.assertIn("not root", outcome["message"])
        self.assertFalse(self.state.exists())

    def test_root_folder_is_not_a_preferences_folder(self):
        with self.assertRaises(preferences.StateError):
            preferences.Store("/")


class ChangeTests(Fixture):
    def test_values_and_application_values(self):
        store = self.store()
        outcome = store.update({"display.scale": 1.25, "selector.order": ["b", "a"]})
        self.assertEqual((outcome["status"], outcome["actions"]), ("ok", ["created", "updated"]))
        store.update({"pinned": True, "recent": ["one", "two"]}, app="sample-editor")
        store.update({"pinned": False}, app="code")
        self.assertEqual(self.document(), doc(
            {"display.scale": 1.25, "selector.order": ["b", "a"]},
            {"code": {"pinned": False},
             "sample-editor": {"pinned": True, "recent": ["one", "two"]}}))
        store.update({"display.scale": None})
        store.update({"pinned": None, "recent": None}, app="sample-editor")
        outcome = store.update(app="code", forget=True)
        self.assertEqual(outcome["preferences"],
                         {"applications": {}, "values": {"selector.order": ["b", "a"]}})
        self.assertEqual(self.document(), doc({"selector.order": ["b", "a"]}))

    def test_previous_copy_holds_the_replaced_version(self):
        store = self.store()
        store.update({"a": 1})
        first = self.saved()
        store.update({"a": 2})
        self.assertEqual(self.saved(PREVIOUS), first)
        self.assertEqual(self.document()["values"], {"a": 2})
        self.assertNotEqual(os.stat(self.state / NAME).st_ino,
                            os.stat(self.state / PREVIOUS).st_ino)

    def test_saved_value_is_not_rewritten_but_another_type_is(self):
        store = self.store()
        store.update({"a": 1})
        before = os.stat(self.state / NAME)
        outcome = store.update({"a": 1})
        self.assertEqual((outcome["actions"], outcome["message"]),
                         ([], "The change was already saved."))
        self.assertEqual(os.stat(self.state / NAME).st_ino, before.st_ino)
        self.assertEqual(store.update({"absent": None})["actions"], [])
        # true == 1 == 1.0 in Python, but they are different saved values.
        for value in (True, 1.0, "1", ["1"]):
            self.assertEqual(store.update({"a": value})["actions"], ["updated"])
            self.assertEqual(self.document()["values"]["a"], value)
            self.assertIs(type(self.document()["values"]["a"]), type(value))

    def test_invalid_changes_are_rejected_before_touching_storage(self):
        cases = [({"Bad": 1}, None, False), ({"a..b": 1}, None, False), ({"a.": 1}, None, False),
                 ({"1a": 1}, None, False), ({"a" * 65: 1}, None, False), ({"a": {"b": 1}}, None, False),
                 ({"a": float("nan")}, None, False), ({"a": float("inf")}, None, False),
                 ({"a": "x" * 4097}, None, False), ({"a": ["x"] * 257}, None, False),
                 ({"a": [1]}, None, False), ({"a": [["x"]]}, None, False),
                 ({"a": 2**53 + 1}, None, False), ({"a": -2**53 - 1}, None, False),
                 ({"a": "\ud800"}, None, False), ({"a": ["\udfff"]}, None, False),
                 ({"a": 1}, "", False), ({"a": 1}, "x" * 129, False), ({"a": 1}, "\ud800", False),
                 ({"a": 1}, 7, False), ({7: 1}, None, False), ({}, None, False),
                 ({}, None, True), ({"a": 1}, "id", True), ({"a": None}, None, True)]
        store = self.store()
        for values, app, forget in cases:
            with self.subTest(values=repr(values)[:40], app=repr(app)[:20], forget=forget):
                outcome = store.update(values, app=app, forget=forget)
                self.assertEqual(outcome["status"], "invalid")
                self.assertFalse(self.state.exists())
        for values, app in (({"a": "x" * 4096}, None), ({"a": ["x"] * 256}, None),
                            ({"a": 2**53, "b": -2**53, "c": "", "d": []}, None),
                            ({"a": 1}, "x" * 128), ({"a": 1e308}, None)):
            self.assertEqual(store.update(values, app=app)["status"], "ok")

    def test_document_size_is_bounded(self):
        store = self.store()
        for count in range(100):
            outcome = store.update({f"k{count}": "x" * preferences.MAX_TEXT})
            if outcome["status"] != "ok":
                break
            last = self.saved()
        self.assertEqual(outcome["status"], "invalid")
        self.assertIn("256 KiB", outcome["message"])
        self.assertEqual(self.saved(), last)
        self.assertLessEqual(len(last), preferences.MAX_BYTES)
        self.assertEqual(len(self.document()["values"]), count)
        self.assertEqual(outcome["preferences"]["values"][f"k{count}"], "x" * 4096)

    def test_application_ids_are_opaque(self):
        ids = application_ids()
        store = self.store()
        for app in ids:
            self.assertEqual(store.update({"pinned": True}, app=app)["status"], "ok", app)
        saved = self.document()["applications"]
        self.assertEqual(set(saved), set(ids))
        self.assertEqual(self.listing(), [LOCK, NAME, PREVIOUS])
        for app in ids:
            self.assertEqual(store.update(app=app, forget=True)["status"], "ok")
        self.assertEqual(self.document(), doc())

    def test_preferences_of_absent_applications_are_kept(self):
        # Nothing consults a catalog. An application missing from it keeps its values.
        self.put(doc(applications={"removed-app": {"pinned": True}, "x" * 128: {"n": 1}}))
        self.assertEqual(self.store().ensure()["actions"], [])
        self.store().update({"a": 1})
        self.assertEqual(sorted(self.document()["applications"]), ["removed-app", "x" * 128])


class RecoveryTests(Fixture):
    INPUTS = {
        "empty": b"",
        "truncated": preferences.encode(OLD)[:40],
        "zeros": b"\0" * 4096,
        "invalid UTF-8": b'{"format": "\xff"}',
        "byte order mark": b"\xef\xbb\xbf" + raw(doc()),
        "array": b"[]",
        "number": b"1",
        "other format": raw({**doc(), "format": "other"}),
        "no format": raw({k: v for k, v in doc().items() if k != "format"}),
        "string schema": raw(doc(schema="1")),
        "boolean schema": raw(doc(schema=True)),
        "boolean schema readable by 1": raw(doc(schema=True, readable_by=1)),
        "float schema": raw(doc(schema=1.0)),
        "schema zero": raw(doc(schema=0)),
        "negative schema": raw(doc(schema=-1)),
        "duplicate key": b'{"format": "softwareos-preferences", "schema": 1,'
                         b' "values": {"a": 1, "a": 2}, "applications": {}}',
        "NaN": raw(doc())[:-1] + b', "extra": NaN}',
        "infinite number": raw(doc())[:-1].replace(b'"values": {}', b'"values": {"a": 1e999}') + b"}",
        "too many digits": raw(doc())[:-1].replace(b'"values": {}', b'"values": {"a": ' + b"1" * 5000 + b"}") + b"}",
        "nested value": raw(doc({"a": {"b": 1}})),
        "null value": raw(doc({"a": None})),
        "integer too large": raw(doc({"a": 2**53 + 1})),
        "bad key": raw(doc({"A": 1})),
        "unknown field": raw(doc(extra=1)),
        "readable_by above schema": raw(doc(readable_by=2)),
        "readable_by zero": raw(doc(readable_by=0)),
        "application not an object": raw(doc(applications={"x": 1})),
        "empty application ID": raw(doc(applications={"": {}})),
        "lone surrogate": raw(doc()).replace(b'"values": {}', b'"values": {"a": "\\ud800"}'),
        "missing values": raw({k: v for k, v in doc().items() if k != "values"}),
        "deep nesting": b"[" * 100000 + b"]" * 100000,
        "oversized": raw(doc()) + b" " * preferences.MAX_BYTES,
    }

    def test_damaged_document_is_kept_and_replaced_by_the_previous_copy(self):
        previous = doc({"display.scale": 2.0})
        for label, data in self.INPUTS.items():
            with self.subTest(label):
                self.reset(data, previous)
                inode = os.stat(self.state / NAME).st_ino
                shown = self.store().read()
                self.assertEqual((shown["status"], shown["pending"]),
                                 ("ok", ["quarantined", "restored"]))
                self.assertEqual(shown["preferences"]["values"], {"display.scale": 2.0})
                self.assertEqual(self.saved(), data)
                self.assertEqual(self.listing(), [NAME, PREVIOUS])
                outcome = self.store().ensure()
                self.assertEqual((outcome["status"], outcome["actions"]),
                                 ("ok", ["quarantined", "restored"]))
                [kept] = outcome["kept"]
                self.assertEqual(self.damaged(), [kept])
                self.assertEqual((self.saved(kept), os.stat(self.state / kept).st_ino),
                                 (data, inode))
                self.assertEqual(self.document(), previous)
                self.assertEqual(self.document(PREVIOUS), previous)
                self.assertIn("damaged", outcome["message"])
                self.assertEqual(self.store().ensure()["actions"], [])

    def test_damaged_document_without_previous_copy_starts_empty(self):
        for previous in (None, b"", raw(doc(schema=0)), raw(doc(schema=9))):
            with self.subTest(previous=previous):
                self.reset(b"\0" * 64, previous)
                outcome = self.store().ensure()
                self.assertEqual(outcome["actions"], ["quarantined", "created"])
                self.assertEqual(self.document(), doc())
                self.assertEqual(self.saved(outcome["kept"][0]), b"\0" * 64)

    def test_previous_copy_in_an_older_schema_is_migrated(self):
        self.reset(b"{", OLD)
        outcome = self.store(schema=3, migrations=STEPS).ensure()
        self.assertEqual(outcome["actions"], ["quarantined", "restored"])
        self.assertEqual(self.document(), MIGRATED)

    def test_damaged_copies_are_never_removed(self):
        store = self.store()
        store.update({"a": 1})
        store.update({"b": 2})
        second = time.struct_time((2026, 12, 23, 12, 0, 0, 2, 357, 0))
        with patch.object(preferences.time, "gmtime", lambda *args: second):
            for count in range(3):  # Three repairs within the same second.
                self.put(f"broken {count}".encode())
                store.ensure()
        stamp = preferences.DAMAGED + "20261223T120000Z"
        damaged = self.damaged()
        self.assertEqual(damaged, [stamp, stamp + "-2", stamp + "-3"])
        self.assertEqual([self.saved(name) for name in damaged],
                         [b"broken 0", b"broken 1", b"broken 2"])
        self.assertEqual(self.document()["values"], {"a": 1})

    def test_interrupted_repair_keeps_one_damaged_copy(self):
        self.reset(b"\0", doc({"a": 1}))
        with fail("open", errno.ENOSPC, lambda *a: bool(TEMP.fullmatch(a[0]))):
            outcome = self.store().ensure()
        self.assertEqual((outcome["status"], outcome["actions"]), ("storage-full", ["quarantined"]))
        self.assertEqual(outcome["preferences"]["values"], {"a": 1})
        self.assertEqual(self.saved(), b"\0")
        kept = outcome["kept"]
        outcome = self.store().ensure()
        self.assertEqual((outcome["status"], outcome["kept"]), ("ok", kept))
        self.assertEqual(self.damaged(), kept)
        self.assertEqual(self.document()["values"], {"a": 1})

    def test_leftover_temporary_files_are_removed(self):
        self.put(OLD)
        self.put(b"half a docu", "preferences.json.tmp-0123456789abcdef")
        (self.state / "preferences.json.tmp-fedcba9876543210").mkdir()
        for name in ("preferences.json.tmp-short", "notes.tmp-0123456789abcdef"):
            self.put(b"keep", name)
        outcome = self.store().ensure()
        self.assertEqual(outcome["actions"], ["cleaned"])
        self.assertEqual(self.listing(), sorted([LOCK, NAME, "notes.tmp-0123456789abcdef",
                                                 "preferences.json.tmp-fedcba9876543210",
                                                 "preferences.json.tmp-short"]))


class SchemaTests(Fixture):
    def test_newer_document_is_never_changed(self):
        cases = {"unreadable": doc({"a": 1}, schema=2),
                 "far newer": doc({"a": 1}, schema=10**30),
                 "readable only by itself": doc({"a": 1}, schema=2, readable_by=2),
                 "invalid for this schema": doc({"a": {"b": 1}}, schema=2, readable_by=1),
                 "different layout": {"format": preferences.FORMAT, "schema": 5,
                                      "readable_by": 1, "settings": []}}
        for label, document in cases.items():
            with self.subTest(label):
                self.reset(document)
                data, inode = self.saved(), os.stat(self.state / NAME).st_ino
                store = self.store()
                for outcome in (store.read(), store.ensure(), store.update({"a": 2}),
                                store.update(app="x", forget=True)):
                    self.assertEqual(outcome["status"], "newer-schema")
                    self.assertEqual(outcome["schema"], document["schema"])
                    self.assertEqual(outcome["actions"], [])
                self.assertEqual(outcome["preferences"], {"applications": {}, "values": {}})
                self.assertEqual((self.saved(), os.stat(self.state / NAME).st_ino), (data, inode))
                self.assertEqual(self.listing(), [LOCK, NAME])

    def test_newer_document_that_allows_this_schema_is_shown_read_only(self):
        document = doc({"display.scale": 1.5}, {"code": {"pinned": True}}, schema=4,
                       readable_by=1, layout={"panels": [1, {"x": None}]})
        self.reset(document, doc({"display.scale": 1.0}))
        data = self.saved()
        shown = self.store().read()
        self.assertEqual((shown["status"], shown["schema"]), ("newer-schema", 4))
        self.assertIn("read-only", shown["message"])
        self.assertEqual(shown["preferences"], {"applications": {"code": {"pinned": True}},
                                                "values": {"display.scale": 1.5}})
        outcome = self.store().update({"display.scale": 2.0})
        self.assertEqual(outcome["status"], "newer-schema")
        self.assertEqual(outcome["preferences"]["values"], {"display.scale": 2.0})
        self.assertEqual(self.saved(), data)
        self.assertEqual(self.document(PREVIOUS)["values"], {"display.scale": 1.0})

    def test_older_document_is_migrated_once_and_its_original_kept(self):
        store = self.store(schema=3, migrations=STEPS)
        self.reset(OLD)
        original = self.saved()
        shown = store.read()
        self.assertEqual((shown["pending"], shown["schema"]), (["migrated"], 1))
        self.assertEqual(shown["preferences"], preferences.view(MIGRATED))
        self.assertEqual(self.saved(), original)
        outcome = store.ensure()
        self.assertEqual((outcome["status"], outcome["actions"], outcome["kept"]),
                         ("ok", ["migrated"], ["preferences.json.schema-1"]))
        self.assertEqual(self.document(), MIGRATED)
        self.assertEqual(self.saved("preferences.json.schema-1"), original)
        self.assertEqual(self.saved(PREVIOUS), original)
        self.assertEqual(store.ensure()["actions"], [])
        # A later schema 1 document never replaces the first original.
        self.put(doc({"display.scale": 3.0}))
        outcome = store.update({"a": 1})
        self.assertEqual((outcome["actions"], outcome["kept"]), (["migrated", "updated"], []))
        self.assertEqual(self.saved("preferences.json.schema-1"), original)
        self.assertEqual(self.document()["values"],
                         {"a": 1, "display.size": 3.0, "migrated.from": "schema-2"})

    def test_document_that_cannot_be_migrated_is_kept_as_damaged(self):
        def broken(document):
            raise KeyError("unexpected")
        steps = {"raises": {1: broken, 2: mark_migrated},
                 "wrong schema": {1: lambda d: d, 2: mark_migrated},
                 "not a document": {1: lambda d: [d], 2: mark_migrated},
                 "invalid result": {1: lambda d: {**d, "schema": 2, "values": None}, 2: mark_migrated},
                 "changes the format": {1: lambda d: {**d, "schema": 2, "format": "x"}, 2: mark_migrated},
                 "missing step": {2: mark_migrated}}
        for label, chain in steps.items():
            with self.subTest(label):
                self.reset(OLD)
                original = self.saved()
                outcome = self.store(schema=3, migrations=chain).ensure()
                self.assertEqual((outcome["status"], outcome["actions"]),
                                 ("ok", ["quarantined", "created"]))
                self.assertEqual(self.saved(outcome["kept"][0]), original)
                self.assertEqual(self.document(), preferences.empty(3))

    def test_every_older_schema_has_a_migration(self):
        self.assertEqual(sorted(preferences.MIGRATIONS), list(range(1, preferences.SCHEMA)))


class CrashTests(Fixture):
    def interrupt(self, prepare, action, before, after, **options):
        """Kill the action before each change it makes. Every state left behind must recover."""
        for torn in (False, True):
            step = 0
            while True:
                step += 1
                shutil.rmtree(self.state, ignore_errors=True)
                prepare()
                finished = killed_at(step, lambda: action(self.store(**options)), torn)
                where = f"step {step}, torn {torn}"
                self.assertIn(self.on_disk(), [before, after], where)
                repaired = self.store(wait=1, **options).ensure()
                self.assertEqual(repaired["status"], "ok", where)
                self.assertEqual(self.leftovers(), [], where)
                self.assertLessEqual(len(self.damaged()), 1, where)
                self.assertEqual(action(self.store(wait=1, **options))["status"], "ok", where)
                self.assertEqual(self.on_disk(), after, where)
                if finished:
                    break
            self.assertGreaterEqual(step, 7)

    def test_interrupted_first_use(self):
        self.interrupt(lambda: None, lambda store: store.ensure(), None, preferences.empty())

    def test_interrupted_update(self):
        new = doc({**OLD["values"], "selector.order": ["b", "a"]}, OLD["applications"])
        self.interrupt(lambda: self.reset(OLD, doc()),
                       lambda store: store.update({"selector.order": ["b", "a"]}), OLD, new)

    def test_interrupted_migration(self):
        self.interrupt(lambda: self.reset(OLD), lambda store: store.ensure(), OLD, MIGRATED,
                       schema=3, migrations=STEPS)

    def test_interrupted_repair(self):
        self.interrupt(lambda: self.reset(b"\0" * 100, OLD), lambda store: store.ensure(),
                       "damaged", OLD)

    def test_save_flushes_data_before_the_rename_and_the_folder_after(self):
        store = self.store()
        store.update({"a": 1})
        events = []

        def record(name, real):
            def call(*args, **kwargs):
                value = real(*args, **kwargs)
                folder = name == "fsync" and stat.S_ISDIR(os.fstat(args[0]).st_mode)
                events.append((name, args[:2], value, folder))
                return value
            return call
        with contextlib.ExitStack() as stack:
            for name in ("open", "write", "fsync", "link", "rename"):
                stack.enter_context(patch.object(preferences.os, name, record(name, getattr(os, name))))
            store.update({"a": 2})
        position, handle = {}, None
        for index, (name, args, value, folder) in enumerate(events):
            if name == "open" and TEMP.fullmatch(args[0]):
                position["create"], handle = index, value
            elif name == "write" and args[0] == handle:
                position["write"] = index
            elif name == "fsync" and args[0] == handle:
                position["flush"] = index
            elif name == "link" and args[0] == NAME:
                position["backup"] = index
            elif name == "rename" and args[1] == PREVIOUS:
                position["rotate"] = index
            elif name == "rename" and args[1] == NAME:
                position["replace"] = index
            elif folder and "replace" in position:
                position["sync"] = index
        order = ["create", "write", "flush", "backup", "replace", "rotate", "sync"]
        self.assertEqual(sorted(position, key=position.get), order)


class StorageFailureTests(Fixture):
    def test_failed_save_changes_nothing_and_recovers(self):
        for step, (function, when) in SAVE_STEPS.items():
            for number, code in FAILURES.items():
                with self.subTest(step=step, error=errno.errorcode[number]):
                    self.reset(OLD, doc())
                    before = self.files()
                    with fail(function, number, when):
                        outcome = self.store().update({"display.scale": 3.0})
                    self.assertEqual(outcome["status"], code)
                    self.assertEqual(outcome["preferences"]["values"], {"display.scale": 3.0})
                    self.assertEqual(outcome["actions"], [])
                    after = self.files()
                    after.pop(LOCK, None)
                    before.pop(LOCK, None)
                    self.assertEqual(after, before)
                    self.assertEqual(self.store().update({"display.scale": 3.0})["status"], "ok")
                    self.assertEqual(self.document()["values"], {"display.scale": 3.0})

    def test_failed_rotation_keeps_the_saved_change_and_the_older_copy(self):
        for number in FAILURES:
            with self.subTest(error=errno.errorcode[number]):
                self.reset(OLD, doc())
                older = self.saved(PREVIOUS)
                with fail("rename", number, lambda *a: a[1] == PREVIOUS):
                    outcome = self.store().update({"a": 1})
                self.assertEqual((outcome["status"], outcome["actions"]), ("ok", ["updated"]))
                self.assertIn("previous copy was not updated", outcome["message"])
                self.assertEqual(self.document()["values"]["a"], 1)
                self.assertEqual((self.saved(PREVIOUS), self.leftovers()), (older, []))

    def test_partial_write_on_a_full_disk(self):
        self.reset(OLD)
        before = self.saved()
        real, calls = os.write, [0]

        def write(handle, data):
            calls[0] += 1
            if calls[0] == 1:
                return real(handle, bytes(data)[:10])
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        with patch.object(preferences.os, "write", write):
            outcome = self.store().update({"a": 1})
        self.assertEqual((outcome["status"], calls[0]), ("storage-full", 2))
        self.assertEqual((self.saved(), self.leftovers()), (before, []))

    def test_first_use_on_refusing_storage(self):
        for number, code in FAILURES.items():
            for function in ("mkdir", "fsync"):
                with self.subTest(error=errno.errorcode[number], step=function):
                    shutil.rmtree(self.state, ignore_errors=True)
                    with fail(function, number):
                        outcome = self.store().ensure()
                    self.assertEqual(outcome["status"], code)
                    self.assertEqual(outcome["preferences"], {"applications": {}, "values": {}})
                    self.assertFalse((self.state / NAME).exists())
                    self.assertEqual(self.store().ensure()["status"], "ok")

    def test_failed_migration_save_keeps_the_original(self):
        self.reset(OLD)
        original = self.saved()
        store = self.store(schema=3, migrations=STEPS)
        with fail("write", errno.ENOSPC):
            outcome = store.ensure()
        self.assertEqual((outcome["status"], outcome["kept"]),
                         ("storage-full", ["preferences.json.schema-1"]))
        self.assertEqual(outcome["preferences"], preferences.view(MIGRATED))
        self.assertEqual(self.saved(), original)
        outcome = store.ensure()
        self.assertEqual((outcome["actions"], outcome["kept"]), (["migrated"], []))
        self.assertEqual(self.saved("preferences.json.schema-1"), original)

    def test_failed_folder_flush_reports_the_uncertain_save(self):
        self.reset(OLD)
        with fail("fsync", errno.EIO, lambda handle: stat.S_ISDIR(os.fstat(handle).st_mode)):
            outcome = self.store().update({"a": 1})
        self.assertEqual(outcome["status"], "failed")
        self.assertIn("Input/output error", outcome["message"])
        self.assertEqual(self.document()["values"]["a"], 1)
        self.assertEqual(self.store().ensure()["status"], "ok")

    def test_ensure_reports_storage_that_would_refuse_the_next_save(self):
        self.store().update({"a": 1})
        full = dict(f_flag=0, f_blocks=100, f_bavail=0, f_files=100, f_favail=10)
        cases = {"read-only": dict(full, f_flag=os.ST_RDONLY, f_bavail=50),
                 "storage-full": full,
                 "no inodes": dict(full, f_bavail=50, f_favail=0),
                 "ok": dict(full, f_blocks=0, f_files=0)}
        for label, fields in cases.items():
            with self.subTest(label), patch.object(preferences.os, "statvfs",
                                                   return_value=SimpleNamespace(**fields)):
                outcome = self.store().ensure()
                expected = {"no inodes": "storage-full"}.get(label, label)
                self.assertEqual(outcome["status"], expected)
                self.assertEqual(outcome["preferences"]["values"], {"a": 1})

    @unittest.skipIf(os.geteuid() == 0, "the root account ignores file permissions")
    def test_read_only_folder_permissions(self):
        store = self.store()
        store.update({"a": 1})
        before = self.files()
        os.chmod(self.state, 0o500)
        try:
            outcome = store.update({"a": 2})
            self.assertEqual(outcome["status"], "read-only")
            self.assertIn("Permission denied", outcome["message"])
            self.assertEqual(outcome["preferences"]["values"], {"a": 2})
            self.assertEqual(self.files(), before)
            self.assertEqual(store.read()["preferences"]["values"], {"a": 1})
        finally:
            os.chmod(self.state, 0o700)
        self.assertEqual(store.update({"a": 2})["status"], "ok")

    @unittest.skipIf(os.geteuid() == 0, "the root account ignores file permissions")
    def test_read_only_configuration_folder_on_first_use(self):
        original = mode(self.home / ".config")
        os.chmod(self.home / ".config", 0o500)
        try:
            outcome = self.store().ensure()
            self.assertEqual(outcome["status"], "read-only")
            self.assertFalse(self.state.exists())
        finally:
            os.chmod(self.home / ".config", original)
        self.assertEqual(self.store().ensure()["actions"], ["created"])


class ConcurrencyTests(Fixture):
    def test_parallel_writers_lose_no_update_and_readers_see_whole_documents(self):
        self.store().ensure()
        workers, rounds, children = 6, 12, []
        for worker in range(workers):
            pid = os.fork()
            if pid == 0:
                code = 1
                try:
                    store = self.store(wait=30)
                    for count in range(rounds):
                        app = "shared" if count % 2 else None
                        if store.update({f"w{worker}.r{count}": count}, app=app)["status"] != "ok":
                            break
                    else:
                        code = 0
                finally:
                    os._exit(code)
            children.append(pid)
        reads = 0
        while children:
            outcome = self.store().read()
            self.assertEqual((outcome["status"], outcome["pending"]), ("ok", []))
            reads += 1
            for pid in list(children):
                done, status = os.waitpid(pid, os.WNOHANG)
                if done:
                    self.assertEqual(status, 0)
                    children.remove(pid)
        document = self.document()
        self.assertEqual(len(document["values"]), workers * rounds // 2)
        self.assertEqual(len(document["applications"]["shared"]), workers * rounds // 2)
        self.assertEqual(self.leftovers(), [])
        self.assertGreater(reads, 0)

    def test_a_held_lock_reports_busy_without_waiting_forever(self):
        store = self.store()
        store.update({"a": 1})
        before = self.files()
        holder = os.open(self.state / LOCK, os.O_RDONLY)
        try:
            fcntl.flock(holder, fcntl.LOCK_EX)
            start = time.monotonic()
            outcome = self.store(wait=0.2).update({"a": 2})
            waited = time.monotonic() - start
            self.assertEqual(outcome["status"], "busy")
            self.assertEqual(outcome["preferences"]["values"], {"a": 2})
            self.assertTrue(0.15 <= waited < 5, waited)
            self.assertEqual(self.store(wait=0).ensure()["status"], "busy")
            self.assertEqual(self.store().read()["preferences"]["values"], {"a": 1})
            self.assertEqual(self.files(), before)
        finally:
            os.close(holder)
        self.assertEqual(self.store(wait=0).update({"a": 2})["status"], "ok")


class LinkTests(Fixture):
    def assert_refused(self, *outcomes):
        for outcome in outcomes:
            self.assertEqual(outcome["status"], "unsafe", outcome["message"])
            self.assertEqual(outcome["actions"], [])

    def test_linked_folder_is_refused(self):
        for target in ("Projects", "Projects/report.txt", "absent"):
            with self.subTest(target):
                self.state.symlink_to(self.home / target)
                self.mark()
                store = self.store()
                self.assert_refused(store.ensure(), store.update({"a": 1}), store.read())
                self.assertFalse((self.home / "absent").exists())
                self.state.unlink()

    def test_folder_that_is_a_file_is_refused(self):
        self.state.write_bytes(b"not a folder")
        self.assert_refused(self.store().ensure(), self.store().read())
        self.assertEqual(self.state.read_bytes(), b"not a folder")

    def test_linked_document_is_refused_and_left_in_place(self):
        project = self.home / "Projects/report.txt"
        for target in (project, self.home / "absent.json"):
            with self.subTest(target=target.name):
                self.reset(None)
                self.state.mkdir(mode=0o700)
                (self.state / NAME).symlink_to(target)
                store = self.store()
                self.assert_refused(store.read(), store.ensure(), store.update({"a": 1}))
                self.assertEqual(os.readlink(self.state / NAME), str(target))
                self.assertFalse((self.home / "absent.json").exists())

    def test_fifos_are_refused_without_blocking(self):
        def stuck(*_):
            raise TimeoutError("opening a FIFO blocked")
        previous = signal.signal(signal.SIGALRM, stuck)
        self.addCleanup(signal.signal, signal.SIGALRM, previous)
        for name in (NAME, LOCK):
            with self.subTest(name):
                self.reset(OLD if name == LOCK else None)
                self.state.mkdir(mode=0o700, exist_ok=True)
                os.mkfifo(self.state / name, 0o600)
                signal.setitimer(signal.ITIMER_REAL, 5, 5)  # Interrupt every blocked open.
                try:
                    self.assert_refused(self.store().ensure(), self.store().update({"a": 1}))
                    # Readers never take the lock.
                    shown = self.store().read()
                    self.assertEqual(shown["status"], "unsafe" if name == NAME else "ok")
                finally:
                    signal.setitimer(signal.ITIMER_REAL, 0)

    def test_linked_lock_is_refused(self):
        self.reset(OLD)
        (self.state / LOCK).symlink_to(self.home / "Projects/report.txt")
        self.assert_refused(self.store().ensure(), self.store().update({"a": 1}))

    def test_linked_previous_copy_is_replaced_not_followed(self):
        self.reset(OLD)
        (self.state / PREVIOUS).symlink_to(self.home / "Projects/report.txt")
        self.assertEqual(self.store().update({"a": 1})["status"], "ok")
        self.assertTrue(stat.S_ISREG(os.lstat(self.state / PREVIOUS).st_mode))
        self.assertEqual(self.document(PREVIOUS), OLD)

    def test_linked_previous_copy_is_not_used_for_repair(self):
        outside = self.home / "Projects/preferences.json"
        outside.write_bytes(raw(doc({"planted": True})))
        self.mark()
        self.reset(b"\0")
        (self.state / PREVIOUS).symlink_to(outside)
        shown = self.store().read()
        self.assertEqual(shown["pending"], ["quarantined", "created"])
        outcome = self.store().ensure()
        self.assertEqual(outcome["actions"], ["quarantined", "created"])
        self.assertEqual(self.document(), doc())

    def test_leftover_temporary_links_are_removed_without_following(self):
        self.reset(OLD)
        for number, target in enumerate(("Projects/report.txt", "Projects", "absent")):
            (self.state / f"preferences.json.tmp-{number:016x}").symlink_to(self.home / target)
        self.assertEqual(self.store().ensure()["actions"], ["cleaned"])
        self.assertEqual(self.listing(), [LOCK, NAME])
        self.assertFalse((self.home / "absent").exists())

    def test_previous_folder_is_left_alone(self):
        self.reset(OLD)
        (self.state / PREVIOUS / "inside").mkdir(parents=True)
        outcome = self.store().update({"a": 1})
        self.assertEqual(outcome["status"], "ok")
        self.assertIn("previous copy was not updated", outcome["message"])
        self.assertEqual(self.document()["values"]["a"], 1)
        self.assertEqual((os.listdir(self.state / PREVIOUS), self.leftovers()), (["inside"], []))

    def test_linked_configuration_folder_is_followed(self):
        # The parent may be a link the user made, such as a dotfiles checkout.
        shutil.move(self.home / ".config", self.home / "dotfiles")
        (self.home / ".config").symlink_to("dotfiles")
        self.mark(skip=("dotfiles/softwareos",))
        self.assertEqual(self.store().update({"a": 1})["status"], "ok")
        self.assertEqual(json.loads((self.home / "dotfiles/softwareos" / NAME).read_bytes()),
                         doc({"a": 1}))

    def test_folder_writable_by_others_is_refused(self):
        self.store().update({"a": 1})
        for permissions in (0o720, 0o702, 0o777):
            with self.subTest(oct(permissions)):
                os.chmod(self.state, permissions)
                self.assert_refused(self.store().read(), self.store().ensure())
        os.chmod(self.state, 0o750)
        self.assertEqual(self.store().update({"a": 2})["status"], "ok")

    def test_folder_owned_by_another_account_is_refused(self):
        self.store().update({"a": 1})
        before = self.files()
        with patch.object(preferences.os, "geteuid", return_value=os.geteuid() + 1):
            self.assert_refused(self.store(allow_root=False).ensure(),
                                self.store(allow_root=False).update({"a": 2}))
        self.assertEqual(self.files(), before)


class IndependenceTests(Fixture):
    def test_only_its_own_names_are_touched(self):
        store = self.store()
        store.ensure()  # Any lazy import happens before recording.
        shutil.rmtree(self.state)
        ids = application_ids()
        Audit.events = []
        try:
            store.read()
            store.ensure()
            for app in ids:
                store.update({"pinned": True}, app=app)
            store.update({"display.scale": 2.0})
            store.read()
            Audit.events, events = None, Audit.events
            self.put(b"\0")
            Audit.events = events
            store.ensure()
            store.update({"display.scale": None})
        finally:
            Audit.events, events = None, Audit.events
        self.assertTrue(events)
        allowed = {str(self.state.parent), str(self.state)}
        for event, args in events:
            self.assertIn(event, PATHS, (event, args))
            for index in PATHS[event]:
                path = args[index]
                self.assertTrue(isinstance(path, int) or path in allowed
                                or OWN.fullmatch(os.fsdecode(path)), (event, args))
        self.assertTrue(all(OWN.fullmatch(name) for name in self.listing()))


class CommandTests(Fixture):
    def run_command(self, *args, home=None, xdg=None):
        environment = {"HOME": str(home or self.home), "PATH": os.environ.get("PATH", "")}
        if xdg:
            environment["XDG_CONFIG_HOME"] = str(xdg)
        process = subprocess.run([sys.executable, "-I", "-B", str(MODULE), *args],
                                 capture_output=True, text=True, env=environment, timeout=60)
        return process.returncode, process.stdout, process.stderr

    def test_commands_and_exit_codes(self):
        code, out, err = self.run_command("ensure")
        self.assertEqual((code, json.loads(out)["actions"], err), (0, ["created"], ""))
        self.assertTrue((self.state / NAME).exists())
        self.assertEqual(self.run_command("set", "display.scale", "1.25")[0], 0)
        self.assertEqual(self.run_command("set", "--app=--app", "recent", '["a", "b"]')[0], 0)
        code, out, _ = self.run_command("get")
        self.assertEqual(json.loads(out)["preferences"],
                         {"applications": {"--app": {"recent": ["a", "b"]}},
                          "values": {"display.scale": 1.25}})
        self.assertEqual(self.run_command("unset", "--app=--app")[0], 0)
        self.assertEqual(self.run_command("unset", "display.scale")[0], 0)
        self.assertEqual(self.document(), doc())
        for args in (("set", "Bad", "1"), ("set", "a", "null"), ("set", "a", "{}"),
                     ("set", "a", "NaN"), ("set", "a", "'text'"), ("unset",),
                     ("set", "--app=", "a", "1")):
            with self.subTest(args):
                code, out, err = self.run_command(*args)
                self.assertEqual((code, json.loads(out)["status"]), (2, "invalid"))
                self.assertTrue(err.startswith("preferences: "))
        for args in (("--wait", "-1", "get"), ("--wait", "nan", "get"), ("--wait", "61", "get"),
                     ("frobnicate",), ()):
            with self.subTest(args):
                code, out, err = self.run_command(*args)
                self.assertEqual((code, out), (2, ""))
        self.assertEqual(self.document(), doc())

    def test_start_screen_gets_only_what_it_shows(self):
        screen = lambda: self.run_command("start-screen")
        self.assertEqual(screen(), (0, "", ""))
        self.assertTrue((self.state / NAME).exists())
        self.run_command("set", "selector.order", '"name"')
        for app, value in (("draw", "true"), ("chess", "true"), ("maps", "false"),
                           ("two words", "true"), ("line\nbreak", "true"), ("../up", "true")):
            self.run_command("set", "--app", app, "pinned", value)
        # An ID with other characters cannot be one of an application and never reaches a line.
        self.assertEqual(screen(), (0, "order name\npin chess\npin draw\n", ""))
        self.run_command("set", "selector.order", '"catalog"')
        self.assertNotIn("order", screen()[1])

    def test_start_screen_says_what_is_wrong(self):
        path = self.put(b"{")
        self.assertEqual(self.run_command("start-screen")[1],
                         "notice Damaged preferences kept for recovery.\n")
        path.write_bytes(raw(doc(schema=preferences.SCHEMA + 1)))
        code, out, _ = self.run_command("start-screen")
        self.assertEqual((code, out), (0, f"notice {preferences.NOTICES['newer-schema']}\n"))
        for status in set(preferences.EXIT) - {"ok"}:
            lines = list(preferences.start_screen(preferences.result(
                status, "", preferences.view(preferences.empty()))))
            self.assertEqual(len(lines), 1, status)
            self.assertRegex(lines[0], r"\Anotice [A-Z][ -~]+\.\Z")

    def test_default_location(self):
        self.run_command("set", "a", "1")
        self.assertEqual(self.document(), doc({"a": 1}))
        xdg = self.home / "xdg"
        self.mark(skip=(".config/softwareos", "xdg"))
        self.run_command("set", "a", "2", xdg=xdg)
        self.assertEqual(json.loads((xdg / "softwareos" / NAME).read_bytes()), doc({"a": 2}))
        self.run_command("set", "a", "3", xdg="relative")
        self.assertEqual(self.document(), doc({"a": 3}))

    def test_error_codes_reach_the_exit_status(self):
        self.reset(OLD)
        cases = {"read-only": fail("open", errno.EROFS, lambda *a: bool(TEMP.fullmatch(a[0]))),
                 "storage-full": fail("write", errno.ENOSPC),
                 "failed": fail("rename", errno.EIO)}
        for status, injection in cases.items():
            output, errors = io.StringIO(), io.StringIO()
            with self.subTest(status), injection, contextlib.redirect_stdout(output), \
                    contextlib.redirect_stderr(errors):
                code = preferences.main(["--dir", str(self.state), "set", "a", "1"])
            self.assertEqual((code, json.loads(output.getvalue())["status"]),
                             (preferences.EXIT[status], status))
            self.assertIn("preferences: cannot save the preferences", errors.getvalue())
        holder = os.open(self.state / LOCK, os.O_RDONLY)
        try:
            fcntl.flock(holder, fcntl.LOCK_EX)
            self.assertEqual(self.run_command("--wait", "0", "set", "a", "1")[0], 5)
        finally:
            os.close(holder)
        self.reset(doc(schema=2))
        self.assertEqual(self.run_command("ensure")[0], 6)
        self.reset(None)
        self.state.symlink_to(self.home / "Projects")
        self.mark()
        self.assertEqual(self.run_command("ensure")[0], 7)
        self.assertEqual(set(preferences.EXIT.values()), set(range(8)))


KERNEL = r"""
import json, os, subprocess, sys
sys.path.insert(0, sys.argv[1])
import preferences
root = sys.argv[2]
subprocess.run(["mount", "-t", "tmpfs", "-o", "size=128k,nr_inodes=32,mode=0700", "none", root],
               check=True)
home = os.path.join(root, "home")
os.mkdir(home, 0o700)
with open(os.path.join(home, "project.txt"), "wb") as stream:
    stream.write(b"work\n")
state = os.path.join(home, ".config", "softwareos")
store = preferences.Store(state, allow_root=True, wait=1)
saved = lambda: open(os.path.join(state, "preferences.json"), "rb").read()
log = {"created": store.ensure(), "first": store.update({"display.scale": 1.25})}
before = saved()
handle = os.open(os.path.join(root, "filler"), os.O_WRONLY | os.O_CREAT, 0o600)
try:
    while True:
        os.write(handle, b"\0" * 4096)
except OSError as error:
    log["fill"] = error.errno
os.close(handle)
log["full-update"] = store.update({"selector.order": ["b", "a"]})
log["full-ensure"] = store.ensure()
log["full-unchanged"] = saved() == before
log["full-listing"] = sorted(os.listdir(state))
os.unlink(os.path.join(root, "filler"))
log["freed-update"] = store.update({"selector.order": ["b", "a"]})
count = 0
try:
    while True:
        os.close(os.open(os.path.join(root, f"inode-{count}"), os.O_WRONLY | os.O_CREAT, 0o600))
        count += 1
except OSError as error:
    log["inodes"] = error.errno
before = saved()
log["inode-update"] = store.update({"selector.order": ["c"]})
log["inode-unchanged"] = saved() == before
for number in range(count):
    os.unlink(os.path.join(root, f"inode-{number}"))
subprocess.run(["mount", "--bind", root, root], check=True)
subprocess.run(["mount", "-o", "remount,bind,ro", root], check=True)
log["read-only-update"] = store.update({"selector.order": ["c"]})
log["read-only-ensure"] = store.ensure()
log["read-only-read"] = store.read()
log["read-only-first-use"] = preferences.Store(os.path.join(home, "other", "softwareos"),
                                               allow_root=True).ensure()
log["read-only-unchanged"] = saved() == before
subprocess.run(["umount", root], check=True)
log["writable-update"] = store.update({"selector.order": ["c"]})
log["project"] = open(os.path.join(home, "project.txt"), "rb").read().decode()
log["listing"] = sorted(os.listdir(state))
print(json.dumps(log))
"""


@unittest.skipUnless(shutil.which("unshare") and shutil.which("mount"), "needs util-linux")
class KernelTests(unittest.TestCase):
    """Real ENOSPC and EROFS from the kernel on a private tmpfs. Skipped where unavailable."""

    def test_full_and_read_only_tmpfs(self):
        namespace = ["unshare", "--user", "--map-root-user", "--mount"]
        with tempfile.TemporaryDirectory() as folder:
            mount = Path(folder, "mount")
            mount.mkdir()
            probe = subprocess.run(namespace + ["mount", "-t", "tmpfs", "-o", "size=4k", "none",
                                                str(mount)], capture_output=True)
            if probe.returncode:
                self.skipTest("unprivileged user and mount namespaces are unavailable")
            process = subprocess.run(namespace + [sys.executable, "-I", "-B", "-c", KERNEL,
                                                  str(MODULE.parent), str(mount)],
                                     capture_output=True, text=True, timeout=120)
            self.assertEqual(process.returncode, 0, process.stderr)
            self.assertEqual(os.listdir(mount), [])
        log = json.loads(process.stdout)
        status = {key: value["status"] for key, value in log.items() if isinstance(value, dict)}
        self.assertEqual(status, {
            "created": "ok", "first": "ok", "full-update": "storage-full",
            "full-ensure": "storage-full", "freed-update": "ok", "inode-update": "storage-full",
            "read-only-update": "read-only", "read-only-ensure": "read-only",
            "read-only-read": "ok", "read-only-first-use": "read-only", "writable-update": "ok"})
        self.assertEqual((log["fill"], log["inodes"]), (errno.ENOSPC, errno.ENOSPC))
        self.assertTrue(log["full-unchanged"] and log["inode-unchanged"]
                        and log["read-only-unchanged"])
        self.assertEqual(log["full-listing"], [LOCK, NAME, PREVIOUS])
        self.assertIn("No space left on device", log["full-update"]["message"])
        self.assertIn("Read-only file system", log["read-only-update"]["message"])
        self.assertEqual(log["full-update"]["preferences"]["values"],
                         {"display.scale": 1.25, "selector.order": ["b", "a"]})
        self.assertEqual(log["read-only-read"]["preferences"]["values"],
                         {"display.scale": 1.25, "selector.order": ["b", "a"]})
        self.assertEqual(log["writable-update"]["preferences"]["values"],
                         {"display.scale": 1.25, "selector.order": ["c"]})
        self.assertEqual((log["project"], log["listing"]), ("work\n", [LOCK, NAME, PREVIOUS]))


if __name__ == "__main__":
    unittest.main()

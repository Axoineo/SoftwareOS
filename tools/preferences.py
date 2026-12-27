# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Keep one user's SoftwareOS preferences intact through crashes, upgrades and full disks.

D03 user state for an ordinary account, using only the Python 3.11+ standard library. The
document is preferences.json in $XDG_CONFIG_HOME/softwareos, or in ~/.config/softwareos when
XDG_CONFIG_HOME is unset or relative. It holds explicit choices only, and callers keep their
own defaults. Application IDs are opaque keys. They are never parsed, looked up in a catalog
or used as file names.

Saves go to a new file that is flushed and renamed over the document under an exclusive
lock, so a crash leaves either the old or the new version. The replaced version stays as
preferences.json.previous. A damaged document is kept under a new name and replaced by the
previous copy or by empty preferences. A document from a newer schema is never changed.
Read-only or full storage, a busy lock and unsafe entries leave the saved files as they were
and return an error code with the preferences to use for the session.
"""

import argparse
import contextlib
import copy
from dataclasses import dataclass
import errno
import fcntl
import json
import math
import os
from pathlib import Path
import pwd
import re
import secrets
import stat
import sys
import time

FORMAT = "softwareos-preferences"
SCHEMA = 1
# MIGRATIONS[n] turns a schema n document into schema n + 1. Schema 1 is the first version.
MIGRATIONS = {}
FOLDER = "softwareos"
NAME = "preferences.json"
PREVIOUS = NAME + ".previous"
DAMAGED = NAME + ".damaged-"
ORIGINAL = NAME + ".schema-"
LOCK = "lock"
TEMP = re.compile(re.escape(NAME) + r"\.tmp-[0-9a-f]{16}")
KEY = re.compile(r"[a-z][a-z0-9-]*(?:\.[a-z][a-z0-9-]*)*")
MAX_BYTES = 256 * 1024
MAX_KEY = 64
MAX_ID = 128
MAX_TEXT = 4096
MAX_ITEMS = 256
MAX_INT = 2**53
MAX_WAIT = 60
EXIT = {"ok": 0, "failed": 1, "invalid": 2, "read-only": 3, "storage-full": 4, "busy": 5,
        "newer-schema": 6, "unsafe": 7}
REFUSED = {errno.EROFS: "read-only", errno.EACCES: "read-only", errno.EPERM: "read-only",
           errno.ENOSPC: "storage-full", errno.EDQUOT: "storage-full",
           errno.ELOOP: "unsafe", errno.ENOTDIR: "unsafe", errno.EISDIR: "unsafe"}
# Existing entries are opened without following links or waiting on a FIFO.
OPEN = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
# What the start screen says if the saved preferences cannot be used as they are
NOTICES = {"read-only": "Preferences are read-only. Changes last for this session.",
           "storage-full": "Storage full. Free space to save preferences.",
           "newer-schema": "Newer preferences detected. Saved settings will be preserved.",
           "unsafe": "Unsafe preference storage. Check ownership and permissions.",
           "busy": "Preferences busy. Using available settings."}
DONE = {"cleaned": "Removed temporary files left by an interrupted save.",
        "restored": "Restored the previous copy.", "created": "Created the preferences.",
        "migrated": "Migrated the preferences to schema {schema}.", "updated": "Saved the change."}


class StateError(Exception):
    """A failure with a stable code from EXIT. The saved document is left as it was."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class Damaged(Exception):
    """Saved bytes that are not a valid document of this or an older schema."""


@contextlib.contextmanager
def doing(action):
    """Report an OSError as a StateError that names the failed step."""
    try:
        yield
    except OSError as error:
        code = REFUSED.get(error.errno, "failed")
        raise StateError(code, f"cannot {action}: {error.strerror or error}") from None


def _text(value, limit):
    if not isinstance(value, str) or len(value) > limit:
        return False
    try:
        value.encode()
    except UnicodeEncodeError:  # A lone surrogate from a JSON escape cannot be saved.
        return False
    return True


def valid_key(key):
    return isinstance(key, str) and len(key) <= MAX_KEY and KEY.fullmatch(key) is not None


def valid_app(app):
    """Any non-empty string that can be saved. The catalog decides what IDs mean."""
    return isinstance(app, str) and app != "" and _text(app, MAX_ID)


def valid_value(value):
    if isinstance(value, bool):
        return True
    if isinstance(value, int):
        return -MAX_INT <= value <= MAX_INT
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, list):
        return len(value) <= MAX_ITEMS and all(_text(item, MAX_TEXT) for item in value)
    return _text(value, MAX_TEXT)


def valid_settings(settings):
    return isinstance(settings, dict) and all(
        valid_key(key) and valid_value(value) for key, value in settings.items())


def valid_preferences(values, applications):
    return valid_settings(values) and isinstance(applications, dict) and all(
        valid_app(app) and valid_settings(settings) for app, settings in applications.items())


def empty(schema=SCHEMA):
    return {"applications": {}, "format": FORMAT, "schema": schema, "values": {}}


def view(document):
    return {"applications": document["applications"], "values": document["values"]}


def encode(document):
    text = json.dumps(document, ensure_ascii=False, allow_nan=False, indent=2, sort_keys=True)
    return (text + "\n").encode()


def _pairs(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def _constant(name):
    raise ValueError(f"{name} is not a number")


def decode(text):
    """Parse strict JSON with no duplicate keys, NaN or infinity."""
    return json.loads(text, object_pairs_hook=_pairs, parse_constant=_constant)


def interpret(data, schema=SCHEMA, migrations=MIGRATIONS):
    """Return (kind, saved schema, document). Raise Damaged for unreadable bytes.

    kind is current, older (the document is migrated in memory) or newer (as saved).
    """
    try:
        document = decode(data.decode())
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise Damaged(f"not strict UTF-8 JSON, {type(error).__name__}") from None
    if not isinstance(document, dict) or document.get("format") != FORMAT:
        raise Damaged("not a SoftwareOS preferences document")
    found = document.get("schema")
    if type(found) is not int or found < 1:
        raise Damaged("schema is not a positive integer")
    if found > schema:
        return "newer", found, document
    version = found
    while version < schema:
        if version not in migrations:
            raise Damaged(f"no migration from schema {version}")
        try:
            document = migrations[version](copy.deepcopy(document))
        except Exception as error:  # A step that rejects one document must not stop a session.
            raise Damaged(f"migration from schema {version} failed, {type(error).__name__}") \
                from None
        version += 1
        if not isinstance(document, dict) or document.get("schema") != version:
            raise Damaged(f"migration to schema {version} returned another schema")
    oldest = document.get("readable_by", version)
    if set(document) - {"applications", "format", "readable_by", "schema", "values"} \
            or document.get("format") != FORMAT \
            or type(oldest) is not int or not 1 <= oldest <= version \
            or not valid_preferences(document.get("values"), document.get("applications")):
        raise Damaged(f"does not match schema {version}")
    return ("current" if found == schema else "older"), found, document


def newer_view(document, schema=SCHEMA):
    """The preferences of a newer document whose readable_by allows this schema, else None."""
    oldest = document.get("readable_by", document["schema"])
    values, applications = document.get("values"), document.get("applications")
    if type(oldest) is int and 1 <= oldest <= schema and valid_preferences(values, applications):
        return {"applications": applications, "values": values}
    return None


def apply(preferences, values, app, forget):
    """Return a copy of {applications, values} with one change. None removes a key."""
    result = copy.deepcopy(preferences)
    applications = result["applications"]
    if app is None:
        target = result["values"]
    elif forget:
        applications.pop(app, None)
        return result
    else:
        target = applications.setdefault(app, {})
    for key, value in values.items():
        if value is None:
            target.pop(key, None)
        else:
            target[key] = value
    if app is not None and not target:
        applications.pop(app, None)
    return result


def check_change(values, app, forget):
    """Return why a requested change is invalid, or None."""
    if app is not None and not valid_app(app):
        return f"an application ID must be 1 to {MAX_ID} characters of valid Unicode"
    if forget and (app is None or values):
        return "give one key, or an application ID alone to remove all of its values"
    if not forget and not values:
        return "no change was given"
    for key, value in values.items():
        if not valid_key(key):
            return (f"invalid key {key!r}: use at most {MAX_KEY} lowercase letters, digits, "
                    "hyphens and dots")
        if value is not None and not valid_value(value):
            return (f"invalid value for {key}: use true, false, an integer, a finite number, "
                    f"text of at most {MAX_TEXT} characters or a list of at most {MAX_ITEMS} "
                    "texts")
    return None


def result(status, message, preferences, *, actions=(), pending=(), kept=(), schema=None):
    return {"status": status, "message": message, "schema": schema, "actions": list(actions),
            "pending": list(pending), "kept": [name for name in kept if name],
            "preferences": preferences}


def default_directory(environ=None):
    """$XDG_CONFIG_HOME/softwareos, or ~/.config/softwareos if that is unset or relative."""
    environ = os.environ if environ is None else environ
    base = environ.get("XDG_CONFIG_HOME", "")
    if not os.path.isabs(base):
        home = environ.get("HOME", "")
        if not os.path.isabs(home):
            try:
                home = pwd.getpwuid(os.geteuid()).pw_dir
            except KeyError:
                home = ""
        if not os.path.isabs(home):
            raise StateError("failed", "the home folder is unknown")
        base = os.path.join(home, ".config")
    return Path(base, FOLDER)


@dataclass
class Saved:
    data: bytes
    info: os.stat_result
    kind: str = "damaged"  # current, older, newer or damaged
    schema: int | None = None
    document: dict | None = None
    reason: str = ""


@dataclass
class Plan:
    """What ensure would do. document is None when a newer schema owns the file."""
    document: dict | None
    actions: list
    main: Saved | None
    message: str
    shown: dict | None = None

    def preferences(self):
        if self.document is not None:
            return view(self.document)
        return self.shown or view(empty())


def _managed_file(handle, name):
    info = os.fstat(handle)
    if not stat.S_ISREG(info.st_mode):
        raise StateError("unsafe", f"{name} is not a regular file")
    if info.st_uid != os.geteuid() or info.st_mode & 0o022:
        raise StateError("unsafe", f"{name} must belong to this account and be writable only by it")
    return info


def _read(fd, name):
    """Read one regular file in the folder without following a link. None if absent."""
    with doing(f"read {name}"):
        try:
            if not stat.S_ISREG(os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode):
                raise StateError("unsafe", f"{name} is not a regular file")
            handle = os.open(name, OPEN, dir_fd=fd)
        except FileNotFoundError:
            return None
        try:
            info = _managed_file(handle, name)
            chunks, size = [], 0
            while size <= MAX_BYTES:
                chunk = os.read(handle, 65536)
                if not chunk:
                    break
                chunks.append(chunk)
                size += len(chunk)
        finally:
            os.close(handle)
    return b"".join(chunks), info


class Store:
    """The preferences of the account running this process, in one private folder."""

    def __init__(self, directory=None, *, schema=SCHEMA, migrations=None, wait=5.0,
                 allow_root=False):
        directory = default_directory() if directory is None else directory
        self.directory = Path(os.path.abspath(directory))
        if not self.directory.name:
            raise StateError("invalid", "the preferences folder cannot be the root folder")
        self.schema = schema
        self.migrations = MIGRATIONS if migrations is None else migrations
        self.wait = wait
        self.allow_root = allow_root

    def read(self):
        """Show the saved preferences and what ensure would change. Never writes."""
        try:
            fd = self._open(create=False)
            if fd is None:
                return result("ok", "No preferences are saved yet.", view(empty()),
                              pending=["created"])
            try:
                plan = self._plan(fd)
            finally:
                os.close(fd)
        except StateError as error:
            return result(error.code, str(error), view(empty()))
        return result("ok" if plan.document is not None else "newer-schema", plan.message,
                      plan.preferences(), pending=plan.actions,
                      schema=plan.main.schema if plan.main else None)

    def ensure(self):
        """Create, migrate or repair the saved preferences. Safe to repeat."""
        return self._run(None)

    def update(self, values=None, *, app=None, forget=False):
        """Save top-level values, or one application's values. None removes a key.

        With an app, forget=True and no values removes everything saved for that app.
        """
        values = dict(values or {})
        problem = check_change(values, app, forget)
        if problem:
            return result("invalid", problem, self.read()["preferences"])
        return self._run((values, app, forget))

    def _run(self, change):
        done, kept, plan, document, note = [], [], None, None, ""
        try:
            fd = self._open(create=True)
            try:
                lock = self._lock(fd)
                try:
                    plan = self._plan(fd)
                    if plan.document is None:
                        raise StateError("newer-schema", plan.message)
                    if self._clean(fd):
                        done.append("cleaned")
                    main = plan.main
                    if "quarantined" in plan.actions:
                        kept.append(self._quarantine(fd, main))
                        done.append("quarantined")
                    if "migrated" in plan.actions:
                        kept.append(self._keep(fd, main.schema))
                    document = plan.document
                    if change:
                        document = {**document, **apply(view(document), *change)}
                    data = encode(document)
                    writes = [action for action in plan.actions if action != "quarantined"]
                    if change and data != encode(plan.document):
                        writes.append("updated")
                    if writes:
                        if len(data) > MAX_BYTES:
                            raise StateError("invalid", "the preferences would exceed 256 KiB")
                        note = self._replace(fd, data,
                                             rotate=main is not None and main.kind != "damaged")
                        done += writes
                    elif not change:
                        self._check_space(fd)
                finally:
                    os.close(lock)
            finally:
                os.close(fd)
        except StateError as error:
            plan = plan or self._peek()
            shown = plan.preferences() if plan else view(empty())
            if change:
                shown = apply(shown, *change)
            return result(error.code, str(error), shown, actions=done, kept=kept,
                          schema=plan.main.schema if plan and plan.main else None)
        notes = [DONE[action].format(schema=self.schema) for action in done
                 if action in DONE]
        if "quarantined" in done:
            notes.insert(done.index("quarantined"),
                         f"Kept damaged preferences ({plan.main.reason}) as {kept[0]}.")
        message = " ".join(notes) or ("The change was already saved." if change
                                      else "The preferences are current.")
        return result("ok", message + note, view(document), actions=done, kept=kept,
                      schema=self.schema)

    def _open(self, create):
        """Open the private folder, creating it and its parent when asked. None if absent.

        The parent may be reached through links the user made. The folder itself must be a
        real directory that belongs to this account and that nobody else can write.
        """
        if os.geteuid() == 0 and not self.allow_root:
            raise StateError("unsafe", "run as the account that owns the preferences, not root")
        parent, name = os.fspath(self.directory.parent), self.directory.name
        with doing(f"open {self.directory}"):
            try:
                if create and not os.path.isdir(parent):
                    with contextlib.suppress(FileExistsError):  # Another first use won.
                        os.mkdir(parent, 0o700)
                base = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
            except FileNotFoundError:
                if create:
                    raise
                return None
            try:
                if create:
                    try:
                        os.mkdir(name, 0o700, dir_fd=base)
                        os.fsync(base)
                    except FileExistsError:
                        pass
                fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                             dir_fd=base)
            except FileNotFoundError:
                if create:
                    raise
                return None
            except OSError as error:
                if error.errno in (errno.ELOOP, errno.ENOTDIR):
                    raise StateError("unsafe", f"{self.directory} is not a directory. "
                                     "Links are not followed.") from None
                raise
            finally:
                os.close(base)
        info = os.fstat(fd)
        if info.st_uid != os.geteuid() or info.st_mode & 0o022:
            os.close(fd)
            raise StateError("unsafe", f"{self.directory} must belong to this account and "
                             "be writable only by it")
        return fd

    def _peek(self):
        """The plan a reader would see now, or None."""
        try:
            fd = self._open(create=False)
            if fd is None:
                return None
            try:
                return self._plan(fd)
            finally:
                os.close(fd)
        except StateError:
            return None

    def _examine(self, fd, name):
        loaded = _read(fd, name)
        if loaded is None:
            return None
        saved = Saved(*loaded)
        if len(saved.data) > MAX_BYTES:
            saved.reason = "larger than 256 KiB"
            return saved
        try:
            saved.kind, saved.schema, saved.document = interpret(
                saved.data, self.schema, self.migrations)
        except Damaged as error:
            saved.reason = str(error)
        return saved

    def _plan(self, fd):
        """Decide what ensure must do, without writing."""
        main = self._examine(fd, NAME)
        if main is None:
            return Plan(empty(self.schema), ["created"], None, "No preferences are saved yet.")
        if main.kind == "newer":
            shown = newer_view(main.document, self.schema)
            access = "shown read-only" if shown else "unreadable by this version"
            return Plan(None, [], main, f"A newer SoftwareOS saved these preferences with "
                        f"schema {main.schema}. They stay unchanged and are {access}.", shown)
        if main.kind == "current":
            return Plan(main.document, [], main, "The preferences are current.")
        if main.kind == "older":
            return Plan(main.document, ["migrated"], main, f"The preferences use schema "
                        f"{main.schema} and need migration to schema {self.schema}.")
        try:
            previous = self._examine(fd, PREVIOUS)
        except StateError:
            previous = None
        message = f"The saved preferences are damaged ({main.reason})."
        if previous is not None and previous.kind in ("current", "older"):
            return Plan(previous.document, ["quarantined", "restored"], main,
                        message + " The previous copy can replace them.")
        return Plan(empty(self.schema), ["quarantined", "created"], main,
                    message + " No usable previous copy exists.")

    def _lock(self, fd):
        """Take the writer lock. The kernel releases it if the process dies."""
        with doing("open the lock file"):
            lock = os.open(LOCK, OPEN | os.O_CREAT, 0o600, dir_fd=fd)
        try:
            _managed_file(lock, LOCK)
            deadline = time.monotonic() + self.wait
            while True:
                try:
                    with doing("lock the preferences"):
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    return lock
                except StateError as error:
                    if not isinstance(error.__context__, BlockingIOError):
                        raise
                if time.monotonic() >= deadline:
                    raise StateError("busy", "another process is saving the preferences")
                time.sleep(0.02)
        except BaseException:
            os.close(lock)
            raise

    def _clean(self, fd):
        """Remove temporary files left by a killed writer. Only the lock holder writes."""
        removed = False
        with doing("remove unfinished temporary files"):
            for name in os.listdir(fd):
                if TEMP.fullmatch(name):
                    mode = os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode
                    if stat.S_ISREG(mode) or stat.S_ISLNK(mode):
                        os.unlink(name, dir_fd=fd)
                        removed = True
        return removed

    def _quarantine(self, fd, main):
        """Keep the damaged bytes under a new name that survives the replacement."""
        with doing("keep the damaged preferences"):
            for name in os.listdir(fd):
                if name.startswith(DAMAGED):
                    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                    if (info.st_dev, info.st_ino) == (main.info.st_dev, main.info.st_ino):
                        return name  # An interrupted repair already kept this file.
            stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
            for count in range(1, 1000):
                name = DAMAGED + stamp + (f"-{count}" if count > 1 else "")
                try:
                    os.link(NAME, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
                    return name
                except FileExistsError:
                    continue
        raise StateError("failed", "too many damaged copies were kept in one second")

    def _keep(self, fd, schema):
        """Keep the document as it was before its first migration from this schema."""
        name = f"{ORIGINAL}{schema}"
        with doing("keep the original preferences"):
            try:
                os.link(NAME, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
            except FileExistsError:
                return None
        return name

    def _replace(self, fd, data, rotate):
        """Write and flush a new file, rename it over the document, then keep the old one.

        Until the rename nothing visible changes. The old version is held by a temporary
        link and becomes the previous copy afterwards, so the two never share an inode.
        Returns a note if only the previous copy could not be updated.
        """
        name = f"{NAME}.tmp-{secrets.token_hex(8)}"
        backup = f"{NAME}.tmp-{secrets.token_hex(8)}"
        temporary, note = [], ""
        try:
            with doing("save the preferences"):
                handle = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                                 | os.O_CLOEXEC, 0o600, dir_fd=fd)
                temporary.append(name)
                try:
                    remaining = memoryview(data)
                    while remaining:
                        remaining = remaining[os.write(handle, remaining):]
                    os.fsync(handle)
                finally:
                    os.close(handle)
                if rotate:
                    os.link(NAME, backup, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
                    temporary.append(backup)
                os.rename(name, NAME, src_dir_fd=fd, dst_dir_fd=fd)
                temporary.remove(name)
            if rotate:
                try:
                    os.rename(backup, PREVIOUS, src_dir_fd=fd, dst_dir_fd=fd)
                    temporary.remove(backup)
                except OSError as error:
                    note = f" The previous copy was not updated: {error.strerror or error}."
            with doing("flush the preferences folder"):
                os.fsync(fd)
        finally:
            for leftover in temporary:
                with contextlib.suppress(OSError):
                    os.unlink(leftover, dir_fd=fd)
        return note

    def _check_space(self, fd):
        """Report storage that would refuse the next save, without writing to it."""
        with doing("check the preferences storage"):
            info = os.statvfs(fd)
        if info.f_flag & os.ST_RDONLY:
            raise StateError("read-only", "the preferences storage is mounted read-only")
        if (info.f_blocks and not info.f_bavail) or (info.f_files and not info.f_favail):
            raise StateError("storage-full", "the preferences storage has no free space")


def start_screen(outcome):
    """What the start screen needs, as lines that begin with order, pin or notice."""
    preferences = outcome["preferences"]
    if preferences["values"].get("selector.order") == "name":
        yield "order name"
    for app, settings in sorted(preferences["applications"].items()):
        if settings.get("pinned") is True and re.fullmatch(r"[A-Za-z0-9._-]+", app):
            yield f"pin {app}"
    if "quarantined" in outcome["actions"]:
        yield "notice Damaged preferences kept for recovery."
    if outcome["status"] != "ok":
        yield "notice " + NOTICES.get(outcome["status"], "Could not save preferences.")


def _seconds(text):
    value = float(text)
    if not 0 <= value <= MAX_WAIT:
        raise argparse.ArgumentTypeError(f"must be between 0 and {MAX_WAIT} seconds")
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(prog="preferences.py", description=__doc__.split("\n")[0])
    parser.add_argument("--dir", help="private folder, default $XDG_CONFIG_HOME/softwareos "
                        "or ~/.config/softwareos")
    parser.add_argument("--wait", type=_seconds, default=5.0,
                        help=f"seconds to wait for another writer, 0 to {MAX_WAIT}")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("get", help="print the saved preferences and pending repairs")
    commands.add_parser("ensure", help="create, migrate or repair the saved preferences")
    commands.add_parser("start-screen", help="the same, but print only what the start screen needs")
    change = commands.add_parser("set", help="save one value")
    change.add_argument("--app", help="opaque application ID that owns the value")
    change.add_argument("key")
    change.add_argument("value", help='JSON: true, 3, 1.5, "text" or ["a", "b"]')
    remove = commands.add_parser("unset", help="remove a value, or all values of --app")
    remove.add_argument("--app", help="opaque application ID")
    remove.add_argument("key", nargs="?")
    args = parser.parse_args(argv)
    try:
        store = Store(args.dir, wait=args.wait)
    except StateError as error:
        outcome = result(error.code, str(error), view(empty()))
    else:
        if args.command == "get":
            outcome = store.read()
        elif args.command in ("ensure", "start-screen"):
            outcome = store.ensure()
        elif args.command == "set":
            try:
                value = decode(args.value)
            except (ValueError, RecursionError):
                value = None
            if value is None:
                outcome = result("invalid", 'the value must be JSON: true, 3, 1.5, "text" or '
                                 '["a", "b"]', store.read()["preferences"])
            else:
                outcome = store.update({args.key: value}, app=args.app)
        else:
            outcome = store.update({} if args.key is None else {args.key: None}, app=args.app,
                                   forget=args.key is None)
    if args.command == "start-screen":
        for line in start_screen(outcome):
            print(line)
        return 0
    print(json.dumps(outcome, sort_keys=True))
    if outcome["status"] != "ok":
        print(f"preferences: {outcome['message']}", file=sys.stderr)
    return EXIT[outcome["status"]]


if __name__ == "__main__":
    sys.exit(main())

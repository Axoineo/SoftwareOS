# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Compare saved package inventories with each other and with the lock, offline.

    python3 -I -B tools/compare_inventory.py --lock ARTIFACTS/arch-x86_64.json \\
        live=ARTIFACTS/pkglist.x86_64.txt installed=SAVED/packages \\
        [--build out/d01/build-XXXX/build.json] [--sums ARTIFACTS/SHA256SUMS] [--json]

Each inventory is LABEL=PATH. A regular file is a package list with one "name version" line per
package, as B02 saves in pkglist.x86_64.txt and every system has in usr/share/softwareos/packages.
A folder is an unpacked database.tar.zst of a build: the folder holding local/, or local/ itself.
Each local/NAME-VERSION/desc gives %NAME% and %VERSION%. The lock's live packages are the
reference when --lock is given, otherwise the first inventory is. With the lock, the inventories
are also compared with each other.

--build names a D01 or D03 build.json. With --lock its lock digest must be the lock's. With
--sums, B02's SHA256SUMS must list its ISO digest. Every given inventory file or lock whose file
name SHA256SUMS lists must have the listed digest.

All inputs are untrusted. Files are opened read-only, without following symbolic links inside a
database or at the end of a path, up to fixed sizes. Nothing is mounted, extracted, executed or
written. Exit status:

    0  MATCH       every inventory has exactly the reference's names and versions
    1  DIFFERENT   names or versions differ, or the build record or checksums do not link
    1  INVALID     an inventory, lock, build record or checksum file is malformed
    2              invalid options
    3  UNREADABLE  an input is missing, unreadable, oversized or not the expected kind

Order never matters. A list that is not sorted by name gets a note. Output holds only labels,
line numbers, counts, fixed text, and package names and versions that match Arch's rules.

From Python, compare(inventories, lock=None, build=None, sums=None) takes {label: path} and
paths and returns a result without raising for bad input. render(result) gives text lines,
as_json(result) a JSON-ready dict and EXIT[result["verdict"]] the exit status.
"""

import argparse
import errno
import hashlib
import json
import os
import re
import stat
import sys

FILE_LIMIT = 8 * 2**20  # A package list, lock or record. The real lock is about 260 KiB.
DESC_LIMIT = 1 * 2**20
ENTRY_LIMIT = 20000
SHOWN = 50  # Rows printed per inventory and kind of difference
EXIT = {"MATCH": 0, "DIFFERENT": 1, "INVALID": 1, "UNREADABLE": 3}
NAME = re.compile(r"[a-z0-9@_+][a-z0-9@._+-]{0,127}")
VERSION = re.compile(r"(?:[0-9]{1,10}:)?[A-Za-z0-9._+~]{1,128}-[0-9]{1,10}(?:\.[0-9]{1,10})?")
FOLDER = re.compile(r"[A-Za-z0-9@._+~:-]{1,300}")  # A database folder name safe to print
LABEL = re.compile(r"[A-Za-z][A-Za-z0-9._-]{0,31}")
SHA256 = re.compile(r"[0-9a-f]{64}")
SUMS_LINE = re.compile(r"([0-9a-f]{64})  ([A-Za-z0-9._+-]{1,255})")
DESC_KEY = re.compile(r"%[A-Z0-9]{1,32}%")

# Every reason has a fixed kind and message. Messages never include input text.
REASONS = {
    "path-missing": ("unreadable", "The path does not exist."),
    "path-unreadable": ("unreadable", "The path cannot be opened or read."),
    "not-regular-file": ("unreadable", "The path is a symbolic link or not a regular file "
                         "or folder."),
    "too-large": ("unreadable", "The file is larger than the fixed limit."),
    "not-utf8": ("unreadable", "The file is not UTF-8 text."),
    "not-a-database": ("unreadable", "The folder holds no pacman local/ database."),
    "too-many-entries": ("unreadable", "The inventory has more than 20000 entries."),
    "invalid-json": ("unreadable", "The file is not one JSON object without repeated keys."),
    "malformed-entry": ("invalid", "An entry is not one package name and version."),
    "duplicate-entry": ("invalid", "The same package and version is listed more than once."),
    "duplicate-name": ("invalid", "A package name is listed with more than one version."),
    "entry-name-mismatch": ("invalid", "A database folder name differs from its desc file."),
    "unsafe-entry": ("invalid", "A database entry is a symbolic link or special file."),
    "empty-inventory": ("invalid", "The inventory lists no packages."),
    "lock-malformed": ("invalid", "A lock entry lacks a valid name, version or live flag, or "
                       "repeats a name."),
    "build-malformed": ("invalid", "The build record lacks valid lock and ISO digests."),
    "sums-malformed": ("invalid", "A SHA256SUMS line is not a digest, two spaces and a "
                       "unique file name."),
    "missing": ("difference", "A reference package is absent."),
    "extra": ("difference", "A package is not in the reference."),
    "version-drift": ("difference", "A package has another version than the reference."),
    "build-only-package": ("difference", "A package the lock keeps out of the live image is "
                           "present."),
    "lock-digest-differs": ("difference", "The build record names another lock."),
    "iso-not-in-sums": ("difference", "SHA256SUMS does not list the build record's ISO."),
    "digest-mismatch": ("difference", "A file differs from its SHA256SUMS digest."),
    "order-differs": ("note", "The package list is not sorted by name. Order does not affect "
                      "the result."),
    "lock-not-given": ("note", "No lock was given, so the first inventory is the reference."),
    "sums-unused": ("note", "SHA256SUMS lists none of the given files."),
}
KINDS = ("unreadable", "invalid", "difference", "note")
DIFFERENCES = ("missing", "extra", "build-only-package", "version-drift")


class Unreadable(Exception):
    """The argument is a reason code."""


def lstat(path, dir_fd=None):
    try:
        return os.stat(path, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        raise Unreadable("path-missing") from None
    except OSError:
        raise Unreadable("path-unreadable") from None


def read_file(path, limit=FILE_LIMIT, dir_fd=None):
    """Return the bytes of a regular file. Links, devices and pipes are never opened."""
    if not stat.S_ISREG(lstat(path, dir_fd).st_mode):
        raise Unreadable("not-regular-file")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC,
                     dir_fd=dir_fd)
    except FileNotFoundError:
        raise Unreadable("path-missing") from None
    except OSError as error:
        raise Unreadable("not-regular-file" if error.errno == errno.ELOOP
                         else "path-unreadable") from None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise Unreadable("not-regular-file")
        if info.st_size > limit:
            raise Unreadable("too-large")
        chunks, size = [], 0
        while size <= limit:
            chunk = os.read(fd, min(65536, limit + 1 - size))
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
    except OSError:
        raise Unreadable("path-unreadable") from None
    finally:
        os.close(fd)
    if size > limit:
        raise Unreadable("too-large")
    return b"".join(chunks)


def decode(data):
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise Unreadable("not-utf8") from None


def open_folder(path, dir_fd=None):
    try:
        return os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                       dir_fd=dir_fd)
    except FileNotFoundError:
        raise Unreadable("path-missing") from None
    except OSError as error:
        raise Unreadable("not-regular-file" if error.errno in (errno.ELOOP, errno.ENOTDIR)
                         else "path-unreadable") from None


class Inventory:
    def __init__(self, label, kind):
        self.label, self.kind = label, kind
        self.entries, self.order, self.problems = {}, [], []  # problems: (code, where)
        self.sha256 = None  # Of the file, for SHA256SUMS. None for a database.

    def problem(self, code, where=None):
        if (code, where) not in self.problems:
            self.problems.append((code, where))

    def add(self, name, version, where):
        if not (NAME.fullmatch(name) and VERSION.fullmatch(version)):
            self.problem("malformed-entry", where)
        elif name in self.entries:
            self.problem("duplicate-entry" if self.entries[name] == version else
                         "duplicate-name", name)
        else:
            self.entries[name] = version
            self.order.append(name)


def parse_list(label, data):
    """A package list: one "name version" per line, LF line endings, no blank lines."""
    result = Inventory(label, "pkglist")
    result.sha256 = hashlib.sha256(data).hexdigest()
    lines = decode(data).split("\n")
    if lines[-1] == "":
        lines.pop()  # The final newline
    if len(lines) > ENTRY_LIMIT:
        raise Unreadable("too-many-entries")
    for number, line in enumerate(lines, 1):
        parts = line.split(" ")
        if len(parts) == 2:
            result.add(parts[0], parts[1], f"line {number}")
        else:
            result.problem("malformed-entry", f"line {number}")
    if result.order != sorted(result.order):
        result.problem("order-differs")
    return result


def parse_desc(text):
    """Return {key: [values]} for a pacman desc file, or None if it is malformed."""
    fields = {}
    for block in text.strip("\n").split("\n\n"):
        key, *values = block.split("\n")
        if not DESC_KEY.fullmatch(key) or key in fields:
            return None
        fields[key] = values
    return fields


def read_entry(result, local, name):
    """Add the package in local/NAME/desc to result, or a problem."""
    where = name if FOLDER.fullmatch(name) else None
    try:
        if not stat.S_ISDIR(lstat(name, local).st_mode):
            result.problem("unsafe-entry", where)
            return
        folder = open_folder(name, local)
    except Unreadable:
        result.problem("unsafe-entry", where)
        return
    try:
        fields = parse_desc(decode(read_file("desc", DESC_LIMIT, folder)))
    except Unreadable as error:
        result.problem("unsafe-entry" if error.args[0] == "not-regular-file"
                       else "malformed-entry", where)
        return
    finally:
        os.close(folder)
    if fields is None or len(fields.get("%NAME%", ())) != 1 or \
            len(fields.get("%VERSION%", ())) != 1:
        result.problem("malformed-entry", where)
        return
    (package,), (version,) = fields["%NAME%"], fields["%VERSION%"]
    if name != f"{package}-{version}":
        result.problem("entry-name-mismatch", where)
        return
    result.add(package, version, where)


def parse_database(label, path):
    """A pacman local database: local/NAME-VERSION/desc for every installed package."""
    result = Inventory(label, "pacman-db")
    top = open_folder(path)
    local = None
    try:
        try:
            local = open_folder("local", top)
        except Unreadable as error:
            if error.args[0] != "path-missing" or \
                    os.path.basename(os.path.normpath(path)) != "local":
                raise Unreadable("not-a-database") from None
            local, top = top, None
        try:
            names = []
            with os.scandir(local) as found:
                for entry in found:
                    names.append(entry.name)
                    if len(names) > ENTRY_LIMIT + 1:
                        raise Unreadable("too-many-entries")
        except OSError:
            raise Unreadable("path-unreadable") from None
        names = sorted(name for name in names if name != "ALPM_DB_VERSION")
        if not names:
            raise Unreadable("not-a-database")
        for name in names:
            read_entry(result, local, name)
    finally:
        for fd in (local, top):
            if fd is not None:
                os.close(fd)
    return result


def load_inventory(label, path):
    if stat.S_ISDIR(lstat(path).st_mode):
        return parse_database(label, path)
    return parse_list(label, read_file(path))


class DuplicateKey(ValueError):
    pass


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise DuplicateKey(key)
        result[key] = value
    return result


def no_constant(name):
    raise ValueError(name)


def parse_json(data):
    try:
        value = json.loads(decode(data), object_pairs_hook=unique, parse_constant=no_constant)
    except (ValueError, RecursionError):
        raise Unreadable("invalid-json") from None
    if not isinstance(value, dict):
        raise Unreadable("invalid-json")
    return value


class Lock:
    def __init__(self, path):
        data = read_file(path)
        self.sha256 = hashlib.sha256(data).hexdigest()
        # test holds what only the private test image has. Older locks do not tell them apart.
        self.live, self.test, self.build_only, self.problems = {}, {}, set(), []
        packages = parse_json(data).get("packages")
        if not isinstance(packages, list):
            packages = []
        for index, package in enumerate(packages):
            if not isinstance(package, dict) or not isinstance(package.get("name"), str) or \
                    not isinstance(package.get("version"), str) or \
                    not isinstance(package.get("live"), bool) or \
                    not isinstance(package.get("test", False), bool) or \
                    not NAME.fullmatch(package["name"]) or \
                    not VERSION.fullmatch(package["version"]):
                self.problems.append(("lock-malformed", f"package {index + 1}"))
            elif package["name"] in self.live.keys() | self.test.keys() | self.build_only:
                self.problems.append(("lock-malformed", package["name"]))
            elif package["live"]:
                self.live[package["name"]] = package["version"]
            elif package.get("test"):
                self.test[package["name"]] = package["version"]
            else:
                self.build_only.add(package["name"])
        if not self.live:
            self.problems.append(("lock-malformed", "packages"))

    def image(self, entries):
        """The packages of the image that has these entries, the public or the test image."""
        return self.live | self.test if self.test.keys() & entries.keys() else self.live


def differences(entries, reference, build_only=frozenset()):
    """Return sorted (code, name, version, reference version) rows."""
    rows = [("missing", name, None, reference[name])
            for name in sorted(set(reference) - set(entries))]
    rows += [("build-only-package" if name in build_only else "extra", name, entries[name], None)
             for name in sorted(set(entries) - set(reference))]
    rows += [("version-drift", name, entries[name], reference[name])
             for name in sorted(set(entries) & set(reference)) if entries[name] != reference[name]]
    return rows


def parse_sums(data):
    """Return ({file name: digest}, problems) for a sha256sum listing in text mode."""
    lines = decode(data).split("\n")
    if lines[-1] == "":
        lines.pop()
    listed, problems = {}, []
    for number, line in enumerate(lines, 1):
        match = SUMS_LINE.fullmatch(line)
        if not match or match[2] in listed:
            problems.append(("sums-malformed", f"line {number}"))
        else:
            listed[match[2]] = match[1]
    if not lines:
        problems.append(("sums-malformed", "line 1"))
    return listed, problems


def link(result, files, lock, build, sums):
    """Check that the build record and SHA256SUMS name the given lock, ISO and files."""
    iso = None
    if build:
        try:
            record = parse_json(read_file(build))
        except Unreadable as error:
            result["unreadable"].append((error.args[0], "build"))
        else:
            locked, iso = record.get("lock_sha256"), record.get("iso_sha256")
            if not all(isinstance(value, str) and SHA256.fullmatch(value)
                       for value in (locked, iso)):
                result["links"].append(("build-malformed", "build"))
                iso = None
            elif lock and locked != lock.sha256:
                result["links"].append(("lock-digest-differs", "build"))
    if not sums:
        return
    try:
        listed, problems = parse_sums(read_file(sums))
    except Unreadable as error:
        result["unreadable"].append((error.args[0], "sums"))
        return
    result["links"] += problems
    if iso and not any(name.endswith(".iso") and value == iso for name, value in listed.items()):
        result["links"].append(("iso-not-in-sums", "build"))
    used = False
    for label, (name, digest) in files.items():
        if name in listed:
            used = True
            if listed[name] != digest:
                result["links"].append(("digest-mismatch", label))
    if not used and not (iso and listed):
        result["notes"].append(("sums-unused", "sums"))


def compare(inventories, lock=None, build=None, sums=None):
    """Compare {label: path} inventories. Bad input files give reasons, never exceptions."""
    if lock is None and len(inventories) < 2 or not inventories:
        raise ValueError("compare at least two inventories, or one with the lock")
    if any(not LABEL.fullmatch(label) or label == "lock" for label in inventories):
        raise ValueError("a label is a letter and up to 31 letters, digits, '.', '_' or '-'")
    result = {"schema": 1, "verdict": None, "reference": None, "lock": None,
              "unreadable": [], "lock_problems": [], "links": [], "notes": [],
              "inventories": [], "pairs": []}
    loaded, files = {}, {}
    for label, path in inventories.items():
        try:
            loaded[label] = load_inventory(label, path)
        except Unreadable as error:
            result["unreadable"].append((error.args[0], label))
        else:
            if loaded[label].sha256:
                files[label] = (os.path.basename(path), loaded[label].sha256)
    reference, build_only, locked = None, frozenset(), None
    if lock:
        try:
            locked = Lock(lock)
        except Unreadable as error:
            result["unreadable"].append((error.args[0], "lock"))
        else:
            files["lock"] = (os.path.basename(lock), locked.sha256)
            result["lock_problems"] = locked.problems
            build_only = frozenset(locked.build_only)
            result["reference"] = "lock"
            result["lock"] = {"live": len(locked.live), "test": len(locked.test),
                              "build_only": len(locked.build_only)}
    elif loaded:
        result["notes"].append(("lock-not-given", None))
        result["reference"] = next(iter(loaded))
        reference = loaded[result["reference"]].entries
    link(result, files, locked, build, sums)
    for label, item in loaded.items():
        if not item.entries and not item.problems:
            item.problem("empty-inventory")
        if locked:
            reference = locked.image(item.entries)
        result["inventories"].append({
            "label": label, "format": item.kind, "count": len(item.entries),
            "problems": item.problems,
            "differences": differences(item.entries, reference, build_only)
            if reference is not None and label != result["reference"] else []})
    if lock and len(loaded) > 1:
        first, *others = loaded
        for label in others:
            result["pairs"].append({"labels": [first, label], "differences": differences(
                loaded[label].entries, loaded[first].entries)})
    result["verdict"] = verdict(result)
    return result


def reasons(result):
    """Every (code, where) reason with labels in where, in a stable order."""
    found = result["unreadable"] + result["lock_problems"] + result["links"]
    for item in result["inventories"]:
        found += [(code, f"{item['label']} {where}" if where else item["label"])
                  for code, where in item["problems"]]
    return found + result["notes"]


def verdict(result):
    codes = [code for code, _ in reasons(result)]
    for item in result["inventories"] + result["pairs"]:
        codes += [row[0] for row in item["differences"]]
    kinds = {REASONS[code][0] for code in codes}
    for kind, name in (("unreadable", "UNREADABLE"), ("invalid", "INVALID"),
                       ("difference", "DIFFERENT")):
        if kind in kinds:
            return name
    return "MATCH"


def row_text(code, name, version, reference):
    if code == "missing":
        return f"{name} {reference}"
    if code == "version-drift":
        return f"{name} {version}, reference {reference}"
    return f"{name} {version}"


def render(result):
    """Plain ASCII lines. Only validated names, versions, labels and fixed text appear."""
    out = [f"Inventory comparison: {result['verdict']}",
           f"Reference: {result['reference'] or 'none'}"]
    if result["lock"]:
        out.append(f"    lock {result['lock']['live']} live packages, "
                   f"{result['lock']['test']} only in the test image, "
                   f"{result['lock']['build_only']} build-only")
    for item in result["inventories"]:
        out.append(f"    {item['label']} {item['format']} {item['count']} packages")
    for code, where in reasons(result):
        kind, message = REASONS[code]
        out.append(f"{kind} {code} {where or '-'}: {message}")
    sections = [(item["label"], result["reference"], item["differences"])
                for item in result["inventories"]]
    sections += [(pair["labels"][1], pair["labels"][0], pair["differences"])
                 for pair in result["pairs"]]
    for label, against, rows in sections:
        if rows:
            out.append(f"{label} against {against}: {len(rows)} differences")
        for code in DIFFERENCES:
            matching = [row for row in rows if row[0] == code]
            out += [f"    {code} {row_text(*row)}" for row in matching[:SHOWN]]
            if len(matching) > SHOWN:
                out.append(f"    {code} and {len(matching) - SHOWN} more")
    return out


def as_json(result):
    """The result with reasons and rows spelled out, for --json."""
    def rows(found):
        return [dict(zip(("code", "name", "version", "reference"), row)) for row in found]

    return {
        "schema": 1, "verdict": result["verdict"], "reference": result["reference"],
        "lock": result["lock"],
        "reasons": [{"code": code, "kind": REASONS[code][0], "where": where,
                     "message": REASONS[code][1]} for code, where in reasons(result)],
        "inventories": [{"label": item["label"], "format": item["format"],
                         "count": item["count"], "differences": rows(item["differences"])}
                        for item in result["inventories"]],
        "pairs": [{"labels": pair["labels"], "differences": rows(pair["differences"])}
                  for pair in result["pairs"]],
    }


def main(argv=None, stdout=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("inventory", nargs="+", metavar="LABEL=PATH",
                        help="a package list file or saved pacman database folder")
    parser.add_argument("--lock", help="the lock whose live packages are the reference")
    parser.add_argument("--build", help="a D01 or D03 build.json naming the lock and ISO")
    parser.add_argument("--sums", help="B02 SHA256SUMS naming the ISO and files")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args(argv)
    inventories = {}
    for item in args.inventory:
        label, sep, path = item.partition("=")
        if not sep or not path or not LABEL.fullmatch(label) or label == "lock" or \
                label in inventories:
            parser.error("each inventory is LABEL=PATH with a unique label other than lock: "
                         "a letter and up to 31 letters, digits, '.', '_' or '-'")
        inventories[label] = path
    if args.lock is None and len(inventories) < 2:
        parser.error("compare at least two inventories, or one with --lock")
    if args.build and not (args.lock or args.sums):
        parser.error("--build needs --lock or --sums to link to")
    result = compare(inventories, args.lock, args.build, args.sums)
    stream = stdout or sys.stdout
    if args.json:
        stream.write(json.dumps(as_json(result), indent=2, ensure_ascii=True) + "\n")
    else:
        stream.write("\n".join(render(result)) + "\n")
    return EXIT[result["verdict"]]


if __name__ == "__main__":
    sys.exit(main())

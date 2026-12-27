# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Load Flathub's list of software and write down what can run on SoftwareOS.

    python3 -I -B tools/flathub.py

Flatpak fetches the index with every version, its size and the rights it asks for, and checks
Flathub's signature. Names, versions and summaries come from a second file over HTTPS. They are
only shown. Rules decide what can run, so nobody keeps a list by hand. The selector shows the
result and lets Flatpak install what a person chooses.

Progress goes to standard output as one percentage per line. If something fails, one sentence
for the person goes to standard error, the exit status is 1 and the old list stays.

The list is a text file with tabs between the fields:

    list, day of the last change on Flathub that it contains
    library, ID/architecture/branch, download, disk
    application, ID, name, version, download, disk, libraries, state, limits, summary, note

Sizes are in bytes. The libraries are the numbers of the library lines, starting with 0. The
state is "tested", "tested:" with the version that was tested, "expected" or "blocked:" with the
reason. The limits name what an application asks for and does not get here. The note comes from
the people who tested it.
"""

from datetime import datetime
from email.utils import parsedate_to_datetime
import http.client
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
import unicodedata
import urllib.error
import urllib.request
from xml.parsers import expat
import zlib

SHARE = Path("/usr/share/softwareos")
REMOTE = "flathub"
SERVER = "https://dl.flathub.org"
DESCRIPTIONS = SERVER + "/repo/appstream/x86_64/appstream.xml.gz"
MACHINE = "x86_64"
# Several times what the two files hold today, so that a broken answer cannot fill the memory
LARGEST = {"index": 100 * 2**20, "descriptions": 500 * 2**20}

PRINTING = "printing"
DEVICES, OTHERS = "cameras or other devices", "programs outside its own files"


class Failure(Exception):
    """A sentence for the person"""


# The index is a GVariant, see https://docs.gtk.org/glib/gvariant-specification-1.0.html.
# These four functions read the types that occur in it and nothing else.

def number(data):
    return int.from_bytes(data, "little")


def width(data):
    """How many bytes each position inside a container has"""
    return next(size for size in (1, 2, 4, 8) if len(data) < 256**size)


def items(data):
    """The items of an array whose items have different sizes and start at multiples of 8"""
    if not data:
        return
    size = width(data)
    ends, start = number(data[-size:]), 0
    if not 0 < ends < len(data):
        raise ValueError("damaged array")
    for place in range(ends, len(data), size):
        end = number(data[place:place + size])
        if not start <= end <= ends:
            raise ValueError("damaged array")
        yield data[(start + 7) & ~7:end]
        start = end


def pair(data, start=0):
    """The first member, which has no fixed size, and the second one, which fills the rest"""
    size = width(data)
    end = number(data[-size:])
    if not start <= end <= len(data) - size:
        raise ValueError("damaged pair")
    return data[start:end], data[(end + 7) & ~7:len(data) - size]


def text(data):
    return bytes(data).rstrip(b"\0").decode("utf-8", "replace")


def dictionary(data):
    """The raw value for each key. Its type stands behind a NUL at its end."""
    values = {}
    for item in items(data):
        key, value = pair(item)
        values[text(key)] = value[:bytes(value).rindex(b"\0")]
    return values


def groups(metadata):
    """The settings of a Flatpak application or runtime"""
    found, group = {}, {}
    for line in metadata.splitlines():
        if line.startswith("["):
            group = found.setdefault(line.strip("[]"), {})
        elif "=" in line:
            key, value = line.split("=", 1)
            group[key.strip()] = [part for part in value.strip().split(";") if part]
    return found


class Entry:
    """One application, runtime or extension of the index"""

    def __init__(self, ref, disk, download, metadata, ended):
        self.kind, self.id, self.machine, self.branch = ref.split("/")
        self.disk, self.download, self.metadata, self.ended = disk, download, metadata, ended

    @property
    def groups(self):
        return groups(self.metadata)


def read_index(data):
    """Every entry of Flatpak's index for this machine, by its full name"""
    entries = {}
    for item in items(pair(memoryview(data))[0]):
        ref, rest = pair(item)
        _, details = pair(rest, 8)  # A size of 8 bytes comes before the checksum.
        details = dictionary(details)
        ref, facts = text(ref), details.get("xa.data")
        if facts is None or ref.count("/") != 3:
            continue
        disk, download = (int.from_bytes(facts[at:at + 8], "big") for at in (0, 8))
        ended = "eol" in details or "eolr" in details
        entries[ref] = Entry(ref, disk, download, text(facts[16:]), ended)
    return entries


def plain(value, limit):
    """The console shows only letters without accents."""
    value = unicodedata.normalize("NFKD", value.translate(PLAIN))
    value = "".join(letter if " " <= letter <= "~" else " " if letter.isspace() else ""
                    for letter in value)
    return " ".join(value.split())[:limit].strip()


PLAIN = str.maketrans({
    "‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", "×": "x", "ß": "ss", "ø": "o",
    "ı": "i", "ł": "l", "™": "", "®": "",
})


class Descriptions:
    """Read name, version and summary of each application while the file arrives, and whether it
    is a terminal."""

    def __init__(self):
        self.found, self.size = {}, 0
        self.path, self.item, self.words = [], {}, None
        self.unpack = zlib.decompressobj(31)
        self.parser = expat.ParserCreate()
        self.parser.buffer_text = True
        self.parser.StartElementHandler = self.start
        self.parser.EndElementHandler = self.end
        self.parser.CharacterDataHandler = self.letters

    def start(self, tag, attributes):
        self.path.append(tag)
        depth = len(self.path)
        if depth == 2:
            self.item = {}
        elif depth == 3 and tag in ("name", "summary", "bundle") and "xml:lang" not in attributes:
            self.words = []
        elif depth == 4 and tag == "category":
            self.words = []
        elif depth == 4 and tag == "release":
            self.item.setdefault("version", attributes.get("version", ""))

    def letters(self, letters):
        if self.words is not None:
            self.words.append(letters)

    def end(self, tag):
        if self.words is not None and (len(self.path) == 3 or tag == "category"):
            words, self.words = "".join(self.words), None
            if tag != "category":
                self.item.setdefault(tag, words)
            elif words == "TerminalEmulator":
                self.item["terminal"] = True
        self.path.pop()
        if len(self.path) == 1 and self.item.get("bundle", "").startswith("app/"):
            self.found[self.item["bundle"]] = [
                *(plain(self.item.get(key, ""), limit)
                  for key, limit in (("name", 60), ("version", 30), ("summary", 160))),
                "terminal" in self.item]

    def feed(self, data):
        while data:
            block = self.unpack.decompress(data, 2**20)
            self.size += len(block)
            if self.size > LARGEST["descriptions"]:
                raise ValueError("too large")
            self.parser.Parse(block)
            data = self.unpack.unconsumed_tail

    def finish(self):
        if not self.unpack.eof:
            raise ValueError("incomplete")
        self.parser.Parse(b"", True)
        if not self.found:
            raise ValueError("empty")
        return self.found


def extensions(entry, index, places):
    """What Flatpak loads together with an application or a runtime.

    Flatpak's own plan can be a little larger, because it adds the texts in one language.
    """
    for title, group in entry.groups.items():
        kind, _, name = title.partition(" ")
        name = name.partition("@")[0]
        if kind != "Extension" or name.endswith((".Locale", ".Debug", ".Sources")):
            continue
        # The graphics drivers of Mesa are for every PC. The others need a certain card.
        reasons = group.get("download-if")
        wanted = reasons or group.get("no-autodownload") != ["true"]
        several = group.get("subdirectories") == ["true"]
        for branch in group.get("versions") or group.get("version") or [entry.branch]:
            ref = f"runtime/{name}/{MACHINE}/{branch}"
            if ref in index:
                if wanted and not reasons:
                    yield ref
            elif several and wanted:
                for ref in places.get(branch, ()):
                    ident = index[ref].id
                    if not ident.startswith(name + ".") or ident.count(".") != name.count(".") + 1:
                        continue
                    if not reasons or ("active-gl-driver" in reasons and ident.endswith(".default")):
                        yield ref


def state(entry, runtime, terminal):
    """Whether an application can run here: the reason why not, and what it has to do without"""
    settings = entry.groups
    context = settings.get("Context", {})
    sockets, devices = set(context.get("sockets", ())), set(context.get("devices", ()))
    if entry.ended or runtime is None or runtime.ended:
        return "uses libraries without support", []
    if "wayland" not in sockets:
        return ("needs X11" if sockets & {"x11", "fallback-x11"} else "has no window"), []
    policy = settings.get("Session Bus Policy", {})
    others = policy.get("org.freedesktop.Flatpak") == ["talk"]
    if terminal and others:
        return "needs a shell outside its sandbox. The start screen has a terminal, press T", []
    return None, [limit for limit, applies in (
        (PRINTING, "cups" in sockets),
        (DEVICES, bool(devices - {"dri", "shm"})),
        (OTHERS, others),
    ) if applies]


def read_tested(path):
    """The version of each application that has run on SoftwareOS, and what to know about it"""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return {}
    rows = (line.split("\t") for line in lines if line and not line.startswith("#"))
    return {ident: (version, note) for ident, version, note in rows}


def make_list(index, descriptions, tested, changed):
    """The lines of the list"""
    places = {}
    for ref, entry in index.items():
        if entry.kind == "runtime":
            places.setdefault(entry.branch, []).append(ref)
    libraries, needs, rows = {}, {}, []
    for ref, (name, version, summary, terminal) in descriptions.items():
        entry = index.get(ref)
        if entry is None or entry.kind != "app" or entry.branch != "stable":
            continue
        application = entry.groups.get("Application", {})
        base = "runtime/" + "".join(application.get("runtime", [])[:1])
        reason, limits = state(entry, index.get(base), terminal)
        download, disk, used = entry.download, entry.disk, []
        if reason is None:
            if base not in needs:
                needs[base] = [base, *extensions(index[base], index, places)]
            used = [libraries.setdefault(library, len(libraries)) for library in needs[base]]
            # What only this application adds counts with it.
            for extra in set(extensions(entry, index, places)).difference(needs[base]):
                download, disk = download + index[extra].download, disk + index[extra].disk
        known, note = tested.get(entry.id, (None, ""))
        rows.append((name or entry.id.rsplit(".", 1)[1], entry.id, (
            "application", entry.id, name or entry.id.rsplit(".", 1)[1], version,
            download, disk, ",".join(map(str, used)),
            f"blocked:{reason}" if reason else
            "expected" if known is None else
            "tested" if known == version else f"tested:{known}",
            ", ".join(limits), summary, note)))
    if not any(row[7].partition(":")[0] != "blocked" for _, _, row in rows):
        raise ValueError("nothing in the list can run")
    rows.sort(key=lambda row: (row[0].lower(), row[1]))
    lines = [("list", changed)]
    lines += (("library", ref.partition("/")[2], index[ref].download, index[ref].disk)
              for ref in libraries)
    return "".join("\t".join(map(str, line)) + "\n"
                   for line in (*lines, *(row for _, _, row in rows)))


def replace(path, data):
    """Write a file completely or not at all."""
    new = path.with_name(path.name + ".new")
    new.write_text(data, encoding="utf-8")
    new.replace(path)


def day(time):
    return f"{time.day} {time:%B %Y}"


def explain(error):
    """Why Flathub's data did not arrive, in words for the person"""
    detail = str(error).lower()
    if "certificate" in detail:
        return (f"The connection to Flathub is not safe. This PC's clock says {day(datetime.now())}. "
                "Correct it in the PC's setup if it is wrong.")
    if "signature" in detail or "gpg" in detail:
        return "Flathub's signature on the list is not valid, so the list was not used."
    if "min-free-space" in detail or "no space left" in detail:
        return "There is not enough space for the list."
    return "Flathub does not answer. Check the connection and try again."


def flatpak(*arguments):
    result = subprocess.run(["/usr/bin/flatpak", "--user", *arguments], text=True,
                            capture_output=True, stdin=subprocess.DEVNULL,
                            env={**os.environ, "LANG": "C.UTF-8"})
    if result.returncode:
        raise Failure(explain(result.stderr))


def load_index(installation, share):
    """Let Flatpak fetch the index and check its signature, then read its copy."""
    config = installation / "repo/config"
    settings = config.read_text(encoding="utf-8") if config.exists() else ""
    if f'[remote "{REMOTE}"]' not in settings:
        flatpak("remote-add", "--if-not-exists", "--from", REMOTE, str(share / "flathub.flatpakrepo"))
    if "xa.languages=" not in settings:
        flatpak("config", "--set", "languages", "en")
    flatpak("remote-ls", REMOTE, "--app", "--columns=ref")
    copies = (installation / "repo/tmp/cache/summaries").glob(f"{REMOTE}-{MACHINE}-*.sub")
    newest = max(copies, key=lambda path: path.stat().st_mtime_ns, default=None)
    if newest is None or newest.stat().st_size > LARGEST["index"]:
        raise ValueError("no index")
    return read_index(newest.read_bytes())


def load_descriptions(known, address, report):
    """Fetch the descriptions if they have changed. Return them with the date of the change."""
    request = urllib.request.Request(address)
    if known:
        request.add_header("If-Modified-Since", known["date"])
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:
            total, got = int(answer.headers.get("Content-Length") or 0), 0
            reader = Descriptions()
            while block := answer.read(2**16):
                got += len(block)
                reader.feed(block)
                report(got / max(total, got))
            return {"date": answer.headers.get("Last-Modified", ""), "found": reader.finish()}
    except urllib.error.HTTPError as error:
        error.close()
        if error.code == 304 and known:
            return known
        raise


def remembered(path):
    try:
        known = json.loads(path.read_text(encoding="utf-8"))
        return known if known["date"] and known["found"] else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def load(home, share=SHARE, address=DESCRIPTIONS):
    folder = home / ".local/share/softwareos"
    folder.mkdir(parents=True, exist_ok=True)
    installation = Path(os.environ.get("FLATPAK_USER_DIR") or home / ".local/share/flatpak")
    last = -1

    def report(part, start=0, end=100):
        nonlocal last
        percent = int(start + part * (end - start))
        if percent > last:
            print(percent, flush=True)
            last = percent

    try:
        report(0)
        index = load_index(installation, share)
        report(0, 10)
        path = folder / "descriptions"
        old = remembered(path)
        new = load_descriptions(old, address, lambda part: report(part, 10, 90))
        if new is not old:
            replace(path, json.dumps(new, ensure_ascii=True))
        report(0, 92)
        try:
            changed = parsedate_to_datetime(new["date"])
        except ValueError:
            changed = datetime.now()
        replace(folder / "software",
                make_list(index, new["found"], read_tested(share / "tested"), day(changed)))
        report(1)
    except (OSError, http.client.HTTPException) as error:  # Every network error is an OSError.
        reason = error.reason if isinstance(error, urllib.error.URLError) else error
        kind = "certificate " if isinstance(reason, ssl.SSLCertVerificationError) else ""
        raise Failure(explain(f"{kind}{reason}")) from error
    except (ValueError, IndexError, StopIteration, zlib.error, expat.ExpatError) as error:
        raise Failure("Flathub's list is damaged. Try again later.") from error


def main():
    try:
        load(Path.home())
    except Failure as reason:
        print(reason, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

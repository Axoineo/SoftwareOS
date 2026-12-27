# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tests for the list of software. A small index and a local server stand in for Flathub."""

import contextlib
from datetime import datetime
import functools
import gzip
import http.server
import io
import json
from pathlib import Path
import random
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import flathub

RUNTIME = "runtime/org.example.Platform/x86_64/1"
DRIVER = "runtime/org.example.Platform.GL.default/x86_64/1"
CHANGED = "Sat, 26 Dec 2026 08:00:00 GMT"


# Write the few GVariant types of the index.

def places(ends, size):
    width = next(width for width in (1, 2, 4, 8) if size + width * len(ends) < 256**width)
    return b"".join(end.to_bytes(width, "little") for end in ends)


def array(parts):
    body, ends = b"", []
    for part in parts:
        body += bytes(-len(body) % 8) + part
        ends.append(len(body))
    return body + places(ends, len(body))


def pair(first, second, start=b""):
    end = len(start + first)
    body = start + first + bytes(-end % 8) + second
    return body + places([end], len(body))


def word(text):
    return text.encode() + b"\0"


def record(ref, disk=0, download=0, metadata="", **details):
    details = {key: word(value) + b"\0s" for key, value in details.items()}
    details["xa.data"] = (disk.to_bytes(8, "big") + download.to_bytes(8, "big") + word(metadata)
                          + b"\0(tts)")
    facts = array(pair(word(key), value) for key, value in sorted(details.items()))
    return pair(word(ref), pair(b"checksum", facts, start=bytes(8)))


def index(*records):
    return pair(array(records), array([]))


def application(name, disk=300, download=100, sockets="wayland", more="", runtime=RUNTIME[8:], **eol):
    metadata = (f"[Application]\nname=org.example.{name}\nruntime={runtime}\n\n"
                f"[Context]\nsockets={sockets};\n{more}\n")
    return record(f"app/org.example.{name}/x86_64/stable", disk, download, metadata, **eol)


def extension(name, more):
    return f"[Extension {name}]\n{more}\n"


PLATFORM = record(RUNTIME, 6000, 2000, "[Runtime]\nname=org.example.Platform\n\n" + extension(
    "org.example.Platform.GL", "versions=1;2\nsubdirectories=true\ndownload-if=active-gl-driver"))
MESA = record(DRIVER, 800, 400)


def component(name, version="1.0", summary="Draw", title=None, bundle=None, category="Graphics"):
    return (f"<component><id>org.example.{name}</id><name>{title or name}</name>"
            f"<name xml:lang='de'>Falsch</name><summary>{summary}</summary>"
            "<developer><name>Somebody</name></developer>"
            f"<categories><category>Utility</category><category>{category}</category></categories>"
            f"<releases><release version='{version}'/><release version='0.1'/></releases>"
            f"<bundle type='flatpak'>{bundle or f'app/org.example.{name}/x86_64/stable'}</bundle>"
            "</component>")


def catalog(*components):
    text = "<?xml version='1.0'?><components>" + "".join(components) + "</components>"
    return gzip.compress(text.encode())


def described(data, size=2**16):
    reader = flathub.Descriptions()
    for start in range(0, len(data), size):
        reader.feed(data[start:start + size])
    return reader.finish()


def rows(text):
    """The application lines by ID"""
    lines = (line.split("\t") for line in text.splitlines())
    return {line[1]: line[2:] for line in lines if line[0] == "application"}


def listed(records, components, tested=None):
    found = flathub.read_index(index(PLATFORM, MESA, *records))
    return flathub.make_list(found, described(catalog(*components)), tested or {}, "today")


class IndexTests(unittest.TestCase):
    def test_every_size_of_an_index_is_read(self):
        # Positions take one, two or four bytes, depending on the size of what contains them.
        for count, length in ((1, 0), (3, 40), (30, 300), (300, 900)):
            records = [application(f"A{number:03}", number, 2 * number, more="x" * length)
                       for number in range(count)]
            found = flathub.read_index(index(*records))
            self.assertEqual(len(found), count)
            last = found[f"app/org.example.A{count - 1:03}/x86_64/stable"]
            self.assertEqual((last.kind, last.id, last.branch, last.disk, last.download, last.ended),
                             ("app", f"org.example.A{count - 1:03}", "stable", count - 1,
                              2 * count - 2, False))
            self.assertEqual(last.groups["Context"]["sockets"], ["wayland"])

    def test_entries_without_sizes_are_left_out(self):
        bare = pair(word("app/org.example.Bare/x86_64/stable"),
                    pair(b"checksum", array([]), start=bytes(8)))
        odd = record("ostree-metadata")
        self.assertEqual(list(flathub.read_index(index(bare, odd, MESA))), [DRIVER])
        self.assertEqual(flathub.read_index(index()), {})

    def test_an_end_of_support_is_noticed(self):
        for key in ("eol", "eolr"):
            found = flathub.read_index(index(application("Old", **{key: "gone"})))
            self.assertTrue(next(iter(found.values())).ended)

    def test_a_damaged_index_only_raises_what_is_expected(self):
        good = index(PLATFORM, MESA, *(application(f"A{n}") for n in range(8)))
        chance = random.Random(1)
        for _ in range(3000):
            data = bytearray(good)
            for _ in range(chance.randint(1, 4)):
                data[chance.randrange(len(data))] = chance.randrange(256)
            if chance.random() < 0.3:
                del data[chance.randrange(len(data)):]
            with contextlib.suppress(ValueError, IndexError, StopIteration):
                flathub.read_index(bytes(data))


class DescriptionTests(unittest.TestCase):
    def test_the_first_name_without_a_language_and_the_newest_version_count(self):
        found = described(catalog(component("Draw", "2.1", " Draw\n  <em>lines</em> ")), 7)
        self.assertEqual(found, {"app/org.example.Draw/x86_64/stable":
                                 ["Draw", "2.1", "Draw lines", False]})

    def test_only_letters_that_the_console_has_remain(self):
        self.assertEqual(flathub.plain("Pokémon™ – “Größe”\t\x1b[2J €5 图", 99),
                         "Pokemon - \"Grosse\" [2J 5")
        self.assertEqual(flathub.plain("ab cd", 3), "ab")
        self.assertEqual(flathub.plain("图形", 9), "")

    def test_only_applications_count(self):
        found = described(catalog(component("Draw"), component("Theme", bundle="runtime/a.b.c/x86_64/1")))
        self.assertEqual(len(found), 1)

    def test_broken_files_are_refused(self):
        good = catalog(*(component(f"A{n}") for n in range(99)))
        for data in (good[:-9], good[:200], b"no gzip at all", gzip.compress(b"<components><a>"),
                     catalog(), gzip.compress(b"")):
            with self.assertRaises((ValueError, flathub.zlib.error, flathub.expat.ExpatError)):
                described(data)

    def test_a_file_that_grows_without_end_is_stopped(self):
        data = catalog(component("Draw", summary="x" * 10**7))
        with (mock.patch.dict(flathub.LARGEST, descriptions=2**21),
              self.assertRaisesRegex(ValueError, "too large")):
            described(data)

    def test_no_entity_is_loaded_from_a_file(self):
        text = ("<!DOCTYPE a [<!ENTITY e SYSTEM 'file:///etc/passwd'>]><components><component>"
                "<name>&e;</name><bundle>app/a.b.c/x86_64/stable</bundle></component></components>")
        self.assertEqual(described(gzip.compress(text.encode())),
                         {"app/a.b.c/x86_64/stable": ["", "", "", False]})


class ListTests(unittest.TestCase):
    def test_the_rules_decide_what_can_run(self):
        old = record("runtime/org.example.Platform/x86_64/0", eol="gone")
        cases = {
            "Good": ({}, "expected", ""),
            "Both": ({"sockets": "x11;wayland;fallback-x11;pulseaudio"}, "expected", ""),
            "Window": ({"sockets": "x11"}, "blocked:needs X11", ""),
            "Fallback": ({"sockets": "fallback-x11;pulseaudio"}, "blocked:needs X11", ""),
            "Text": ({"sockets": "pulseaudio"}, "blocked:has no window", ""),
            "Ended": ({"eol": "gone"}, "blocked:uses libraries without support", ""),
            "Past": ({"runtime": "org.example.Platform/x86_64/0"},
                     "blocked:uses libraries without support", ""),
            "Lost": ({"runtime": "org.example.Other/x86_64/1"},
                     "blocked:uses libraries without support", ""),
            "Card": ({"more": "devices=dri;"}, "expected", ""),
            "Camera": ({"more": "devices=all;"}, "expected", "cameras or other devices"),
            "Print": ({"sockets": "wayland;cups;pulseaudio", "more": "devices=dri;input;"},
                      "expected", "printing, cameras or other devices"),
            "Host": ({"more": "\n[Session Bus Policy]\norg.freedesktop.Flatpak=talk"},
                     "expected", "programs outside its own files"),
        }
        text = listed([old, *(application(name, **facts) for name, (facts, _, _) in cases.items())],
                      [component(name) for name in cases])
        found = rows(text)
        for name, (_, state, limits) in cases.items():
            with self.subTest(name):
                self.assertEqual(found[f"org.example.{name}"][5:7], [state, limits])
        # What cannot run needs no libraries either.
        self.assertEqual(found["org.example.Window"][4], "")

    def test_a_terminal_whose_shell_runs_outside_cannot_be_chosen(self):
        outside = "\n[Session Bus Policy]\norg.freedesktop.Flatpak=talk"
        found = rows(listed(
            [application("Shell", more=outside), application("Serial"), application("Editor", more=outside)],
            [component("Shell", category="TerminalEmulator"),
             component("Serial", category="TerminalEmulator"), component("Editor")]))
        states = {name: found[f"org.example.{name}"][5] for name in ("Shell", "Serial", "Editor")}
        self.assertRegex(states.pop("Shell"), "blocked:needs a shell outside its sandbox")
        self.assertEqual(states, {"Serial": "expected", "Editor": "expected"})

    def test_the_first_lines_name_the_day_and_the_libraries(self):
        text = listed([application("Zoo"), application("album")],
                      [component("Zoo", "2"), component("album", title="album")])
        self.assertEqual(text, (
            "list\ttoday\n"
            "library\torg.example.Platform/x86_64/1\t2000\t6000\n"
            "library\torg.example.Platform.GL.default/x86_64/1\t400\t800\n"
            "application\torg.example.album\talbum\t1.0\t100\t300\t0,1\texpected\t\tDraw\t\n"
            "application\torg.example.Zoo\tZoo\t2\t100\t300\t0,1\texpected\t\tDraw\t\n"))

    def test_extensions_count_with_what_loads_them(self):
        codecs = extension("org.example.Codecs", "version=1")
        others = (extension("org.example.Optional", "version=1\nno-autodownload=true")
                  + extension("org.example.Draw.Locale", "") + extension("org.example.Draw.Debug", "")
                  + extension("org.example.Card", "version=1\ndownload-if=have-kernel-module-x")
                  + extension("org.example.Plugin", "version=1\nsubdirectories=true")
                  # The runtime brings this one already.
                  + extension("org.example.Platform.GL",
                              "versions=1\nsubdirectories=true\ndownload-if=active-gl-driver"))
        more = [record(f"runtime/org.example.{name}/x86_64/1", 50, size) for name, size in (
            ("Codecs", 7), ("Optional", 1000), ("Draw.Locale", 1000), ("Draw.Debug", 1000),
            ("Card", 1000), ("Plugin.a", 20), ("Plugin.a.b", 1000), ("Plugins", 1000),
            ("Platform.GL.nvidia-1", 1000))]
        found = rows(listed([application("Draw", more="\n" + codecs + others), *more],
                            [component("Draw")]))
        self.assertEqual(found["org.example.Draw"][2:5], ["127", "400", "0,1"])

    def test_only_the_stable_branch_with_a_description_is_listed(self):
        beta = record("app/org.example.Draw/x86_64/beta", metadata="[Application]\n")
        text = listed([application("Draw"), application("Hidden"), beta], [
            component("Draw"), component("Gone"),
            component("Draw", bundle="app/org.example.Draw/x86_64/beta")])
        self.assertEqual(list(rows(text)), ["org.example.Draw"])

    def test_a_name_that_cannot_be_shown_is_taken_from_the_id(self):
        found = rows(listed([application("Draw")], [component("Draw", title="图形")]))
        self.assertEqual(found["org.example.Draw"][0], "Draw")

    def test_what_was_tested_is_told_apart(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "tested"
            self.assertEqual(flathub.read_tested(path), {})
            path.write_text("# comment\n\norg.example.A\t1.0\t\norg.example.B\t0.9\tNo sound.\n")
            tested = flathub.read_tested(path)
        found = rows(listed([application(name) for name in "ABC"],
                            [component(name) for name in "ABC"], tested))
        self.assertEqual([found[f"org.example.{name}"][5] for name in "ABC"],
                         ["tested", "tested:0.9", "expected"])
        self.assertEqual([found[f"org.example.{name}"][8] for name in "ABC"], ["", "No sound.", ""])

    def test_the_images_own_list_of_tested_software_is_read(self):
        tested = flathub.read_tested(ROOT / "profiles/live/system/usr/share/softwareos/tested")
        self.assertIn("org.gimp.GIMP", tested)
        for ident, (version, note) in tested.items():
            with self.subTest(ident=ident):
                self.assertRegex(ident, r"\A\w+(\.[\w-]+){2,}\Z")
                self.assertTrue(version)
                self.assertTrue(note.isascii(), "the console has no other letters")

    def test_a_list_without_anything_to_run_is_damaged(self):
        with self.assertRaisesRegex(ValueError, "can run"):
            listed([application("Old", sockets="x11")], [component("Old")])


class Server(http.server.BaseHTTPRequestHandler):
    """Hand out one file, or the answer that a test wants."""
    data, status, asked = b"", 200, []

    def do_GET(self):
        since = self.headers.get("If-Modified-Since")
        type(self).asked.append(since)
        status = 304 if since == CHANGED else self.status
        self.send_response(status)
        self.send_header("Last-Modified", CHANGED)
        if status == 200:
            self.send_header("Content-Length", str(len(self.data)))
        self.end_headers()
        if status == 200:
            self.wfile.write(self.data)

    def log_message(self, *_):
        pass


class LoadTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.share = self.home / "share"
        self.share.mkdir()
        self.answer = type("Answer", (Server,), {
            "data": catalog(component("Draw", summary="x" * 200000)), "asked": []})
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), self.answer)
        threading.Thread(target=functools.partial(server.serve_forever, 0.02), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.address = f"http://127.0.0.1:{server.server_port}/appstream.xml.gz"
        self.calls = []
        self.index = index(PLATFORM, MESA, application("Draw"))
        for change in (mock.patch.object(flathub, "flatpak", self.flatpak),
                       mock.patch.dict(flathub.os.environ)):
            change.start()
            self.addCleanup(change.stop)
        flathub.os.environ.pop("FLATPAK_USER_DIR", None)

    def flatpak(self, *arguments):
        """Do what Flatpak does with its folder."""
        self.calls.append(arguments[0])
        repository = self.home / ".local/share/flatpak/repo"
        summaries = repository / "tmp/cache/summaries"
        summaries.mkdir(parents=True, exist_ok=True)
        with (repository / "config").open("a") as settings:
            settings.write({"remote-add": '[remote "flathub"]\n', "config": "xa.languages=en\n"}
                           .get(arguments[0], ""))
        if arguments[0] == "remote-ls":
            (summaries / "flathub-x86_64-1.sub").write_bytes(self.index)

    def load(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            flathub.load(self.home, self.share, self.address)
        return [int(line) for line in output.getvalue().splitlines()]

    @property
    def text(self):
        return (self.home / ".local/share/softwareos/software").read_text()

    def test_the_first_load_sets_flathub_up_and_later_ones_ask_for_changes(self):
        shares = self.load()
        self.assertEqual((shares[0], shares[-1], shares), (0, 100, sorted(set(shares))))
        self.assertEqual(self.calls, ["remote-add", "config", "remote-ls"])
        self.assertTrue(self.text.startswith("list\t26 December 2026\n"))
        self.calls.clear()
        self.index = index(PLATFORM, MESA, application("Draw", download=77))
        self.load()
        self.assertEqual(self.calls, ["remote-ls"])
        self.assertEqual(self.answer.asked, [None, CHANGED])
        self.assertEqual(rows(self.text)["org.example.Draw"][2], "77")
        names = sorted(path.name for path in (self.home / ".local/share/softwareos").iterdir())
        self.assertEqual(names, ["descriptions", "software"])

    def test_a_setup_that_was_cut_off_is_completed(self):
        repository = self.home / ".local/share/flatpak/repo"
        repository.mkdir(parents=True)
        (repository / "config").write_text("[core]\nrepo_version=1\n")
        self.load()
        self.assertEqual(self.calls, ["remote-add", "config", "remote-ls"])

    def test_a_damaged_memory_of_the_descriptions_is_loaded_again(self):
        self.load()
        for text in ("", "[]", "{}", '{"date": "", "found": {}}', "{"):
            (self.home / ".local/share/softwareos/descriptions").write_text(text)
            self.load()
        self.assertEqual(self.answer.asked, [None] * 6)

    def test_a_failure_has_a_sentence_and_leaves_the_old_list(self):
        self.load()
        old = self.text
        (self.home / ".local/share/softwareos/descriptions").unlink()
        answers, damaged = "Flathub does not answer. Check the connection and try again.", (
            "Flathub's list is damaged. Try again later.")
        good = self.answer.data
        for change, sentence in (
            ({"status": 500}, answers), ({"status": 404}, answers),
            ({"data": good[:-30]}, damaged), ({"data": b"nonsense"}, damaged),
        ):
            with (self.subTest(change), mock.patch.multiple(self.answer, **change),
                  self.assertRaises(flathub.Failure) as failure):
                self.load()
            self.assertEqual(str(failure.exception), sentence)
        self.index = self.index[:-3]
        with self.assertRaisesRegex(flathub.Failure, "damaged"):
            self.load()
        self.address = "http://127.0.0.1:1/"
        self.index = index(PLATFORM, MESA, application("Draw"))
        with self.assertRaisesRegex(flathub.Failure, "does not answer"):
            self.load()
        self.assertEqual(self.text, old)

    def test_flatpaks_errors_become_sentences(self):
        for text, start in (
            ("error: ... SSL certificate problem: certificate is not yet valid", "The connection to "),
            ("error: GPG verification enabled, but no signatures found", "Flathub's signature "),
            ("error: min-free-space-percent '3%' would be exceeded", "There is not enough space"),
            ("error: While fetching ...: [6] Could not resolve hostname", "Flathub does not answer."),
        ):
            self.assertTrue(flathub.explain(text).startswith(start), text)
        today = flathub.day(datetime(2026, 12, 6))
        self.assertEqual(today, "6 December 2026")

    def test_main_prints_one_sentence_and_fails(self):
        errors = io.StringIO()
        with (mock.patch.object(flathub, "load", side_effect=flathub.Failure("Why.")),
              contextlib.redirect_stderr(errors)):
            self.assertEqual(flathub.main(), 1)
        self.assertEqual(errors.getvalue(), "Why.\n")


class ProgramTests(unittest.TestCase):
    def test_flatpak_runs_for_the_person_and_reports_its_reason(self):
        result = mock.Mock(returncode=1, stderr="error: Could not resolve hostname")
        with (mock.patch.object(flathub.subprocess, "run", return_value=result) as run,
              self.assertRaisesRegex(flathub.Failure, "does not answer")):
            flathub.flatpak("remote-ls", "flathub")
        self.assertEqual(run.call_args.args[0], ["/usr/bin/flatpak", "--user", "remote-ls", "flathub"])

    def test_the_memory_of_the_descriptions_is_plain_text(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a"
            flathub.replace(path, json.dumps({"date": "x", "found": {"a": ["b", "c", "d"]}}))
            self.assertEqual(flathub.remembered(path)["found"]["a"], ["b", "c", "d"])
            self.assertEqual(sorted(Path(folder).iterdir()), [path])


if __name__ == "__main__":
    unittest.main()

# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Run the installed suite with real ext4 homes, two stand-in applications and no guest."""
from contextlib import redirect_stdout
import errno
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest
from unittest.mock import patch

import apps
import boot
import installed_smoke as suite
import smoke
import test_recovery as fixture
import wireshark
import workloads

ROOT = Path(__file__).resolve().parents[2]
disk = suite.recovery.disk
TOOLS = all(map(shutil.which, ("mke2fs", "debugfs", "e2fsck")))

# Answers the sign-in on stdio and the drivers on a socket. "save" stands for an application
# or the observer writing a file. The home partition is written while the host reads it.
GUEST = """
import json, os, socket, subprocess, sys, threading
plan = json.loads(sys.argv[1])
json.dump(sys.argv[2:], open("options.json", "w"))
open("serial.log", "w").write(plan["serial"])

def save(name, text):
    open("new", "w").write(text)
    subprocess.run(["debugfs", "-w", "-f", "-", plan["home"]], check=True, capture_output=True,
                   input=f"rm /live/{name}\\nwrite new /live/{name}\\n".encode())

def serve(lines, write):
    def send(*values):
        write("".join(json.dumps(value) + "\\n" for value in values))

    send({"QMP": {}})
    for line in lines:
        request = json.loads(line)
        command, args = request["execute"], request["arguments"]
        if command == "send-key" and args["keys"][0]["data"] == "ret":
            plan["screens"].pop(0)
        if command == "screendump":
            open(args["filename"], "w").write(plan["screens"][0])
        if command == "save":
            save(**args)
        if command == "system_powerdown":
            for name, text in plan["late"].items():
                save(name, text)
            open("serial.log", "a").write(plan["goodbye"])
        send({"event": "SOMETHING"}, {"return": {}})  # In one packet, as can happen
        if command == "system_powerdown":
            os._exit(plan["status"])

def network(server):
    stream = server.accept()[0].makefile("rwb", buffering=0)
    serve(stream, lambda text: stream.write(text.encode()))

for option in sys.argv[2:]:
    if option.startswith("unix:"):
        server = socket.socket(socket.AF_UNIX)
        server.bind(option[5:].split(",")[0])
        server.listen(1)
        threading.Thread(target=network, args=(server,), daemon=True).start()
serve(sys.stdin, lambda text: print(text, end="", flush=True))
"""


def record(boot="one"):
    """What the observer saves after each launch."""
    metrics = {"unavailable_mib": 300.5, "cpu_busy_pct": 4.5, "gpu_max_used_vram_mib": None}
    return json.dumps({
        "boot_id": boot, "selector_start_ticks": 91, "scope": "app.scope", "scope_removed": True,
        "active": [{"scope_memory_bytes": 5}, {"scope_memory_bytes": 7}],
        "returned": {"status": "passed", "sample_count": 1, "target_pid": 23,
                     "samples": [{"metrics": metrics}]}})


class App:
    """A stand-in driver. It saves one file, and each launch leaves an observer record."""

    def __init__(self, app_id, launches):
        self.app_id, self.launches, self.timeouts = app_id, launches, set()
        self.saved = f"/home/live/{app_id}.out"

    def inputs(self):
        return {f"/srv/{self.app_id}/start.py": b"open('/srv/data')",
                f"/srv/{self.app_id}/in": b"/srv/"}

    def launch(self, monitor, folder, *saved):
        apps.screen(monitor, folder, "ready", ["ready to start"], 5)
        self.launches.append(self.app_id)
        for name, text in (*saved, (f"scope-{len(self.launches):02d}.json", record())):
            apps.selector.request(monitor, "save", name=name, text=text)

    def first(self, monitor, folder, media, timeout):
        self.timeouts.add(timeout)
        assert not apps.present(media, self.saved)
        self.launch(monitor, folder, (Path(self.saved).name, self.app_id))
        assert apps.present(media, self.saved)
        return {"digest": hashlib.sha256(self.app_id.encode()).hexdigest()}

    def interrupt(self, monitor, folder, media, timeout, first):
        self.launch(monitor, folder)
        return {}

    def revisit(self, monitor, folder, media, timeout, first, number):
        self.launch(monitor, folder)
        return {"visit": number}

    def verify(self, media, folder, first):
        def check(data):
            if hashlib.sha256(data).hexdigest() != first["digest"]:
                raise ValueError("changed")
            return first["digest"]

        return apps.read_back(media, folder, self.saved, check, 30)


class Clock:
    """Skip the runner's sleeps, but let the time they would take count for every deadline."""

    def __init__(self, case):
        self.waited, self.real = 0, time.sleep
        for name, stand_in in (("sleep", self.sleep), ("monotonic", self.now)):
            patcher = patch(f"time.{name}", stand_in)
            patcher.start()
            case.addCleanup(patcher.stop)

    def sleep(self, seconds):
        if seconds <= 0.05:  # subprocess waits for a program in steps of this size
            self.real(seconds)
        else:
            self.waited += seconds

    def now(self):
        return fixture.CLOCK() + self.waited


class PlaceTests(unittest.TestCase):
    """The live suite's real files, moved into the home folder."""

    @classmethod
    def setUpClass(cls):
        installed = tomllib.loads(smoke.PROFILE.read_text())["applications"]
        cls.live = smoke.inputs(smoke.select_pair(installed, [], workloads.REVIEWED))
        cls.files = suite.places(cls.live)

    def test_places_are_those_of_the_plan(self):
        page = (ROOT / "docs/installation/performance-run.md").read_text()
        rows = re.findall(r"^\| (`/[^|]*) \| [^|]* \| ([^|]*) \|$", page, re.M)
        planned = {path: re.search("`([^`]*)`", place)[1]
                   for live, place in rows for path in re.findall("`([^`]*)`", live)}
        self.assertEqual(set(planned), set(self.live))
        for path, data in self.live.items():
            place, = suite.places({path: data}) or suite.LINKS
            if planned[path].endswith("/"):
                planned[path] += Path(place).name
            self.assertEqual(planned[path], place)

    def test_only_paths_and_the_user_change(self):
        room = suite.ROOM.encode() + b"/srv/"
        restored = {data.replace(room, b"/srv/") for data in self.files.values()}
        for path, data in self.live.items():
            if path.endswith("i01.conf"):
                continue
            self.assertIn(data.replace(b"User=live\n", b""), restored, path)
        for path, data in self.files.items():
            self.assertTrue(path.startswith(suite.HOME + "/"), path)
            if path.endswith((".py", ".service")):
                self.assertNotRegex(data, rb"(?<!/home/live/i02)/srv/|/usr/share/blender|User=")

    def test_unknown_or_outside_paths_are_refused(self):
        with self.assertRaisesRegex(ValueError, "no place"):
            suite.places({"/etc/passwd": b""})
        for path in ("/etc/passwd", "/home", "/homes/x", "/home/live/../x", "/home/live/a b"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                suite.inside(path)
        self.assertEqual(suite.inside("/home/live/a.json"), "/live/a.json")

    def test_drivers_are_redirected_only_for_the_run(self):
        live = apps.present, apps.read_back, wireshark.FIXTURE
        home = suite.Home(suite.recovery.Disk(Path("x"), disk.plan(20480)), Path("y"))
        with self.assertRaises(KeyError), suite.redirected(home):
            self.assertEqual((apps.present, apps.read_back), (home.present, home.read_back))
            self.assertIn(wireshark.FIXTURE, self.files)
            raise KeyError
        self.assertEqual((apps.present, apps.read_back, wireshark.FIXTURE), live)

    def test_the_installed_menu_has_the_text_the_drivers_wait_for(self):
        """Both menus come from one line each in the selector's source."""
        source = (ROOT / "crates/selector/src/main.rs").read_text()
        for text in (" is ready to start.", "Sort by name", "Sort by catalog"):
            self.assertIn(text, source)


@unittest.skipUnless(TOOLS, "needs e2fsprogs")
class HomeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, cls.folder)
        cls.source, cls.parts = fixture.small_disk(cls.folder)

    def setUp(self):
        self.out = Path(tempfile.mkdtemp(dir=self.folder))
        self.addCleanup(shutil.rmtree, self.out)
        self.media = suite.recovery.Disk(self.source, self.parts).copy(self.out / "disk.raw")
        self.media.place({"/live/old": b"old"})
        self.home = suite.Home(self.media, self.out)
        self.start = self.media.start("home")
        self.clock = Clock(self)

    def journal_only(self, path, data):
        """Save a file as a running guest does: its blocks reach the journal first."""
        size = self.parts["home"].size * 256
        later = suite.recovery.Disk(self.media.path, self.parts).copy(self.out / "later.raw")
        later.place({path: data})
        with self.media.path.open("rb") as old, later.path.open("rb") as new:
            old.seek(self.start)
            new.seek(self.start)
            changed = {number: after for number in range(size)
                       if old.read(4096) != (after := new.read(4096))}
        (self.out / "blocks").write_bytes(b"".join(changed.values()))
        (self.out / "commands").write_text(
            f"jo\njw -b {','.join(map(str, changed))} blocks\njc\n")
        self.media.debugfs("home", None, "-w", "-f", "commands", cwd=self.out)

    def test_only_the_used_parts_are_copied_exactly(self):
        size = self.parts["home"].size * disk.MIB
        for edge in (self.start, self.start + size):  # Data on both sides of each edge
            self.media.change(edge - 1024, b"\1" * (1024 if edge == self.start else 2048))
        before, send = suite.boot.digest(self.media.path), os.sendfile
        with patch("os.sendfile", lambda target, source, offset, count:
                   send(target, source, offset, min(count, 100_000))):  # It may send less
            self.assertEqual(self.home.names(), [".", "..", "old"])
        with self.media.path.open("rb") as stream:
            stream.seek(self.start)
            self.assertEqual(self.home.copy.path.read_bytes(), stream.read(size))
        self.assertLess(self.home.copy.path.stat().st_blocks * 512, size // 2)
        self.assertEqual(suite.boot.digest(self.media.path), before)
        with patch("os.lseek", side_effect=OSError(errno.EIO, "broken disk")), \
                self.assertRaisesRegex(OSError, "broken disk"):
            self.home.refresh()

    def test_what_only_the_journal_holds_is_read(self):
        self.journal_only("/live/new", b"saved by the guest")
        before = suite.boot.digest(self.media.path)
        self.assertEqual(self.media.debugfs("home", "cat /live/new"), b"")  # A plain read misses it
        self.assertTrue(self.home.present(None, "/home/live/new"))
        self.assertFalse(self.home.present(None, "/home/live/newer"))
        found = self.home.read_back(None, self.out, "/home/live/new", bytes.upper, 30)
        self.assertEqual(found, b"SAVED BY THE GUEST")
        self.assertEqual((self.out / "new").read_bytes(), b"saved by the guest")
        self.assertEqual(suite.boot.digest(self.media.path), before)
        self.assertEqual(self.clock.waited, 0)

    def test_reading_waits_for_the_guest(self):
        tries = []

        def verify(data):
            tries.append(data)
            if len(tries) < 3:
                self.media.debugfs("home", "rm /live/old", "-w")
                self.media.place({"/live/old": f"try {len(tries)}".encode()})
                raise ValueError("not yet")
            return data

        found = self.home.read_back(None, self.out, "/home/live/old", verify, 30)
        self.assertEqual(found, b"try 2")
        self.assertEqual(tries, [b"old", b"try 1", b"try 2"])
        self.assertEqual(self.clock.waited, 6)

    def test_reading_gives_up_or_stops_at_a_reported_failure(self):
        with self.assertRaisesRegex(RuntimeError, "/home/live/none not verified: not saved yet"):
            self.home.read_back(None, self.out, "/home/live/none", bytes, 30)
        self.assertFalse((self.out / "none").exists())
        waited = self.clock.waited
        self.assertTrue(3 <= waited <= 30, waited)  # Real time counts as well
        with self.assertRaisesRegex(RuntimeError, "observer failed"):
            self.home.read_back(None, self.out, "/home/live/old",
                                lambda data: smoke.observation(b'{"error": "observer failed"}'), 30)
        self.assertEqual(self.clock.waited, waited)

    def test_a_home_that_cannot_be_read_is_never_taken_for_an_empty_one(self):
        with self.assertRaisesRegex(ValueError, "not directly in"):
            self.home.present(None, "/home/live/folder/file")
        self.media.debugfs("home", "rmdir /live", "-w")
        self.media.debugfs("home", "unlink /live", "-w")
        with self.assertRaisesRegex(RuntimeError, "cannot read the home partition: .*be listed"):
            self.home.present(None, "/home/live/old")

    def test_only_a_copy_with_a_usable_journal_is_read(self):
        run = subprocess.run
        for status, usable in ((0, True), (1, True), (4, False), (8, False)):  # 1 is corrected
            def finish(command, **options):
                done = run(command, **options)
                if command[0] == "e2fsck":
                    done.returncode = status
                return done

            with self.subTest(status=status), patch("subprocess.run", finish):
                if usable:
                    self.assertTrue(self.home.present(None, "/home/live/old"))
                else:
                    with self.assertRaisesRegex(RuntimeError, "changed while it was copied"):
                        self.home.present(None, "/home/live/old")


@unittest.skipUnless(TOOLS, "needs e2fsprogs")
class SuiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, cls.folder)
        cls.source, cls.parts = fixture.small_disk(cls.folder)
        cls.digest = suite.boot.digest(cls.source)
        for name in ("code.fd", "vars.fd"):
            (cls.folder / name).write_bytes(name.encode())
        cls.profile = cls.folder / "applications.toml"
        cls.profile.write_text('applications = ["editor", "viewer"]\n')

    def setUp(self):
        # Longer than Linux allows for a socket path
        self.out = Path(tempfile.mkdtemp(dir=self.folder, prefix="long" * 25))
        self.addCleanup(shutil.rmtree, self.out)
        Clock(self)
        self.launches, self.placed = [], {}
        self.pair = {name: App(name, self.launches) for name in ("editor", "viewer")}

    def run_suite(self, switches=2, apps_wanted="", source=None, digest=None, accel="kvm",
                  first=(), **session):
        """Run main() with small disks. first and session change what the two boots do."""
        login = [*fixture.LOGIN, fixture.MENU]
        boots = [{"screens": [*fixture.ENROLL, *login], **dict(first)},
                 {"screens": login, **session}]

        def qemu(media, rom, variables, given, *, installed, persistent, options):
            self.assertTrue(installed and persistent)
            self.assertEqual(options, boot.SERIAL)
            self.assertEqual((variables.name, given), ("private.fd", accel))
            self.assertFalse(media.samefile(self.source))
            if len(boots) == 1:  # The files must be there before the second boot
                look = suite.recovery.Disk(media, self.parts)
                self.placed = {path: look.debugfs("home", f"cat {suite.inside(path)}")
                               for path in suite.places(smoke.inputs(self.pair.values()))}
                self.placed.update({path: look.debugfs("home", f"stat {suite.inside(path)}")
                                    for path in suite.LINKS})
            plan = {"serial": "", "late": {}, "goodbye": "reboot: Power down", "status": 0,
                    "home": f"{media}?offset={self.parts['home'].start * disk.MIB}",
                    **boots.pop(0)}
            return [sys.executable, "-I", "-c", GUEST, json.dumps(plan), "-serial", "stdio"]

        environment = {"DISK": str(source or self.source), "DISK_SHA256": digest or self.digest,
                       "ACCEL": accel, "SMOKE_APPS": apps_wanted}
        # Enough for one copy, not for the three of the recovery runner
        needed = 2 * self.source.stat().st_blocks * 512 + (2 << 30)
        usage = shutil.disk_usage(self.out)._replace(free=needed)
        firmware = self.folder / "code.fd", self.folder / "vars.fd"
        with patch.dict(os.environ, environment), \
                patch.object(suite.recovery, "OUT", self.out), \
                patch.object(shutil, "disk_usage", return_value=usage), \
                patch.object(disk, "plan", return_value=self.parts), \
                patch.object(disk, "inspect_disk"), \
                patch.object(suite.boot, "qemu_command", qemu), \
                patch.object(suite.boot, "firmware", return_value=firmware), \
                patch.object(smoke, "PROFILE", self.profile), \
                patch.object(smoke, "SWITCHES", switches), \
                patch.object(smoke.applications, "configuration",
                             return_value=({"editor": {"id": "editor"}, "viewer": {}}, None)), \
                patch.object(workloads, "REVIEWED", self.pair), \
                patch.object(subprocess, "check_output", fixture.recognize), \
                redirect_stdout(io.StringIO()):
            suite.main()

    def evidence(self, name):
        return next(self.out.glob(f"performance-*/{name}"))

    def fails(self, message, error=RuntimeError, **session):
        with self.assertRaisesRegex(error, message):
            self.run_suite(**session)
        self.assertEqual(list(self.out.glob("*/report.json")), [])

    def test_the_whole_live_suite_runs_on_the_installed_disk(self):
        self.run_suite(switches=20)
        report = json.loads(self.evidence("report.json").read_text())
        self.assertEqual((report["status"], report["accel"]), ("passed", "kvm"))
        self.assertEqual((report["switches"], report["successful_launches"]), (20, 21))
        self.assertEqual([row["id"] for row in report["launches"]],
                         ["editor", "viewer", "editor"] + ["editor", "viewer"] * 9 + ["editor"])
        self.assertTrue(report["launches"][2]["interrupted"])
        last = report["launches"][-1]
        self.assertEqual((last["boot_id"], last["peak_sampled_scope_bytes"],
                          last["selector_unavailable_mib"]), ("one", 7, 300.5))
        self.assertEqual(report["after_power_off"], last["verified_files"])
        self.assertEqual(report["source"]["sha256"], self.digest)
        self.assertEqual(report["applications"], [{"id": "editor"}, {}])
        self.assertIn("unix:qmp.sock,server=on,wait=off", report["command"])
        self.assertEqual(len(list(self.evidence("session").glob("*/benchmark.json"))), 22)
        self.assertEqual(suite.boot.digest(self.source), self.digest)
        self.assertEqual(list(self.out.rglob("*.raw")) + list(self.out.rglob("*.img")), [])
        self.assertEqual(report["inputs"], {
            path: hashlib.sha256(data).hexdigest() for path, data in self.placed.items()
            if path not in suite.LINKS})
        for target in suite.LINKS.values():
            self.assertTrue(any(target.encode() in data for data in self.placed.values()))
        self.assertEqual(self.placed[f"{suite.ROOM}/srv/editor/in"], b"/srv/")  # Not a program
        self.assertEqual(self.placed[f"{suite.ROOM}/srv/editor/start.py"],
                         b"open('/home/live/i02/srv/data')")

    def test_both_boots_are_one_machine(self):
        self.run_suite()
        boots = [json.loads(self.evidence(f"{name}/options.json").read_text())
                 for name in ("enroll", "session")]
        machines = {words[words.index("-uuid") + 1] for words in boots}
        self.assertEqual(len(machines), 1)
        self.assertEqual([sum(word == "-qmp" for word in words) for words in boots], [1, 2])

    def test_order_and_accelerator_can_be_chosen(self):
        self.run_suite()
        self.assertEqual(self.launches, ["editor", "viewer", "editor", "editor"])
        self.assertEqual([app.timeouts for app in self.pair.values()], [{180}, {180}])
        self.launches.clear()
        self.run_suite(apps_wanted="viewer editor", accel="tcg")
        self.assertEqual(self.launches, ["viewer", "editor", "viewer", "viewer"])
        self.assertEqual([app.timeouts for app in self.pair.values()], [{180, 600}] * 2)

    def test_files_are_checked_again_after_the_power_off(self):
        self.fails("viewer.out not verified: changed", late={"viewer.out": "other"})
        kept, = self.out.rglob("*.raw")  # A failed run keeps its disk
        self.assertEqual(kept.stat().st_mode & 0o777, 0o600)

    def test_every_launch_needs_exactly_one_record(self):
        self.fails("missed a launch or recorded another", late={"scope-05.json": record()})

    def test_home_must_be_sound_after_the_run(self):
        with patch.object(suite.recovery.Disk, "fsck", side_effect=[0, 4]):
            self.fails("home is damaged after the run")

    def test_restart_or_missing_record_stops_the_run(self):
        with patch.object(sys.modules[__name__], "record", side_effect=[record(), record("two")]):
            self.fails("rebooted or selector restarted")
        self.launches.clear()
        with patch.object(sys.modules[__name__], "record", return_value=""):
            self.fails("scope-01.json not verified: not saved yet")

    def test_unclean_power_off_and_password_echo(self):
        for changes in ({"status": 1}, {"goodbye": ""}):
            self.launches.clear()
            self.fails("guest shutdown failed", **changes)
        self.launches.clear()
        with patch.object(suite.state, "credentials", return_value="typed-secret"):
            self.fails("unexpected password echo", serial="typed-secret")
            self.fails("unexpected password echo", first={"serial": "typed-secret"})

    def test_sign_in_is_required(self):
        self.fails("did not see", error=TimeoutError, screens=["", ""])

    def test_bad_input_starts_nothing(self):
        for message, options in (("trusted DISK_SHA256", {"source": self.out}),
                                 ("mismatched SHA-256", {"digest": "0" * 64}),
                                 ("need an installed, reviewed", {"apps_wanted": "editor other"}),
                                 ("two distinct", {"apps_wanted": "editor"})):
            with self.subTest(message=message):
                self.fails(message, error=ValueError, **options)
        with patch.object(suite.os, "geteuid", return_value=0):
            self.fails("unprivileged", error=ValueError)
        with patch.object(fixture, "recognize", return_value="afr\nosd\n"):
            self.fails("Tesseract English", error=ValueError)
        self.assertEqual(self.launches, [])
        self.assertEqual(list(self.out.rglob("enroll")), [])


if __name__ == "__main__":
    unittest.main()

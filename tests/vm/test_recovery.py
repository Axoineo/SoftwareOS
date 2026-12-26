# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Run every recovery case with small real file systems and a stand-in for QEMU. No guest."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import boot
import recovery
import state

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "build"))
import installed

disk = recovery.disk
def recognize(command, **options):
    """Stand in for Tesseract. The stand-in guest writes its screens as text."""
    assert command[0] == "tesseract"
    return "eng\nosd\n" if command[1] == "--list-langs" else Path(command[1]).read_text()


CLOCK = time.monotonic
HASH = "ab" * 32
LAYOUT = {"esp": 1, "system-a": 1, "verity-a": 1, "state": 8, "home": 136}

# Answers the monitor on stdio, shows one screen after another and advances at every Enter key,
# at the chosen presses of Ctrl+D and at the menu's O and P keys.
GUEST = """
import json, sys
step, exits = json.loads(sys.argv[1]), 0
json.dump(sys.argv[2:], open("options.json", "w"))
open("serial.log", "wb").write(step["serial"].encode())
say = lambda value: print(json.dumps(value), flush=True)
say({"QMP": {}})
for line in sys.stdin:
    request = json.loads(line)
    command, args = request["execute"], request["arguments"]
    pressed = [key["data"] for key in args["keys"]] if command == "send-key" else []
    if pressed:
        print(*pressed, file=open("keys.txt", "a"))
    if pressed and step["echo"]:
        open("serial.log", "ab").write(pressed[0].encode())
    exits += pressed == ["ctrl", "d"]
    menu = "ready to start" in step["screens"][0] and pressed in (["o"], ["p"])
    if menu or pressed == ["ret"] or pressed == ["ctrl", "d"] and exits in step["exits"]:
        step["screens"].pop(0)
    if command == "screendump":
        open(args["filename"], "w").write(step["screens"][0])
    if command == "system_powerdown":
        open("serial.log", "ab").write(step["goodbye"].encode())
    say({"event": "SOMETHING"})
    say({"return": {}})
    if command in ("system_powerdown", step["ends"]):
        sys.exit(step["status"])
"""
ENROLL = ["SoftwareOS first boot. Choose a password for live.\nNew password:", "Repeat password:"]
AGAIN = ENROLL[0] + "\nUse 12 to 128 printable characters without a colon.\nNew password:"
LOGIN = ["softwareos login:", "Password:"]
PLAIN = "Example\nExample is ready to start.\nP Pin O Sort by name"
SAVED = PLAIN.replace("name", "catalog") + "\nPreferences saved"
MENU = "Example Pinned\nExample is ready to start.\nP Pin O Sort by catalog"
FIRST = [*ENROLL, *LOGIN, "Login incorrect\nsoftwareos login:", "Password:", MENU,
         SAVED, MENU]
MOUNTED = "[\x1b[0;32m  OK  \x1b[0m] Mounted \x1b[0;1;39m/home\x1b[0m.\r\n"
# Screens of a refused start
NO_ACCOUNT = """
SoftwareOS could not prepare the account on this disk.
This disk was set up on another computer.
Your files were not changed. Press the power button to switch off.
[FAILED] Failed to start Prepare the SoftwareOS local account.
[DEPEND] Dependency failed for Getty on tty1.
"""
TWO_DISKS = NO_ACCOUNT.replace("This disk was set up on another computer.",
                               "Another SoftwareOS disk is connected. Switch off and remove it.")
NO_HOME = """
[FAILED] Failed to mount /home.
[DEPEND] Dependency failed for Local File Systems.

SoftwareOS stopped because a system service failed.
Unsaved work is lost on restart.

 Enter  Restart
"""
NO_ROOT = "KERNEL PANIC!\n\nPlease reboot your computer.\n\ndm-verity device corrupted\n"


def refusal(block):
    return (f"[    2.608236][  T124] device-mapper: verity: 254:2: metadata block {block} is "
            "corrupted\r\n[    2.608265][  T124] Kernel panic - not syncing: dm-verity device "
            "corrupted\r\n")


def write(media, name, path, text):
    """Add a file with its folders, unless it exists."""
    if recovery.Disk(media, disk.plan(0)).debugfs(name, f"cat {path}"):
        return
    offset = disk.plan(0)[name].start * disk.MIB
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "data").write_text(text)
        folders = [str(folder) for folder in reversed(Path(path).parents)][1:]
        Path(tmp, "commands").write_text("".join(f"mkdir {folder}\n" for folder in folders)
                                         + f"write data {path}\n")
        subprocess.run(["debugfs", "-w", "-f", "commands", f"{media}?offset={offset}"], cwd=tmp,
                       check=True, capture_output=True)


def enroll(media):
    for path in recovery.ACCOUNT:
        write(media, "state", path, secrets.token_hex(16))
    write(media, "home", recovery.PREFERENCES, secrets.token_hex(16))


def remove(media, name, path):
    offset = disk.plan(0)[name].start * disk.MIB
    subprocess.run(["debugfs", "-w", "-R", f"rm {path}", f"{media}?offset={offset}"], check=True,
                   capture_output=True)


def command_line(login):
    return installed.command_line(disk.plan(20480), HASH, login)


def small_disk(folder):
    """Make a sparse login disk with real, empty file systems. Return its path and layout."""
    path, start, parts = folder / "installed.raw", 1, {}
    for name, size in LAYOUT.items():
        parts[name] = disk.Partition(name, start, size, disk.LINUX, "fixture")
        start += size
    with path.open("wb") as stream:
        stream.truncate((start + 1) * disk.MIB)
        stream.seek(disk.MIB + 5000)
        stream.write(b"\0MZ\0" + command_line(True).encode() + b"\0")
    for name in ("state", "home"):
        part = parts[name]
        subprocess.run(["mke2fs", "-q", "-F", "-t", "ext4", "-b", "4096", "-L", name,
                        "-E", f"offset={part.start * disk.MIB}", path, f"{part.size * 256}"],
                       check=True, capture_output=True)
    path.chmod(0o444)
    return path, parts


def step(screens=("",), serial="", change=None, ends="", exits=()):
    """One boot. It ends after the command named in ends or when it is powered off."""
    return {"screens": list(screens), "serial": serial, "change": change, "ends": ends,
            "exits": exits, "status": 0, "echo": False, "goodbye": "reboot: Power down"}


def repair(media):
    """Stand in for the file system check at startup, which skips a partition that looks clean."""
    for name in ("state", "home"):
        target = f"{media}?offset={disk.plan(0)[name].start * disk.MIB}"
        assert subprocess.run(["e2fsck", "-p", target], capture_output=True).returncode == 1


def steps():
    """What a working system shows in each boot of each case."""
    again = [*LOGIN, MENU]
    return {
        "used": [step(FIRST, change=enroll)],
        "restored": [step([ENROLL[0], AGAIN, ENROLL[1], *LOGIN, MENU], change=enroll, exits=[1])],
        "identity": [step([NO_ACCOUNT]), step(again)],
        "hash-tree": [step([NO_ROOT], refusal(130), ends="screendump")],
        "boot-file": [step([NO_ROOT], refusal(1), ends="screendump")],
        "damaged-home": [step([NO_HOME], ends="send-key"), step(again)],
        "disk-errors": [step(again, change=repair)],
        "left-login": [step([LOGIN[0], "", *again], exits=[1, recovery.PRESSES + 1])],
        "disk-types": [step(again), step(again), step(again)],
        "two-disks": [step([TWO_DISKS]), step(again)]}


@unittest.skipUnless(all(map(shutil.which, ("mke2fs", "debugfs", "e2fsck"))), "needs e2fsprogs")
class RecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, cls.folder)
        cls.source, cls.parts = small_disk(cls.folder)
        cls.digest = boot.digest(cls.source)
        for name in ("code.fd", "vars.fd"):
            (cls.folder / name).write_bytes(name.encode())

    def setUp(self):
        self.out = Path(tempfile.mkdtemp(dir=self.folder))
        self.addCleanup(shutil.rmtree, self.out)
        self.waited, self.variables = 0, {}

    def sleep(self, seconds):
        self.waited += seconds

    def run_cases(self, plan, *names, source=None, digest=None, verify=False, free=1 << 40):
        """Run the cases with a clock that jumps ahead instead of sleeping. The source is
        hashed only when a test is about that. No test depends on this computer's free space."""
        queue = [one for name in ("used", *(names or recovery.CASES)) for one in plan[name]]

        def qemu(media, rom, variables, accel, *, installed, persistent, options=boot.SERIAL,
                 bus="virtio"):
            self.assertTrue(installed and persistent)
            self.assertEqual(rom, self.folder / "code.fd")
            self.assertFalse(media.samefile(self.source))
            now = queue.pop(0)
            if now["change"]:
                now["change"](media)
            self.assertEqual((variables.name, accel), ("private.fd", "kvm"))
            self.variables.setdefault(variables.parent.name, variables.read_bytes())
            if variables.parent.name == "used":
                variables.write_bytes(b"used")  # As the firmware does
            text = json.dumps({key: now[key] for key in now if key != "change"})
            return [sys.executable, "-I", "-c", GUEST, text, "-serial", "stdio",
                    "-options", options, "-bus", bus]

        environment = {"DISK": str(source or self.source), "ACCEL": "kvm",
                       "DISK_SHA256": digest or self.digest}
        resolve = recovery.installer.resolve
        usage = shutil.disk_usage(self.out)._replace(free=free)
        with patch.dict(os.environ, environment), patch.object(recovery, "OUT", self.out), \
                patch.object(resolve, "verify_file", side_effect=resolve.verify_file
                             if verify else None), \
                patch.object(disk, "plan", return_value=self.parts), \
                patch.object(shutil, "disk_usage", return_value=usage), \
                patch.object(disk, "inspect_disk"), patch.object(boot, "qemu_command", qemu), \
                patch.object(boot, "firmware", return_value=(self.folder / "code.fd",
                                                             self.folder / "vars.fd")), \
                patch.object(subprocess, "check_output", recognize), \
                patch("time.sleep", self.sleep), \
                patch("time.monotonic", lambda: CLOCK() + self.waited), \
                redirect_stdout(io.StringIO()) as output:
            recovery.main(names)
        self.assertEqual(queue, [])
        return output.getvalue()

    def report(self):
        return json.loads(next(self.out.glob("*/report.json")).read_text())

    def options(self, name):
        """The QEMU options of one boot, such as identity/other."""
        words = json.loads(next(self.out.glob(f"*/{name}/options.json")).read_text())
        return dict(zip(words[::2], words[1::2]))

    def fails(self, message, plan, *names, error=RuntimeError):
        with self.assertRaisesRegex(error, message):
            self.run_cases(plan, *names)
        self.assertEqual(list(self.out.glob("*/report.json")), [])

    def test_every_case_passes_and_is_reported(self):
        output = self.run_cases(steps(), verify=True)
        report = self.report()
        self.assertEqual(report["recovery"], dict.fromkeys(recovery.CASES, "PASS"))
        self.assertEqual(report["source"], {
            "bytes": self.source.stat().st_size, "sha256": self.digest,
            "layout": [[p.name, p.start, p.size] for p in self.parts.values()]})
        self.assertEqual(len(report["firmware_sha256"]), 2)
        self.assertIn("Passed restored identity hash-tree boot-file damaged-home disk-errors "
                      "left-login disk-types two-disks", output)
        self.assertEqual(boot.digest(self.source), self.digest)
        self.assertEqual(list(self.out.rglob("*.raw")), [])  # Passed cases leave no disk

    def test_only_the_original_machine_reuses_its_uuid(self):
        self.run_cases(steps())
        boots = {name: self.options(name) for name in (
            "used/first", "restored/first", "identity/other", "identity/original",
            "hash-tree/changed", "boot-file/changed", "damaged-home/damaged",
            "damaged-home/repaired", "disk-errors/repaired", "left-login/exits",
            "disk-types/nvme", "disk-types/sata", "disk-types/usb", "two-disks/both",
            "two-disks/alone")}
        machine = boots["used/first"]["-uuid"]
        self.assertEqual({name for name, options in boots.items() if options["-uuid"] != machine},
                         {"restored/first", "identity/other"})
        for name, options in boots.items():
            self.assertEqual((options["-serial"], options["-qmp"]), ("file:serial.log", "stdio"),
                             name)
        # A refused start shows what a person sees. The others keep a full log.
        self.assertEqual({name for name, options in boots.items()
                          if options["-options"] == boot.SCREEN},
                         {"identity/other", "hash-tree/changed", "boot-file/changed",
                          "damaged-home/damaged", "two-disks/both"})
        # The second disk is the unused source, and nothing is written to it.
        drives = {name: options["-drive"] for name, options in boots.items() if "-drive" in options}
        self.assertEqual(list(drives), ["two-disks/both"])
        self.assertRegex(drives["two-disks/both"],
                         r"^if=none,id=second,format=raw,snapshot=on,file=/.*/source\.raw$")
        self.assertEqual({name: options["-bus"] for name, options in boots.items()
                          if options["-bus"] != "virtio"},
                         {f"disk-types/{bus}": bus for bus in ("nvme", "sata", "usb")})

    def test_keys_that_must_not_end_anything_are_pressed(self):
        self.run_cases(steps(), "restored", "left-login")
        keys = {name: next(self.out.glob(f"*/{name}/keys.txt")).read_text().splitlines()
                for name in ("restored/first", "left-login/exits")}
        self.assertEqual(keys["restored/first"][:2], ["ctrl c", "ctrl d"])
        self.assertEqual(keys["left-login/exits"][:recovery.PRESSES + 2],
                         ["ctrl d"] * (recovery.PRESSES + 1) + ["l"])
        # Half a second apart, they must cover six exits with two seconds between them.
        self.assertGreaterEqual(recovery.PRESSES, 24)

    def test_firmware_variables_stay_with_their_machine(self):
        self.run_cases(steps())
        fresh = {name for name, data in self.variables.items() if data == b"vars.fd"}
        self.assertEqual(fresh, {"used", "restored"})
        self.assertEqual({self.variables[name] for name in recovery.CASES if name != "restored"},
                         {b"used"})
        self.assertEqual((self.folder / "vars.fd").read_bytes(), b"vars.fd")

    def test_project_belongs_to_the_session_account(self):
        media = recovery.Disk(self.source, self.parts).copy(self.out / "one.raw")
        with patch.object(disk, "plan", return_value=self.parts):
            enroll(media.path)
        self.addCleanup(os.umask, os.umask(0o077))  # debugfs copies the mode of the new file
        media.add_project()
        listing = media.debugfs("home", f"stat {recovery.PROJECT}").decode()
        self.assertRegex(listing, r"Type: regular\s+Mode:\s+0644")
        self.assertRegex(listing, r"User:\s+1000\s+Group:\s+1000")
        self.assertEqual(media.fsck("-n"), 0)

    def test_placed_files_keep_what_exists(self):
        media = recovery.Disk(self.source, self.parts).copy(self.out / "one.raw")
        self.addCleanup(os.umask, os.umask(0o077))
        media.place({"/live/.config/first": b"1"})
        media.debugfs("home", "set_inode_field /live/.config mode 040700", "-w")
        media.place({"/live/.config/a/b/second": b"2\0", "/live/third": b""},
                    {"/live/.config/a/link": "../third"})
        read = {path: media.debugfs("home", f"stat {path}").decode() for path in (
            "/live/.config", "/live/.config/a", "/live/.config/a/b/second", "/live/.config/a/link")}
        for path, kind, mode in (("/live/.config", "directory", "0700"),
                                 ("/live/.config/a", "directory", "0755"),
                                 ("/live/.config/a/b/second", "regular", "0644")):
            self.assertRegex(read[path], rf"Type: {kind}\s+Mode:\s+{mode}")
            self.assertRegex(read[path], r"User:\s+1000\s+Group:\s+1000")
        self.assertIn('Fast link dest: "../third"', read["/live/.config/a/link"])
        self.assertEqual(media.debugfs("home", "cat /live/.config/first"), b"1")
        # Each is refused by debugfs, which also leaves an error that e2fsck would find.
        for files, links in (({"/live/third/below": b"x"}, {}), ({}, {"/live/third": "a"})):
            with patch.object(recovery.Disk, "fsck", return_value=0), \
                    self.assertRaisesRegex(RuntimeError, "were not saved"):
                media.place(files, links)
        with patch.object(recovery.Disk, "fsck", return_value=4), \
                self.assertRaisesRegex(RuntimeError, "were not saved"):
            media.place({"/live/fourth": b"4"})

    def test_chosen_cases_only(self):
        self.run_cases(steps(), "hash-tree")
        self.assertEqual(self.report()["recovery"], {"hash-tree": "PASS"})

    def test_refused_root_must_fail_in_the_changed_block_before_mounting(self):
        def mounted(name):
            offset = self.parts[name].start * disk.MIB
            return lambda media: subprocess.run(
                ["debugfs", "-w", "-R", "set_super_value mnt_count 9", f"{media}?offset={offset}"],
                check=True, capture_output=True)

        for changes in ({"serial": refusal(131)}, {"serial": ""}, {"status": 1},
                        {"serial": refusal(130).split("\n")[0]},
                        {"serial": refusal(130).split("\n")[1] + refusal(130).split("\n")[0]},
                        {"serial": refusal(130).replace("metadata", "data")}):
            with self.subTest(changes=changes):
                plan = steps()
                plan["hash-tree"][0].update(changes)
                self.fails("root was not refused", plan, "hash-tree")
        for text in ("", "KERNEL PANIC!", "dm-verity device corrupted"):
            with self.subTest(text=text):
                plan = steps()
                plan["hash-tree"][0]["screens"] = [text]
                self.fails("screen does not explain the refusal", plan, "hash-tree")
        for name in ("state", "home"):
            plan = steps()
            plan["hash-tree"][0]["change"] = mounted(name)
            self.fails("user partition was mounted", plan, "hash-tree")

    def test_changed_bytes_are_the_ones_the_case_names(self):
        found = {}

        def look(media):
            with media.open("rb") as stream, self.source.open("rb") as source:
                for name in ("esp", "verity-a"):
                    part = self.parts[name]
                    for one in (stream, source):
                        one.seek(part.start * disk.MIB)
                    pairs = zip(stream.read(disk.MIB), source.read(disk.MIB))
                    found[name] = [(at, new) for at, (new, old) in enumerate(pairs) if new != old]

        for name in ("hash-tree", "boot-file"):
            plan = steps()
            plan[name][0]["change"] = look
            self.run_cases(plan, name)
            changed = "verity-a" if name == "hash-tree" else "esp"
            self.assertEqual({key for key, value in found.items() if value}, {changed})
            (at, value), = found[changed]
            if name == "hash-tree":
                self.assertEqual((at, value), (130 * 4096, 1))
            else:
                start = 5004 + command_line(True).index(HASH)
                self.assertEqual((at, value), (start, ord("0")))

    def test_refused_login_must_be_explained_and_final(self):
        for name, words in (("identity", recovery.NO_ACCOUNT), ("damaged-home", recovery.NO_HOME),
                            ("two-disks", recovery.TWO_DISKS)):
            text = steps()[name][0]["screens"][0].lower()
            cases = [("does not explain", {"screens": [text.replace(word, "")]}) for word in words]
            cases += [("login is offered", changes) for changes in (
                {"screens": [text + "softwareos login:"]}, {"screens": [text + "New password:"]},
                {"serial": "softwareos login: "})]
            for message, changes in [("does not explain", {"screens": [""]}), *cases]:
                with self.subTest(name=name, changes=changes):
                    plan = steps()
                    plan[name][0].update(changes)
                    self.fails(message, plan, name)
        # Another refusal is not the one that the case is about.
        silent = NO_HOME.replace("SoftwareOS stopped because a system service failed.", "")
        for name, screen in (("identity", TWO_DISKS), ("two-disks", NO_ACCOUNT),
                             ("damaged-home", NO_HOME.replace("/home", "/var")),
                             ("damaged-home", silent)):
            with self.subTest(name=name, screen=screen):
                plan = steps()
                plan[name][0]["screens"] = [screen]
                self.fails("does not explain", plan, name)

    def test_misread_letters_do_not_hide_the_refusal(self):
        """Tesseract gave "/hone" for "/home" on 26 December 2026."""
        plan = steps()
        plan["damaged-home"][0]["screens"] = [NO_HOME.replace("/home", "/hone")]
        self.run_cases(plan, "damaged-home")
        self.assertEqual(self.report()["recovery"], {"damaged-home": "PASS"})

    def test_lost_or_changed_user_files_fail_every_case(self):
        def lose(media):
            remove(media, "home", recovery.PROJECT)

        def replace(media):
            lose(media)
            write(media, "home", recovery.PROJECT, "another project")

        plan = steps()
        plan["identity"][1]["change"] = replace
        self.fails("identity changed the user's files", plan, "identity")
        shutil.rmtree(self.out)
        self.out.mkdir()
        for name, index in (("restored", 0), ("identity", 1), ("hash-tree", 0),
                            ("damaged-home", 1), ("disk-errors", 0), ("left-login", 0),
                            ("disk-types", 2), ("two-disks", 1)):
            with self.subTest(name=name):
                plan = steps()
                change = plan[name][index]["change"]
                plan[name][index]["change"] = lambda media, first=change: (
                    first and first(media), lose(media))
                self.fails("saved file on home is missing|partition was mounted", plan, name)
                kept, = self.out.rglob("disk.raw")  # A failed case keeps its disk
                shutil.rmtree(self.out)
                self.out.mkdir()

    def test_home_must_be_sound_even_if_its_files_can_be_read(self):
        def unsound(media):
            offset = self.parts["home"].start * disk.MIB
            subprocess.run(["debugfs", "-w", "-R",
                            f"set_inode_field {recovery.PROJECT} links_count 5",
                            f"{media}?offset={offset}"], check=True, capture_output=True)
            self.assertTrue(recovery.Disk(media, self.parts).read("home", recovery.PROJECT))

        plan = steps()
        plan["identity"][1]["change"] = unsound
        self.fails("home is damaged", plan, "identity")

    def test_restored_disk_needs_a_new_account(self):
        plan = steps()
        plan["restored"][0]["change"] = None
        self.fails("saved file on state is missing", plan, "restored")
        account = {}

        def first(media):
            enroll(media)
            offset = self.parts["state"].start
            with media.open("rb") as stream:
                stream.seek(offset * disk.MIB)
                account["state"] = stream.read(self.parts["state"].size * disk.MIB)

        def old_account(media):
            with media.open("r+b") as stream:
                stream.seek(self.parts["state"].start * disk.MIB)
                stream.write(account["state"])

        plan = steps()
        plan["used"][0]["change"], plan["restored"][0]["change"] = first, old_account
        self.fails("old account is still in use", plan, "restored")

    def test_account_must_survive_a_refused_start(self):
        def other(media):
            remove(media, "state", recovery.ACCOUNT[0])
            write(media, "state", recovery.ACCOUNT[0], "another password")

        plan = steps()
        plan["identity"][1]["change"] = other
        self.fails("the account changed", plan, "identity")

    def test_unclean_power_off_and_password_echo(self):
        for name in ("restored", "identity"):
            for changes in ({"status": 1}, {"goodbye": ""}):
                plan = steps()
                plan[name][0].update(changes)
                self.fails("guest shutdown failed", plan, name)
        plan = steps()
        plan["damaged-home"][0]["status"] = 1
        self.fails("Enter did not restart the guest", plan, "damaged-home")
        plan = steps()
        plan["restored"][0]["echo"] = True
        self.fails("unexpected password echo", plan, "restored")

    def test_start_must_repair_both_partitions(self):
        def only(name):
            return lambda media: recovery.Disk(media, self.parts).fsck("-p", name=name)

        for change in (None, only("state"), only("home")):
            plan = steps()
            plan["disk-errors"][0]["change"] = change
            self.fails("the start did not repair the partitions", plan, "disk-errors")
        with patch.object(recovery.Disk, "record_errors"):
            self.fails("no error to repair", {**steps(), "disk-errors": []}, "disk-errors")

    def test_login_prompt_must_keep_returning(self):
        for screens, error, message in (
                (LOGIN[:1], RuntimeError, "did not end the login prompt"),
                (["", ""], TimeoutError, "did not see .*/login.png"),
                (["", LOGIN[0], LOGIN[0]], TimeoutError, "did not see .*/password.png")):
            with self.subTest(screens=screens):
                plan = steps()
                plan["left-login"][0]["screens"][1:] = screens
                self.fails(message, plan, "left-login", error=error)

    def test_restored_disk_shows_the_first_boot_and_the_old_preferences(self):
        plain = PLAIN
        ask = [ENROLL[0], AGAIN, ENROLL[1]]
        for name, screens in (("question", [*LOGIN, MENU]),
                              ("question", ["", AGAIN, ENROLL[1], *LOGIN, MENU]),
                              ("asks-again", [*ENROLL, *LOGIN, MENU]),
                              ("asks-again", [ENROLL[0], *ENROLL, *LOGIN, MENU]),
                              ("asks-again", [ENROLL[0], NO_ACCOUNT]),
                              ("preferences", [*ask, *LOGIN, plain]),
                              ("preferences", [*ask, *LOGIN, plain + " pinned"])):
            with self.subTest(screens=screens):
                plan = steps()
                plan["restored"][0]["screens"] = screens
                self.fails(f"did not see .*/{name}.png", plan, "restored", error=TimeoutError)

    def test_bad_input_starts_nothing(self):
        link = self.out / "link.raw"
        link.symlink_to(self.source)
        other = self.out / "check.raw"
        shutil.copyfile(self.source, other)
        with other.open("r+b") as stream:
            stream.seek(disk.MIB + 5000)
            stream.write(b"\0MZ\0" + command_line(False).encode() + b"\0" * 40)
        odd = self.out / "odd.raw"
        shutil.copyfile(self.source, odd)
        with odd.open("ab") as stream:
            stream.write(b"x")
        nothing = {"used": []}
        for message, options in (
                ("trusted DISK_SHA256", {"source": link}),
                ("trusted DISK_SHA256", {"source": self.out}),
                ("trusted DISK_SHA256", {"digest": "x"}),
                ("mismatched SHA-256", {"digest": "0" * 64}),
                ("unaligned disk size", {"source": odd}),
                ("not a login image", {"source": other, "digest": boot.digest(other)})):
            with self.subTest(message=message, options=options), \
                    self.assertRaisesRegex(ValueError, message):
                self.run_cases({**nothing, "restored": []}, "restored", verify=True, **options)
        with self.assertRaisesRegex(ValueError, "choose from restored"):
            self.run_cases({**nothing, "other": []}, "other")
        with patch.object(recovery.os, "geteuid", return_value=0), \
                self.assertRaisesRegex(ValueError, "unprivileged"):
            self.run_cases({**nothing, "restored": []}, "restored")
        with patch(f"{__name__}.recognize", return_value="afr\nosd\n"), \
                self.assertRaisesRegex(ValueError, "Tesseract English"):
            self.run_cases({**nothing, "restored": []}, "restored")
        with self.assertRaisesRegex(ValueError, "needs 3 GiB of free space"):
            self.run_cases({**nothing, "restored": []}, "restored", free=2 << 30)
        self.assertEqual(list(self.out.glob("*/*/first")), [])


class ContractTests(unittest.TestCase):
    """The runner waits for texts and places that other files define."""

    def test_messages(self):
        account = (ROOT / "profiles/installed/state/identity.py").read_text()
        prompt = (ROOT / "profiles/live/system/usr/lib/softwareos/recovery").read_text()
        # systemd itself names the partition that could not be mounted.
        for source, words in ((account, recovery.NO_ACCOUNT + recovery.TWO_DISKS),
                              (prompt, recovery.NO_HOME[2:])):
            for word in words:
                self.assertIn(word, source.lower())
        self.assertIn('STATE = Path("/var/lib/softwareos/account")', account)
        self.assertEqual({Path(path).parent for path in recovery.ACCOUNT},
                         {Path("/lib/softwareos/account")})

    def test_command_line_and_hash_block(self):
        parts = disk.plan(20480)
        line = installed.command_line(parts, HASH, True).encode()
        self.assertEqual(recovery.CMDLINE.fullmatch(line)[1], HASH.encode())
        groups = parts["system-a"].size * disk.MIB // 4096 // 128
        self.assertEqual(1 + 1 + groups // 128, 130)

    def test_log_escapes_are_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "serial.log").write_text(MOUNTED)
            self.assertEqual(recovery.serial(Path(tmp)), b"[  OK  ] Mounted /home.\n")
        self.assertEqual(recovery.serial(Path("/nonexistent")), b"")

    def test_shared_steps(self):
        """The home moves as step 3 of the recovery steps says."""
        text = (ROOT / "docs/installation/deployment-record.md").read_text()
        home = disk.plan(20480)["home"]
        with patch.object(subprocess, "run") as run:
            recovery.Disk(Path("new"), disk.plan(20480)).take_home(
                recovery.Disk(Path("old"), None))
        command = run.call_args.args[0]
        for word in (f"skip={home.start}", f"seek={home.start}", "bs=1M", "conv=notrunc"):
            self.assertIn(word, command)
            self.assertIn(word, text)
        self.assertIn(f"count={home.size}", command)
        self.assertIn("-b 32768 -B 4096", text)

    def test_login_runner_is_the_reviewed_one(self):
        self.assertIs(recovery.state, state)
        self.assertIs(recovery.boot, boot)


if __name__ == "__main__":
    unittest.main()

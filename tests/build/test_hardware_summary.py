# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tests for the H01 console summary. Synthetic reports only, no devices, probes or privileges."""

import ast
import contextlib
import copy
import io
import json
import os
from pathlib import Path
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import hardware
import hardware_summary as summary
import test_hardware as machines  # Fixture builders only. Its test cases stay in their module.

TOOL = ROOT / "tools/hardware_summary.py"
PRINTABLE = re.compile(r"[\x20-\x7e]*")
PAYLOAD = "\x1b]0;owned\x07\x1b[2J\x9b31m\r\b\x00\u202e\u200b\ufeff\U0001f600\x7f"
UUID = "0f1e2d3c-4b5a-6978-8796-a5b4c3d2e1f0"
MAC = "00:1b:21:3a:4f:5e"
EMAIL = "someone.private@example.org"
USER = "private-user"
HOST = "private-host"
SERIAL = machines.SERIAL_TEXT
PLANTED = (SERIAL, UUID, MAC, EMAIL, USER, HOST)
LAUNCHES = {"subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.fork",
            "os.forkpty", "pty.spawn", "ctypes.dlopen", "socket.__new__", "socket.bind",
            "socket.connect", "socket.sendto"}


class Audit:
    """Record opened paths and process, socket or library launches when enabled."""
    events = None

    @classmethod
    def hook(cls, event, args):
        if cls.events is None:
            return
        if event in ("open", "os.listdir", "os.scandir") and args and \
                isinstance(args[0], (str, bytes, os.PathLike)):
            cls.events.append((event, os.fsdecode(args[0])))
        elif event in LAUNCHES:
            cls.events.append((event, repr(args)[:200]))


sys.addaudithook(Audit.hook)


def nodes(value, path=()):
    """Every path in a decoded report, with at most eight entries of each list."""
    yield path
    if isinstance(value, dict):
        for key, item in value.items():
            yield from nodes(item, path + (key,))
    elif isinstance(value, list):
        for index, item in enumerate(value[:8]):
            yield from nodes(item, path + (index,))


def fact(name, value):
    """A line of the report as it starts on the screen"""
    return f"  {name:<{summary.LABEL}}{value}"


def replaced(report, path, value=None, delete=False):
    result = copy.deepcopy(report)
    if not path:
        return value
    parent = result
    for key in path[:-1]:
        parent = parent[key]
    if delete:
        del parent[path[-1]]
    else:
        parent[path[-1]] = value
    return result


def strings(value, change, path=()):
    """Apply change to every string leaf. Keys are left alone."""
    if isinstance(value, dict):
        return {key: strings(item, change, path + (key,)) for key, item in value.items()}
    if isinstance(value, list):
        return [strings(item, change, path + (index,)) for index, item in enumerate(value)]
    return change(value, path) if isinstance(value, str) else value


class Reports(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.root = self.tmp / "machine"
        self.machine = machines.Machine(self.root)

    def collect(self, **options):
        options.setdefault("declared", machines.declared)
        return hardware.collect(self.root, **options)

    def reference(self):
        """A passing i915 desktop with a hardware renderer and a scripted hotplug watch."""
        _, card = self.machine.intel()
        port = card / "card1-DP-1"
        clock = machines.Clock()
        steps = [
            (1.0, lambda: machines.Machine.plug(port, "connected", machines.make_edid()),
             [machines.kernel_event(96)]),
            (2.0, lambda: machines.Machine.plug(port, "disconnected"),
             [machines.kernel_event(96)]),
        ]
        return self.collect(watch_s=3, interval_s=0.5, clock=clock,
                            monitor=machines.ScriptedMonitor(clock, steps),
                            probe=machines.probe(machines.INTEL_RENDERER, machines.LLVMPIPE))

    def failing(self):
        """An AMD controller with no driver behind simpledrm, booted without UEFI in a VM."""
        self.machine.pci("0000:03:00.0", 0x1002, 0x73ff, boot_vga=True)
        self.machine.simpledrm()
        shutil.rmtree(self.root / "sys/firmware/efi")
        self.machine.write("proc/cpuinfo", "model name\t: Example CPU\nflags\t\t: fpu hypervisor\n")
        return self.collect()

    def write(self, name, content):
        path = self.tmp / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, dict):
            content = json.dumps(content, indent=2) + "\n"
        if isinstance(content, str):
            content = content.encode()
        path.write_bytes(content)
        return path

    def run_main(self, *args, stdin=None):
        out = io.StringIO()
        status = summary.main([str(arg) for arg in args], stdin=stdin, stdout=out)
        return status, out.getvalue()

    def assertBounded(self, lines, width=summary.WIDTH, most=summary.LINES):
        self.assertTrue(lines)
        self.assertLessEqual(len(lines), most)
        for line in lines:
            self.assertLessEqual(len(line), width, line)
            self.assertTrue(PRINTABLE.fullmatch(line), ascii(line))

    def assertPrivate(self, text, *extra):
        for value in PLANTED + extra:
            self.assertNotIn(value, text)

    def summarize(self, report, width=summary.WIDTH, lines=summary.LINES):
        verdict, out = summary.summarize(report, width, lines)
        self.assertIn(verdict, summary.EXIT)
        self.assertBounded(out, width, lines)
        return verdict, "\n".join(out)


class Synthetic(Reports):
    def test_reference_report_passes_with_hardware_details(self):
        report = self.reference()
        path = self.write("report.json", report)
        status, out = self.run_main(path)
        self.assertEqual(status, 0)
        self.assertBounded(out.splitlines())
        lines = out.splitlines()
        self.assertEqual(lines[0], "Result: PASSED - 0 errors, 0 warnings, 1 info "
                                   "(fixture report)")
        for expected in (
                "Findings: 0 unsupported, 0 problem, 1 missing-evidence, 0 note",
                fact("info", "missing-evidence kernel-log-unavailable kernel: Kernel log not"),
                fact("Model", "Example Vendor Example Desktop, BIOS 1.02"),
                fact("Processor", "Example CPU"),
                fact("Kernel", "7.3.8; UEFI 64-bit; no hypervisor detected"),
                fact("PCI", "1 device, 1 display controller; DRM available"),
                fact("Model", "VGA compatible controller"),
                fact("Address", "PCI 0000:00:02.0 [8086:1912] subsystem 1d05:1100 rev 06, boot"),
                fact("Driver", "i915 (native), KMS card1, render renderD129, runtime active"),
                fact("Firmware", "i915: 1 of 2 declared files present"),
                fact("Mesa", "OpenGL iris, crocus, Vulkan none"),
                fact("Renderer", "(hardware) Mesa Intel(R) HD Graphics 530 (SKL GT2), OpenGL ES"),
                fact("Display", "HDMI-A-1 connected, enabled, 1920x1080, 3 modes, EDID EXA 1234"),
                fact("Not connected", "DP-1"),
                fact("Renderer", "2 EGL devices, software llvmpipe (LLVM 23.1.5, 256 bits)"),
                fact("Hotplug", "watched 3 s, uevents listening, 2 DRM events, 10 connector"),
                fact("1.000 s", "card1-DP-1 status disconnected -> connected"),
                fact("2.000 s", "card1-DP-1 status connected -> disconnected"),
                fact("Evidence", "FIXTURE report from synthetic files, not from a machine")):
            self.assertIn(expected, out)
        for absent in ("Problems", "more lines", "arch1"):
            self.assertNotIn(absent, out)
        self.assertIn(report["tool"]["sha256"], "".join(out.split()))
        # Every part has its title at the edge and an empty line above it.
        titles = [index for index, line in enumerate(lines) if line and line[0] != " "]
        self.assertEqual([lines[index].partition(":")[0] for index in titles],
                         ["Result", "Findings", "Computer", "Graphics", "Graphics card 1",
                          "Checks", "Report"])
        self.assertEqual([lines[index - 1] for index in titles[1:]], [""] * 6)

    def test_result_sheet_values_survive_the_console_width(self):
        report = self.reference()
        report["system"]["dmi"].update(bios_vendor="Example BIOS", bios_date="01/02/2026")
        gpu = report["gpus"][0]
        gpu.update(vendor_name="Vendor " * 8, device_name="Device " * 8)
        gpu["reported_versions"] = {
            "vbios_version": "113-D4300100-100", "ce_fw_version": "0x00000000",
            **{f"part{number:02d}_fw_version": f"0x{number:08x}" for number in range(1, 13)}}
        _, out = self.summarize(report, 72, 144)  # As hardware_console.py asks
        self.assertIn(report["tool"]["sha256"], "".join(out.split()))
        text = " ".join(out.split())
        for expected in ("BIOS Example BIOS 1.02 (01/02/2026)", "Processor Example CPU",
                         "[8086:1912] subsystem 1d05:1100 rev 06, boot VGA",
                         ", VGA compatible controller Address PCI 0000:00:02.0",
                         "Versions 14 firmware versions: part01 0x00000001, part02",
                         "part12 0x0000000c, vbios_version 113-D4300100-100"):
            self.assertIn(expected, text)
        self.assertNotIn("ce 0x", text)
        gpu["reported_versions"] = {f"{number:02d}" * 20: "9" * 80 for number in range(64)}
        self.assertIn("...", self.summarize(report, 72, 144)[1])
        gpu["reported_versions"] = {"ce_fw_version": "0x0", "me_fw_version": 7}
        self.assertIn(fact("Versions", "2 firmware versions\n"),
                      self.summarize(report, 72, 144)[1])

    def test_failing_report_orders_errors_before_warnings_and_info(self):
        report = self.failing()
        report["findings"].reverse()  # The summary sorts them again.
        verdict, out = self.summarize(report, 240)
        self.assertEqual(verdict, "FAILED")
        self.assertTrue(out.startswith("Result: FAILED - 3 errors, 2 warnings, "
                                       "1 info (fixture report)"))
        severities = [line.split()[0] for line in out.splitlines()
                      if re.match(r"  (error|warning|info) ", line)]
        self.assertEqual(severities, ["error"] * 3 + ["warning"] * 2 + ["info"])
        out = " ".join(out.split())
        for expected in ("error problem gpu-no-driver 0000:03:00.0: No kernel driver is bound",
                         "warning unsupported not-uefi", "warning unsupported virtual-machine",
                         "Kernel 7.3.8; not booted through UEFI; virtual machine, so "
                         "functional evidence only",
                         "Driver none (none), KMS none, render none",
                         "DRM card0 without PCI parent on simple-framebuffer.0, driver "
                         "simple-framebuffer (firmware)",
                         "Unknown-1 connected", "Framebuffers simpledrmdrmfb",
                         "Renderer not probed. Run the report with --renderer.",
                         "Hotplug not watched. Run the report with --watch SECONDS."):
            self.assertIn(expected, out)
        self.assertNotIn("Problems", out)

    def test_verdict_and_exit_status_match_the_report_tool(self):
        def intel(machine):
            machine.intel()

        def nvidia(machine):
            device = machine.pci("0000:01:00.0", 0x10de, 0x1ff2, driver="nvidia")
            machine.connector(machine.card(device, 1), "DP-1", edid=machines.make_edid())

        def bochs(machine):
            device = machine.pci("0000:00:02.0", 0x1234, 0x1111, driver="bochs-drm",
                                 module="bochs")
            machine.connector(machine.card(device, 0), "Virtual-1", edid=machines.make_edid())
            machine.write("proc/cpuinfo", "model name\t: QEMU\nflags\t\t: fpu hypervisor\n")

        def amd(machine):
            machine.pci("0000:03:00.0", 0x1002, 0x73ff, boot_vga=True)
            machine.simpledrm()

        def empty(machine):
            for folder in ("sys", "proc"):
                for path in sorted((machine.root / folder).rglob("*"), reverse=True):
                    path.unlink() if not path.is_dir() or path.is_symlink() else path.rmdir()

        seen = set()
        for build in (intel, nvidia, bochs, amd, empty):
            for strict in ((), ("--strict",)):
                with self.subTest(machine=build.__name__, strict=bool(strict)):
                    root = self.tmp / f"{build.__name__}{len(strict)}"
                    build(machines.Machine(root))
                    produced = io.StringIO()
                    with contextlib.redirect_stdout(produced):
                        expected = hardware.main(["--root", str(root), "--json", *strict],
                                                 declared=machines.declared)
                    data = produced.getvalue().encode()
                    status, out = self.run_main("-", stdin=io.BytesIO(data))
                    self.assertEqual(status, expected)
                    verdict = json.loads(data)["status"].upper()
                    self.assertTrue(out.startswith(f"Result: {verdict} - "), out)
                    self.assertNotIn("Problems", out)
                    self.assertBounded(out.splitlines())
                    seen.add(status)
        self.assertEqual(seen, {0, 1})

    def test_strict_report_fails_on_warnings(self):
        device = self.machine.pci("0000:00:02.0", 0x1234, 0x1111, driver="bochs-drm",
                                  module="bochs")
        self.machine.connector(self.machine.card(device, 0), "Virtual-1",
                               edid=machines.make_edid())
        verdict, out = self.summarize(self.collect(strict=True), 240)
        self.assertEqual(verdict, "FAILED")
        self.assertIn("1 warning, 1 info (strict) (fixture report)", out)
        self.assertIn(fact("warning", "unsupported virtual-gpu"), out)

    def test_origin_of_the_evidence_is_explicit(self):
        report = self.reference()
        _, fixture = self.summarize(report)
        _, host = self.summarize(dict(report, source="host"))
        _, other = self.summarize(dict(report, source="laptop"))
        self.assertIn("FIXTURE report from synthetic files", fixture)
        self.assertIn(fact("Evidence", "host report from the machine it describes"), host)
        self.assertNotIn("FIXTURE", host)
        self.assertIn("report of unrecorded origin", other)
        self.assertIn("source is not host or fixture", other)

    def test_renderer_kernel_log_and_hotplug_states(self):
        report = self.reference()
        report["renderer"] = {"status": "unavailable", "reason": "probe timed out after 30 s"}
        report["gpus"][0]["renderer"] = None
        report["kernel_log"] = {"status": "read", "records": 812, "drm_errors": ["x"],
                                "firmware_failures": [{"file": "i915/a.bin", "error": -2}],
                                "probe_failures": []}
        report["hotplug"]["uevents"] = "unavailable: Permission denied"
        _, out = self.summarize(report)
        self.assertIn(fact("Renderer", "unavailable, probe timed out after 30 s"), out)
        self.assertEqual(out.count("Renderer "), 1)
        self.assertIn(fact("Kernel log", "812 records, 1 firmware failure, 0 probe failures, 1"),
                      out)
        self.assertIn("uevents unavailable: Permission denied", out)
        report["gpus"][0]["renderer"] = [machines.LLVMPIPE]
        _, out = self.summarize(report)
        self.assertIn(fact("Renderer", "(software) llvmpipe"), out)
        report["gpus"][0]["renderer"] = [{"software": False, "render_node": "renderD129",
                                          "error": "EGL_NOT_INITIALIZED"}]
        _, out = self.summarize(report)
        self.assertIn(fact("Renderer", "(none) EGL_NOT_INITIALIZED"), out)

    def test_failed_services_are_counted_and_named(self):
        for failed, line in (([], "none failed"), (None, "not read"),
                             (["example.service"], "1 failed")):
            _, lines = summary.summarize(self.collect(failed=failed))
            self.assertIn(fact("Services", line), lines)
        self.assertIn(fact("warning", "problem service-failed example.service: This part of the"),
                      "\n".join(lines))

    def test_edid_states_are_described(self):
        report = self.reference()
        connector = next(c for c in report["drm"]["connectors"] if c["name"] == "HDMI-A-1")
        for edid, expected in ((None, "no EDID"),
                               ({"bytes": 100, "valid": False,
                                 "error": "missing header or incomplete 128-byte block"},
                                "EDID missing header or incomplete 128-byte block"),
                               ({"valid": False}, "EDID invalid")):
            connector["edid"] = edid
            _, out = self.summarize(report, 240)
            self.assertIn(f"HDMI-A-1 connected, enabled, 1920x1080, 3 modes, {expected}", out)


class Missing(Reports):
    def test_missing_file_is_unreadable_and_its_path_is_not_printed(self):
        path = self.tmp / "home" / USER / "reports" / "none.json"
        status, out = self.run_main(path)
        self.assertEqual(status, 3)
        self.assertEqual(out.splitlines()[:2], ["Result: UNREADABLE",
                                                fact("Reason", "no report file at the given path.")])
        self.assertPrivate(out)
        self.assertNotIn(str(self.tmp), out)

    def test_empty_blank_directory_and_fifo_inputs(self):
        fifo = self.tmp / "fifo"
        os.mkfifo(fifo)
        cases = {self.write("empty.json", b""): "the report is empty",
                 self.write("blank.json", b" \n\t\n"): "the report is empty",
                 self.tmp: "the report path is not a regular file",
                 fifo: "the report path is not a regular file"}
        previous = signal.signal(signal.SIGALRM, lambda *_: self.fail("reading blocked"))
        self.addCleanup(signal.signal, signal.SIGALRM, previous)
        for path, reason in cases.items():
            with self.subTest(path=path.name):
                signal.alarm(5)
                try:
                    status, out = self.run_main(path)
                finally:
                    signal.alarm(0)
                self.assertEqual(status, 3)
                self.assertIn(fact("Reason", f"{reason}."), out)
                self.assertBounded(out.splitlines())

    def test_each_missing_section(self):
        report = self.reference()
        for key in report:
            with self.subTest(key=key):
                verdict, out = self.summarize(replaced(report, (key,), delete=True))
                if key == "schema":
                    self.assertEqual(verdict, "UNREADABLE")
                    continue
                self.assertEqual(verdict, "UNVERIFIED" if key in ("status", "strict", "findings")
                                 else "PASSED")
                self.assertIn(f"{key} is missing", out)
                self.assertIn("Problems ", out)

    def test_null_sections_are_problems_except_drm(self):
        report = self.reference()
        for key in report:
            if key == "schema":
                continue
            with self.subTest(key=key):
                verdict, out = self.summarize(replaced(report, (key,), None))
                if key == "drm":
                    self.assertEqual(verdict, "PASSED")
                    self.assertIn("DRM not available", out)
                    self.assertNotIn("Problems", out)
                else:
                    self.assertIn(f"{key} is null", out)

    def test_every_nested_field_missing(self):
        report = self.reference()
        paths = [path for path in nodes(report) if path and not isinstance(path[-1], int)]
        self.assertGreater(len(paths), 150)
        for path in paths:
            with self.subTest(path=path):
                self.summarize(replaced(report, path, delete=True), width=72, lines=40)

    def test_findings_missing_or_empty(self):
        report = self.reference()
        verdict, out = self.summarize(dict(report, findings=None))
        self.assertEqual(verdict, "UNVERIFIED")
        self.assertIn("findings unavailable", out)
        self.assertIn(fact("Not verified", "the findings are missing."), out)
        verdict, out = self.summarize(dict(report, findings=[]))
        self.assertEqual(verdict, "PASSED")
        self.assertIn("Findings: none", out)


class Malformed(Reports):
    def test_invalid_documents_are_unreadable(self):
        cases = {
            b"{": "not valid JSON",
            b"report": "not valid JSON",
            b"\xff\xfe{}": "not UTF-8 text",
            "\ufeff{}".encode(): "not valid JSON",
            b"[]": "not a JSON object",
            b'"text"': "not a JSON object",
            b"null": "not a JSON object",
            b"42": "not a JSON object",
            b'{"schema": NaN}': "outside JSON or Python limits",
            b'{"schema": 1, "strict": Infinity}': "outside JSON or Python limits",
            b'{"schema": 1, "status": "passed", "status": "failed"}': "repeats a key",
            b'{"schema": 1, "n": ' + b"9" * 5000 + b"}": "outside JSON or Python limits",
            b"[" * 100000 + b"]" * 100000: "nested too deeply",
            b"{}": "no schema field",
            b'{"schema": 2}': "schema 2 is not supported",
            b'{"schema": "1"}': "schema is not a whole number",
            b'{"schema": true}': "schema is not a whole number",
            b'{"schema": 1.0}': "schema is not a whole number",
            b'{"schema": ' + b"7" * 4000 + b"}": "is not supported",
        }
        for data, reason in cases.items():
            with self.subTest(data=data[:40]):
                status, out = self.run_main("-", stdin=io.BytesIO(data))
                self.assertEqual(status, 3)
                self.assertIn(reason, out)
                self.assertTrue(out.startswith("Result: UNREADABLE\n  Reason  "))
                self.assertBounded(out.splitlines())

    def test_truncated_report_is_unreadable(self):
        data = (json.dumps(self.reference(), indent=2) + "\n").encode()
        for fraction in (0.01, 0.5, 0.99):
            with self.subTest(fraction=fraction):
                verdict, out = summary.summarize_bytes(data[:int(len(data) * fraction)])
                self.assertEqual(verdict, "UNREADABLE")
                self.assertIn("not valid JSON", out[1])

    def test_recorded_result_must_agree_with_findings(self):
        passing, failing = self.reference(), self.failing()
        cases = ((dict(passing, status="failed"), "records failed but its findings mean passed"),
                 (dict(failing, status="passed"), "records passed but its findings mean failed"),
                 (dict(passing, status="PASSED"), "recorded result is missing or not passed"),
                 (dict(passing, status=True), "recorded result is missing or not passed"),
                 (dict(passing, strict="yes"), "does not record whether it was strict"),
                 (dict(passing, strict=None), "does not record whether it was strict"))
        for report, reason in cases:
            with self.subTest(reason=reason):
                verdict, out = self.summarize(report, 240)
                self.assertEqual(verdict, "UNVERIFIED")
                self.assertEqual(summary.EXIT[verdict], 1)
                self.assertRegex(out.splitlines()[1], f"^  Not verified  .*{reason}")

    def test_severity_must_match_the_fixed_code_table(self):
        report = self.failing()
        for finding in report["findings"]:
            if finding["severity"] in ("error", "warning"):
                finding["severity"], finding["category"] = "info", "note"
        report["status"] = "passed"
        verdict, out = self.summarize(report)
        self.assertEqual(verdict, "UNVERIFIED")
        self.assertIn("5 findings malformed or disagreeing with the fixed severity", out)
        self.assertIn("findings has 5 malformed entries", out)

    def test_unknown_code_from_a_newer_tool_is_shown(self):
        report = self.reference()
        report["findings"].append({"severity": "warning", "category": "problem",
                                   "code": "future-check", "subject": "card1",
                                   "message": "A later schema 1 check."})
        verdict, out = self.summarize(report)
        self.assertEqual(verdict, "PASSED")
        self.assertIn(fact("warning", "problem future-check card1: A later schema 1 check."), out)
        report["strict"] = True
        self.assertEqual(self.summarize(report)[0], "UNVERIFIED")
        report["status"] = "failed"
        self.assertEqual(self.summarize(report)[0], "FAILED")

    def test_malformed_findings_are_counted_not_shown(self):
        report = self.reference()
        good = report["findings"][0]
        report["findings"] += [
            "error", None, [good], dict(good, severity="fatal"), dict(good, category="other"),
            dict(good, code="Bad Code"), dict(good, code=""), dict(good, subject=3),
            dict(good, message=["x"]), dict(good, severity=["error"]),
            {key: value for key, value in good.items() if key != "message"},
            dict(good, code="future-check", severity="fatal"),
            dict(good, code="future-check", category="other")]
        verdict, out = self.summarize(report)
        self.assertEqual(verdict, "UNVERIFIED")
        self.assertIn("0 errors, 0 warnings, 1 info", out)
        self.assertIn("findings has 13 malformed entries", out)
        self.assertNotIn("future-check", out)
        self.assertNotIn("Bad Code", out)

    def test_wrong_types_in_every_field(self):
        report = self.reference()
        bad = (None, True, -1, 2**70, 1.5, float("nan"), float("inf"), "x" * 5000, PAYLOAD,
               [], [PAYLOAD], {}, {"x": [{}]})
        paths = list(nodes(report))
        for path in paths:
            for value in bad:
                with self.subTest(path=path, value=repr(value)[:20]):
                    verdict, out = self.summarize(replaced(report, path, value), 64, 30)
                    self.assertNotIn("owned\x07", out)
                    if path == ():
                        self.assertEqual(verdict, "UNREADABLE")

    def test_seeded_fuzz_of_a_real_report(self):
        rng = random.Random(1201)
        base = self.reference()
        base["system"]["dmi"]["product_serial"] = SERIAL
        values = [None, True, False, 0, -7, 10**10, 1e308, "", PAYLOAD, "x" * 999, UUID,
                  f"serial: {SERIAL}", f"/home/{USER}/x", [], {}, [PAYLOAD, 3], {"name": EMAIL}]
        for _ in range(400):
            report = copy.deepcopy(base)
            for _ in range(rng.randint(1, 6)):
                paths = [path for path in nodes(report) if path]
                path = rng.choice(paths)
                if rng.random() < 0.3 and not isinstance(path[-1], int):
                    report = replaced(report, path, delete=True)
                else:
                    report = replaced(report, path, copy.deepcopy(rng.choice(values)))
            width, lines = rng.choice((40, 80, 133)), rng.choice((5, 24, 60))
            verdict, out = self.summarize(report, width, lines)
            self.assertPrivate(out)


class Oversized(Reports):
    def test_file_over_the_limit_is_refused_before_reading(self):
        path = self.tmp / "sparse.json"
        with open(path, "wb") as stream:
            stream.truncate(2**30)
        started = time.monotonic()
        status, out = self.run_main(path)
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(status, 3)
        self.assertIn("the report file is larger than 4 MiB", out)

    def test_limit_is_inclusive(self):
        document = json.dumps(self.reference()).encode()
        exact = document + b" " * (summary.SIZE_LIMIT - len(document))
        status, out = self.run_main(self.write("exact.json", exact))
        self.assertEqual((status, out.split(" - ")[0]), (0, "Result: PASSED"))
        status, out = self.run_main(self.write("over.json", exact + b" "))
        self.assertEqual(status, 3)
        status, out = self.run_main("-", stdin=io.BytesIO(exact + b" "))
        self.assertIn("standard input is larger than 4 MiB", out)

    def test_endless_standard_input_is_read_with_a_bound(self):
        class Endless:
            requested = []

            def read(self, size=-1):
                self.requested.append(size)
                return b" " * (size if size >= 0 else 2**40)

        status, out = self.run_main("-", stdin=Endless())
        self.assertEqual(status, 3)
        self.assertEqual(Endless.requested, [summary.SIZE_LIMIT + 1])

    def test_huge_lists_and_strings_stay_within_bounds(self):
        report = self.reference()
        big = "w" * 2**20
        finding = {"severity": "error", "category": "problem", "code": "gpu-no-kms",
                   "subject": big, "message": big}
        report["findings"] = [finding] * 20000 + report["findings"]
        report["status"] = "failed"
        report["gpus"] = report["gpus"] * 1000
        report["gpus"][0]["device_name"] = big
        report["gpus"][0]["firmware"] *= 50
        report["drm"]["connectors"] *= 5000
        report["drm"]["cards"] *= 5000
        report["hotplug"]["transitions"] *= 5000
        report["kernel"]["cmdline"] = ["video=" + big] * 1000
        started = time.monotonic()
        for width, lines in ((40, 5), (80, 60), (240, 1000)):
            with self.subTest(width=width, lines=lines):
                verdict, out = self.summarize(report, width, lines)
                self.assertEqual(verdict, "FAILED")
                self.assertTrue(out.replace("\n    ", " ").startswith(
                    "Result: FAILED - 20000 errors"), out)
                self.assertRegex(out.splitlines()[-1], r"\[\d+ more lines; see the JSON report\]")
        self.assertLess(time.monotonic() - started, 20)
        _, out = self.summarize(report, 240, 1000)
        self.assertIn("drm.connectors has 10000 entries; the first 64 are shown", out)
        report["findings"] = report["findings"][-1:]
        report["status"] = "passed"
        _, out = self.summarize(report, 240, 1000)
        self.assertIn("992 more display controllers not shown", out)
        self.assertEqual(sum(line.startswith("Graphics card ") for line in out.splitlines()),
                         summary.GPU_LIMIT)
        self.assertIn("46 more firmware modules", out)
        self.assertIn("49990 more connector changes", out)

    def test_entries_past_the_caps_are_not_examined(self):
        report = self.reference()
        report["drm"]["connectors"] = ["junk"] * 10000
        report["gpus"] += ["junk"] * 10000
        _, out = self.summarize(report, 240, 1000)
        self.assertIn(fact("Problems", f"{summary.CONNECTOR_LIMIT + summary.GPU_LIMIT}:"), out)
        self.assertIn("drm.connectors has 10000 entries; the first 64 are shown", out)

    def test_one_entry_wraps_to_a_bounded_number_of_lines(self):
        report = self.reference()
        report["findings"][0]["message"] = " ".join(["word"] * 200)
        _, out = self.summarize(report, 40, 1000)
        lines = out.splitlines()
        first = next(i for i, line in enumerate(lines) if line.startswith("  info "))
        self.assertTrue(lines[first + summary.ITEM_LINES - 1].endswith("..."))
        self.assertEqual(lines[first + summary.ITEM_LINES:][:2], ["", "Computer"])

    def test_width_and_line_options_are_bounded(self):
        report, path = self.failing(), None
        path = self.write("report.json", report)
        for width in (40, 57, 80, 132, 240):
            for lines in (5, 12, 60, 1000):
                with self.subTest(width=width, lines=lines):
                    status, out = self.run_main(path, "--width", width, "--lines", lines)
                    self.assertEqual(status, 1)
                    self.assertBounded(out.splitlines(), width, lines)
        for args in (("--width", 39), ("--width", 241), ("--lines", 4), ("--lines", 1001),
                     ("--width", "wide")):
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as raised:
                    self.run_main(path, *args)
                self.assertEqual(raised.exception.code, 2)
        for width, lines in ((39, 60), (80, 4), (80.0, 60), (True, 60)):
            with self.assertRaises(ValueError):
                summary.summarize(report, width, lines)

    def test_short_output_keeps_the_verdict_and_errors_first(self):
        _, out = self.summarize(self.failing(), 80, 8)
        lines = out.splitlines()
        self.assertEqual(len(lines), 8)
        self.assertTrue(lines[0].startswith("Result: FAILED"))
        self.assertTrue(any(line.startswith(fact("error", "problem gpu-no-driver")) for line in lines))
        self.assertRegex(lines[-1], r"^\[\d+ more lines; see the JSON report\]$")


class TerminalControl(Reports):
    def test_control_sequences_in_every_string_are_escaped(self):
        report = self.reference()
        hostile = strings(report, lambda value, path: value + PAYLOAD)
        for width in (40, 80, 240):
            verdict, out = self.summarize(hostile, width, 1000)
            self.assertEqual(verdict, "UNVERIFIED")  # The status itself is no longer valid.
        descriptive = strings(report, lambda value, path: value + PAYLOAD
                              if path[-1] in ("device_name", "message", "renderer", "name")
                              else value)
        descriptive["gpus"][0]["vendor_name"] = "Soci\u00e9t\u00e9"
        verdict, out = self.summarize(descriptive, 240, 1000)
        self.assertEqual(verdict, "PASSED")
        self.assertIn("\\x1b]0;owned\\x07\\x1b[2J\\x9b31m\\x0d\\x08\\x00\\u202e\\u200b\\ufeff"
                      "\\U0001f600\\x7f", out)
        self.assertIn(fact("Model", "Soci\\xe9t\\xe9, VGA compatible controller"), out)

    def test_control_characters_in_keys_never_reach_output(self):
        report = self.reference()
        report["system"]["dmi"][PAYLOAD] = "owned"
        report["gpus"][0][PAYLOAD] = "owned"
        report["gpus"][0]["firmware"][0]["by_directory"][PAYLOAD] = {"present": 0}
        report[PAYLOAD] = "owned"
        verdict, out = self.summarize(report)
        self.assertEqual(verdict, "PASSED")
        self.assertNotIn("owned", out)

    def test_backslashes_are_escaped_so_escapes_cannot_be_forged(self):
        report = self.reference()
        report["gpus"][0]["device_name"] = "\\x1b[2J"
        _, out = self.summarize(report)
        self.assertIn("\\\\x1b[2J", out)

    def test_command_line_output_is_ascii(self):
        report = strings(self.reference(), lambda value, path: value + "\u00e9\u202e"
                         if path[-1] == "message" else value)
        status, out = self.run_main(self.write("report.json", report))
        self.assertEqual(status, 0)
        self.assertTrue(out.isascii())
        self.assertBounded(out.splitlines())


class Privacy(Reports):
    def test_identifiers_in_a_foreign_report_are_never_printed(self):
        report = self.reference()
        digest = next(c for c in report["drm"]["connectors"] if c["edid"])["edid"][
            "redacted_sha256"]
        report["system"]["dmi"].update(product_serial=SERIAL, product_uuid=UUID,
                                       board_serial=SERIAL, chassis_asset_tag=SERIAL)
        report["system"]["hostname"] = HOST
        report["gpus"][0]["serial"] = SERIAL
        report["kernel"]["cmdline"] = [f"root=UUID={UUID}", f"cryptdevice=UUID={UUID}:root",
                                       f"systemd.hostname={HOST}", f"rd.luks.uuid={UUID}",
                                       f"i915.enable_psr=0 root=UUID={UUID}", "i915.enable_psr=0",
                                       "nomodeset", f"video=HDMI-A-1:{EMAIL}",
                                       "video=DP-1:1920x1080@59.94"]
        for connector in report["drm"]["connectors"]:
            if connector["edid"]:
                connector["edid"].update(serial=SERIAL, serial_text=SERIAL)
        report["findings"][0]["message"] = (
            f"serial: {SERIAL}; S/N={SERIAL}; Serial Number {SERIAL}; asset tag #{SERIAL}; "
            f"uuid {UUID}; MAC {MAC.upper()} or {MAC.replace(':', '-')}; mail {EMAIL}; "
            f"files /home/{USER}/report.json and /var/home/{USER}/x")
        report["findings"][0]["subject"] = f"/home/{USER}"
        report["renderer"] = {"status": "unavailable", "reason": f"cannot open /home/{USER}/.drirc"}
        report["hotplug"]["uevents"] = f"unavailable: {EMAIL}"
        verdict, out = self.summarize(report, 240, 1000)
        self.assertEqual(verdict, "PASSED")
        self.assertPrivate(out, MAC.upper(), MAC.replace(":", "-"), digest[:12])
        self.assertIn("Boot options   i915.enable_psr=0 nomodeset video=HDMI-A-1:<email> "
                      "video=DP-1:1920x1080@59.94", out)
        for placeholder in ("serial: <redacted>", "S/N=<redacted>", "Serial Number <redacted>",
                            "asset tag #<redacted>", "<uuid>", "MAC <mac> or <mac>",
                            "mail <email>", "/home/<user>/report.json", "/var/home/<user>/x",
                            "cannot open /home/<user>/.drirc"):
            self.assertIn(placeholder, out)

    def test_edid_serial_from_a_real_report_never_appears(self):
        report = self.reference()
        _, out = self.summarize(report, 240, 1000)
        self.assertPrivate(out, f"{machines.SERIAL:08x}", str(machines.SERIAL))
        self.assertIn('EDID EXA 1234 "Example 24"', out)

    def test_identifier_split_by_the_length_bound_is_dropped(self):
        cut = 2 * summary.MESSAGE_LIMIT + 64
        prefix = "x " * 9
        message = prefix + (UUID + " ") * 18 + UUID
        self.assertEqual(len(prefix) + 37 * 18, cut - 20)
        report = self.reference()
        report["findings"][0]["message"] = message + " " + "y" * 100
        _, out = self.summarize(report, 240, 1000)
        self.assertIn("<uuid> <uuid>...", out)
        self.assertNotIn(UUID[:8], out)
        self.assertNotIn(UUID[:20], out)


class Boundary(Reports):
    def test_summary_opens_only_the_report_and_starts_nothing(self):
        path = self.write("report.json", self.reference())
        data = path.read_bytes()
        self.run_main(path)  # Warm up lazy standard library imports.
        Audit.events = []
        try:
            status, _ = self.run_main(path)
            from_file = list(Audit.events)
            Audit.events = []
            self.run_main("-", stdin=io.BytesIO(data))
            from_stdin = list(Audit.events)
        finally:
            Audit.events = None
        self.assertEqual(status, 0)
        self.assertEqual(from_file, [("open", str(path))])
        self.assertEqual(from_stdin, [])

    def test_report_file_is_left_unchanged(self):
        path = self.write("report.json", self.failing())
        os.chmod(path, 0o444)
        before = (path.read_bytes(), os.stat(path))
        self.run_main(path)
        after = (path.read_bytes(), os.stat(path))
        self.assertEqual(before[0], after[0])
        self.assertEqual((before[1].st_ino, before[1].st_mtime_ns, before[1].st_mode),
                         (after[1].st_ino, after[1].st_mtime_ns, after[1].st_mode))

    def test_module_imports_only_what_it_needs(self):
        tree = ast.parse(TOOL.read_text())
        imported = {alias.name.split(".")[0] for node in ast.walk(tree)
                    if isinstance(node, (ast.Import, ast.ImportFrom))
                    for alias in (node.names if isinstance(node, ast.Import) else
                                  [ast.alias(node.module or "")])}
        self.assertEqual(imported, {"argparse", "json", "math", "os", "re", "stat", "sys",
                                    "textwrap"})

    def test_tables_match_the_report_tool(self):
        self.assertEqual(summary.SCHEMA, hardware.SCHEMA)
        self.assertEqual(summary.CODES, hardware.CODES)
        self.assertEqual(summary.SEVERITIES, hardware.SEVERITIES)
        self.assertEqual(summary.CATEGORIES, hardware.CATEGORIES)
        self.assertEqual(summary.GPU_MODULES, hardware.GPU_MODULES)
        self.assertEqual(summary.CMDLINE_PREFIXES, hardware.CMDLINE_PREFIXES)
        self.assertEqual((summary.SOFTWARE_RENDERER.pattern, summary.SOFTWARE_RENDERER.flags),
                         (hardware.SOFTWARE_RENDERER.pattern, hardware.SOFTWARE_RENDERER.flags))
        self.assertEqual(set(summary.SECTIONS), set(self.reference()))

    def test_graphics_options_match_the_report_tool(self):
        tokens = ("nomodeset", "video=DP-1:1920x1080@60", "fbcon=map:1", "i915.modeset=0",
                  "amdgpu.dc=1", "nvidia-drm.modeset=1", "modprobe.blacklist=nouveau",
                  "module_blacklist=radeon", "initcall_blacklist=simpledrm_platform_driver_init",
                  "root=UUID=abcd", "quiet", "systemd.hostname=x", "usbcore.autosuspend=-1",
                  "i915", "i915.", "rd.driver.blacklist=nouveau", "BOOT_IMAGE=/vmlinuz-linux")
        for token in tokens:
            with self.subTest(token=token):
                self.assertEqual(summary.graphics_option(token),
                                 hardware.cmdline_tokens(token) == [token])

    def test_runs_alone_in_isolated_mode(self):
        path = self.write("report.json", self.reference())
        env = {"PATH": os.defpath, "LC_ALL": "C"}
        command = [sys.executable, "-I", "-B", str(TOOL)]
        result = subprocess.run(command + [str(path), "--width", "60"], cwd=self.tmp, env=env,
                                capture_output=True, timeout=60, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, b"")
        self.assertTrue(result.stdout.startswith(b"Result: PASSED"))
        self.assertBounded(result.stdout.decode("ascii").splitlines(), 60)
        result = subprocess.run(command + ["-"], input=b"[]", cwd=self.tmp, env=env,
                                capture_output=True, timeout=60, check=False)
        self.assertEqual(result.returncode, 3)
        self.assertIn(b"the report is not a JSON object.", result.stdout)
        result = subprocess.run(command + ["--lines", "2", str(path)], cwd=self.tmp, env=env,
                                capture_output=True, timeout=60, check=False)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, b"")


if __name__ == "__main__":
    unittest.main()

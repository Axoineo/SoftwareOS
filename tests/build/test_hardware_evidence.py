# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tests for the offline H01 evidence review. Synthetic reports only, no devices or guests.

Most reports come from tools/hardware.py's own collect() on fixture trees with a scripted
renderer probe, uevent monitor and clock, then marked as host reports. The review is the
thing under test, so its input is the report the real tool writes.
"""

import contextlib
import copy
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_hardware_evidence as evidence
import hardware
from test_hardware import (INTEL_RENDERER, LLVMPIPE, Audit, Clock, Machine, ScriptedMonitor,
                           declared, kernel_event, make_edid, probe)

KMSG = "6,1,1,-;i915 0000:00:02.0: [drm] Initialized i915 1.6.0 for 0000:00:02.0 on minor 1\n"
AMD_RENDERER = {"software": False, "render_node": "renderD128", "drm_device": "card0",
                "egl": "1.5", "egl_vendor": "Mesa Project", "vendor": "AMD",
                "renderer": "AMD Radeon RX 6600 (radeonsi, navi23, LLVM 23.1.7, DRM 3.64)",
                "version": "OpenGL ES 3.2 Mesa 26.3.2"}
NOUVEAU_RENDERER = {"software": False, "render_node": "renderD130", "drm_device": "card2",
                    "egl": "1.5", "egl_vendor": "Mesa Project", "vendor": "Mesa",
                    "renderer": "NV167", "version": "OpenGL ES 3.2 Mesa 26.3.2"}
MAX_LINES = 3 + len(evidence.REQUIREMENTS) + 1 + 2 * evidence.REASON_LIMIT + 1
SECRET = "\x1b]0;SECRET\x07 /home/someone SN0042XYZ SECRET"


def drm_event(card="card1", connector=None, hotplug=True):
    """A kernel DRM uevent from any card, with or without HOTPLUG=1 and CONNECTOR."""
    path = f"/devices/pci0000:00/0000:00:02.0/drm/{card}"
    fields = [f"change@{path}", "ACTION=change", f"DEVPATH={path}", "SUBSYSTEM=drm",
              f"DEVNAME=dri/{card}", "DEVTYPE=drm_minor", "SEQNUM=7"]
    if hotplug:
        fields.append("HOTPLUG=1")
    if connector is not None:
        fields.append(f"CONNECTOR={connector}")
    return "\0".join(fields).encode() + b"\0"


def refresh(report):
    """Recompute findings and status with the report's own rules after a deliberate edit."""
    report["findings"] = hardware.analyse(report)
    failing = {"error", "warning"} if report["strict"] else {"error"}
    report["status"] = "failed" if any(f["severity"] in failing for f in report["findings"]) \
        else "passed"
    return report


def leaves(node, prefix=()):
    """Yield the path of every value in a decoded JSON document."""
    if prefix:
        yield prefix
    if isinstance(node, dict):
        for key, value in node.items():
            yield from leaves(value, prefix + (key,))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from leaves(value, prefix + (index,))


def lookup(document, path):
    for key in path:
        document = document[key]
    return document


def replace(document, path, value):
    lookup(document, path[:-1])[path[-1]] = value


def delete(document, path):
    del lookup(document, path[:-1])[path[-1]]


class Evidence(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.machine = Machine(self.root)
        self.clock = Clock()

    # Machines

    def intel(self, render=True):
        """The reference i915 desktop: HDMI-A-1 connected (ID 95) and DP-1 idle (ID 96)."""
        if render:
            device, card = self.machine.intel()
        else:
            device = self.machine.pci("0000:00:02.0", 0x8086, 0x1912, driver="i915",
                                      boot_vga=True)
            card = self.machine.card(device, 1, render=False)
            self.machine.connector(card, "HDMI-A-1", edid=make_edid(), connector_id=95)
            self.machine.connector(card, "DP-1", status="disconnected", connector_id=96)
            self.machine.firmware("i915/skl_dmc_ver1_27.bin.zst")
        self.machine.write("dev/kmsg", KMSG)
        return device, card

    def two_monitors(self):
        """The reference desktop with a second monitor on DP-1."""
        device, card = self.intel()
        Machine.plug(card / "card1-DP-1", "connected", make_edid(product=0x5678))
        return device, card

    def amd(self):
        device = self.machine.pci("0000:03:00.0", 0x1002, 0x73FF, driver="amdgpu",
                                  boot_vga=True)
        card = self.machine.card(device, 0)
        self.machine.connector(card, "DP-1", edid=make_edid(), connector_id=100)
        self.machine.firmware("amdgpu/dimgrey_cavefish_sos.bin")
        self.machine.write("dev/kmsg", KMSG)
        return device, card

    def nouveau(self, render=True, address="0000:01:00.0"):
        """A render-only discrete GPU, as in a hybrid laptop."""
        device = self.machine.pci(address, 0x10DE, 0x1FF2, driver="nouveau")
        self.machine.card(device, 2, render=render)
        self.machine.firmware("nvidia/tu117/gsp/booter_load-535.113.01.bin")
        return device

    # Watches and reports

    @staticmethod
    def cycle(port, events=(), edid=None, unplug=1.0, replug=3.0):
        """Unplug and replug a port, sending the given uevents with each change."""
        monitor = make_edid() if edid is None else edid
        return [(unplug, lambda: Machine.plug(port, "disconnected"), list(events)),
                (replug, lambda: Machine.plug(port, "connected", monitor), list(events))]

    def waiter(self, steps):
        """Polling without netlink: the clock advances and scheduled changes apply."""
        steps, start = list(steps), self.clock.now

        def wait(seconds):
            self.clock.now += seconds
            while steps and steps[0][0] <= self.clock.now - start:
                steps.pop(0)[1]()
        return wait

    def collect(self, steps=(), watch_s=5, devices=(INTEL_RENDERER, LLVMPIPE), monitor=True,
                declared_fn=declared, renderer=True, host=True, rendering=None):
        options = {"declared": declared_fn}
        if watch_s:
            options.update(watch_s=watch_s, interval_s=0.5, clock=self.clock)
            if monitor:
                options["monitor"] = ScriptedMonitor(self.clock, list(steps))
            else:
                options.update(monitor=None, monitor_reason="Permission denied",
                               wait=self.waiter(steps))
        if rendering is not None:
            options["probe"] = lambda: rendering
        elif renderer:
            options["probe"] = probe(*devices)
        # A saved report is JSON. The round trip also unshares the renderer entries that
        # collect() places in both the probe and the GPU.
        report = json.loads(json.dumps(hardware.collect(self.root, **options)))
        if host:
            report["source"] = "host"
        return report

    def complete(self, **options):
        _, card = self.intel()
        return self.collect(self.cycle(card / "card1-HDMI-A-1", [kernel_event(95)]), **options)

    # Results

    def check_output(self, result):
        """Every result renders as bounded printable ASCII and keeps its fixed promises."""
        self.assertIn(result["verdict"], evidence.VERDICTS)
        self.assertIs(result["qualifies"], False)
        self.assertEqual(set(result["requirements"]), set(evidence.REQUIREMENTS))
        lines = evidence.render(result)
        self.assertLessEqual(len(lines), MAX_LINES)
        self.assertIn(evidence.NOTICE, lines)
        for line in lines:
            self.assertLessEqual(len(line), 160, line)
            self.assertTrue(all(32 <= ord(char) < 127 for char in line), line)
        for reason in result["reasons"]:
            kind, requirement, message = evidence.REASONS[reason["code"]]
            self.assertEqual((reason["kind"], reason["message"]), (kind, message))
            self.assertIn(reason["requirement"], evidence.REQUIREMENTS)
        return lines

    def review(self, report, digest=None):
        result = evidence.review(report, digest)
        self.check_output(result)
        return result

    def expect(self, report, verdict, *codes, absent=()):
        """Review report and require the verdict and every reason code given."""
        result = self.review(report)
        found = {reason["code"] for reason in result["reasons"]}
        self.assertEqual(result["verdict"], verdict, result["reasons"])
        for code in codes:
            self.assertIn(code, found, result["reasons"])
        for code in absent:
            self.assertNotIn(code, found, result["reasons"])
        return result


class Complete(Evidence):
    def test_physical_intel_report_with_every_piece_of_evidence_is_complete(self):
        report = self.complete()
        self.assertEqual((report["status"], report["findings"]), ("passed", []))
        result = self.expect(report, "COMPLETE", "tool-digest-unchecked")
        self.assertEqual(set(result["requirements"].values()), {"met"})
        self.assertEqual([r["kind"] for r in result["reasons"]], ["note"])
        reviewed = self.review(report, report["tool"]["sha256"])
        self.assertEqual((reviewed["verdict"], reviewed["reasons"]), ("COMPLETE", []))

    def test_complete_never_qualifies_and_says_so(self):
        result = self.review(self.complete())
        lines = evidence.render(result)
        self.assertEqual(lines[:2], ["H01 evidence review: COMPLETE", evidence.NOTICE])
        self.assertIs(result["qualifies"], False)
        self.assertNotIn("qualified", " ".join(lines).replace("never qualifies", ""))

    def test_another_tool_digest_is_not_reviewed(self):
        report = self.complete()
        result = evidence.review(report, "0" * 64)
        self.assertEqual(result["verdict"], "INCOMPLETE")
        self.assertEqual([r["code"] for r in result["reasons"]], ["tool-not-reviewed"])
        with self.assertRaises(ValueError):
            evidence.review(report, "ABC")

    def test_amd_report_is_complete_through_the_same_rules(self):
        _, card = self.amd()
        steps = self.cycle(card / "card0-DP-1", [drm_event("card0", 100)])
        report = self.collect(steps, devices=(AMD_RENDERER, LLVMPIPE))
        self.expect(report, "COMPLETE")

    def test_hybrid_machine_is_judged_on_the_gpu_that_drives_the_display(self):
        _, card = self.intel()
        self.nouveau()
        steps = self.cycle(card / "card1-HDMI-A-1", [kernel_event(95)])
        report = self.collect(steps, devices=(INTEL_RENDERER, NOUVEAU_RENDERER, LLVMPIPE))
        self.assertIn("render-only", {f["code"] for f in report["findings"]})
        self.expect(report, "COMPLETE")

    def test_renderer_output_and_hotplug_must_share_one_gpu(self):
        # The integrated GPU drives the display but has no render node. The discrete GPU
        # renders but has no outputs. Each holds part of the evidence, neither holds all. The
        # discrete GPU comes first, so the choice cannot rest on order alone.
        _, card = self.intel(render=False)
        self.nouveau(address="0000:00:01.0")
        steps = self.cycle(card / "card1-HDMI-A-1", [kernel_event(95)])
        report = self.collect(steps, devices=(NOUVEAU_RENDERER, LLVMPIPE))
        self.assertEqual(report["status"], "passed", report["findings"])
        result = self.expect(report, "INCOMPLETE", "no-render-node",
                             absent=("no-connected-output",))
        self.assertEqual(result["requirements"]["native-renderer"], "not met")
        self.assertEqual(result["requirements"]["connected-output"], "met")
        self.assertEqual(result["requirements"]["hotplug-cycle"], "met")

    def test_unreadable_kernel_log_is_a_recorded_limitation_not_a_gap(self):
        _, card = self.machine.intel()  # No /dev/kmsg, as for the live user
        report = self.collect(self.cycle(card / "card1-HDMI-A-1", [kernel_event(95)]))
        self.assertEqual(report["kernel_log"]["status"], "unavailable")
        result = self.expect(report, "COMPLETE", "kernel-log-unread")
        self.assertEqual(result["requirements"]["firmware"], "met")

    def test_drm_errors_in_the_kernel_log_are_noted(self):
        self.machine.write("dev/kmsg", KMSG + "3,2,2,-;i915 0000:00:02.0: [drm] *ERROR* CPU "
                           "pipe A FIFO underrun\n")
        _, card = self.machine.intel()
        report = self.collect(self.cycle(card / "card1-HDMI-A-1", [kernel_event(95)]))
        self.expect(report, "COMPLETE", "kernel-drm-errors")

    def test_failed_services_must_match_their_findings(self):
        report = self.complete()
        report["system"]["failed_services"] = ["example.service"]
        self.expect(report, "INCONSISTENT", "finding-disagrees")
        self.expect(refresh(report), "COMPLETE")
        report["system"]["failed_services"] = []
        self.expect(report, "INCONSISTENT", "finding-disagrees")
        report["system"]["failed_services"] = [7]
        self.expect(report, "MALFORMED", "field-type")

    def test_firmware_failure_of_another_device_does_not_block(self):
        # A failure that names no device raises firmware-load-failed and blocks. A report may
        # instead attribute one to another PCI function, without a finding. The log line names
        # no device, so this holds with or without that change to tools/hardware.py.
        self.machine.write("dev/kmsg", KMSG + "3,2,2,-;Direct firmware load for "
                           "iwlwifi-so-a0-gf-a0-89.ucode failed with error -2\n")
        _, card = self.machine.intel()
        report = self.collect(self.cycle(card / "card1-HDMI-A-1", [kernel_event(95)]))
        self.expect(report, "INCOMPLETE", "firmware-load-failed", "report-not-passed")
        report["kernel_log"]["firmware_failures"][0]["other_device"] = True
        report["findings"] = [f for f in report["findings"]
                              if f["code"] != "firmware-load-failed"]
        report["status"] = "passed"
        self.expect(report, "COMPLETE")

    def test_force_option_for_another_connector_does_not_exclude_this_one(self):
        self.machine.write("proc/cmdline", "root=UUID=0123 video=DP-1:e quiet\n")
        report = self.complete()
        self.assertEqual(report["kernel"]["cmdline"], ["video=DP-1:e"])
        self.expect(report, "COMPLETE")


class PhysicalSource(Evidence):
    def test_fixture_report_from_the_command_line_never_counts(self):
        self.intel()
        output = self.root.parent / f"{self.root.name}-report.json"
        self.addCleanup(lambda: output.unlink(missing_ok=True))
        with contextlib.redirect_stdout(io.StringIO()):
            hardware.main(["--root", str(self.root), "--output", str(output)])
        result = evidence.review_file(output)
        self.check_output(result)
        codes = {r["code"] for r in result["reasons"]}
        self.assertEqual(result["verdict"], "INCOMPLETE")
        self.assertLessEqual({"fixture-source", "firmware-unknown", "renderer-not-probed",
                              "hotplug-not-watched"}, codes)
        self.assertEqual(result["requirements"]["physical-source"], "not met")

    def test_fixture_source_is_excluded_even_with_complete_evidence(self):
        self.expect(self.complete(host=False), "INCOMPLETE", "fixture-source")

    def test_hypervisor_is_excluded(self):
        self.machine.write("proc/cpuinfo",
                           "model name\t: Example CPU\nflags\t\t: fpu hypervisor\n")
        report = self.complete()
        self.assertIn("virtual-machine", {f["code"] for f in report["findings"]})
        self.expect(report, "INCOMPLETE", "virtual-machine")

    def test_virtual_firmware_names_are_excluded_without_the_hypervisor_flag(self):
        self.machine.write("sys/class/dmi/id/sys_vendor", "QEMU\n")
        self.machine.write("sys/class/dmi/id/product_name", "Standard PC (Q35 + ICH9, 2009)\n")
        report = self.complete()
        self.assertFalse(report["system"]["virtual_machine"])
        self.expect(report, "INCOMPLETE", "virtual-dmi")

    def test_virtual_pci_devices_are_excluded(self):
        self.machine.pci("0000:00:03.0", 0x1AF4, 0x1000, cls=0x020000)  # virtio network
        self.expect(self.complete(), "INCOMPLETE", "virtual-pci-device")

    def test_virtual_gpu_is_excluded_and_not_native(self):
        device = self.machine.pci("0000:00:01.0", 0x1234, 0x1111, driver="bochs-drm")
        card = self.machine.card(device, 0, render=False)
        self.machine.connector(card, "Virtual-1", edid=make_edid())
        report = self.collect(watch_s=0, renderer=False)
        self.expect(report, "INCOMPLETE", "virtual-gpu", "virtual-pci-device", "no-native-gpu")

    def test_legacy_boot_is_excluded(self):
        shutil.rmtree(self.root / "sys/firmware/efi")
        self.expect(self.complete(), "INCOMPLETE", "not-uefi")

    def test_machine_without_dmi_identity_is_missing_evidence(self):
        for name in ("sys_vendor", "product_name"):
            (self.root / "sys/class/dmi/id" / name).unlink()
        self.expect(self.complete(), "INCOMPLETE", "machine-unidentified")


class NativeGpu(Evidence):
    def test_no_display_controller(self):
        report = self.collect(watch_s=0, renderer=False)
        result = self.expect(report, "INCOMPLETE", "no-display-controller", "report-not-passed")
        self.assertEqual(result["requirements"]["native-gpu"], "not met")
        self.assertEqual(result["requirements"]["firmware"], "not checked")

    def test_proprietary_driver_is_not_native(self):
        device = self.machine.pci("0000:01:00.0", 0x10DE, 0x1FF2, driver="nvidia")
        card = self.machine.card(device, 0)
        self.machine.connector(card, "DP-1", edid=make_edid(), connector_id=50)
        report = self.collect(watch_s=0, renderer=False)
        self.expect(report, "INCOMPLETE", "no-native-gpu", "report-not-passed")

    def test_native_driver_without_kms(self):
        self.machine.pci("0000:00:02.0", 0x8086, 0x1912, driver="i915")
        self.machine.firmware("i915/skl_dmc_ver1_27.bin")
        self.expect(self.collect(watch_s=0, renderer=False), "INCOMPLETE", "gpu-no-kms",
                    "report-not-passed")

    def test_failed_probe_in_the_kernel_log(self):
        _, card = self.machine.intel()
        self.machine.write("dev/kmsg", "4,5,5,-;i915: probe of 0000:00:02.0 failed with "
                           "error -22\n")
        report = self.collect(self.cycle(card / "card1-HDMI-A-1", [kernel_event(95)]))
        self.expect(report, "INCOMPLETE", "gpu-probe-failed", "report-not-passed")

    def test_modeset_disabled(self):
        self.intel()
        self.machine.write("sys/module/i915/parameters/modeset", "0\n")
        self.expect(self.collect(watch_s=0), "INCOMPLETE", "kms-disabled")

    def test_nomodeset(self):
        self.machine.write("proc/cmdline", "root=UUID=0123 nomodeset\n")
        self.intel()
        self.expect(self.collect(watch_s=0), "INCOMPLETE", "kms-disabled")


class Firmware(Evidence):
    def test_unknown_declared_firmware(self):
        report = self.complete(declared_fn=lambda module: None)
        self.assertEqual(report["status"], "passed")
        result = self.expect(report, "INCOMPLETE", "firmware-unknown")
        self.assertEqual(result["requirements"]["firmware"], "not met")

    def test_declared_firmware_not_installed(self):
        _, card = self.intel()
        (self.root / "lib/firmware/i915/skl_dmc_ver1_27.bin.zst").unlink()
        report = self.collect(self.cycle(card / "card1-HDMI-A-1", [kernel_event(95)]))
        self.expect(report, "INCOMPLETE", "firmware-not-installed", "report-not-passed")

    def test_firmware_load_failure(self):
        _, card = self.machine.intel()
        self.machine.write("dev/kmsg", KMSG + "3,2,2,-;i915 0000:00:02.0: Direct firmware "
                           "load for i915/skl_guc_70.1.1.bin failed with error -2\n")
        report = self.collect(self.cycle(card / "card1-HDMI-A-1", [kernel_event(95)]))
        self.expect(report, "INCOMPLETE", "firmware-load-failed")

    def test_module_without_firmware_record(self):
        report = self.complete()
        report["gpus"][0]["firmware"] = []
        self.expect(report, "INCOMPLETE", "no-firmware-record")


class Renderer(Evidence):
    def test_report_without_renderer_probe(self):
        report = self.complete(renderer=False)
        self.assertEqual(report["status"], "passed")
        self.expect(report, "INCOMPLETE", "renderer-not-probed")

    def test_probe_that_could_not_run(self):
        report = self.complete(rendering={"status": "unavailable",
                                          "reason": "probe timed out after 30 s"})
        self.expect(report, "INCOMPLETE", "renderer-unavailable")

    def test_software_renderer_on_the_native_render_node(self):
        fallback = dict(LLVMPIPE, software=False, render_node="renderD129")
        report = self.complete(devices=(fallback,))
        self.expect(report, "INCOMPLETE", "software-renderer", "report-not-passed")

    def test_software_flag_alone_marks_a_software_renderer(self):
        flagged = dict(INTEL_RENDERER, software=True)
        self.expect(self.complete(devices=(flagged,)), "INCOMPLETE", "software-renderer")

    def test_only_mesas_software_device(self):
        self.expect(self.complete(devices=(LLVMPIPE,)), "INCOMPLETE", "no-egl-device")

    def test_egl_error_on_the_native_render_node(self):
        failed = {"software": False, "render_node": "renderD129",
                  "error": "eglInitialize failed with 0x3001"}
        self.expect(self.complete(devices=(failed, LLVMPIPE)), "INCOMPLETE", "renderer-error")

    def test_virtual_renderer_name_on_a_native_node(self):
        odd = dict(INTEL_RENDERER, renderer="virgl (Intel HD Graphics 530)")
        report = self.complete(devices=(odd,))
        self.assertEqual(report["status"], "passed")
        self.expect(report, "INCOMPLETE", "virtual-renderer")

    def test_hardware_context_without_version(self):
        bare = {key: value for key, value in INTEL_RENDERER.items() if key != "version"}
        self.expect(self.complete(devices=(bare,)), "INCOMPLETE", "renderer-version-missing")

    def test_hardware_context_with_a_desktop_or_unknown_version(self):
        self.intel()
        for version in ("4.6 (Core Profile) Mesa 26.3.2", "OpenGL ES", ""):
            with self.subTest(version=version):
                entry = dict(INTEL_RENDERER, version=version)
                self.expect(self.collect(watch_s=0, devices=(entry,)), "INCOMPLETE",
                            "renderer-version-missing")

    def test_native_gpu_without_render_node(self):
        _, card = self.intel(render=False)
        report = self.collect(self.cycle(card / "card1-HDMI-A-1", [kernel_event(95)]),
                              devices=(LLVMPIPE,))
        self.expect(report, "INCOMPLETE", "no-render-node")


class Output(Evidence):
    def test_no_connected_output(self):
        _, card = self.intel()
        Machine.plug(card / "card1-HDMI-A-1", "disconnected")
        self.expect(self.collect(watch_s=0), "INCOMPLETE", "no-connected-output",
                    "report-not-passed")

    def test_connected_but_not_enabled(self):
        _, card = self.intel()
        port = card / "card1-HDMI-A-1"
        steps = self.cycle(port, [kernel_event(95)])
        steps.append((4.0, lambda: (port / "enabled").write_text("disabled\n"), []))
        report = self.collect(steps)
        self.assertIn("connector-disabled", {f["code"] for f in report["findings"]})
        self.expect(report, "INCOMPLETE", "output-not-enabled")

    def test_connected_without_edid(self):
        _, card = self.intel()
        report = self.collect(self.cycle(card / "card1-HDMI-A-1", [kernel_event(95)], edid=b""))
        self.assertIn("edid-missing", {f["code"] for f in report["findings"]})
        self.expect(report, "INCOMPLETE", "output-edid-missing")

    def test_connected_with_invalid_edid(self):
        _, card = self.intel()
        damaged = bytearray(make_edid())
        damaged[20] ^= 0xFF
        report = self.collect(self.cycle(card / "card1-HDMI-A-1", [kernel_event(95)],
                                         edid=bytes(damaged)))
        self.expect(report, "INCOMPLETE", "output-edid-invalid")

    def test_connector_forced_on_by_boot_option(self):
        self.intel()
        for option in ("video=HDMI-A-1:1920x1080@60e", "video=HDMI-A-1:D",
                       "video=1024x768e", "video=HDMI-A-1:1920x1080e,rotate=90"):
            with self.subTest(option=option):
                self.machine.write("proc/cmdline", f"root=UUID=0123 {option}\n")
                self.expect(self.collect(watch_s=0), "INCOMPLETE", "output-forced")

    def test_edid_replaced_by_boot_option(self):
        self.machine.write("proc/cmdline",
                           "root=UUID=0123 drm.edid_firmware=HDMI-A-1:edid/1920x1080.bin\n")
        self.expect(self.complete(), "INCOMPLETE", "edid-override")

    def test_kernel_without_drm(self):
        self.machine.pci("0000:00:02.0", 0x8086, 0x1912, driver="i915")
        shutil.rmtree(self.root / "sys/class/drm")
        self.expect(self.collect(watch_s=0, renderer=False), "INCOMPLETE", "drm-unavailable",
                    "gpu-no-kms")


class Hotplug(Evidence):
    def test_no_watch(self):
        self.intel()
        self.expect(self.collect(watch_s=0), "INCOMPLETE", "hotplug-not-watched")

    def test_polling_without_uevents(self):
        _, card = self.intel()
        report = self.collect(self.cycle(card / "card1-HDMI-A-1"), monitor=False)
        self.assertEqual(len([c for c in report["hotplug"]["transitions"]
                              if c["field"] == "status"]), 2)
        self.expect(report, "INCOMPLETE", "hotplug-uevents-unavailable",
                    absent=("unrelated-uevents-only", "hotplug-uevent-unmatched"))

    def test_quiet_watch(self):
        self.intel()
        report = self.collect([])
        self.assertIn("hotplug-not-observed", {f["code"] for f in report["findings"]})
        self.expect(report, "INCOMPLETE", "hotplug-not-observed")

    def test_connect_only_is_half_a_cycle(self):
        _, card = self.intel()
        steps = [(1.0, lambda: Machine.plug(card / "card1-DP-1", "connected", make_edid()),
                  [kernel_event(96)])]
        self.expect(self.collect(steps), "INCOMPLETE", "hotplug-half-cycle",
                    absent=("hotplug-not-reconnected",))

    def test_connect_then_disconnect_is_the_wrong_order(self):
        _, card = self.intel()
        port = card / "card1-DP-1"
        steps = [(1.0, lambda: Machine.plug(port, "connected", make_edid()), [kernel_event(96)]),
                 (3.0, lambda: Machine.plug(port, "disconnected"), [kernel_event(96)])]
        self.expect(self.collect(steps), "INCOMPLETE", "hotplug-half-cycle",
                    "hotplug-not-reconnected")

    def test_display_left_unplugged(self):
        _, card = self.two_monitors()
        port = card / "card1-DP-1"
        steps = self.cycle(port, [kernel_event(96)], unplug=1.0, replug=2.0)
        steps.append((3.0, lambda: Machine.plug(port, "disconnected"), [kernel_event(96)]))
        report = self.collect(steps)
        self.assertEqual(report["status"], "passed")
        self.expect(report, "INCOMPLETE", "hotplug-not-reconnected")

    def test_uevents_from_another_card(self):
        _, card = self.intel()
        report = self.collect(self.cycle(card / "card1-HDMI-A-1", [drm_event("card0")]))
        self.expect(report, "INCOMPLETE", "unrelated-uevents-only")

    def test_uevents_for_another_connector(self):
        _, card = self.intel()
        report = self.collect(self.cycle(card / "card1-HDMI-A-1", [kernel_event(96)]))
        self.assertEqual({e["connector_name"] for e in report["hotplug"]["events"]},
                         {"card1-DP-1"})
        self.expect(report, "INCOMPLETE", "unrelated-uevents-only")

    def test_uevent_names_must_agree_without_an_id(self):
        report = self.complete()
        for event in report["hotplug"]["events"]:
            del event["connector"]
        self.expect(copy.deepcopy(report), "COMPLETE")
        for event in report["hotplug"]["events"]:
            event["connector_name"] = "card1-DP-1"
        self.expect(report, "INCOMPLETE", "unrelated-uevents-only")

    def test_uevents_without_hotplug(self):
        _, card = self.intel()
        report = self.collect(self.cycle(card / "card1-HDMI-A-1",
                                         [drm_event("card1", 95, hotplug=False)]))
        self.expect(report, "INCOMPLETE", "unrelated-uevents-only")

    def test_uevent_for_only_one_change(self):
        _, card = self.intel()
        port = card / "card1-HDMI-A-1"
        steps = [(1.0, lambda: Machine.plug(port, "disconnected"), [kernel_event(95)]),
                 (3.0, lambda: Machine.plug(port, "connected", make_edid()), [])]
        self.expect(self.collect(steps), "INCOMPLETE", "hotplug-uevent-unmatched")

    def test_uevent_long_after_the_change(self):
        _, card = self.intel()
        port = card / "card1-HDMI-A-1"
        steps = [(1.0, lambda: Machine.plug(port, "disconnected"), [kernel_event(95)]),
                 (2.0, lambda: Machine.plug(port, "connected", make_edid()), []),
                 (4.5, lambda: None, [kernel_event(95)])]
        self.expect(self.collect(steps), "INCOMPLETE", "hotplug-uevent-unmatched")

    def test_uevents_without_connector_id_still_match_their_card(self):
        _, card = self.intel()
        report = self.collect(self.cycle(card / "card1-HDMI-A-1", [kernel_event()]))
        self.expect(report, "COMPLETE")

    def test_listening_watch_with_no_uevents(self):
        _, card = self.intel()
        report = self.collect(self.cycle(card / "card1-HDMI-A-1", []))
        self.expect(report, "INCOMPLETE", "hotplug-uevent-unmatched",
                    absent=("unrelated-uevents-only",))

    def test_connector_that_appears_is_not_a_reconnection(self):
        _, card = self.intel()
        steps = [(1.0, lambda: self.machine.connector(card, "DP-2", edid=make_edid(),
                                                      connector_id=97), [kernel_event(97)])]
        report = self.collect(steps)
        self.assertEqual({c["field"] for c in report["hotplug"]["transitions"]}, {"present"})
        self.expect(report, "INCOMPLETE", "hotplug-not-observed")

    def test_state_changed_after_the_watch(self):
        _, card = self.two_monitors()
        report = self.collect(self.cycle(card / "card1-DP-1", [kernel_event(96)]))
        self.expect(report, "COMPLETE")
        dp = next(c for c in report["drm"]["connectors"] if c["name"] == "DP-1")
        dp["status"] = "disconnected"
        self.expect(report, "INCOMPLETE", "hotplug-state-changed")

    def test_dropped_events(self):
        report = self.complete()
        report["hotplug"]["dropped"] = 3
        self.expect(report, "INCOMPLETE", "hotplug-overflow")


class Consistency(Evidence):
    def setUp(self):
        super().setUp()
        self.report = self.complete()
        self.pristine = copy.deepcopy(self.report)

    def test_result_that_does_not_follow_from_findings(self):
        self.report["status"] = "failed"
        self.expect(self.report, "INCONSISTENT", "status-disagrees")
        self.report["status"] = "passed"
        self.report["strict"] = True
        self.report["findings"].append({"severity": "warning", "category": "missing-evidence",
                                        "code": "firmware-unknown", "subject": "0000:00:02.0",
                                        "message": "edited"})
        self.expect(self.report, "INCONSISTENT", "status-disagrees", "finding-disagrees")

    def test_findings_outside_schema_1(self):
        for finding in ({"severity": "info", "category": "note", "code": "made-up",
                         "subject": "x", "message": "y"},
                        {"severity": "info", "category": "note", "code": "virtual-machine",
                         "subject": "system", "message": "y"}):
            with self.subTest(code=finding["code"]):
                report = copy.deepcopy(self.report)
                report["findings"].append(finding)
                self.expect(report, "INCONSISTENT", "finding-not-in-schema")

    def test_edited_data_contradicts_the_findings(self):
        cases = {
            "hypervisor without its finding": lambda r: refresh_after(
                r, ("system", "virtual_machine"), True, keep=True),
            "software finding left": lambda r: r["findings"].append(
                {"severity": "error", "category": "problem", "code": "software-renderer",
                 "subject": "0000:00:02.0", "message": "edited"}) or r.update(status="failed"),
            "renderer unavailable finding missing": lambda r: r.update(
                renderer={"status": "unavailable", "reason": "edited"}),
            "kernel log hidden": lambda r: r.update(
                kernel_log={"status": "unavailable", "reason": "edited"}),
            "uevents hidden": lambda r: r["hotplug"].update(uevents="unavailable: edited"),
            "quiet watch claimed": lambda r: r["findings"].append(
                {"severity": "info", "category": "missing-evidence",
                 "code": "hotplug-not-observed", "subject": "hotplug", "message": "edited"}),
            "efi hidden": lambda r: r["kernel"].update(efi=False),
            "unattributed firmware failure without finding": lambda r: r["kernel_log"][
                "firmware_failures"].append({"file": "i915/x.bin", "error": -2}),
        }
        for name, edit in cases.items():
            with self.subTest(name):
                report = copy.deepcopy(self.report)
                edit(report)
                self.expect(report, "INCONSISTENT", "finding-disagrees")

    def test_gpu_that_is_not_in_the_pci_list(self):
        self.report["gpus"][0]["pci_id"] = "8086:9999"
        self.expect(self.report, "INCONSISTENT", "gpu-not-in-pci")

    def test_support_that_does_not_match_the_driver(self):
        self.report["gpus"][0]["support"] = "basic"
        self.expect(self.report, "INCONSISTENT", "support-disagrees")
        report = copy.deepcopy(self.pristine)
        report["drm"]["cards"][0]["support"] = "unsupported"
        self.expect(report, "INCONSISTENT", "support-disagrees")

    def test_native_driver_on_another_vendor(self):
        self.report["pci"][0]["vendor"] = "1002"
        self.report["gpus"][0]["pci_id"] = "1002:1912"
        self.expect(self.report, "INCONSISTENT", "driver-disagrees-with-vendor")

    def test_kms_that_does_not_match_the_drm_section(self):
        edits = {
            "unknown card": lambda r: r["gpus"][0]["kms"].update(cards=["card7"]),
            "another render node": lambda r: r["gpus"][0]["kms"].update(
                render_nodes=["renderD200"]),
            "missing connector": lambda r: r["gpus"][0]["kms"].update(connectors=["DP-1"]),
            "card list": lambda r: r["drm"]["cards"][0].update(connectors=["HDMI-A-1"]),
            "orphan connector": lambda r: r["drm"]["connectors"][0].update(card="card5"),
        }
        for name, edit in edits.items():
            with self.subTest(name):
                report = copy.deepcopy(self.report)
                edit(report)
                self.expect(report, "INCONSISTENT", "kms-disagrees")

    def test_renderer_entries_that_do_not_match_the_probe(self):
        edits = {
            "edited strings": lambda r: r["gpus"][0]["renderer"][0].update(renderer="Edited"),
            "dropped entry": lambda r: r["gpus"][0].update(renderer=[]),
            "added entry": lambda r: r["gpus"][0]["renderer"].append(
                dict(r["gpus"][0]["renderer"][0], renderer="Added")),
            "missing list": lambda r: r["gpus"][0].update(renderer=None),
        }
        for name, edit in edits.items():
            with self.subTest(name):
                report = copy.deepcopy(self.report)
                edit(report)
                self.expect(report, "INCONSISTENT", "renderer-disagrees")

    def test_firmware_counts_that_do_not_add_up(self):
        edits = {
            "directory total": lambda e: e["by_directory"]["i915"].update(present=2),
            "more present than declared": lambda e: e.update(present=3),
            "another module": lambda e: e.update(module="xe"),
        }
        for name, edit in edits.items():
            with self.subTest(name):
                report = copy.deepcopy(self.report)
                edit(report["gpus"][0]["firmware"][0])
                self.expect(report, "INCONSISTENT", "firmware-counts-disagree")

    def test_hotplug_changes_that_do_not_chain(self):
        status = next(c for c in self.report["hotplug"]["transitions"] if c["field"] == "status")
        status["from"] = "disconnected"
        self.expect(self.report, "INCONSISTENT", "hotplug-sequence-broken")
        report = copy.deepcopy(self.pristine)
        report["hotplug"]["final"]["card1-HDMI-A-1"] = "disconnected"
        self.expect(report, "INCONSISTENT", "hotplug-sequence-broken")

    def test_hotplug_times_outside_the_watch_or_out_of_order(self):
        report = copy.deepcopy(self.report)
        report["hotplug"]["transitions"][-1]["t_s"] = 5.6
        self.expect(report, "INCONSISTENT", "hotplug-time-invalid")
        report = copy.deepcopy(self.report)
        report["hotplug"]["transitions"][0]["t_s"] = 4.0
        self.expect(report, "INCONSISTENT", "hotplug-time-invalid")
        report = copy.deepcopy(self.report)
        report["hotplug"]["events"][0]["t_s"] = 3.5
        self.expect(report, "INCONSISTENT", "hotplug-time-invalid")


def refresh_after(report, path, value, keep=False):
    """Set a value. With keep, leave the findings as they were, so they disagree."""
    replace(report, path, value)
    if not keep:
        refresh(report)


class Structure(Evidence):
    def setUp(self):
        super().setUp()
        self.report = self.complete()

    def test_missing_and_mistyped_fields(self):
        cases = [(("hotplug",), None, "field-missing"), (("strict",), "no", "field-type"),
                 (("tool", "sha256"), "abc", "field-type"),
                 (("collected_utc",), "yesterday", "field-type"),
                 (("collected_utc",), "2026-12-23T10:00:00", "field-type"),
                 (("drm", "connectors", 1, "status"), "plugged", "field-type"),
                 (("hotplug", "transitions", 0, "field"), "colour", "field-type"),
                 (("hotplug", "watched_s"), 7200, "field-type"),
                 (("renderer", "devices", 1, "software"), "no", "field-type"),
                 (("gpus", 0, "address"), "\x1b[2J", "field-type"),
                 (("drm", "cards", 0, "name"), "card1; rm", "field-type")]
        for path, value, code in cases:
            with self.subTest(path=path, value=value):
                report = copy.deepcopy(self.report)
                if value is None:
                    delete(report, path)
                else:
                    replace(report, path, value)
                self.expect(report, "MALFORMED", code)

    def test_lists_longer_than_the_tool_writes(self):
        self.report["pci"] = self.report["pci"] * (evidence.LIST_LIMITS["pci"] + 1)
        self.expect(self.report, "MALFORMED", "list-too-long")

    def test_any_value_of_any_type_anywhere_never_raises(self):
        values = (None, True, 0, -1, 10**30, 2.5, "", "x", "card1", [], [None], {}, {"x": 1},
                  [[]], [{}], ["card1"])
        for path in list(leaves(self.report)):
            for value in values + (KeyError,):
                report = copy.deepcopy(self.report)
                if value is KeyError:
                    delete(report, path)
                else:
                    replace(report, path, value)
                try:
                    self.check_output(evidence.review(report))
                except Exception as error:  # Report the path, not only the traceback.
                    self.fail(f"{path} = {value!r}: {type(error).__name__}: {error}")

    def test_removing_or_nulling_evidence_never_leaves_it_complete(self):
        paths = [("source",), ("status",), ("findings",), ("tool", "sha256"), ("kernel", "efi"),
                 ("system", "virtual_machine"), ("system", "dmi"), ("pci",),
                 ("gpus",), ("gpus", 0, "driver"), ("gpus", 0, "support"),
                 ("gpus", 0, "kms", "cards"), ("gpus", 0, "kms", "render_nodes"),
                 ("gpus", 0, "firmware"), ("gpus", 0, "renderer"), ("renderer", "status"),
                 ("renderer", "devices"), ("drm",), ("drm", "cards"), ("drm", "connectors"),
                 ("drm", "connectors", 1, "edid"), ("drm", "connectors", 1, "status"),
                 ("drm", "connectors", 1, "enabled"), ("kernel_log", "status"),
                 ("hotplug", "uevents"), ("hotplug", "events"), ("hotplug", "transitions"),
                 ("hotplug", "initial"), ("hotplug", "final"), ("hotplug", "watched_s")]
        for path in paths:
            for action in ("delete", "null"):
                with self.subTest(path=path, action=action):
                    report = copy.deepcopy(self.report)
                    if action == "delete":
                        delete(report, path)
                    else:
                        replace(report, path, None)
                    self.assertNotEqual(evidence.review(report)["verdict"], "COMPLETE")


class Privacy(Evidence):
    def test_no_report_text_reaches_the_output(self):
        report = self.complete()
        strings = [path for path in leaves(report) if isinstance(lookup(report, path), str)]
        self.assertGreater(len(strings), 40)
        for path in strings:
            edited = copy.deepcopy(report)
            replace(edited, path, SECRET)
            result = evidence.review(edited)
            text = "\n".join(self.check_output(result)) + json.dumps(result)
            self.assertNotIn("SECRET", text, path)
            self.assertNotIn("someone", text, path)
            self.assertNotIn("\x1b", text, path)
        for section in ("initial", "final"):  # Connector names are keys here
            edited = copy.deepcopy(report)
            states = edited["hotplug"][section]
            states[SECRET] = states.pop("card1-DP-1")
            text = json.dumps(evidence.review(edited))
            self.assertNotIn("SECRET", text, section)

    def test_subjects_are_only_addresses_drm_names_or_field_paths(self):
        reports = [self.complete()]
        damaged = copy.deepcopy(reports[0])
        damaged["gpus"][0]["pci_id"] = "8086:9999"
        damaged["drm"]["connectors"][1]["status"] = SECRET
        reports.append(damaged)
        path = re.compile(r"[a-z_][a-z0-9_]*(?:\[\d+\])?(?:\.[a-z_][a-z0-9_]*(?:\[\d+\])?)*")
        for report in reports:
            for reason in evidence.review(report)["reasons"]:
                value = reason["subject"]
                self.assertTrue(value is None or evidence.subject(value) or path.fullmatch(value),
                                value)


class Unreadable(Evidence):
    def test_bytes_that_are_not_a_schema_1_report(self):
        cases = {b"": "empty", b" \n": "empty", b"\xff\xfe": "not-utf8", b"{": "invalid-json",
                 b'{"schema": 1, "schema": 1}': "duplicate-key",
                 b"[" * 100000 + b"]" * 100000: "too-deep",
                 b'{"schema": NaN}': "bad-number", b'{"x": ' + b"9" * 5000 + b"}": "bad-number",
                 b"[]": "not-object", b"{}": "schema-missing",
                 b'{"schema": 2}': "schema-unsupported", b'{"schema": true}': "schema-unsupported",
                 b'{"schema": 1.0}': "schema-unsupported",
                 b" " * (evidence.SIZE_LIMIT + 1): "too-large"}
        for data, code in cases.items():
            with self.subTest(code=code, start=data[:12]):
                result = evidence.review_bytes(data)
                self.check_output(result)
                self.assertEqual(result["verdict"], "UNREADABLE")
                self.assertEqual([r["code"] for r in result["reasons"]], [code])
                self.assertEqual(set(result["requirements"].values()), {"not checked"})

    def test_paths_that_are_not_readable_report_files(self):
        folder = self.root / "folder"
        folder.mkdir()
        fifo = self.root / "fifo"
        os.mkfifo(fifo)
        large = self.root / "large.json"
        large.write_bytes(b" " * (evidence.SIZE_LIMIT + 1))
        cases = {self.root / "absent.json": "file-missing", folder: "not-regular-file",
                 fifo: "not-regular-file", large: "too-large"}
        if os.geteuid() != 0:
            locked = self.root / "locked.json"
            locked.write_text("{}")
            locked.chmod(0)
            cases[locked] = "file-unreadable"
        for path, code in cases.items():
            with self.subTest(code=code):
                result = evidence.review_file(path)
                self.check_output(result)
                self.assertEqual([r["code"] for r in result["reasons"]], [code])

    def test_oversized_standard_input(self):
        result = evidence.review_file("-", stdin=io.BytesIO(b" " * (evidence.SIZE_LIMIT + 1)))
        self.assertEqual([r["code"] for r in result["reasons"]], ["too-large"])


class CommandLine(Evidence):
    def run_main(self, *args, stdin=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stderr(err):
            try:
                status = evidence.main(list(args), stdin=stdin, stdout=out)
            except SystemExit as error:
                status = error.code
        return status, out.getvalue(), err.getvalue()

    def save(self, report, name="report.json"):
        path = self.root.parent / f"{self.root.name}-{name}"
        self.addCleanup(lambda: path.unlink(missing_ok=True))
        path.write_text(json.dumps(report, indent=2))
        return path

    def test_exit_status_follows_the_verdict(self):
        report = self.complete()
        path = self.save(report)
        status, out, _ = self.run_main(str(path))
        self.assertEqual(status, 0)
        self.assertTrue(out.startswith("H01 evidence review: COMPLETE\n" + evidence.NOTICE))
        incomplete = copy.deepcopy(report)
        incomplete["source"] = "fixture"
        inconsistent = copy.deepcopy(report)
        inconsistent["status"] = "failed"
        malformed = copy.deepcopy(report)
        malformed["strict"] = "no"
        for name, edited, verdict in (("i", incomplete, "INCOMPLETE"),
                                      ("c", inconsistent, "INCONSISTENT"),
                                      ("m", malformed, "MALFORMED")):
            with self.subTest(verdict):
                status, out, _ = self.run_main(str(self.save(edited, name)))
                self.assertEqual((status, out.splitlines()[0]),
                                 (1, f"H01 evidence review: {verdict}"))
        self.assertEqual(self.run_main(str(self.root / "absent.json"))[0], 3)

    def test_json_output_and_standard_input(self):
        report = self.complete()
        data = json.dumps(report).encode()
        status, out, _ = self.run_main("-", "--json", "--tool-sha256",
                                       report["tool"]["sha256"], stdin=io.BytesIO(data))
        result = json.loads(out)
        self.assertEqual((status, result["verdict"], result["qualifies"], result["reasons"]),
                         (0, "COMPLETE", False, []))
        self.assertTrue(out.isascii())

    def test_invalid_options(self):
        path = self.save(self.complete())
        for args in ((str(path), "--tool-sha256", "ABC"), (), (str(path), "--watch")):
            with self.subTest(args=args):
                status, out, err = self.run_main(*args)
                self.assertEqual((status, out), (2, ""))

    def test_runs_alone_in_isolated_mode(self):
        path = self.save(self.complete())
        result = subprocess.run([sys.executable, "-I", "-B",
                                 str(ROOT / "tools/check_hardware_evidence.py"), str(path)],
                                capture_output=True, text=True, timeout=60, cwd=self.root,
                                check=False, env={"PATH": os.environ.get("PATH", "/usr/bin")})
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertIn("H01 evidence review: COMPLETE", result.stdout)


class Boundaries(Evidence):
    def test_review_only_reads_the_report(self):
        path = self.root / "report.json"
        path.write_text(json.dumps(self.complete()))
        before = path.stat()
        Audit.events = []
        try:
            evidence.review_file(path)
            evidence.main([str(path)], stdout=io.StringIO())
            events = Audit.events
        finally:
            Audit.events = None
        self.assertEqual(events, [])
        after = path.stat()
        self.assertEqual((before.st_mtime_ns, before.st_size), (after.st_mtime_ns, after.st_size))

    def test_source_opens_no_device_socket_or_process(self):
        source = (ROOT / "tools/check_hardware_evidence.py").read_text()
        imports = {name for pair in re.findall(r"^(?:from (\w+) import|import (\w+))", source,
                                               re.MULTILINE) for name in pair if name}
        self.assertEqual(imports, {"argparse", "datetime", "json", "math", "os", "re", "stat",
                                   "sys"})
        self.assertNotRegex(source, r"open\([^)]*['\"][wax+]")


class Tables(unittest.TestCase):
    def test_copied_tables_match_the_report(self):
        self.assertEqual(evidence.CODES, hardware.CODES)
        self.assertEqual(evidence.SEVERITIES, hardware.SEVERITIES)
        self.assertEqual(evidence.CATEGORIES, hardware.CATEGORIES)
        self.assertEqual(evidence.DRIVER_SUPPORT, hardware.DRIVER_SUPPORT)
        self.assertEqual(evidence.DISPLAY_SUPPORT, hardware.DISPLAY_SUPPORT)
        self.assertEqual(evidence.MODESET_OFF, hardware.MODESET_OFF)
        self.assertEqual(evidence.SOFTWARE_RENDERER.pattern, hardware.SOFTWARE_RENDERER.pattern)
        self.assertEqual(evidence.SCHEMA, hardware.SCHEMA)
        with tempfile.TemporaryDirectory() as folder:
            report = hardware.collect(Path(folder), declared=declared)
        self.assertEqual(tuple(report), evidence.SECTIONS)
        self.assertEqual(set(evidence.NATIVE_VENDORS),
                         {d for d, level in hardware.DRIVER_SUPPORT.items() if level == "native"})

    def test_every_reason_is_used_tested_and_documented(self):
        source = (ROOT / "tools/check_hardware_evidence.py").read_text()
        tests = Path(__file__).read_text()
        handoff = (ROOT / "docs/handoffs/H01-evidence.md").read_text()
        for code, (kind, requirement, message) in evidence.REASONS.items():
            with self.subTest(code=code):
                self.assertIn(kind, evidence.KINDS)
                self.assertIn(requirement, evidence.REQUIREMENTS)
                self.assertTrue(message.isascii() and message.endswith("."))
                self.assertGreaterEqual(source.count(f'"{code}"'), 2, "never raised")
                self.assertIn(f'"{code}"', tests.split("class Tables")[0], "never tested")
                self.assertIn(f"`{code}`", handoff, "not documented")


if __name__ == "__main__":
    unittest.main()

# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""H01 report cases the main fixture tests leave out. Synthetic trees, no devices or privileges.

Regression coverage includes the two findings of the first review of the hardware report.
"""

import contextlib
import errno
import io
import os
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_hardware as base  # Fixture builders. Its own test cases stay in their module.

hardware = base.hardware
RELEASE = base.RELEASE


def codes(report, severity=None):
    return base.codes(report, severity)


class Edge(base.Fixture):
    def fresh(self):
        """Another empty machine for one sub-test."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return base.Machine(folder.name)

    @staticmethod
    def collect(machine, **options):
        options.setdefault("declared", base.declared)
        return hardware.collect(machine.root, **options)

    @staticmethod
    def display(machine, driver, module=None, address="0000:00:02.0", vendor=0x1234,
                device=0x1111, edid=True):
        """A PCI display controller bound to driver, with one connected monitor."""
        folder = machine.pci(address, vendor, device, driver=driver, module=module)
        machine.firmware(*base.declared(module or driver))
        card = machine.card(folder, 1)
        machine.connector(card, "HDMI-A-1", edid=base.make_edid() if edid else b"")
        return folder, card


class DriverMatrix(Edge):
    """Every driver in the report's support table, not only the ones the main tests use."""

    def test_each_display_driver_gets_its_support_level_and_finding(self):
        expected = {"native": set(), "virtual": {"virtual-gpu"}, "basic": {"gpu-basic"}}
        for driver, level in hardware.DRIVER_SUPPORT.items():
            if level not in expected:
                continue
            with self.subTest(driver=driver):
                machine = self.fresh()
                self.display(machine, driver)
                report = self.collect(machine)
                gpu, = report["gpus"]
                self.assertEqual((gpu["driver"], gpu["support"]), (driver, level))
                unsupported = {f["code"] for f in report["findings"]
                               if f["category"] == "unsupported"}
                self.assertEqual(unsupported, expected[level])
                self.assertEqual(report["status"], "passed")
                if level != "native":
                    strict = self.collect(machine, strict=True)
                    self.assertEqual(strict["status"], "failed")
                mesa = [name for name in hardware.MESA_DRIVERS.get(driver, ())
                        if name in report["userspace"]["dri"]]
                self.assertEqual(gpu["mesa"]["dri"], mesa)
                if level == "native":
                    self.assertTrue(mesa, f"the fixture installs a Mesa driver for {driver}")

    def test_native_drivers_without_their_mesa_driver(self):
        for driver in (d for d, level in hardware.DRIVER_SUPPORT.items() if level == "native"):
            with self.subTest(driver=driver):
                machine = self.fresh()
                for name in hardware.MESA_DRIVERS[driver]:
                    path = machine.root / f"usr/lib/dri/{name}_dri.so"
                    if path.exists():
                        path.unlink()
                self.display(machine, driver)
                report = self.collect(machine)
                self.assertIn("mesa-driver-missing", codes(report, "warning"))
                self.assertEqual(report["status"], "passed")

    def test_vulkan_drivers_are_matched_by_icd_name(self):
        for driver, names in hardware.VULKAN_DRIVERS.items():
            with self.subTest(driver=driver):
                machine = self.fresh()
                machine.write(f"usr/share/vulkan/icd.d/{names[0]}_icd.x86_64.json", "{}")
                machine.write("usr/share/vulkan/icd.d/lvp_icd.x86_64.json", "{}")
                self.display(machine, driver)
                gpu, = self.collect(machine)["gpus"]
                self.assertEqual(gpu["mesa"]["vulkan"], [names[0]])

    def test_each_firmware_framebuffer_driver_alone(self):
        for driver in (d for d, level in hardware.DRIVER_SUPPORT.items() if level == "firmware"):
            with self.subTest(driver=driver):
                machine = self.fresh()
                device = machine.sys / f"devices/platform/{driver}.0"
                device.mkdir(parents=True)
                machine.bind(device, driver, None, bus="platform")
                card = machine.card(device, 0, render=False)
                machine.connector(card, "Unknown-1", modes=("1920x1080",))
                report = self.collect(machine)
                card, = report["drm"]["cards"]
                self.assertEqual((card["pci"], card["support"]), (None, "firmware"))
                self.assertLessEqual({"no-display-controller", "firmware-framebuffer-only",
                                      "no-connected-display"}, codes(report, "error"))


class DocumentedMatrix(unittest.TestCase):
    def test_native_and_basic_drivers_match_the_guide(self):
        text = (base.ROOT / "docs/hardware/report.md").read_text(encoding="utf-8")
        for level in ("native", "basic"):
            with self.subTest(level=level):
                listed = re.search(rf"`{level}` \(([^)]*)\)", text)[1]
                documented = {name.strip() for name in listed.split(",")}
                table = {d for d, value in hardware.DRIVER_SUPPORT.items() if value == level}
                self.assertEqual(table, documented)

    def test_findings_table_gives_each_code_its_severity_and_category(self):
        text = (base.ROOT / "docs/hardware/report.md").read_text(encoding="utf-8")
        rows = {match[1]: (match[2], match[3]) for match in re.finditer(
            r"^\| `([a-z0-9-]+)` \| ([a-z]+) \| ([a-z-]+) \|", text, re.M)}
        self.assertEqual(rows, dict(hardware.CODES))


class UntestedCodes(Edge):
    def test_server_management_graphics_is_basic(self):
        """A BMC's ast VGA output with no monitor EDID, as on many servers."""
        self.display(self.machine, "ast", address="0000:03:00.0", vendor=0x1A03, device=0x2000,
                     edid=False)
        report = self.report()
        self.assertEqual(codes(report, "warning"), {"gpu-basic", "edid-missing"})
        self.assertEqual(report["status"], "passed")
        self.assertEqual(self.report(strict=True)["status"], "failed")
        self.assertIn("driver ast (basic)", "\n".join(hardware.summary(report)))

    def test_platform_drm_device_without_a_pci_display_controller(self):
        device = self.machine.sys / "devices/platform/vkms"
        device.mkdir(parents=True)
        self.machine.bind(device, "vkms", "vkms", bus="platform")
        self.machine.connector(self.machine.card(device, 0), "Virtual-1")
        report = self.report()
        self.assertEqual(report["gpus"], [])
        self.assertIn("no-pci-display-controller", codes(report, "warning"))
        self.assertNotIn("no-display-controller", codes(report))
        message = next(f["message"] for f in report["findings"]
                       if f["code"] == "no-connected-display")
        self.assertIn("attached only to unsupported or firmware devices", message)
        self.assertIn("DRM card0 on vkms · driver vkms (unsupported)",
                      "\n".join(hardware.summary(report)))


class ReportedVersions(Edge):
    def test_amdgpu_firmware_versions_are_recorded_cleaned_and_capped(self):
        device = self.machine.pci("0000:03:00.0", 0x1002, 0x73FF, driver="amdgpu")
        self.machine.connector(self.machine.card(device, 1), "DP-1", edid=base.make_edid())
        self.machine.firmware("amdgpu/dimgrey_cavefish_sos.bin")
        for number in range(70):
            self.machine.write(str((device / f"fw_version/fw_{number:02d}").relative_to(
                self.root)), f"0x{number:08x}\n")
        self.machine.write(str((device / "fw_version/aa_empty").relative_to(self.root)), "")
        self.machine.write(str((device / "fw_version/fw_00").relative_to(self.root)),
                           "0x1\x1b[2J\n")
        self.machine.write(str((device / "vbios_version").relative_to(self.root)),
                           "113-D4300100-100\n")
        report = self.report()
        versions = report["gpus"][0]["reported_versions"]
        self.assertEqual(versions["vbios_version"], "113-D4300100-100")
        self.assertEqual(versions["fw_00"], "0x1\\x1b[2J")
        self.assertNotIn("aa_empty", versions)  # Empty values are skipped.
        self.assertIn("fw_62", versions)
        self.assertNotIn("fw_63", versions)  # Only the first 64 files are read.
        self.assertEqual(len(versions), 64)  # 63 non-empty files plus the VBIOS
        self.assertIn("kernel reports 64 firmware versions", "\n".join(hardware.summary(report)))


class KernelRelease(Edge):
    def test_report_without_a_kernel_release(self):
        (self.root / "proc/sys/kernel/osrelease").unlink()
        self.machine.pci("0000:03:00.0", 0x1002, 0x73FF)
        self.machine.write(f"lib/modules/{RELEASE}/modules.alias",
                           "alias pci:v00001002d000073FFsv*sd*bc*sc*i* amdgpu\n")
        device = self.machine.pci("0000:00:02.0", 0x8086, 0x1912, driver="i915")
        self.machine.connector(self.machine.card(device, 1), "HDMI-A-1", edid=base.make_edid())
        self.machine.firmware("i915/skl_dmc_ver1_27.bin", folder=f"lib/firmware/{RELEASE}")
        report = self.report()
        self.assertIsNone(report["kernel"]["release"])
        amd, intel = sorted(report["gpus"], key=lambda gpu: gpu["address"], reverse=True)
        self.assertEqual(amd["candidate_modules"], [])  # modules.alias needs the release
        self.assertEqual(intel["firmware"][0]["present"], 0)  # release folders are not searched
        self.assertEqual(hardware.firmware_dirs(self.root, None),
                         [self.root / "lib/firmware/updates", self.root / "lib/firmware"])
        hardware.summary(report)

    def test_updates_folder_counts_as_installed_firmware(self):
        device = self.machine.pci("0000:00:02.0", 0x8086, 0x1912, driver="i915")
        self.machine.connector(self.machine.card(device, 1), "HDMI-A-1", edid=base.make_edid())
        self.machine.firmware("i915/skl_dmc_ver1_27.bin.xz", folder=f"lib/firmware/updates/{RELEASE}")
        self.machine.firmware("i915/skl_guc_70.1.1.bin", folder="lib/firmware/updates")
        entry, = self.report()["gpus"][0]["firmware"]
        self.assertEqual((entry["declared"], entry["present"]), (2, 2))

    def test_modules_alias_is_read_once_through_the_arch_lib_link(self):
        self.machine.pci("0000:03:00.0", 0x1002, 0x73FF)
        self.machine.write(f"usr/lib/modules/{RELEASE}/modules.alias",
                           "alias pci:v00001002d000073FFsv*sd*bc*sc*i* amdgpu\n"
                           "alias pci:v00001002d*sv*sd*bc03sc*i* amdgpu\n")
        (self.root / "lib").symlink_to("usr/lib")
        gpu, = self.report()["gpus"]
        self.assertEqual(gpu["candidate_modules"], ["amdgpu"])


class KernelLogReads(Edge):
    """Reads of /dev/kmsg that a regular fixture file cannot produce."""

    def scripted(self, *steps, then=BlockingIOError):
        self.machine.write("dev/kmsg", "")
        real, script = os.read, list(steps)
        self.reads = 0

        def fake(fd, size):
            if not os.readlink(f"/proc/self/fd/{fd}").endswith("dev/kmsg"):
                return real(fd, size)
            self.reads += 1
            step = script.pop(0) if script else then()
            if isinstance(step, BaseException):
                raise step
            return step

        with patch.object(hardware.os, "read", fake):
            return hardware.kernel_log(self.root)

    def test_overwritten_records_are_skipped_and_reading_continues(self):
        log = self.scripted(BrokenPipeError(), b"3,1,1,-;i915 0000:00:02.0: Direct firmware "
                            b"load for i915/a.bin failed with error -2\n",
                            BrokenPipeError(), b"4,2,2,-;[drm] *ERROR* x\n", BlockingIOError())
        self.assertEqual(log["status"], "read")
        self.assertEqual(log["records"], 2)
        self.assertEqual(log["firmware_failures"], [{"file": "i915/a.bin", "error": -2}])
        self.assertEqual(len(log["drm_errors"]), 1)

    def test_endlessly_overwritten_log_stops_after_a_bound(self):
        log = self.scripted(then=BrokenPipeError)
        self.assertEqual((log["status"], log["records"]), ("read", 0))
        self.assertEqual(self.reads, 100)

    def test_read_error_is_missing_evidence(self):
        log = self.scripted(OSError(errno.EIO, "Input/output error"))
        self.assertEqual(log, {"status": "unavailable", "reason": "Input/output error"})


class HotplugLimits(Edge):
    def test_events_and_changes_beyond_the_limit_are_counted(self):
        _, card = self.machine.intel()
        port = card / "card1-DP-1"
        clock = base.Clock()
        steps = []
        for number in range(6):
            status = "connected" if number % 2 == 0 else "disconnected"
            steps.append((0.5 * (number + 1),
                          lambda status=status: base.Machine.plug(
                              port, status, base.make_edid() if status == "connected" else None),
                          [base.kernel_event(96)] * 2))
        with patch.object(hardware, "EVENT_LIMIT", 3):
            report = self.report(watch_s=4, interval_s=0.5, clock=clock,
                                 monitor=base.ScriptedMonitor(clock, steps))
        hotplug = report["hotplug"]
        self.assertEqual(len(hotplug["events"]), 3)
        self.assertEqual(len(hotplug["transitions"]), 3)
        self.assertEqual(hotplug["dropped"], (12 - 3) + (6 * 5 - 3))
        self.assertEqual(hotplug["final"]["card1-DP-1"], "disconnected")


class SummaryText(Edge):
    def test_summary_shows_only_graphics_boot_options(self):
        self.machine.intel()
        self.machine.write("proc/cmdline", "BOOT_IMAGE=/vmlinuz root=UUID=0123-4567 quiet "
                           "video=HDMI-A-1:1920x1080@60 i915.enable_psr=0 "
                           "systemd.hostname=private-host\n")
        out = "\n".join(hardware.summary(self.report()))
        self.assertIn("Boot options: video=HDMI-A-1:1920x1080@60 i915.enable_psr=0", out)
        self.assertNotIn("UUID", out)
        self.assertNotIn("private-host", out)

    def test_native_gpu_with_no_matching_egl_device(self):
        self.machine.intel()
        report = self.report(probe=base.probe(base.LLVMPIPE))
        self.assertEqual(report["gpus"][0]["renderer"], [])
        self.assertIn("software-renderer", codes(report, "error"))
        self.assertIn("renderer no EGL device", "\n".join(hardware.summary(report)))


class CommandLineAndFiles(Edge):
    def test_output_in_a_missing_folder_is_refused_before_collecting(self):
        target = self.root / "missing" / "report.json"
        with patch.object(hardware, "collect", side_effect=AssertionError("collected")), \
                contextlib.redirect_stderr(io.StringIO()) as err, \
                self.assertRaises(SystemExit) as raised:
            hardware.main(["--root", str(self.root), "--output", str(target)],
                          declared=base.declared)
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("is not in an existing directory", err.getvalue())
        self.assertFalse(target.parent.exists())

    @unittest.skipIf(os.geteuid() == 0, "root reads files regardless of their mode")
    def test_unreadable_attributes_are_absent_not_fatal(self):
        device, _ = self.machine.intel()
        for name in ("vendor", "boot_vga"):
            os.chmod(device / name, 0)
        self.addCleanup(os.chmod, device / "vendor", 0o644)
        self.addCleanup(os.chmod, device / "boot_vga", 0o644)
        report = self.report()
        gpu, = report["gpus"]
        self.assertEqual((gpu["pci_id"], gpu["boot_vga"]), (None, None))
        self.assertIn("[????:????]", "\n".join(hardware.summary(report)))

    def test_entries_that_are_not_pci_addresses_are_ignored(self):
        self.machine.intel()
        devices = self.machine.sys / "bus/pci/devices"
        (devices / "uevent").write_text("junk\n")
        (devices / "0000:00:02").mkdir()
        (devices / "0000:00:1f.8").mkdir()  # Function numbers stop at 7.
        report = self.report()
        self.assertEqual([device["address"] for device in report["pci"]], ["0000:00:02.0"])


class EdidLayouts(Edge):
    def test_several_extension_blocks_and_damage_in_the_last(self):
        data = bytearray(base.make_edid(extension=True))
        data[126] = 2
        data[127] = -sum(data[:127]) % 256
        displayid = bytearray(128)
        displayid[0] = 0x70
        displayid[127] = -sum(displayid[:127]) % 256
        info = hardware.edid(bytes(data + displayid))
        self.assertEqual((info["valid"], info["extensions"]), (True, [0x02, 0x70]))
        displayid[5] ^= 0xFF
        info = hardware.edid(bytes(data + displayid))
        self.assertEqual(info["error"], "extension block checksum mismatch")

    def test_detailed_timing_without_active_area_has_no_preferred_mode(self):
        data = bytearray(base.make_edid())
        offset = next(o for o in hardware.DESCRIPTORS if data[o:o + 2] != b"\0\0")
        data[offset + 2:offset + 8] = bytes(6)
        data[127] = -sum(data[:127]) % 256
        info = hardware.edid(bytes(data))
        self.assertTrue(info["valid"])
        self.assertIsNone(info["preferred"])


class DeviceAttribution(Edge):
    """Keep failures and display outputs attached to the right device."""

    def wifi_fallback(self):
        self.machine.intel()
        self.machine.write("dev/kmsg", "3,5,10,-;iwlwifi 0000:00:14.3: Direct firmware load "
                           "for iwlwifi-so-a0-gf-a0-90.ucode failed with error -2\n"
                           "6,6,11,-;iwlwifi 0000:00:14.3: loaded firmware version "
                           "89.202a2f7b.0 so-a0-gf-a0-89.ucode op_mode iwlmvm\n")
        return self.report()

    def usb_display(self):
        self.machine.intel()
        xhci = self.machine.pci("0000:00:14.0", 0x8086, 0xA36D, cls=0x0C0330, driver="xhci_hcd")
        interface = xhci / "usb1/1-2/1-2:1.0"
        interface.mkdir(parents=True)
        self.machine.bind(interface, "gud", "gud", bus="usb")
        card = self.machine.card(interface, 2, render=False)
        self.machine.connector(card, "Unknown-2", edid=base.make_edid(name="USB Panel"))
        return self.report()

    def test_fixtures_reproduce_both_gaps(self):
        report = self.wifi_fallback()
        self.assertEqual(report["kernel_log"]["firmware_failures"],
                         [{"file": "iwlwifi-so-a0-gf-a0-90.ucode", "error": -2,
                           "other_device": True}])
        self.assertEqual(report["gpus"][0]["support"], "native")
        self.setUp()
        report = self.usb_display()
        card = next(card for card in report["drm"]["cards"] if card["name"] == "card2")
        self.assertEqual((card["device"], card["driver"], card["support"]),
                         ("1-2:1.0", "gud", "unsupported"))
        self.assertIn("Unknown-2", {c["name"] for c in report["drm"]["connectors"]})
        self.assertEqual([gpu["address"] for gpu in report["gpus"]], ["0000:00:02.0"])

    def test_firmware_failures_of_other_devices_do_not_fail_the_gpu_report(self):
        """An Intel laptop whose Wi-Fi driver falls back to an older firmware version."""
        report = self.wifi_fallback()
        self.assertNotIn("firmware-load-failed", codes(report, "error"))
        self.assertEqual(report["status"], "passed")

    def test_gpu_or_unattributed_failure_wins_over_peripheral_for_same_firmware(self):
        self.machine.intel()
        for prefix in ("i915 0000:00:02.0: ", ""):
            gpu = prefix + "Direct firmware load for shared failed with error -5\n"
            other = "wifi 0000:00:14.3: Direct firmware load for shared failed with error -2\n"
            for messages in (other + gpu, gpu + other):
                with self.subTest(messages=messages):
                    self.machine.write("dev/kmsg", messages)
                    report = self.report()
                    self.assertIn("firmware-load-failed", codes(report, "error"))
                    self.assertEqual(report["kernel_log"]["firmware_failures"],
                                     [{"file": "shared", "error": -5}])

    def test_usb_display_adapter_is_reported_as_its_own_device(self):
        """A gud or DisplayLink adapter is a USB device, not the USB controller's GPU."""
        report = self.usb_display()
        card = next(card for card in report["drm"]["cards"] if card["name"] == "card2")
        self.assertNotEqual(card["pci"], "0000:00:14.0")
        self.assertTrue(any("card2" in line for line in hardware.summary(report)))


if __name__ == "__main__":
    unittest.main()

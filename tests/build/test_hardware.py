# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Fixture tests for the H01 hardware report. Synthetic sysfs trees, no devices or privileges."""

import contextlib
import errno
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "SoftwareOS/tools"))
import applications
import hardware

RELEASE = "7.3.8-arch1-1"
SERIAL_TEXT = "SN0042XYZ"
SERIAL = 0x12345678
DECLARED = {
    "i915": ["i915/skl_dmc_ver1_27.bin", "i915/skl_guc_70.1.1.bin"],
    "amdgpu": ["amdgpu/dimgrey_cavefish_sos.bin", "amdgpu/dimgrey_cavefish_smc.bin"],
    "nouveau": ["nvidia/tu117/gsp/booter_load-535.113.01.bin"],
}
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
MODIFYING = {"os.remove", "os.rename", "os.rmdir", "os.mkdir", "os.chmod", "os.chown",
             "os.symlink", "os.link", "os.truncate", "os.utime", "os.system", "os.exec",
             "os.posix_spawn", "os.fork", "subprocess.Popen", "shutil.rmtree", "shutil.move",
             "shutil.copyfile"}


class Audit:
    """Record writes and process launches, or every path opened, while a report is collected."""
    events = None
    paths = None

    @classmethod
    def hook(cls, event, args):
        if cls.paths is not None and event in ("open", "os.listdir", "os.scandir") and args \
                and isinstance(args[0], (str, bytes, os.PathLike)):
            cls.paths.append(os.fsdecode(args[0]))
        if cls.events is None:
            return
        if event == "open":
            _, mode, flags = args
            if (isinstance(flags, int) and flags & WRITE_FLAGS) or \
                    (isinstance(mode, str) and set(mode) & set("wax+")):
                cls.events.append((event, str(args[0])))
        elif event in MODIFYING:
            cls.events.append((event, repr(args)[:200]))


sys.addaudithook(Audit.hook)


def declared(module):
    return DECLARED.get(module, [])


def descriptor(tag, value):
    block = bytearray(18)
    block[3] = tag
    block[5:18] = (value.encode() + b"\n" + b" " * 13)[:13]
    return block


def make_edid(name="Example 24", serial=SERIAL, product=0x1234, extension=False):
    block = bytearray(128)
    block[0:8] = hardware.EDID_HEADER
    code = 0
    for letter in "EXA":
        code = code << 5 | (ord(letter) - 64)
    block[8:10] = code.to_bytes(2, "big")
    block[10:12] = product.to_bytes(2, "little")
    block[12:16] = serial.to_bytes(4, "little")
    block[16], block[17], block[18], block[19] = 10, 2024 - 1990, 1, 4
    block[21], block[22] = 53, 30
    # 1920x1080 at 148.5 MHz with 280 and 45 blanking lines gives 60 Hz.
    width, height, hblank, vblank = 1920, 1080, 280, 45
    timing = bytearray(18)
    timing[0:2] = (148_500_000 // 10_000).to_bytes(2, "little")
    timing[2], timing[3] = width & 0xFF, hblank & 0xFF
    timing[4] = (width >> 8) << 4 | hblank >> 8
    timing[5], timing[6] = height & 0xFF, vblank & 0xFF
    timing[7] = (height >> 8) << 4 | vblank >> 8
    block[54:72] = timing
    block[72:90] = descriptor(0xFC, name)
    block[90:108] = descriptor(0xFF, SERIAL_TEXT)
    block[108:126] = descriptor(0x10, "")
    block[126] = 1 if extension else 0
    block[127] = -sum(block[:127]) % 256
    if not extension:
        return bytes(block)
    cta = bytearray(128)
    cta[0], cta[1] = 0x02, 0x03
    cta[127] = -sum(cta[:127]) % 256
    return bytes(block + cta)


def kernel_event(connector=None, subsystem="drm", action="change"):
    fields = [f"{action}@/devices/pci0000:00/0000:00:02.0/drm/card1", f"ACTION={action}",
              "DEVPATH=/devices/pci0000:00/0000:00:02.0/drm/card1", f"SUBSYSTEM={subsystem}",
              "DEVNAME=dri/card1", "DEVTYPE=drm_minor", "HOTPLUG=1", "SEQNUM=4242"]
    if connector:
        fields.append(f"CONNECTOR={connector}")
    return "\0".join(fields).encode() + b"\0"


class Machine:
    """Build the parts of sysfs, procfs and /lib the report reads."""

    def __init__(self, root):
        self.root = Path(root)
        self.sys = self.root / "sys"
        for folder in ("bus/pci/devices", "class/drm", "devices/pci0000:00",
                       "firmware/efi", "class/dmi/id"):
            (self.sys / folder).mkdir(parents=True, exist_ok=True)
        self.write("sys/firmware/efi/fw_platform_size", "64\n")
        self.write("sys/class/dmi/id/sys_vendor", "Example Vendor\n")
        self.write("sys/class/dmi/id/product_name", "Example Desktop\n")
        self.write("sys/class/dmi/id/bios_version", "1.02\n")
        self.write("proc/sys/kernel/osrelease", RELEASE + "\n")
        self.write("proc/cmdline", "BOOT_IMAGE=/vmlinuz-linux root=UUID=0123-4567 rw quiet\n")
        self.write("proc/cpuinfo",
                   "processor\t: 0\nmodel name\t: Example CPU\nflags\t\t: fpu sse2\n")
        self.write("proc/fb", "")
        for name in ("iris_dri.so", "crocus_dri.so", "radeonsi_dri.so", "nouveau_dri.so",
                     "swrast_dri.so", "iHD_drv_video.so"):
            self.write(f"usr/lib/dri/{name}", "")

    def write(self, relative, content):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content)
        return path

    @staticmethod
    def link(path, target):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(os.path.relpath(target, path.parent))

    def bind(self, device, driver, module, bus="pci"):
        folder = self.sys / "bus" / bus / "drivers" / driver
        folder.mkdir(parents=True, exist_ok=True)
        if module and not os.path.lexists(folder / "module"):
            (self.sys / "module" / module).mkdir(parents=True, exist_ok=True)
            self.link(folder / "module", self.sys / "module" / module)
        self.link(device / "driver", folder)

    def pci(self, address, vendor, device, cls=0x030000, driver=None, module=None,
            boot_vga=None, parent=None):
        folder = (parent or self.sys / "devices/pci0000:00") / address
        folder.mkdir(parents=True)
        values = {"class": f"0x{cls:06x}", "vendor": f"0x{vendor:04x}",
                  "device": f"0x{device:04x}", "subsystem_vendor": "0x1d05",
                  "subsystem_device": "0x1100", "revision": "0x06",
                  "modalias": f"pci:v{vendor:08X}d{device:08X}sv00001D05sd00001100"
                              f"bc{cls >> 16:02X}sc{cls >> 8 & 0xFF:02X}i{cls & 0xFF:02X}"}
        if boot_vga is not None:
            values["boot_vga"] = "1" if boot_vga else "0"
        for key, value in values.items():
            (folder / key).write_text(value + "\n")
        self.write(str((folder / "power/runtime_status").relative_to(self.root)), "active\n")
        self.link(self.sys / "bus/pci/devices" / address, folder)
        if driver:
            self.bind(folder, driver, module or driver)
        return folder

    def card(self, device, number, render=True):
        folder = device / "drm" / f"card{number}"
        folder.mkdir(parents=True)
        self.link(folder / "device", device)
        self.link(self.sys / "class/drm" / folder.name, folder)
        if render:
            node = device / "drm" / f"renderD{128 + number}"
            node.mkdir()
            self.link(node / "device", device)
            self.link(self.sys / "class/drm" / node.name, node)
        return folder

    def connector(self, card, name, status="connected", edid=None, modes=None,
                  connector_id=None):
        folder = card / f"{card.name}-{name}"
        folder.mkdir()
        if connector_id is not None:
            (folder / "connector_id").write_text(f"{connector_id}\n")
        self.link(self.sys / "class/drm" / folder.name, folder)
        self.plug(folder, status, edid, modes)
        return folder

    @staticmethod
    def plug(folder, status, edid=None, modes=None):
        connected = status == "connected"
        if modes is None:
            modes = ("1920x1080", "1920x1080", "1280x720") if connected else ()
        (folder / "status").write_text(status + "\n")
        (folder / "enabled").write_text(("enabled" if connected else "disabled") + "\n")
        (folder / "dpms").write_text(("On" if connected else "Off") + "\n")
        (folder / "modes").write_text("".join(mode + "\n" for mode in modes))
        (folder / "edid").write_bytes(edid if edid is not None else b"")

    def firmware(self, *names, folder="lib/firmware"):
        for name in names:
            self.write(f"{folder}/{name}", b"\0")

    def intel(self, boot_vga=True):
        """A supported reference desktop: i915 with one monitor and one idle output."""
        device = self.pci("0000:00:02.0", 0x8086, 0x1912, driver="i915", boot_vga=boot_vga)
        card = self.card(device, 1)
        self.connector(card, "HDMI-A-1", edid=make_edid(), connector_id=95)
        self.connector(card, "DP-1", status="disconnected", connector_id=96)
        self.firmware("i915/skl_dmc_ver1_27.bin.zst")
        return device, card

    def simpledrm(self):
        device = self.sys / "devices/platform/simple-framebuffer.0"
        device.mkdir(parents=True)
        self.bind(device, "simple-framebuffer", "simpledrm", bus="platform")
        card = self.card(device, 0, render=False)
        self.connector(card, "Unknown-1", modes=("1920x1080",))
        self.write("proc/fb", "0 simpledrmdrmfb\n")
        return card


INTEL_RENDERER = {"software": False, "render_node": "renderD129", "drm_device": "card1",
                  "egl": "1.5", "egl_vendor": "Mesa Project", "vendor": "Intel",
                  "renderer": "Mesa Intel(R) HD Graphics 530 (SKL GT2)",
                  "version": "OpenGL ES 3.2 Mesa 26.3.2-arch1.1"}
LLVMPIPE = {"software": True, "egl": "1.5", "egl_vendor": "Mesa Project", "vendor": "Mesa",
            "renderer": "llvmpipe (LLVM 23.1.5, 256 bits)", "version": "OpenGL ES 3.2 Mesa 26.3.2"}


def probe(*devices):
    return lambda: {"status": "read", "devices": list(devices)}


def codes(report, severity=None):
    return {f["code"] for f in report["findings"] if severity in (None, f["severity"])}


class Fixture(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.machine = Machine(self.root)

    def report(self, **options):
        options.setdefault("declared", declared)
        return hardware.collect(self.root, **options)

    def run_main(self, *args, declared=declared):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = hardware.main(["--root", str(self.root), *args], declared=declared)
        return status, out.getvalue(), err.getvalue()


class SupportedHardware(Fixture):
    def test_reference_desktop_records_ids_driver_firmware_kms_and_display(self):
        self.machine.intel()
        report = self.report()
        self.assertEqual(report["status"], "passed", report["findings"])
        self.assertFalse(codes(report, "error") | codes(report, "warning"))
        gpu, = report["gpus"]
        self.assertEqual((gpu["pci_id"], gpu["revision"], gpu["class"], gpu["subsystem_id"]),
                         ("8086:1912", "06", "030000", "1d05:1100"))
        self.assertEqual((gpu["driver"], gpu["module"], gpu["support"], gpu["boot_vga"]),
                         ("i915", "i915", "native", True))
        self.assertEqual(gpu["kms"], {"cards": ["card1"], "render_nodes": ["renderD129"],
                                      "connectors": ["DP-1", "HDMI-A-1"], "modeset": None})
        self.assertEqual(gpu["mesa"], {"dri": ["iris", "crocus"], "vulkan": []})
        # A zstd-compressed file satisfies the declared name, as in Arch's linux-firmware.
        self.assertEqual(gpu["firmware"], [{"module": "i915", "declared": 2, "present": 1,
                                            "by_directory": {"i915": {"declared": 2,
                                                                      "present": 1}}}])
        dp, hdmi = report["drm"]["connectors"]
        self.assertEqual((hdmi["status"], hdmi["enabled"], hdmi["id"], hdmi["mode_count"],
                          hdmi["modes"]), ("connected", "enabled", 95, 3,
                                           ["1920x1080", "1280x720"]))
        self.assertEqual({key: hdmi["edid"][key] for key in
                          ("valid", "manufacturer", "product", "name", "year", "preferred")},
                         {"valid": True, "manufacturer": "EXA", "product": "1234",
                          "name": "Example 24", "year": 2024, "preferred": "1920x1080@60.00"})
        self.assertEqual((dp["status"], dp["edid"]), ("disconnected", None))
        self.assertEqual(report["pci"][0]["address"], "0000:00:02.0")
        self.assertEqual(report["kernel"], {"release": RELEASE, "efi": True,
                                            "efi_platform_size": "64", "cmdline": []})

    def test_edid_serial_numbers_are_never_recorded(self):
        self.machine.intel()
        document = json.dumps(self.report())
        self.assertNotIn(SERIAL_TEXT, document)
        self.assertNotIn(str(SERIAL), document)
        self.assertNotIn(f"{SERIAL:08x}", document)
        first = hardware.edid(make_edid())
        self.assertEqual(first["redacted_sha256"],
                         hardware.edid(make_edid(serial=7))["redacted_sha256"])
        self.assertNotEqual(first["redacted_sha256"],
                            hardware.edid(make_edid(product=0x4321))["redacted_sha256"])

    def test_edid_extensions_and_damage(self):
        good = make_edid(extension=True)
        self.assertEqual((hardware.edid(good)["valid"], hardware.edid(good)["extensions"]),
                         (True, [2]))
        self.assertIsNone(hardware.edid(b""))
        damaged = {
            "base block checksum mismatch": good[:20] + b"\x99" + good[21:],
            "extension block checksum mismatch": good[:200] + b"\x01" + good[201:],
            "missing header or incomplete 128-byte block": good[:100],
        }
        for error, data in damaged.items():
            with self.subTest(error):
                self.assertEqual((hardware.edid(data)["valid"], hardware.edid(data)["error"]),
                                 (False, error))
        self.assertEqual(hardware.edid(b"\0" * 128)["valid"], False)

    def test_hybrid_render_only_gpu_and_boot_vga(self):
        self.machine.intel(boot_vga=False)
        bridge = self.machine.sys / "devices/pci0000:00/0000:00:01.0"
        bridge.mkdir()
        nvidia = self.machine.pci("0000:01:00.0", 0x10DE, 0x1FF2, cls=0x030200,
                                  driver="nouveau", boot_vga=True, parent=bridge)
        self.machine.card(nvidia, 2)
        self.machine.firmware("nvidia/tu117/gsp/booter_load-535.113.01.bin")
        report = self.report()
        self.assertEqual(report["status"], "passed", report["findings"])
        intel, dgpu = report["gpus"]
        self.assertEqual((intel["boot_vga"], dgpu["boot_vga"]), (False, True))
        self.assertEqual((dgpu["class_name"], dgpu["support"], dgpu["kms"]["cards"]),
                         ("3D controller", "native", ["card2"]))
        self.assertIn("render-only", codes(report, "info"))

    def test_summary_names_hardware_and_findings(self):
        self.machine.intel()
        self.machine.write("usr/share/hwdata/pci.ids", "# comment\n8086  Intel Corporation\n"
                           "\t1912  HD Graphics 530\n\t\t1d05 1100  Board\nC 03  Display\n")
        status, out, _ = self.run_main()
        self.assertEqual(status, 0)
        for expected in ("PASSED", "[8086:1912] rev 06", "Intel Corporation · HD Graphics 530",
                         "driver i915 (native) · KMS card1", "connected HDMI-A-1",
                         "EXA 1234 \"Example 24\" 2024", "not connected: DP-1",
                         "firmware for i915: 1 of 2", "Mesa OpenGL iris, crocus",
                         "Renderer: not probed. Use --renderer.", "Hotplug: not watched"):
            self.assertIn(expected, out)


class MissingDevices(Fixture):
    def test_empty_root_reports_no_drm_and_no_gpu(self):
        with tempfile.TemporaryDirectory() as empty:
            report = hardware.collect(Path(empty), declared=declared)
            with contextlib.redirect_stdout(io.StringIO()) as out:
                status = hardware.main(["--root", empty, "--json"], declared=declared)
        self.assertEqual(status, 1)
        self.assertEqual(json.loads(out.getvalue())["status"], "failed")
        self.assertEqual(report["status"], "failed")
        self.assertEqual(codes(report, "error"), {"drm-unavailable", "no-display-controller"})
        self.assertEqual((report["pci"], report["gpus"], report["drm"]), ([], [], None))
        self.assertIn("not-uefi", codes(report, "warning"))
        json.dumps(report)
        lines = hardware.summary(report)
        self.assertTrue(lines[0].startswith("H01 hardware report · FAILED · 2 errors"))

    def test_machine_without_display_controller(self):
        self.machine.pci("0000:00:1f.6", 0x8086, 0x15B8, cls=0x020000, driver="e1000e")
        report = self.report()
        self.assertEqual(report["pci"][0]["driver"], "e1000e")
        self.assertEqual(report["gpus"], [])
        self.assertEqual(codes(report, "error"), {"no-display-controller",
                                                  "no-connected-display"})

    def test_gpu_without_driver_on_image_without_firmware(self):
        """An AMD desktop that boots the live image with no linux-firmware package."""
        self.machine.pci("0000:03:00.0", 0x1002, 0x73FF)
        self.machine.simpledrm()
        self.machine.write(f"lib/modules/{RELEASE}/modules.alias",
                           "alias pci:v00008086d00001912sv*sd*bc*sc*i* i915\n"
                           "alias pci:v00001002d000073FFsv*sd*bc*sc*i* amdgpu\n")
        self.machine.write("dev/kmsg", "\n".join((
            "6,100,1000,-;pci 0000:03:00.0: [1002:73ff] type 00 class 0x030000",
            "3,101,2000,-;amdgpu 0000:03:00.0: Direct firmware load for "
            "amdgpu/dimgrey_cavefish_sos.bin failed with error -2",
            " SUBSYSTEM=pci", " DEVICE=+pci:0000:03:00.0",
            "3,102,2100,-;amdgpu 0000:03:00.0: amdgpu: Fatal error during GPU init",
            "4,103,2200,-;amdgpu: probe of 0000:03:00.0 failed with error -2", "")))
        report = self.report()
        gpu, = report["gpus"]
        self.assertEqual((gpu["driver"], gpu["support"], gpu["candidate_modules"]),
                         (None, "none", ["amdgpu"]))
        self.assertEqual(gpu["firmware"][0]["module"], "amdgpu")
        self.assertEqual(report["kernel_log"]["firmware_failures"],
                         [{"file": "amdgpu/dimgrey_cavefish_sos.bin", "error": -2}])
        self.assertEqual(report["kernel_log"]["probe_failures"],
                         [{"device": "0000:03:00.0", "error": -2}])
        self.assertEqual(report["kernel_log"]["records"], 4)
        self.assertEqual(codes(report, "error"), {
            "gpu-no-driver", "firmware-missing", "firmware-framebuffer-only",
            "no-connected-display", "firmware-load-failed", "gpu-probe-failed"})
        self.assertIn("kernel-drm-errors", codes(report, "warning"))
        card, = report["drm"]["cards"]
        self.assertEqual((card["pci"], card["device"], card["driver"], card["support"]),
                         (None, "simple-framebuffer.0", "simple-framebuffer", "firmware"))
        message = next(f["message"] for f in report["findings"] if f["code"] == "gpu-no-driver")
        self.assertIn("Candidate modules: amdgpu.", message)

    def test_failed_services_are_named_without_failing_the_hardware(self):
        self.machine.intel()
        report = self.report(failed=["example.service", "srv-data.mount"])
        found = [f for f in report["findings"] if f["code"] == "service-failed"]
        self.assertEqual([f["subject"] for f in found], ["example.service", "srv-data.mount"])
        self.assertEqual((report["status"], self.report(strict=True, failed=["a.service"])["status"]),
                         ("passed", "failed"))
        for failed, line in ((["a.service"], "Services: 1 failed"), ([], "Services: none failed"),
                             (None, "Services: not read")):
            self.assertIn(line, hardware.summary(self.report(failed=failed)))

    def test_missing_firmware_for_bound_native_driver(self):
        device = self.machine.pci("0000:03:00.0", 0x1002, 0x73FF, driver="amdgpu")
        card = self.machine.card(device, 1)
        self.machine.connector(card, "DP-1", edid=make_edid())
        self.assertIn("firmware-missing", codes(self.report(), "error"))
        # firmware_class.path is searched first. Any present declared file clears the error.
        self.machine.write("sys/module/firmware_class/parameters/path", "/opt/firmware\n")
        self.machine.firmware("amdgpu/dimgrey_cavefish_smc.bin.xz", folder="opt/firmware")
        report = self.report()
        self.assertEqual(report["status"], "passed", report["findings"])
        self.assertEqual(report["gpus"][0]["firmware"][0]["present"], 1)

    def test_firmware_names_cannot_escape_the_search_path(self):
        self.machine.write("etc/passwd", "root:x:0:0\n")
        result = hardware.firmware(self.root, "evil", RELEASE,
                                   lambda module: ["../../etc/passwd", "/etc/passwd"])
        self.assertEqual((result["declared"], result["present"]), (2, 0))

    def test_unknown_firmware_list_is_a_warning(self):
        self.machine.intel()
        report = self.report(declared=lambda module: None)
        self.assertEqual(report["status"], "passed")
        self.assertIn("firmware-unknown", codes(report, "warning"))
        self.assertEqual(self.report(declared=lambda module: None, strict=True)["status"],
                         "failed")

    def test_bound_driver_without_kms_device(self):
        self.machine.pci("0000:03:00.0", 0x1002, 0x73FF, driver="amdgpu")
        self.machine.firmware("amdgpu/dimgrey_cavefish_smc.bin")
        self.assertEqual(codes(self.report(), "error"), {"gpu-no-kms", "no-connected-display"})

    def test_missing_mesa_driver_means_software_rendering(self):
        self.machine.intel()
        for name in ("iris_dri.so", "crocus_dri.so"):
            (self.root / "usr/lib/dri" / name).unlink()
        self.assertIn("mesa-driver-missing", codes(self.report(), "warning"))

    def test_no_connected_display_and_edid_problems(self):
        device = self.machine.pci("0000:00:02.0", 0x8086, 0x1912, driver="i915")
        card = self.machine.card(device, 1)
        idle = self.machine.connector(card, "DP-1", status="disconnected")
        self.assertIn("no-connected-display", codes(self.report(), "error"))
        cases = {b"": "edid-missing", make_edid()[:100]: "edid-invalid",
                 make_edid()[:20] + b"\x99" + make_edid()[21:]: "edid-invalid"}
        for data, code in cases.items():
            with self.subTest(code=code, size=len(data)):
                Machine.plug(idle, "connected", data)
                report = self.report()
                self.assertNotIn("no-connected-display", codes(report))
                self.assertIn(code, codes(report, "warning"))
        (idle / "enabled").write_text("disabled\n")
        self.assertIn("connector-disabled", codes(self.report(), "info"))

    def test_kernel_log_denied_or_absent(self):
        self.machine.intel()
        absent = self.report()["kernel_log"]
        self.assertEqual(absent["status"], "unavailable")
        real_open = os.open

        def denied(path, *args, **kwargs):
            if str(path).endswith("dev/kmsg"):
                raise PermissionError(errno.EPERM, "Operation not permitted")
            return real_open(path, *args, **kwargs)

        with patch.object(hardware.os, "open", denied):
            report = self.report()
        self.assertEqual(report["kernel_log"], {
            "status": "unavailable", "reason": "permission denied (kernel.dmesg_restrict)"})
        self.assertIn("kernel-log-unavailable", codes(report, "info"))
        self.assertEqual(report["status"], "passed")


class UnsupportedDevices(Fixture):
    def test_proprietary_and_passthrough_drivers_are_unsupported(self):
        bridge = self.machine.sys / "devices/pci0000:00/0000:00:01.0"
        bridge.mkdir()
        nvidia = self.machine.pci("0000:01:00.0", 0x10DE, 0x1FF2, driver="nvidia",
                                  boot_vga=True, parent=bridge)
        card = self.machine.card(nvidia, 1)
        self.machine.connector(card, "DP-1", edid=make_edid())
        self.machine.pci("0000:02:00.0", 0x1002, 0x73FF, driver="vfio-pci")
        report = self.report()
        self.assertEqual([gpu["support"] for gpu in report["gpus"]],
                         ["unsupported", "unsupported"])
        unsupported = [f["subject"] for f in report["findings"]
                       if f["code"] == "gpu-driver-unsupported"]
        self.assertEqual(unsupported, ["0000:01:00.0", "0000:02:00.0"])
        message = next(f["message"] for f in report["findings"]
                       if f["code"] == "no-connected-display")
        self.assertIn("attached only to unsupported or firmware devices", message)
        self.assertNotIn("gpu-no-kms", codes(report))

    def test_unknown_driver_is_unsupported(self):
        device = self.machine.pci("0000:00:02.0", 0x1234, 0xABCD, driver="fancygpu")
        card = self.machine.card(device, 1)
        self.machine.connector(card, "HDMI-A-1", edid=make_edid())
        report = self.report()
        self.assertEqual(report["gpus"][0]["support"], "unsupported")
        self.assertIn("gpu-driver-unsupported", codes(report, "error"))

    def test_firmware_framebuffer_only(self):
        self.machine.simpledrm()
        report = self.report()
        self.assertIn("firmware-framebuffer-only", codes(report, "error"))
        self.assertIn("no-display-controller", codes(report, "error"))
        self.assertEqual(report["drm"]["framebuffers"], [{"index": 0, "name": "simpledrmdrmfb"}])
        # efifb exposes no DRM device at all.
        self.machine.write("proc/fb", "0 EFI VGA\n")
        for name in os.listdir(self.root / "sys/class/drm"):
            (self.root / "sys/class/drm" / name).unlink()
        self.assertIn("firmware-framebuffer-only", codes(self.report(), "error"))

    def test_kms_disabled_on_command_line_or_module(self):
        self.machine.intel()
        self.machine.write("proc/cmdline", "root=UUID=0123 nomodeset i915.enable_guc=3 "
                           "modprobe.blacklist=nouveau drm.debug=0x1e quiet\n")
        report = self.report()
        self.assertEqual(report["kernel"]["cmdline"], ["nomodeset", "i915.enable_guc=3",
                                                       "modprobe.blacklist=nouveau",
                                                       "drm.debug=0x1e"])
        self.assertIn(("kms-disabled", "kernel"),
                      {(f["code"], f["subject"]) for f in report["findings"]})
        self.machine.write("proc/cmdline", "quiet\n")
        self.machine.write("sys/module/i915/parameters/modeset", "0\n")
        report = self.report()
        self.assertIn(("kms-disabled", "0000:00:02.0"),
                      {(f["code"], f["subject"]) for f in report["findings"]})
        self.assertEqual(report["gpus"][0]["kms"]["modeset"], "0")

    def test_virtual_gpu_passes_only_without_strict(self):
        device = self.machine.pci("0000:00:01.0", 0x1234, 0x1111, driver="bochs-drm",
                                  module="bochs")
        card = self.machine.card(device, 0)
        self.machine.connector(card, "Virtual-1", edid=make_edid())
        self.machine.write("proc/cpuinfo", "model name\t: QEMU Virtual CPU\n"
                           "flags\t\t: fpu hypervisor\n")
        report = self.report()
        self.assertEqual(report["status"], "passed", report["findings"])
        self.assertEqual(codes(report, "warning"), {"virtual-gpu", "virtual-machine"})
        self.assertEqual(report["gpus"][0]["module"], "bochs")
        self.assertEqual(self.run_main()[0], 0)
        status, out, _ = self.run_main("--strict")
        self.assertEqual(status, 1)
        self.assertIn("FAILED · 0 errors, 2 warnings (strict)", out)

    def test_virtio_gpu_reports_the_drm_driver(self):
        device = self.machine.pci("0000:00:01.0", 0x1AF4, 0x1050, driver="virtio-pci",
                                  module="virtio_pci")
        virtio = device / "virtio0"
        virtio.mkdir()
        self.machine.bind(virtio, "virtio_gpu", "virtio_gpu", bus="virtio")
        card = self.machine.card(virtio, 0)
        self.machine.connector(card, "Virtual-1", edid=make_edid())
        gpu, = self.report()["gpus"]
        self.assertEqual((gpu["driver"], gpu["pci_driver"], gpu["module"], gpu["support"],
                          gpu["kms"]["cards"]),
                         ("virtio_gpu", "virtio-pci", "virtio_gpu", "virtual", ["card0"]))

    def test_legacy_boot_warns(self):
        self.machine.intel()
        (self.root / "sys/firmware/efi/fw_platform_size").unlink()
        (self.root / "sys/firmware/efi").rmdir()
        self.assertIn("not-uefi", codes(self.report(), "warning"))


class Renderer(Fixture):
    def test_hardware_context_is_matched_to_its_render_node(self):
        self.machine.intel()
        report = self.report(probe=probe(INTEL_RENDERER, LLVMPIPE))
        self.assertEqual(report["status"], "passed", report["findings"])
        self.assertEqual(report["gpus"][0]["renderer"], [INTEL_RENDERER])
        out = "\n".join(hardware.summary(report))
        self.assertIn("renderer Mesa Intel(R) HD Graphics 530 (SKL GT2) · OpenGL ES 3.2", out)
        self.assertIn("Renderer: 2 EGL devices · software llvmpipe", out)
        self.assertIsNone(self.report()["gpus"][0]["renderer"])

    def test_native_gpu_without_hardware_context_fails(self):
        self.machine.intel()
        failed = dict(INTEL_RENDERER, error="eglInitialize failed with 0x3001")
        for key in ("renderer", "vendor", "version"):
            del failed[key]
        cases = {"no EGL device": probe(LLVMPIPE),
                 "eglInitialize failed": probe(failed, LLVMPIPE),
                 "llvmpipe": probe(dict(LLVMPIPE, render_node="renderD129"))}
        for reason, fake in cases.items():
            with self.subTest(reason):
                report = self.report(probe=fake)
                finding, = [f for f in report["findings"] if f["code"] == "software-renderer"]
                self.assertEqual((finding["severity"], finding["category"]), ("error", "problem"))
                self.assertIn(reason, finding["message"])

    def test_virtual_gpu_may_use_software_rendering(self):
        device = self.machine.pci("0000:00:01.0", 0x1234, 0x1111, driver="bochs-drm")
        card = self.machine.card(device, 0)
        self.machine.connector(card, "Virtual-1", edid=make_edid())
        report = self.report(probe=probe(dict(LLVMPIPE, render_node="renderD128")))
        self.assertNotIn("software-renderer", codes(report))

    def test_unavailable_renderer_is_missing_evidence(self):
        self.machine.intel()
        report = self.report(probe=lambda: {"status": "unavailable", "reason": "OSError: x"})
        finding, = [f for f in report["findings"] if f["code"] == "renderer-unavailable"]
        self.assertEqual((finding["severity"], finding["category"]),
                         ("warning", "missing-evidence"))
        self.assertEqual(report["status"], "passed")
        self.assertIsNone(report["gpus"][0]["renderer"])
        self.assertIn("Renderer: OSError: x", "\n".join(hardware.summary(report)))

    def test_child_output_is_bounded_and_sanitized(self):
        def child(stdout, returncode=0):
            done = subprocess.CompletedProcess(
                [], returncode, stdout, "pci id for fd 26: 10de:1ff2, driver (null)\n")
            return patch.object(hardware.subprocess, "run", return_value=done)

        good = {"devices": [dict(INTEL_RENDERER, render_node="/dev/dri/renderD129",
                                 renderer="\x1b[2JEvil" + "x" * 400, extra="dropped"),
                            "junk", dict(LLVMPIPE)] + [LLVMPIPE] * 40}
        with child("loader noise\n" + json.dumps(good) + "\n") as run:
            result = hardware.renderer()
        command, options = run.call_args.args[0], run.call_args.kwargs
        self.assertEqual(command[-1], "--egl-probe")
        self.assertEqual(options["env"]["MESA_SHADER_CACHE_DISABLE"], "true")
        self.assertEqual(options["env"]["__GL_SHADER_DISK_CACHE"], "0")
        self.assertNotIn("HOME", options["env"])
        first = result["devices"][0]
        self.assertEqual((result["status"], first["render_node"]), ("read", "renderD129"))
        self.assertNotIn("extra", first)
        self.assertTrue(first["renderer"].startswith("\\x1b[2JEvil"))
        self.assertLessEqual(len(first["renderer"]), 161)
        self.assertEqual(len(result["devices"]), 31)
        unavailable = {
            json.dumps({"error": "OSError: libEGL.so.1: cannot open shared object file"}):
                "OSError: libEGL.so.1: cannot open shared object file",
            "not json\n": "probe exited with status 0",
            "": "probe exited with status 0",
            json.dumps({"devices": "many"}): "probe exited with status 0",
        }
        for stdout, reason in unavailable.items():
            with self.subTest(stdout=stdout), child(stdout):
                self.assertEqual(hardware.renderer(), {"status": "unavailable", "reason": reason})
        with child("", returncode=-11):
            self.assertEqual(hardware.renderer()["reason"], "probe exited with status -11")
        with patch.object(hardware.subprocess, "run",
                          side_effect=subprocess.TimeoutExpired("probe", 30)):
            self.assertEqual(hardware.renderer()["reason"], "probe timed out after 30 s")

    def test_child_mode_reports_errors_as_data(self):
        for behaviour, expected in ((lambda: [LLVMPIPE], {"devices": [LLVMPIPE]}),
                                    (lambda: (_ for _ in ()).throw(OSError("no EGL")),
                                     {"error": "OSError: no EGL"})):
            out = io.StringIO()
            with patch.object(hardware, "egl_devices", behaviour), \
                    contextlib.redirect_stdout(out):
                self.assertEqual(hardware.main(["--egl-probe"]), 0)
            self.assertEqual(json.loads(out.getvalue()), expected)

    @unittest.skipUnless(os.environ.get("H01_LIVE_RENDERER") == "1",
                         "set H01_LIVE_RENDERER=1 to create EGL contexts on this machine")
    def test_live_renderer_probe(self):
        result = hardware.renderer()
        self.assertIn(result["status"], {"read", "unavailable"})
        for entry in result.get("devices", []):
            self.assertIsInstance(entry["software"], bool)


class Categories(Fixture):
    def test_missing_evidence_is_distinct_from_unsupported_hardware(self):
        bridge = self.machine.sys / "devices/pci0000:00/0000:00:01.0"
        bridge.mkdir()
        nvidia = self.machine.pci("0000:01:00.0", 0x10DE, 0x1FF2, driver="nvidia",
                                  parent=bridge)
        self.machine.card(nvidia, 2)
        self.machine.intel(boot_vga=False)
        report = self.report(declared=lambda module: None)
        by_category = {}
        for finding in report["findings"]:
            by_category.setdefault(finding["category"], set()).add(finding["code"])
        self.assertEqual(by_category["unsupported"], {"gpu-driver-unsupported"})
        self.assertEqual(by_category["missing-evidence"], {"firmware-unknown",
                                                           "kernel-log-unavailable"})
        self.assertNotIn("problem", by_category)
        self.assertIn("1 error, 2 warnings · 1 unsupported, 3 missing-evidence",
                      hardware.summary(report)[0])

    def test_codes_have_fixed_severity_and_category_and_are_documented(self):
        handoff = (ROOT / "docs/handoffs/H01.md").read_text()
        for code, (severity, category) in hardware.CODES.items():
            with self.subTest(code=code):
                self.assertIn(severity, hardware.SEVERITIES)
                self.assertIn(category, hardware.CATEGORIES)
                self.assertIn(f"`{code}`", handoff)
        source = (ROOT / "tools/hardware.py").read_text()
        used = set(re.findall(r'add\("([a-z0-9-]+)"', source))
        self.assertEqual(used, set(hardware.CODES))


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class ScriptedMonitor:
    """Advance a fake clock and apply scheduled hotplug changes with their uevents."""

    def __init__(self, clock, steps):
        self.clock, self.start, self.steps = clock, clock.now, list(steps)

    def receive(self, timeout):
        self.clock.now += timeout
        messages = []
        while self.steps and self.steps[0][0] <= self.clock.now - self.start:
            _, change, sent = self.steps.pop(0)
            saved, Audit.events = Audit.events, None  # The test's own writes are not audited.
            try:
                change()
            finally:
                Audit.events = saved
            messages += sent
        return messages


class Hotplug(Fixture):
    def setUp(self):
        super().setUp()
        device, card = self.machine.intel()
        self.port = card / "card1-DP-1"
        self.clock = Clock()

    def test_watch_records_uevents_and_connector_changes(self):
        steps = [
            (1.0, lambda: Machine.plug(self.port, "connected", make_edid()),
             [kernel_event(96), kernel_event(subsystem="usb"), b"libudev\0junk",
              kernel_event()]),
            (2.0, lambda: Machine.plug(self.port, "disconnected"), [kernel_event(96)]),
        ]
        monitor = ScriptedMonitor(self.clock, steps)
        report = self.report(watch_s=3, interval_s=0.5, monitor=monitor, clock=self.clock)
        hotplug = report["hotplug"]
        self.assertEqual((hotplug["watched_s"], hotplug["uevents"]), (3, "listening"))
        self.assertEqual(hotplug["initial"], {"card1-DP-1": "disconnected",
                                              "card1-HDMI-A-1": "connected"})
        self.assertEqual(hotplug["final"], hotplug["initial"])
        self.assertEqual([(e["t_s"], e.get("connector_name")) for e in hotplug["events"]],
                         [(1.0, "card1-DP-1"), (1.0, None), (2.0, "card1-DP-1")])
        self.assertEqual(hotplug["events"][0], {
            "action": "change", "device": "card1", "hotplug": True, "connector": 96,
            "seqnum": 4242, "connector_name": "card1-DP-1", "t_s": 1.0})
        status = [(c["t_s"], c["from"], c["to"]) for c in hotplug["transitions"]
                  if c["field"] == "status"]
        self.assertEqual(status, [(1.0, "disconnected", "connected"),
                                  (2.0, "connected", "disconnected")])
        fields = {c["field"] for c in hotplug["transitions"] if c["t_s"] == 1.0}
        self.assertEqual(fields, {"status", "enabled", "dpms", "modes", "edid"})
        self.assertNotIn("hotplug-not-observed", codes(report))
        out = "\n".join(hardware.summary(report))
        self.assertIn("1.000 s card1-DP-1 status disconnected → connected", out)

    def test_polling_continues_without_uevents(self):
        changes = [(1.5, lambda: Machine.plug(self.port, "connected", make_edid()))]

        def wait(seconds):
            self.clock.now += seconds
            while changes and changes[0][0] <= self.clock.now - 1000.0:
                saved, Audit.events = Audit.events, None
                try:
                    changes.pop(0)[1]()
                finally:
                    Audit.events = saved

        report = self.report(watch_s=2, interval_s=0.5, monitor=None,
                             monitor_reason="Permission denied", clock=self.clock, wait=wait)
        hotplug = report["hotplug"]
        self.assertEqual(hotplug["uevents"], "unavailable: Permission denied")
        self.assertEqual(hotplug["final"]["card1-DP-1"], "connected")
        self.assertIn((1.5, "status"), {(c["t_s"], c["field"]) for c in hotplug["transitions"]})
        self.assertIn("hotplug-monitor-unavailable", codes(report, "warning"))

    def test_connector_appearing_during_watch(self):
        card = self.root / "sys/devices/pci0000:00/0000:00:02.0/drm/card1"
        steps = [(0.5, lambda: self.machine.connector(card, "DP-2", edid=make_edid()), [])]
        report = self.report(watch_s=1, interval_s=0.5,
                             monitor=ScriptedMonitor(self.clock, steps), clock=self.clock)
        self.assertIn({"t_s": 0.5, "connector": "card1-DP-2", "field": "present",
                       "from": False, "to": True}, report["hotplug"]["transitions"])

    def test_quiet_watch_is_recorded(self):
        report = self.report(watch_s=1, interval_s=0.5,
                             monitor=ScriptedMonitor(self.clock, []), clock=self.clock)
        self.assertEqual(report["hotplug"]["events"], [])
        self.assertIn("hotplug-not-observed", codes(report, "info"))
        self.assertEqual(report["status"], "passed")

    def test_uevent_parser_accepts_only_drm_kernel_events(self):
        self.assertEqual(hardware.uevent(kernel_event(95))["connector"], 95)
        for message in (kernel_event(subsystem="usb"), b"libudev\0SUBSYSTEM=drm\0", b"",
                        b"change@/x\0SUBSYSTEM=drm\0CONNECTOR=abc\0HOTPLUG=0\0"):
            event = hardware.uevent(message)
            self.assertTrue(event is None or "connector" not in event, message)
        self.assertEqual(hardware.uevent(b"change@/x\0SUBSYSTEM=drm\0HOTPLUG=0\0"),
                         {"hotplug": False})

    def test_command_line_bounds(self):
        for args in (["--watch", "-1"], ["--watch", "nan"], ["--watch", "3601"],
                     ["--interval", "0"], ["--interval", "inf"]):
            with self.subTest(args=args), self.assertRaises(SystemExit) as raised, \
                    contextlib.redirect_stderr(io.StringIO()):
                hardware.main(["--root", str(self.root), *args], declared=declared)
            self.assertEqual(raised.exception.code, 2)


class ReadOnly(Fixture):
    def snapshot(self):
        state = {}
        for folder, dirs, files in os.walk(self.root):
            for name in dirs + files:
                path = Path(folder) / name
                info = path.lstat()
                content = os.readlink(path) if path.is_symlink() else \
                    path.read_bytes() if path.is_file() else None
                state[str(path.relative_to(self.root))] = (info.st_mode, info.st_mtime_ns,
                                                           content)
        return state

    def test_report_and_watch_open_nothing_for_writing(self):
        self.machine.intel()
        self.machine.simpledrm()
        self.machine.write("dev/kmsg", "3,1,1,-;Direct firmware load for x.bin failed with "
                           "error -2\n")
        before = self.snapshot()
        clock = Clock()
        monitor = ScriptedMonitor(clock, [(0.5, lambda: None, [kernel_event(95)])])
        Audit.events = []
        try:
            report = self.report(watch_s=1, interval_s=0.5, monitor=monitor, clock=clock)
            hardware.summary(report)
            json.dumps(report)
            events = Audit.events
        finally:
            Audit.events = None
        self.assertEqual(events, [])
        self.assertEqual(self.snapshot(), before)

    def test_fifo_attributes_are_skipped_without_blocking(self):
        device, _ = self.machine.intel()
        (device / "vendor").unlink()
        os.mkfifo(device / "vendor")
        os.makedirs(self.root / "usr/share/hwdata")
        os.mkfifo(self.root / "usr/share/hwdata/pci.ids")
        report = self.report()
        self.assertEqual((report["pci"][0]["vendor"], report["pci"][0]["device"]),
                         (None, "1912"))
        self.assertEqual((report["gpus"][0]["pci_id"], report["gpus"][0]["vendor_name"]),
                         (None, None))
        self.assertIn("[????:????]", "\n".join(hardware.summary(report)))

    def test_junk_attributes_do_not_crash(self):
        device, card = self.machine.intel()
        junk = bytes(range(256)) * 4
        for path in (device / "class", device / "vendor", device / "revision",
                     device / "boot_vga", card / "card1-HDMI-A-1/modes",
                     card / "card1-HDMI-A-1/status", card / "card1-HDMI-A-1/connector_id",
                     self.root / "proc/cmdline", self.root / "proc/fb",
                     self.root / "proc/cpuinfo", self.root / "sys/class/dmi/id/sys_vendor"):
            path.write_bytes(junk)
        (card / "card1-HDMI-A-1/edid").write_bytes(os.urandom(256))
        report = self.report()
        json.dumps(report)
        self.assertTrue(hardware.summary(report))
        self.assertIsNone(report["pci"][0]["class"])
        self.assertFalse(any("\x1b" in line for line in hardware.summary(report)))

    def test_default_firmware_query_runs_only_modinfo(self):
        calls = []

        def run(command, **options):
            calls.append((command, options["env"]))
            return subprocess.CompletedProcess(command, 0, "amdgpu/a.bin\namdgpu/a.bin\n"
                                               "amdgpu/b.bin\n", "")

        with patch.object(hardware.shutil, "which", return_value="/usr/bin/modinfo"), \
                patch.object(hardware.subprocess, "run", run):
            self.assertEqual(hardware.declared_firmware("amdgpu", RELEASE),
                             ["amdgpu/a.bin", "amdgpu/b.bin"])
            for bad in ("../amdgpu", "amdgpu;id", "", None):
                self.assertIsNone(hardware.declared_firmware(bad, RELEASE))
        self.assertEqual(calls[0][0], ["/usr/bin/modinfo", "-F", "firmware", "-k", RELEASE,
                                       "amdgpu"])
        self.assertEqual(len(calls), 1)
        self.assertNotIn("HOME", calls[0][1])
        failed = subprocess.CompletedProcess([], 1, "", "not found")
        with patch.object(hardware.shutil, "which", return_value="/usr/bin/modinfo"), \
                patch.object(hardware.subprocess, "run", return_value=failed):
            self.assertIsNone(hardware.declared_firmware("amdgpu", RELEASE))
        with patch.object(hardware.shutil, "which", return_value=None):
            self.assertIsNone(hardware.declared_firmware("amdgpu", RELEASE))
        timeout = subprocess.TimeoutExpired(["modinfo"], 20)
        with patch.object(hardware.shutil, "which", return_value="/usr/bin/modinfo"), \
                patch.object(hardware.subprocess, "run", side_effect=timeout):
            self.assertIsNone(hardware.declared_firmware("amdgpu", RELEASE))

    def test_failed_services_come_from_one_read_only_query(self):
        calls = []

        def run(command, **options):
            calls.append(command)
            return subprocess.CompletedProcess(
                command, 0, "example.service loaded failed failed Example\n"
                "bad\x1b[2J.service loaded failed failed Hostile name\n" + "x.service\n" * 3
                + "".join(f"n{i}.service loaded failed failed\n" for i in range(90)), "")

        with patch.object(hardware.shutil, "which", side_effect=lambda name, path: f"/usr/bin/{name}"), \
                patch.object(hardware.subprocess, "run", run):
            found = hardware.failed_services()
        self.assertEqual(calls, [["/usr/bin/systemctl", "list-units", "--failed", "--plain",
                                  "--no-legend", "--no-pager"]])
        self.assertEqual(found[:3], ["example.service", "bad\\x1b[2J.service", "x.service"])
        self.assertEqual(len(found), hardware.MESSAGE_LIMIT)
        with patch.object(hardware.shutil, "which", return_value=None):
            self.assertIsNone(hardware.failed_services())

    def test_json_output_file_is_new_and_matches_stdout(self):
        self.machine.intel()
        target = self.root.parent / f"{self.root.name}-report.json"
        self.addCleanup(lambda: target.unlink(missing_ok=True))
        status, out, _ = self.run_main("--json", "--output", str(target))
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(target.read_text())["gpus"], json.loads(out)["gpus"])
        with self.assertRaises(SystemExit) as raised, contextlib.redirect_stderr(io.StringIO()):
            self.run_main("--output", str(target))
        self.assertEqual(raised.exception.code, 2)

    def test_live_system_report_is_well_formed(self):
        # Reads this worker's own sysfs. Results vary, so only the structure is checked.
        report = hardware.collect(Path("/"), declared=lambda module: None)
        json.dumps(report)
        self.assertIn(report["status"], {"passed", "failed"})
        self.assertTrue(hardware.summary(report))


class FixtureBoundary(Fixture):
    """A fixture root is untrusted data. Host probes must never run for it."""

    def host_entry_points(self):
        calls = []

        def entry(name, result):
            def record(*args, **kwargs):
                calls.append(name)
                return result
            return record

        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        for target, name, result in (
                (hardware, "open_monitor", (None, "stubbed")),
                (hardware, "renderer", {"status": "unavailable", "reason": "stubbed"}),
                (hardware, "egl_devices", []),
                (hardware, "declared_firmware", []),
                (hardware, "failed_services", []),
                (hardware.subprocess, "run", None),
                (hardware.socket, "socket", None)):
            stack.enter_context(patch.object(target, name, entry(name, result)))
        return calls

    def test_watch_and_renderer_are_refused_before_anything_opens(self):
        self.machine.intel()
        calls = self.host_entry_points()
        for args, option in ((["--watch", "0.05"], "--watch"), (["--renderer"], "--renderer"),
                             (["--watch", "0.05", "--renderer"], "--watch")):
            with self.subTest(args=args):
                err = io.StringIO()
                with self.assertRaises(SystemExit) as raised, contextlib.redirect_stderr(err):
                    hardware.main(["--root", str(self.root), *args])
                self.assertEqual(raised.exception.code, 2)
                self.assertIn(f"{option} ", err.getvalue())
                self.assertIn("cannot be combined with --root", err.getvalue())
        self.assertEqual(calls, [])

    def test_fixture_report_runs_no_host_probe(self):
        self.machine.intel()
        calls = self.host_entry_points()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(hardware.main(["--root", str(self.root), "--json"]), 0)
        report = json.loads(out.getvalue())
        self.assertEqual(calls, [])
        self.assertEqual(report["source"], "fixture")
        self.assertEqual((report["gpus"][0]["firmware"][0]["declared"], report["renderer"]),
                         (None, {"status": "not requested"}))
        finding, = [f for f in report["findings"] if f["code"] == "firmware-unknown"]
        self.assertEqual(finding["category"], "missing-evidence")

    def test_collect_refuses_host_probes_for_a_fixture(self):
        self.machine.intel()
        monitor = object.__new__(hardware.UeventMonitor)  # No socket is opened.
        for options in ({"probe": hardware.renderer}, {"monitor": monitor, "watch_s": 1}):
            with self.subTest(options=sorted(options)), self.assertRaises(ValueError):
                hardware.collect(self.root, declared=declared, **options)

    def test_host_mode_alone_wires_host_probes(self):
        self.machine.intel()
        real_collect, seen = hardware.collect, []

        def collect(root, **options):
            seen.append((root, options))
            return real_collect(self.root, declared=declared)

        calls = self.host_entry_points()
        quiet = contextlib.ExitStack()
        quiet.enter_context(contextlib.redirect_stdout(io.StringIO()))
        quiet.enter_context(contextlib.redirect_stderr(io.StringIO()))
        with patch.object(hardware, "collect", collect), quiet:
            hardware.main(["--watch", "0.05", "--renderer"])
            hardware.main([])
        (root, watched), (_, plain) = seen
        self.assertEqual((root, calls), (Path("/"), ["open_monitor"]))
        self.assertIs(watched["probe"], hardware.renderer)
        self.assertEqual((watched["watch_s"], watched["monitor_reason"]), (0.05, "stubbed"))
        self.assertEqual((plain["probe"], plain["watch_s"], plain["monitor"]), (None, 0, None))


CODE_EDITOR = """schema = 1
id = "code"
name = "Code"
packages = ["code"]
executable = "/usr/bin/code"
args = []
display = "wayland"
profile = "documents"
"""
SAMPLE_EDITOR = CODE_EDITOR.replace('"code"', '"sample-editor"').replace(
    'name = "Code"', 'name = "Sample Editor"').replace("/usr/bin/code", "/usr/bin/sample-editor")


class Independence(Fixture):
    """The report must not depend on any application catalog, or even look at one."""
    CATALOGS = ("usr/share/softwareos/catalog", "SoftwareOS/catalog")
    HARDWARE = ("sys/", "proc/", "dev/", "lib/", "usr/lib/", "usr/share/hwdata/",
                "usr/share/vulkan/", "etc/vulkan/")

    def install(self, manifests):
        for folder in self.CATALOGS:
            shutil.rmtree(self.root / folder, ignore_errors=True)
            for name, content in manifests.items():
                self.machine.write(f"{folder}/{name}", content)
        ids = sorted(name.removesuffix(".toml") for name in manifests)
        self.machine.write("profiles/live/applications.toml",
                           f"applications = {json.dumps(ids)}\n")
        # Outside the audited window: the catalog must be one the platform accepts.
        self.assertEqual(sorted(applications.reviewed(self.root / self.CATALOGS[0])), ids)

    def observe(self):
        Audit.paths = []
        try:
            report = self.report()
            paths = Audit.paths
        finally:
            Audit.paths = None
        del report["collected_utc"]
        return report, paths

    def test_catalog_changes_nothing_and_is_never_read(self):
        device = self.machine.pci("0000:03:00.0", 0x1002, 0x73FF)  # Also reads modules.alias
        self.machine.write(f"lib/modules/{RELEASE}/modules.alias",
                           "alias pci:v00001002d000073FFsv*sd*bc*sc*i* amdgpu\n")
        self.machine.intel(boot_vga=False)
        baseline, paths = self.observe()
        amd = next(gpu for gpu in baseline["gpus"] if gpu["address"] == device.name)
        self.assertEqual(amd["candidate_modules"], ["amdgpu"])
        project = {path.name: path.read_text()
                   for path in sorted((ROOT / "SoftwareOS/catalog").glob("*.toml"))}
        for name, manifests in (("code editor regression", {"code.toml": CODE_EDITOR}),
                                ("replacement", {"code.toml": CODE_EDITOR,
                                                 "sample-editor.toml": SAMPLE_EDITOR}),
                                ("project", project)):
            with self.subTest(name):
                self.install(manifests)
                report, seen = self.observe()
                self.assertEqual(report, baseline)
                paths += seen
        root, tool = os.path.realpath(self.root), os.path.realpath(hardware.__file__)
        self.assertIn(tool, map(os.path.realpath, paths))
        for path in map(os.path.abspath, paths):
            if os.path.realpath(path) == tool:
                continue
            relative = os.path.relpath(path, root)
            with self.subTest(path=relative):
                self.assertFalse(relative.startswith(".."))
                self.assertTrue((relative + "/").startswith(self.HARDWARE))


if __name__ == "__main__":
    unittest.main()

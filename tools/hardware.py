# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Read-only H01 hardware report: PCI IDs, GPU drivers, firmware, KMS, displays and hotplug.

The report reads sysfs, procfs, the firmware search path and, when permitted, the kernel
log. It asks systemd which services failed. It never writes to sysfs, loads modules, changes
modes or forces a connector probe.
Only --renderer touches a GPU: a child process asks Mesa through EGL for each render node's
OpenGL ES renderer, with shader caches disabled. EDID serial numbers are dropped before
anything is recorded. No application is described, so the same report applies to any
selected profile.
"""

import ctypes

import argparse
from datetime import datetime, timezone
import fnmatch
import hashlib
import json
import math
import os
from pathlib import Path
import re
import select
import shutil
import socket
import stat
import subprocess
import sys
import time

SCHEMA = 1
READ_LIMIT = 64 * 1024  # An EDID with all 255 extension blocks is 32 KiB.
TABLE_LIMIT = 32 * 2**20  # pci.ids, modules.alias and the kernel log
SHOWN_MODES = 16
EVENT_LIMIT = 1000
MESSAGE_LIMIT = 50
SEVERITIES = ("error", "warning", "info")
PCI_ADDRESS = re.compile(r"[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]")
CARD = re.compile(r"card\d+")
CONNECTOR = re.compile(r"(card\d+)-(.+)")
RENDER = re.compile(r"renderD\d+")
MODULE = re.compile(r"[A-Za-z0-9_-]{1,64}")
EDID_HEADER = bytes.fromhex("00ffffffffffff00")
DESCRIPTORS = (54, 72, 90, 108)
DISPLAY_CLASSES = {"00": "VGA compatible controller", "01": "XGA controller",
                   "02": "3D controller", "80": "Display controller"}
DMI_FIELDS = ("sys_vendor", "product_name", "product_version", "product_family",
              "board_vendor", "board_name", "bios_vendor", "bios_version", "bios_date",
              "bios_release", "chassis_type")
COMPRESSED = ("", ".zst", ".xz")
MODESET_OFF = {"0", "N", "n"}

# How the selected profile can use each kernel driver. The live profile ships in-kernel DRM
# drivers and Mesa with no proprietary modules. Every other driver is unsupported.
DRIVER_SUPPORT = {
    **dict.fromkeys(("i915", "xe", "amdgpu", "radeon", "nouveau"), "native"),
    **dict.fromkeys(("virtio_gpu", "virtio-pci", "bochs", "bochs-drm", "qxl", "vmwgfx",
                     "cirrus", "cirrus-qemu", "hyperv_drm"), "virtual"),
    **dict.fromkeys(("ast", "mgag200"), "basic"),
    **dict.fromkeys(("simple-framebuffer", "simpledrm", "efi-framebuffer",
                     "vesa-framebuffer", "ofdrm"), "firmware"),
}
DISPLAY_SUPPORT = {"native", "virtual", "basic"}
# Mesa userspace drivers that can accelerate each kernel driver. Without one, Mesa falls back
# to software rendering.
MESA_DRIVERS = {"i915": ("iris", "crocus", "i915"), "xe": ("iris",), "amdgpu": ("radeonsi",),
                "radeon": ("radeonsi", "r600", "r300"), "nouveau": ("nouveau",),
                "virtio_gpu": ("virtio_gpu",), "vmwgfx": ("vmwgfx",)}
VULKAN_DRIVERS = {"i915": ("intel", "intel_hasvk"), "xe": ("intel",), "amdgpu": ("radeon",),
                  "radeon": ("radeon",), "nouveau": ("nouveau",), "virtio_gpu": ("virtio",)}
FIRMWARE_FB = re.compile(r"EFI VGA|VESA VGA|simple", re.IGNORECASE)
GPU_MODULES = {"i915", "xe", "amdgpu", "radeon", "nouveau", "nvidia", "nvidia_drm",
               "nvidia-drm", "nvidia_modeset", "drm", "drm_kms_helper", "simpledrm", "efifb",
               "vesafb", "virtio_gpu", "bochs", "qxl", "vmwgfx", "ast", "mgag200"}
CMDLINE_PREFIXES = ("video=", "fbcon=", "modprobe.blacklist=", "module_blacklist=",
                    "initcall_blacklist=")
FIRMWARE_FAILURE = re.compile(r"Direct firmware load for (\S+) failed with error (-?\d+)")
PROBE_FAILURE = re.compile(r"probe of (\S+) failed with error (-?\d+)")
DRM_ERROR = re.compile(r"\*ERROR\*|Fatal error during GPU init|GPU init failed")
KMSG_PREFIX = re.compile(r"\d+,\d+,\d+,[^;]*")
SOFTWARE_RENDERER = re.compile(r"llvmpipe|softpipe|swrast|lavapipe|SwiftShader", re.IGNORECASE)
UEVENT_FIELDS = {"ACTION": "action", "DEVNAME": "device", "HOTPLUG": "hotplug",
                 "CONNECTOR": "connector", "PROPERTY": "property", "LEASE": "lease",
                 "SEQNUM": "seqnum"}
TOOL_DIRS = os.pathsep.join(("/usr/bin", "/usr/sbin", "/bin", "/sbin"))
NETLINK_KOBJECT_UEVENT = 15  # linux/netlink.h. Python's socket module does not export it.
PROBE_ENV = {"PATH": TOOL_DIRS, "LC_ALL": "C", "MESA_SHADER_CACHE_DISABLE": "true",
             "__GL_SHADER_DISK_CACHE": "0", "EGL_LOG_LEVEL": "fatal"}
EGL_EXTENSIONS, EGL_VENDOR, EGL_NONE = 0x3055, 0x3053, 0x3038
EGL_PLATFORM_DEVICE_EXT, EGL_DRM_DEVICE_FILE_EXT = 0x313F, 0x3233
EGL_DRM_RENDER_NODE_FILE_EXT, EGL_OPENGL_ES_API = 0x3377, 0x30A0
EGL_CONTEXT_MAJOR_VERSION = 0x3098
GL_STRINGS = (("vendor", 0x1F00), ("renderer", 0x1F01), ("version", 0x1F02))

# Every finding has a fixed severity and category. "unsupported" is hardware or setup outside
# the selected profile. "problem" is something the workflows need that is absent or failing.
# "missing-evidence" is something this report could not observe, which proves nothing either
# way. "note" is context.
CODES = {
    "drm-unavailable": ("error", "problem"),
    "no-display-controller": ("error", "problem"),
    "gpu-no-driver": ("error", "problem"),
    "gpu-probe-failed": ("error", "problem"),
    "gpu-no-kms": ("error", "problem"),
    "firmware-missing": ("error", "problem"),
    "firmware-load-failed": ("error", "problem"),
    "firmware-framebuffer-only": ("error", "problem"),
    "no-connected-display": ("error", "problem"),
    "software-renderer": ("error", "problem"),
    "gpu-driver-unsupported": ("error", "unsupported"),
    "kms-disabled": ("error", "unsupported"),
    "mesa-driver-missing": ("warning", "problem"),
    "edid-missing": ("warning", "problem"),
    "edid-invalid": ("warning", "problem"),
    "kernel-drm-errors": ("warning", "problem"),
    "service-failed": ("warning", "problem"),
    "no-pci-display-controller": ("warning", "unsupported"),
    "gpu-basic": ("warning", "unsupported"),
    "virtual-gpu": ("warning", "unsupported"),
    "virtual-machine": ("warning", "unsupported"),
    "not-uefi": ("warning", "unsupported"),
    "firmware-unknown": ("warning", "missing-evidence"),
    "renderer-unavailable": ("warning", "missing-evidence"),
    "hotplug-monitor-unavailable": ("warning", "missing-evidence"),
    "kernel-log-unavailable": ("info", "missing-evidence"),
    "hotplug-not-observed": ("info", "missing-evidence"),
    "render-only": ("info", "note"),
    "connector-disabled": ("info", "note"),
}
CATEGORIES = ("unsupported", "problem", "missing-evidence", "note")


def read(path, limit=READ_LIMIT):
    """Return the bytes of a regular file of at most limit bytes, otherwise None."""
    try:
        # O_NONBLOCK keeps a FIFO planted in a fixture from blocking the open.
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        chunks, size = [], 0
        while size <= limit:
            chunk = os.read(fd, limit + 1 - size)
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
        return b"".join(chunks) if size <= limit else None
    except OSError:
        return None
    finally:
        os.close(fd)


def text(path):
    data = read(path)
    value = data.decode("utf-8", "replace").strip() if data is not None else ""
    return value or None


def link(path):
    try:
        return os.path.basename(os.readlink(path)) or None
    except OSError:
        return None


def natural(name):
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", name)]


def listdir(path):
    try:
        return sorted(os.listdir(path), key=natural)
    except OSError:
        return []


def hexid(value, digits):
    """Normalize a sysfs value such as 0x8086 to fixed-width lowercase hex."""
    try:
        number = int(value, 16)
    except (TypeError, ValueError):
        return None
    return f"{number:0{digits}x}" if 0 <= number < 16 ** digits else None


def lines(path):
    """Yield the lines of a bounded regular text file, or nothing if it is absent or too large."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return
    with open(fd, encoding="utf-8", errors="replace") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > TABLE_LIMIT:
            return
        try:
            yield from stream
        except OSError:
            return


def clean(value, limit=240):
    """Escape control characters so device text cannot rewrite the terminal."""
    value = re.sub(r"[\x00-\x1f\x7f-\x9f]", lambda m: f"\\x{ord(m[0]):02x}", str(value))
    return value if len(value) <= limit else value[:limit] + "…"


def display_device(device):
    return bool(device["class"]) and device["class"].startswith("03")


def support(driver):
    return DRIVER_SUPPORT.get(driver, "unsupported") if driver else "none"


# PCI


def pci_devices(root):
    base = root / "sys/bus/pci/devices"
    devices = []
    for address in listdir(base):
        if not PCI_ADDRESS.fullmatch(address):
            continue
        path = base / address
        devices.append({
            "address": address,
            "class": hexid(text(path / "class"), 6),
            "vendor": hexid(text(path / "vendor"), 4),
            "device": hexid(text(path / "device"), 4),
            "subsystem_vendor": hexid(text(path / "subsystem_vendor"), 4),
            "subsystem_device": hexid(text(path / "subsystem_device"), 4),
            "revision": hexid(text(path / "revision"), 2),
            "driver": link(path / "driver"),
            "module": link(path / "driver/module"),
        })
    return devices


def pci_names(root, wanted):
    """Look up vendor and device names in hwdata's pci.ids when it is installed."""
    vendors = {vendor for vendor, _ in wanted}
    names, vendor = {}, None
    for line in lines(root / "usr/share/hwdata/pci.ids"):
        if line.startswith("C "):  # Device classes follow the vendor list.
            break
        if not line.strip() or line.startswith("#"):
            continue
        if not line.startswith("\t"):
            vendor = line[:4].lower()
            if vendor in vendors:
                names[vendor, None] = line[4:].strip()
        elif not line.startswith("\t\t") and vendor in vendors:
            key = (vendor, line[1:5].lower())
            if key in wanted:
                names[key] = line[5:].strip()
    return names


def alias_modules(root, release, modalias):
    """Return modules whose aliases match a device that has no bound driver."""
    if not release or not modalias:
        return []
    found, seen = [], set()
    for folder in ("lib/modules", "usr/lib/modules"):
        table = root / folder / release / "modules.alias"
        if os.path.realpath(table) in seen:  # Arch links /lib to /usr/lib.
            continue
        seen.add(os.path.realpath(table))
        for line in lines(table):
            parts = line.split()
            if len(parts) == 3 and parts[0] == "alias" and parts[1].startswith("pci:") \
                    and fnmatch.fnmatchcase(modalias, parts[1]) and parts[2] not in found:
                found.append(parts[2])
        if found:
            break
    return found


# DRM, KMS and displays


def pci_parent(real):
    for part in reversed(Path(real).parts):
        if PCI_ADDRESS.fullmatch(part):
            return part
        if re.fullmatch(r"usb[0-9]+", part):
            # The controller above this bus owns the USB port, not the DRM card.
            break
    return None


def device_path(path):
    target = path / "device"
    return os.path.realpath(target) if os.path.lexists(target) else None


def edid(data):
    """Describe an EDID without its serial number. Returns None for an empty attribute."""
    if not data:
        return None
    result = {"bytes": len(data), "valid": False}
    if len(data) < 128 or len(data) % 128 or data[:8] != EDID_HEADER:
        result["error"] = "missing header or incomplete 128-byte block"
        return result
    base = data[:128]
    code = int.from_bytes(base[8:10], "big")
    letters = ((code >> shift) & 31 for shift in (10, 5, 0))
    result.update({
        "manufacturer": "".join(chr(64 + n) if 1 <= n <= 26 else "?" for n in letters),
        "product": f"{int.from_bytes(base[10:12], 'little'):04x}",
        "year": 1990 + base[17],
        "version": f"{base[18]}.{base[19]}",
        "size_cm": [base[21], base[22]],
        "name": None,
        "preferred": None,
        "extensions": [data[i] for i in range(128, len(data), 128)],
    })
    redacted = bytearray(base)
    redacted[12:16] = bytes(4)
    for offset in DESCRIPTORS:
        block = base[offset:offset + 18]
        if block[0:2] == b"\0\0":
            payload = block[5:18].split(b"\n")[0].decode("ascii", "replace").strip()
            if block[3] == 0xFC:
                result["name"] = clean(payload, 13)
            elif block[3] == 0xFF:  # Serial number text
                redacted[offset + 5:offset + 18] = bytes(13)
        elif result["preferred"] is None:
            result["preferred"] = timing(block)
    redacted[127] = 0  # The checksum depends on the serial number.
    result["redacted_sha256"] = hashlib.sha256(redacted).hexdigest()
    if sum(base) % 256:
        result["error"] = "base block checksum mismatch"
    elif any(sum(data[i:i + 128]) % 256 for i in range(128, len(data), 128)):
        result["error"] = "extension block checksum mismatch"
    else:
        result["valid"] = True
    return result


def timing(block):
    clock = int.from_bytes(block[0:2], "little") * 10_000
    width = block[2] | (block[4] & 0xF0) << 4
    height = block[5] | (block[7] & 0xF0) << 4
    total = (width + (block[3] | (block[4] & 0x0F) << 8)) * \
        (height + (block[6] | (block[7] & 0x0F) << 8))
    if not clock or not total:
        return None
    return f"{width}x{height}@{clock / total:.2f}"


def connector(path, card, name):
    modes = (text(path / "modes") or "").splitlines()
    unique = list(dict.fromkeys(mode.strip() for mode in modes if mode.strip()))
    identifier = text(path / "connector_id")
    return {
        "card": card, "name": name, "type": name.rsplit("-", 1)[0],
        "id": int(identifier) if identifier and identifier.isdigit() else None,
        "status": text(path / "status"), "enabled": text(path / "enabled"),
        "dpms": text(path / "dpms"), "mode_count": len(modes),
        "modes": [clean(mode, 40) for mode in unique[:SHOWN_MODES]],
        "edid": edid(read(path / "edid")),
    }


def drm(root):
    base = root / "sys/class/drm"
    if not base.is_dir():
        return None
    cards, connectors, renders = [], [], []
    for name in listdir(base):
        path = base / name
        if CARD.fullmatch(name):
            real = device_path(path)
            driver = link(path / "device/driver")
            cards.append({
                "name": name, "device": os.path.basename(real) if real else None,
                "pci": pci_parent(real) if real else None, "driver": driver,
                "module": link(path / "device/driver/module"), "support": support(driver),
                "connectors": [], "render_nodes": [], "_real": real,
            })
        elif match := CONNECTOR.fullmatch(name):
            connectors.append(connector(path, match[1], match[2]))
        elif RENDER.fullmatch(name):
            renders.append((name, device_path(path)))
    for card in cards:
        card["connectors"] = [c["name"] for c in connectors if c["card"] == card["name"]]
        card["render_nodes"] = [n for n, real in renders if real and real == card["_real"]]
    for card in cards:
        del card["_real"]
    framebuffers = []
    for line in (text(root / "proc/fb") or "").splitlines():
        index, _, name = line.partition(" ")
        if index.isdigit():
            framebuffers.append({"index": int(index), "name": clean(name.strip(), 40)})
    return {"cards": cards, "connectors": connectors,
            "render_nodes": [name for name, _ in renders], "framebuffers": framebuffers}


# The running system's own tools


def ask(name, *arguments):
    """Return the lines that one of the running system's tools prints. None means unknown."""
    tool = shutil.which(name, path=TOOL_DIRS)
    if not tool:
        return None
    try:
        result = subprocess.run([tool, *arguments], capture_output=True, text=True, timeout=20,
                                check=False, env={"LC_ALL": "C", "PATH": TOOL_DIRS})
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode:
        return None
    return list(dict.fromkeys(line.strip() for line in result.stdout.splitlines() if line.strip()))


def failed_services():
    """Ask systemd which services, mounts and other units failed. A quiet start hides them."""
    found = ask("systemctl", "list-units", "--failed", "--plain", "--no-legend", "--no-pager")
    return None if found is None else [clean(line.split()[0], 120) for line in found[:MESSAGE_LIMIT]]


# Firmware


def declared_firmware(module, release):
    """Ask kmod which firmware files a module may request. Host mode only."""
    if not module or not MODULE.fullmatch(module):
        return None
    return ask("modinfo", "-F", "firmware", *(["-k", release] if release else []), module)


def firmware_dirs(root, release):
    # The kernel's search order, after an optional firmware_class.path override.
    names = []
    custom = text(root / "sys/module/firmware_class/parameters/path")
    if custom and custom.startswith("/"):
        names.append(custom)
    if release:
        names += [f"/lib/firmware/updates/{release}", "/lib/firmware/updates",
                  f"/lib/firmware/{release}", "/lib/firmware"]
    else:
        names += ["/lib/firmware/updates", "/lib/firmware"]
    return [root / name.lstrip("/") for name in names]


def firmware(root, module, release, declared):
    record = {"module": module, "declared": None, "present": None, "by_directory": {}}
    names = declared(module) if module else None
    if names is None:
        return record
    folders = firmware_dirs(root, release)
    groups, present = {}, 0
    for name in names:
        safe = not name.startswith("/") and ".." not in Path(name).parts
        found = safe and any(os.path.isfile(folder / (name + suffix))
                             for folder in folders for suffix in COMPRESSED)
        group = groups.setdefault(name.split("/", 1)[0] if "/" in name else ".", [0, 0])
        group[0] += 1
        group[1] += found
        present += found
    record.update(declared=len(names), present=present, by_directory={
        key: {"declared": total, "present": hits} for key, (total, hits) in sorted(groups.items())})
    return record


def reported_versions(path):
    """Firmware versions some drivers publish in sysfs, for example amdgpu's fw_version."""
    versions = {}
    for name in listdir(path / "fw_version")[:64]:
        value = text(path / "fw_version" / name)
        if value:
            versions[name] = clean(value, 80)
    vbios = text(path / "vbios_version")
    if vbios:
        versions["vbios_version"] = clean(vbios, 80)
    return versions


# Kernel, system and userspace


def cmdline_tokens(cmdline):
    """Keep only boot options that affect graphics. Disk UUIDs and other options are dropped."""
    kept = []
    for token in cmdline.split():
        module, dot, _ = token.partition(".")
        if token == "nomodeset" or token.startswith(CMDLINE_PREFIXES) or \
                (dot and "=" in token and module in GPU_MODULES):
            kept.append(clean(token, 120))
    return kept


def kernel_log(root, gpu_addresses=()):
    """Extract firmware, probe and DRM failures from /dev/kmsg when the kernel allows it."""
    try:
        fd = os.open(root / "dev/kmsg", os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    except PermissionError:
        return {"status": "unavailable", "reason": "permission denied (kernel.dmesg_restrict)"}
    except OSError as error:
        return {"status": "unavailable", "reason": error.strerror or type(error).__name__}
    records, size, overwritten = [], 0, 0
    try:
        while size < TABLE_LIMIT and overwritten < 100:
            try:
                chunk = os.read(fd, 65536)
            except BlockingIOError:  # End of the ring buffer
                break
            except BrokenPipeError:  # Records were overwritten while reading
                overwritten += 1
                continue
            except OSError as error:
                return {"status": "unavailable", "reason": error.strerror or type(error).__name__}
            if not chunk:
                break
            size += len(chunk)
            records.extend(chunk.decode("utf-8", "replace").splitlines())
    finally:
        os.close(fd)
    messages = []
    for line in records:
        if not line or line.startswith(" "):  # Continuation lines hold device properties.
            continue
        head, sep, body = line.partition(";")
        messages.append(body if sep and KMSG_PREFIX.fullmatch(head) else line)
    firmware_failures, probe_failures, drm_errors = {}, {}, []
    other_devices = set()
    for message in messages:
        if match := FIRMWARE_FAILURE.search(message):
            # Only exclude requests explicitly attributed to a different PCI
            # function. A GPU or unattributed request for the same file wins.
            prefix = message[:match.start()].rstrip().removesuffix(":")
            address = prefix.split()[-1] if prefix else ""
            if gpu_addresses and PCI_ADDRESS.fullmatch(address) and address not in gpu_addresses:
                if match[1] not in firmware_failures:
                    other_devices.add(match[1])
            else:
                if match[1] in other_devices:
                    firmware_failures[match[1]] = int(match[2])
                    other_devices.remove(match[1])
            firmware_failures.setdefault(match[1], int(match[2]))
        if match := PROBE_FAILURE.search(message):
            probe_failures.setdefault(match[1], int(match[2]))
        if DRM_ERROR.search(message) and len(drm_errors) < MESSAGE_LIMIT:
            drm_errors.append(clean(message))
    failures = sorted(firmware_failures, key=other_devices.__contains__)[:MESSAGE_LIMIT]
    return {
        "status": "read", "records": len(messages),
        "firmware_failures": [
            {"file": clean(name, 120), "error": firmware_failures[name],
             **({"other_device": True} if name in other_devices else {})}
            for name in failures],
        "probe_failures": [{"device": clean(name, 64), "error": code}
                           for name, code in list(probe_failures.items())[:MESSAGE_LIMIT]],
        "drm_errors": drm_errors,
    }


def system(root, failed):
    dmi = {key: clean(value, 80) for key in DMI_FIELDS
           if (value := text(root / "sys/class/dmi/id" / key))}
    cpuinfo = (read(root / "proc/cpuinfo", 4 * 2**20) or b"").decode("utf-8", "replace")
    fields = {}
    for line in cpuinfo.splitlines():
        key, sep, value = line.partition(":")
        if sep:
            fields.setdefault(key.strip(), value.strip())
    hypervisor = "hypervisor" in fields.get("flags", "").split() or \
        bool(text(root / "sys/hypervisor/type"))
    return {"dmi": dmi, "cpu_model": clean(fields["model name"], 120)
            if "model name" in fields else None, "virtual_machine": hypervisor,
            "failed_services": failed}


def userspace(root):
    def names(folder, prefix, suffix):
        found = []
        for name in listdir(root / folder):
            stem = name.split(".so")[0] + ".so" if ".so" in name else name
            if stem.startswith(prefix) and stem.endswith(suffix) and \
                    len(stem) > len(prefix + suffix):
                found.append(clean(stem[len(prefix):len(stem) - len(suffix)], 60))
        return sorted(set(found))[:200]

    return {
        "dri": names("usr/lib/dri", "", "_dri.so"),
        "va_api": names("usr/lib/dri", "", "_drv_video.so"),
        "vdpau": names("usr/lib/vdpau", "libvdpau_", ".so"),
        "gbm": names("usr/lib/gbm", "", "_gbm.so"),
        "vulkan_icds": sorted({clean(name[:-5], 60) for folder in
                               ("usr/share/vulkan/icd.d", "etc/vulkan/icd.d")
                               for name in listdir(root / folder) if name.endswith(".json")}),
    }


def gpu(root, device, cards, names, release, declared, user):
    path = root / "sys/bus/pci/devices" / device["address"]
    own = [card for card in cards if card["pci"] == device["address"]]
    driver = next((card["driver"] for card in own if card["driver"]), None) or device["driver"]
    module = next((card["module"] for card in own if card["driver"] == driver), None) \
        or (device["module"] if device["driver"] == driver else None) or driver
    candidates = [] if device["driver"] else alias_modules(root, release, text(path / "modalias"))
    boot_vga = text(path / "boot_vga")
    modeset = text(root / "sys/module" / module / "parameters/modeset") \
        if module and MODULE.fullmatch(module) else None
    outputs = [name for card in own for name in card["connectors"]]
    return {
        "address": device["address"],
        "pci_id": f"{device['vendor']}:{device['device']}"
        if device["vendor"] and device["device"] else None,
        "subsystem_id": f"{device['subsystem_vendor']}:{device['subsystem_device']}"
        if device["subsystem_vendor"] and device["subsystem_device"] else None,
        "revision": device["revision"], "class": device["class"],
        "class_name": DISPLAY_CLASSES.get((device["class"] or "")[2:4], "Display device"),
        "vendor_name": names.get((device["vendor"], None)),
        "device_name": names.get((device["vendor"], device["device"])),
        "boot_vga": {"1": True, "0": False}.get(boot_vga),
        "runtime_status": text(path / "power/runtime_status"),
        "driver": driver, "pci_driver": device["driver"], "module": module,
        "candidate_modules": candidates, "support": support(driver),
        "mesa": {"dri": [name for name in MESA_DRIVERS.get(driver, ()) if name in user["dri"]],
                 "vulkan": [name for name in VULKAN_DRIVERS.get(driver, ())
                            if any(icd.split("_icd")[0] == name for icd in user["vulkan_icds"])]},
        "kms": {"cards": [card["name"] for card in own],
                "render_nodes": [n for card in own for n in card["render_nodes"]],
                "connectors": outputs, "modeset": modeset},
        "firmware": [firmware(root, name, release, declared)
                     for name in ([module] if module else candidates)],
        "reported_versions": reported_versions(path),
    }


# Renderer


def egl_devices():
    """Create a configless OpenGL ES context on every EGL device and read its strings.

    This runs in a child process so a driver crash or hang cannot take the report with it.
    """
    pointer, number = ctypes.c_void_p, ctypes.c_int
    unsigned, string = ctypes.c_uint, ctypes.c_char_p

    def bind(library, name, restype, *argtypes):
        function = getattr(library, name)
        function.restype, function.argtypes = restype, list(argtypes)
        return function

    def words(value):
        return set((value or b"").decode("utf-8", "replace").split())

    def decoded(value):
        return value.decode("utf-8", "replace") if value else None

    egl = ctypes.CDLL("libEGL.so.1")
    address = bind(egl, "eglGetProcAddress", pointer, string)

    def extension(name, restype, *argtypes):
        found = address(name.encode())
        if not found:
            raise OSError(name + " is unavailable")
        return ctypes.CFUNCTYPE(restype, *argtypes)(found)

    query = bind(egl, "eglQueryString", string, pointer, number)
    initialize = bind(egl, "eglInitialize", unsigned, pointer, ctypes.POINTER(number),
                      ctypes.POINTER(number))
    terminate = bind(egl, "eglTerminate", unsigned, pointer)
    bind_api = bind(egl, "eglBindAPI", unsigned, unsigned)
    create = bind(egl, "eglCreateContext", pointer, pointer, pointer, pointer,
                  ctypes.POINTER(number))
    make_current = bind(egl, "eglMakeCurrent", unsigned, pointer, pointer, pointer, pointer)
    destroy = bind(egl, "eglDestroyContext", unsigned, pointer, pointer)
    error = bind(egl, "eglGetError", number)
    client = words(query(None, EGL_EXTENSIONS))
    if not ({"EGL_EXT_device_base", "EGL_EXT_device_enumeration"} & client and
            "EGL_EXT_platform_device" in client):
        raise OSError("EGL device enumeration is unavailable")
    query_devices = extension("eglQueryDevicesEXT", unsigned, number, ctypes.POINTER(pointer),
                              ctypes.POINTER(number))
    device_string = extension("eglQueryDeviceStringEXT", string, pointer, number)
    platform_display = extension("eglGetPlatformDisplayEXT", pointer, number, pointer,
                                 ctypes.POINTER(number))
    count = number()
    if not query_devices(0, None, ctypes.byref(count)):
        raise OSError(f"eglQueryDevicesEXT failed with 0x{error():x}")
    devices = (pointer * max(count.value, 1))()
    query_devices(count.value, devices, ctypes.byref(count))
    get_string = bind(ctypes.CDLL("libGLESv2.so.2"), "glGetString", string, unsigned)
    found = []
    for device in devices[:count.value]:
        names = words(device_string(device, EGL_EXTENSIONS))
        entry = {"software": "EGL_MESA_device_software" in names}
        if "EGL_EXT_device_drm_render_node" in names:
            entry["render_node"] = decoded(device_string(device, EGL_DRM_RENDER_NODE_FILE_EXT))
        if "EGL_EXT_device_drm" in names:
            entry["drm_device"] = decoded(device_string(device, EGL_DRM_DEVICE_FILE_EXT))
        display = platform_display(EGL_PLATFORM_DEVICE_EXT, device, None)
        major, minor = number(), number()
        if not display or not initialize(display, ctypes.byref(major), ctypes.byref(minor)):
            entry["error"] = f"eglInitialize failed with 0x{error():x}"
            found.append(entry)
            continue
        try:
            entry["egl"] = f"{major.value}.{minor.value}"
            entry["egl_vendor"] = decoded(query(display, EGL_VENDOR))
            names = words(query(display, EGL_EXTENSIONS))
            context = None
            if not ({"EGL_KHR_no_config_context", "EGL_MESA_configless_context"} & names and
                    "EGL_KHR_surfaceless_context" in names):
                entry["error"] = "configless surfaceless contexts are unavailable"
            elif not bind_api(EGL_OPENGL_ES_API):
                entry["error"] = f"eglBindAPI failed with 0x{error():x}"
            elif not (context := create(display, None, None,
                                        (number * 3)(EGL_CONTEXT_MAJOR_VERSION, 2, EGL_NONE))):
                entry["error"] = f"eglCreateContext failed with 0x{error():x}"
            elif not make_current(display, None, None, context):
                entry["error"] = f"eglMakeCurrent failed with 0x{error():x}"
            else:
                entry.update({key: decoded(get_string(name)) for key, name in GL_STRINGS})
                make_current(display, None, None, None)
            if context:
                destroy(display, context)
        finally:
            terminate(display)
        found.append(entry)
    return found


def renderer(timeout=30):
    """Run egl_devices in a child process and keep only bounded, expected fields."""
    command = [sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--egl-probe"]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout,
                                env=PROBE_ENV, check=False)
    except subprocess.TimeoutExpired:
        return {"status": "unavailable", "reason": f"probe timed out after {timeout} s"}
    except OSError as error:
        return {"status": "unavailable", "reason": error.strerror or type(error).__name__}
    output = result.stdout.strip().splitlines()
    try:
        data = json.loads(output[-1]) if output else None
    except ValueError:
        data = None
    if isinstance(data, dict) and isinstance(data.get("error"), str):
        return {"status": "unavailable", "reason": clean(data["error"], 160)}
    if not isinstance(data, dict) or not isinstance(data.get("devices"), list):
        return {"status": "unavailable", "reason": f"probe exited with status {result.returncode}"}
    devices = []
    for entry in data["devices"][:32]:
        if not isinstance(entry, dict):
            continue
        device = {"software": entry.get("software") is True}
        for key in ("render_node", "drm_device"):
            if isinstance(entry.get(key), str):
                device[key] = clean(os.path.basename(entry[key]), 40)
        for key in ("egl", "egl_vendor", "vendor", "renderer", "version", "error"):
            if isinstance(entry.get(key), str):
                device[key] = clean(entry[key], 160)
        devices.append(device)
    return {"status": "read", "devices": devices}


def hardware_renderers(entries):
    return [entry for entry in entries or [] if entry.get("renderer") and not entry["software"]
            and not SOFTWARE_RENDERER.search(entry["renderer"])]


# Hotplug


def uevent(data):
    """Parse a kernel uevent from the DRM subsystem. Any other message returns None."""
    parts = data.split(b"\0")
    if b"@" not in parts[0]:  # udev rebroadcasts start with "libudev" instead.
        return None
    env = {}
    for part in parts[1:]:
        key, sep, value = part.partition(b"=")
        if sep:
            env[key.decode("ascii", "replace")] = value.decode("utf-8", "replace")
    if env.get("SUBSYSTEM") != "drm":
        return None
    event = {}
    for key, name in UEVENT_FIELDS.items():
        value = env.get(key)
        if value is None:
            continue
        if key == "HOTPLUG":
            event[name] = value == "1"
        elif key in ("CONNECTOR", "PROPERTY", "LEASE", "SEQNUM"):
            if value.isdigit():
                event[name] = int(value)
        else:
            event[name] = clean(value.rsplit("/", 1)[-1], 64)
    return event


class UeventMonitor:
    """Kernel uevents from netlink multicast group 1. Receiving needs no privileges."""

    def __init__(self):
        self.sock = socket.socket(socket.AF_NETLINK, socket.SOCK_DGRAM | socket.SOCK_CLOEXEC,
                                  NETLINK_KOBJECT_UEVENT)
        try:
            self.sock.bind((0, 1))
            self.sock.setblocking(False)
        except OSError:
            self.sock.close()
            raise

    def receive(self, timeout):
        ready, _, _ = select.select([self.sock], [], [], timeout)
        messages = []
        while ready and len(messages) < 256:
            try:
                data, address = self.sock.recvfrom(65536)
            except BlockingIOError:
                break
            except OSError:  # ENOBUFS: the kernel dropped messages for this socket.
                break
            if address[0] == 0:  # Only the kernel sends with port ID 0.
                messages.append(data)
        return messages

    def close(self):
        self.sock.close()


def open_monitor():
    if not hasattr(socket, "AF_NETLINK"):
        return None, "netlink is not available"
    try:
        return UeventMonitor(), None
    except OSError as error:
        return None, error.strerror or type(error).__name__


def connector_states(root):
    base = root / "sys/class/drm"
    states = {}
    for name in listdir(base):
        if CONNECTOR.fullmatch(name):
            path = base / name
            info = edid(read(path / "edid"))
            states[name] = {
                "status": text(path / "status"), "enabled": text(path / "enabled"),
                "dpms": text(path / "dpms"),
                "modes": len((text(path / "modes") or "").splitlines()),
                "edid": info.get("redacted_sha256") if info else None,
            }
    return states


def connector_ids(root):
    base = root / "sys/class/drm"
    ids = {}
    for name in listdir(base):
        value = text(base / name / "connector_id") if CONNECTOR.fullmatch(name) else None
        if value and value.isdigit():
            ids[int(value)] = name
    return ids


def transitions(before, after, stamp):
    changes = []
    for name in sorted(set(before) | set(after), key=natural):
        old, new = before.get(name), after.get(name)
        if old is None or new is None:
            changes.append({"t_s": stamp, "connector": name, "field": "present",
                            "from": old is not None, "to": new is not None})
            continue
        changes += [{"t_s": stamp, "connector": name, "field": key, "from": old[key],
                     "to": new[key]} for key in old if old[key] != new[key]]
    return changes


def watch(root, seconds, interval, monitor, reason=None, clock=time.monotonic, wait=time.sleep):
    """Poll connector state and collect DRM uevents for a fixed window."""
    start = clock()
    before = connector_states(root)
    record = {"watched_s": seconds, "interval_s": interval,
              "uevents": "listening" if monitor else f"unavailable: {reason or 'not opened'}",
              "initial": {name: state["status"] for name, state in before.items()},
              "events": [], "transitions": [], "dropped": 0}
    while (elapsed := clock() - start) < seconds:
        timeout = min(interval, seconds - elapsed)
        if monitor:
            messages = monitor.receive(timeout)
        else:
            wait(timeout)
            messages = []
        stamp = round(clock() - start, 3)
        ids = connector_ids(root) if messages else {}
        for data in messages:
            event = uevent(data)
            if event is None:
                continue
            if event.get("connector") in ids:
                event["connector_name"] = ids[event["connector"]]
            event["t_s"] = stamp
            if len(record["events"]) < EVENT_LIMIT:
                record["events"].append(event)
            else:
                record["dropped"] += 1
        after = connector_states(root)
        for change in transitions(before, after, stamp):
            if len(record["transitions"]) < EVENT_LIMIT:
                record["transitions"].append(change)
            else:
                record["dropped"] += 1
        before = after
    record["final"] = {name: state["status"] for name, state in before.items()}
    return record


# Findings


def analyse(report):
    findings = []

    def add(code, subject, message):
        severity, category = CODES[code]
        findings.append({"severity": severity, "category": category, "code": code,
                         "subject": subject, "message": message})

    kernel, drm_info, gpus = report["kernel"], report["drm"], report["gpus"]
    cards = drm_info["cards"] if drm_info else []
    if drm_info is None:
        add("drm-unavailable", "kernel", "No /sys/class/drm. The kernel exposes no "
            "DRM devices.")
    if "nomodeset" in kernel["cmdline"]:
        add("kms-disabled", "kernel", "The nomodeset boot option disables native "
            "KMS drivers.")
    if not kernel["efi"]:
        add("not-uefi", "kernel", "Not booted through UEFI. The live image targets "
            "x86-64 UEFI.")
    if report["system"]["virtual_machine"]:
        add("virtual-machine", "system", "A hypervisor is present. This is "
            "functional evidence, not physical hardware qualification.")
    for name in report["system"]["failed_services"] or []:
        add("service-failed", name, "This part of the system failed. The start went on "
            "without it.")
    if not gpus and not any(card["pci"] is None and card["support"] != "firmware"
                            for card in cards):
        add("no-display-controller", "pci", "No PCI display controller (class 03) "
            "was found.")
    elif not gpus:
        add("no-pci-display-controller", "pci", "DRM devices exist without a PCI "
            "display controller.")
    for item in gpus:
        subject, driver, module = item["address"], item["driver"], item["module"]
        if driver is None:
            hint = f" Candidate modules: {', '.join(item['candidate_modules'])}." \
                if item["candidate_modules"] else ""
            add("gpu-no-driver", subject, "No kernel driver is bound." + hint)
        elif item["support"] == "unsupported":
            add("gpu-driver-unsupported", subject, f"Driver {driver} is not shipped "
                "or reviewed for the selected profile.")
        elif item["support"] == "virtual":
            add("virtual-gpu", subject, f"Driver {driver} drives virtual hardware.")
        elif item["support"] == "basic":
            add("gpu-basic", subject, f"Driver {driver} provides display output "
                "without Mesa 3D acceleration.")
        if item["support"] in DISPLAY_SUPPORT and not item["kms"]["cards"]:
            add("gpu-no-kms", subject, f"Driver {driver} created no DRM device.")
        if item["kms"]["modeset"] in MODESET_OFF:
            add("kms-disabled", subject, f"{module}.modeset is "
                f"{item['kms']['modeset']}.")
        if item["support"] == "native" and not item["mesa"]["dri"]:
            add("mesa-driver-missing", subject, f"No Mesa OpenGL driver for {driver}. "
                "Rendering falls back to software.")
        if item["kms"]["cards"] and not item["kms"]["connectors"]:
            add("render-only", subject, "No display connectors. Rendering or offload "
                "only.")
        for entry in item["firmware"]:
            if entry["declared"] is None:
                add("firmware-unknown", subject, f"Declared firmware for "
                    f"{entry['module']} is unknown. modinfo is missing or failed.")
            elif entry["declared"] and not entry["present"]:
                add("firmware-missing", subject, f"{entry['module']} declares "
                    f"{entry['declared']} firmware files and none is installed.")
    displays = {card["name"] for card in cards if card["support"] in DISPLAY_SUPPORT}
    if not displays and (any(card["support"] == "firmware" for card in cards) or
                                  any(FIRMWARE_FB.search(fb["name"])
                                      for fb in (drm_info or {}).get("framebuffers", []))):
        add("firmware-framebuffer-only", "drm", "Only a firmware framebuffer drives "
            "the display. No native KMS driver took over.")
    connected = [c for c in (drm_info or {}).get("connectors", []) if c["status"] == "connected"]
    usable = [c for c in connected if c["card"] in displays]
    if drm_info is not None and not usable:
        detail = " Connected displays are attached only to unsupported or firmware devices." \
            if connected else ""
        add("no-connected-display", "drm", "No supported connector reports a "
            "connected display." + detail)
    for item in usable:
        subject = f"{item['card']}-{item['name']}"
        if item["edid"] is None:
            add("edid-missing", subject, "Connected without EDID.")
        elif not item["edid"]["valid"]:
            add("edid-invalid", subject, f"EDID {item['edid']['error']}.")
        if item["enabled"] == "disabled":
            add("connector-disabled", subject, "Connected but not enabled by a KMS "
                "client.")
    log = report["kernel_log"]
    if log["status"] != "read":
        add("kernel-log-unavailable", "kernel", f"Kernel log not read: {log['reason']}. "
            "Firmware and probe failures may be missing from this report.")
    else:
        for entry in log["firmware_failures"]:
            if entry.get("other_device"):
                continue
            add("firmware-load-failed", entry["file"], f"Firmware load failed with "
                f"error {entry['error']}.")
        addresses = {item["address"] for item in gpus}
        for entry in log["probe_failures"]:
            if entry["device"] in addresses:
                add("gpu-probe-failed", entry["device"], f"Driver probe failed with "
                    f"error {entry['error']}.")
        if log["drm_errors"]:
            add("kernel-drm-errors", "kernel", f"{len(log['drm_errors'])} DRM error "
                "messages in the kernel log.")
    hotplug = report["hotplug"]
    if hotplug["watched_s"]:
        if hotplug["uevents"] != "listening":
            add("hotplug-monitor-unavailable", "hotplug", f"DRM uevents "
                f"{hotplug['uevents']}. Only polled connector state was recorded.")
        if not hotplug["events"] and not hotplug["transitions"]:
            add("hotplug-not-observed", "hotplug", f"No hotplug was observed in "
                f"{hotplug['watched_s']:g} seconds.")
    probe = report["renderer"]
    if probe["status"] == "unavailable":
        add("renderer-unavailable", "renderer", f"Renderer not read: {probe['reason']}.")
    for item in gpus if probe["status"] == "read" else []:
        nodes = item["kms"]["render_nodes"]
        if item["support"] == "native" and nodes and not hardware_renderers(item["renderer"]):
            reasons = "; ".join(entry.get("error") or entry.get("renderer") or "no strings"
                                for entry in item["renderer"]) or "no EGL device"
            add("software-renderer", item["address"], f"No hardware OpenGL ES context on "
                f"{', '.join(nodes)}: {reasons}.")
    return sorted(findings, key=lambda f: SEVERITIES.index(f["severity"]))


# Report


def host_root(root):
    return os.path.realpath(root) == "/"


def collect(root=Path("/"), declared=None, watch_s=0, interval_s=0.5, monitor=None,
            monitor_reason=None, strict=False, clock=time.monotonic, wait=time.sleep,
            probe=None, failed=None):
    """Build a report from root.

    Below any root other than /, the tree is untrusted fixture data. Only this module's own
    bounded readers parse it. modinfo, systemctl, the netlink monitor and the EGL probe
    describe the running machine, so they never run for a fixture. Tests supply fixture-only
    sources through declared, failed, monitor and probe instead.
    """
    root = Path(root)
    host = host_root(root)
    if not host and (probe is renderer or isinstance(monitor, UeventMonitor)):
        raise ValueError("host probes cannot describe a fixture root")
    release = text(root / "proc/sys/kernel/osrelease")
    if declared is None:
        def declared(module):
            return declared_firmware(module, release) if host else None
    if failed is None and host:
        failed = failed_services()
    hotplug = {"watched_s": 0}
    if watch_s:  # Watch first so the report describes the state after any hotplug.
        hotplug = watch(root, watch_s, interval_s, monitor, monitor_reason, clock, wait)
    devices = pci_devices(root)
    displays = [device for device in devices if display_device(device)]
    names = pci_names(root, {(device["vendor"], device["device"]) for device in displays})
    drm_info = drm(root)
    cards = drm_info["cards"] if drm_info else []
    user = userspace(root)
    gpus = [gpu(root, device, cards, names, release, declared, user) for device in displays]
    rendering = probe() if probe else {"status": "not requested"}
    for item in gpus:
        item["renderer"] = [entry for entry in rendering.get("devices", [])
                            if entry.get("render_node") in item["kms"]["render_nodes"]] \
            if rendering["status"] == "read" else None
    report = {
        "schema": SCHEMA, "status": None, "strict": strict,
        "source": "host" if host else "fixture",
        "collected_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tool": {"path": "tools/hardware.py",
                 "sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()},
        "kernel": {"release": release, "efi": (root / "sys/firmware/efi").is_dir(),
                   "efi_platform_size": text(root / "sys/firmware/efi/fw_platform_size"),
                   "cmdline": cmdline_tokens(text(root / "proc/cmdline") or "")},
        "system": system(root, failed),
        "pci": devices,
        "gpus": gpus,
        "drm": drm_info,
        "userspace": user,
        "renderer": rendering,
        "kernel_log": kernel_log(root, {gpu["address"] for gpu in gpus}),
        "hotplug": hotplug,
    }
    report["findings"] = analyse(report)
    failing = {"error", "warning"} if strict else {"error"}
    report["status"] = "failed" if any(f["severity"] in failing for f in report["findings"]) \
        else "passed"
    return report


def plural(number, word):
    return f"{number} {word}" + ("" if number == 1 else "s")


def summary(report):
    findings = report["findings"]
    count = {severity: sum(f["severity"] == severity for f in findings) for severity in SEVERITIES}
    kernel, dmi = report["kernel"], report["system"]["dmi"]
    kinds = ", ".join(f"{n} {kind}" for kind in CATEGORIES[:3]
                      if (n := sum(f["category"] == kind for f in findings)))
    out = [f"H01 hardware report · {report['status'].upper()} · {plural(count['error'], 'error')}, "
           f"{plural(count['warning'], 'warning')}{' (strict)' if report['strict'] else ''}"
           + (f" · {kinds}" if kinds else "")]
    boot = f"UEFI {kernel['efi_platform_size'] or '?'}-bit" if kernel["efi"] else "no UEFI"
    machine = " ".join(dmi[key] for key in ("sys_vendor", "product_name") if key in dmi)
    bios = f"BIOS {dmi.get('bios_version', '?')} ({dmi.get('bios_date', '?')})"
    out.append(" · ".join(clean(part) for part in (f"Kernel {kernel['release']}", boot,
                                                    machine or "unknown system", bios)))
    if kernel["cmdline"]:
        out.append("Boot options: " + " ".join(kernel["cmdline"]))
    connectors = (report["drm"] or {}).get("connectors", [])

    def outputs(card_names, indent):
        rows = [c for c in connectors if c["card"] in card_names]
        for c in rows:
            if c["status"] != "connected":
                continue
            monitor = c["edid"]
            detail = "no EDID" if monitor is None else (
                f"EDID {monitor['error']}" if not monitor["valid"] else
                f"{monitor['manufacturer']} {monitor['product']} "
                f"\"{monitor['name'] or '?'}\" {monitor['year']}")
            first = c["modes"][0] if c["modes"] else "no modes"
            out.append(f"{indent}connected {c['name']} · {c['enabled']} · {first} · "
                       f"{c['mode_count']} modes · {clean(detail)}")
        idle = [c["name"] for c in rows if c["status"] != "connected"]
        if idle:
            out.append(f"{indent}not connected: {', '.join(idle)}")

    for item in report["gpus"]:
        name = " · ".join(clean(part) for part in (item["vendor_name"], item["device_name"])
                          if part)
        out.append(f"GPU {item['address']} [{item['pci_id'] or '????:????'}] rev "
                   f"{item['revision'] or '??'} · "
                   f"{item['class_name']}" + (f" · {name}" if name else "") +
                   (" · boot VGA" if item["boot_vga"] else ""))
        kms = item["kms"]
        out.append(f"    driver {item['driver'] or 'none'} ({item['support']}) · KMS "
                   f"{', '.join(kms['cards']) or 'none'} · render "
                   f"{', '.join(kms['render_nodes']) or 'none'} · runtime "
                   f"{item['runtime_status'] or '?'}")
        for entry in item["firmware"]:
            if entry["declared"] is None:
                out.append(f"    firmware for {entry['module']}: unknown")
            else:
                groups = ", ".join(f"{key} {value['present']}/{value['declared']}"
                                   for key, value in entry["by_directory"].items())
                out.append(f"    firmware for {entry['module']}: {entry['present']} of "
                           f"{entry['declared']} declared files present"
                           + (f" ({groups})" if groups else ""))
        if item["driver"] in MESA_DRIVERS or item["driver"] in VULKAN_DRIVERS:
            out.append(f"    Mesa OpenGL {', '.join(item['mesa']['dri']) or 'none'} · Vulkan "
                       f"{', '.join(item['mesa']['vulkan']) or 'none'}")
        if item["renderer"] is not None:
            best = (hardware_renderers(item["renderer"]) or item["renderer"] or [{}])[0]
            out.append("    renderer " + clean(best.get("renderer") or best.get("error") or
                                               "no EGL device") +
                       (f" · {clean(best['version'])}" if best.get("version") else ""))
        if item["reported_versions"]:
            out.append(f"    kernel reports {len(item['reported_versions'])} firmware versions")
        outputs(set(kms["cards"]), "    ")
    for card in (report["drm"] or {}).get("cards", []):
        if card["pci"] is None:
            out.append(f"DRM {card['name']} on {card['device']} · driver "
                       f"{card['driver'] or 'none'} ({card['support']})")
            outputs({card["name"]}, "    ")
    if report["drm"] and report["drm"]["framebuffers"]:
        out.append("Framebuffers: " + ", ".join(fb["name"] for fb in report["drm"]["framebuffers"]))
    user = report["userspace"]
    out.append(f"Userspace: {len(user['dri'])} DRI drivers · {len(user['va_api'])} VA-API "
               f"drivers · Vulkan ICDs {', '.join(user['vulkan_icds']) or 'none'}")
    rendering = report["renderer"]
    if rendering["status"] == "read":
        software = [entry for entry in rendering["devices"] if not entry.get("render_node")]
        out.append(f"Renderer: {len(rendering['devices'])} EGL devices" + "".join(
            f" · software {clean(entry.get('renderer') or entry.get('error') or '?')}"
            for entry in software))
    else:
        out.append(f"Renderer: {rendering.get('reason') or 'not probed. Use --renderer.'}")
    log = report["kernel_log"]
    out.append(f"Kernel log: {log['reason']}" if log["status"] != "read" else
               f"Kernel log: {log['records']} records, {len(log['firmware_failures'])} firmware "
               f"failures, {len(log['probe_failures'])} probe failures, "
               f"{len(log['drm_errors'])} DRM errors")
    failed = report["system"]["failed_services"]
    out.append("Services: " + ("not read" if failed is None else f"{len(failed) or 'none'} failed"))
    hotplug = report["hotplug"]
    if not hotplug["watched_s"]:
        out.append("Hotplug: not watched. Use --watch SECONDS and connect or disconnect a "
                   "display.")
    else:
        out.append(f"Hotplug: watched {hotplug['watched_s']:g} s · uevents {hotplug['uevents']} · "
                   f"{len(hotplug['events'])} DRM events · {len(hotplug['transitions'])} "
                   "connector changes")
        for change in hotplug["transitions"][:20]:
            out.append(f"    {change['t_s']:8.3f} s {change['connector']} {change['field']} "
                       f"{clean(change['from'], 16)} → {clean(change['to'], 16)}")
    if findings:
        out.append("Findings:")
        out += [f"    {f['severity']:<7} {f['category']:<16} {f['code']:<27} "
                f"{clean(f['subject'], 40)} · {clean(f['message'], 400)}" for f in findings]
    return out


def main(argv=None, declared=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true",
                        help="print the full JSON report instead of the summary")
    parser.add_argument("--output", type=Path, metavar="FILE",
                        help="also write the JSON report to this new file")
    parser.add_argument("--watch", type=float, default=0, metavar="SECONDS",
                        help="record connector changes and DRM uevents for this long before "
                        "reporting (0 to 3600, default 0)")
    parser.add_argument("--interval", type=float, default=0.5, metavar="SECONDS",
                        help="connector polling interval while watching (0.05 to 10, "
                        "default 0.5)")
    parser.add_argument("--renderer", action="store_true",
                        help="ask Mesa through EGL, in a child process, for each render node's "
                        "OpenGL ES renderer")
    parser.add_argument("--strict", action="store_true",
                        help="fail on warnings as well as errors")
    parser.add_argument("--egl-probe", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--root", type=Path, default=Path("/"), metavar="DIR",
                        help="read an untrusted fixture tree below DIR instead of this machine. "
                        "Cannot be combined with --watch or --renderer.")
    args = parser.parse_args(argv)
    if args.egl_probe:  # Child mode used by renderer()
        try:
            print(json.dumps({"devices": egl_devices()}))
        except Exception as error:  # A loader or driver failure is evidence, not a crash.
            print(json.dumps({"error": f"{type(error).__name__}: {error}"}))
        return 0
    if not math.isfinite(args.watch) or not 0 <= args.watch <= 3600:
        parser.error("--watch must be between 0 and 3600 seconds")
    if not math.isfinite(args.interval) or not 0.05 <= args.interval <= 10:
        parser.error("--interval must be between 0.05 and 10 seconds")
    if not host_root(args.root) and args.watch:
        parser.error("--watch observes this machine and cannot be combined with --root")
    if not host_root(args.root) and args.renderer:
        parser.error("--renderer probes this machine and cannot be combined with --root")
    if args.output and os.path.lexists(args.output):
        parser.error(f"--output {args.output} already exists")
    if args.output and not args.output.resolve().parent.is_dir():
        parser.error(f"--output {args.output} is not in an existing directory")
    monitor, reason = open_monitor() if args.watch else (None, None)
    if args.watch:
        print(f"Watching connectors for {args.watch:g} s. Connect or disconnect a display now.",
              file=sys.stderr, flush=True)
    try:
        report = collect(args.root, declared=declared, watch_s=args.watch,
                         interval_s=args.interval, monitor=monitor, monitor_reason=reason,
                         strict=args.strict, probe=renderer if args.renderer else None)
    finally:
        if monitor:
            monitor.close()
    document = json.dumps(report, indent=2) + "\n"
    if args.output:
        with open(args.output, "x", encoding="utf-8") as stream:
            stream.write(document)
    if args.json:
        print(document, end="")
    else:
        print("\n".join(summary(report)))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())

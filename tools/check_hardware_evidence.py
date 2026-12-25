# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Offline review of a saved H01 hardware report (schema 1) as physical evidence.

    python3 -I -B tools/check_hardware_evidence.py REPORT.json [--tool-sha256 HEX] [--json]
    python3 -I -B tools/hardware.py --json | python3 -I -B tools/check_hardware_evidence.py -

The input is the JSON that tools/hardware.py writes with --output or prints with --json. It is
untrusted. The review asks whether one report holds the evidence H01's hardware steps need
from a physical PC, all on the same native GPU:

    physical-source   a host report with UEFI, an identified machine and no sign of a VM
    native-gpu        a display controller on i915, xe, amdgpu, radeon or nouveau with KMS
    firmware          known firmware counts for that GPU's module, with files installed
    native-renderer   a hardware OpenGL ES context on that GPU's own render node
    connected-output  an enabled connector on that GPU with a valid EDID that no boot
                      option forces or replaces
    hotplug-cycle     one connector on that GPU going connected, disconnected and connected
                      again, each change matched by a DRM hotplug uevent from its card

Fixture reports, virtual machines, software or virtual renderers, unrelated uevents and
malformed, oversized or self-contradicting reports never count. Each gap is explained by a
fixed reason code and message. Report text is never printed: only fixed text, counts and
PCI addresses or DRM names that match strict patterns. Exit status:

    0  COMPLETE      every requirement is met and the report agrees with itself
    1  INCOMPLETE    evidence is missing or cannot count
    1  INCONSISTENT  the report contradicts itself, so none of it counts
    1  MALFORMED     a field is missing, has the wrong type or is out of bounds
    2                invalid options
    3  UNREADABLE    missing, unreadable, oversized, invalid JSON or not schema 1

COMPLETE never qualifies a PC. H01 also needs the workflow and file steps on the same machine,
the ISO checksum and a reviewer. Nothing here opens a device, sysfs, a socket or another
process, and the report file is only read.

From Python, review(report, tool_sha256=None), review_bytes(data, tool_sha256=None) and
review_file(path, tool_sha256=None) return a result dict and never raise for bad report
content. render(result) gives the text lines and EXIT[result["verdict"]] the exit status.
"""

import argparse
from datetime import datetime
import json
import math
import os
import re
import stat
import sys

SCHEMA = 1
SIZE_LIMIT = 4 * 2**20  # The largest fixture report, with every list at its cap, is under 1 MiB.
REASON_LIMIT = 64
# Longest list each section can hold. The report caps uevents, changes and kernel log entries
# itself. The others are far beyond any PC.
LIST_LIMITS = {"pci": 1024, "gpus": 64, "cards": 256, "connectors": 1024, "render_nodes": 256,
               "framebuffers": 64, "devices": 32, "events": 1000, "transitions": 1000,
               "firmware_failures": 50, "probe_failures": 50, "drm_errors": 50,
               "failed_services": 50,
               "findings": 4096, "firmware": 16, "cmdline": 256}
VERDICTS = ("COMPLETE", "INCOMPLETE", "INCONSISTENT", "MALFORMED", "UNREADABLE")
EXIT = {"COMPLETE": 0, "INCOMPLETE": 1, "INCONSISTENT": 1, "MALFORMED": 1, "UNREADABLE": 3}
REQUIREMENTS = ("report", "physical-source", "native-gpu", "firmware", "native-renderer",
                "connected-output", "hotplug-cycle")
GPU_REQUIREMENTS = REQUIREMENTS[2:]
KINDS = ("unreadable", "malformed", "inconsistent", "excluded", "missing", "note")
SECTIONS = ("schema", "status", "strict", "source", "collected_utc", "tool", "kernel", "system",
            "pci", "gpus", "drm", "userspace", "renderer", "kernel_log", "hotplug", "findings")
STATUSES = {"connected", "disconnected", "unknown"}
ENABLED = {"enabled", "disabled"}
# Fields a hotplug change can name, and the type of its from and to values.
CHANGE_FIELDS = {"present": "flag", "status": "text", "enabled": "text", "dpms": "text",
                 "modes": "count", "edid": "text"}
PROBE_TEXT = ("render_node", "drm_device", "egl", "egl_vendor", "vendor", "renderer", "version",
              "error")
TIME_SLACK = 0.5  # Seconds a watch stamp may pass the watch length while the last poll ends

# Copies of the report's own tables, so this file runs alone in isolated mode. A test keeps
# them equal to tools/hardware.py.
SEVERITIES = ("error", "warning", "info")
CATEGORIES = ("unsupported", "problem", "missing-evidence", "note")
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
DRIVER_SUPPORT = {
    **dict.fromkeys(("i915", "xe", "amdgpu", "radeon", "nouveau"), "native"),
    **dict.fromkeys(("virtio_gpu", "virtio-pci", "bochs", "bochs-drm", "qxl", "vmwgfx",
                     "cirrus", "cirrus-qemu", "hyperv_drm"), "virtual"),
    **dict.fromkeys(("ast", "mgag200"), "basic"),
    **dict.fromkeys(("simple-framebuffer", "simpledrm", "efi-framebuffer",
                     "vesa-framebuffer", "ofdrm"), "firmware"),
}
DISPLAY_SUPPORT = {"native", "virtual", "basic"}
MODESET_OFF = {"0", "N", "n"}
SOFTWARE_RENDERER = re.compile(r"llvmpipe|softpipe|swrast|lavapipe|SwiftShader", re.IGNORECASE)

# Evidence of virtual hardware that the report's own hypervisor check can miss.
NATIVE_VENDORS = {"i915": "8086", "xe": "8086", "amdgpu": "1002", "radeon": "1002",
                  "nouveau": "10de"}
VIRTUAL_PCI_VENDORS = {"1af4", "1b36", "1234", "15ad", "80ee", "5853", "1ab8"}
VIRTUAL_DMI = re.compile(r"QEMU|KVM|Bochs|VMware|VirtualBox|innotek|Xen|Parallels|BHYVE|OVMF|"
                         r"Virtual Machine|Standard PC \(|Google Compute Engine|Amazon EC2|"
                         r"OpenStack", re.IGNORECASE)
DMI_CHECKED = ("sys_vendor", "product_name", "product_version", "board_vendor", "board_name",
               "bios_vendor")
VIRTUAL_RENDERER = re.compile(r"virgl|venus|SVGA3D|VMware|VirtualBox|Parallels|D3D12",
                              re.IGNORECASE)
GLES_VERSION = re.compile(r"OpenGL ES \d+\.\d+")
EDID_OVERRIDE = re.compile(r"(?:drm|drm_kms_helper)\.edid_firmware=")
FORCE_FLAGS = ("e", "D")

PCI_ADDRESS = re.compile(r"[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]")
CARD = re.compile(r"card\d{1,4}")
RENDER = re.compile(r"renderD\d{1,4}")
CONNECTOR_NAME = re.compile(r"[A-Za-z]{1,16}(?:-[A-Za-z])?-\d{1,4}")
CONNECTOR = re.compile(r"(card\d{1,4})-([A-Za-z]{1,16}(?:-[A-Za-z])?-\d{1,4})")
SHA256 = re.compile(r"[0-9a-f]{64}")
CODE = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")

# Every reason has a fixed kind, requirement and message. Messages never include report text.
REASONS = {
    # Reading
    "file-missing": ("unreadable", "report", "No report file at the given path."),
    "file-unreadable": ("unreadable", "report", "The report file cannot be opened or read."),
    "not-regular-file": ("unreadable", "report", "The report path is not a regular file."),
    "too-large": ("unreadable", "report", "The report is larger than 4 MiB."),
    "empty": ("unreadable", "report", "The report is empty."),
    "not-utf8": ("unreadable", "report", "The report is not UTF-8 text."),
    "invalid-json": ("unreadable", "report", "The report is not valid JSON."),
    "duplicate-key": ("unreadable", "report", "The report repeats a key in one JSON object."),
    "too-deep": ("unreadable", "report", "The report is nested too deeply."),
    "bad-number": ("unreadable", "report", "The report has a number outside JSON limits."),
    "not-object": ("unreadable", "report", "The report is not a JSON object."),
    "schema-missing": ("unreadable", "report", "The report has no schema, so it is not an H01 "
                       "hardware report."),
    "schema-unsupported": ("unreadable", "report", "The report is not schema 1."),
    # Structure
    "field-missing": ("malformed", "report", "A schema 1 field is missing."),
    "field-type": ("malformed", "report", "A field has the wrong type or an impossible value."),
    "list-too-long": ("malformed", "report", "A list is longer than any report the tool writes."),
    # Consistency
    "status-disagrees": ("inconsistent", "report", "The recorded result does not follow from "
                         "the recorded findings."),
    "finding-not-in-schema": ("inconsistent", "report", "A finding's code, severity or category "
                              "is not one schema 1 defines."),
    "finding-disagrees": ("inconsistent", "report", "A finding contradicts the data it "
                          "describes, or the data lacks the finding it implies."),
    "gpu-not-in-pci": ("inconsistent", "report", "A GPU does not match a PCI display "
                       "controller in the PCI list."),
    "support-disagrees": ("inconsistent", "report", "A support level does not match its "
                          "driver."),
    "driver-disagrees-with-vendor": ("inconsistent", "report", "A native driver is bound to "
                                     "another vendor's PCI device."),
    "kms-disagrees": ("inconsistent", "report", "A GPU's DRM cards, render nodes or connectors "
                      "do not match the DRM section."),
    "renderer-disagrees": ("inconsistent", "report", "A GPU's renderer entries do not match "
                           "the probe's devices or the GPU's render nodes."),
    "firmware-counts-disagree": ("inconsistent", "report", "Firmware counts or their module do "
                                 "not add up."),
    "hotplug-sequence-broken": ("inconsistent", "report", "Connector changes do not chain from "
                                "the initial to the final state."),
    "hotplug-time-invalid": ("inconsistent", "report", "Hotplug times fall outside the watch "
                             "or go backwards."),
    # Whole report
    "report-not-passed": ("excluded", "report", "The report's own result is failed. Every "
                          "error finding must be resolved or recorded as a limitation."),
    "tool-not-reviewed": ("excluded", "report", "The report's tool digest differs from the "
                          "reviewed digest given with --tool-sha256."),
    "tool-digest-unchecked": ("note", "report", "No reviewed tool digest was given, so the "
                              "report's tool was not compared."),
    # Physical source
    "fixture-source": ("excluded", "physical-source", "The report describes a fixture tree, "
                       "not a machine."),
    "virtual-machine": ("excluded", "physical-source", "The report records a hypervisor."),
    "virtual-dmi": ("excluded", "physical-source", "The DMI vendor, product, board or BIOS "
                    "names a virtual machine."),
    "virtual-pci-device": ("excluded", "physical-source", "A PCI device comes from a "
                           "virtual machine vendor."),
    "virtual-gpu": ("excluded", "physical-source", "A display controller uses a virtual GPU "
                    "driver."),
    "not-uefi": ("excluded", "physical-source", "The machine did not boot through UEFI."),
    "machine-unidentified": ("missing", "physical-source", "The report has no DMI vendor or "
                             "product to identify the machine."),
    # Native GPU
    "no-display-controller": ("missing", "native-gpu", "The report lists no PCI display "
                              "controller."),
    "no-native-gpu": ("excluded", "native-gpu", "No display controller uses a native driver: "
                      "i915, xe, amdgpu, radeon or nouveau."),
    "gpu-no-kms": ("missing", "native-gpu", "The native GPU created no DRM card."),
    "gpu-probe-failed": ("excluded", "native-gpu", "The kernel log shows a failed probe for the "
                         "native GPU."),
    "kms-disabled": ("excluded", "native-gpu", "nomodeset or modeset=0 disables native KMS."),
    "kernel-drm-errors": ("note", "native-gpu", "The kernel log has DRM error messages. Record "
                          "them as a limitation."),
    # Firmware
    "no-firmware-record": ("missing", "firmware", "The native GPU has no firmware record."),
    "firmware-unknown": ("missing", "firmware", "The native GPU module's declared firmware is "
                         "unknown."),
    "firmware-not-installed": ("excluded", "firmware", "The native GPU module declares firmware "
                               "and none of it is installed."),
    "firmware-load-failed": ("excluded", "firmware", "The kernel log shows a firmware load "
                             "failure not attributed to another device."),
    "kernel-log-unread": ("note", "firmware", "The kernel log was not read, so firmware load "
                          "failures could not be ruled out. Record this limitation."),
    # Renderer
    "renderer-not-probed": ("missing", "native-renderer", "The report was collected without "
                            "the renderer probe."),
    "renderer-unavailable": ("missing", "native-renderer", "The renderer probe could not run."),
    "no-render-node": ("missing", "native-renderer", "The native GPU has no render node."),
    "no-egl-device": ("missing", "native-renderer", "No EGL device matched the native GPU's "
                      "render node."),
    "renderer-error": ("missing", "native-renderer", "EGL could not create a context on the "
                       "native GPU's render node."),
    "software-renderer": ("excluded", "native-renderer", "Only a software renderer answered "
                          "for the native GPU."),
    "virtual-renderer": ("excluded", "native-renderer", "The renderer names virtual hardware."),
    "renderer-version-missing": ("missing", "native-renderer", "The hardware context reports no "
                                 "OpenGL ES version."),
    # Output
    "drm-unavailable": ("missing", "connected-output", "The report has no DRM section."),
    "no-connected-output": ("missing", "connected-output", "No connector on the native GPU "
                            "reports a connected display."),
    "output-not-enabled": ("missing", "connected-output", "The connected output is not "
                           "enabled."),
    "output-edid-missing": ("missing", "connected-output", "The connected output has no EDID, "
                            "so no monitor is identified."),
    "output-edid-invalid": ("excluded", "connected-output", "The connected output's EDID is "
                            "invalid."),
    "output-forced": ("excluded", "connected-output", "A video= boot option forces the "
                      "connector on."),
    "edid-override": ("excluded", "connected-output", "An edid_firmware boot option replaces "
                      "monitor EDID."),
    # Hotplug
    "hotplug-not-watched": ("missing", "hotplug-cycle", "The report was collected without a "
                            "hotplug watch."),
    "hotplug-uevents-unavailable": ("missing", "hotplug-cycle", "DRM uevents were not received "
                                    "during the watch."),
    "hotplug-overflow": ("excluded", "hotplug-cycle", "Hotplug events or changes were dropped. "
                         "Repeat the watch."),
    "hotplug-not-observed": ("missing", "hotplug-cycle", "No connector on the native GPU "
                             "changed status during the watch."),
    "hotplug-half-cycle": ("missing", "hotplug-cycle", "No connector went from connected to "
                           "disconnected and back to connected, in that order."),
    "hotplug-not-reconnected": ("missing", "hotplug-cycle", "The connector did not end the "
                                "watch connected."),
    "hotplug-state-changed": ("missing", "hotplug-cycle", "The connector's state after the "
                              "watch differs from its end of watch state. Repeat the watch."),
    "unrelated-uevents-only": ("excluded", "hotplug-cycle", "DRM uevents came only from other "
                               "cards or connectors, or did not signal a hotplug."),
    "hotplug-uevent-unmatched": ("missing", "hotplug-cycle", "A status change has no DRM "
                                 "hotplug uevent from the connector's card at about the same "
                                 "time."),
}
NOTICE = ("This review never qualifies a PC. H01 also needs the workflow and file steps on the "
          "same machine, the ISO checksum and a reviewer.")


class Unreadable(Exception):
    """The report cannot be reviewed. The argument is a reason code."""


BAD = object()  # A field that is missing or has the wrong type. The reason is already recorded.


def plain(value):
    return isinstance(value, str)


def flag(value):
    return isinstance(value, bool)


def count(value):
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 10**9


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and \
        math.isfinite(value) and 0 <= value <= 10**9


def listing(value):
    return isinstance(value, list)


def mapping(value):
    return isinstance(value, dict)


def member(value, collection):
    """value in collection, for a report value that may be any JSON type."""
    return isinstance(value, str) and value in collection


def subject(value):
    """Keep a report value as a reason subject only if it is a PCI address or DRM name."""
    if isinstance(value, str) and any(pattern.fullmatch(value) for pattern in
                                      (PCI_ADDRESS, CARD, RENDER, CONNECTOR)):
        return value
    return None


class Review:
    def __init__(self, tool_sha256=None):
        self.tool_sha256 = tool_sha256
        self.reasons, self.seen = [], set()

    def add(self, code, where=None, requirement=None):
        kind, default, _ = REASONS[code]
        key = (code, where, requirement or default)
        if key not in self.seen:
            self.seen.add(key)
            self.reasons.append(key)

    def get(self, parent, key, check, where, nullable=False):
        """Return parent[key] if it passes check, None if nullable and None, otherwise BAD."""
        if not isinstance(parent, dict):
            return BAD
        if key not in parent:
            self.add("field-missing", where)
            return BAD
        value = parent[key]
        if value is None and nullable:
            return None
        if not check(value):
            self.add("field-type", where)
            return BAD
        return value

    def items(self, parent, key, where, check=None, nullable=False):
        """Return a bounded list field, or [] after recording why it cannot be used."""
        value = self.get(parent, key, listing, where, nullable)
        if value is BAD or value is None:
            return []
        limit = LIST_LIMITS.get(key, 1024)
        if len(value) > limit:
            self.add("list-too-long", where)
            value = value[:limit]
        if check is not None and not all(check(entry) for entry in value):
            self.add("field-type", where)
            value = [entry for entry in value if check(entry)]
        return value


# Reading


def read_bytes(source, stdin=None):
    """Return at most SIZE_LIMIT bytes of a regular file, or of standard input for '-'."""
    if os.fspath(source) == "-":
        stream = stdin if stdin is not None else sys.stdin.buffer
        data = stream.read(SIZE_LIMIT + 1)
        if len(data) > SIZE_LIMIT:
            raise Unreadable("too-large")
        return data
    try:
        fd = os.open(source, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        raise Unreadable("file-missing") from None
    except OSError:
        raise Unreadable("file-unreadable") from None
    chunks, size = [], 0
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise Unreadable("not-regular-file")
        if info.st_size > SIZE_LIMIT:
            raise Unreadable("too-large")
        while size <= SIZE_LIMIT:
            chunk = os.read(fd, min(65536, SIZE_LIMIT + 1 - size))
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
    except OSError:
        raise Unreadable("file-unreadable") from None
    finally:
        os.close(fd)
    if size > SIZE_LIMIT:
        raise Unreadable("too-large")
    return b"".join(chunks)


class DuplicateKey(ValueError):
    pass


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise DuplicateKey(key)
        result[key] = value
    return result


def reject_constant(name):
    raise ValueError(f"{name} is not a JSON number")


def parse(data):
    if len(data) > SIZE_LIMIT:
        raise Unreadable("too-large")
    if not data.strip():
        raise Unreadable("empty")
    try:
        document = data.decode("utf-8")
    except UnicodeDecodeError:
        raise Unreadable("not-utf8") from None
    try:
        report = json.loads(document, object_pairs_hook=unique, parse_constant=reject_constant)
    except RecursionError:
        raise Unreadable("too-deep") from None
    except DuplicateKey:
        raise Unreadable("duplicate-key") from None
    except json.JSONDecodeError:
        raise Unreadable("invalid-json") from None
    except ValueError:  # NaN, Infinity or an integer longer than Python allows
        raise Unreadable("bad-number") from None
    if not isinstance(report, dict):
        raise Unreadable("not-object")
    return report


# Report-wide checks


def check_findings(review, report):
    """Return {code: set of subjects} for well-formed findings, recording any others."""
    found = {}
    for index, item in enumerate(review.items(report, "findings", "findings", mapping)):
        where = f"findings[{index}]"
        severity = review.get(item, "severity", plain, where + ".severity")
        category = review.get(item, "category", plain, where + ".category")
        code = review.get(item, "code", plain, where + ".code")
        about = review.get(item, "subject", plain, where + ".subject")
        review.get(item, "message", plain, where + ".message")
        if BAD in (severity, category, code, about):
            continue
        if not CODE.fullmatch(code) or CODES.get(code) != (severity, category):
            review.add("finding-not-in-schema", where)
            continue
        found.setdefault(code, set()).add(about)
    return found


def check_status(review, report, found):
    status = review.get(report, "status", plain, "status")
    strict = review.get(report, "strict", flag, "strict")
    if status is BAD or strict is BAD:
        return
    if status not in ("passed", "failed"):
        review.add("field-type", "status")
        return
    failing = {"error", "warning"} if strict else {"error"}
    fails = any(CODES[code][0] in failing for code in found)
    if fails != (status == "failed"):
        review.add("status-disagrees", "status")
    elif status != "passed":
        review.add("report-not-passed", "status")


def check_tool(review, report):
    tool = review.get(report, "tool", mapping, "tool")
    digest = review.get(tool, "sha256", plain, "tool.sha256")
    if digest is BAD:
        return
    if not SHA256.fullmatch(digest):
        review.add("field-type", "tool.sha256")
    elif review.tool_sha256 is None:
        review.add("tool-digest-unchecked", "tool.sha256")
    elif digest != review.tool_sha256:
        review.add("tool-not-reviewed", "tool.sha256")


def agree(review, has_finding, expected, where):
    """Record a disagreement between the data and the presence of a finding."""
    if bool(has_finding) != bool(expected):
        review.add("finding-disagrees", where)


def cmdline_tokens(review, kernel):
    return [token for token in review.items(kernel, "cmdline", "kernel.cmdline", plain)]


def check_source(review, report, kernel, found, gpus, pci):
    source = review.get(report, "source", plain, "source")
    if source == "fixture":
        review.add("fixture-source", "source")
    elif source is not BAD and source != "host":
        review.add("field-type", "source")
    efi = review.get(kernel, "efi", flag, "kernel.efi")
    if efi is False:
        review.add("not-uefi", "kernel.efi")
    if efi is not BAD:
        agree(review, "not-uefi" in found, efi is False, "kernel.efi")
    system = review.get(report, "system", mapping, "system")
    virtual = review.get(system, "virtual_machine", flag, "system.virtual_machine")
    if virtual is True:
        review.add("virtual-machine", "system.virtual_machine")
    if virtual is not BAD:
        agree(review, "virtual-machine" in found, virtual, "system.virtual_machine")
    dmi = review.get(system, "dmi", mapping, "system.dmi")
    if dmi is not BAD:
        values = {key: dmi.get(key) for key in DMI_CHECKED}
        if any(not isinstance(value, str) for value in values.values() if value is not None):
            review.add("field-type", "system.dmi")
        if not any(isinstance(values[key], str) and values[key].strip()
                   for key in ("sys_vendor", "product_name")):
            review.add("machine-unidentified", "system.dmi")
        if any(isinstance(value, str) and VIRTUAL_DMI.search(value[:256])
               for value in values.values()):
            review.add("virtual-dmi", "system.dmi")
    failed = review.items(system, "failed_services", "system.failed_services", plain, nullable=True)
    agree(review, set(failed) == found.get("service-failed", set()), True, "system.failed_services")
    if any(member(device.get("vendor"), VIRTUAL_PCI_VENDORS) for device in pci):
        review.add("virtual-pci-device", "pci")
    for index, gpu in enumerate(gpus):
        if gpu.get("support") == "virtual":
            review.add("virtual-gpu", subject(gpu.get("address")) or f"gpus[{index}]")


# DRM structure


def read_drm(review, report):
    """Return (drm or None, cards by name, connectors by sysfs name)."""
    drm = review.get(report, "drm", mapping, "drm", nullable=True)
    if drm is None or drm is BAD:
        return drm, {}, {}
    cards, connectors = {}, {}
    for index, card in enumerate(review.items(drm, "cards", "drm.cards", mapping)):
        where = f"drm.cards[{index}]"
        name = review.get(card, "name", plain, where + ".name")
        pci = review.get(card, "pci", plain, where + ".pci", nullable=True)
        driver = review.get(card, "driver", plain, where + ".driver", nullable=True)
        support = review.get(card, "support", plain, where + ".support")
        outputs = review.items(card, "connectors", where + ".connectors", plain)
        nodes = review.items(card, "render_nodes", where + ".render_nodes", plain)
        if BAD in (name, pci, driver, support):
            continue
        if not CARD.fullmatch(name) or name in cards:
            review.add("field-type", where + ".name")
            continue
        if support != (DRIVER_SUPPORT.get(driver, "unsupported") if driver else "none"):
            review.add("support-disagrees", name)
        cards[name] = {"pci": pci, "driver": driver, "support": support,
                       "connectors": outputs, "render_nodes": nodes}
    for index, item in enumerate(review.items(drm, "connectors", "drm.connectors", mapping)):
        where = f"drm.connectors[{index}]"
        card = review.get(item, "card", plain, where + ".card")
        name = review.get(item, "name", plain, where + ".name")
        review.get(item, "id", count, where + ".id", nullable=True)
        review.get(item, "status", lambda value: member(value, STATUSES), where + ".status",
                   nullable=True)
        review.get(item, "enabled", lambda value: member(value, ENABLED), where + ".enabled",
                   nullable=True)
        review.get(item, "edid", mapping, where + ".edid", nullable=True)
        if card is BAD or name is BAD:
            continue
        full = f"{card}-{name}"
        if not CARD.fullmatch(card) or not CONNECTOR_NAME.fullmatch(name) or full in connectors:
            review.add("field-type", where + ".name")
            continue
        if card not in cards:
            review.add("kms-disagrees", full)
            continue
        connectors[full] = item
    review.items(drm, "render_nodes", "drm.render_nodes", plain)
    review.items(drm, "framebuffers", "drm.framebuffers", mapping)
    for name, card in cards.items():
        listed = set(card["connectors"])
        actual = {item["name"] for full, item in connectors.items() if item["card"] == name}
        if listed != actual:
            review.add("kms-disagrees", name)
    return drm, cards, connectors


def read_gpus(review, report, pci):
    gpus = []
    by_address = {device["address"]: device for device in pci
                  if isinstance(device.get("address"), str)}
    for index, gpu in enumerate(review.items(report, "gpus", "gpus", mapping)):
        where = f"gpus[{index}]"
        fields = {
            "address": review.get(gpu, "address", plain, where + ".address"),
            "pci_id": review.get(gpu, "pci_id", plain, where + ".pci_id", nullable=True),
            "class": review.get(gpu, "class", plain, where + ".class", nullable=True),
            "driver": review.get(gpu, "driver", plain, where + ".driver", nullable=True),
            "module": review.get(gpu, "module", plain, where + ".module", nullable=True),
            "support": review.get(gpu, "support", plain, where + ".support"),
            "kms": review.get(gpu, "kms", mapping, where + ".kms"),
        }
        if BAD in fields.values():
            continue
        if not PCI_ADDRESS.fullmatch(fields["address"]):
            review.add("field-type", where + ".address")
            continue
        address, driver = fields["address"], fields["driver"]
        device = by_address.get(address)
        pci_id = f"{device.get('vendor')}:{device.get('device')}" if device else None
        if device is None or not str(device.get("class") or "").startswith("03") or \
                fields["class"] != device.get("class") or fields["pci_id"] != pci_id:
            review.add("gpu-not-in-pci", address)
        if fields["support"] != (DRIVER_SUPPORT.get(driver, "unsupported") if driver else "none"):
            review.add("support-disagrees", address)
        kms = fields["kms"]
        entry = dict(fields, index=index, where=where,
                     cards=review.items(kms, "cards", where + ".kms.cards", plain),
                     render_nodes=review.items(kms, "render_nodes", where + ".kms.render_nodes",
                                               plain),
                     connectors=review.items(kms, "connectors", where + ".kms.connectors", plain),
                     modeset=review.get(kms, "modeset", plain, where + ".kms.modeset",
                                        nullable=True),
                     firmware=review.items(gpu, "firmware", where + ".firmware", mapping),
                     renderer=review.get(gpu, "renderer", listing, where + ".renderer",
                                         nullable=True))
        if entry["renderer"] is not None and entry["renderer"] is not BAD:
            entry["renderer"] = review.items(gpu, "renderer", where + ".renderer", mapping)
        if driver in NATIVE_VENDORS and device and device.get("vendor") != NATIVE_VENDORS[driver]:
            review.add("driver-disagrees-with-vendor", address)
        gpus.append(entry)
    return gpus


def check_kms(review, gpu, cards, connectors):
    """Each GPU's cards, render nodes and connectors must match the DRM section."""
    address, own = gpu["address"], [cards.get(name) for name in gpu["cards"]]
    if any(card is None or card["pci"] != address or card["driver"] != gpu["driver"]
           for card in own):
        review.add("kms-disagrees", address)
        return
    nodes = {node for card in own for node in card["render_nodes"]}
    outputs = {item["name"] for item in connectors.values() if item["card"] in gpu["cards"]}
    if not set(gpu["render_nodes"]) <= nodes or set(gpu["connectors"]) != outputs:
        review.add("kms-disagrees", address)
    for name, card in cards.items():
        if card["pci"] == address and name not in gpu["cards"]:
            review.add("kms-disagrees", address)


# Kernel log


def read_kernel_log(review, report, found):
    log = review.get(report, "kernel_log", mapping, "kernel_log")
    status = review.get(log, "status", plain, "kernel_log.status")
    if status is BAD:
        return None
    agree(review, "kernel-log-unavailable" in found, status != "read", "kernel_log")
    if status != "read":
        return None
    failures = []
    for index, entry in enumerate(review.items(log, "firmware_failures",
                                               "kernel_log.firmware_failures", mapping)):
        where = f"kernel_log.firmware_failures[{index}]"
        name = review.get(entry, "file", plain, where + ".file")
        other = entry.get("other_device", False)
        if not isinstance(other, bool):
            review.add("field-type", where + ".other_device")
            other = False
        if name is not BAD:
            failures.append((name, other))
    probes = set()
    for index, entry in enumerate(review.items(log, "probe_failures",
                                               "kernel_log.probe_failures", mapping)):
        device = review.get(entry, "device", plain, f"kernel_log.probe_failures[{index}].device")
        if device is not BAD:
            probes.add(device)
    errors = review.items(log, "drm_errors", "kernel_log.drm_errors", plain)
    agree(review, "kernel-drm-errors" in found, errors, "kernel_log.drm_errors")
    # Every failure the report attributes to no other device is an error finding, and every
    # firmware-load-failed finding names a recorded failure.
    expected = {name for name, other in failures if not other}
    recorded = found.get("firmware-load-failed", set())
    if not expected <= recorded or not recorded <= {name for name, _ in failures}:
        review.add("finding-disagrees", "kernel_log.firmware_failures")
    return {"firmware": expected, "probes": probes, "drm_errors": bool(errors)}


# Per-GPU requirements. Each returns the reason codes that keep it from being met.


def native_gpu_reasons(gpu, cmdline, log):
    reasons = []
    if not gpu["cards"]:
        reasons.append("gpu-no-kms")
    if log and gpu["address"] in log["probes"]:
        reasons.append("gpu-probe-failed")
    if "nomodeset" in cmdline or gpu["modeset"] in MODESET_OFF:
        reasons.append("kms-disabled")
    if log and log["drm_errors"]:
        reasons.append("kernel-drm-errors")
    return reasons


def firmware_reasons(review, gpu, log):
    reasons = []
    if not gpu["firmware"]:
        reasons.append("no-firmware-record")
    for index, entry in enumerate(gpu["firmware"]):
        where = f"{gpu['where']}.firmware[{index}]"
        module = review.get(entry, "module", plain, where + ".module", nullable=True)
        declared = review.get(entry, "declared", count, where + ".declared", nullable=True)
        present = review.get(entry, "present", count, where + ".present", nullable=True)
        groups = review.get(entry, "by_directory", mapping, where + ".by_directory")
        if BAD in (module, declared, present, groups):
            reasons.append("field-type")
            continue
        if module != gpu["module"]:
            review.add("firmware-counts-disagree", gpu["address"])
        if declared is None:
            if present is not None or groups:
                review.add("firmware-counts-disagree", gpu["address"])
            reasons.append("firmware-unknown")
            continue
        if present is None or present > declared:
            review.add("firmware-counts-disagree", gpu["address"])
            reasons.append("firmware-unknown")
            continue
        totals = [0, 0]
        for value in groups.values():
            if not isinstance(value, dict) or not count(value.get("declared")) or \
                    not count(value.get("present")) or value["present"] > value["declared"]:
                review.add("firmware-counts-disagree", gpu["address"])
                break
            totals[0] += value["declared"]
            totals[1] += value["present"]
        else:
            if totals != [declared, present]:
                review.add("firmware-counts-disagree", gpu["address"])
        if declared and not present:
            reasons.append("firmware-not-installed")
    if log is None:
        reasons.append("kernel-log-unread")
    elif log["firmware"]:
        reasons.append("firmware-load-failed")
    return reasons


def tool_hardware(entry):
    """tools/hardware.py's own test for a hardware renderer, used to check its findings."""
    renderer = entry.get("renderer")
    return bool(renderer) and not entry.get("software") and \
        not (isinstance(renderer, str) and SOFTWARE_RENDERER.search(renderer))


def hardware_entry(entry):
    renderer = entry.get("renderer")
    return entry.get("software") is False and isinstance(renderer, str) and renderer.strip() \
        and not SOFTWARE_RENDERER.search(renderer) and "error" not in entry


def renderer_reasons(review, gpu, rendering):
    status, devices = rendering
    if status == "not requested":
        return ["renderer-not-probed"]
    if status == "unavailable":
        return ["renderer-unavailable"]
    if status != "read" or gpu["renderer"] is BAD:
        return ["field-type"]
    if gpu["renderer"] is None:
        review.add("renderer-disagrees", gpu["address"])
        return ["no-egl-device"]
    if not gpu["render_nodes"]:
        return ["no-render-node"]
    entries, nodes = gpu["renderer"], set(gpu["render_nodes"])
    own = [device for device in devices if member(device.get("render_node"), nodes)]
    if any(not member(entry.get("render_node"), nodes) or entry not in devices
           for entry in entries) or any(device not in entries for device in own):
        review.add("renderer-disagrees", gpu["address"])
        entries = [entry for entry in entries if member(entry.get("render_node"), nodes)]
    hardware = [entry for entry in entries if hardware_entry(entry)]
    real = [entry for entry in hardware if not VIRTUAL_RENDERER.search(entry["renderer"][:256])]
    if hardware and not real:
        return ["virtual-renderer"]
    if real:
        if not any(isinstance(entry.get("version"), str) and
                   GLES_VERSION.match(entry["version"][:64]) for entry in real):
            return ["renderer-version-missing"]
        return []
    if any(entry.get("software") is True or (isinstance(entry.get("renderer"), str) and
                                             SOFTWARE_RENDERER.search(entry["renderer"][:256]))
           for entry in entries):
        return ["software-renderer"]
    if any("error" in entry for entry in entries):
        return ["renderer-error"]
    return ["no-egl-device"]


def forced(cmdline, name):
    """True if a video= option forces this connector, or every connector, on."""
    for token in cmdline:
        if not token.startswith("video="):
            continue
        target, sep, mode = token[len("video="):].partition(":")
        if not sep:  # video=1024x768e applies to every connector
            target, mode = None, token[len("video="):]
        if target not in (None, name):
            continue
        mode = mode.split(",", 1)[0]
        if mode.endswith(FORCE_FLAGS):
            return True
    return False


def output_reasons(gpu, drm, connectors, cmdline):
    if drm is None:
        return ["drm-unavailable"], None
    if drm is BAD:
        return ["field-type"], None
    candidates = [(full, item) for full, item in connectors.items()
                  if item["card"] in gpu["cards"] and item.get("status") == "connected"]
    if not candidates:
        return ["no-connected-output"], None
    override = any(EDID_OVERRIDE.match(token) for token in cmdline)
    best = None
    for full, item in candidates:
        reasons = []
        if item.get("enabled") != "enabled":
            reasons.append("output-not-enabled")
        edid = item.get("edid")
        if edid is None:
            reasons.append("output-edid-missing")
        elif not isinstance(edid, dict) or edid.get("valid") is not True:
            reasons.append("output-edid-invalid")
        if forced(cmdline, item["name"]):
            reasons.append("output-forced")
        if override:
            reasons.append("edid-override")
        if best is None or len(reasons) < len(best[1]):
            best = (full, reasons)
    return best[1], best[0]


# Hotplug


def read_hotplug(review, report, found):
    """Check the watch record. Returns a dict, or None when nothing was watched."""
    hotplug = review.get(report, "hotplug", mapping, "hotplug")
    watched = review.get(hotplug, "watched_s", lambda value: number(value) and value <= 3600,
                         "hotplug.watched_s")
    if watched is BAD:
        return {"bad": True}
    if not watched:
        return None
    interval = review.get(hotplug, "interval_s",
                          lambda value: number(value) and 0.05 <= value <= 10,
                          "hotplug.interval_s")
    uevents = review.get(hotplug, "uevents", plain, "hotplug.uevents")
    dropped = review.get(hotplug, "dropped", count, "hotplug.dropped")
    initial = review.get(hotplug, "initial", mapping, "hotplug.initial")
    final = review.get(hotplug, "final", mapping, "hotplug.final")
    events = review.items(hotplug, "events", "hotplug.events", mapping)
    changes = review.items(hotplug, "transitions", "hotplug.transitions", mapping)
    if BAD in (interval, uevents, dropped, initial, final):
        return {"bad": True}
    slack = TIME_SLACK
    times = []
    for index, item in enumerate(changes):
        where = f"hotplug.transitions[{index}]"
        stamp = review.get(item, "t_s", number, where + ".t_s")
        review.get(item, "connector", lambda value: bool(subject(value)) and
                   CONNECTOR.fullmatch(value), where + ".connector")
        field = review.get(item, "field", lambda value: member(value, CHANGE_FIELDS),
                           where + ".field")
        if field is not BAD:
            check = {"flag": flag, "count": count, "text": plain}[CHANGE_FIELDS[field]]
            for key in ("from", "to"):
                review.get(item, key, check, f"{where}.{key}", nullable=field != "present")
        if stamp is not BAD:
            times.append(stamp)
    if any(stamp > watched + slack for stamp in times) or times != sorted(times):
        review.add("hotplug-time-invalid", "hotplug.transitions")
    event_times = []
    for index, event in enumerate(events):
        stamp = review.get(event, "t_s", number, f"hotplug.events[{index}].t_s")
        if stamp is not BAD:
            event_times.append(stamp)
    if any(stamp > watched + slack for stamp in event_times) or event_times != sorted(event_times):
        review.add("hotplug-time-invalid", "hotplug.events")
    # Status changes must chain from the initial state to the final one for every connector
    # that was present throughout.
    appeared = {item["connector"] for item in changes
                if item.get("field") == "present" and isinstance(item.get("connector"), str)}
    for name in set(initial) | set(final):
        if name in appeared:
            continue
        state = initial.get(name)
        for item in changes:
            if item.get("connector") == name and item.get("field") == "status":
                if item.get("from") != state:
                    review.add("hotplug-sequence-broken", subject(name) or "hotplug")
                    break
                state = item.get("to")
        else:
            if state != final.get(name):
                review.add("hotplug-sequence-broken", subject(name) or "hotplug")
    agree(review, "hotplug-monitor-unavailable" in found, uevents != "listening",
          "hotplug.uevents")
    agree(review, "hotplug-not-observed" in found, not events and not changes, "hotplug")
    return {"bad": False, "interval": interval, "uevents": uevents, "dropped": dropped,
            "final": final, "events": events, "changes": changes}


def relevant(event, card, name, identifier):
    """A DRM hotplug uevent from the connector's card that names this connector or none."""
    if event.get("action") != "change" or event.get("hotplug") is not True or \
            event.get("device") != card:
        return False
    # Whatever the event says about its connector must point at this one.
    if "connector_name" in event and event["connector_name"] != f"{card}-{name}":
        return False
    if "connector" in event and (identifier is None or event["connector"] != identifier):
        return False
    return True


def matched(events, cycle, tolerance, card, name, identifier):
    """True if each change of a cycle has its own relevant uevent close to it in time.

    A status change and its uevent are read in the same polling interval, or in adjacent
    ones when the poll falls between the kernel updating the status and sending the event.
    One uevent never counts for both changes.
    """
    candidates = [index for index, event in enumerate(events)
                  if isinstance(event.get("t_s"), (int, float))
                  and relevant(event, card, name, identifier)]
    used = -1
    for stamp in cycle:
        index = min((index for index in candidates if index > used
                     and abs(events[index]["t_s"] - stamp) <= tolerance),
                    key=lambda index: abs(events[index]["t_s"] - stamp), default=None)
        if index is None:
            return False
        used = index
    return True


def hotplug_reasons(gpu, watch, connectors):
    if watch is None:
        return ["hotplug-not-watched"], None
    if watch["bad"]:
        return ["field-type"], None
    common = []
    if watch["uevents"] != "listening":
        common.append("hotplug-uevents-unavailable")
    if watch["dropped"]:
        common.append("hotplug-overflow")
    tolerance = watch["interval"] + TIME_SLACK
    best = None
    for full, item in connectors.items():
        card, name = item["card"], item["name"]
        if card not in gpu["cards"]:
            continue
        statuses = [change for change in watch["changes"] if change.get("connector") == full
                    and change.get("field") == "status"
                    and isinstance(change.get("t_s"), (int, float))]
        if not statuses:
            continue
        reasons = []
        cycles = []
        for index, change in enumerate(statuses):
            if (change.get("from"), change.get("to")) != ("connected", "disconnected"):
                continue
            back = next((later for later in statuses[index + 1:]
                         if (later.get("from"), later.get("to")) == ("disconnected",
                                                                     "connected")), None)
            if back:
                cycles.append((change["t_s"], back["t_s"]))
        if not cycles:
            reasons.append("hotplug-half-cycle")
        elif watch["uevents"] == "listening":
            identifier = item.get("id")
            if not any(matched(watch["events"], cycle, tolerance, card, name, identifier)
                       for cycle in cycles):
                from_card = [event for event in watch["events"]
                             if relevant(event, card, name, identifier)]
                reasons.append("unrelated-uevents-only" if watch["events"] and not from_card
                               else "hotplug-uevent-unmatched")
        if watch["final"].get(full) != "connected":
            reasons.append("hotplug-not-reconnected")
        elif item.get("status") != "connected":
            reasons.append("hotplug-state-changed")
        if best is None or len(reasons) < len(best[1]):
            best = (full, reasons)
    if best is None:
        return common + ["hotplug-not-observed"], None
    return common + best[1], best[0]


# Review


def check_findings_against_gpus(review, gpus, found, rendering, connectors, cards, drm):
    """Spot-check the findings the evidence relies on against the data they describe."""
    for gpu in gpus:
        address, support = gpu["address"], gpu["support"]
        agree(review, address in found.get("virtual-gpu", ()), support == "virtual", address)
        agree(review, address in found.get("gpu-no-driver", ()), gpu["driver"] is None, address)
        agree(review, address in found.get("gpu-driver-unsupported", ()),
              gpu["driver"] is not None and support == "unsupported", address)
        unknown = any(entry.get("declared") is None for entry in gpu["firmware"])
        agree(review, address in found.get("firmware-unknown", ()), unknown, address)
        absent = any(count(entry.get("declared")) and entry["declared"] and
                     entry.get("present") == 0 for entry in gpu["firmware"])
        agree(review, address in found.get("firmware-missing", ()), absent, address)
        if rendering[0] == "read" and isinstance(gpu["renderer"], list) and \
                support == "native" and gpu["render_nodes"]:
            software = not any(tool_hardware(entry) for entry in gpu["renderer"])
            agree(review, address in found.get("software-renderer", ()), software, address)
    agree(review, "renderer-unavailable" in found, rendering[0] == "unavailable", "renderer")
    if drm is not None and drm is not BAD:
        usable = [item for item in connectors.values() if item.get("status") == "connected"
                  and cards[item["card"]]["support"] in DISPLAY_SUPPORT]
        agree(review, "no-connected-display" in found, not usable, "drm")
    agree(review, "drm-unavailable" in found, drm is None, "drm")


def requirement_state(review, gpu_reasons):
    """Return {requirement: "met" | "not met" | "not checked"}."""
    blocking = {"unreadable", "malformed", "inconsistent", "excluded", "missing"}
    state = {}
    for name in REQUIREMENTS:
        if name in GPU_REQUIREMENTS and gpu_reasons is None:
            state[name] = "not checked" if name != "native-gpu" else "not met"
            continue
        reasons = [code for code, _, requirement in review.reasons if requirement == name]
        state[name] = "not met" if any(REASONS[code][0] in blocking for code in reasons) \
            else "met"
    report_blocked = any(REASONS[code][0] in {"malformed", "inconsistent"}
                         for code, _, _ in review.reasons)
    if report_blocked:
        state["report"] = "not met"
    return state


def finish(review, gpu_reasons=None):
    kinds = {REASONS[code][0] for code, _, _ in review.reasons}
    if "unreadable" in kinds:
        verdict = "UNREADABLE"
    elif "malformed" in kinds:
        verdict = "MALFORMED"
    elif "inconsistent" in kinds:
        verdict = "INCONSISTENT"
    elif kinds & {"excluded", "missing"}:
        verdict = "INCOMPLETE"
    else:
        verdict = "COMPLETE"
    order = {kind: index for index, kind in enumerate(KINDS)}
    reasons = sorted(review.reasons, key=lambda item: (order[REASONS[item[0]][0]],
                                                       REQUIREMENTS.index(item[2])))
    shown = [{"code": code, "kind": REASONS[code][0], "requirement": requirement,
              "subject": where, "message": REASONS[code][2]}
             for code, where, requirement in reasons[:REASON_LIMIT]]
    return {
        "schema": SCHEMA,
        "verdict": verdict,
        "qualifies": False,  # Never: see NOTICE.
        "requirements": requirement_state(review, gpu_reasons) if verdict != "UNREADABLE"
        else dict.fromkeys(REQUIREMENTS, "not checked"),
        "reasons": shown,
        "omitted": max(0, len(reasons) - REASON_LIMIT),
    }


def review(report, tool_sha256=None):
    """Review a decoded schema 1 report. Never raises for bad report content."""
    if tool_sha256 is not None and not (isinstance(tool_sha256, str) and
                                        SHA256.fullmatch(tool_sha256)):
        raise ValueError("tool_sha256 must be 64 lowercase hexadecimal digits")
    result = Review(tool_sha256)
    if not isinstance(report, dict):
        result.add("not-object")
        return finish(result)
    if "schema" not in report:
        result.add("schema-missing")
        return finish(result)
    if type(report["schema"]) is not int or report["schema"] != SCHEMA:
        result.add("schema-unsupported")
        return finish(result)
    for key in SECTIONS:
        if key not in report:
            result.add("field-missing", key)
    for key in ("tool", "kernel", "system", "userspace", "renderer", "kernel_log", "hotplug"):
        result.get(report, key, mapping, key) if key in report else None
    stamp = result.get(report, "collected_utc", plain, "collected_utc") \
        if "collected_utc" in report else BAD
    if stamp is not BAD:
        try:
            if datetime.fromisoformat(stamp[:64]).tzinfo is None:
                result.add("field-type", "collected_utc")
        except ValueError:
            result.add("field-type", "collected_utc")
    found = check_findings(result, report)
    check_status(result, report, found)
    check_tool(result, report)
    kernel = result.get(report, "kernel", mapping, "kernel")
    cmdline = cmdline_tokens(result, kernel) if kernel is not BAD else []
    pci = result.items(report, "pci", "pci", mapping)
    for index, device in enumerate(pci):
        for key in ("address", "class", "vendor", "device"):
            result.get(device, key, plain, f"pci[{index}].{key}", nullable=key != "address")
    gpus = read_gpus(result, report, pci)
    check_source(result, report, kernel if kernel is not BAD else {}, found, gpus, pci)
    if "nomodeset" in cmdline:
        agree(result, "kernel" in found.get("kms-disabled", ()), True, "kernel.cmdline")
    drm, cards, connectors = read_drm(result, report)
    rendering = result.get(report, "renderer", mapping, "renderer")
    status = result.get(rendering, "status", plain, "renderer.status")
    devices = result.items(rendering, "devices", "renderer.devices", mapping) \
        if status == "read" else []
    for index, device in enumerate(devices):
        where = f"renderer.devices[{index}]"
        result.get(device, "software", flag, where + ".software")
        for key in PROBE_TEXT:
            if key in device:
                result.get(device, key, plain, f"{where}.{key}")
    rendering = (status, devices)
    log = read_kernel_log(result, report, found)
    watch = read_hotplug(result, report, found)
    for gpu in gpus:
        check_kms(result, gpu, cards, connectors)
    check_findings_against_gpus(result, gpus, found, rendering, connectors, cards, drm)
    native = [gpu for gpu in gpus if DRIVER_SUPPORT.get(gpu["driver"]) == "native"
              and gpu["support"] == "native"]
    if not native:
        result.add("no-native-gpu" if gpus else "no-display-controller", "gpus")
        return finish(result)
    # Judge every native GPU and keep the one with the most requirements met, so a hybrid
    # machine's render-only GPU does not hide the GPU that drives the display.
    best = None
    for gpu in native:
        reasons = {"native-gpu": [(code, gpu["address"])
                                  for code in native_gpu_reasons(gpu, cmdline, log)],
                   "firmware": [(code, gpu["address"])
                                for code in firmware_reasons(result, gpu, log)],
                   "native-renderer": [(code, gpu["address"])
                                       for code in renderer_reasons(result, gpu, rendering)]}
        codes, where = output_reasons(gpu, drm, connectors, cmdline)
        reasons["connected-output"] = [(code, where or gpu["address"]) for code in codes]
        codes, where = hotplug_reasons(gpu, watch, connectors)
        reasons["hotplug-cycle"] = [(code, where or gpu["address"]) for code in codes]
        unmet = sum(any(REASONS[code][0] != "note" for code, _ in items)
                    for items in reasons.values())
        if best is None or unmet < best[0]:
            best = (unmet, reasons)
    for requirement, items in best[1].items():
        for code, where in items:
            # Structural problems found while judging belong to the report, not the GPU.
            result.add(code, where, None if REASONS[code][1] == "report" else requirement)
    return finish(result, best[1])


def review_bytes(data, tool_sha256=None):
    try:
        report = parse(data)
    except Unreadable as error:
        result = Review(tool_sha256)
        result.add(error.args[0])
        return finish(result)
    return review(report, tool_sha256)


def review_file(path, tool_sha256=None, stdin=None):
    try:
        data = read_bytes(path, stdin)
    except Unreadable as error:
        result = Review(tool_sha256)
        result.add(error.args[0])
        return finish(result)
    return review_bytes(data, tool_sha256)


def render(result):
    """Plain ASCII lines for a result. Only fixed text and validated subjects appear."""
    names = {"report": "report integrity", "physical-source": "physical source",
             "native-gpu": "native GPU", "firmware": "firmware for that GPU",
             "native-renderer": "hardware renderer on that GPU",
             "connected-output": "connected output on that GPU",
             "hotplug-cycle": "disconnect and reconnect on that GPU"}
    out = [f"H01 evidence review: {result['verdict']}", NOTICE, "Requirements:"]
    out += [f"    {result['requirements'][name]:<12} {names[name]}" for name in REQUIREMENTS]
    if result["reasons"]:
        out.append(f"Reasons ({len(result['reasons']) + result['omitted']}):")
        for item in result["reasons"]:
            out.append(f"    {item['kind']:<12} {item['code']:<28} {item['subject'] or '-'}")
            out.append(f"        {item['message']}")
        if result["omitted"]:
            out.append(f"    and {result['omitted']} more")
    return [line.encode("ascii", "replace").decode() for line in out]


def main(argv=None, stdin=None, stdout=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("report", help="saved schema 1 report, or - for standard input")
    parser.add_argument("--tool-sha256", metavar="HEX",
                        help="reviewed SHA-256 of tools/hardware.py that the report must name")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args(argv)
    if args.tool_sha256 is not None and not SHA256.fullmatch(args.tool_sha256):
        parser.error("--tool-sha256 must be 64 lowercase hexadecimal digits")
    result = review_file(args.report, args.tool_sha256, stdin)
    stream = stdout or sys.stdout
    if args.json:
        stream.write(json.dumps(result, indent=2, ensure_ascii=True) + "\n")
    else:
        stream.write("\n".join(render(result)) + "\n")
    return EXIT[result["verdict"]]


if __name__ == "__main__":
    sys.exit(main())

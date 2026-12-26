# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Bounded console summary of a saved H01 hardware report (schema 1).

    python3 -I -B tools/hardware_summary.py REPORT.json [--width 80] [--lines 60]
    python3 -I -B tools/hardware.py --json | python3 -I -B tools/hardware_summary.py -

The input is the JSON that tools/hardware.py prints with --json or writes with --output. It is
untrusted: it may be missing, malformed, oversized, from another schema or full of terminal
control sequences. The summary always goes to standard output as at most --lines lines of at
most --width printable ASCII characters, including when the report cannot be read. Exit status:

    0  PASSED      the report passed and its findings agree
    1  FAILED      the report failed and its findings agree
    1  UNVERIFIED  the result is missing, or the findings are missing, malformed or disagree
    2              invalid options
    3  UNREADABLE  missing, unreadable, oversized, invalid JSON or not schema 1

Only listed fields are shown. Serial numbers, UUIDs, EDID hashes, the report's own path and
boot options other than graphics settings are never printed, even when a damaged or foreign
report has them. Free text is also scrubbed of UUIDs, MAC and email addresses, home folders
and labelled serial numbers. Nothing here opens a device, sysfs, a socket or another process.

From Python, summarize(report, width, lines) and summarize_bytes(data, width, lines) return
(verdict, lines) and never raise for bad report content. EXIT[verdict] is the exit status.
"""

import argparse
import json
import math
import os
import re
import stat
import sys
import textwrap

SCHEMA = 1
SIZE_LIMIT = 4 * 2**20  # The largest fixture report, with every list at its cap, is under 1 MiB.
WIDTH, LINES = 80, 60
WIDTH_RANGE, LINES_RANGE = (40, 240), (5, 1000)
LABEL = 15  # Width of the names in front of the values
TEXT_LIMIT = 120  # Characters of one value, after escaping
MESSAGE_LIMIT = 320
ITEM_LINES = 4  # Wrapped lines of one entry
GPU_LIMIT = 8
CONNECTOR_LIMIT = 64
SHOWN_DISPLAYS = 8
FIRMWARE_LIMIT = 4
VERSION_LIMIT = 32
TRANSITION_LIMIT = 10
LIST_LIMIT = 16
PROBLEM_LIMIT = 100
SHOWN_PROBLEMS = 6
EXIT = {"PASSED": 0, "FAILED": 1, "UNVERIFIED": 1, "UNREADABLE": 3}
# Schema 1 sections. Only drm may be null, when the kernel has no /sys/class/drm.
SECTIONS = ("schema", "status", "strict", "source", "collected_utc", "tool", "kernel", "system",
            "pci", "gpus", "drm", "userspace", "renderer", "kernel_log", "hotplug", "findings")

# These copies of the report's own tables let this file run alone in isolated mode. A test
# keeps them equal to tools/hardware.py.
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
GPU_MODULES = {"i915", "xe", "amdgpu", "radeon", "nouveau", "nvidia", "nvidia_drm",
               "nvidia-drm", "nvidia_modeset", "drm", "drm_kms_helper", "simpledrm", "efifb",
               "vesafb", "virtio_gpu", "bochs", "qxl", "vmwgfx", "ast", "mgag200"}
CMDLINE_PREFIXES = ("video=", "fbcon=", "modprobe.blacklist=", "module_blacklist=",
                    "initcall_blacklist=")
SOFTWARE_RENDERER = re.compile(r"llvmpipe|softpipe|swrast|lavapipe|SwiftShader", re.IGNORECASE)

CODE = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
SPACE = re.compile(r"\s")
SHA256 = re.compile(r"[0-9a-f]{64}")
ZERO = re.compile(r"(0x)?0+")
IDENTIFIERS = (
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I),
     "<uuid>"),
    (re.compile(r"\b[0-9a-f]{2}(?:[:-][0-9a-f]{2}){5}\b", re.I), "<mac>"),
    (re.compile(r"[\w.+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b"), "<email>"),
    (re.compile(r"(/(?:var/)?home/|/Users/)[^/\s]+"), r"\1<user>"),
    (re.compile(r"\b(serial(?:[ _-]?(?:no\.?|number))?|s/n|uuid|asset[ _-]?tag)(\s*[:=#]\s*)\S+",
                re.I), r"\1\2<redacted>"),
    (re.compile(r"\b(serial[ _-]?(?:no\.?|number))(\s+)\S+", re.I), r"\1\2<redacted>"),
)
KINDS = {
    "text": (lambda value: isinstance(value, str), "text"),
    "count": (lambda value: isinstance(value, int) and not isinstance(value, bool)
              and 0 <= value <= 10**9, "a count"),
    "number": (lambda value: isinstance(value, (int, float)) and not isinstance(value, bool)
               and math.isfinite(value) and abs(value) <= 10**9, "a number"),
    "flag": (lambda value: isinstance(value, bool), "true or false"),
    "list": (lambda value: isinstance(value, list), "a list"),
    "object": (lambda value: isinstance(value, dict), "an object"),
}


class ReportError(Exception):
    """The report cannot be summarized. The message names no path and is safe to print."""


def safe(value, limit=TEXT_LIMIT):
    """Return value as printable ASCII of at most limit characters, without identifiers."""
    text = str(value)
    clipped = len(text) > 2 * limit + 64
    if clipped:  # Bound the scrubbing work, and drop the token the cut may have split.
        parts = text[:2 * limit + 64].rsplit(None, 1)
        text = parts[0] if len(parts) == 2 else ""
    for pattern, replacement in IDENTIFIERS:
        text = pattern.sub(replacement, text)
    out = []
    for char in text:
        code = ord(char)
        if char == "\\":
            out.append("\\\\")
        elif 0x20 <= code < 0x7F:
            out.append(char)
        elif code < 0x100:
            out.append(f"\\x{code:02x}")
        elif code < 0x10000:
            out.append(f"\\u{code:04x}")
        else:
            out.append(f"\\U{code:08x}")
    text = "".join(out)
    if clipped or len(text) > limit:
        text = text[:limit - 3] + "..."
    return text


def plural(number, word):
    return f"{number} {word}" + ("" if number == 1 else "s")


def joined(values, empty="none", limit=LIST_LIMIT):
    shown = [safe(value, 40) for value in values[:limit]]
    more = len(values) - len(shown)
    return (", ".join(shown) + (f" and {more} more" if more else "")) if shown else empty


class Fields:
    """Typed access to untrusted report fields. A wrong type is recorded, never raised."""

    def __init__(self):
        self.problems, self.count = [], 0

    def problem(self, where, what):
        self.count += 1
        if len(self.problems) < PROBLEM_LIMIT:
            self.problems.append(f"{where} {what}")

    def get(self, parent, key, kind, where):
        """Return parent[key] when it is None or has the expected kind, otherwise None."""
        if not isinstance(parent, dict):
            return None
        if key not in parent:
            self.problem(where, "is missing")
            return None
        value = parent[key]
        check, description = KINDS[kind]
        if value is None or check(value):
            return value
        self.problem(where, f"is not {description}")
        return None

    def texts(self, parent, key, where):
        """Return the strings of a list field. Other entries are recorded and dropped."""
        values = self.get(parent, key, "list", where) or []
        kept = [value for value in values if isinstance(value, str)]
        if len(kept) != len(values):
            self.problem(where, f"has {len(values) - len(kept)} entries that are not text")
        return kept


# Reading


def read_report(source, stdin=None):
    """Return at most SIZE_LIMIT bytes of a regular file, or of standard input for '-'."""
    if os.fspath(source) == "-":
        stream = stdin if stdin is not None else sys.stdin.buffer
        data = stream.read(SIZE_LIMIT + 1)
        if len(data) > SIZE_LIMIT:
            raise ReportError(f"standard input is larger than {SIZE_LIMIT // 2**20} MiB")
        return data
    try:
        fd = os.open(source, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        raise ReportError("no report file at the given path") from None
    except PermissionError:
        raise ReportError("permission denied reading the report file") from None
    except OSError as error:
        raise ReportError(f"cannot open the report file ({safe(error.strerror or 'error')})") \
            from None
    chunks, size = [], 0
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ReportError("the report path is not a regular file")
        if info.st_size > SIZE_LIMIT:
            raise ReportError(f"the report file is larger than {SIZE_LIMIT // 2**20} MiB")
        while size <= SIZE_LIMIT:
            chunk = os.read(fd, min(65536, SIZE_LIMIT + 1 - size))
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
    except OSError as error:
        raise ReportError(f"cannot read the report file ({safe(error.strerror or 'error')})") \
            from None
    finally:
        os.close(fd)
    if size > SIZE_LIMIT:
        raise ReportError(f"the report file is larger than {SIZE_LIMIT // 2**20} MiB")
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
    """Decode report bytes into an object. Raises ReportError with a printable reason."""
    if len(data) > SIZE_LIMIT:
        raise ReportError(f"the report is larger than {SIZE_LIMIT // 2**20} MiB")
    if not data.strip():
        raise ReportError("the report is empty")
    try:
        document = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ReportError("the report is not UTF-8 text") from None
    try:
        report = json.loads(document, object_pairs_hook=unique, parse_constant=reject_constant)
    except RecursionError:
        raise ReportError("the report is nested too deeply") from None
    except DuplicateKey:
        raise ReportError("the report repeats a key in one JSON object") from None
    except json.JSONDecodeError as error:
        raise ReportError(f"the report is not valid JSON ({safe(error.msg, 60)} at line "
                          f"{error.lineno} column {error.colno})") from None
    except ValueError:  # NaN, Infinity or an integer longer than Python allows
        raise ReportError("the report has a number outside JSON or Python limits") from None
    if not isinstance(report, dict):
        raise ReportError("the report is not a JSON object")
    return report


def schema_problem(report):
    if "schema" not in report:
        return "the report has no schema field, so it is not an H01 hardware report"
    value = report["schema"]
    if not isinstance(value, int) or isinstance(value, bool):
        return "the report's schema is not a whole number"
    if value != SCHEMA:
        return f"schema {safe(value, 24)} is not supported; this summary reads schema {SCHEMA}"
    return None


# Summary sections. Each returns (indent, text, wrapped line limit) entries.


def check_findings(fields, report):
    items = fields.get(report, "findings", "list", "findings")
    if items is None:
        return None, 0
    valid, malformed = [], 0
    for item in items:
        ok = isinstance(item, dict)
        if ok:
            severity, category, code = (item.get(key) for key in ("severity", "category", "code"))
            ok = isinstance(severity, str) and severity in SEVERITIES and \
                isinstance(category, str) and category in CATEGORIES and \
                isinstance(code, str) and bool(CODE.fullmatch(code)) and \
                isinstance(item.get("subject"), str) and isinstance(item.get("message"), str) \
                and CODES.get(code, (severity, category)) == (severity, category)
        if ok:
            valid.append(item)
        else:
            malformed += 1
    if malformed:
        fields.problem("findings", f"has {malformed} malformed "
                       f"entr{'y' if malformed == 1 else 'ies'}")
    return valid, malformed


def verdict_of(report, findings, malformed):
    status, strict = report.get("status"), report.get("strict")
    if not isinstance(status, str) or status not in ("passed", "failed"):
        return "UNVERIFIED", "the recorded result is missing or not passed or failed"
    if not isinstance(strict, bool):
        return "UNVERIFIED", "the report does not record whether it was strict"
    if findings is None:
        return "UNVERIFIED", "the findings are missing"
    if malformed:
        return "UNVERIFIED", (f"{plural(malformed, 'finding')} malformed or disagreeing with "
                              "the fixed severity of its code")
    failing = {"error", "warning"} if strict else {"error"}
    expected = "failed" if any(item["severity"] in failing for item in findings) else "passed"
    if expected != status:
        return "UNVERIFIED", f"the report records {status} but its findings mean {expected}"
    return status.upper(), None


def finding_lines(findings, budget):
    if findings is None:
        return [title("Findings: not available")]
    if not findings:
        return [title("Findings: none")]
    kinds = ", ".join(f"{sum(item['category'] == kind for item in findings)} {kind}"
                      for kind in CATEGORIES)
    out = [title(f"Findings: {kinds}")]
    ordered = sorted(findings, key=lambda item: SEVERITIES.index(item["severity"]))
    for item in ordered[:budget]:
        out.append((item["severity"], f"{item['category']} {item['code']} "
                    f"{safe(item['subject'], 40)}: {safe(item['message'], MESSAGE_LIMIT)}",
                    ITEM_LINES))
    if len(ordered) > budget:
        out.append(("", f"{len(ordered) - budget} more findings not listed", 1))
    return out


def origin_lines(fields, report):
    """Where the report comes from, for a person who compares it with others"""
    source = fields.get(report, "source", "text", "source")
    collected = fields.get(report, "collected_utc", "text", "collected_utc")
    tool = fields.get(report, "tool", "object", "tool")
    digest = fields.get(tool, "sha256", "text", "tool.sha256")
    if digest is not None and not SHA256.fullmatch(digest):
        fields.problem("tool.sha256", "is not a SHA-256 digest")
        digest = None
    if source not in (None, "host", "fixture"):
        fields.problem("source", "is not host or fixture")
    kind = {"host": "host report from the machine it describes",
            "fixture": "FIXTURE report from synthetic files, not from a machine"}.get(
        source, "report of unrecorded origin")
    return [title("Report"),
            ("Evidence", f"{kind}; schema {SCHEMA}; collected "
             f"{safe(collected, 40) if collected else 'at an unrecorded time'}", 3),
            ("Tool SHA256", digest or "unknown", 3)]


def computer_lines(fields, report):
    out = [title("Computer")]
    system = fields.get(report, "system", "object", "system") or {}
    dmi = fields.get(system, "dmi", "object", "system.dmi") or {}

    def named(*keys):
        """Join the strings that this PC's firmware provides."""
        values = [fields.get(dmi, key, "text", f"system.dmi.{key}") for key in keys if key in dmi]
        return " ".join(safe(value, 60) for value in values if value)

    machine, bios, date = named("sys_vendor", "product_name"), \
        named("bios_vendor", "bios_version"), named("bios_date")
    out.append(("Model", (machine or "not recorded") + (f", BIOS {bios}" if bios else "") +
                (f" ({date})" if date else ""), 3))
    cpu = fields.get(system, "cpu_model", "text", "system.cpu_model")
    out.append(("Processor", safe(cpu) if cpu else "not recorded", 2))
    kernel = fields.get(report, "kernel", "object", "kernel") or {}
    release = fields.get(kernel, "release", "text", "kernel.release")
    efi = fields.get(kernel, "efi", "flag", "kernel.efi")
    size = fields.get(kernel, "efi_platform_size", "text", "kernel.efi_platform_size")
    virtual = fields.get(system, "virtual_machine", "flag", "system.virtual_machine")
    boot = {True: f"UEFI {safe(size, 4) if size else '?'}-bit", False: "not booted through UEFI",
            None: "boot firmware not recorded"}[efi]
    host = {True: "virtual machine, so functional evidence only, not hardware qualification",
            False: "no hypervisor detected", None: "hypervisor not recorded"}[virtual]
    # The rest of the release names the kernel's packager. The JSON keeps all of it.
    version = safe(release.partition("-")[0], 60) if release else "not recorded"
    out.append(("Kernel", f"{version}; {boot}; {host}", 3))
    options = [token for token in fields.texts(kernel, "cmdline", "kernel.cmdline")
               if graphics_option(token)]
    if options:
        out.append(("Boot options", " ".join(safe(token, 80) for token in options[:16]), 2))
    # Each failed service is a finding with its name. This line says that somebody looked.
    failed = fields.get(system, "failed_services", "list", "system.failed_services")
    out.append(("Services", "not read" if failed is None else f"{len(failed) or 'none'} failed", 1))
    return out


def graphics_option(token):
    """Keep only boot options that affect graphics, as tools/hardware.py does."""
    if not token or len(token) > 256 or SPACE.search(token):
        return False
    module, dot, _ = token.partition(".")
    return token == "nomodeset" or token.startswith(CMDLINE_PREFIXES) or \
        bool(dot and "=" in token and module in GPU_MODULES)


def connector_table(fields, drm):
    """Validated connectors, at most CONNECTOR_LIMIT of them."""
    items = fields.get(drm, "connectors", "list", "drm.connectors") or []
    if len(items) > CONNECTOR_LIMIT:
        fields.problem("drm.connectors", f"has {len(items)} entries; the first "
                       f"{CONNECTOR_LIMIT} are shown")
    table = []
    for index, item in enumerate(items[:CONNECTOR_LIMIT]):
        where = f"drm.connectors[{index}]"
        if not isinstance(item, dict):
            fields.problem(where, "is not an object")
            continue
        entry = {key: fields.get(item, key, kind, f"{where}.{key}") for key, kind in
                 (("card", "text"), ("name", "text"), ("status", "text"), ("enabled", "text"),
                  ("mode_count", "count"), ("edid", "object"))}
        entry["modes"] = fields.texts(item, "modes", f"{where}.modes")
        if entry["card"] is not None and entry["name"] is not None:
            table.append(entry)
    return table


def monitor(fields, info, where):
    if info is None:
        return "no EDID"
    valid = fields.get(info, "valid", "flag", f"{where}.valid")
    if valid is not True:
        error = fields.get(info, "error", "text", f"{where}.error") if "error" in info else None
        return f"EDID {safe(error, 60) if error else 'invalid'}"
    parts = [fields.get(info, key, kind, f"{where}.{key}") for key, kind in
             (("manufacturer", "text"), ("product", "text"), ("name", "text"), ("year", "count"))]
    manufacturer, product, name, year = parts
    return " ".join(part for part in (
        f"EDID {safe(manufacturer, 3) if manufacturer else '???'}",
        safe(product, 4) if product else None,
        f"\"{safe(name, 20)}\"" if name else None,
        str(year) if year is not None else None) if part)


def display_lines(fields, connectors, cards):
    rows = [entry for entry in connectors if entry["card"] in cards]
    connected = [entry for entry in rows if entry["status"] == "connected"]
    out = []
    for entry in connected[:SHOWN_DISPLAYS]:
        modes = entry["modes"]
        count = entry["mode_count"]
        out.append(("Display", f"{safe(entry['name'], 32)} connected, "
                    f"{safe(entry['enabled'], 12) if entry['enabled'] else 'enabled unknown'}, "
                    f"{safe(modes[0], 24) if modes else 'no modes'}, "
                    f"{plural(count, 'mode') if count is not None else 'modes unknown'}, "
                    f"{monitor(fields, entry['edid'], 'drm.connectors.edid')}", 2))
    if len(connected) > SHOWN_DISPLAYS:
        out.append(("", f"{len(connected) - SHOWN_DISPLAYS} more connected displays", 1))
    idle = [entry["name"] for entry in rows if entry["status"] != "connected"]
    if idle:
        out.append(("Not connected", joined(idle, limit=8), 2))
    return out


def renderer_text(fields, entries, where):
    candidates = [entry for entry in entries if isinstance(entry, dict)]
    if len(candidates) != len(entries):
        fields.problem(where, "has entries that are not objects")
    hardware = [entry for entry in candidates if isinstance(entry.get("renderer"), str)
                and entry.get("software") is False
                and not SOFTWARE_RENDERER.search(entry["renderer"])]
    best = (hardware or candidates or [{}])[0]
    name = best.get("renderer") if isinstance(best.get("renderer"), str) else None
    error = best.get("error") if isinstance(best.get("error"), str) else None
    # As with the kernel, a package's own suffix says nothing to a person. The report keeps it.
    version = best["version"].partition("-")[0] if isinstance(best.get("version"), str) else None
    label = "hardware" if hardware else ("software" if name else "none")
    return (f"({label}) {safe(name or error or 'no EGL device', 80)}" +
            (f", {safe(version, 60)}" if version and name else ""))


def gpu_lines(fields, index, item, connectors):
    where = f"gpus[{index}]"
    if not isinstance(item, dict):
        fields.problem(where, "is not an object")
        return []

    def get(key, kind):
        return fields.get(item, key, kind, f"{where}.{key}")

    address, pci_id = get("address", "text"), get("pci_id", "text")
    subsystem, revision = get("subsystem_id", "text"), get("revision", "text")
    kind = get("class_name", "text")
    names = " ".join(safe(value, 60) for value in (get("vendor_name", "text"),
                                                    get("device_name", "text")) if value)
    place = f"PCI {safe(address, 16) if address else '?'} " \
        f"[{safe(pci_id, 12) if pci_id else '????:????'}] " \
        f"subsystem {safe(subsystem, 12) if subsystem else '????:????'} " \
        f"rev {safe(revision, 4) if revision else '??'}" + \
        (", boot VGA" if get("boot_vga", "flag") else "")
    model = ", ".join(part for part in (names, safe(kind, 40) if kind else None) if part)
    out = [title(f"Graphics card {index + 1}"), ("Model", model or "not recorded", 3),
           ("Address", place, 2)]
    driver, support = get("driver", "text"), get("support", "text")
    runtime = get("runtime_status", "text")
    kms = get("kms", "object") or {}
    cards = fields.texts(kms, "cards", f"{where}.kms.cards")
    nodes = fields.texts(kms, "render_nodes", f"{where}.kms.render_nodes")
    out.append(("Driver", f"{safe(driver, 32) if driver else 'none'} "
                f"({safe(support, 16) if support else '?'}), KMS {joined(cards)}, render "
                f"{joined(nodes)}, runtime {safe(runtime, 16) if runtime else '?'}", 2))
    firmware = get("firmware", "list") or []
    for number, entry in enumerate(firmware[:FIRMWARE_LIMIT]):
        place = f"{where}.firmware[{number}]"
        if not isinstance(entry, dict):
            fields.problem(place, "is not an object")
            continue
        module = fields.get(entry, "module", "text", f"{place}.module")
        declared = fields.get(entry, "declared", "count", f"{place}.declared")
        present = fields.get(entry, "present", "count", f"{place}.present")
        label = f"{safe(module, 32) if module else '?'}: "
        if declared is None:
            out.append(("Firmware", label + "declared files unknown", 1))
        elif present is None or present > declared:
            fields.problem(place, "has no valid present count")
            out.append(("Firmware", label + f"{declared} declared files, present count invalid", 1))
        else:
            out.append(("Firmware", label + f"{present} of {declared} declared files present", 1))
    if len(firmware) > FIRMWARE_LIMIT:
        out.append(("", f"{len(firmware) - FIRMWARE_LIMIT} more firmware modules", 1))
    mesa = get("mesa", "object")
    if mesa is not None:
        out.append(("Mesa", f"OpenGL {joined(fields.texts(mesa, 'dri', f'{where}.mesa.dri'))}, "
                    f"Vulkan {joined(fields.texts(mesa, 'vulkan', f'{where}.mesa.vulkan'))}", 2))
    entries = get("renderer", "list")
    if entries is not None:
        out.append(("Renderer", renderer_text(fields, entries, f"{where}.renderer"), 3))
    versions = get("reported_versions", "object")
    if versions:
        # A driver also lists parts that this GPU does not have. Their version is zero.
        shown = [f"{safe(name, 32).removesuffix('_fw_version')} {safe(value, 40)}"
                 for name, value in sorted(versions.items())[:VERSION_LIMIT]
                 if isinstance(value, str) and not ZERO.fullmatch(value)]
        out.append(("Versions", f"{plural(len(versions), 'firmware version')}"
                    f"{': ' if shown else ''}{', '.join(shown)}", 6))
    out += display_lines(fields, connectors, set(cards))
    return out


def hardware_lines(fields, report):
    out = [title("Graphics")]
    pci = fields.get(report, "pci", "list", "pci")
    gpus = fields.get(report, "gpus", "list", "gpus")
    drm = fields.get(report, "drm", "object", "drm")
    connectors = connector_table(fields, drm) if drm is not None else []
    devices = plural(len(pci), "device") if pci is not None else "devices not recorded"
    controllers = plural(len(gpus), "display controller") if gpus is not None \
        else "display controllers not recorded"
    out.append(("PCI", f"{devices}, {controllers}; DRM "
                f"{'not available' if drm is None else 'available'}", 1))
    details = []  # Each card is a part of its own, after the overview.
    for index, item in enumerate((gpus or [])[:GPU_LIMIT]):
        details += gpu_lines(fields, index, item, connectors)
    if gpus and len(gpus) > GPU_LIMIT:
        out.append(("", f"{len(gpus) - GPU_LIMIT} more display controllers not shown", 1))
    cards = (fields.get(drm, "cards", "list", "drm.cards") or []) if drm is not None else []
    other = 0
    for index, card in enumerate(cards[:LIST_LIMIT]):
        if not isinstance(card, dict):
            fields.problem(f"drm.cards[{index}]", "is not an object")
            continue
        if "pci" in card and card["pci"] is not None:
            continue
        other += 1
        values = {key: fields.get(card, key, "text", f"drm.cards[{index}].{key}")
                  for key in ("name", "device", "driver", "support")}
        out.append(("DRM", f"{safe(values['name'], 16) if values['name'] else '?'} without PCI "
                    f"parent on {safe(values['device'], 40) if values['device'] else '?'}, driver "
                    f"{safe(values['driver'], 32) if values['driver'] else 'none'} "
                    f"({safe(values['support'], 16) if values['support'] else '?'})", 2))
        if values["name"]:
            out += display_lines(fields, connectors, {values["name"]})
    framebuffers = fields.get(drm, "framebuffers", "list", "drm.framebuffers") \
        if drm is not None else None
    names = [fields.get(entry, "name", "text", "drm.framebuffers.name")
             for entry in (framebuffers or [])[:LIST_LIMIT] if isinstance(entry, dict)]
    if any(names):
        out.append(("Framebuffers", joined([name for name in names if name]), 2))
    user = fields.get(report, "userspace", "object", "userspace")
    if user is not None:
        dri = fields.texts(user, "dri", "userspace.dri")
        video = fields.texts(user, "va_api", "userspace.va_api")
        icds = fields.texts(user, "vulkan_icds", "userspace.vulkan_icds")
        out.append(("Userspace", f"{plural(len(dri), 'Mesa DRI driver')}, "
                    f"{plural(len(video), 'VA-API driver')}, Vulkan ICDs {joined(icds, limit=8)}",
                    2))
    return out + details


def probe_lines(fields, report):
    out = [title("Checks")]
    rendering = fields.get(report, "renderer", "object", "renderer")
    status = fields.get(rendering, "status", "text", "renderer.status")
    if rendering is None:
        out.append(("Renderer", "not recorded", 1))
    elif status == "read":
        devices = fields.get(rendering, "devices", "list", "renderer.devices") or []
        software = [entry for entry in devices if isinstance(entry, dict)
                    and not isinstance(entry.get("render_node"), str)]
        names = [entry.get("renderer") or entry.get("error") for entry in software]
        out.append(("Renderer", f"{plural(len(devices), 'EGL device')}" +
                    "".join(f", software {safe(name, 60)}" for name in names[:4]
                            if isinstance(name, str)), 2))
    elif status == "unavailable":
        reason = fields.get(rendering, "reason", "text", "renderer.reason")
        out.append(("Renderer", f"unavailable, "
                    f"{safe(reason, 160) if reason else 'no reason recorded'}", 2))
    elif status == "not requested":
        out.append(("Renderer", "not probed. Run the report with --renderer.", 1))
    else:
        out.append(("Renderer", "status not recorded", 1))
    log = fields.get(report, "kernel_log", "object", "kernel_log")
    log_status = fields.get(log, "status", "text", "kernel_log.status")
    if log is None or log_status not in ("read", "unavailable"):
        out.append(("Kernel log", "not recorded", 1))
    elif log_status == "read":
        counts = [len(fields.get(log, key, "list", f"kernel_log.{key}") or [])
                  for key in ("firmware_failures", "probe_failures", "drm_errors")]
        records = fields.get(log, "records", "count", "kernel_log.records")
        out.append(("Kernel log", f"{records if records is not None else '?'} records, "
                    f"{plural(counts[0], 'firmware failure')}, "
                    f"{plural(counts[1], 'probe failure')}, {plural(counts[2], 'DRM error')}", 2))
    else:
        reason = fields.get(log, "reason", "text", "kernel_log.reason")
        out.append(("Kernel log", f"not read, "
                    f"{safe(reason, 120) if reason else 'no reason recorded'}", 2))
    hotplug = fields.get(report, "hotplug", "object", "hotplug")
    watched = fields.get(hotplug, "watched_s", "number", "hotplug.watched_s")
    if hotplug is None or watched is None:
        out.append(("Hotplug", "not recorded", 1))
        return out
    if not watched:
        out.append(("Hotplug", "not watched. Run the report with --watch SECONDS.", 1))
        return out
    uevents = fields.get(hotplug, "uevents", "text", "hotplug.uevents")
    events = fields.get(hotplug, "events", "list", "hotplug.events") or []
    changes = fields.get(hotplug, "transitions", "list", "hotplug.transitions") or []
    dropped = fields.get(hotplug, "dropped", "count", "hotplug.dropped")
    out.append(("Hotplug", f"watched {watched:g} s, uevents "
                f"{safe(uevents, 80) if uevents else 'not recorded'}, "
                f"{plural(len(events), 'DRM event')}, {plural(len(changes), 'connector change')}" +
                (f", {dropped} dropped" if dropped else ""), 2))
    for index, change in enumerate(changes[:TRANSITION_LIMIT]):
        where = f"hotplug.transitions[{index}]"
        if not isinstance(change, dict):
            fields.problem(where, "is not an object")
            continue
        stamp = fields.get(change, "t_s", "number", f"{where}.t_s")
        name = fields.get(change, "connector", "text", f"{where}.connector")
        field = fields.get(change, "field", "text", f"{where}.field")
        old, new = change.get("from"), change.get("to")
        if field == "edid":  # Redacted EDID hashes still fingerprint a monitor model.
            old, new = ("present" if value else "none" for value in (old, new))
            new = "another monitor" if new == old == "present" and \
                change.get("from") != change.get("to") else new
        out.append((f"{'?' if stamp is None else format(stamp, '.3f')} s",
                    f"{safe(name, 32) if name else '?'} {safe(field, 16) if field else '?'} "
                    f"{value_text(old)} -> {value_text(new)}", 1))
    if len(changes) > TRANSITION_LIMIT:
        out.append(("", f"{len(changes) - TRANSITION_LIMIT} more connector changes", 1))
    return out


def value_text(value):
    if value is None or isinstance(value, bool):
        return json.dumps(value)
    if isinstance(value, (int, float)) and math.isfinite(value) and abs(value) <= 10**9:
        return f"{value:g}" if isinstance(value, float) else str(value)
    if isinstance(value, str):
        return safe(value, 24)
    return "?"


# Layout


def title(text):
    """Start a part of the report. Its lines are indented, and an empty line is above it."""
    return None, text, 2


def wrap(label, text, limit, width):
    """Wrap one value to width beside its name, or a title, at most limit lines."""
    first, more = ("", "    ") if label is None else (f"  {label:<{LABEL}}", " " * (LABEL + 2))
    if label and len(label) >= LABEL:
        first = f"  {label} "
    pieces = textwrap.wrap(text, width=width, initial_indent=first, subsequent_indent=more,
                           break_long_words=True, break_on_hyphens=False) or [first.rstrip()]
    if len(pieces) > limit:
        pieces = pieces[:limit]
        pieces[-1] = pieces[-1][:width - 3] + "..."
    return pieces


def layout(entries, width, lines):
    out = []
    for label, text, limit in entries:
        if label is None and out:
            out.append("")
        out += wrap(label, text, limit, width)
    if len(out) > lines:
        hidden = len(out) - (lines - 1)
        out = out[:lines - 1] + [f"[{hidden} more lines; see the JSON report]"[:width]]
    return out


def bounds(width, lines):
    if not isinstance(width, int) or not WIDTH_RANGE[0] <= width <= WIDTH_RANGE[1]:
        raise ValueError(f"width must be between {WIDTH_RANGE[0]} and {WIDTH_RANGE[1]}")
    if not isinstance(lines, int) or not LINES_RANGE[0] <= lines <= LINES_RANGE[1]:
        raise ValueError(f"lines must be between {LINES_RANGE[0]} and {LINES_RANGE[1]}")


def unreadable(reason, width=WIDTH, lines=LINES):
    bounds(width, lines)
    return "UNREADABLE", layout([
        title("Result: UNREADABLE"),
        ("Reason", f"{safe(reason, MESSAGE_LIMIT)}.", ITEM_LINES),
        ("", "Nothing from this file is shown. Create a new report and try again.", 3),
    ], width, lines)


def summarize(report, width=WIDTH, lines=LINES):
    """Return (verdict, lines) for a decoded report. Never raises for bad report content."""
    bounds(width, lines)
    if not isinstance(report, dict):
        return unreadable("the report is not a JSON object", width, lines)
    reason = schema_problem(report)
    if reason:
        return unreadable(reason, width, lines)
    fields = Fields()
    for key in SECTIONS:
        if key != "drm" and key in report and report[key] is None:
            fields.problem(key, "is null")
    findings, malformed = check_findings(fields, report)
    verdict, why = verdict_of(report, findings, malformed)
    status = fields.get(report, "status", "text", "status")
    if status not in (None, "passed", "failed"):
        fields.problem("status", "is not passed or failed")
    fields.get(report, "strict", "flag", "strict")
    body = finding_lines(findings, lines) + computer_lines(fields, report) + \
        hardware_lines(fields, report) + probe_lines(fields, report) + origin_lines(fields, report)
    counts = {severity: sum(item["severity"] == severity for item in findings or [])
              for severity in SEVERITIES}
    head = f"Result: {verdict} - " + (
        f"{plural(counts['error'], 'error')}, {plural(counts['warning'], 'warning')}, "
        f"{counts['info']} info" if findings is not None else "findings unavailable") + \
        (" (strict)" if report.get("strict") is True else "") + \
        (" (fixture report)" if report.get("source") == "fixture" else "")
    entries = [title(head)]
    if why:
        entries.append(("Not verified", f"{why}.", 3))
    if fields.count:
        shown = "; ".join(fields.problems[:SHOWN_PROBLEMS])
        more = fields.count - min(len(fields.problems), SHOWN_PROBLEMS)
        entries.append(("Problems", f"{fields.count}: {shown}" +
                        (f"; and {more} more" if more else ""), 4))
    return verdict, layout(entries + body, width, lines)


def summarize_bytes(data, width=WIDTH, lines=LINES):
    """Return (verdict, lines) for raw report bytes."""
    try:
        report = parse(data)
    except ReportError as error:
        return unreadable(str(error), width, lines)
    return summarize(report, width, lines)


def main(argv=None, stdin=None, stdout=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("report", help="schema 1 JSON report from tools/hardware.py, or - to "
                        "read standard input")
    parser.add_argument("--width", type=int, default=WIDTH, metavar="COLUMNS",
                        help=f"longest line ({WIDTH_RANGE[0]} to {WIDTH_RANGE[1]}, "
                        f"default {WIDTH})")
    parser.add_argument("--lines", type=int, default=LINES, metavar="LINES",
                        help=f"most lines ({LINES_RANGE[0]} to {LINES_RANGE[1]}, "
                        f"default {LINES})")
    args = parser.parse_args(argv)
    try:
        bounds(args.width, args.lines)
    except ValueError as error:
        parser.error(str(error))
    try:
        data = read_report(args.report, stdin)
    except ReportError as error:
        verdict, out = unreadable(str(error), args.width, args.lines)
    else:
        verdict, out = summarize_bytes(data, args.width, args.lines)
    stream = stdout if stdout is not None else sys.stdout
    stream.write("\n".join(out) + "\n")
    stream.flush()
    return EXIT[verdict]


if __name__ == "__main__":
    sys.exit(main())

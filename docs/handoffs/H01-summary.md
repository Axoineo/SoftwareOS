<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# H01 console summary

**23 December 2026** · Opus on `h01/console-summary` from `c324351`, in the worktree `/home/alice/softwareos-opus-h01-summary`. This is item 1 of the [standing Opus queue](README.md#standing-queue-for-opus). [The formatter](../../tools/hardware_summary.py) turns a saved schema 1 report from [`tools/hardware.py`](../../tools/hardware.py) into a short, bounded plain-text summary for a console in the local session. It treats the report as untrusted, opens nothing but the report and uses only the Python 3.11+ standard library. It runs no probe and is not wired into the selector or image. Codex owns that integration on `h01/live-hardware`. **H01 stays open** until a physical PC passes.

Changed paths: `tools/hardware_summary.py`, `tests/build/test_hardware_summary.py`, this handoff and a new section at the end of PROGRESS.md. `tools/hardware.py`, the lock, image, selector, README, backlog and Makefile are unchanged.

## Interface

```sh
# Licensed under GPL-3.0-or-later
python3 -I -B tools/hardware_summary.py REPORT.json
python3 -I -B tools/hardware_summary.py --width 100 --lines 40 REPORT.json
python3 -I -B tools/hardware.py --json | python3 -I -B tools/hardware_summary.py -
```

The argument is a report file, or `-` for standard input. Write `./-` for a file named `-`. The summary always goes to standard output, including when the report cannot be read, so a caller can show standard output as it is. Standard error is used only by argparse for invalid options.

| Exit | Verdict | Meaning |
| --- | --- | --- |
| 0 | `PASSED` | The report records `passed` and its findings agree |
| 1 | `FAILED` | The report records `failed` and its findings agree |
| 1 | `UNVERIFIED` | `status` or `strict` is missing or invalid, or the findings are missing, malformed, disagree with the fixed severity of their code or disagree with `status` |
| 2 | — | Invalid options. Nothing goes to standard output. |
| 3 | `UNREADABLE` | Missing, not a regular file, unreadable, over 4 MiB, empty, not UTF-8, invalid JSON, a repeated key, `NaN` or `Infinity`, an integer longer than Python allows, nested too deeply, not a JSON object, or a `schema` other than the integer 1 |

### Python

The file runs alone in isolated mode, so import it by path or put `tools/` on `sys.path`.

```python
# Licensed under GPL-3.0-or-later
import hardware_summary

verdict, lines = hardware_summary.summarize(report, width=80, lines=60)
verdict, lines = hardware_summary.summarize_bytes(data, width=80, lines=60)
status = hardware_summary.EXIT[verdict]
```

- `summarize(report, width=80, lines=60)` takes a decoded report, normally the dictionary that `hardware.collect()` returns. It returns `(verdict, lines)`. The verdict is one of the four above, and `lines` is a list of strings without newlines. It never raises for bad report content, including wrong types, `NaN` and very large values. It raises `ValueError` only when `width` or `lines` is out of range or not an integer.
- `summarize_bytes(data, width=80, lines=60)` decodes raw report bytes first. Undecodable data gives `UNREADABLE`, never an exception.
- `read_report(path, stdin=None)` returns at most 4 MiB from a regular file or from `-`, and `parse(data)` returns the decoded object. Both raise `ReportError`, whose message names no path and is safe to print. `main(argv, stdin=None, stdout=None)` is the command line and returns the exit status.

### Limits

| Limit | Value |
| --- | --- |
| Input | At most 4 MiB (`SIZE_LIMIT`). A larger regular file is refused from `fstat` before reading. Standard input is read once with a 4 MiB + 1 byte bound. |
| Width | 40 to 240 characters, default 80. Every line is at most `width` printable ASCII characters (0x20 to 0x7E). |
| Lines | 5 to 1000, default 60. If the summary is longer, the last line is `[N more lines; see the JSON report]`. |
| Output bytes | At most `lines × (width + 1)`, newlines included: 4,860 bytes by default and 241,000 at the maximum |
| One value | 120 characters after escaping. Finding messages get 320. |
| One entry | 4 wrapped lines, the last ending in `...` when cut |
| Lists | 8 GPUs, 64 connectors examined, 8 connected displays per card, 4 firmware modules per GPU, 16 list values, 10 hotplug changes. Each cut adds a line with the count left out. |

For a report that cannot be read, `lines` is these three entries, wrapped to the width:

```text
H01 hardware report: UNREADABLE
Reason: the report file is larger than 4 MiB.
Nothing from this file is shown. Create a new report and try again.
```

## What the summary shows

Sections appear in priority order, so a short `--lines` keeps the verdict and errors:

1. The verdict, error, warning and info counts, `(strict)` and `(fixture report)` when they apply. For `UNVERIFIED`, the reason. Any report problems, which are missing, null or mistyped fields, with the first six named.
2. Findings with their category counts, sorted as errors, warnings, then info. Each shows severity, category, code, subject and message.
3. The evidence's origin: a host report, a fixture made from synthetic files, or an unrecorded origin. Also the schema, collection time and the first 12 hex digits of the tool's SHA-256. The machine vendor and model, BIOS version and date. The kernel, UEFI word size and whether a hypervisor was detected. A VM is described as functional evidence only. Graphics boot options.
4. The PCI device count. For each display controller: PCI ID, revision, names, boot VGA, the DRM driver and its support level, KMS cards, render nodes, runtime power, firmware counts per module, Mesa OpenGL and Vulkan drivers, the best EGL renderer marked hardware, software or none, and connected displays with their first mode, mode count and EDID manufacturer, product, model name and year. DRM devices without a PCI parent, framebuffers and installed userspace drivers.
5. The renderer probe, kernel log and hotplug watch, with the first ten connector changes. A watched EDID change is shown as `none`, `present` or `another monitor`, never as its hash.

The summary checks the recorded result. Each finding must have a known severity and category, a code of lower-case letters, digits and hyphens, and text subject and message. A code from the tool's table must keep that code's severity and category, so a report edited to turn an error into a note is `UNVERIFIED`. Codes the table lacks, for example from a later schema 1 tool, are shown. The recorded `status` must equal the result its findings and `strict` give. This catches damage and version skew. It is not a signature, so a consistently forged report still passes.

## Privacy and boundaries

- **Allowlist.** The summary reads only the fields listed above. It never prints dictionary keys, so unknown fields such as a DMI serial, product UUID, asset tag, hostname or an EDID serial added to a damaged or foreign report never appear. EDID hashes are not shown and the tool digest is cut to 12 digits.
- **Boot options** are filtered again with the report tool's own rule: `nomodeset`, the `video=`, `fbcon=` and blacklist prefixes, and `module.parameter=` for GPU modules. A token containing whitespace is dropped. `root=UUID=…`, `cryptdevice=`, `rd.luks.uuid=` and `systemd.hostname=` never appear.
- **Free text** in names, messages and reasons is scrubbed before escaping. UUIDs become `<uuid>`, MAC addresses `<mac>` and email addresses `<email>`. Home folders become `/home/<user>`, `/var/home/<user>` or `/Users/<user>`. A value after `serial`, `serial number`, `S/N`, `uuid` or `asset tag` with a separator becomes `<redacted>`. A string longer than about twice its limit is cut before scrubbing. The token at the cut is dropped, so a split identifier cannot slip past the patterns. This is defence in depth. Schema 1 reports from `tools/hardware.py` contain none of these.
- **Terminal safety.** Every character outside printable ASCII is escaped as `\xNN`, `\uNNNN` or `\UNNNNNNNN`, and a backslash as `\\`, so escapes cannot be forged. That covers C0 and C1 controls, DEL, bidirectional overrides, zero-width characters, byte order marks and emoji. Non-ASCII device names show as escapes, for example `Soci\xe9t\xe9`.
- **No probes.** The module imports only `argparse`, `json`, `math`, `os`, `re`, `stat`, `sys` and `textwrap`. It does not import `tools/hardware.py`. It opens the report once, read-only and non-blocking, refuses anything but a regular file, and writes nothing. The error for a missing file does not repeat its path.
- **Copied tables.** The finding codes, severities, categories, GPU modules, boot option prefixes and software renderer pattern are copies, so the file runs alone with `python3 -I`. A test keeps them equal to `tools/hardware.py`.
- **What stays visible.** The machine vendor, model and BIOS version, the monitor manufacturer, product code and model name, PCI IDs, the kernel release and the collection time. The H01 matrix records these. Review a summary before sharing it, as with the JSON.

## Evidence

[The 42 tests](../../tests/build/test_hardware_summary.py) use reports from `hardware.collect()` on the synthetic machines in [the report's tests](../../tests/build/test_hardware.py), plus hand-made variants. They need no device, privilege or network.

- **Synthetic** — The reference i915 desktop with a hardware renderer and a scripted hotplug watch passes with every expected detail and no report problems. An AMD controller without a driver behind simpledrm, booted without UEFI in a VM, fails with errors before warnings and info, even when the findings are stored in reverse. For i915, nvidia, bochs, AMD without a driver and an empty root, each with and without `--strict`, `tools/hardware.py --json` piped into the summary gives the same verdict and exit status as the report tool, with no report problems. Also strict mode, host, fixture and unknown origins, renderer, kernel log and EDID states.
- **Missing** — A missing file whose path contains a user name, an empty file, a blank file, a directory and a FIFO with no writer under a five-second alarm. Each top-level section deleted and set to null. Every nested key of the reference report deleted, more than 150 cases. Findings absent or empty.
- **Malformed** — Nineteen invalid documents: truncated or non-JSON text, invalid UTF-8, a byte order mark, top-level arrays, strings, null and numbers, `NaN`, `Infinity`, a repeated `status`, a 5,000-digit integer, 100,000 nested arrays, and a missing, string, boolean, float, 2 or 4,000-digit schema. Recorded results that disagree with the findings, invalid `status` and `strict`, errors relabelled as notes, 13 kinds of malformed finding and an unknown code. Every node of the reference report, up to eight entries per list, replaced with each of 13 wrong values, from `None` to `NaN`, `2**70`, 5,000-character strings and nested objects. A seeded fuzz of 400 reports with up to six random replacements or deletions each.
- **Oversized** — A sparse 1 GiB file refused within two seconds. A report padded to exactly 4 MiB is read and one byte more is refused, from a file or standard input. An endless standard input is read once with a 4 MiB + 1 byte request. A report with 20,000 findings, 1,000 GPUs, 10,000 connectors and DRM cards, 50,000 hotplug changes, 1 MiB strings and 1,000 boot options of 1 MiB each, at three sizes. Entries past the caps are never examined. Every combination of five widths and four line counts, and option bounds through both the command line and Python.
- **Terminal control** — The payload `ESC ] 0 ; owned BEL`, `ESC [ 2 J`, the C1 CSI byte, CR, backspace, NUL, U+202E, U+200B, U+FEFF, an emoji and DEL appended to every string in the report, and separately to names and messages, where each escape is checked. Control characters in keys, a literal `\x1b` in a name and non-ASCII text through the command line.
- **Privacy** — Serial numbers, UUIDs, a hostname, MAC addresses in two forms, an email address and home folders planted in DMI, EDID, GPU, boot option, finding, renderer and hotplug fields. None appears, and the expected placeholders do. The planted EDID serial in the reference machine never appears. An identifier split by the length bound is dropped. Neither the first 12 digits of the EDID hash nor the tool digest's next 12 appear.
- **Boundaries** — An audit hook sees exactly one open, of the report, during a run from a file and none from standard input. It sees no process, socket or library load. The report file keeps its bytes, inode, mode and modification time. The module's imports are fixed. The copied tables equal the report tool's, and the boot option filter agrees with `hardware.cmdline_tokens()` on 17 tokens. The script runs under `python3 -I -B` from another directory with a minimal environment.

Forty-two deliberate faults, planted one at a time in a scratch copy of the formatter, were run against these tests from a passing baseline. Forty-one failed at least one test. A first round of 40 caught 34. The survivors led to five new or stronger tests: unknown codes with invalid severities, a 12-digit EDID hash prefix (values are cut to 24 characters, so the full hash never appeared), observable connector and GPU caps, and the wrapped-line cap per entry. The remaining survivor removes the `fstat` size check, and the bounded read loop then refuses the same files, so no test can tell them apart. While writing the tests I also fixed three faults in the formatter: hotplug lines printed the EDID hash, a 1 MiB boot option took minutes to filter, and the email pattern would have replaced `video=DP-1:1920x1080@59.94`. The fault list and log are in `out/h01-summary/` in this worktree.

The development host's two saved reports from `out/h01/` in `/home/alice/softwareos-opus-h01` were summarised read-only. Both fail with `gpu-driver-unsupported` and `no-connected-display`, as the JSON does. Each shows the Intel HD 530 on i915 with all 47 firmware files and a Mesa hardware renderer, and the NVIDIA T400 on `nvidia` driving one 1366 × 768 monitor. The older report, made before reports recorded `source`, is labelled as of unrecorded origin with one report problem. This checks the parser on real data. It is not qualification.

`make check` passed 380 Python tests (42 new, with the opt-in live EGL test skipped) and 40 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 38 Rust tests. REUSE lint passed for 242 files. Rust and REUSE ran from the main checkout's private `out/tooling/` at the lowest CPU and I/O priority with a private `TMPDIR`. Logs are in `out/h01-summary/` in this worktree.

## Limitations

- **Not a security boundary.** The consistency checks catch damage and version skew. Anyone who can edit the JSON can forge a consistent report. Keep the JSON with the ISO SHA-256, as the H01 closing steps require.
- **Scrubbing is a pattern match.** It cannot recognise every identifier. An unlabelled serial number in free text, an IP address or a hostname outside a boot option would be shown. Schema 1 reports have no such fields.
- **ASCII only.** Device names with non-ASCII characters show as escapes. That keeps the output safe on any console font.
- **Summary only.** Long lists are cut and only the first ten hotplug changes appear. The JSON remains the evidence.
- **Not run in the image.** No guest, live session or physical console has shown it. Codex's copy of an earlier draft runs in its private guest, and that draft's digest differs from this commit.

## For Codex

- The interface above is what Codex asked for on the board: the Python signature, the line and byte limits and the result for errors. The verdict and exit status come from one table, `EXIT`.
- The proposed installed path is beside the report tool, for example `/usr/lib/softwareos/hardware_summary.py` next to `hardware.py`, both run with `python3 -I -B`. The summary needs no write access and no privileges.
- The tables copied from `tools/hardware.py` must change with it. `Boundary.test_tables_match_the_report_tool` fails until they match.
- Requests: replace the draft copy in `out/h01/` with this commit's file and refresh `out/h01/approved-formatter.sha256`. Decide whether `tools/hardware.py` should use this summary for its default output. That would change the report tool's text, which Codex's integration may rely on.
- I ran no guest and used no slot. Nothing in the lock, image, selector, README, backlog or Makefile changed. `make check` discovers the new tests under `tests/build`.

## State and review

- **State** · Ready for review. Committed locally on `h01/console-summary`, not pushed.
- **Next safe action** · Codex reviews this commit, replaces its draft copy and refreshes the approved digest before using the formatter in a guest.
- **Released** · No guest slot or other resource was reserved. Item 2 of the queue continues on `h01/qualification-checklist`.
- **Reviewer** · Pending.

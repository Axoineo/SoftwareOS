<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Hardware report

[`tools/hardware.py`](../../tools/hardware.py) describes the graphics hardware of a PC and how well SoftwareOS supports it. It only reads. The start screen runs it with `H` and `D`.

## Interface

```sh
# Licensed under GPL-3.0-or-later
python3 -B tools/hardware.py
python3 -B tools/hardware.py --renderer --watch 60 --output out/h01/report.json
python3 -B tools/hardware.py --json --strict
```

[The report](../../tools/hardware.py) uses Python 3.11 or later and its standard library. It prints a summary, or the whole JSON report with `--json`. `--output FILE` also writes the JSON to a new file and refuses an existing one. The exit status is 0 when no finding is an error, 1 otherwise and 2 for invalid options. `--strict` also fails on warnings.

- `--watch SECONDS` (0 to 3600) records connector changes and DRM uevents first, so the rest of the report describes the state after any hotplug. Connect and disconnect a display during the window. `--interval` sets the polling period, from 0.05 to 10 seconds with a default of 0.5.
- `--renderer` asks Mesa through EGL, in a child process, which OpenGL ES renderer each render node provides. It is the only option that uses the GPU.
- `--root DIR` reads an untrusted fixture tree below DIR instead of this machine. `--watch` and `--renderer` describe the running machine, so they are refused with `--root` before anything opens. A fixture report never runs `modinfo`, and it records `"source": "fixture"`.

Schema 1 has `source` (`host` or `fixture`), `kernel`, `system`, `pci`, `gpus`, `drm`, `userspace`, `renderer`, `kernel_log`, `hotplug` and `findings`, plus the tool's own SHA-256. From Python, `collect(root, ...)` returns the report and `summary(report)` the text lines.

## What it records

- **PCI IDs** — For every device: address, class, vendor, device, subsystem IDs, revision, bound driver and module. Display controllers (class 03) also get names from hwdata's `pci.ids`, the boot VGA flag and runtime power state. A controller with no driver gets candidate modules from `modules.alias`.
- **GPU drivers** — The DRM driver, which can differ from the PCI driver (`virtio_gpu` behind `virtio-pci`). Its support for the selected profile is `native` (i915, xe, amdgpu, radeon, nouveau), `virtual`, `basic` (ast, mgag200), `firmware` (simpledrm and similar) or `unsupported` (everything else, including `nvidia` and `vfio-pci`). The report also lists the matching Mesa OpenGL and Vulkan drivers that are installed.
- **Firmware** — `modinfo -F firmware` lists every file the module may request. The report counts, per directory, how many are present in the kernel's search order. That includes `firmware_class.path` and `.zst` or `.xz` compression. It also records firmware versions that the driver publishes in sysfs (amdgpu's `fw_version/` and `vbios_version`), UEFI and its word size, and DMI vendor, product, board and BIOS fields. When the kernel log is readable, it records firmware load and driver probe failures.
- **KMS** — For each GPU: DRM cards, render nodes, connectors and the `modeset` module parameter. Also boot options that affect graphics, and `/proc/fb` framebuffers. Cards without a PCI parent, such as simpledrm, are listed separately.
- **Displays** — Each connector's status, enabled state, DPMS, mode count and first 16 distinct modes. From EDID: manufacturer, product code, name, year, version, size, preferred timing, extension tags and checksum validity.
- **Renderer** — With `--renderer`: each EGL device's render node, EGL vendor and OpenGL ES vendor, renderer and version, or the error that stopped it. Results are matched to GPUs by render node. Mesa's software device is listed separately.
- **Hotplug** — Connector status at the start and end of the watch. DRM uevents with action, device, `HOTPLUG`, connector ID and name, property and sequence number. Each connector change gets its time, field, old value and new value. Watched fields are presence, status, enabled, DPMS, mode count and the redacted EDID hash.

## Findings

Each finding has a fixed severity and category. **unsupported** means hardware or setup outside the selected profile. **problem** means something the workflows need is absent or failing. **missing-evidence** means the report could not observe something, which proves nothing either way. **note** gives context. A test checks that every code below matches the tool.

| Code | Severity | Category | Meaning |
| --- | --- | --- | --- |
| `drm-unavailable` | error | problem | No `/sys/class/drm` |
| `no-display-controller` | error | problem | No PCI class 03 device and no non-firmware DRM device |
| `gpu-no-driver` | error | problem | A display controller has no bound driver. Candidate modules are named. |
| `gpu-probe-failed` | error | problem | The kernel log shows a failed probe for a display controller |
| `gpu-no-kms` | error | problem | A supported driver is bound but created no DRM card |
| `firmware-missing` | error | problem | The module declares firmware and none of it is installed |
| `firmware-load-failed` | error | problem | Firmware load failed on a GPU or without a clear device address. Failures attributed only to other PCI functions remain in the log. |
| `firmware-framebuffer-only` | error | problem | Only simpledrm, efifb or vesafb drives the display |
| `no-connected-display` | error | problem | No connector on a supported card reports a display |
| `software-renderer` | error | problem | With `--renderer`, a native GPU produced no hardware OpenGL ES context |
| `gpu-driver-unsupported` | error | unsupported | The bound driver is not shipped or reviewed for the profile |
| `kms-disabled` | error | unsupported | `nomodeset` or a module's `modeset=0` |
| `mesa-driver-missing` | warning | problem | No Mesa OpenGL driver for a native kernel driver in `/usr/lib/dri` |
| `edid-missing` | warning | problem | A connected display has no EDID |
| `edid-invalid` | warning | problem | Bad header, incomplete block or checksum |
| `kernel-drm-errors` | warning | problem | DRM `*ERROR*` or GPU init failures in the kernel log |
| `service-failed` | warning | problem | A system service failed and the start went on without it. The start picture does not show this. |
| `no-pci-display-controller` | warning | unsupported | DRM devices without a PCI display controller |
| `gpu-basic` | warning | unsupported | Display output without Mesa 3D acceleration |
| `virtual-gpu` | warning | unsupported | Virtual hardware |
| `virtual-machine` | warning | unsupported | A hypervisor is present. This is functional evidence only. |
| `not-uefi` | warning | unsupported | Not booted through UEFI |
| `firmware-unknown` | warning | missing-evidence | `modinfo` is missing or failed |
| `renderer-unavailable` | warning | missing-evidence | The EGL probe could not run or timed out |
| `hotplug-monitor-unavailable` | warning | missing-evidence | No netlink uevents. Only polled state was recorded. |
| `kernel-log-unavailable` | info | missing-evidence | The kernel log is restricted or absent |
| `hotplug-not-observed` | info | missing-evidence | The watch saw no change |
| `render-only` | info | note | A GPU with no connectors, such as a hybrid laptop's discrete GPU |
| `connector-disabled` | info | note | Connected but not enabled by a KMS client |

## Read-only and privacy boundary

- The report reads a fixed set of sysfs and procfs attributes. Each must be a regular file of at most 64 KiB, opened non-blocking, so a FIFO cannot hang it. It never reads `rom`, `config` or `resource` files, and never writes to sysfs. The DRM `status`, `modes` and `edid` attributes return state the kernel has already detected. Only a write to `status` forces a probe.
- Default children: only `modinfo` and a read-only `systemctl list-units --failed`, run from fixed system directories with a minimal environment. The uevent socket joins the kernel multicast group, which needs no privileges, and keeps only messages from port ID 0, the kernel.
- `--renderer` runs the tool again in isolated mode with `MESA_SHADER_CACHE_DISABLE=true` and `__GL_SHADER_DISK_CACHE=0`. It loads userspace drivers, opens the devices EGL enumerates and creates a context briefly. Mesa uses render nodes. The probe performs no modesetting. On the development host the Mesa and NVIDIA cache directories kept their timestamps.
- EDID serial numbers are dropped, both bytes 12–15 and the 0xFF serial descriptor. `redacted_sha256` hashes the base block with those fields and the checksum zeroed, so the same monitor model compares equal. DMI serial, UUID and asset tag are not read. Boot options are reduced to graphics settings, so disk UUIDs and labels are dropped. Only matching kernel log lines are kept.
- **Fixture trust boundary.** Any `--root` that does not resolve to `/` is untrusted data. Only the tool's own bounded readers parse it. `modinfo`, the netlink monitor and the EGL probe never run for it, because they would describe the host instead of the fixture or hand fixture bytes to another parser. `collect()` raises an error if it is given the real renderer or uevent monitor for a fixture. Tests supply fixture-only sources through the `declared`, `monitor` and `probe` arguments.
- A report still names the machine model, BIOS version, monitor model and kernel. Review it before sharing.

## Tested machines

A PC is qualified when it passes every step of the checklist with an image of SoftwareOS. Use the [physical checklist and blank record](qualification.md) to verify the display, hotplug, accelerated application rendering and file workflows on the private test image. Retain the ISO and fixture digests with the evidence. Record the observed hardware limitations below. Do not infer qualification from the development host or a virtual machine.

| Machine | GPU [PCI ID] | Driver | Renderer | Firmware | KMS and displays | Hotplug | Workflows | Result |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Development host, not the profile | Intel HD 530 [8086:1912] | i915 | Mesa iris hardware | 47 of 47 | No display attached | Not exercised | Not run | Parser check |
| Development host, not the profile | NVIDIA T400 [10de:1ff2] | nvidia | NVIDIA | 4 of 4 | One monitor | Not exercised | Not run | Unsupported driver |
| HP ProDesk 600 G3 MT, physical | NVIDIA T400 [10de:1ff2] | nouveau | Mesa NVK hardware | 519 of 519 | One monitor on DP-5 | Passed | Files, windows and switches passed. In the [first run](h01-2026-12-24.md#verdict) the mouse could not close or move windows. | **Qualified** on 25 December 2026, see the [sheet](h01-2026-12-25.md#verdict) |
| HP ProDesk 600 G3 MT, physical | Intel HD 530 [8086:1912] | i915 | Mesa hardware, in the report only | 47 of 47 | No monitor | Not exercised | Not run on this GPU | Report passed |

## Limitations

- **Support is a table, not a test.** `native` means the kernel and Mesa support the family. It does not mean a particular chip works.
- **Firmware counts are per module.** amdgpu declares files for every ASIC, so a partial count is normal. Only total absence is an error. Present files may still be the wrong version for the chip. Versions loaded by the kernel are visible only where the driver publishes them, which is currently amdgpu. The kernel log, which names failed loads, is restricted on the live image.
- **No current mode.** The active mode, refresh rate, VRR, HDR and colour depth need DRM ioctls. Some of those ioctls force a probe, so the report does not use them.
- **Hotplug resolution.** Connector state is the kernel's cached detection. Uevents are timed to the polling interval in which they were read. DP MST hubs and USB-C alternate mode have only a fixture for a connector that appears.
- **Renderer scope.** The EGL probe runs outside the compositor. It shows what Mesa can do with the device, not what an application in the session receives.
- **Fixtures, not hardware.** The fixtures follow kernel sysfs layouts and the development host. The physical runs added nouveau and i915 in one PC. No AMD, xe, MST or hybrid laptop was observed. The VM check uses the CPU hypervisor flag and `/sys/hypervisor`, which can miss some hypervisors.

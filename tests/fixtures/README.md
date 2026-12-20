<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# P01 application fixtures

These small inputs exercise the same save, filter, render and reopen operations in every SoftwareOS test run. All geometry and packets are generated locally. No personal project, network interface, downloaded model or live traffic is needed.

## Generate and verify

Run `make fixtures` at the repository root using Python 3.11 or newer. Each run creates a new `out/p01/run-*/` directory with `scene.py`, `traffic.pcap` and `SHA256SUMS`. Both input digests must match the reviewed values in [generate.py](generate.py). From inside the printed directory run `sha256sum -c SHA256SUMS` before using the files. Keep the original inputs unchanged and save edits under new names.

For a full check, put trusted builds of Blender with CPU Cycles and `--offline-mode` and TShark on PATH. Run as an ordinary user in a disposable development environment.

```sh
# Licensed under GPL-3.0-or-later
make fixtures-verify
```

This creates a fresh set of inputs, runs TShark in offline read mode with name resolution disabled, then runs Blender in offline background mode with factory settings and automatic script execution disabled. The reviewed recipe is passed explicitly. It saves `scene.blend`, reopens it, checks the scene, renders `frame.png` and samples the colors inside all three shapes. The applications run outside ordinary CI. `make check` covers input digests, capture structure, checksums and failure handling with the Python standard library.

## Blender expectations

Frame 1 shows a coral cube with rounded edges on the left, a teal sphere in the center and a gold cone on the right. The floor, two area lights and orthographic camera bring the scene to seven objects. There are no external textures or linked projects. The recipe fixes the camera and materials, one CPU render thread, 32 Cycles samples, seed 42 and a 480 by 270 RGB PNG. Adaptive sampling and denoising are off.

For A01, open the generated project, render frame 1 and save a copy. Close Blender and reopen the copy. Verify the seven objects, camera, colors, resolution and frame. For same-boot persistence tests record a deliberate change to the copy and verify it after running Wireshark.

Record the input hashes, Blender build, renderer and output hashes for each comparison. The recipe is the stable input. Blender project metadata, floating-point results and PNG bytes can vary between builds or machines. The recipe suppresses filename and date stamps. Review any output metadata before sharing.

## Wireshark expectations

The [capture generator](capture.py) writes a 268-byte classic pcap file containing three Ethernet II frames. The two endpoints use locally administered MAC addresses and documentation IPv4 addresses. Each frame carries UDP with valid IP and UDP checksums. Time starts at 2026-01-01 00:00:00 UTC.

| Frame | Relative time | Source | Destination | Bytes | ASCII payload |
| --- | --- | --- | --- | --- | --- |
| 1 | 0 ms | 192.0.2.1:49152 | 192.0.2.2:49153 | 66 | SoftwareOS P01 request 1 |
| 2 | 125 ms | 192.0.2.2:49153 | 192.0.2.1:49152 | 64 | SoftwareOS P01 reply 1 |
| 3 | 250 ms | 192.0.2.1:49152 | 192.0.2.2:49153 | 66 | SoftwareOS P01 request 2 |

For A02, open `traffic.pcap` offline. Applying the display filter `udp.dstport == 49153` must leave frames 1 and 3. Clear the filter, save all packets to a new file, reopen it and check the same three payloads and two matches. A save can change capture metadata such as the snapshot length. Check frame data and timestamps after saving. The pinned file digest applies to the generated input. No capture permissions are needed.

## Provenance and redistribution

Copyright © 2026 Axoineo. The original recipe, generator and synthetic test data are available under [GPL-3.0-or-later](../../LICENSE). When sharing the original fixtures or derivatives, retain attribution, identify changes and include the license and corresponding editable inputs and generator scripts. Keep the [documentation license](../../LICENSES/CC-BY-4.0.txt) with this guide. The fixtures use no project branding or third-party models. Blender, TShark and their dependencies retain their [own terms](../../THIRD_PARTY_LICENSES.md). Review additional content separately before sharing modified outputs.

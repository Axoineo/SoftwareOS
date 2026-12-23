# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Build the private H01 image with P01 data for the reference workflow tests."""

import os
import sys

import generate

sys.path.insert(0, str(generate.ROOT / "build"))
import image


def verified_inputs():
    folder = generate.generate(generate.ROOT / "out/p01")
    print(f"Checking P01 inputs in {folder}", flush=True)
    generate.verify(folder)
    # Do not copy scripts, user settings, output paths or arbitrary directories.
    return {name: (folder / name).read_bytes() for name in ("scene.blend", "traffic.pcap")}


if __name__ == "__main__":
    if os.geteuid() == 0:
        sys.exit("Run as an ordinary user on a disposable Arch worker")
    os.umask(0o022)
    image.build(image.resolve(), test_inputs=verified_inputs())

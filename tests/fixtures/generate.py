# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Generate the private P01 inputs and optionally exercise the actual readers."""

import argparse
import hashlib
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

from capture import capture

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DIGESTS = {
    "traffic.pcap": "0436ad5b7817063a737e306d95d102a89ec877e22822c5d75851bf47aa45d193",
    "scene.py": "0f8a08ff85626a287352337883841e667b9cbe22ccaab2311ff427497e26b4c5",
}


def generate(base):
    inputs = {"traffic.pcap": capture(), "scene.py": (HERE / "scene.py").read_bytes()}
    for name, data in inputs.items():
        if hashlib.sha256(data).hexdigest() != DIGESTS[name]:
            raise ValueError(f"{name} differs from the reviewed P01 digest")
    base.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="run-", dir=base))
    for name, data in inputs.items():
        (folder / name).write_bytes(data)
    (folder / "SHA256SUMS").write_text(
        "".join(f"{digest}  {name}\n" for name, digest in DIGESTS.items()), encoding="ascii"
    )
    return folder


def verify_capture(folder, env):
    reader = ["tshark", "-n", "-r", "traffic.pcap", "-o", "ip.check_checksum:TRUE",
              "-o", "udp.check_checksum:TRUE"]
    for expression, expected in [
        ("frame", ["1", "2", "3"]),
        ("ip.checksum.status == 1 && udp.checksum.status == 1", ["1", "2", "3"]),
        ("udp.dstport == 49153", ["1", "3"]),
    ]:
        output = subprocess.check_output(
            [*reader, "-Y", expression, "-T", "fields", "-e", "frame.number"],
            cwd=folder, env=env, text=True, timeout=30,
        )
        if output.splitlines() != expected:
            raise ValueError(f"TShark returned unexpected frames for {expression!r}")
    print("TShark verified 3 frames, IPv4 and UDP checksums, and filter matches 1 and 3", flush=True)


def verify_scene(folder, env):
    subprocess.run(
        ["blender", "--background", "-noaudio", "--offline-mode", "--factory-startup", "--disable-autoexec",
         "--python-exit-code", "1", "--python", "scene.py"],
        cwd=folder, env=dict(env, ALSOFT_DRIVERS="null"), check=True, timeout=180,
    )
    if not (folder / "scene.blend").stat().st_size:
        raise ValueError("Blender produced an empty project")
    with (folder / "frame.png").open("rb") as image:
        header = image.read(24)
    if header != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + struct.pack(">II", 480, 270):
        raise ValueError("Expected a 480 by 270 PNG render")


def verify(folder):
    with tempfile.TemporaryDirectory(dir=folder) as home:
        env = dict(os.environ, HOME=home, XDG_CONFIG_HOME=home, XDG_CACHE_HOME=home,
                   XDG_DATA_HOME=home, WIRESHARK_CONFIG_DIR=home)
        verify_capture(folder, env)
        verify_scene(folder, env)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="also run TShark and Blender")
    args = parser.parse_args()
    folder = generate(ROOT / "out/p01")
    print(f"P01 inputs in {folder}", flush=True)
    if args.verify:
        verify(folder)
        print("P01 application checks passed")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"P01 failed: {error}")

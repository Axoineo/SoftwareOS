# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""A01 example. Save and reopen a P01 project and render it in graphical Blender."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time

import apps

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
sys.path.insert(0, str(FIXTURES))
from generate import DIGESTS  # noqa: E402

STARTUP = "/usr/share/blender/5.3/scripts/startup/softwareos_a01.py"
PROJECT = "/home/live/a01.blend"
FRAME = "/home/live/frame.png"
REPORT = "/home/live/a01.json"
SAVED = "/home/live/saved.json"
PREVIEW = "/home/live/preview.png"
OBJECTS = ["Camera", "Coral cube", "Fill", "Floor", "Gold cone", "Key", "Teal sphere"]


def inputs():
    recipe = (FIXTURES / "scene.py").read_bytes()
    if hashlib.sha256(recipe).hexdigest() != DIGESTS["scene.py"]:
        raise ValueError("scene recipe differs from the reviewed P01 digest")
    script = Path(__file__).with_name("blender_guest.py").read_bytes()
    return {"/srv/a01/scene.py": recipe, STARTUP: script}


def read_report(data, hashes):
    result = json.loads(data)
    if not isinstance(result, dict):
        raise ValueError("expected a guest report")
    if "error" in result:
        raise RuntimeError(result["error"])
    if type(result.get("pid")) is not int or result["pid"] <= 1:
        raise ValueError("missing process ID")
    for key in hashes:
        if not isinstance(result.get(key), str) or not re.fullmatch("[0-9a-f]{64}", result[key]):
            raise ValueError(f"missing {key}")
    return result


def saved(data):
    return read_report(data, ("project_sha256", "preview_sha256"))


def evidence(data):
    result = read_report(data, ("project_sha256", "frame_sha256"))
    expected = {"uid": 1000, "project": PROJECT, "objects": OBJECTS,
                "engine": "CYCLES", "device": "CPU"}
    for key, value in expected.items():
        if result.get(key) != value:
            raise ValueError(f"unexpected {key} in the reopened project")
    for key in ("version", "backend", "renderer", "vendor"):
        if not isinstance(result.get(key), str) or not result[key].strip():
            raise ValueError(f"missing {key}")
    return result


def verify(data, digest):
    if not data or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("saved file differs from the guest-verified file")
    return digest


def launch(monitor, folder):
    folder.mkdir()
    apps.select(monitor, folder, "Blender")


def close(monitor, folder, timeout):
    apps.screen(monitor, folder, "workspace", ["blender", "render", "animation"], timeout)
    apps.press(monitor, "ctrl", "q")
    try:
        apps.returned(monitor, folder, "Blender", timeout // 10)
    except TimeoutError:
        # Without a Vulkan device Blender opens a message. The project usually replaces it, but
        # after a slow start it comes later and takes the key. Escape closes it.
        apps.press(monitor, "esc")
        apps.press(monitor, "ctrl", "q")
        apps.returned(monitor, folder, "Blender")


def create(monitor, folder, disk, timeout):
    if any(apps.present(disk, path) for path in (PROJECT, FRAME, REPORT, PREVIEW, SAVED)):
        raise RuntimeError("A01 needs fresh output paths")
    launch(monitor, folder)
    apps.screen(monitor, folder, "save-dialog", ["blender file view", "scene.blend", "cancel"], timeout)
    # The QEMU virtual mouse uses absolute coordinates. Blender routes Enter
    # to the editor under the pointer, which labwc starts outside this window.
    apps.selector.request(monitor, "input-send-event", events=[
        {"type": "abs", "data": {"axis": axis, "value": 16384}} for axis in ("x", "y")
    ])
    time.sleep(0.5)
    apps.press(monitor, "ret")
    time.sleep(2)
    apps.screen(monitor, folder, "submitted", ["blender", "render"], 45,
                reject=("blender file view",))
    first = apps.read_back(disk, folder, SAVED, saved, timeout)
    close(monitor, folder, timeout)
    apps.read_back(disk, folder, PROJECT, lambda data: verify(data, first["project_sha256"]), 60)
    apps.read_back(disk, folder, PREVIEW, lambda data: verify(data, first["preview_sha256"]), 60)
    return first


def reopen(monitor, folder, disk, timeout, first, report=REPORT, frame=FRAME):
    if apps.present(disk, frame) or apps.present(disk, report):
        raise RuntimeError("A01 needs a fresh render")
    launch(monitor, folder)
    result = apps.read_back(disk, folder, report, evidence, timeout)
    if result["pid"] == first["pid"] or result["project_sha256"] != first["project_sha256"]:
        raise RuntimeError("expected the saved copy in a new process")
    close(monitor, folder, timeout)
    apps.read_back(disk, folder, frame, lambda data: verify(data, result["frame_sha256"]), 60)
    return result


def workflow(monitor, folder, disk, timeout):
    apps.handshake(monitor)
    first = create(monitor, folder / "create", disk, timeout)
    result = reopen(monitor, folder / "reopen", disk, timeout, first)
    return {"saved": first, "blender": result}


def run():
    overlay = inputs()
    apps.run("a01", "SOSA01", overlay, workflow,
             {"inputs": {path: hashlib.sha256(data).hexdigest() for path, data in overlay.items()}})
    print("Blender saved, reopened and rendered the P01 scene with Cycles CPU")


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        run()
    except (KeyError, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(f"Blender VM failed: {error}")

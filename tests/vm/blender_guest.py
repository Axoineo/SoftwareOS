# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""A01 test-only Blender startup module on a disposable guest overlay."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import signal
import traceback

import bpy
import gpu

HOME = Path("/home/live")
ORIGINAL = HOME / "scene.blend"
PROJECT = HOME / "a01.blend"
FRAME = HOME / "frame.png"
PREVIEW = HOME / "preview.png"
SAVED = HOME / "saved.json"
REPORT = HOME / "a01.json"
SWITCHING = Path("/srv/a01/recovery-test").is_file()
CRASH = HOME / "interrupted.json"
if SWITCHING:
    # Never overwrite an earlier run's evidence. A gap will fail the host check.
    index = 1 + len(list(HOME.glob("render-*.json")))
    REPORT = HOME / f"render-{index:02d}.json"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def record(path, **evidence):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(dict(evidence, pid=os.getpid()), indent=2))
    temporary.replace(path)
    os.sync()


def schedule(step):
    # File loads replace the UI context. Resolve it again in each timer.
    def execute():
        try:
            return step()
        except Exception:
            record(REPORT if SAVED.exists() else SAVED, error=traceback.format_exc())
            return None
    bpy.app.timers.register(execute, first_interval=1, persistent=True)


def start():
    if os.getuid() != 1000 or bpy.app.background or not os.getenv("WAYLAND_DISPLAY"):
        raise RuntimeError("expected a live Wayland user session")
    if FRAME.exists() or REPORT.exists():
        raise FileExistsError("A01 needs a fresh render")
    if SAVED.exists():
        saved = json.loads(SAVED.read_text())
        if saved["pid"] == os.getpid() or saved["project_sha256"] != digest(PROJECT):
            raise RuntimeError("expected the saved copy in a new process")
        load(PROJECT)
    else:
        if any(path.exists() for path in (ORIGINAL, PROJECT, PREVIEW)):
            raise FileExistsError("A01 needs a fresh overlay")
        bpy.ops.wm.read_factory_settings(use_empty=True)
        schedule(create)


def create():
    with bpy.context.temp_override(window=bpy.context.window_manager.windows[0]):
        runpy.run_path("/srv/a01/scene.py")["build"]()
        result = bpy.ops.wm.save_as_mainfile(filepath=str(ORIGINAL), relative_remap=False)
    if "FINISHED" not in result:
        raise RuntimeError(f"could not create P01 project {result}")
    load(ORIGINAL)


def load(path):
    result = bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
    if "FINISHED" not in result:
        raise RuntimeError(f"project failed to reopen {result}")
    schedule(render)


def saved_copy():
    if not PROJECT.exists() or bpy.data.filepath != str(PROJECT):
        return 0.5
    record(SAVED, project_sha256=digest(PROJECT), preview_sha256=digest(PREVIEW))


def render():
    scene = bpy.context.scene
    path = PROJECT if SAVED.exists() else ORIGINAL
    if (bpy.data.filepath != str(path) or scene.name != "SoftwareOS P01"
            or scene.camera.name != "Camera" or scene.render.filepath != "//frame.png"
            or scene.render.engine != "CYCLES" or scene.cycles.device != "CPU"
            or scene.frame_current != 1 or scene.cycles.samples != 32 or scene.cycles.seed != 42):
        raise RuntimeError("reopened project differs from P01")
    if SWITCHING and path == PROJECT and not CRASH.exists():
        # One ungraceful exit of this instrumented guest process after the load.
        record(CRASH, project_sha256=digest(PROJECT))
        os.kill(os.getpid(), signal.SIGKILL)
        return
    if FRAME.exists() or "FINISHED" not in bpy.ops.render.render(write_still=True):
        raise RuntimeError("expected a fresh render")
    if path == ORIGINAL:
        FRAME.rename(PREVIEW)
        with bpy.context.temp_override(window=bpy.context.window_manager.windows[0]):
            result = bpy.ops.wm.save_as_mainfile("INVOKE_DEFAULT", filepath=str(PROJECT))
        if "RUNNING_MODAL" not in result:
            raise RuntimeError(f"Save As dialog failed {result}")
        schedule(saved_copy)
        return

    verify = runpy.run_path("/srv/a01/scene.py")["verify_colors"]
    verify(PREVIEW)
    verify(FRAME)
    frame = REPORT.with_suffix(".png") if SWITCHING else FRAME
    if SWITCHING:
        if frame.exists():
            raise FileExistsError(frame)
        FRAME.rename(frame)
    record(REPORT, uid=os.getuid(), version=bpy.app.version_string, project=bpy.data.filepath,
           objects=sorted(scene.objects.keys()), engine=scene.render.engine,
           device=scene.cycles.device, backend=gpu.platform.backend_type_get(),
           renderer=gpu.platform.renderer_get(), vendor=gpu.platform.vendor_get(),
           project_sha256=digest(PROJECT), frame_sha256=digest(frame))


def register():
    schedule(start)


def unregister():
    pass

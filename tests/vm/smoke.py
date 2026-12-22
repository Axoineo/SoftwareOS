# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""I01. Exercise a reviewed pair across 20 switches and one extra interrupted launch."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import tomllib

import apps
import workloads

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "SoftwareOS/tools"))
import applications  # noqa: E402

PROFILE = ROOT / "profiles/live/applications.toml"
SWITCHES = 20
UNIT = b"""[Service]
User=live
NoNewPrivileges=yes
ExecStart=/usr/bin/python3 -B /srv/i01/observe_guest.py
"""


def select_pair(installed, requested, registry):
    ids = requested or installed
    if len(ids) != 2 or len(set(ids)) != 2:
        raise ValueError("choose two distinct application IDs with SMOKE_APPS")
    for key in ids:
        if key not in installed or key not in registry:
            raise ValueError(f"need an installed, reviewed guest workflow for {key}")
    pair = tuple(registry[key] for key in ids)
    if not callable(getattr(pair[0], "interrupt", None)):
        raise ValueError("the first workflow must support an interrupted launch")
    return pair


def inputs(pair):
    overlay = {
        "/etc/systemd/system/multi-user.target.d/i01.conf":
            b"[Unit]\nWants=softwareos-observe.service\n",
        "/etc/systemd/system/softwareos-observe.service": UNIT,
        "/srv/i01/observe_guest.py": Path(__file__).with_name("observe_guest.py").read_bytes(),
        "/srv/i01/bench.py": (ROOT / "tools/bench.py").read_bytes(),
    }
    for driver in pair:
        additions = driver.inputs()
        if overlay.keys() & additions.keys():
            raise ValueError("duplicate overlay input")
        overlay.update(additions)
    return overlay


def observation(data):
    record = json.loads(data)
    if "error" in record:
        raise RuntimeError(record["error"])
    returned = record["returned"]
    if (not record["boot_id"] or not record["active"] or record["scope_removed"] is not True
            or returned["status"] != "passed" or returned["sample_count"] != 1
            or len(returned["samples"]) != 1):
        raise RuntimeError("incomplete session or return sample")
    return record


def checkpoint(disk, folder, sequence):
    record = apps.read_back(disk, folder, f"/home/live/scope-{sequence:02d}.json", observation, 90)
    report = record["returned"]
    (folder / "benchmark.json").write_text(json.dumps(report, indent=2) + "\n")
    metrics = report["samples"][0]["metrics"]
    return {"boot_id": record["boot_id"], "selector_pid": report["target_pid"],
            "selector_start_ticks": record["selector_start_ticks"],
            "peak_sampled_scope_bytes": max(s["scope_memory_bytes"] for s in record["active"]),
            "selector_unavailable_mib": metrics["unavailable_mib"],
            "selector_cpu_busy_pct": metrics["cpu_busy_pct"], "gpu_mib": metrics["gpu_max_used_vram_mib"]}


def exercise(pair, monitor, folder, disk, timeout):
    apps.handshake(monitor)
    initial, visits, launches = {}, {}, []
    identity = None

    def launch(driver, interrupt=False):
        nonlocal identity
        key = driver.app_id
        sequence = len(launches) + 1
        stage = folder / f"{sequence:02d}-{key}"
        stage.mkdir()
        print(f"Launch {sequence} {key} in {stage.name}", flush=True)
        started = time.monotonic()
        if interrupt:
            result = driver.interrupt(monitor, stage, disk, timeout, initial[key])
        elif key not in initial:
            result = initial[key] = driver.first(monitor, stage, disk, timeout)
            visits[key] = 1
        else:
            result = driver.revisit(monitor, stage, disk, timeout, initial[key], visits[key])
            visits[key] += 1
        elapsed = time.monotonic() - started
        sample = checkpoint(disk, stage, sequence)
        current = (sample["boot_id"], sample["selector_pid"], sample["selector_start_ticks"])
        if identity is not None and identity != current:
            raise RuntimeError("guest rebooted or selector restarted")
        identity = current
        checked = {d.app_id: d.verify(disk, stage, initial[d.app_id])
                   for d in pair if d.app_id in initial}
        launches.append({"id": key, "interrupted": interrupt, "workflow_seconds": round(elapsed, 3),
                         "verified_files": checked, "result": result, **sample})
        (stage / "result.json").write_text(json.dumps(launches[-1], indent=2) + "\n")
        print(f"Verified {stage.name} and selector recovery", flush=True)

    for index in range(SWITCHES + 1):
        if index == 2:
            launch(pair[0], interrupt=True)
        launch(pair[index % 2])
    return {"switches": SWITCHES, "successful_launches": sum(visits.values()), "launches": launches}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    menu, _ = applications.configuration(PROFILE)
    installed = tomllib.loads(PROFILE.read_text())["applications"]
    pair = select_pair(installed, os.getenv("SMOKE_APPS", "").split(), workloads.REVIEWED)
    overlay = inputs(pair)
    report = {"applications": [menu[d.app_id] for d in pair],
              "profile_sha256": hashlib.sha256(PROFILE.read_bytes()).hexdigest(),
              "inputs": {path: hashlib.sha256(data).hexdigest() for path, data in overlay.items()}}
    apps.run("i01", "SOSI01", overlay, lambda *args: exercise(pair, *args), report, journal=False)
    print("I01 passed 20 switches, interrupted launch, file integrity and selector recovery")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(f"I01 failed: {error}")

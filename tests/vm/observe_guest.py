# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Collect one observation per application scope as the guest's live user."""
import json
import os
from pathlib import Path
import tempfile
import time

import bench

HOME = Path("/home/live")
GROUPS = Path("/sys/fs/cgroup/user.slice")
BOOT = Path("/proc/sys/kernel/random/boot_id")


def publish(sequence, data):
    path = HOME / f"scope-{sequence:02d}.json"
    if path.exists():
        raise FileExistsError(path)
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(data, allow_nan=False))
    pending.replace(path)
    os.sync()


def selector():
    for process in Path("/proc").glob("[0-9]*"):
        try:
            if (process / "exe").readlink() == Path("/usr/bin/softwareos-selector"):
                return process
        except OSError:
            continue
    raise RuntimeError("live selector disappeared")


def observe(scope):
    target = selector()
    start = bench.identity(target)
    started = time.monotonic()
    samples = []
    while scope.exists():
        try:
            current = int((scope / "memory.current").read_text())
        except FileNotFoundError:
            break
        ticks, metrics = bench.snapshot(target, start)
        samples.append({"elapsed_s": time.monotonic() - started, "cpu_ticks": ticks,
                        "scope_memory_bytes": current, "metrics": metrics})
        time.sleep(1)
    if not samples or scope.exists():
        raise RuntimeError("no samples or application scope still present")
    # Run the unmodified Q01 sampler for one interval at the selector.
    os.environ.update(BENCH_PID=target.name, BENCH_SETTLE="0", BENCH_SAMPLES="1")
    with tempfile.TemporaryDirectory(dir=HOME) as folder:
        bench.ROOT = Path(folder)
        bench.main()
        report, = bench.ROOT.glob("out/q01/run-*/report.json")
        returned = json.loads(report.read_text())
    if bench.identity(target) != start or scope.exists():
        raise RuntimeError("selector or session changed during return measurement")
    return {"boot_id": BOOT.read_text().strip(), "selector_start_ticks": start,
            "scope": str(scope), "scope_removed": True, "active": samples, "returned": returned}


def main():
    if os.getuid() != 1000:
        raise RuntimeError("expected an unprivileged guest observer")
    sequence = 1
    while True:
        scopes = list(GROUPS.rglob("softwareos-app.scope"))
        if not scopes:
            time.sleep(0.3)
            continue
        try:
            scope, = scopes
            data = observe(scope)
        except Exception as error:
            publish(sequence, {"error": repr(error)})
            raise
        publish(sequence, data)
        sequence += 1


if __name__ == "__main__":
    main()

# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Archive a verified development ISO and its matching I01 and Q02 results locally."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile

import boot
import hardening
import smoke


def review(report, safety, checksum):
    for data in (report, safety):
        if data["status"] != "passed" or data["iso_sha256"] != checksum:
            raise ValueError("need passing results on the same ISO")
    scenarios = safety["scenarios"]
    if any(scenarios[name]["problems"] != [] for name in ("live", *hardening.RECOVERY)):
        raise ValueError("hardening check failed")
    ids = [app["id"] for app in report["applications"]]
    if len(ids) != 2 or len(set(ids)) != 2:
        raise ValueError("expected two distinct applications")
    rows = report["launches"]
    if (report["switches"] != smoke.SWITCHES or report["successful_launches"] != smoke.SWITCHES + 1
            or len(rows) != smoke.SWITCHES + 2):
        raise ValueError("incomplete switching run")
    identity = set()
    saved = {}
    expected = [ids[i % 2] for i in range(smoke.SWITCHES + 1)]
    expected.insert(2, ids[0])  # The interrupted attempt is extra.
    for i, (key, row) in enumerate(zip(expected, rows, strict=True)):
        if row["id"] != key or row["interrupted"] is not (i == 2):
            raise ValueError("incorrect launch or recovery order")
        identity.add((row["boot_id"], row["selector_pid"], row["selector_start_ticks"]))
        if i < 2:
            digest = row["verified_files"][key]
            if not re.fullmatch("[0-9a-f]{64}", digest):
                raise ValueError("invalid saved digest")
            saved[key] = digest
        if row["verified_files"] != saved:
            raise ValueError("saved work missing or changed")
    if len(identity) != 1:
        raise ValueError("run spans multiple boots or selectors")


def archive(iso, checksum, run, hardening_run):
    report = json.loads((run / "report.json").read_text())
    safety = json.loads((hardening_run / "report.json").read_text())
    review(report, safety, checksum)
    if report["profile_sha256"] != boot.digest(smoke.PROFILE):
        raise ValueError("live profile changed since the run")
    lock = iso.parent / "arch-x86_64.json"
    if lock.read_bytes() != (smoke.ROOT / "locks" / lock.name).read_bytes():
        raise ValueError("image lock differs from checkout")
    if not re.fullmatch(r"[A-Za-z0-9._-]+\.iso", iso.name):
        raise ValueError("expected a simple ISO filename")
    files = {iso.name: iso, lock.name: lock, "applications.toml": smoke.PROFILE,
             "pkglist.x86_64.txt": iso.parent / "pkglist.x86_64.txt",
             "hardening.json": hardening_run / "report.json", "report.json": run / "report.json",
             "command.txt": run / "command.txt"}
    for i, row in enumerate(report["launches"], 1):
        if not re.fullmatch("[a-z][a-z0-9_-]{0,63}", row["id"]):
            raise ValueError("invalid application ID")
        stage = run / f"{i:02d}-{row['id']}"
        if stage.is_symlink():
            raise ValueError("unexpected symlink for launch evidence")
        scope = stage / f"scope-{i:02d}.json"
        data = smoke.observation(scope.read_bytes())
        if (data["boot_id"] != row["boot_id"] or data["returned"]["target_pid"] != row["selector_pid"]
                or data["selector_start_ticks"] != row["selector_start_ticks"]
                or json.loads((stage / "benchmark.json").read_text()) != data["returned"]
                or json.loads((stage / "result.json").read_text()) != row):
            raise ValueError(f"evidence mismatch for {stage.name}")
        recovered = {boot.digest(path) for path in stage.iterdir()
                     if not path.is_symlink() and path.is_file()}
        if not set(row["verified_files"].values()) <= recovered:
            raise ValueError(f"missing or changed saved file in {stage.name}")
        for path in stage.rglob("*"):
            if path.is_symlink():
                raise ValueError("unexpected symlink in evidence")
            if path.is_file():
                files[str(path.relative_to(run))] = path
    # Exclude the mutable guest disk, firmware and monitor socket. Publish nothing.
    base = smoke.ROOT / "out/i01"
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base) as temporary:
        folder = Path(temporary) / "bundle"
        folder.mkdir(mode=0o700)
        hashes = []
        for name, source in sorted(files.items()):
            dest = folder / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            if source.is_symlink() or not source.is_file():
                raise ValueError(f"expected a regular file for {source.name}")
            shutil.copyfile(source, dest)
            hashes.append(f"{boot.digest(dest)}  {name}\n")
        boot.verify_iso(folder / iso.name, checksum)
        (folder / "SHA256SUMS").write_text("".join(hashes))
        target = base / f"candidate-{Path(temporary).name}"
        folder.rename(target)
        return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("hardening_run", type=Path)
    args = parser.parse_args()
    try:
        print(archive(Path(os.environ["ISO"]), os.environ["ISO_SHA256"], args.run, args.hardening_run))
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        sys.exit(f"Candidate archive failed: {error}")

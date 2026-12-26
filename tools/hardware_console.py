# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Fixed, unprivileged H01 actions. The selector displays the returned plain text."""
import json
import os
from pathlib import Path
import sys
import tempfile

RUNTIME = Path("/run/user/1000")
WIDTH = 72  # The selector shows no longer lines.


def save(report, directory, watch):
    """Keep only the last report for each action in the private session runtime."""
    stat = directory.lstat()
    if directory.is_symlink() or stat.st_uid != os.getuid() or stat.st_mode & 0o077:
        raise PermissionError("expected a private user runtime directory")
    target = directory / ("softwareos-display.json" if watch else "softwareos-hardware.json")
    with tempfile.NamedTemporaryFile(dir=directory, mode="w", delete=False) as stream:
        temp = Path(stream.name)
        try:
            json.dump(report, stream, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)
    return target.name


def collect(hardware, watch):
    monitor, reason = hardware.open_monitor() if watch else (None, None)
    try:
        return hardware.collect(watch_s=60 if watch else 0, monitor=monitor,
                                monitor_reason=reason, probe=hardware.renderer)
    finally:
        if monitor:
            monitor.close()


def main():
    if os.getuid() != 1000 or os.geteuid() != 1000 or sys.argv[1:] not in (["report"], ["watch"]):
        sys.exit("Expected a local hardware report request")
    # Isolated Python does not import user modules or search the current directory.
    sys.path.insert(0, "/usr/lib/softwareos")
    import hardware
    import hardware_summary

    watch = sys.argv[1] == "watch"
    report = collect(hardware, watch)
    _, lines = hardware_summary.summarize(report, WIDTH, lines=144)
    print(*lines, sep="\n")
    try:
        name = save(report, RUNTIME, watch)
    except (OSError, ValueError):
        copy = "not saved. Photograph this screen."
    else:
        copy = str(RUNTIME / name)
    print(*hardware_summary.layout([("Session copy", copy, 1)], WIDTH, 1))


if __name__ == "__main__":
    main()

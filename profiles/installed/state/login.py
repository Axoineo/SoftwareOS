#!/usr/bin/python3 -IB
# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""PAM login shell. Translate the unprivileged store's session view into selector hints."""
import os
from pathlib import Path
import re
import sys

NOTICES = {
    "read-only": "Preferences are read-only. Changes last for this session.",
    "storage-full": "Storage full. Free space to save preferences.",
    "newer-schema": "Newer preferences detected. Saved settings will be preserved.",
    "unsafe": "Unsafe preference storage. Check ownership and permissions.",
    "busy": "Preferences busy. Using available settings.",
}


def hints(result, catalog):
    settings = result["preferences"]
    order = settings["values"].get("selector.order")
    # Bound the environment to IDs present in the read-only catalog.
    pins = sorted(key for key in catalog if re.fullmatch("[a-z][a-z0-9_-]{0,63}", key)
                  and settings["applications"].get(key, {}).get("pinned") is True)
    status = result["status"]
    notice = "" if status == "ok" else NOTICES.get(status, "Could not save preferences.")
    if "quarantined" in result["actions"]:
        notice = ("Damaged preferences kept for recovery. " + notice).strip()
    return {"SOFTWAREOS_ORDER": "name" if order == "name" else "catalog",
            "SOFTWAREOS_PINS": " ".join(pins), "SOFTWAREOS_NOTICE": notice}


def main():
    if os.getuid() != 1000 or os.geteuid() != 1000 or os.ttyname(0) != "/dev/tty1":
        sys.exit("Local user login required")
    sys.path.insert(0, "/usr/lib/softwareos/state")
    import preferences
    try:
        outcome = preferences.Store().ensure()
    except preferences.StateError as exc:
        outcome = preferences.result(exc.code, str(exc), preferences.view(preferences.empty()))
    catalog = Path("/usr/share/softwareos/catalog")
    os.environ.update(hints(outcome, (path.stem for path in catalog.glob("*.toml"))))
    os.execv("/usr/bin/softwareos-selector", ["softwareos-selector"])


if __name__ == "__main__":
    main()

# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Validate reviewed schema 1 manifests and select a live image's application menu."""
import json
from pathlib import Path
import re
import tomllib

CATALOG = Path(__file__).resolve().parents[1] / "catalog"


def check_fixture(m):
    def matches(pattern, value):
        return isinstance(value, str) and re.fullmatch(pattern, value)

    if set(m) != set("schema id name packages executable args display profile".split()):
        raise ValueError("unexpected or missing fields")
    if type(m["schema"]) is not int or m["schema"] != 1:
        raise ValueError("unsupported schema")
    for key in ("id", "profile"):
        if not matches(r"[a-z][a-z0-9_-]{0,63}", m[key]):
            raise ValueError(f"invalid {key}")
    if not matches(r"[A-Za-z0-9][A-Za-z0-9 ._+()-]{0,62}", m["name"]) or m["display"] != "wayland":
        raise ValueError("invalid name or display")
    packages = m["packages"]
    if (not isinstance(packages, list) or not packages
            or not all(matches(r"[a-z0-9][a-z0-9@._+-]*", p) for p in packages)
            or len(set(packages)) != len(packages)):
        raise ValueError("invalid package list")
    if m["executable"] != "/usr/bin/" + m["id"] or m["args"] != []:
        raise ValueError("invalid command")
    return m["id"]


def reviewed(directory=CATALOG):
    apps = {}
    for path in sorted(directory.glob("*.toml")):
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 16384:
            raise ValueError(f"invalid catalog file {path}")
        app = tomllib.loads(path.read_text(encoding="utf-8"))
        key = check_fixture(app)
        if path.name != key + ".toml" or key in apps:
            raise ValueError(f"duplicate or mismatched ID in {path}")
        apps[key] = app
    if not apps:
        raise ValueError("empty catalog")
    return apps


def selected(profile, directory=CATALOG):
    apps = reviewed(directory)
    config = tomllib.loads(profile.read_text(encoding="utf-8"))
    ids = config.get("applications")
    if (set(config) != {"applications"} or not isinstance(ids, list) or not ids
            or not all(isinstance(key, str) and key in apps for key in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError("expected a nonempty list of unique reviewed application IDs")
    return [directory / (key + ".toml") for key in sorted(ids)]


if __name__ == "__main__":
    # The accepted fields use printable ASCII. Quote every literal, including packages.
    print("static APPLICATIONS: &[Application] = &[")
    for app in reviewed().values():
        print("Application {")
        for key in ("id", "name", "executable", "profile", "packages"):
            prefix = "&" if key == "packages" else ""
            print(f"{key}: {prefix}{json.dumps(app[key])},")
        print("},")
    print("];")

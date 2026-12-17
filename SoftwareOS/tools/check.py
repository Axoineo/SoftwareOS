# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Dependency and fixture checks for the planning kit. No system changes."""
import graphlib
import json
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def require(value, message):
    if not value:
        raise ValueError(message)

def check_graph(tasks):
    index = {t["id"]: t for t in tasks}
    require(tasks and len(index) == len(tasks), "empty backlog or duplicate ID")
    for key, t in index.items():
        require(re.fullmatch(r"[A-Z][0-9]{2}", key), "bad ID")
        require(t["status"] in {"todo","active","blocked","done"}, key)
        require(all(t[x] for x in ("owner","work","acceptance","title")), key)
        require(set(t["depends_on"]) <= index.keys(), "missing dependency "+key)
    list(graphlib.TopologicalSorter({k:v["depends_on"] for k,v in index.items()}).static_order())
    ready = []
    for key,t in index.items():
        eligible = all(index[d]["status"]=="done" for d in t["depends_on"])
        if t["status"] in {"active","done"}:
            require(eligible, "premature start "+key)
        if eligible and t["status"]=="todo":
            ready.append(key)
    return ready

def check_fixture(m):
    require(set(m)==set("schema id name packages executable args display profile".split()), "fields")
    require(type(m["schema"]) is int and m["schema"]==1, "version")
    app=m["id"]
    profiles={"blender":("graphics",["blender"]), "wireshark":("offline-analysis",["wireshark-qt","wireshark-cli"])}
    require(app in profiles and (m["profile"],m["packages"])==profiles[app], "profile")
    require(m["executable"]=="/usr/bin/"+app and m["args"]==[], "command")
    require(m["display"]=="wayland" and m["name"]==app.capitalize(), "display")
    return app

if __name__=="__main__":
    tasks=json.loads((ROOT/"backlog.json").read_text())
    ready=check_graph(tasks)
    ids=[check_fixture(tomllib.loads(f.read_text())) for f in (ROOT/"catalog").glob("*.toml")]
    require(sorted(ids)==["blender","wireshark"], "catalog")
    print(f"{len(tasks)} tickets, {len(ids)} fixtures. Ready:", ", ".join(ready))

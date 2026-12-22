# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Keep the README's v1.0 ticket count synchronized with the release dependency tree."""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LABEL = "**First public ISO · v1.0**"


def bar(tickets):
    by_id = {ticket["id"]: ticket for ticket in tickets}
    pending = ["L03"]
    required = set()
    while pending:
        key = pending.pop()
        if key not in required:
            required.add(key)
            pending.extend(by_id[key]["depends_on"])
    done = sum(by_id[key]["status"] == "done" for key in required)
    total = len(required)
    blocks = "█" * done + "░" * (total - done)
    return f"{LABEL} `{blocks}` **{done / total:.0%}** · {done} of {total} tickets complete"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="update only the README bar")
    args = parser.parse_args()
    readme = ROOT / "README.md"
    text = readme.read_text()
    old, = (line for line in text.splitlines() if line.startswith(LABEL))
    new = bar(json.loads((ROOT / "SoftwareOS/backlog.json").read_text()))
    if new != old:
        if not args.write:
            parser.error("update the release count with python3 -B tools/release_progress.py --write")
        readme.write_text(text.replace(old, new, 1))

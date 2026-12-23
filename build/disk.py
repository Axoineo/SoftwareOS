# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Plan and check SoftwareOS development GPTs. All offsets and sizes are in MiB."""
from dataclasses import dataclass
import json
from pathlib import Path
import subprocess
from uuid import UUID, uuid4

MIB = 1 << 20
SECTORS = MIB // 512
ESP = "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"
LINUX = "0fc63daf-8483-4772-8e79-3d69d8477de4"
FIXED = (("esp", 512), ("system-a", 8192), ("verity-a", 128),
         ("system-b", 8192), ("verity-b", 128), ("state", 512))
# Keep space for both GPTs and at least 512 MiB for home.
MIN_MIB = 2 + sum(size for _, size in FIXED) + 512
MAX_MIB = 64 * 1024


@dataclass(frozen=True)
class Partition:
    name: str
    start: int
    size: int
    type: str
    uuid: str

    def line(self):
        return (f"start={self.start * SECTORS}, size={self.size * SECTORS}, "
                f"type={self.type}, uuid={self.uuid}, name={self.name}\n")


def plan(size):
    if type(size) is not int or not MIN_MIB <= size <= MAX_MIB:
        raise ValueError(f"expected {MIN_MIB}..{MAX_MIB} MiB for a disposable image")
    start = 1
    parts = {}
    for name, length in (*FIXED, ("home", size - MIN_MIB + 512)):
        kind = ESP if name == "esp" else LINUX
        parts[name] = Partition(name, start, length, kind, str(uuid4()))
        start += length
    return parts


def check_table(table, size, expected=None):
    parts = plan(size) if expected is None else expected
    if table["label"] != "gpt" or table["unit"] != "sectors" or table["sectorsize"] != 512:
        raise ValueError("expected 512-byte sector GPT")
    seen = set()
    for row, p in zip(table["partitions"], parts.values(), strict=True):
        ident = str(UUID(row["uuid"]))
        if (row["name"] != p.name or row["type"].lower() != p.type
                or row["start"] != p.start * SECTORS or row["size"] != p.size * SECTORS
                or ident in seen or (expected is not None and ident != p.uuid)):
            raise ValueError(f"unexpected GPT entry for {p.name}")
        seen.add(ident)


def inspect_disk(path: Path, expected=None):
    if not path.is_file() or path.is_symlink() or path.stat().st_size % MIB:
        raise ValueError("expected a regular MiB-aligned raw image")
    table = json.loads(subprocess.check_output(["sfdisk", "--json", path]))["partitiontable"]
    check_table(table, path.stat().st_size // MIB, expected)
    return table


def allocate(path, size):
    with path.open("xb") as stream:
        stream.truncate(size * MIB)


def assemble(folder, size, parts, files):
    """Create a new sparse regular file only. Leave both inactive partitions empty."""
    disk = folder / "installed.raw"
    allocate(disk, size)
    header = "label: gpt\nunit: sectors\n\n"
    subprocess.run(["sfdisk", "--no-reread", "--no-tell-kernel", "--wipe", "never",
                    "--wipe-partitions", "never", disk], text=True, check=True,
                   input=header + "".join(p.line() for p in parts.values()))
    for name in ("esp", "system-a", "verity-a", "state", "home"):
        source, part = files[name], parts[name]
        if not source.is_file() or not 0 < source.stat().st_size <= part.size * MIB:
            raise ValueError(f"bad size for {name}")
        subprocess.run(["dd", f"if={source}", f"of={disk}", "bs=1M", f"seek={part.start}",
                        "conv=notrunc,sparse", "status=none"], check=True)
    table = inspect_disk(disk, parts)
    (folder / "gpt.json").write_text(json.dumps(table, indent=2) + "\n")
    return disk

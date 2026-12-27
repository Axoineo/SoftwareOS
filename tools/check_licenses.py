# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check SoftwareOS policy in addition to REUSE metadata completeness."""
import hashlib
from pathlib import Path
import subprocess
import sys

GPL = "GPL-3.0-or-later"
GPL_HASH = "3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986"
TAG = "SPDX-" + "License-Identifier:"
errors = []
for path in (Path("LICENSE"), Path(f"LICENSES/{GPL}.txt")):
    if hashlib.sha256(path.read_bytes()).hexdigest() != GPL_HASH:
        errors.append(f"{path} differs from GNU gpl-3.0.txt")

files = subprocess.check_output(
    ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"]
)
for name in files.decode().split("\0"):
    if not name or name.startswith(("vendor/", "third_party/")):
        continue
    path = Path(name)
    if path.is_symlink():
        continue  # It leads to a file of another package, which may be missing here.
    if path.suffix == ".md":
        expected = "CC-BY-4.0"
    elif path.suffix in {
        ".py", ".sh", ".bash", ".rs", ".c", ".h", ".cpp", ".go", ".js",
        ".ts", ".toml", ".yaml", ".yml", ".service", ".conf", ".xml",
    } or name == "profiles/live/packages.x86_64" or path.name in {
        ".gitignore", "PKGBUILD", "Makefile", "Dockerfile",
    }:
        expected = GPL
    else:
        continue
    lines = path.read_text().splitlines()[:10]
    headers = (line.strip("# /*!<>-") for line in lines)
    tags = [line for line in headers if line.startswith(TAG)]
    if tags != [f"{TAG} {expected}"]:
        errors.append(f"{name} needs a {expected} header")
if errors:
    sys.exit("\n".join(errors))

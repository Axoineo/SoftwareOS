# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check S01 build prerequisites from the repository root."""
import shutil
import subprocess
import sys

if sys.version_info < (3, 11):
    sys.exit("Python 3.11+ required")

import tomllib

with open("rust-toolchain.toml", "rb") as source:
    version = tomllib.load(source)["toolchain"]["channel"]

missing = [tool for tool in ("git", "cc", "cargo", "rustc") if not shutil.which(tool)]
if missing:
    sys.exit(f"Missing {', '.join(missing)}. See https://github.com/GetSoftwareOS/documentation for setup.")

rustc = subprocess.check_output(["rustc", "--version"], text=True).strip()
if rustc.split()[1] != version:
    sys.exit(f"Expected Rust {version}, found {rustc}")

print(rustc)

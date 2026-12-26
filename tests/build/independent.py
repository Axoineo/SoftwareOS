# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Compile and test the shared application path with no project app manifests."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def check(work):
    # Copy only build inputs. The checkout, its selected apps and lock stay untouched.
    for name in ("Cargo.toml", "Cargo.lock", "rust-toolchain.toml", "tests/Cargo.toml",
                 "tests/commands.rs", "tests/graphics/rc.xml", "profiles/live/packages.x86_64",
                 "SoftwareOS/tools/applications.py", "build/resolve.py", "build/image.py"):
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, work / name)
    shutil.copytree(ROOT / "crates", work / "crates")
    catalog = work / "SoftwareOS/catalog"
    catalog.mkdir()
    (catalog / "sample-editor.toml").write_text("""schema = 1
id = "sample-editor"
name = "Sample Editor"
packages = ["editor-suite", "editor-fonts"]
executable = "/usr/bin/sample-editor"
args = []
display = "wayland"
profile = "documents"
""")
    (work / "profiles/live/applications.toml").write_text('applications = ["sample-editor"]\n')
    # Run imports in a fresh process so module paths cannot point at the default profile.
    subprocess.run([sys.executable, "-I", "-B", "-c", """
import shlex, sys
sys.path.insert(0, "build")
import image, resolve
if [path.stem for path in image.live_manifests()] != ["sample-editor"]:
    raise ValueError("unexpected manifest in replacement menu")
base = shlex.split((resolve.PROFILE / "packages.x86_64").read_text(), comments=True)
if resolve.package_roots() != (base, ["editor-fonts", "editor-suite"]):
    raise ValueError("replacement packages missing")
"""], cwd=work, check=True)
    subprocess.run(["cargo", "test", "--locked", "--offline", "--workspace", "--lib", "--bins"],
                   cwd=work, check=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        check(Path(folder))

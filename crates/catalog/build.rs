// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

use std::{env, fs, path::PathBuf, process::Command};

fn main() {
    let generator = "../../SoftwareOS/tools/applications.py";
    println!("cargo:rerun-if-changed={generator}");
    println!("cargo:rerun-if-changed=../../SoftwareOS/catalog");
    println!("cargo:rerun-if-changed=../../profiles/live/applications.toml");
    let output = Command::new("python3")
        .args(["-I", "-B", generator])
        .output()
        .expect("Python 3.11+ is required for catalog validation");
    assert!(
        output.status.success(),
        "invalid source catalog: {}",
        String::from_utf8_lossy(&output.stderr)
    );
    let out = PathBuf::from(env::var_os("OUT_DIR").unwrap());
    fs::write(out.join("applications.rs"), output.stdout).unwrap();
}

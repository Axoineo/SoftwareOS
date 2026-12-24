// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! Disposable headless lifecycle probe. Never run by the live selector.
#![forbid(unsafe_code)]

#[allow(dead_code)]
#[path = "../src/graphics.rs"]
mod graphics;

use std::io::Result;
use std::process::Command;
use std::time::Duration;

fn main() -> Result<()> {
    let binary = std::env::var_os("G01_LABWC").unwrap_or_else(|| "/usr/bin/labwc".into());
    let fixture = std::env::current_dir()?.join("out/g01/window");
    graphics::run(&std::env::temp_dir(), Duration::ZERO, || {
        let mut labwc = Command::new(&binary);
        labwc
            .env_clear()
            .env("WLR_BACKENDS", "headless")
            .env("WLR_RENDERER", "pixman")
            .env("WLR_HEADLESS_OUTPUTS", "1");
        if let Some(libs) = std::env::var_os("G01_LIBDIR") {
            labwc.env("LD_LIBRARY_PATH", libs);
        }
        let mut window = Command::new(&fixture);
        window.env_clear();
        (labwc, window)
    })
    .map(drop)
}

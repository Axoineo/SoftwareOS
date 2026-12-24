// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! Development live image only. The selector verifies the active login.
#![forbid(unsafe_code)]

#[allow(dead_code)]
#[path = "../graphics.rs"]
mod graphics;

use std::io::{Error, Result};
use std::path::Path;
use std::process::Command;
use std::time::Duration;

fn main() -> Result<()> {
    let session =
        std::env::var_os("XDG_SESSION_ID").ok_or_else(|| Error::other("missing logind session"))?;
    let software = graphics::run(Path::new("/run/user/1000"), Duration::from_secs(8), || {
        let labwc = graphics::live_compositor(&session);
        let mut window = Command::new("/usr/bin/softwareos-window");
        window.env_clear();
        (labwc, window)
    })?;
    // The selector shows this line.
    print!("Graphics passed - 10 closes, 2 crashes, duplicates denied, scope clean");
    if software {
        print!(", {}", graphics::SOFTWARE);
    }
    println!();
    Ok(())
}

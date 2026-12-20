// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! One reviewed application under a private labwc, started by the selector in a user scope.
//! The only input is a catalog ID. The program comes from the compiled registry after the
//! installed catalog and package ownership checks pass again.
#![forbid(unsafe_code)]

#[allow(dead_code)]
#[path = "../graphics.rs"]
mod graphics;

use std::io::{Error, Result};
use std::path::Path;
use std::process::Command;

fn main() -> Result<()> {
    let mut args = std::env::args_os().skip(1);
    let (Some(id), None) = (args.next(), args.next()) else {
        return Err(Error::other("expected one catalog ID"));
    };
    let session =
        std::env::var_os("XDG_SESSION_ID").ok_or_else(|| Error::other("missing logind session"))?;
    let entry = softwareos_catalog::load()?
        .into_iter()
        .find(|entry| id.to_str() == Some(entry.application().id))
        .ok_or_else(|| Error::other("application is not in the installed catalog"))?;
    if !entry.is_available() {
        return Err(Error::other("application packages are missing"));
    }
    let app = entry.application();
    let mut labwc = Command::new("/usr/bin/labwc");
    labwc
        .env_clear()
        .env("XDG_SESSION_ID", &session)
        .env("XDG_SEAT", "seat0")
        .env("XDG_VTNR", "1")
        .env("LIBSEAT_BACKEND", "logind")
        .env("WLR_BACKENDS", "drm,libinput")
        .env("WLR_NO_HARDWARE_CURSORS", "1");
    // Schema 1 fixes this to /usr/bin/<id> with no arguments. The loader has just
    // verified the file is root-owned, not writable by others and owned by its package.
    let mut program = Command::new(app.executable);
    program.env_clear();
    let (ending, stray) = graphics::session(
        Path::new("/run/user/1000"),
        Path::new("/home/live"),
        labwc,
        program,
    )?;
    let mut notice = ending.describe(app.name);
    if stray > 0 {
        notice.push_str(&format!(", {stray} leftover processes stopped"));
    }
    println!("{notice}");
    Ok(())
}

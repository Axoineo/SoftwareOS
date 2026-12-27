// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! One application under a private labwc, started by the selector in a user scope. The only input
//! is an ID. For software of the image it is a name from the catalog, and the program comes from
//! the compiled registry after the installed catalog and package ownership checks pass again.
//! For software from Flathub it has the form org.gimp.GIMP, and Flatpak starts it in its sandbox.
#![forbid(unsafe_code)]

#[allow(dead_code)]
#[path = "../flathub.rs"]
mod flathub;
#[allow(dead_code)]
#[path = "../graphics.rs"]
mod graphics;

use std::io::{Error, Result};
use std::path::Path;
use std::process::Command;

const HOME: &str = "/home/live";

/// The bus that each application gets for itself
const BUS: &str = "--config-file=/usr/share/softwareos/application-bus.conf";

/// Every application can use the same five folders of the person and no others, whatever it asks
/// for. What it saves elsewhere stays with it.
///
/// The usual way is a window outside the sandbox that hands over one file. It needs a file
/// system in user space, which needs a set-user-ID program, and SoftwareOS has none.
const FOLDERS: [&str; 7] = [
    "--nofilesystem=host:reset",
    "--persist=.",
    "--filesystem=xdg-documents",
    "--filesystem=xdg-download",
    "--filesystem=xdg-music",
    "--filesystem=xdg-pictures",
    "--filesystem=xdg-videos",
];

/// Of everything else outside its sandbox, an application keeps the display, the GPU and the
/// network. On the whole bus, without Flatpak's filter, it could change the environment of
/// Flatpak's portal, which runs outside.
const REFUSED: [&str; 14] = [
    "--nodevice=all",
    "--nodevice=input",
    "--nodevice=kvm",
    "--nodevice=shm",
    "--nodevice=usb",
    "--device=dri",
    "--nosocket=cups",
    "--nosocket=gpg-agent",
    "--nosocket=pcsc",
    "--nosocket=pulseaudio",
    "--nosocket=session-bus",
    "--nosocket=ssh-auth",
    "--nosocket=system-bus",
    "--no-talk-name=org.freedesktop.Flatpak",
];

/// Start an installed application with a message bus of its own.
fn sandbox(id: &str) -> Command {
    let mut command = Command::new("/usr/bin/dbus-run-session");
    command
        .args([
            BUS,
            "--",
            "/usr/bin/flatpak",
            "--user",
            "run",
            "--branch=stable",
        ])
        .arg("--die-with-parent")
        .args(REFUSED)
        .args(FOLDERS)
        // Applications look for their texts and settings in vain with the language "C".
        .args(["--env=LANG=en_US.UTF-8", id]);
    command
}

/// The name of an application and its program
fn application(id: &str) -> Result<(String, Command)> {
    if flathub::is_id(id) {
        let installed = flathub::Store::new(Path::new(HOME)).installed()?;
        let app = installed.into_iter().find(|app| app.id == id);
        let app = app.ok_or_else(|| Error::other("application is not installed"))?;
        return Ok((app.name, sandbox(id)));
    }
    let entry = softwareos_catalog::load()?
        .into_iter()
        .find(|entry| entry.application().id == id)
        .ok_or_else(|| Error::other("application is not in the installed catalog"))?;
    if !entry.is_available() {
        return Err(Error::other("application packages are missing"));
    }
    // Schema 1 fixes this to /usr/bin/<id> with no arguments. The loader has just
    // verified the file is root-owned, not writable by others and owned by its package.
    let app = entry.application();
    Ok((app.name.into(), Command::new(app.executable)))
}

fn main() -> Result<()> {
    let mut args = std::env::args().skip(1);
    let (Some(id), None) = (args.next(), args.next()) else {
        return Err(Error::other("expected one ID"));
    };
    let session =
        std::env::var_os("XDG_SESSION_ID").ok_or_else(|| Error::other("missing logind session"))?;
    let (name, program) = application(&id)?;
    let labwc = graphics::live_compositor(&session);
    let (ending, stray, software) =
        graphics::session(Path::new("/run/user/1000"), Path::new(HOME), labwc, program)?;
    let mut notice = ending.describe(&name);
    if software {
        notice.push_str(&format!(", {}", graphics::SOFTWARE));
    }
    if stray > 0 {
        notice.push_str(&format!(", {stray} leftover processes stopped"));
    }
    println!("{notice}");
    Ok(())
}

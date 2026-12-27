// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! One application under a private labwc, started by the selector in a user scope. The only input
//! is an ID. For software of the image it is a name from the catalog, and the program comes from
//! the compiled registry after the installed catalog and package ownership checks pass again.
//! For software from Flathub it has the form org.gimp.GIMP, and Flatpak starts it in its sandbox.
//! The ID "terminal" is the terminal of the image.
#![forbid(unsafe_code)]

use softwareos_selector::{flathub, graphics};
use std::fs;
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

/// Of everything else outside its sandbox, an application keeps the display, the GPU, the sound and
/// the network. On the whole bus, without Flatpak's filter, it could change the environment of
/// Flatpak's portal, which runs outside.
const REFUSED: [&str; 12] = [
    "--nodevice=all",
    "--nodevice=input",
    "--nodevice=kvm",
    "--nodevice=shm",
    "--nodevice=usb",
    "--nosocket=cups",
    "--nosocket=gpg-agent",
    "--nosocket=pcsc",
    "--nosocket=session-bus",
    "--nosocket=ssh-auth",
    "--nosocket=system-bus",
    "--no-talk-name=org.freedesktop.Flatpak",
];

/// Most applications with the GNOME look draw their own title bar. It gets the buttons of
/// SoftwareOS's own, because a minimized window looks lost without a taskbar.
const TITLE_BAR: &str = "[Settings]\ngtk-decoration-layout=icon:maximize,close\n";

/// Write this setting before the first start of an application. Later its folder belongs to the
/// application, so nothing is followed or replaced there.
fn title_bar(home: &Path, id: &str) -> Result<()> {
    let own = home.join(".var/app").join(id);
    if own.symlink_metadata().is_ok() {
        return Ok(());
    }
    let settings = own.join("config/gtk-4.0");
    fs::create_dir_all(&settings)?;
    fs::write(settings.join("settings.ini"), TITLE_BAR)
}

/// Start an installed application with a message bus of its own.
fn sandbox(id: &str, start: &flathub::Start, graphics_card: bool) -> Command {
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
        .arg(if graphics_card {
            "--device=dri"
        } else {
            "--nodevice=dri"
        })
        .args(REFUSED)
        .args(FOLDERS)
        // Applications look for their texts and settings in vain with the language "C".
        .arg("--env=LANG=en_US.UTF-8")
        .args(&start.command)
        .arg(id)
        .args(&start.words);
    command
}

/// The terminal has the rights of the person's account and no sandbox. In contrast to an
/// application it reaches the bus of the system, for commands such as `systemctl status`.
/// The account's own shell is the start screen, so the terminal names another one.
fn terminal() -> Command {
    let mut command = Command::new("/usr/bin/env");
    command.args([
        "--unset=DBUS_SYSTEM_BUS_ADDRESS",
        "SHELL=/usr/bin/bash",
        "/usr/bin/foot",
        "--config=/usr/share/softwareos/terminal.ini",
    ]);
    command
}

/// Foot ends with the status of its shell, and that is the status of the last command in it.
/// Only 230 is a failure of foot itself.
fn is_of_the_last_command(ending: &graphics::Ending) -> bool {
    matches!(ending, graphics::Ending::Failed(status) if status.code().is_some_and(|c| c != 230))
}

/// The name of an application, its program and another way to start it if this one fails
fn application(id: &str) -> Result<(String, Command, Option<Command>)> {
    if id == "terminal" {
        return Ok(("Terminal".into(), terminal(), None));
    }
    if flathub::is_id(id) {
        let store = flathub::Store::new(Path::new(HOME));
        let app = store.installed()?.into_iter().find(|app| app.id == id);
        let app = app.ok_or_else(|| Error::other("application is not installed"))?;
        title_bar(Path::new(HOME), id)?;
        // The graphics driver is what differs most from PC to PC, and the application knows only
        // the one that Flathub delivers.
        let start = store.start(id);
        let other = sandbox(id, &start, false);
        return Ok((app.name, sandbox(id, &start, true), Some(other)));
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
    Ok((app.name.into(), Command::new(app.executable), None))
}

fn main() -> Result<()> {
    let mut args = std::env::args().skip(1);
    let (Some(id), None) = (args.next(), args.next()) else {
        return Err(Error::other("expected one ID"));
    };
    let session =
        std::env::var_os("XDG_SESSION_ID").ok_or_else(|| Error::other("missing logind session"))?;
    let (name, program, other) = application(&id)?;
    let start = |program| {
        let labwc = graphics::live_compositor(&session);
        graphics::session(Path::new("/run/user/1000"), Path::new(HOME), labwc, program)
    };
    let mut report = start(program)?;
    if let Some(other) = other.filter(|_| report.never_opened()) {
        std::thread::sleep(graphics::DEVICE_RELEASE);
        let second = start(other)?;
        if second.opened {
            report = second;
            report.software = true;
        } else {
            report.twice = true;
        }
    }
    if id == "terminal" && report.opened && is_of_the_last_command(&report.ending) {
        report.ending = graphics::Ending::Closed;
    }
    println!("{}", report.describe(&name));
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_terminal_does_not_open_the_start_screen_again() {
        let command = terminal();
        assert!(command.get_args().any(|word| word == "SHELL=/usr/bin/bash"));
    }

    #[test]
    fn a_failed_command_is_no_failure_of_the_terminal() {
        use std::os::unix::process::ExitStatusExt;
        let failed = |raw| graphics::Ending::Failed(std::process::ExitStatus::from_raw(raw));
        for (raw, expected) in [
            (127 << 8, true),
            (130 << 8, true),
            (230 << 8, false),
            (11, false),
        ] {
            assert_eq!(is_of_the_last_command(&failed(raw)), expected, "{raw}");
        }
        assert!(!is_of_the_last_command(&graphics::Ending::Closed));
    }

    #[test]
    fn the_title_bar_is_set_once_before_the_first_start() {
        let home = std::env::temp_dir().join(format!("softwareos-title-{}", std::process::id()));
        let own = home.join(".var/app/org.example.Draw");
        let settings = own.join("config/gtk-4.0/settings.ini");
        title_bar(&home, "org.example.Draw").unwrap();
        assert_eq!(fs::read_to_string(&settings).unwrap(), TITLE_BAR);
        // A person's own choice stays, and a link of the application leads nowhere.
        fs::remove_file(&settings).unwrap();
        title_bar(&home, "org.example.Draw").unwrap();
        assert!(!settings.exists());
        fs::remove_dir_all(&own).unwrap();
        std::os::unix::fs::symlink(&home, &own).unwrap();
        title_bar(&home, "org.example.Draw").unwrap();
        assert!(!home.join("config").exists());
        fs::remove_dir_all(home).unwrap();
    }
}

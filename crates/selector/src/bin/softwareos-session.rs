// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! One application under a private labwc, started by the selector in a user scope. The only input
//! is an ID. For software of the image it is a name from the catalog, and the program comes from
//! the compiled registry after the installed catalog and package ownership checks pass again.
//! For software from Flathub it has the form org.gimp.GIMP, and Flatpak starts it in its sandbox.
//! A program without a window, such as Vim, gets the terminal of this program instead of labwc.
#![forbid(unsafe_code)]

use graphics::Ending;
use softwareos_selector::{end, flathub, graphics};
use std::ffi::OsStr;
use std::fs;
use std::io::{Error, Result};
use std::os::unix::process::ExitStatusExt;
use std::path::Path;
use std::process::{Command, exit};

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

/// Write words so that a shell takes each of them as it is. An application's desktop file can
/// hold anything, and the shell is outside the sandbox.
fn quoted<'a>(words: impl Iterator<Item = &'a OsStr>) -> Result<String> {
    let words = words.map(|word| {
        let word = word.to_str().filter(|word| !word.contains('\0'));
        word.map(|word| format!("'{}'", word.replace('\'', r"'\''")))
    });
    let words: Option<Vec<_>> = words.collect();
    Ok(words
        .ok_or_else(|| Error::other("unreadable desktop file"))?
        .join(" "))
}

/// The same for a program without a window. `script` gives it a terminal of its own, in which
/// nothing reaches the start screen. Flatpak has to be the first program there. Otherwise it goes
/// into the background, where the kernel stops every program that wants the keyboard.
fn on_console(id: &str, start: &flathub::Start) -> Result<Command> {
    let inner = sandbox(id, start, false);
    let (bus, flatpak): (Vec<_>, Vec<_>) = (
        inner.get_args().take(2).collect(),
        inner.get_args().skip(2).collect(),
    );
    let mut command = Command::new("/usr/bin/dbus-run-session");
    command
        .args(bus)
        .args(["/usr/bin/script", "--quiet", "--return", "--command"])
        .arg(format!("exec {}", quoted(flatpak.into_iter())?))
        .arg("/dev/null");
    Ok(command)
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

/// An installed application from Flathub that needs a terminal
fn console(id: &str) -> Result<Option<Command>> {
    let store = flathub::Store::new(Path::new(HOME));
    if !flathub::is_id(id) || !store.installed()?.iter().any(|app| app.id == id) {
        return Ok(None);
    }
    let start = store.start(id);
    start.terminal.then(|| on_console(id, &start)).transpose()
}

/// The name of an application, its program and another way to start it if this one fails
fn application(id: &str) -> Result<(String, Command, Option<Command>)> {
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
    let (runtime, home) = (Path::new(end::RUNTIME), Path::new(HOME));
    if let Some(program) = console(&id)? {
        // The start screen knows the name and says how it went.
        exit(match graphics::console(runtime, home, program)? {
            Ending::Failed(status) => {
                let signal = status.signal().map(|signal| 128 + signal);
                status.code().or(signal).unwrap_or(1)
            }
            _ => 0,
        });
    }
    let (name, program, other) = application(&id)?;
    let start = |program| {
        let labwc = graphics::live_compositor(&session);
        graphics::session(runtime, home, labwc, program)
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
    println!("{}", report.describe(&name));
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_shell_passes_on_the_words_of_a_desktop_file_and_runs_none() {
        let odd = [
            "a b",
            "",
            "it's",
            "$(id)",
            "`id`",
            "; id",
            "\\",
            "'",
            "*",
            "\"$HOME\"",
            "-x\ny",
            "ä",
        ];
        let words = ["/usr/bin/printf", "%s|"].into_iter().chain(odd);
        let text = quoted(words.map(OsStr::new)).unwrap();
        let shown = Command::new("/usr/bin/bash")
            .args(["-c", &format!("exec {text}")])
            .output()
            .unwrap();
        assert_eq!(
            String::from_utf8(shown.stdout).unwrap(),
            odd.map(|word| format!("{word}|")).concat()
        );
        assert!(quoted([OsStr::new("a\0b")].into_iter()).is_err());
    }

    #[test]
    fn a_program_on_the_console_keeps_its_bus_and_its_sandbox() {
        let start = flathub::Start {
            command: Some("--command=vim".into()),
            words: vec!["a b".into()],
            terminal: true,
        };
        let command = on_console("org.vim.Vim", &start).unwrap();
        let args: Vec<_> = command
            .get_args()
            .map(|arg| arg.to_str().unwrap())
            .collect();
        assert_eq!(command.get_program(), "/usr/bin/dbus-run-session");
        assert_eq!(&args[..3], [BUS, "--", "/usr/bin/script"]);
        let line = args[6];
        assert!(line.starts_with("exec '/usr/bin/flatpak' '--user' 'run' "));
        assert!(line.ends_with(" '--command=vim' 'org.vim.Vim' 'a b'"));
        for option in REFUSED.iter().chain(&FOLDERS).chain(&["--nodevice=dri"]) {
            assert!(line.contains(&format!("'{option}'")), "{option}");
        }
        assert_eq!(args[7..], ["/dev/null"]);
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

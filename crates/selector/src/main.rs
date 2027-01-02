// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! Ordinary-user console for the live image. It lets a person choose software from Flathub, and
//! starts only the fixed graphics check and the session program for a confirmed, installed
//! application.
#![forbid(unsafe_code)]

use softwareos_selector::{end, flathub, logo, secret, sound, terminal};
use std::io::{self, IsTerminal};
use std::path::Path;
use std::process::{Child, Command, Stdio};
use std::{env, fs};

mod add;
mod disk;
use flathub::Store;
mod hardware;
mod install;
mod network;
use network::Visit;
mod settings;
use settings::Settings;
mod shell;
mod software;
mod supervisor;
use supervisor::{Choice, State, Supervisor};
use terminal::{ARROWS, Key, Keys, Page, Style, cell, mark, window};

fn live_session() -> io::Result<()> {
    let status = fs::read_to_string("/proc/self/status")?;
    let ids = status.lines().find_map(|line| line.strip_prefix("Uid:"));
    let uid = ids
        .map(|s| s.split_whitespace().collect::<Vec<_>>())
        .unwrap_or_default();
    if uid != ["1000"; 4]
        || !io::stdin().is_terminal()
        || !io::stdout().is_terminal()
        || fs::read_link("/proc/self/fd/0")? != std::path::Path::new("/dev/tty1")
    {
        return Err(io::Error::other("Expected live user on tty1"));
    }
    let session = Command::new("/usr/bin/loginctl")
        .env_clear()
        .args([
            "show-session",
            "self",
            "--no-pager",
            "-p",
            "Seat",
            "-p",
            "VTNr",
            "-p",
            "User",
            "-p",
            "Active",
        ])
        .output()?;
    let properties = String::from_utf8_lossy(&session.stdout);
    if !session.status.success()
        || !["Seat=seat0", "VTNr=1", "User=1000", "Active=yes"]
            .iter()
            .all(|item| properties.lines().any(|line| line == *item))
    {
        return Err(io::Error::other("Waiting for the active seat0 login"));
    }
    Ok(())
}

/// Everything that can start: software of the image, then software from Flathub. The primary
/// application comes first.
fn load(settings: &Settings, store: &Store) -> io::Result<Vec<Choice>> {
    live_session()?;
    let image = softwareos_catalog::load()?.into_iter().map(Choice::from);
    let flathub = store.installed()?.into_iter().map(Choice::from);
    let mut entries: Vec<_> = image.chain(flathub).collect();
    settings.arrange(&mut entries);
    let primary = store.primary();
    entries.sort_by_key(|entry| Some(&entry.id) != primary.as_ref());
    if entries.is_empty() && !flathub::available() {
        return Err(io::Error::other("Catalog is empty"));
    }
    Ok(entries)
}

/// What the start screen knows besides its list
#[derive(Default)]
struct Extra {
    settings: Settings,
    /// More software can be loaded.
    more: bool,
    /// Software from Flathub is only kept in memory.
    memory: bool,
}

fn menu(supervisor: &Supervisor, notice: &str, extra: &Extra, size: (usize, usize)) -> Page {
    let settings = &extra.settings;
    let mut page = Page::new(size, "Software");
    page.message(notice);
    let State::Ready { entries, current } = supervisor.state() else {
        if let State::Error(message) = supervisor.state() {
            page.body().text("Not ready - selection disabled");
            page.body().text(message);
        }
        page.steps(None, Some(("Enter", "Try again")), &[]);
        return page;
    };
    let mut keys = Vec::new();
    if !entries.is_empty() {
        keys.push((ARROWS, "Move"));
        if extra.more {
            keys.push(("A", "Add or remove"));
        }
        keys.push(("R", "Reload"));
    }
    if settings.enabled && !entries.is_empty() {
        let order = if settings.alphabetical {
            "Sort by catalog"
        } else {
            "Sort by name"
        };
        keys.extend([("P", "Pin"), ("O", order)]);
    }
    if network::available() {
        keys.push(("N", "Network"));
    }
    if sound::available() {
        keys.push(("S", "Sound"));
    }
    keys.push(("T", "Terminal"));
    keys.push(("G", "Graphics check"));
    if hardware::available() {
        keys.extend([("H", "Hardware report"), ("D", "Watch displays")]);
    }
    if disk::available() {
        keys.push(("I", "Install on a disk"));
    }
    page.keys(&keys);
    let Some(entry) = entries.get(*current) else {
        page.body().text("No software is installed yet.");
        page.steps(None, Some(("Enter", "Choose software")), &[]);
        return page;
    };
    let (detail, next) = if entry.missing.is_empty() {
        let text = format!(
            "{} is ready to start. {} ends it at any time.",
            entry.name,
            end::KEYS
        );
        (text, "Start")
    } else {
        let detail = format!("Missing packages: {}", entry.missing.join(", "));
        (detail, "Check again")
    };
    page.steps(None, Some(("Enter", next)), &[]);

    let name = page.width().saturating_sub(34);
    let columns = |marker: &str, title: &str, version: &str, state: &str| {
        let (title, version) = (cell(title, name), cell(version, 20));
        format!("{marker} {title}  {version}  {state}")
    };
    page.body()
        .line(Style::Faint, &columns(" ", "Name", "Version", ""));
    let details = 5; // Their frame around a wrapped list of missing packages
    for index in window(*current, entries.len(), page.free().saturating_sub(details)) {
        let entry = &entries[index];
        let state = match entry {
            _ if !entry.missing.is_empty() => "Missing",
            _ if settings.pins.contains(&entry.id) => "Pinned",
            _ => "",
        };
        let (marker, style) = mark(index == *current);
        page.body()
            .line(style, &columns(marker, &entry.name, &entry.version, state));
    }
    page.section("Details");
    page.body().text(&detail);
    if extra.memory && flathub::is_id(&entry.id) {
        page.body().text(software::MEMORY);
    }
    page
}

/// A fixed program in a transient user scope. systemd-run turns into the program itself.
fn scope(args: &[&str]) -> Command {
    let mut command = Command::new("/usr/bin/systemd-run");
    command
        .args(["--user", "--scope", "--quiet", "--collect"])
        .args(args);
    command
}

/// Run a program in a scope, restoring tty1 afterwards.
fn in_scope(args: &[&str]) -> io::Result<std::process::Output> {
    live_session()?;
    let saved = terminal::stty(&["-g"])?;
    let result = scope(args).output();
    terminal::stty(&[&saved])?;
    live_session()?;
    result
}

/// Start a program in a scope that only answers with text. It can be ended like any other child.
fn spawn_in_scope(args: &[&str]) -> io::Result<Child> {
    live_session()?;
    scope(args)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
}

fn last_lines(bytes: &[u8], count: usize) -> String {
    let message = String::from_utf8_lossy(bytes);
    let mut detail = message.lines().rev().take(count).collect::<Vec<_>>();
    detail.reverse();
    let words = detail.iter().flat_map(|line| line.split_whitespace());
    let mut text = words.collect::<Vec<_>>().join(" ");
    text.retain(|c| c.is_ascii_graphic() || c == ' ');
    // The cause comes last, so a long message loses its start.
    text.split_off(text.len().saturating_sub(250))
}

fn graphics_check() -> io::Result<String> {
    let result = in_scope(&[
        "--unit=softwareos-g01.scope",
        "/usr/bin/softwareos-graphics",
    ])?;
    if result.status.success() {
        return Ok(last_lines(&result.stdout, 1));
    }
    Ok(format!(
        "Graphics failed - {}",
        last_lines(&result.stderr, 4)
    ))
}

/// Start a confirmed application and return after its end. The session program checks the ID again.
fn app_session(raw: &terminal::Raw, store: &Store, id: &str, name: &str) -> String {
    end::forget(Path::new(end::RUNTIME));
    if flathub::is_id(id) && store.start(id).terminal {
        return sound::during(|| shell::program(raw, id, name))
            .unwrap_or_else(|error| format!("{name} session failed - {error}"));
    }
    let program = "/usr/bin/softwareos-session";
    match sound::during(|| in_scope(&["--unit=softwareos-app.scope", program, id])) {
        Ok(result) if result.status.success() => last_lines(&result.stdout, 1),
        Ok(result) => format!("{name} session failed - {}", last_lines(&result.stderr, 2)),
        Err(error) => format!("{name} session failed - {error}"),
    }
}

fn main() -> io::Result<()> {
    let raw = terminal::Raw::new()?;
    let mut keys = Keys::new(io::stdin().lock());
    let mut out = io::stdout().lock();
    let mut page = Page::new(terminal::size(), "Software");
    page.body().text("Checking session and catalog...");
    page.show(&mut out)?;

    let home = env::var_os("HOME").unwrap_or_else(|| "/home/live".into());
    let store = Store::new(Path::new(&home));
    let (settings, mut notice) = Settings::current();
    let mut extra = Extra {
        settings,
        more: flathub::available(),
        memory: store.in_memory(),
    };
    let mut supervisor = Supervisor::new(|| load(&extra.settings, &store));
    // An Enter from the boot must not start the first application.
    keys.forget()?;
    // Nothing is here yet, so a person begins with choosing it.
    let mut choose = extra.more && supervisor.is_empty();
    let mut install = choose && disk::available() && disk::welcome(&mut keys, &mut out)?;
    loop {
        if std::mem::take(&mut install) {
            let mut page = Page::new(terminal::size(), "Install SoftwareOS");
            page.body().text("Opening the installer...");
            page.show(&mut out)?;
            notice = disk::install().to_string();
            keys.forget()?;
        }
        if std::mem::take(&mut choose) {
            let first = supervisor.is_empty();
            let mut start =
                |app: &flathub::Installed| Ok(app_session(&raw, &store, &app.id, &app.name));
            notice = add::run(&mut keys, &mut out, &store, first, &mut start)
                .unwrap_or_else(|error| format!("Software failed - {error}"));
            keys.forget()?;
            supervisor = Supervisor::new(|| load(&extra.settings, &store));
        }
        let show = || menu(&supervisor, &notice, &extra, terminal::size()).show(&mut out);
        let Some(key) = keys.ask(show)? else {
            return Ok(());
        };
        let letter = match key {
            Key::Char(letter) => letter.to_ascii_lowercase(),
            _ => ' ',
        };
        // Enter checks the catalog first, so say at once that the key was seen.
        let wait = match (key, letter, supervisor.current()) {
            (Key::Enter, _, Some(entry)) => format!("Checking {}...", entry.name),
            (_, 'g', _) if supervisor.is_ready() => "Starting graphics check...".into(),
            _ => String::new(),
        };
        if !wait.is_empty() {
            menu(&supervisor, &wait, &extra, terminal::size()).show(&mut out)?;
        }
        if extra.more && (letter == 'a' || key == Key::Enter && supervisor.is_empty()) {
            choose = true;
            continue;
        } else if letter == 'i' && disk::available() {
            install = true;
            continue;
        } else if letter == 'n' && network::available() {
            notice = network::show(&mut keys, &mut out, Visit::Look).map_or_else(
                |error| format!("Network failed - {error}"),
                |(_, text)| text,
            );
        } else if matches!(letter, 'h' | 'd') && hardware::available() {
            notice = match hardware::show(&mut keys, &mut out, letter == 'd') {
                Ok(notice) => notice.into(),
                Err(error) => format!("Hardware report failed - {error}"),
            };
        } else if letter == 's' && sound::available() {
            notice = match sound::during(|| sound::show(&mut keys, &mut out)) {
                Ok(()) => "Sound closed".into(),
                Err(error) => format!("Sound failed - {error}"),
            };
        } else if letter == 't' {
            notice = sound::during(|| shell::run(&raw, &mut out))
                .unwrap_or_else(|error| format!("Terminal failed - {error}"));
        } else if letter == 'g' && supervisor.is_ready() {
            notice = graphics_check().unwrap_or_else(|e| format!("Graphics failed - {e}"));
        } else if let Some(message) = extra.settings.change(letter, supervisor.current()) {
            notice = message;
        } else {
            notice = supervisor.press(key, || load(&extra.settings, &store));
            let Some(app) = supervisor.take_launch() else {
                continue;
            };
            menu(&supervisor, &notice, &extra, terminal::size()).show(&mut out)?;
            notice = app_session(&raw, &store, &app.id, &app.name);
        }
        keys.forget()?;
        supervisor.reload(|| load(&extra.settings, &store));
    }
}

#[cfg(test)]
mod tests;

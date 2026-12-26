// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! Ordinary-user console for the live image. It starts only the fixed graphics check and
//! the session program for a confirmed, installed catalog entry.
#![forbid(unsafe_code)]

use std::io::{self, BufRead, IsTerminal, Write};
use std::time::{Duration, Instant};
use std::{fs, process::Command};

mod hardware;
mod network;
mod settings;
use settings::Settings;
mod supervisor;
use supervisor::{Choice, State, Supervisor};
mod terminal;
use terminal::{ARROWS, Key, Keys, Page, Style, cell, window};

/// Give the console's blue the brand color. Only tty1 understands this sequence.
const PALETTE: &str = "\x1b]P40808ff";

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

fn load(settings: &Settings) -> io::Result<Vec<Choice>> {
    live_session()?;
    let mut entries: Vec<_> = softwareos_catalog::load()?
        .into_iter()
        .map(Choice::from)
        .collect();
    settings.arrange(&mut entries);
    Ok(entries)
}

/// The version its makers gave an application. The package system stores "17:5.3.1-2" for
/// release 5.3.1, with a counter of its own on both sides.
fn release(version: &str) -> &str {
    let version = version.split_once(':').map_or(version, |(_, rest)| rest);
    version.rsplit_once('-').map_or(version, |(rest, _)| rest)
}

fn menu(supervisor: &Supervisor, notice: &str, settings: &Settings, size: (usize, usize)) -> Page {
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
    let mut keys = vec![(ARROWS, "Move"), ("R", "Reload")];
    if settings.enabled {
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
    keys.push(("G", "Graphics check"));
    if hardware::available() {
        keys.extend([("H", "Hardware report"), ("D", "Watch displays")]);
    }
    page.keys(&keys);
    let entry = &entries[*current];
    let (detail, next) = if entry.missing.is_empty() {
        let detail = format!("{} is ready to start.", entry.app.name);
        (detail, "Start")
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
            _ if settings.pins.contains(entry.app.id) => "Pinned",
            _ => "",
        };
        let version = entry.version.as_deref().map_or("", release);
        let (marker, style) = if index == *current {
            (">", Style::Current)
        } else {
            (" ", Style::Plain)
        };
        page.body()
            .line(style, &columns(marker, entry.app.name, version, state));
    }
    page.section("Details");
    page.body().text(&detail);
    page
}

/// Run a fixed program in a transient user scope, restoring tty1 afterwards.
fn in_scope(args: &[&str]) -> io::Result<std::process::Output> {
    live_session()?;
    let saved = terminal::stty(&["-g"])?;
    let result = Command::new("/usr/bin/systemd-run")
        .args(["--user", "--scope", "--quiet", "--collect"])
        .args(args)
        .output();
    terminal::stty(&[&saved])?;
    live_session()?;
    result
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

/// Start a confirmed catalog entry. The session program checks the ID again.
fn app_session(app: &softwareos_catalog::Application) -> io::Result<String> {
    let result = in_scope(&[
        "--unit=softwareos-app.scope",
        "/usr/bin/softwareos-session",
        app.id,
    ])?;
    if result.status.success() {
        return Ok(last_lines(&result.stdout, 1));
    }
    Ok(format!(
        "{} session failed - {}",
        app.name,
        last_lines(&result.stderr, 2)
    ))
}

/// Show a page and wait for a key. A graphics driver can still take over the console soon after
/// the start, which calls for the page again. Later nothing wakes the PC without a key.
fn ask(
    keys: &mut Keys<impl BufRead>,
    start: Instant,
    mut show: impl FnMut() -> io::Result<()>,
) -> io::Result<Option<Key>> {
    terminal::logo::refresh();
    show()?;
    keys.hurry(10)?;
    while start.elapsed() < Duration::from_secs(60) {
        let key = keys.next()?;
        if key.is_some() {
            keys.hurry(0)?;
            return Ok(key);
        }
        if terminal::logo::refresh() {
            show()?;
        }
    }
    keys.hurry(0)?;
    keys.next()
}

fn main() -> io::Result<()> {
    let _raw = terminal::Raw::new()?;
    let mut keys = Keys::new(io::stdin().lock());
    let mut out = io::stdout().lock();
    write!(out, "{PALETTE}")?;
    terminal::logo::refresh();
    let mut page = Page::new(terminal::size(), "Software");
    page.body().text("Checking session and catalog...");
    page.show(&mut out)?;

    let (mut settings, mut notice) = Settings::current();
    let mut supervisor = Supervisor::new(|| load(&settings));
    // An Enter from the boot must not start the first application.
    keys.forget()?;
    let start = Instant::now();
    loop {
        let show = || menu(&supervisor, &notice, &settings, terminal::size()).show(&mut out);
        let Some(key) = ask(&mut keys, start, show)? else {
            return Ok(());
        };
        let letter = match key {
            Key::Char(letter) => letter.to_ascii_lowercase(),
            _ => ' ',
        };
        // Enter checks the catalog first, so say at once that the key was seen.
        let wait = match (key, letter, supervisor.current()) {
            (Key::Enter, _, Some(entry)) => format!("Checking {}...", entry.app.name),
            (_, 'g', Some(_)) => "Starting graphics check...".into(),
            _ => String::new(),
        };
        if !wait.is_empty() {
            menu(&supervisor, &wait, &settings, terminal::size()).show(&mut out)?;
        }
        if letter == 'n' && network::available() {
            notice = network::show(&mut keys, &mut out)
                .unwrap_or_else(|error| format!("Network failed - {error}"));
        } else if matches!(letter, 'h' | 'd') && hardware::available() {
            notice = match hardware::show(&mut keys, &mut out, letter == 'd') {
                Ok(()) => "Hardware report closed".into(),
                Err(error) => format!("Hardware report failed - {error}"),
            };
        } else if letter == 'g' && supervisor.current().is_some() {
            notice = graphics_check().unwrap_or_else(|e| format!("Graphics failed - {e}"));
        } else if let Some(message) = settings.change(letter, supervisor.current()) {
            notice = message;
        } else {
            notice = supervisor.press(key, || load(&settings));
            let Some(app) = supervisor.take_launch() else {
                continue;
            };
            menu(&supervisor, &notice, &settings, terminal::size()).show(&mut out)?;
            notice =
                app_session(app).unwrap_or_else(|e| format!("{} session failed - {e}", app.name));
        }
        keys.forget()?;
        supervisor.reload(|| load(&settings));
    }
}

#[cfg(test)]
mod tests;

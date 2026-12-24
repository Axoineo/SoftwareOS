// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! Ordinary-user console for the live image. It starts only the fixed graphics check and
//! the session program for a confirmed, installed catalog entry.
#![forbid(unsafe_code)]

use std::io::{self, BufRead, IsTerminal, Write};
use std::{fs, process::Command};

mod hardware;
mod settings;
use settings::Settings;
mod supervisor;
use supervisor::{Choice, State, Supervisor};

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

fn draw(
    out: &mut impl Write,
    supervisor: &Supervisor,
    notice: &str,
    settings: &Settings,
) -> io::Result<()> {
    writeln!(
        out,
        "\x1b[2J\x1b[HSoftwareOS   /   {} application selector\n",
        if settings.enabled {
            "Installed"
        } else {
            "Live"
        }
    )?;
    match supervisor.state() {
        State::Error(message) => {
            writeln!(
                out,
                "Not ready - selection disabled\n{message}\n\nR + Enter   Retry after the problem is fixed"
            )?;
        }
        State::Ready { entries, selected } => {
            writeln!(out, "Ready   /   live (UID 1000)   /   seat0   /   tty1\n")?;
            for (index, entry) in entries.iter().enumerate() {
                let app = entry.app;
                let marker = if *selected == Some(app.id) { ">" } else { " " };
                writeln!(
                    out,
                    "{marker} {}   {}   {}{}",
                    index + 1,
                    app.name,
                    entry.version.as_deref().unwrap_or(""),
                    if settings.pins.contains(app.id) {
                        "  Pinned"
                    } else {
                        ""
                    }
                )?;
                if !entry.missing.is_empty() {
                    writeln!(out, "      Missing packages - {}", entry.missing.join(", "))?;
                } else {
                    writeln!(out, "      Installed - Enter starts a session")?;
                }
            }
            writeln!(
                out,
                "\nNumber + Enter   Select application\nC + Enter        Cancel selection\nR + Enter        Reload catalog\nG + Enter        Run graphics check"
            )?;
            if settings.enabled {
                writeln!(
                    out,
                    "P + Enter        Pin or unpin selection\nO + Enter        Order ({})",
                    if settings.alphabetical {
                        "name"
                    } else {
                        "catalog"
                    }
                )?;
            }
            if let Some(id) = selected {
                writeln!(out, "\nSelected {id}   /   Enter to start")?;
            }
        }
    }
    if hardware::available() {
        writeln!(
            out,
            "H + Enter        Hardware report\nD + Enter        Watch displays for 60 seconds"
        )?;
    }
    write!(out, "\n{notice}\nChoice > ")?;
    out.flush()
}

/// Run a fixed program in a transient user scope, restoring tty1 afterwards.
fn in_scope(args: &[&str]) -> io::Result<std::process::Output> {
    live_session()?;
    let saved = Command::new("/usr/bin/stty")
        .arg("-g")
        .stdin(std::process::Stdio::inherit())
        .output()?;
    if !saved.status.success() {
        return Err(io::Error::other("cannot save terminal state"));
    }
    let result = Command::new("/usr/bin/systemd-run")
        .args(["--user", "--scope", "--quiet", "--collect"])
        .args(args)
        .output();
    if !Command::new("/usr/bin/stty")
        .arg(String::from_utf8_lossy(&saved.stdout).trim())
        .status()?
        .success()
    {
        return Err(io::Error::other("cannot restore tty1"));
    }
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

fn main() -> io::Result<()> {
    let mut input = io::stdin().lock();
    let mut out = io::stdout().lock();
    writeln!(out, "SoftwareOS - checking session and catalog...")?;
    out.flush()?;
    let (mut settings, mut notice) = Settings::current();
    let mut supervisor = Supervisor::new(|| load(&settings));
    loop {
        draw(&mut out, &supervisor, &notice, &settings)?;
        let mut command = String::new();
        if input.read_line(&mut command)? == 0 {
            return Ok(());
        }
        let watch = command.trim().eq_ignore_ascii_case("d");
        if (watch || command.trim().eq_ignore_ascii_case("h")) && hardware::available() {
            notice = match hardware::show(&mut input, &mut out, watch) {
                Ok(()) => "Hardware report closed".into(),
                Err(error) => format!("Hardware report failed - {error}"),
            };
            supervisor = Supervisor::new(|| load(&settings));
            continue;
        }
        if let Some(message) = settings.change(command.trim(), supervisor.state()) {
            notice = message;
            supervisor = Supervisor::new(|| load(&settings));
            continue;
        }
        if command.trim().eq_ignore_ascii_case("g")
            && matches!(supervisor.state(), State::Ready { .. })
        {
            writeln!(out, "Starting graphics check...")?;
            out.flush()?;
            notice = graphics_check().unwrap_or_else(|e| format!("Graphics failed - {e}"));
            supervisor = Supervisor::new(|| load(&settings));
        } else {
            notice = supervisor.command(command.trim(), || load(&settings));
            if let Some(app) = supervisor.take_launch() {
                draw(&mut out, &supervisor, &notice, &settings)?;
                notice = app_session(app)
                    .unwrap_or_else(|e| format!("{} session failed - {e}", app.name));
                supervisor = Supervisor::new(|| load(&settings));
            }
        }
    }
}

#[cfg(test)]
mod tests;

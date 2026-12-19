// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! Ordinary-user console for the live image. No shell or application execution.
#![forbid(unsafe_code)]

use std::io::{self, BufRead, IsTerminal, Write};
use std::{fs, process::Command};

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

fn load() -> io::Result<Vec<Choice>> {
    live_session()?;
    Ok(softwareos_catalog::load()?
        .into_iter()
        .map(Choice::from)
        .collect())
}

fn draw(out: &mut impl Write, supervisor: &Supervisor, notice: &str) -> io::Result<()> {
    writeln!(
        out,
        "\x1b[2J\x1b[HSoftwareOS   /   Live application selector\n"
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
                    "{marker} {}   {}   {}",
                    index + 1,
                    app.name,
                    entry.version.as_deref().unwrap_or("")
                )?;
                if !entry.missing.is_empty() {
                    writeln!(out, "      Missing packages - {}", entry.missing.join(", "))?;
                } else {
                    writeln!(out, "      Installed - graphics session pending")?;
                }
            }
            writeln!(
                out,
                "\nNumber + Enter   Select application\nC + Enter        Cancel selection\nR + Enter        Reload catalog"
            )?;
            if let Some(id) = selected {
                writeln!(out, "\nSelected {id}   /   Enter to check availability")?;
            }
        }
    }
    write!(out, "\n{notice}\nChoice > ")?;
    out.flush()
}

fn main() -> io::Result<()> {
    let mut input = io::stdin().lock();
    let mut out = io::stdout().lock();
    writeln!(out, "SoftwareOS - checking session and catalog...")?;
    out.flush()?;
    let mut supervisor = Supervisor::new(load);
    let mut notice = String::new();
    loop {
        draw(&mut out, &supervisor, &notice)?;
        let mut command = String::new();
        if input.read_line(&mut command)? == 0 {
            return Ok(());
        }
        notice = supervisor.command(command.trim(), load);
    }
}

#[cfg(test)]
mod tests;

// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! Try the software list of a first start in any terminal, with a list from a file. It
//! downloads and installs nothing, and no image contains it. The list moves into the selector
//! once there is a tested source of software.
//!
//! Each line of the file has fields between tabs. Shared libraries come first:
//!   library, ID, download, disk
//!   application, ID, name, version, download, disk, library IDs, check, summary
//! The check is "tested", "expected", "limited" with what is missing, or "blocked" with the
//! reason. A colon separates the two parts.
#![forbid(unsafe_code)]

mod list;
#[allow(dead_code)]
#[path = "../../src/terminal.rs"]
mod terminal;

use list::{Answer, Check, Chooser, Size, Software};
use std::io;

fn read(text: &str) -> Option<Chooser> {
    let (mut software, mut names, mut libraries) = (Vec::new(), Vec::new(), Vec::new());
    let size = |download: &str, disk: &str| {
        Some(Size {
            download: download.parse().ok()?,
            disk: disk.parse().ok()?,
        })
    };
    for line in text.lines() {
        match line.split('\t').collect::<Vec<_>>()[..] {
            ["library", id, download, disk] => {
                names.push(id);
                libraries.push(size(download, disk)?);
            }
            [
                "application",
                id,
                name,
                version,
                download,
                disk,
                needs,
                check,
                summary,
            ] => {
                let place = |id| names.iter().position(|name| *name == id);
                software.push(Software {
                    id: id.into(),
                    name: name.into(),
                    version: version.into(),
                    summary: summary.into(),
                    size: size(download, disk)?,
                    libraries: needs
                        .split_terminator(',')
                        .map(place)
                        .collect::<Option<_>>()?,
                    check: match check.split_once(':').unwrap_or((check, "")) {
                        ("tested", "") => Check::Tested,
                        ("expected", "") => Check::Expected,
                        ("limited", limit) => Check::Limited(limit.into()),
                        ("blocked", reason) => Check::Blocked(reason.into()),
                        _ => return None,
                    },
                });
            }
            _ => return None,
        }
    }
    Some(Chooser::new(software, libraries))
}

fn main() -> io::Result<()> {
    let path = std::env::args_os().nth(1);
    let path = path.ok_or_else(|| io::Error::other("Usage: software LIST"))?;
    let mut chooser = read(&std::fs::read_to_string(path)?)
        .ok_or_else(|| io::Error::other("The list has a broken line"))?;
    let raw = terminal::Raw::new()?;
    let mut keys = terminal::Keys::new(io::stdin().lock());
    let answer = loop {
        chooser
            .page(terminal::size())
            .show(&mut io::stdout().lock())?;
        let key = match keys.next()? {
            // A program in a terminal window has to end with Ctrl+C.
            None | Some(terminal::Key::Interrupt) => break Answer::Back,
            Some(key) => key,
        };
        if let Some(answer) = chooser.press(key) {
            break answer;
        }
    };
    drop(raw);
    print!("\x1b[2J\x1b[H");
    match answer {
        Answer::Back => println!("Back, nothing chosen."),
        Answer::Continue(ids) => println!(
            "Primary first: {}\nThis is only a trial of the screen. Nothing was downloaded.",
            ids.join(", ")
        ),
    }
    Ok(())
}

// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! The way from a stick to an installation. The installer runs as root and needs the whole
//! screen, so this program only asks for it, and systemd closes this program before it starts.

use super::terminal::{self, ARROWS, Key, Keys, Page};
use std::io::{self, BufRead, Error, Read, Write};
use std::os::unix::net::UnixStream;
use std::path::Path;
use std::time::Duration;

/// systemd listens here only if the system runs from a stick or a disc.
const SOCKET: &str = "/run/softwareos/installer";
/// systemd needs a moment to close this program.
const PATIENCE: Duration = Duration::from_secs(20);

const CHOICES: [(&str, &str); 2] = [
    (
        "Try SoftwareOS",
        "Choose software and use it now. It stays in memory until you turn off the PC. No disk of \
         this PC is changed.",
    ),
    (
        "Install on a disk",
        "Put SoftwareOS on a disk. Your software and your files stay there. You choose the disk \
         and confirm it first.",
    ),
];

pub fn available() -> bool {
    Path::new(SOCKET).exists()
}

/// Give the screen to the installer. This returns only if it does not take it.
pub fn install() -> Error {
    let wait = || -> io::Result<()> {
        let mut installer = UnixStream::connect(SOCKET)?;
        installer.set_read_timeout(Some(PATIENCE))?;
        installer.read(&mut [0]).map(drop)
    };
    let cause = wait().map_or_else(|error| error.to_string(), |()| "it has ended".into());
    Error::other(format!("The installer did not open ({cause})."))
}

fn page(size: (usize, usize), current: usize) -> Page {
    let mut page = Page::new(size, "Welcome");
    page.keys(&[(ARROWS, "Move")]);
    page.steps(None, Some(("Enter", "Continue")), &[]);
    page.body()
        .text("SoftwareOS runs from this stick. What do you want to do?");
    page.body().space();
    for (index, (name, _)) in CHOICES.iter().enumerate() {
        page.body().choice(index == current, name);
    }
    page.section("Details");
    page.body().text(CHOICES[current].1);
    page
}

/// The first page of a stick. True means to install SoftwareOS and not to try it.
pub fn welcome(keys: &mut Keys<impl BufRead>, out: &mut impl Write) -> io::Result<bool> {
    let mut current = 0;
    while let Some(key) = keys.ask(|| page(terminal::size(), current).show(out))? {
        match key {
            Key::Up => current = 0,
            Key::Down => current = 1,
            Key::Enter => break,
            _ => {}
        }
    }
    Ok(current == 1)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_first_page_says_what_each_choice_does() {
        for (current, words) in [
            (0, "No disk of this PC is changed."),
            (1, "confirm it first"),
        ] {
            let text = page((25, 80), current).plain();
            assert!(
                text.contains(&format!("> {}", CHOICES[current].0)),
                "{text}"
            );
            let words = words.split(' ').next_back().unwrap();
            assert!(
                text.contains(words) && text.contains("Enter Continue"),
                "{text}"
            );
        }
    }
}

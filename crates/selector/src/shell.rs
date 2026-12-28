// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! The terminal. The console is one already, so a shell runs right on it, below the bar with the
//! logo. No compositor and no window is needed.
//!
//! `script` hands the shell a terminal of its own that is as high as the space below the bar.
//! Nothing in the shell reaches the settings or the keys of the start screen that way.

use super::scope;
use super::terminal::{Page, Raw, size};
use std::io::{self, Write};
use std::process::{Command, Stdio};

const UNIT: &str = "softwareos-terminal.scope";
/// The settings of the shell. They draw the bar again before each command.
const SHELL: &str = "exec /usr/bin/bash --rcfile /usr/share/softwareos/terminal.bash -i";

/// What draws the bar and keeps everything else below it, and the rows that are left. The cursor
/// stays where it is.
fn bar(size: (usize, usize)) -> (String, usize) {
    let page = Page::new(size, "");
    let (bar, height) = page.bar();
    // A large console has an empty row on both sides, like every other page.
    let space = usize::from(page.roomy());
    let (first, last) = (height + space + 1, size.0.saturating_sub(space));
    // Rows count from the first one below the bar, so "clear" does not reach the bar either.
    let text = format!("\x1b7\x1b[?6l{bar}\x1b[{first};{last}r\x1b[?6h\x1b8\x1b[?25h");
    (text, (last + 1).saturating_sub(first))
}

/// Run the shell until the person leaves it. Returns what to say on the start screen.
pub fn run(raw: &Raw, out: &mut impl Write) -> io::Result<String> {
    let (bar, rows) = bar(size());
    write!(out, "\x1b[0m\x1b[2J{bar}\x1b[H")?;
    out.flush()?;
    let ended = raw.lend(|| {
        scope(&[&format!("--unit={UNIT}"), "--property=TimeoutStopSec=2s"])
            .args([
                "/usr/bin/script",
                "--quiet",
                "--command",
                SHELL,
                "/dev/null",
            ])
            // The shell of the account is the start screen.
            .env("SHELL", "/usr/bin/bash")
            .env("SOFTWAREOS_BAR", bar)
            .env("SOFTWAREOS_ROWS", rows.to_string())
            .status()
    });
    // What the shell has left in the background ends with it.
    let _ = Command::new("/usr/bin/systemctl")
        .args(["--user", "--no-warn", "stop", UNIT])
        .stdin(Stdio::null())
        .output();
    let status = ended??;
    Ok(match status.success() {
        true => "Terminal closed".into(),
        false => format!("Terminal failed - {status}"),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_shell_has_the_rows_below_the_bar() {
        // Without the logo's letters, as in a test, the bar has the name.
        for (size, region, rows) in [((25, 80), "\x1b[2;25r", 24), ((48, 170), "\x1b[5;47r", 43)] {
            let (text, left) = bar(size);
            assert!(
                text.contains(region) && text.contains("SoftwareOS"),
                "{text:?}"
            );
            assert_eq!(left, rows);
            // It leaves the cursor alone, and rows count from the bar only at the end.
            assert!(text.starts_with("\x1b7\x1b[?6l") && text.ends_with("\x1b[?6h\x1b8\x1b[?25h"));
        }
    }
}

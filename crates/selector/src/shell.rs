// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! The terminal, and applications that need one. The console is one already, so a shell runs right
//! on it, below the bar with the logo. No compositor and no window is needed.
//!
//! `script` hands the shell a terminal of its own that is as high as the space below the bar.
//! Nothing in the shell reaches the settings or the keys of the start screen that way. The session
//! program does the same for an application.

use super::terminal::{Page, Raw, size};
use super::{live_session, scope};
use softwareos_selector::end;
use softwareos_selector::graphics::{APP_SCOPE, Ending, Report};
use std::io::{self, Write};
use std::path::Path;
use std::process::{Command, ExitStatus, Stdio};
use std::thread::sleep;
use std::time::{Duration, Instant};

const UNIT: &str = "softwareos-terminal.scope";
/// The session program needs less than this to end an application.
const PATIENCE: Duration = Duration::from_secs(5);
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

/// Wait for a program that has the console. Ctrl+Alt+Del ends its scope, and nothing that it has
/// left in the background stays. Returns whether the keys have ended it.
fn wait(mut command: Command, unit: &str) -> io::Result<(ExitStatus, bool)> {
    let runtime = Path::new(end::RUNTIME);
    let mut child = command.spawn()?;
    let mut asked = None;
    let status = loop {
        if let Some(status) = child.try_wait()? {
            break status;
        }
        if asked.is_none() && end::asked(runtime) {
            asked = Some(Instant::now());
        }
        // The session program ends an application itself and cleans up. This is for the rest.
        if asked.is_some_and(|since| since.elapsed() > PATIENCE || unit == UNIT) {
            stop(unit);
        }
        sleep(Duration::from_millis(50));
    };
    stop(unit);
    Ok((status, end::asked(runtime)))
}

fn stop(unit: &str) {
    let _ = Command::new("/usr/bin/systemctl")
        .args(["--user", "--no-warn", "stop", unit])
        .stdin(Stdio::null())
        .output();
}

/// Run the shell until the person leaves it. Returns what to say on the start screen.
pub fn run(raw: &Raw, out: &mut impl Write) -> io::Result<String> {
    end::forget(Path::new(end::RUNTIME));
    let (bar, rows) = bar(size());
    write!(out, "\x1b[0m\x1b[2J{bar}\x1b[H")?;
    out.flush()?;
    let (status, ended) = raw.lend(|| {
        let mut shell = scope(&[
            &format!("--unit={UNIT}"),
            "--property=TimeoutStopSec=2s",
            // An interactive shell ignores the usual signal.
            "--property=SendSIGHUP=yes",
        ]);
        shell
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
            .env("SOFTWAREOS_ROWS", rows.to_string());
        wait(shell, UNIT)
    })??;
    Ok(match status.success() {
        _ if ended => format!("Terminal ended with {}", end::KEYS),
        true => "Terminal closed".into(),
        false => format!("Terminal failed - {status}"),
    })
}

/// Run an application without a window, such as Vim. It gets the whole console, because a program
/// like that draws on every row. Returns what to say on the start screen.
pub fn program(raw: &Raw, id: &str, name: &str) -> io::Result<String> {
    live_session()?;
    print!(
        "\x1b[0m\x1b[2J\x1b[H\x1b[?25hStarting {name}. {} ends it at any time.\r\n",
        end::KEYS
    );
    io::stdout().flush()?;
    let (status, ended) = raw.lend(|| {
        let mut session = scope(&[
            &format!("--unit={APP_SCOPE}"),
            "--property=TimeoutStopSec=2s",
        ]);
        session.args(["/usr/bin/softwareos-session", id]);
        wait(session, APP_SCOPE)
    })??;
    let ending = match status.success() {
        _ if ended => Ending::Ended,
        true => Ending::Closed,
        false => Ending::Failed(status),
    };
    Ok(Report::console(ending).describe(name))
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

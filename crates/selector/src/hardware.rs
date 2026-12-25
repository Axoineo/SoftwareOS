// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

use super::terminal::{self, Key, Keys, Page, Style, UP};
use super::{in_scope, last_lines};
use std::io::{self, BufRead, Write};
use std::os::unix::process::ExitStatusExt;
use std::path::Path;
use std::process::Output;

const HELPER: &str = "/usr/lib/softwareos/hardware_console.py";

pub fn available() -> bool {
    Path::new(HELPER).is_file()
}

pub fn show(keys: &mut Keys<impl BufRead>, out: &mut impl Write, watch: bool) -> io::Result<()> {
    let (action, message) = if watch {
        (
            "watch",
            "Watching displays for 60 seconds. Disconnect and reconnect an external display.",
        )
    } else {
        ("report", "Checking graphics hardware...")
    };
    let mut page = Page::new(terminal::size(), "Hardware report");
    page.body.text(message);
    page.show(out)?;
    let result = in_scope(&[
        "--unit=softwareos-hardware.scope",
        "--property=RuntimeMaxSec=150s",
        "/usr/bin/python3",
        "-IB",
        HELPER,
        action,
    ])?;
    if !result.status.success() {
        return Err(failure(&result));
    }
    keys.forget()?;
    display(keys, out, &result.stdout, terminal::size())
}

/// Say why the helper failed. The live system has no shell to look any further.
fn failure(result: &Output) -> io::Error {
    let status = match result.status.signal() {
        Some(15) => "stopped by the 150 second limit".into(),
        _ => result.status.to_string(),
    };
    let detail = last_lines(&result.stderr, 3);
    io::Error::other(format!("{status} {detail}").trim_end().to_string())
}

fn display(
    keys: &mut Keys<impl BufRead>,
    out: &mut impl Write,
    bytes: &[u8],
    size: (usize, usize),
) -> io::Result<()> {
    // The console action emits printable ASCII. Never interpret device labels as
    // terminal control codes, even if a future formatter breaks its contract.
    if bytes.is_empty()
        || bytes.len() > 16384
        || !bytes.iter().all(|b| *b == b'\n' || (32..=126).contains(b))
    {
        return Err(io::Error::other("Invalid hardware report"));
    }
    let lines: Vec<_> = std::str::from_utf8(bytes).unwrap().lines().collect();
    if lines.len() > 145 || lines.iter().any(|line| line.len() > 76) {
        return Err(io::Error::other("Hardware report exceeds display limits"));
    }
    let help = 6; // The number of the page, the next step and the keys, with a space above each
    let height = Page::new(size, "").free().saturating_sub(help).max(1);
    let last = lines.len().div_ceil(height) - 1;
    let mut index = 0;
    loop {
        let mut page = Page::new(size, "Hardware report");
        for line in lines.iter().skip(index * height).take(height) {
            page.body.line(Style::Plain, line);
        }
        let number = format!("Hardware report, page {} of {}", index + 1, last + 1);
        let mut keys_here = Vec::new();
        if index > 0 {
            keys_here.push((UP, "Previous page"));
        }
        let next = if index < last {
            keys_here.push(("Esc", "Return"));
            "Press Enter for next page"
        } else {
            "Press Enter to return"
        };
        page.foot.space();
        page.foot.line(Style::Plain, &number);
        page.foot.space();
        page.foot.keys(&keys_here, next);
        page.show(out)?;
        match keys.next()? {
            Some(Key::Enter) if index == last => break,
            Some(Key::Enter | Key::Down | Key::PageDown) => index = (index + 1).min(last),
            Some(Key::Up | Key::PageUp) => index = index.saturating_sub(1),
            None | Some(Key::Escape | Key::Char('q' | 'Q')) => break,
            Some(_) => {}
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_failed_helper_names_its_cause() {
        let run = |program: &str, args: &[&str]| {
            let output = std::process::Command::new(program).args(args).output();
            failure(&output.unwrap()).to_string()
        };
        let code = "raise ValueError('x' * 300 + ' no such card \x1b[2J')";
        let message = run("/usr/bin/python3", &["-IBc", code]);
        assert!(message.starts_with("exit status: 1 "), "{message}");
        assert!(message.ends_with(" no such card [2J"), "{message}");
        assert!(message.len() < 280, "{message}");
        assert_eq!(run("/usr/bin/sh", &["-c", "exit 3"]), "exit status: 3");
        assert_eq!(
            run("/usr/bin/sh", &["-c", "kill -TERM $$"]),
            "stopped by the 150 second limit"
        );
    }

    /// The pages that these keys show, and the keys left for the menu.
    fn pages(bytes: &[u8], report: &str, size: (usize, usize)) -> (Vec<String>, Option<Key>) {
        let (mut keys, mut out) = (Keys::new(bytes), Vec::new());
        display(&mut keys, &mut out, report.as_bytes(), size).unwrap();
        let text = String::from_utf8(out).unwrap();
        let pages = text.split("\x1b[1;1H").skip(1).map(str::to_owned);
        (pages.collect(), keys.next().unwrap())
    }

    #[test]
    fn report_is_paged_and_quit_does_not_feed_a_launch() {
        let small = (25, 80);
        let report = "summary\n".repeat(20) + "last line\n";
        let (shown, left) = pages(b"Q\n", &report, small);
        assert_eq!(shown.len(), 1);
        assert!(shown[0].contains("1 of 2") && shown[0].contains("[ Press Enter for next page ]"));
        assert!(shown[0].contains("Return") && !shown[0].contains("Previous page"));
        assert!(!shown[0].contains("last line"));
        assert_eq!(left, Some(Key::Enter), "the menu decides about later keys");
        let (shown, left) = pages(b"\n\n", &report, small);
        assert!(shown[1].contains("2 of 2") && shown[1].contains("last line"));
        assert!(
            shown[1].contains("Previous page") && shown[1].contains("[ Press Enter to return ]")
        );
        assert_eq!((shown.len(), left), (2, None));
        // Back, a key without a meaning, forward past the end and Esc.
        let (shown, _) = pages(b"\x1b[B\x1b[A?\x1b[6~\x1b[6~\x1b", &report, small);
        let numbers: Vec<_> = shown.iter().map(|page| page.contains("2 of 2")).collect();
        assert_eq!(numbers, [false, true, false, false, true, true]);
        // A large console shows everything at once. The smallest still has a line per page.
        let (shown, _) = pages(b"\n", &report, (67, 240));
        assert!(shown[0].contains("1 of 1") && shown[0].contains("last line"));
        assert!(pages(b"q", &report, (3, 40)).0[0].contains("1 of 21"));
    }

    #[test]
    fn reject_unsafe_or_unbounded_console_data_before_output() {
        for data in [
            Vec::new(),
            b"normal\n\x1b[2J".to_vec(),
            b"card\rspoof".to_vec(),
            vec![0xff],
            vec![b'a'; 77],
            vec![b'\n'; 146],
            vec![b'a'; 16385],
        ] {
            let mut out = Vec::new();
            let mut keys = Keys::new(io::empty());
            assert!(display(&mut keys, &mut out, &data, (25, 80)).is_err());
            assert!(out.is_empty());
        }
    }
}

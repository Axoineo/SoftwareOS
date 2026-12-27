// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

use super::terminal::{self, DOWN, Key, Keys, Page, Style, UP};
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
    page.body().text(message);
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
    if lines.len() > 145 || lines.iter().any(|line| line.len() > 72) {
        return Err(io::Error::other("Hardware report exceeds display limits"));
    }
    let mut empty = Page::new(size, "");
    empty.steps(Some(("Esc", "Exit")), None, &[]);
    let pages = split(&lines, empty.free().max(1));
    let last = pages.len() - 1;
    let mut index = 0;
    loop {
        let title = format!("Hardware report, page {} of {}", index + 1, last + 1);
        let mut page = Page::new(size, &title);
        for line in pages[index] {
            let style = if is_title(line) {
                Style::Title
            } else {
                Style::Plain
            };
            page.body().line(style, line);
        }
        // Only the pages that exist. A single page has neither key.
        let mut turn = Vec::new();
        if index > 0 {
            turn.push((UP, "Previous page"));
        }
        if index < last {
            turn.push((DOWN, "Next page"));
        }
        page.steps(Some(("Esc", "Exit")), None, &turn);
        page.show(out)?;
        match keys.wait()? {
            Some(Key::Down | Key::PageDown) => index = (index + 1).min(last),
            Some(Key::Up | Key::PageUp) => index = index.saturating_sub(1),
            Some(Key::Home) => index = 0,
            Some(Key::End) => index = last,
            None | Some(Key::Escape) => break,
            Some(_) => {}
        }
    }
    Ok(())
}

/// The report indents what belongs to a title.
fn is_title(line: &str) -> bool {
    !line.is_empty() && !line.starts_with(' ')
}

/// Pages of at most this many lines. A part of the report moves to the next page as a whole if it
/// fits there.
fn split<'a>(lines: &'a [&'a str], height: usize) -> Vec<&'a [&'a str]> {
    let mut pages = Vec::new();
    let mut rest = lines;
    while rest.len() > height {
        let title = (1..=height).rev().find(|line| is_title(rest[*line]));
        // Without the empty line above the title, which would end the page.
        let end = title.unwrap_or(height);
        let (page, more) = rest.split_at(end);
        pages.push(page);
        rest = more;
    }
    pages.push(rest);
    pages
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_part_of_the_report_stays_together() {
        let text = "One\n  a\n  b\n\nTwo\n  c\n  d\n  e\n  f\n  g\n  h\n\nThree\n  i";
        let lines: Vec<_> = text.lines().collect();
        let firsts = |height| -> Vec<_> {
            let pages = split(&lines, height);
            assert!(
                pages
                    .iter()
                    .all(|page| page.len() <= height && !page.is_empty())
            );
            assert_eq!(pages.concat(), lines);
            pages.iter().map(|page| page[0].trim()).collect()
        };
        assert_eq!(firsts(14), ["One"]);
        assert_eq!(firsts(9), ["One", "Two", "Three"]);
        // Too long for one page, so it goes on over the next one.
        assert_eq!(firsts(5), ["One", "Two", "g"]);
        assert_eq!(firsts(1).len(), 14);
    }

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
        (pages.collect(), keys.wait().unwrap())
    }

    #[test]
    fn report_is_paged_and_quit_does_not_feed_a_launch() {
        let small = (25, 80);
        let report = "  summary\n".repeat(43) + "  last line\n";
        let (shown, left) = pages(b"\x1b", &report, small);
        assert_eq!((shown.len(), left), (1, None));
        assert!(shown[0].contains("page 1 of 3") && !shown[0].contains("last line"));
        // Forward, back, keys without a meaning here, forward past the end, home and end.
        let keys = b"\x1b[B\x1b[A?\n\x1b[6~\x1b[6~\x1b[6~\x1b[H\x1b[F";
        let (shown, _) = pages(keys, &report, small);
        let numbers = shown
            .iter()
            .map(|page| (1..=3).find(|n| page.contains(&format!("page {n} of 3"))));
        let numbers: Vec<_> = numbers.flatten().collect();
        assert_eq!(numbers, [1, 2, 1, 1, 1, 2, 3, 3, 1, 3]);
        assert!(shown[6].contains("last line"));
        // Each page names only the pages that it can turn to, and always the way out.
        for (page, previous, next) in [(0, false, true), (1, true, true), (6, true, false)] {
            assert_eq!(shown[page].contains("Previous page"), previous);
            assert_eq!(shown[page].contains("Next page"), next);
            assert!(shown[page].contains("Exit"));
        }
        // A large console shows everything at once. The smallest still has a line per page.
        let (shown, _) = pages(b"\x1b", &report, (67, 240));
        assert!(shown[0].contains("1 of 1") && shown[0].contains("last line"));
        assert!(shown[0].contains("Exit") && !shown[0].contains("Next page"));
        assert!(pages(b"\x1b", &report, (4, 40)).0[0].contains("1 of 44"));
    }

    #[test]
    fn reject_unsafe_or_unbounded_console_data_before_output() {
        for data in [
            Vec::new(),
            b"normal\n\x1b[2J".to_vec(),
            b"card\rspoof".to_vec(),
            vec![0xff],
            vec![b'a'; 73],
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

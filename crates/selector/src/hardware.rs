// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

use super::{in_scope, last_lines};
use std::io::{self, BufRead, Write};
use std::os::unix::process::ExitStatusExt;
use std::path::Path;
use std::process::Output;

const HELPER: &str = "/usr/lib/softwareos/hardware_console.py";
const PAGE: usize = 16;

pub fn available() -> bool {
    Path::new(HELPER).is_file()
}

pub fn show(input: &mut impl BufRead, out: &mut impl Write, watch: bool) -> io::Result<()> {
    let action = if watch {
        writeln!(
            out,
            "Watching displays for 60 seconds. Disconnect and reconnect an external display."
        )?;
        "watch"
    } else {
        writeln!(out, "Checking graphics hardware...")?;
        "report"
    };
    out.flush()?;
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
    display(input, out, &result.stdout)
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

fn display(input: &mut impl BufRead, out: &mut impl Write, bytes: &[u8]) -> io::Result<()> {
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
    let pages = lines.len().div_ceil(PAGE);
    for (index, page) in lines.chunks(PAGE).enumerate() {
        writeln!(
            out,
            "\x1b[2J\x1b[HSoftwareOS   /   Hardware report   /   {} of {pages}\n",
            index + 1
        )?;
        for line in page {
            writeln!(out, "{line}")?;
        }
        if index + 1 == pages {
            write!(out, "\nEnter to return > ")?;
        } else {
            write!(out, "\nEnter for next page   /   Q + Enter to return > ")?;
        }
        out.flush()?;
        let mut answer = String::new();
        if input.read_line(&mut answer)? == 0 || answer.trim().eq_ignore_ascii_case("q") {
            break;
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

    #[test]
    fn report_is_paged_and_quit_does_not_feed_a_launch() {
        let report = "summary\n".repeat(PAGE) + "last line\n";
        let mut out = Vec::new();
        let mut input = &b"Q\n2\n"[..];
        display(&mut input, &mut out, report.as_bytes()).unwrap();
        let first = String::from_utf8(out).unwrap();
        assert!(first.contains("1 of 2"));
        assert!(!first.contains("last line"));
        assert_eq!(input, b"2\n");
        let mut out = Vec::new();
        display(&mut &b"\n\n"[..], &mut out, report.as_bytes()).unwrap();
        let all = String::from_utf8(out).unwrap();
        assert!(all.contains("2 of 2"));
        assert!(all.contains("last line"));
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
            assert!(display(&mut io::empty(), &mut out, &data).is_err());
            assert!(out.is_empty());
        }
    }
}

// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

use super::in_scope;
use std::io::{self, BufRead, Write};
use std::path::Path;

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
        return Err(io::Error::other("Hardware report could not run"));
    }
    display(input, out, &result.stdout)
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

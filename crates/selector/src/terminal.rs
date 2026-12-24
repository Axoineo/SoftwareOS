// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! Keys and pages for the text screens on tty1, without a terminal library.

use std::io::{self, BufRead, ErrorKind, Write};
use std::ops::Range;
use std::process::{Command, Stdio};

/// Text stays readable in the middle of a wide screen.
const WIDTH: usize = 100;
/// From this height on, a page has room for more space between its parts.
const ROOMY: usize = 30;

pub fn stty(args: &[&str]) -> io::Result<String> {
    let result = Command::new("/usr/bin/stty")
        .args(args)
        .stdin(Stdio::inherit())
        .output()?;
    if !result.status.success() {
        return Err(io::Error::other("cannot change the terminal settings"));
    }
    Ok(String::from_utf8_lossy(&result.stdout).trim().to_owned())
}

/// Rows and columns, or the smallest console if the terminal does not say. Ask again for each
/// page, because a graphics driver that loads late changes the size of the console.
pub fn size() -> (usize, usize) {
    let text = stty(&["size"]).unwrap_or_default();
    let numbers: Vec<_> = text
        .split(' ')
        .filter_map(|number| number.parse().ok())
        .collect();
    match numbers[..] {
        [rows, columns] if rows > 0 && columns > 0 => (rows, columns),
        _ => (25, 80),
    }
}

/// While this exists, every key arrives at once and is not printed.
pub struct Raw(String);

impl Raw {
    pub fn new() -> io::Result<Self> {
        let raw = Self(stty(&["-g"])?);
        stty(&[
            "-icanon", "-echo", "-isig", "-iexten", "-ixon", "min", "1", "time", "0",
        ])?;
        print!("\x1b[?25l");
        Ok(raw)
    }
}

impl Drop for Raw {
    fn drop(&mut self) {
        println!("\x1b[0m\x1b[?25h");
        let _ = stty(&[&self.0]);
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Key {
    Up,
    Down,
    Left,
    Right,
    PageUp,
    PageDown,
    Home,
    End,
    Enter,
    Tab,
    BackTab,
    Backspace,
    Escape,
    /// Ctrl+C. No screen of SoftwareOS ends with it.
    Interrupt,
    Char(char),
    Unknown,
}

/// The first key and its length in bytes. The console sends a sequence in one piece, so a
/// lone escape byte is the Esc key and only a started sequence waits for its end.
fn decode(bytes: &[u8]) -> Option<(Key, usize)> {
    let key = match bytes {
        [b'\r' | b'\n', ..] => Key::Enter,
        [b'\t', ..] => Key::Tab,
        [3, ..] => Key::Interrupt,
        [8 | 127, ..] => Key::Backspace,
        [c @ b' '..=b'~', ..] => Key::Char(*c as char),
        [27, b'[', b'[', rest @ ..] => return rest.first().map(|_| (Key::Unknown, 4)),
        [27, b'[' | b'O', rest @ ..] => {
            let end = rest.iter().position(|c| (b'@'..=b'~').contains(c))?;
            let key = match (rest[end], &rest[..end]) {
                (b'A', _) => Key::Up,
                (b'B', _) => Key::Down,
                (b'C', _) => Key::Right,
                (b'D', _) => Key::Left,
                (b'H', _) | (b'~', b"1" | b"7") => Key::Home,
                (b'F', _) | (b'~', b"4" | b"8") => Key::End,
                (b'~', b"5") => Key::PageUp,
                (b'~', b"6") => Key::PageDown,
                (b'Z', _) => Key::BackTab,
                _ => Key::Unknown,
            };
            return Some((key, end + 3));
        }
        // Alt with another key, which no screen uses.
        [27, 32..=126, ..] => return Some((Key::Unknown, 2)),
        [27, ..] => Key::Escape,
        [_, ..] => Key::Unknown,
        [] => return None,
    };
    Some((key, 1))
}

pub struct Keys<R> {
    input: R,
    bytes: Vec<u8>,
}

impl<R: BufRead> Keys<R> {
    pub fn new(input: R) -> Self {
        Self {
            input,
            bytes: Vec::new(),
        }
    }

    /// Wait for a key. None means that the terminal is gone.
    pub fn next(&mut self) -> io::Result<Option<Key>> {
        loop {
            if let Some((key, length)) = decode(&self.bytes) {
                self.bytes.drain(..length);
                return Ok(Some(key));
            }
            if self.read()? == 0 {
                return Ok(None);
            }
        }
    }

    fn read(&mut self) -> io::Result<usize> {
        loop {
            match self.input.fill_buf() {
                Ok(read) => {
                    let count = read.len();
                    self.bytes.extend_from_slice(read);
                    self.input.consume(count);
                    return Ok(count);
                }
                Err(error) if error.kind() == ErrorKind::Interrupted => {}
                Err(error) => return Err(error),
            }
        }
    }

    /// Drop the keys pressed while something else had the screen. A second Enter must not
    /// start an application again after it closes.
    pub fn forget(&mut self) -> io::Result<()> {
        stty(&["min", "0"])?;
        let drained = loop {
            match self.read() {
                Ok(0) => break Ok(()),
                Ok(_) => {}
                Err(error) => break Err(error),
            }
        };
        self.bytes.clear();
        stty(&["min", "1"])?;
        drained
    }
}

/// Printable ASCII only, so that no data can move the cursor or change a color.
fn clean(text: &str) -> String {
    text.chars()
        .map(|c| match c {
            ' '..='~' => c,
            _ if c.is_control() => ' ',
            _ => '?',
        })
        .collect()
}

/// Cut or fill a text to exactly this width.
pub fn cell(text: &str, width: usize) -> String {
    let mut text = clean(text);
    if text.len() > width {
        text.truncate(width.saturating_sub(3));
        text.push_str(&"..."[..width.min(3)]);
    }
    format!("{text:<width$}")
}

/// One text at each side of a line. The left one is cut first.
pub fn sides(left: &str, right: &str, width: usize) -> String {
    let right = clean(right);
    let space = width.saturating_sub(right.len() + 2);
    cell(&format!("{}  {right}", cell(left, space)), width)
}

/// The part of a long list to show, with the current entry near its middle.
pub fn window(current: usize, count: usize, height: usize) -> Range<usize> {
    let first = current
        .saturating_sub(height / 2)
        .min(count.saturating_sub(height));
    first..(first + height).min(count)
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Style {
    Plain,
    Title,
    Faint,
    Current,
}

pub struct Line {
    pub style: Style,
    pub indent: usize,
    pub text: String,
}

/// Lines from top to bottom, never wider than the text column.
pub struct Lines {
    width: usize,
    lines: Vec<Line>,
}

impl Lines {
    pub fn push(&mut self, line: Line) {
        self.lines.push(line);
    }

    /// One line across the column, cut if it is too long.
    pub fn line(&mut self, style: Style, text: &str) {
        self.push(Line {
            style,
            indent: 0,
            text: cell(text, self.width),
        });
    }

    pub fn space(&mut self) {
        self.line(Style::Plain, "");
    }

    /// A message of any length, wrapped between words.
    pub fn text(&mut self, text: &str) {
        let mut line = String::new();
        for word in clean(text).split_whitespace() {
            // Even a word without spaces has to stay readable to its end.
            for part in word.as_bytes().chunks(self.width) {
                if !line.is_empty() {
                    if line.len() + 1 + part.len() > self.width {
                        self.line(Style::Plain, &line);
                        line.clear();
                    } else {
                        line.push(' ');
                    }
                }
                line.push_str(&String::from_utf8_lossy(part));
            }
        }
        self.line(Style::Plain, &line);
    }
}

/// One screen with a title bar, a body and lines that stay at the bottom.
pub struct Page {
    rows: usize,
    columns: usize,
    title: Lines,
    pub body: Lines,
    pub foot: Lines,
}

impl Page {
    pub fn new((rows, columns): (usize, usize), title: &str) -> Self {
        let width = columns.saturating_sub(4).clamp(1, WIDTH);
        let part = || Lines {
            width,
            lines: Vec::new(),
        };
        let mut page = Self {
            rows,
            columns,
            title: part(),
            body: part(),
            foot: part(),
        };
        let edge = page.roomy().then_some("");
        let title = sides("SoftwareOS", title, width);
        for text in edge.into_iter().chain([&*title]).chain(edge) {
            page.title.line(Style::Title, text);
        }
        page.title.space();
        page
    }

    pub fn width(&self) -> usize {
        self.body.width
    }

    pub fn roomy(&self) -> bool {
        self.rows >= ROOMY
    }

    /// Rows that neither part uses yet.
    pub fn free(&self) -> usize {
        let used = [&self.title, &self.body, &self.foot].map(|part| part.lines.len());
        self.rows
            .saturating_sub(used.iter().sum::<usize>() + usize::from(self.roomy()))
    }

    /// Every row of the screen. A small console cuts the body, never the foot. A large one
    /// leaves the last row empty, because some screens hide their edge.
    pub fn lines(&self) -> Vec<Option<&Line>> {
        let foot = self.foot.lines.len() + usize::from(self.roomy());
        let above = self.rows.saturating_sub(foot);
        let mut lines: Vec<_> = (self.title.lines.iter().chain(&self.body.lines))
            .take(above)
            .map(Some)
            .collect();
        lines.resize_with(above, || None);
        lines.extend(self.foot.lines.iter().map(Some));
        lines.resize_with(self.rows, || None);
        lines
    }

    pub fn show(&self, out: &mut impl Write) -> io::Result<()> {
        let margin = self.columns.saturating_sub(self.width()) / 2;
        let mut current = 1;
        for (row, line) in self.lines().into_iter().enumerate() {
            write!(out, "\x1b[{};1H", row + 1)?;
            if let Some(line) = line {
                let left = margin + line.indent;
                let text = &line.text;
                match line.style {
                    Style::Plain => write!(out, "{:left$}{text}", "")?,
                    // The color reaches both edges of the screen.
                    Style::Title => write!(out, "\x1b[1;37;44m{:left$}{text}\x1b[K\x1b[0m", "")?,
                    Style::Faint => write!(out, "{:left$}\x1b[90m{text}\x1b[0m", "")?,
                    Style::Current => {
                        write!(out, "{:left$}\x1b[7m{text}\x1b[0m", "")?;
                        current = row + 1;
                    }
                }
                if line.style == Style::Title {
                    continue;
                }
            }
            write!(out, "\x1b[K")?;
        }
        // Screen readers and braille displays follow the hidden cursor.
        write!(out, "\x1b[{current};{}H", margin + 1)?;
        out.flush()
    }
}

#[cfg(test)]
impl Page {
    /// The words on the screen, as a person reads them.
    pub fn plain(&self) -> String {
        let lines = self.lines().into_iter().flatten();
        lines
            .map(|line| line.text.trim_end().to_owned() + "\n")
            .collect()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn keys(bytes: &[u8]) -> Vec<Key> {
        let mut keys = Keys::new(bytes);
        std::iter::from_fn(|| keys.next().unwrap()).collect()
    }

    #[test]
    fn console_keys_are_decoded() {
        use Key::*;
        assert_eq!(keys(b"\x1b[A\x1b[B\x1b[C\x1b[D"), [Up, Down, Right, Left]);
        assert_eq!(keys(b"\x1bOA\x1b[H\x1bOF\x1b[Z"), [Up, Home, End, BackTab]);
        assert_eq!(
            keys(b"\x1b[1~\x1b[4~\x1b[5~\x1b[6~\x1b[2~\x1b[3~"),
            [Home, End, PageUp, PageDown, Unknown, Unknown]
        );
        assert_eq!(
            keys(b"\r\n\t\x7f\x08"),
            [Enter, Enter, Tab, Backspace, Backspace]
        );
        assert_eq!(keys(b"a \x1b"), [Char('a'), Char(' '), Escape]);
        // Function keys, Alt with a letter, control keys and other bytes never act as text.
        assert_eq!(keys(b"\x1b[[Ax"), [Unknown, Char('x')]);
        assert_eq!(keys(b"\x1b[15~\x1bg\x04\xc3"), [Unknown; 4]);
        assert_eq!(keys(b"\x03"), [Interrupt]);
        assert_eq!(keys(b"\x1b\x1b"), [Escape, Escape]);
        assert_eq!(keys(b"\x1b[5"), []);
    }

    #[test]
    fn a_sequence_can_arrive_in_two_pieces() {
        let mut keys = Keys::new(io::BufReader::with_capacity(3, &b"\x1b[6~q"[..]));
        assert_eq!(keys.next().unwrap(), Some(Key::PageDown));
        assert_eq!(keys.next().unwrap(), Some(Key::Char('q')));
        assert_eq!(keys.next().unwrap(), None);
    }

    #[test]
    fn data_cannot_leave_its_line() {
        assert_eq!(cell("a\x1b[2J\nb\u{e9}", 9), "a [2J b? ");
        assert_eq!(cell("Long name", 6), "Lon...");
        assert_eq!(cell("Long name", 2), "..");
        assert_eq!(sides("left", "right", 14), "left     right");
        assert_eq!(sides("a long left side", "right", 14), "a lo...  right");
        assert_eq!(sides("left", "right", 3).len(), 3);
    }

    #[test]
    fn long_messages_wrap_without_losing_a_word() {
        let mut page = Page::new((25, 24), "Test");
        let message = "cannot open /a/very/long/path/without/spaces now";
        page.body.text(message);
        let lines: Vec<_> = page.lines()[2..]
            .iter()
            .flatten()
            .map(|l| l.text.trim())
            .collect();
        assert!(lines.iter().all(|line| line.len() <= 20));
        assert_eq!(lines.concat().replace(' ', ""), message.replace(' ', ""));
    }

    #[test]
    fn the_list_moves_under_a_centered_entry() {
        assert_eq!(window(0, 2, 10), 0..2);
        assert_eq!(window(4, 100, 10), 0..10);
        assert_eq!(window(50, 100, 10), 45..55);
        assert_eq!(window(99, 100, 10), 90..100);
        assert_eq!(window(3, 100, 0), 3..3);
        assert_eq!(window(0, 0, 10), 0..0);
    }

    #[test]
    fn every_page_fits_its_console() {
        for size in [(25, 80), (67, 240), (10, 40), (3, 5), (1, 1)] {
            let mut page = Page::new(size, "Test");
            for number in 0..80 {
                page.body.line(Style::Plain, &format!("line {number}"));
            }
            page.body.line(Style::Current, "current");
            page.foot.text("kept at the bottom");
            assert_eq!(page.lines().len(), size.0);
            let mut out = Vec::new();
            page.show(&mut out).unwrap();
            let text = String::from_utf8(out).unwrap();
            assert!(!text.contains('\n'), "a new line could scroll the screen");
            if size.0 > 5 {
                assert!(page.plain().contains("kept at the bottom"));
            }
        }
    }
}

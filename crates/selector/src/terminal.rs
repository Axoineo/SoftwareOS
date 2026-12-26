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
/// Between two keys in a row
const GAP: usize = 3;
/// The only signs on a page that are not ASCII. The kernel's own console fonts have them.
pub const ARROWS: &str = "\u{2191} \u{2193}";
pub const UP: &str = "\u{2191}";
pub const DOWN: &str = "\u{2193}";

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

    /// While work goes on, let `next` return None after a tenth of a second without a key.
    pub fn hurry(&self, on: bool) -> io::Result<()> {
        let (count, tenths) = if on { ("0", "1") } else { ("1", "0") };
        stty(&["min", count, "time", tenths]).map(drop)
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
    Key,
}

impl Style {
    fn code(self) -> &'static str {
        match self {
            Style::Plain => "",
            Style::Title => "\x1b[1;37;44m",
            Style::Faint => "\x1b[90m",
            Style::Current | Style::Key => "\x1b[7m",
        }
    }
}

/// One row, from left to right
type Line = Vec<(Style, String)>;

fn length(parts: &[(Style, String)]) -> usize {
    parts.iter().map(|(_, text)| text.chars().count()).sum()
}

/// A key and what it does. Both are fixed texts, because they are not cleaned.
pub type Hint = (&'static str, &'static str);

/// Some keys next to each other
fn beside(hints: &[Hint]) -> Line {
    let mut line = Line::new();
    for (key, action) in hints {
        if !line.is_empty() {
            line.push(gap(GAP));
        }
        line.push((Style::Key, format!(" {key} ")));
        line.push((Style::Plain, format!(" {action}")));
    }
    line
}

fn gap(width: usize) -> (Style, String) {
    (Style::Plain, " ".repeat(width))
}

/// Lines from top to bottom, never wider than the text column.
pub struct Lines {
    width: usize,
    lines: Vec<Line>,
}

impl Lines {
    /// Some parts in one row, cut at the end of the column.
    fn row(&mut self, mut parts: Line) {
        let mut free = self.width;
        for (_, text) in &mut parts {
            *text = text.chars().take(free).collect();
            free -= text.chars().count();
        }
        self.lines.push(parts);
    }

    /// One line across the column, cut if it is too long.
    pub fn line(&mut self, style: Style, text: &str) {
        self.row(vec![(style, cell(text, self.width))]);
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

    /// The keys that work inside this page. They stand right above the last row.
    pub fn keys(&mut self, hints: &[Hint]) {
        self.hints(hints);
        self.space();
    }

    /// Keys in as many rows as they need
    fn hints(&mut self, hints: &[Hint]) {
        let mut first = 0;
        for end in 1..=hints.len() {
            if end == hints.len() || length(&beside(&hints[first..=end])) > self.width {
                self.row(beside(&hints[first..end]));
                first = end;
            }
        }
    }

    /// The keys that lead away from this page. They are the last row of every screen, and each
    /// has one place: Esc leaves on the left, Enter goes on in the middle, and the arrows turn
    /// pages on the right.
    pub fn steps(&mut self, leave: Option<Hint>, next: Option<Hint>, pages: &[Hint]) {
        let parts = [leave.as_slice(), next.as_slice(), pages];
        let [left, middle, right] = parts.map(beside);
        let (center, edge) = (
            self.width.saturating_sub(length(&middle)) / 2,
            self.width.saturating_sub(length(&right)),
        );
        let mut row = Line::new();
        for (start, part) in [(0, left), (center, middle), (edge, right)] {
            if part.is_empty() {
                continue;
            }
            let used = length(&row);
            if used > 0 && used + GAP > start {
                // Too narrow for three places, so no key loses its action.
                return self.hints(&parts.concat());
            }
            row.push(gap(start - used));
            row.extend(part);
        }
        self.row(row);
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
            let mut left = margin;
            for (style, text) in line.into_iter().flatten() {
                match style {
                    // The color reaches both edges of the screen.
                    Style::Title => write!(out, "{}{:left$}{text}\x1b[K", style.code(), "")?,
                    _ => write!(out, "{:left$}{}{text}", "", style.code())?,
                }
                write!(out, "\x1b[0m")?;
                if *style == Style::Current {
                    current = row + 1;
                }
                left = 0;
            }
            if !matches!(line.and_then(|line| line.first()), Some((Style::Title, _))) {
                write!(out, "\x1b[K")?;
            }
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
        let line = |line: &Line| {
            let text: String = line
                .iter()
                .map(|(style, text)| match style {
                    Style::Key => text.trim(),
                    _ => text,
                })
                .collect();
            text.trim_end().to_owned() + "\n"
        };
        self.lines().into_iter().flatten().map(line).collect()
    }

    /// The first text with this style
    pub fn styled(&self, wanted: Style) -> Option<&str> {
        let mut parts = self.lines().into_iter().flatten().flatten();
        let part = parts.find(|(style, _)| *style == wanted);
        part.map(|(_, text)| text.trim_end())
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
        assert_eq!(keys(b"\x1bOA\x1b[H\x1bOF\x1b[Z"), [Up, Home, End, Unknown]);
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
        let text = page.plain();
        let lines: Vec<_> = text.lines().skip(2).collect();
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
    fn each_step_has_its_place_in_the_last_row() {
        let foot = |columns: usize, next: Option<Hint>, pages: &[Hint]| {
            let mut page = Page::new((10, columns), "Test");
            page.foot.steps(Some(("Esc", "Exit")), next, pages);
            assert_eq!(page.styled(Style::Key), Some(" Esc"));
            page.plain().lines().skip(2).collect::<Vec<_>>().join("\n")
        };
        let next = Some(("Enter", "Continue"));
        let pages = [(UP, "Previous page"), (DOWN, "Next page")];
        // The words are two columns further left than on the screen for each key before them,
        // because a key has a space on both sides there.
        let row = foot(104, next, &pages);
        assert_eq!(row.find("Enter Continue"), Some(42 - 2));
        assert!(row.starts_with("Esc Exit   "));
        assert!(row.ends_with("   \u{2191} Previous page   \u{2193} Next page"));
        // Without a step the others stay where they are.
        assert_eq!(
            foot(104, next, &[]),
            row[..row.find("Continue").unwrap() + 8]
        );
        let paged = foot(80, None, &pages);
        assert!(paged.starts_with("Esc Exit   ") && paged.ends_with(" Next page"));
        assert_eq!(paged.lines().count(), 1);
        // A narrow console needs more rows.
        assert_eq!(
            foot(44, next, &pages),
            "Esc Exit   Enter Continue\n\u{2191} Previous page   \u{2193} Next page"
        );
        let mut page = Page::new((10, 80), "Test");
        page.foot.steps(None, None, &[]);
        assert_eq!(page.plain().trim_end().lines().count(), 1);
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
            page.foot.keys(&[(ARROWS, "Move"), ("R", "Reload")]);
            page.foot.steps(
                Some(("Esc", "Back")),
                Some(("Enter", "Continue")),
                &[(UP, "Previous page"), (DOWN, "Next page")],
            );
            assert_eq!(page.lines().len(), size.0);
            let mut lines = page.lines().into_iter().flatten();
            assert!(lines.all(|line| length(line) <= page.width()), "{size:?}");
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

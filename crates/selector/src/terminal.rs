// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! Keys and pages for the text screens on tty1, without a terminal library.

use super::logo;
use std::io::{self, BufRead, ErrorKind, Write};
use std::ops::Range;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

/// Give the console's blue the brand color, and its dark gray enough contrast to be read. Only
/// the text consoles understand these sequences.
const PALETTE: &str = "\x1b]P40808ff\x1b]P8808080";

/// Text stays readable in the middle of a wide screen.
const WIDTH: usize = 100;
/// From this height on, a page has room for more space between its parts.
const ROOMY: usize = 30;
/// Between two keys in a row
const GAP: usize = 3;
/// The spaces and the lines on both sides of a row in a frame
const FRAME: usize = 4;
/// The kernel's own console fonts have the arrows and the lines of a frame.
pub const ARROWS: &str = "\u{2191} \u{2193}";
pub const SIDES: &str = "\u{2190} \u{2192}";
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
    /// Give the console to a program that needs its usual settings, and take it back afterwards
    /// in whatever state the program leaves it.
    pub fn lend<T>(&self, work: impl FnOnce() -> T) -> io::Result<T> {
        let raw = stty(&["-g"])?;
        stty(&[&self.0])?;
        let result = work();
        stty(&[&raw])?;
        print!("\x1bc{PALETTE}\x1b[?25l");
        io::stdout().flush()?;
        Ok(result)
    }

    pub fn new() -> io::Result<Self> {
        let raw = Self(stty(&["-g"])?);
        stty(&[
            "-icanon", "-echo", "-isig", "-iexten", "-ixon", "min", "1", "time", "0",
        ])?;
        // The first letter lets the console take over the display from the start picture. Nobody
        // sees this one, because it is as black as the screen.
        print!("{PALETTE}\x1b[?25l\x1b[30m.\r\x1b[0m");
        io::stdout().flush()?;
        logo::wait();
        logo::refresh();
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
    start: Instant,
}

impl<R: BufRead> Keys<R> {
    pub fn new(input: R) -> Self {
        Self {
            input,
            bytes: Vec::new(),
            start: Instant::now(),
        }
    }

    /// Show a page and wait for a key. A graphics driver can still take over the console soon
    /// after the start, which calls for the page again. Later nothing wakes the PC without a key.
    pub fn ask(&mut self, mut show: impl FnMut() -> io::Result<()>) -> io::Result<Option<Key>> {
        logo::refresh();
        show()?;
        self.hurry(10)?;
        while self.start.elapsed() < Duration::from_secs(60) {
            let key = self.wait()?;
            if key.is_some() {
                self.hurry(0)?;
                return Ok(key);
            }
            if logo::refresh() {
                show()?;
            }
        }
        self.hurry(0)?;
        self.wait()
    }

    /// Wait for a key. None means that the terminal is gone.
    pub fn wait(&mut self) -> io::Result<Option<Key>> {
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

    /// Let `wait` return None after this many tenths of a second without a key. With 0 it waits
    /// for a key again.
    pub fn hurry(&self, tenths: u8) -> io::Result<()> {
        let count = if tenths == 0 { "1" } else { "0" };
        stty(&["min", count, "time", &tenths.to_string()]).map(drop)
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
    /// The bar with the logo
    Brand,
    /// The name of a frame or of a part inside it
    Title,
    Faint,
    Current,
    Key,
}

impl Style {
    fn code(self) -> &'static str {
        match self {
            Style::Plain => "",
            Style::Brand => "\x1b[1;37;44m",
            Style::Title => "\x1b[1m",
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

fn shown((key, action): &Hint) -> Line {
    debug_assert!(key.chars().all(|letter| logo::KEYS.contains(letter)));
    vec![
        (Style::Key, format!(" {key} ")),
        (Style::Plain, format!(" {action}")),
    ]
}

/// Some keys next to each other
fn beside(hints: &[Hint], space: usize) -> Line {
    let mut line = Line::new();
    for hint in hints {
        if !line.is_empty() {
            line.push(gap(space));
        }
        line.extend(shown(hint));
    }
    line
}

fn gap(width: usize) -> (Style, String) {
    (Style::Plain, " ".repeat(width))
}

/// The sign before an entry of a list, and how its line looks
pub fn mark(current: bool) -> (&'static str, Style) {
    if current {
        (">", Style::Current)
    } else {
        (" ", Style::Plain)
    }
}

/// Lines from top to bottom, never wider than their area.
pub struct Lines {
    width: usize,
    lines: Vec<Line>,
}

impl Lines {
    fn new(width: usize) -> Self {
        Self {
            width,
            lines: Vec::new(),
        }
    }

    /// Some parts in one row, cut at the end of the area. Only `cell` and `sign` make text safe.
    pub fn row(&mut self, mut parts: Line) {
        let mut free = self.width;
        for (_, text) in &mut parts {
            *text = text.chars().take(free).collect();
            free -= text.chars().count();
        }
        self.lines.push(parts);
    }

    /// One line across the area, cut if it is too long.
    pub fn line(&mut self, style: Style, text: &str) {
        self.row(vec![(style, cell(text, self.width))]);
    }

    /// An entry of a list
    pub fn choice(&mut self, current: bool, text: &str) {
        let (marker, style) = mark(current);
        self.line(style, &format!("{marker} {text}"));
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

    /// A small box in the middle to type into, with the cursor after the text. A text that is
    /// too long shows its end.
    pub fn field(&mut self, title: &str, text: &str, longest: usize) {
        let inner = (longest + 1).min(self.width.saturating_sub(FRAME)).max(1);
        let text = clean(text);
        let text = &text[text.len().saturating_sub(inner - 1)..];
        let mut field = Lines::new(inner);
        field.row(vec![
            (Style::Plain, text.to_owned()),
            (Style::Current, " ".into()),
        ]);
        let left = self.width.saturating_sub(inner + FRAME) / 2;
        for mut row in frame(title, &field, 0) {
            row.insert(0, gap(left));
            self.row(row);
        }
    }

    /// One line in the middle
    pub fn centered(&mut self, style: Style, text: &str) {
        let text = clean(text);
        let left = self.width.saturating_sub(text.len()) / 2;
        self.row(vec![gap(left), (style, text)]);
    }

    /// How much of something is done, as a bar over the whole width
    pub fn bar(&mut self, done: u64, total: u64) {
        let percent = (done.min(total) * 100).checked_div(total).unwrap_or(0);
        let width = self.width.saturating_sub(6);
        let full = width * percent as usize / 100;
        self.row(vec![
            (Style::Plain, "\u{2588}".repeat(full)),
            (Style::Faint, "\u{2591}".repeat(width - full)),
            (Style::Plain, format!(" {percent:>3} %")),
        ]);
    }

    /// Keys in one row, or in columns below each other if one row is too short for them
    fn hints(&mut self, hints: &[Hint]) {
        for space in [GAP, GAP - 1] {
            let row = beside(hints, space);
            if length(&row) <= self.width {
                return self.row(row);
            }
        }
        let widest = hints.iter().map(|hint| length(&shown(hint))).max();
        let column = widest.unwrap_or(0) + GAP;
        let most = ((self.width + GAP) / column).max(1);
        // Rows of about the same length, so that no key stands alone.
        let each = hints.len().div_ceil(hints.len().div_ceil(most));
        for hints in hints.chunks(each) {
            let mut row = Line::new();
            for (place, hint) in hints.iter().enumerate() {
                if place > 0 {
                    row.push(gap(place * column - length(&row)));
                }
                row.extend(shown(hint));
            }
            self.row(row);
        }
    }

    /// See `Page::steps`.
    fn steps(&mut self, leave: Option<Hint>, next: Option<Hint>, pages: &[Hint]) {
        let parts = [leave.as_slice(), next.as_slice(), pages];
        let [left, middle, right] = parts.map(|part| beside(part, GAP));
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

/// Lines with a frame around them, its name in the upper edge, and empty rows at the end.
fn frame(title: &str, lines: &Lines, more: usize) -> Vec<Line> {
    let inner = lines.width + 2;
    let title = match clean(title) {
        title if title.is_empty() => title,
        title => format!(
            " {} ",
            cell(&title, title.len().min(inner.saturating_sub(4)))
        ),
    };
    let edge = |left: &str, right: &str, title: String| -> Line {
        let line = "\u{2500}".repeat(inner.saturating_sub(title.len()));
        vec![
            (Style::Plain, left.into()),
            (Style::Title, title),
            (Style::Plain, line + right),
        ]
    };
    let side = |text: &str| (Style::Plain, text.to_owned());
    let mut rows = vec![edge("\u{250c}", "\u{2510}", title)];
    let empty = Line::new();
    for line in lines.lines.iter().chain(std::iter::repeat_n(&empty, more)) {
        let mut row = vec![side("\u{2502} ")];
        row.extend(line.iter().cloned());
        row.push(gap(lines.width.saturating_sub(length(line))));
        row.push(side(" \u{2502}"));
        rows.push(row);
    }
    rows.push(edge("\u{2514}", "\u{2518}", String::new()));
    rows
}

/// One screen. Every screen has the same areas in the same places, and a screen only says what
/// belongs into each of them. From top to bottom:
///
/// 1. the bar with the logo
/// 2. one or more sections with a frame and a name. The first one takes the space that is left
/// 3. a message, which is the answer to the last key
/// 4. the keys that work inside this page
/// 5. the keys that lead away from it: Esc on the left, Enter in the middle, pages on the right
pub struct Page {
    rows: usize,
    columns: usize,
    width: usize,
    sections: Vec<(String, Lines)>,
    message: Lines,
    keys: Lines,
    steps: Lines,
}

impl Page {
    /// A page whose first section has this name.
    pub fn new((rows, columns): (usize, usize), title: &str) -> Self {
        let width = columns.saturating_sub(4).clamp(1, WIDTH);
        let mut page = Self {
            rows,
            columns,
            width,
            sections: Vec::new(),
            message: Lines::new(width),
            keys: Lines::new(width),
            steps: Lines::new(width),
        };
        page.section(title);
        page
    }

    /// Start another section below the last one.
    pub fn section(&mut self, title: &str) {
        let lines = Lines::new(self.width.saturating_sub(FRAME).max(1));
        self.sections.push((title.to_owned(), lines));
    }

    /// The lines of the last section
    pub fn body(&mut self) -> &mut Lines {
        let last = self.sections.len() - 1;
        &mut self.sections[last].1
    }

    /// What happened after the last key. Its place stays empty without one.
    pub fn message(&mut self, text: &str) {
        self.message.lines.clear();
        self.message.text(text);
    }

    pub fn keys(&mut self, hints: &[Hint]) {
        if !hints.is_empty() {
            self.keys.hints(hints);
        }
    }

    pub fn steps(&mut self, leave: Option<Hint>, next: Option<Hint>, pages: &[Hint]) {
        self.steps.steps(leave, next, pages);
    }

    /// The width of the text in a section
    pub fn width(&self) -> usize {
        self.sections[0].1.width
    }

    pub fn roomy(&self) -> bool {
        self.rows >= ROOMY
    }

    /// Rows that no line uses yet.
    pub fn free(&self) -> usize {
        let sections = self.sections.iter().map(|(_, lines)| lines.lines.len() + 2);
        let above = self.brand().len() + usize::from(self.roomy());
        self.rows
            .saturating_sub(above + sections.sum::<usize>() + self.foot().len())
    }

    /// The bar with the logo in its middle, or with the name where a console has no logo.
    fn brand(&self) -> Vec<Line> {
        let name = vec![String::from("SoftwareOS")];
        let rows = match logo::logo() {
            Some(rows) if self.roomy() => rows,
            _ if self.roomy() => [vec![String::new()], name, vec![String::new()]].concat(),
            _ => name,
        };
        let middle = |text: String| {
            let left = self.width.saturating_sub(text.chars().count()) / 2;
            vec![(Style::Brand, " ".repeat(left) + &text)]
        };
        rows.into_iter().map(middle).collect()
    }

    /// The areas below the sections. A large console has space between them, keeps the place of an
    /// empty one and leaves its last row empty, because some screens hide their edge.
    fn foot(&self) -> Vec<Line> {
        let empty = vec![Line::new()];
        let mut rows = Vec::new();
        for area in [&self.message, &self.keys, &self.steps] {
            if area.lines.is_empty() && !self.roomy() && !std::ptr::eq(area, &self.message) {
                continue;
            }
            if self.roomy() {
                rows.push(Line::new());
            }
            let area = if area.lines.is_empty() {
                &empty
            } else {
                &area.lines
            };
            rows.extend(area.iter().cloned());
        }
        if self.roomy() {
            rows.push(Line::new());
        }
        rows
    }

    /// Every row of the screen. A small console cuts the sections, never the keys.
    pub fn lines(&self) -> Vec<Line> {
        let mut rows = self.brand();
        if self.roomy() {
            rows.push(Line::new());
        }
        let mut more = self.free();
        for (title, lines) in &self.sections {
            rows.extend(frame(title, lines, std::mem::take(&mut more)));
        }
        let foot = self.foot();
        rows.truncate(self.rows.saturating_sub(foot.len()));
        rows.extend(foot);
        rows.resize(self.rows, Line::new());
        rows
    }

    /// What draws the bar with the logo alone, and how many rows it takes
    pub fn bar(&self) -> (String, usize) {
        let margin = self.columns.saturating_sub(self.width) / 2;
        let rows = self.brand();
        let draw = |(row, line): (usize, &Line)| {
            let text = line.iter().map(|(_, text)| &**text).collect::<String>();
            let code = Style::Brand.code();
            format!("\x1b[{};1H{code}{:margin$}{text}\x1b[K\x1b[0m", row + 1, "")
        };
        (rows.iter().enumerate().map(draw).collect(), rows.len())
    }

    pub fn show(&self, out: &mut impl Write) -> io::Result<()> {
        let margin = self.columns.saturating_sub(self.width) / 2;
        let mut cursor = (1, margin + 1);
        for (row, line) in self.lines().iter().enumerate() {
            write!(out, "\x1b[{};1H", row + 1)?;
            let mut place = margin;
            for (index, (style, text)) in line.iter().enumerate() {
                let left = if index == 0 { margin } else { 0 };
                let key = (*style == Style::Key).then(|| logo::key(text)).flatten();
                let (code, text) = match &key {
                    Some(key) => ("", key),
                    None => (style.code(), text),
                };
                match style {
                    // The color reaches both edges of the screen.
                    Style::Brand => write!(out, "{code}{:left$}{text}\x1b[K", "")?,
                    _ => write!(out, "{:left$}{code}{text}", "")?,
                }
                write!(out, "\x1b[0m")?;
                if *style == Style::Current {
                    cursor = (row + 1, place + 1);
                }
                place += text.chars().count();
            }
            if !matches!(line.first(), Some((Style::Brand, _))) {
                write!(out, "\x1b[K")?;
            }
        }
        // Screen readers and braille displays follow the hidden cursor.
        write!(out, "\x1b[{};{}H", cursor.0, cursor.1)?;
        out.flush()
    }
}

/// For the tests of every screen
impl Page {
    /// The words on the screen, as a person reads them, without the lines of the frames
    pub fn plain(&self) -> String {
        let line = |line: Line| {
            let text = line.into_iter().map(|(style, text)| match style {
                Style::Key => text.trim().to_owned(),
                _ => text,
            });
            let text = text.collect::<String>();
            let edge = |c: char| c == ' ' || ('\u{2500}'..='\u{257f}').contains(&c);
            text.trim_matches(edge).to_owned() + "\n"
        };
        self.lines().into_iter().map(line).collect()
    }

    /// The first text with this style
    pub fn styled(&self, wanted: Style) -> Option<String> {
        let mut parts = self.lines().into_iter().flatten();
        let part = parts.find(|(style, _)| *style == wanted);
        part.map(|(_, text)| text.trim_end().to_owned())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn keys(bytes: &[u8]) -> Vec<Key> {
        let mut keys = Keys::new(bytes);
        std::iter::from_fn(|| keys.wait().unwrap()).collect()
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
        assert_eq!(keys.wait().unwrap(), Some(Key::PageDown));
        assert_eq!(keys.wait().unwrap(), Some(Key::Char('q')));
        assert_eq!(keys.wait().unwrap(), None);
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
        let mut lines = Lines::new(20);
        let message = "cannot open /a/very/long/path/without/spaces now";
        lines.text(message);
        let lines = lines
            .lines
            .iter()
            .flatten()
            .map(|(_, text)| text.trim_end());
        let lines: Vec<_> = lines.collect();
        assert!(lines.len() > 2 && lines.iter().all(|line| line.len() <= 20));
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
            page.steps(Some(("Esc", "Exit")), next, pages);
            assert_eq!(page.styled(Style::Key).as_deref(), Some(" Esc"));
            let text = page.plain();
            text.trim_end()[text.find("Esc").unwrap()..].to_owned()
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
            "Esc Exit          Enter Continue\n\u{2191} Previous page   \u{2193} Next page"
        );
    }

    #[test]
    fn keys_that_need_more_rows_stand_in_columns() {
        let hints = [
            (ARROWS, "Move"),
            ("R", "Reload"),
            ("G", "Graphics check"),
            ("N", "Network"),
            ("H", "Hardware report"),
            ("D", "Watch displays"),
        ];
        let rows = |width, count| {
            let mut lines = Lines::new(width);
            lines.hints(&hints[..count]);
            let rows = lines.lines.iter();
            let text = |row: &Line| row.iter().map(|(_, text)| &**text).collect::<String>();
            rows.map(text).collect::<Vec<_>>()
        };
        // All six fit into the usual width, with a little less space between them.
        let all = rows(WIDTH, 6);
        assert!(
            all.len() == 1 && all[0].contains(" Move   R  Reload "),
            "{all:?}"
        );
        // Elsewhere no key stands alone, and each stands below another one.
        let two = rows(76, 6);
        assert_eq!(two.len(), 2);
        assert_eq!(
            two[0].find("Reload"),
            Some(two[1].find("Hardware").unwrap() + 4)
        );
        assert_eq!(rows(76, 4).len(), 1);
        assert_eq!(rows(30, 6).len(), 6);
    }

    #[test]
    fn sections_share_the_screen_and_the_first_one_grows() {
        for size in [(25, 80), (48, 170), (67, 240)] {
            let mut page = Page::new(size, "One");
            page.body().line(Style::Plain, "first");
            page.section("Two");
            page.body().line(Style::Plain, "second");
            page.message("Something happened.");
            page.steps(Some(("Esc", "Back")), None, &[]);
            let lines = page.lines();
            assert_eq!(lines.len(), size.0);
            let text = |line: &Line| line.iter().map(|(_, text)| &**text).collect::<String>();
            let rows: Vec<_> = lines.iter().map(text).collect();
            let at = |word: &str| rows.iter().position(|row| row.contains(word)).unwrap();
            assert!(rows[at("One")].starts_with("\u{250c} One \u{2500}"));
            // No empty row between the two frames, and the message right below them.
            assert!(rows[at("Two") - 1].starts_with('\u{2514}'));
            let space = usize::from(page.roomy());
            assert_eq!(at("second") + 2 + space, at("Something happened."));
            assert_eq!(at("Esc") + 1 + space, size.0);
            for row in &rows[at("One")..=at("second") + 1] {
                assert_eq!(row.chars().count(), page.width() + FRAME, "{row}");
            }
        }
    }

    #[test]
    fn a_field_keeps_the_end_of_a_long_text() {
        let field = |width, text: &str| {
            let mut lines = Lines::new(width);
            lines.field("Password", text, 63);
            assert!(lines.lines.iter().all(|line| length(line) <= width));
            lines.lines[1]
                .iter()
                .map(|(_, text)| &**text)
                .collect::<String>()
        };
        assert_eq!(
            field(96, "abc").trim(),
            format!("\u{2502} abc{:62}\u{2502}", "")
        );
        let long = field(30, &("x".repeat(60) + "end"));
        assert!(long.contains("xend  \u{2502}"), "{long}");
    }

    #[test]
    fn every_page_fits_its_console() {
        for size in [(25, 80), (67, 240), (10, 40), (3, 5), (1, 1)] {
            let mut page = Page::new(size, "Test");
            for number in 0..80 {
                page.body().line(Style::Plain, &format!("line {number}"));
            }
            page.body().line(Style::Current, "current");
            page.message("kept at the bottom");
            page.keys(&[(ARROWS, "Move"), ("R", "Reload")]);
            page.steps(
                Some(("Esc", "Back")),
                Some(("Enter", "Continue")),
                &[(UP, "Previous page"), (DOWN, "Next page")],
            );
            assert_eq!(page.lines().len(), size.0);
            let lines = page.lines();
            let fits = |line: &Line| length(line) <= page.width.max(5);
            assert!(lines.iter().all(fits), "{size:?}");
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

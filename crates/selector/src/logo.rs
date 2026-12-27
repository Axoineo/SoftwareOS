// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! The logo, a few signs and the keys as letters of the text console.
//!
//! A console draws nothing but letters. Its own font has more than a hundred that no screen
//! prints, such as the Greek and the accented ones. Pieces of the picture take their places, so
//! the font keeps its size and every other letter. A key has letters of its own that are a little
//! lower, so that keys in two rows do not touch. A person may do this on their own console
//! without more rights. Elsewhere, or if it fails, the screens show plain text instead.

use std::ops::RangeInclusive;
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::sync::Mutex;
use std::thread::sleep;
use std::time::Duration;
use std::{env, fs};

/// A picture for each size of letters that the kernel chooses, such as `softwareos-8x16.pbm`. Each
/// has 28 by 4 letters. The logo fills the first three rows, and the signs with two letters each
/// are in the last one. The brand is not part of this program, so it also works without them.
const PICTURES: &str = "/usr/share/softwareos/console";
const COLUMNS: usize = 28;
const ROWS: usize = 4;
/// Letters in the order of the kernel's fonts, which is the PC's old code page 437. The arrows
/// at 24 to 27, the lines of a frame and ASCII stay as they are.
const FREE: [RangeInclusive<usize>; 4] = [128..=175, 224..=254, 1..=23, 180..=190];
/// Every letter in the name of a key
pub const KEYS: &str = " \u{2191}\u{2193}\u{2190}\u{2192}ABDEGHIMNOPRSTabceknprst";
/// The console shows letter N of its font for this character plus N.
const DIRECT: u32 = 0xf000;
const FILE: &str = "softwareos-console.psf";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Sign {
    Lock,
    Weak,
    Good,
    Strong,
    Ethernet,
}

/// The driver of the display, and how many consoles there are. The first one shows nothing. The
/// one of the display comes with the first letter that a program prints, because the kernel
/// leaves the start picture alone until then.
#[derive(PartialEq, Eq)]
struct Display(String, usize);

impl Display {
    fn now() -> Self {
        let consoles = fs::read_dir("/sys/class/vtconsole").map_or(0, Iterator::count);
        Self(fs::read_to_string("/proc/fb").unwrap_or_default(), consoles)
    }

    /// Whether the display has a console, so that its letters can change
    fn is_ready(&self) -> bool {
        self.0.is_empty() || self.1 > 1
    }
}

/// What the changed font can show
#[derive(Debug, PartialEq, Eq)]
struct Letters {
    /// The text for each row of the picture
    rows: Vec<String>,
    /// The letter in a key for each letter
    keys: Vec<(char, char)>,
}

struct Console {
    /// The display that had the letters last. A new driver brings the plain font back.
    display: Display,
    letters: Option<Letters>,
}

static CONSOLE: Mutex<Option<Console>> = Mutex::new(None);

/// Wait a moment for the console of the display, after the first letter.
pub fn wait() {
    for _ in 0..50 {
        if Display::now().is_ready() {
            break;
        }
        sleep(Duration::from_millis(10));
    }
}

/// Load the letters into this console, and again whenever a driver has taken it over. Returns
/// whether anything changed.
pub fn refresh() -> bool {
    let display = Display::now();
    let Ok(mut console) = CONSOLE.lock() else {
        return false;
    };
    if console.as_ref().is_some_and(|now| now.display == display) {
        return false;
    }
    let letters = load();
    *console = Some(Console { display, letters });
    true
}

fn load() -> Option<Letters> {
    // The folder in memory that systemd has made for this service, or for the live user's session
    let folder = ["RUNTIME_DIRECTORY", "XDG_RUNTIME_DIR"].iter();
    let file = folder.filter_map(env::var_os).map(PathBuf::from).next()?;
    let file = file.join(FILE);
    let setfont = |save: bool| {
        let mut program = Command::new("/usr/bin/setfont");
        program.env_clear().args(save.then_some("-O")).arg(&file);
        program.stdin(Stdio::inherit());
        program.stdout(Stdio::null()).stderr(Stdio::null());
        program.status().is_ok_and(|status| status.success())
    };
    let letters = setfont(true)
        .then(|| fs::read(&file).ok())
        .flatten()
        .and_then(|mut font| {
            let letters = place(&mut font, |width, height| {
                fs::read(format!("{PICTURES}/softwareos-{width}x{height}.pbm")).ok()
            })?;
            fs::write(&file, font).ok()?;
            setfont(false).then_some(letters)
        });
    let _ = fs::remove_file(&file);
    letters
}

/// Put the picture and the keys into a font in one of the two formats that setfont writes.
fn place(font: &mut [u8], picture: impl Fn(usize, usize) -> Option<Vec<u8>>) -> Option<Letters> {
    let number = |at: usize| {
        let bytes = font.get(at..at + 4)?.try_into().ok()?;
        usize::try_from(u32::from_le_bytes(bytes)).ok()
    };
    let (start, count, size, width, height) = match font {
        [0x36, 0x04, _, size, ..] => (4, 256, usize::from(*size), 8, usize::from(*size)),
        [0x72, 0xb5, 0x4a, 0x86, ..] => (
            number(8)?,
            number(16)?,
            number(20)?,
            number(28)?,
            number(24)?,
        ),
        _ => return None,
    };
    let across = width / 8;
    if size == 0 || size != height * across {
        return None;
    }
    // The picture's bytes follow its header at the end of the file.
    let line = COLUMNS * across;
    let picture = picture(width, height)?;
    let picture = &picture[picture.len().checked_sub(ROWS * height * line)?..];
    let mut free = FREE.into_iter().flatten().filter(|letter| *letter < count);
    let mut add = |font: &mut [u8], piece: &[u8]| {
        let letter = free.next()?;
        let at = start + letter * size;
        font.get_mut(at..at + size)?.copy_from_slice(piece);
        char::from_u32(DIRECT + u32::try_from(letter).ok()?)
    };
    let mut rows = Vec::new();
    for row in 0..ROWS {
        let mut text = String::new();
        for column in 0..COLUMNS {
            let piece: Vec<u8> = (0..height)
                .flat_map(|y| {
                    let at = (row * height + y) * line + column * across;
                    &picture[at..at + across]
                })
                .copied()
                .collect();
            if piece.iter().all(|byte| *byte == 0) {
                text.push(' ');
                continue;
            }
            text.push(add(font, &piece)?);
        }
        rows.push(text);
    }
    // Dark on light, apart from a thin line above and below
    let edge = height.div_ceil(16) * across;
    let mut keys = Vec::new();
    for letter in KEYS.chars() {
        let place = match letter {
            '\u{2191}' => 24,
            '\u{2193}' => 25,
            '\u{2192}' => 26,
            '\u{2190}' => 27,
            _ => letter as usize,
        };
        let at = start + place * size;
        let mut piece: Vec<u8> = font.get(at..at + size)?.iter().map(|byte| !byte).collect();
        piece[..edge].fill(0);
        piece[size - edge..].fill(0);
        keys.push((letter, add(font, &piece)?));
    }
    Some(Letters { rows, keys })
}

/// The name of a key in its own letters, if this console can show them
pub fn key(name: &str) -> Option<String> {
    let console = CONSOLE.lock().ok()?;
    let keys = &console.as_ref()?.letters.as_ref()?.keys;
    let shown = |letter| Some(keys.iter().find(|(plain, _)| *plain == letter)?.1);
    name.chars().map(shown).collect()
}

fn part(row: usize, columns: RangeInclusive<usize>) -> Option<String> {
    let console = CONSOLE.lock().ok()?;
    let rows = &console.as_ref()?.letters.as_ref()?.rows;
    let letters = rows[row].chars().skip(*columns.start());
    Some(letters.take(columns.count()).collect())
}

/// The three rows of the logo, if this console can show them
pub fn logo() -> Option<Vec<String>> {
    (0..ROWS - 1)
        .map(|row| part(row, 0..=COLUMNS - 1))
        .collect()
}

/// A sign of two letters, or two spaces. Words beside it always say the same.
pub fn sign(sign: Sign) -> String {
    let first = 2 * sign as usize;
    part(ROWS - 1, first..=first + 1).unwrap_or_else(|| "  ".into())
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A font as setfont saves it, with letters that hold their own number, and a map after them
    fn font(header: &[u8], size: usize) -> Vec<u8> {
        let letters = (0..=255).flat_map(|letter| vec![letter; size]);
        header
            .iter()
            .copied()
            .chain(letters)
            .chain(*b"map")
            .collect()
    }

    fn second(width: u32, height: u32, size: u32) -> Vec<u8> {
        let numbers = [0x864a_b572, 0, 32, 1, 256, size, height, width];
        numbers.into_iter().flat_map(u32::to_le_bytes).collect()
    }

    /// A picture in which every third letter is empty
    fn picture(width: usize, height: usize) -> Option<Vec<u8>> {
        let across = width / 8;
        let pixels = (0..ROWS * height * COLUMNS * across)
            .map(|at| u8::from(!(at / across % COLUMNS).is_multiple_of(3)));
        Some(b"P4 header\n".iter().copied().chain(pixels).collect())
    }

    #[test]
    fn the_logo_takes_only_letters_that_no_screen_uses() {
        for (header, size) in [
            (vec![0x36, 0x04, 2, 16], 16),
            (second(8, 16, 16), 16),
            (second(16, 32, 64), 64),
        ] {
            let plain = font(&header, size);
            let mut changed = plain.clone();
            let Letters { rows, keys } = place(&mut changed, picture).unwrap();
            assert_eq!(rows.len(), ROWS);
            assert!(rows.iter().all(|row| row.chars().count() == COLUMNS));
            let used: Vec<_> = rows
                .iter()
                .flat_map(|row| row.chars())
                .filter(|letter| *letter != ' ')
                .chain(keys.iter().map(|(_, letter)| *letter))
                .map(|letter| usize::try_from(u32::from(letter) - DIRECT).unwrap())
                .collect();
            for letter in 0..256 {
                let at = header.len() + letter * size;
                let same = plain[at..at + size] == changed[at..at + size];
                assert_eq!(same, !used.contains(&letter), "letter {letter}");
            }
            // ASCII, the arrows, the lines of a frame, the header and the map stay.
            assert!(
                !used
                    .iter()
                    .any(|n| matches!(n, 0 | 24..=127 | 176..=179 | 191..=223 | 255))
            );
            // Each key has its letter the other way round, between two dark edges.
            assert_eq!(keys.len(), KEYS.chars().count());
            for (plain, letter) in keys {
                let at = header.len() + (letter as usize - DIRECT as usize) * size;
                let piece = &changed[at..at + size];
                let number = match plain {
                    '\u{2191}'..='\u{2193}' | '\u{2190}' => 24..=27,
                    _ => plain as u8..=plain as u8,
                };
                assert!(number.contains(&!piece[size / 2]), "{plain}");
                assert!(piece[0] == 0 && piece[size - 1] == 0, "{plain}");
                assert_eq!(piece.iter().filter(|byte| **byte == 0).count(), size / 8);
            }
            assert_eq!(plain[..header.len()], changed[..header.len()]);
            assert!(changed.ends_with(b"map"));
        }
    }

    #[test]
    fn an_unknown_font_stays_as_it_is() {
        for mut font in [
            Vec::new(),
            b"\x36\x04".to_vec(),
            font(&second(8, 16, 15), 15),
            second(8, 16, 16),
            vec![0; 5000],
        ] {
            assert_eq!(place(&mut font, picture), None);
        }
        // There is no picture for this size, or it is damaged.
        let mut font = font(&second(16, 32, 64), 64);
        let plain = font.clone();
        assert_eq!(place(&mut font, |_, _| None), None);
        assert_eq!(place(&mut font, |_, _| Some(vec![1; 9])), None);
        assert_eq!(font, plain);
        // Without a console the screens use words only.
        assert_eq!((logo(), sign(Sign::Lock)), (None, "  ".into()));
        assert_eq!(key("Esc"), None);
    }
}

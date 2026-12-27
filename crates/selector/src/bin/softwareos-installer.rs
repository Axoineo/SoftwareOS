// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! Installs SoftwareOS on a disk that a person chooses and confirms. systemd starts it as root on
//! tty1 when the start screen of a stick asks for it. Every answer comes from the keyboard, so no
//! other program can confirm anything.
#![forbid(unsafe_code)]

use softwareos_selector::disks::{self, Disk, size};
use softwareos_selector::logo;
use softwareos_selector::setup::{Source, Step};
use softwareos_selector::terminal::{
    self, ARROWS, Key, Keys, Lines, Page, Raw, Style, cell, mark, window,
};
use std::fs;
use std::io::{self, BufRead, Write};
use std::path::Path;
use std::process::Command;

const TITLE: &str = "Install SoftwareOS";
const AGAIN: [&str; 2] = [
    "Install again and keep my files",
    "Erase the disk and start from the beginning",
];

#[derive(Clone, Debug, Default, PartialEq, Eq)]
enum View {
    #[default]
    Disks,
    /// The disk has SoftwareOS already. The number is the current line of `AGAIN`.
    Again(usize),
    /// Install over the old system and leave the files alone.
    Keep,
    /// Erase the disk, once a person has typed its name.
    Erase(String),
}

#[derive(Debug, PartialEq, Eq)]
enum Act {
    Leave,
    Refresh,
    Install { keep: bool },
}

#[derive(Default)]
struct Screen {
    disks: Vec<Disk>,
    current: usize,
    view: View,
    /// Why no disk of this PC can start SoftwareOS
    obstacle: Option<&'static str>,
    notice: String,
}

impl Screen {
    fn disk(&self) -> Option<&Disk> {
        self.disks.get(self.current)
    }

    /// Take over a new list and stay on the same disk.
    fn update(&mut self, disks: Vec<Disk>) {
        let name = self.disk().map(|disk| disk.name.clone());
        self.disks = disks;
        let same = |disk: &Disk| Some(&disk.name) == name.as_ref();
        let usable = |disk: &Disk| disk.reason().is_none();
        let mut places = self.disks.iter();
        let place = places.position(same);
        self.current = place
            .or_else(|| self.disks.iter().position(usable))
            .unwrap_or(0);
    }

    fn press(&mut self, key: Key) -> Option<Act> {
        self.notice.clear();
        let last = self.disks.len().saturating_sub(1);
        match (&mut self.view, key) {
            (View::Disks, Key::Escape) => return Some(Act::Leave),
            (View::Disks, _) if self.obstacle.is_some() => {}
            (View::Disks, Key::Up) => self.current = self.current.saturating_sub(1),
            (View::Disks, Key::Down) => self.current = (self.current + 1).min(last),
            (View::Disks, Key::Home) => self.current = 0,
            (View::Disks, Key::End) => self.current = last,
            (View::Disks, Key::Char('r' | 'R')) => return Some(Act::Refresh),
            (View::Disks, Key::Enter) => {
                let disk = self.disks.get(self.current)?;
                if disk.reason().is_none() {
                    self.view = match disk.has_softwareos() {
                        true => View::Again(0),
                        false => View::Erase(String::new()),
                    };
                }
            }
            (View::Again(_), Key::Escape) => self.view = View::Disks,
            (View::Again(line), Key::Up) => *line = 0,
            (View::Again(line), Key::Down) => *line = 1,
            (View::Again(line), Key::Enter) => {
                self.view = match line {
                    0 => View::Keep,
                    _ => View::Erase(String::new()),
                };
            }
            (View::Keep | View::Erase(_), Key::Escape) => {
                let again = self.disk().is_some_and(Disk::has_softwareos);
                let line = usize::from(self.view != View::Keep);
                self.view = if again {
                    View::Again(line)
                } else {
                    View::Disks
                };
            }
            (View::Keep, Key::Enter) => return Some(Act::Install { keep: true }),
            (View::Erase(typed), Key::Backspace) => {
                typed.pop();
            }
            (View::Erase(typed), Key::Char(letter)) if typed.len() < 16 => typed.push(letter),
            (View::Erase(typed), Key::Enter) => {
                if *typed == self.disks.get(self.current)?.name {
                    return Some(Act::Install { keep: false });
                }
            }
            _ => {}
        }
        None
    }

    fn page(&self, size: (usize, usize)) -> Page {
        let mut page = Page::new(size, TITLE);
        page.message(&self.notice);
        let Some(disk) = self.disk().filter(|_| self.obstacle.is_none()) else {
            let missing = "This PC has no disk for SoftwareOS. Connect one and refresh the list.";
            page.body().text(self.obstacle.unwrap_or(missing));
            if self.obstacle.is_none() {
                page.keys(&[("R", "Refresh")]);
            }
            page.steps(Some(("Esc", "Back")), None, &[]);
            return page;
        };
        match &self.view {
            View::Disks => self.list(&mut page, disk),
            View::Again(line) => again(&mut page, disk, *line),
            View::Keep => keep(&mut page, disk),
            View::Erase(typed) => erase(&mut page, disk, typed),
        }
        page
    }

    fn list(&self, page: &mut Page, disk: &Disk) {
        let mut keys = vec![("R", "Refresh")];
        if self.disks.len() > 1 {
            keys.insert(0, (ARROWS, "Move"));
        }
        page.keys(&keys);
        let next = disk.reason().is_none().then_some(("Enter", "Continue"));
        page.steps(Some(("Esc", "Back")), next, &[]);
        page.body()
            .text("Choose the disk for SoftwareOS. Nothing changes until you confirm it.");
        page.body().space();
        let width = page.width().saturating_sub(48);
        let columns = |marker: &str, name: &str, size: &str, place: &str, contents: &str| {
            let (name, size) = (cell(name, width), format!("{size:>7}"));
            let (place, contents) = (cell(place, 10), cell(contents, 12));
            format!("{marker} {name}  {size}  {place}  {contents}")
        };
        let heading = columns(" ", "Disk", "Size", "Connection", "Contents");
        page.body().line(Style::Faint, &heading);
        let details = 8; // Their frame around some partitions
        let height = page.free().saturating_sub(details).max(1);
        for index in window(self.current, self.disks.len(), height) {
            let disk = &self.disks[index];
            let (marker, style) = mark(index == self.current);
            let row = (size(disk.size), &disk.connection, disk.contents());
            page.body()
                .line(style, &columns(marker, &disk.model, &row.0, row.1, row.2));
        }
        page.section(&format!("Details of {}", disk.name));
        match disk.reason() {
            Some(reason) => page.body().text(&reason),
            None => parts(page.body(), disk, details - 2),
        }
    }
}

fn title(disk: &Disk) -> String {
    let (name, model) = (&disk.name, &disk.model);
    format!("{model}, {}, {} ({name})", size(disk.size), disk.connection)
}

/// What is on a disk, in a few lines
fn parts(body: &mut Lines, disk: &Disk, lines: usize) {
    if disk.contents() == "Empty" {
        return body.text("The disk is empty.");
    }
    if disk.parts.is_empty() {
        return body.text("The disk has files, but no partitions.");
    }
    let shown = if disk.parts.len() > lines {
        lines.saturating_sub(1)
    } else {
        lines
    };
    for part in disk.parts.iter().take(shown) {
        let text = format!("{:>7}  {}", size(part.size), part.describe());
        body.line(Style::Plain, &text);
    }
    let more = disk.parts.len().saturating_sub(shown);
    if more > 0 {
        body.line(Style::Plain, &format!("and {more} more partitions"));
    }
}

fn again(page: &mut Page, disk: &Disk, current: usize) {
    page.keys(&[(ARROWS, "Move")]);
    page.steps(Some(("Esc", "Back")), Some(("Enter", "Continue")), &[]);
    let body = page.body();
    body.line(Style::Title, &title(disk));
    body.space();
    body.text("SoftwareOS is already on this disk.");
    body.space();
    for (index, line) in AGAIN.iter().enumerate() {
        body.choice(index == current, line);
    }
}

fn keep(page: &mut Page, disk: &Disk) {
    page.steps(Some(("Esc", "Back")), Some(("Enter", "Install")), &[]);
    let body = page.body();
    body.line(Style::Title, &title(disk));
    body.space();
    body.text("SoftwareOS is installed again. Your files, your software and its settings stay.");
    body.space();
    body.text("At the next start you choose a new password.");
}

fn erase(page: &mut Page, disk: &Disk, typed: &str) {
    let next = (typed == disk.name).then_some(("Enter", "Erase and install"));
    page.keys(&[("Backspace", "Delete")]);
    page.steps(Some(("Esc", "Back")), next, &[]);
    page.body().line(Style::Title, &title(disk));
    page.body().space();
    if disk.contents() == "Empty" {
        page.body().text("SoftwareOS will use the whole disk.");
    } else {
        page.body()
            .text("SoftwareOS will use the whole disk. Everything on it will be lost:");
        page.body().space();
        let question = 7; // Its rows and the space above it
        let lines = page.free().saturating_sub(question).clamp(1, 8);
        parts(page.body(), disk, lines);
    }
    page.body().space();
    page.body()
        .centered(Style::Plain, &format!("Type {} to confirm.", disk.name));
    page.body().field("Disk", typed, 16);
}

/// The steps of the installation, with a bar for all of them
fn progress(disk: &Disk, now: Step, done: u64, total: u64, size: (usize, usize)) -> Page {
    let mut page = Page::new(size, TITLE);
    page.message("Leave the PC on and the disk connected.");
    page.body().line(Style::Title, &title(disk));
    page.body().space();
    let current = Step::ALL.iter().position(|(step, _)| *step == now);
    for (index, (_, text)) in Step::ALL.iter().enumerate() {
        let (style, state) = match Some(index).cmp(&current) {
            std::cmp::Ordering::Less => (Style::Plain, "Done"),
            std::cmp::Ordering::Equal => (Style::Title, "..."),
            std::cmp::Ordering::Greater => (Style::Faint, ""),
        };
        page.body().line(style, &format!("{text:<32}{state}"));
    }
    page.body().space();
    page.body().bar(done, total);
    page
}

fn finished(disk: &Disk, size: (usize, usize)) -> Page {
    let mut page = Page::new(size, TITLE);
    page.steps(Some(("Esc", "Back")), Some(("Enter", "Restart")), &[]);
    let body = page.body();
    body.line(Style::Title, &title(disk));
    body.space();
    body.text("SoftwareOS is installed.");
    body.space();
    body.text(if disk.is_internal() {
        "Restart, and take out the stick as soon as the screen turns dark. The PC then starts from \
         its disk."
    } else {
        "Restart, and take out the stick as soon as the screen turns dark. If the PC does not \
         start from the new disk, choose it in the boot menu of the PC. Many open it with F9, F11 \
         or F12."
    });
    page
}

/// Why this PC cannot start SoftwareOS from any of its disks
fn obstacle(firmware: &Path) -> Option<&'static str> {
    let secure = "efivars/SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c";
    let bits = fs::read_to_string(firmware.join("fw_platform_size"));
    match bits.as_deref().map(str::trim) {
        Ok("64") => {}
        Ok(_) => {
            return Some(
                "The firmware of this PC has 32 bits. SoftwareOS can start from a stick here, but \
                 not from a disk.",
            );
        }
        Err(_) => {
            return Some(
                "This PC started in its old BIOS mode. Turn on UEFI in the firmware settings and \
                 start the stick again.",
            );
        }
    }
    let secure = fs::read(firmware.join(secure));
    (secure.is_ok_and(|value| value.last() == Some(&1))).then_some(
        "Secure Boot is on, and it does not know SoftwareOS yet. Turn it off in the firmware \
         settings of this PC first.",
    )
}

/// Install on the disk that a person has confirmed, if it is still the same one.
fn install(disk: &Disk, keep: bool, out: &mut impl Write) -> io::Result<()> {
    if disks::list()?.iter().all(|now| now != disk) {
        return Err(io::Error::other(
            "The disk has changed since you chose it. Nothing was written.",
        ));
    }
    let mut last = None;
    let mut report = |step, done: u64, total: u64| {
        let now = (step, done * 100 / total);
        if last.replace(now) == Some(now) {
            return Ok(());
        }
        logo::refresh();
        progress(disk, step, done, total, terminal::size()).show(out)
    };
    let source = Source::open().map_err(|error| {
        io::Error::other(format!(
            "The stick cannot be read ({error}). No disk was changed."
        ))
    })?;
    source.install(disk, keep, &mut report)
}

fn dialog(keys: &mut Keys<impl BufRead>, out: &mut impl Write) -> io::Result<()> {
    let mut screen = Screen {
        obstacle: obstacle(Path::new("/sys/firmware/efi")),
        ..Screen::default()
    };
    screen.update(disks::list()?);
    keys.forget()?;
    while let Some(key) = keys.ask(|| screen.page(terminal::size()).show(out))? {
        let keep = match screen.press(key) {
            None => continue,
            Some(Act::Leave) => return Ok(()),
            Some(Act::Refresh) => {
                screen.update(disks::list()?);
                continue;
            }
            Some(Act::Install { keep }) => keep,
        };
        let Some(disk) = screen.disk().cloned() else {
            continue;
        };
        let result = install(&disk, keep, out);
        keys.forget()?;
        if let Err(error) = result {
            screen.update(disks::list()?);
            screen.view = View::Disks;
            screen.notice = error.to_string();
            continue;
        }
        loop {
            match keys.ask(|| finished(&disk, terminal::size()).show(out))? {
                Some(Key::Enter) => break,
                Some(Key::Escape) | None => return Ok(()),
                Some(_) => {}
            }
        }
        Command::new("/usr/bin/systemctl").arg("reboot").status()?;
        // systemd ends this program on the way.
        while keys.next()?.is_some() {}
    }
    Ok(())
}

fn main() -> io::Result<()> {
    if fs::read_link("/proc/self/fd/0")? != Path::new("/dev/tty1") {
        return Err(io::Error::other("only for the first console"));
    }
    let _raw = Raw::new()?;
    let mut keys = Keys::new(io::stdin().lock());
    dialog(&mut keys, &mut io::stdout().lock())
}

#[cfg(test)]
mod tests {
    use super::*;

    const CONSOLE: (usize, usize) = (25, 80);

    fn disks() -> Vec<Disk> {
        disks::read(include_str!("../../tests/disks.txt"))
    }

    fn screen() -> Screen {
        let mut screen = Screen::default();
        screen.update(disks());
        screen
    }

    fn typed(screen: &mut Screen, text: &str) -> Option<Act> {
        let letter = |c| match c {
            '\n' => Key::Enter,
            '\u{8}' => Key::Backspace,
            c => Key::Char(c),
        };
        text.chars().filter_map(|c| screen.press(letter(c))).last()
    }

    #[test]
    fn erases_only_the_disk_whose_name_was_typed() {
        let mut screen = screen();
        let text = screen.page(CONSOLE).plain();
        for words in [
            "Nothing changes until you confirm",
            "> Fast Drive 256",
            "256 GB  NVMe        Windows",
            "Details of nvme0n1",
            "255 GB  Windows (NTFS), Work??",
            "Enter Continue",
        ] {
            assert!(text.contains(words), "{words} in {text}");
        }
        assert_eq!(screen.press(Key::Enter), None);
        let text = screen.page(CONSOLE).plain();
        assert!(text.contains("Everything on it will be lost:") && text.contains("Windows (NTFS)"));
        assert!(text.contains("Type nvme0n1 to confirm.") && !text.contains("Enter"));
        for wrong in ["\n", "nvme0n\n", "2\n"] {
            assert_eq!(typed(&mut screen, wrong), None);
        }
        assert_eq!(typed(&mut screen, "\u{8}1"), None);
        assert!(
            screen
                .page(CONSOLE)
                .plain()
                .contains("Enter Erase and install")
        );
        assert_eq!(typed(&mut screen, "\n"), Some(Act::Install { keep: false }));
        // Going back forgets the word.
        assert_eq!(screen.press(Key::Escape), None);
        assert_eq!(screen.view, View::Disks);
        assert_eq!(typed(&mut screen, "\n\n"), None);
    }

    #[test]
    fn a_disk_that_cannot_be_used_says_why() {
        let mut screen = screen();
        screen.press(Key::End);
        let text = screen.page(CONSOLE).plain();
        assert!(text.contains("write-protected") && !text.contains("Enter"));
        assert_eq!(screen.press(Key::Enter), None);
        assert_eq!(screen.view, View::Disks);
        // The cursor stays on its disk, or goes to one that can be used.
        screen.update(disks());
        assert_eq!(screen.disk().unwrap().name, "sdd");
        screen.update(disks().split_off(1)[..2].to_vec());
        assert_eq!(screen.disk().unwrap().name, "sda");
        screen.update(Vec::new());
        assert!(screen.page(CONSOLE).plain().contains("Connect one"));
        assert_eq!(typed(&mut screen, "\n\n"), None);
        assert_eq!(screen.press(Key::Char('r')), Some(Act::Refresh));
        assert_eq!(screen.press(Key::Escape), Some(Act::Leave));
    }

    #[test]
    fn an_installed_softwareos_can_keep_its_files() {
        let mut screen = screen();
        screen.press(Key::Down);
        screen.press(Key::Enter);
        let text = screen.page(CONSOLE).plain();
        assert!(text.contains("already on this disk") && text.contains("> Install again and keep"));
        screen.press(Key::Enter);
        let text = screen.page((48, 170)).plain();
        assert!(text.contains("Your files, your software and its settings stay"));
        assert_eq!(screen.press(Key::Enter), Some(Act::Install { keep: true }));
        screen.press(Key::Escape);
        assert_eq!(screen.view, View::Again(0));
        screen.press(Key::Down);
        screen.press(Key::Enter);
        assert!(
            screen
                .page(CONSOLE)
                .plain()
                .contains("Type sda to confirm.")
        );
        assert_eq!(
            typed(&mut screen, "sda\n"),
            Some(Act::Install { keep: false })
        );
        screen.press(Key::Escape);
        assert_eq!(screen.view, View::Again(1));
        screen.press(Key::Escape);
        assert_eq!(screen.view, View::Disks);
    }

    #[test]
    fn some_firmware_cannot_start_a_disk() {
        let folder = std::env::temp_dir().join(format!("softwareos-efi-{}", std::process::id()));
        fs::create_dir_all(folder.join("efivars")).unwrap();
        let secure = folder.join("efivars/SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c");
        let says = |text: &str| obstacle(&folder).is_some_and(|reason| reason.contains(text));
        assert!(says("old BIOS mode"));
        fs::write(folder.join("fw_platform_size"), "32\n").unwrap();
        assert!(says("32 bits"));
        fs::write(folder.join("fw_platform_size"), "64\n").unwrap();
        assert_eq!(obstacle(&folder), None);
        fs::write(&secure, [6, 0, 0, 0, 1]).unwrap();
        assert!(says("Secure Boot is on"));
        fs::write(&secure, [6, 0, 0, 0, 0]).unwrap();
        assert_eq!(obstacle(&folder), None);
        fs::remove_dir_all(folder).unwrap();
        let mut screen = screen();
        screen.obstacle = Some("Not here.");
        let text = screen.page(CONSOLE).plain();
        assert!(text.contains("Not here.") && !text.contains("Refresh") && !text.contains("Enter"));
        assert_eq!(typed(&mut screen, "\nnvme0n1\n"), None);
    }

    #[test]
    fn every_page_fits_the_smallest_console() {
        let mut full = disks();
        let part = full[0].parts[2].clone();
        full[0].parts.extend(vec![part; 40]);
        let mut screen = Screen::default();
        screen.update(full);
        for size in [CONSOLE, (48, 170)] {
            for view in [
                View::Disks,
                View::Again(1),
                View::Keep,
                View::Erase("nvme".into()),
            ] {
                screen.view = view.clone();
                let page = screen.page(size);
                assert_eq!(page.lines().len(), size.0);
                assert!(page.plain().contains("Esc Back"), "{view:?}");
                if view != View::Keep && !matches!(view, View::Again(_)) {
                    assert!(page.plain().contains("more partitions"), "{view:?}");
                }
                if matches!(view, View::Erase(_)) {
                    assert!(page.plain().contains("Type nvme0n1 to confirm."));
                }
            }
            let disk = screen.disk().unwrap();
            let text = progress(disk, Step::Copy, 1, 2, size).plain();
            assert!(text.contains("50 %") && text.contains("Check the stick"));
            assert!(text.contains("Leave the PC on"));
            assert!(finished(disk, size).plain().contains("Enter Restart"));
        }
    }
}

// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! The software list of a first start. One application becomes the primary one and more can
//! follow. The caller loads the list and acts on the answer. Nothing here opens a file or a
//! network connection.

use super::terminal::{ARROWS, Key, Page, Style, cell, sides, window};
use std::collections::BTreeSet;

const VERSION: usize = 16;
const SIZE: usize = 8;

/// Bytes to download and bytes on disk
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Size {
    pub download: u64,
    pub disk: u64,
}

pub enum Check {
    Tested,
    /// It passed the compatibility check, but nobody has run it here yet.
    Expected,
    /// The same, but it asks for rights that it does not get here.
    Limited(String),
    Blocked(String),
}

pub struct Software {
    pub id: String,
    pub name: String,
    pub version: String,
    pub summary: String,
    pub size: Size,
    /// Positions of the shared libraries it needs. Each one is downloaded once.
    pub libraries: Vec<usize>,
    pub check: Check,
}

#[derive(Debug, PartialEq, Eq)]
pub enum Answer {
    Back,
    /// The chosen IDs, the primary application first
    Continue(Vec<String>),
}

pub struct Chooser {
    software: Vec<Software>,
    libraries: Vec<Size>,
    search: String,
    found: Vec<usize>,
    current: usize,
    chosen: Vec<usize>,
    /// The second page shows what was chosen. Only an answer from there leads on.
    checking: bool,
    /// Enter took the current application because none was chosen. Going back undoes that.
    taken: bool,
    height: usize,
    notice: String,
}

impl Chooser {
    pub fn new(mut software: Vec<Software>, libraries: Vec<Size>) -> Self {
        software.sort_by_cached_key(|item| (item.name.to_lowercase(), item.id.clone()));
        let mut chooser = Self {
            software,
            libraries,
            search: String::new(),
            found: Vec::new(),
            current: 0,
            chosen: Vec::new(),
            checking: false,
            taken: false,
            height: 1,
            notice: String::new(),
        };
        chooser.find();
        chooser
    }

    /// Without a search, list everything that can be chosen. A search looks in names first,
    /// then in IDs, which often hold a shorter name, and in summaries. It ends with
    /// software that is not available, so that a person learns why. Spaces do not count,
    /// because the space bar chooses.
    fn find(&mut self) {
        let plain = |text: &str| text.replace(' ', "").to_lowercase();
        let text = plain(&self.search);
        let rank = |item: &Software| {
            let name = plain(&item.name);
            let blocked = matches!(item.check, Check::Blocked(_));
            let place = if text.is_empty() {
                return (!blocked).then_some(0);
            } else if name.starts_with(&text) {
                0
            } else if name.contains(&text) {
                1
            } else if item.id.to_lowercase().contains(&text) {
                2
            } else if plain(&item.summary).contains(&text) {
                3
            } else {
                return None;
            };
            Some(if blocked { place + 4 } else { place })
        };
        let items = self.software.iter().enumerate();
        let mut found: Vec<_> = items
            .filter_map(|(index, item)| Some((rank(item)?, index)))
            .collect();
        found.sort_unstable();
        self.found = found.into_iter().map(|(_, index)| index).collect();
        self.current = 0;
    }

    /// Act on a key, and return the answer once there is one.
    pub fn press(&mut self, key: Key) -> Option<Answer> {
        self.notice.clear();
        if self.checking {
            match key {
                Key::Enter => {
                    let ids = self.chosen.iter();
                    let ids = ids.map(|index| self.software[*index].id.clone());
                    return Some(Answer::Continue(ids.collect()));
                }
                Key::Escape => {
                    self.checking = false;
                    if std::mem::take(&mut self.taken) {
                        self.chosen.clear();
                    }
                }
                _ => {}
            }
            return None;
        }
        let last = self.found.len().saturating_sub(1);
        match key {
            Key::Char(' ') => self.choose(),
            Key::Char(letter) => {
                self.search.push(letter);
                self.find();
            }
            Key::Backspace => {
                self.search.pop();
                self.find();
            }
            Key::Escape if self.search.is_empty() => return Some(Answer::Back),
            Key::Escape => {
                self.search.clear();
                let item = self.found.get(self.current).copied();
                self.find();
                let place = self.found.iter().position(|index| Some(*index) == item);
                self.current = place.unwrap_or(0);
            }
            Key::Up => self.current = self.current.saturating_sub(1),
            Key::Down => self.current = (self.current + 1).min(last),
            Key::PageUp => self.current = self.current.saturating_sub(self.height),
            Key::PageDown => self.current = (self.current + self.height).min(last),
            Key::Home => self.current = 0,
            Key::End => self.current = last,
            Key::Enter => {
                if self.chosen.is_empty() {
                    self.choose();
                    self.taken = !self.chosen.is_empty();
                }
                self.checking = !self.chosen.is_empty();
            }
            _ => {}
        }
        None
    }

    fn choose(&mut self) {
        let Some(&index) = self.found.get(self.current) else {
            return;
        };
        let item = &self.software[index];
        if let Check::Blocked(_) = item.check {
            self.notice = format!("{} cannot be chosen.", item.name);
        } else if let Some(place) = self.chosen.iter().position(|chosen| *chosen == index) {
            self.chosen.remove(place);
        } else {
            self.chosen.push(index);
        }
    }

    /// What some applications need together. A shared library counts once.
    fn size(&self, items: impl Iterator<Item = usize>) -> Size {
        let mut libraries = BTreeSet::<usize>::new();
        let mut total = Size::default();
        let mut add = |size: Size| {
            total.download += size.download;
            total.disk += size.disk;
        };
        for index in items {
            add(self.software[index].size);
            libraries.extend(&self.software[index].libraries);
        }
        libraries
            .iter()
            .for_each(|index| add(self.libraries[*index]));
        total
    }

    /// What one application adds to the others that are chosen.
    fn adds(&self, index: usize) -> Size {
        let others = || self.chosen.iter().copied().filter(|other| *other != index);
        let (with, without) = (self.size(others().chain([index])), self.size(others()));
        Size {
            download: with.download - without.download,
            disk: with.disk - without.disk,
        }
    }

    fn detail(&self, index: usize) -> String {
        match &self.software[index].check {
            Check::Tested => "Tested on SoftwareOS.".into(),
            Check::Expected => "Should run, not tested yet.".into(),
            Check::Limited(limit) => format!("Should run {limit}, not tested yet."),
            Check::Blocked(reason) => format!("Not available yet: {reason}."),
        }
    }

    fn mark(&self, index: usize) -> &'static str {
        match self.chosen.iter().position(|chosen| *chosen == index) {
            Some(0) => "[P]",
            Some(_) => "[x]",
            None if matches!(self.software[index].check, Check::Blocked(_)) => "",
            None => "[ ]",
        }
    }

    /// What all chosen applications need
    fn total(&self) -> String {
        let size = self.size(self.chosen.iter().copied());
        let (download, disk) = (bytes(size.download), bytes(size.disk));
        format!("Download {download}, {disk} on disk")
    }

    /// What was chosen
    fn status(&self, width: usize) -> String {
        let mut names = self.chosen.iter().map(|i| &*self.software[*i].name);
        let Some(primary) = names.next() else {
            return "Nothing chosen yet. Enter continues with the highlighted application.".into();
        };
        let mut text = format!("Primary: {primary}");
        let more: Vec<_> = names.collect();
        if !more.is_empty() {
            text += &format!("   Also: {}", more.join(", "));
        }
        sides(&text, &self.total(), width)
    }

    pub fn page(&mut self, size: (usize, usize)) -> Page {
        if self.checking {
            self.check(size)
        } else {
            self.list(size)
        }
    }

    fn list(&mut self, size: (usize, usize)) -> Page {
        let mut page = Page::new(size, "Choose your software");
        let width = page.width();
        page.body()
            .text("Your first choice is the primary application. More are optional.");
        if page.roomy() {
            page.body().space();
        }
        let place = match self.found.len() {
            0 => "None found".into(),
            count => format!("{} of {count}", self.current + 1),
        };
        let search = format!("Type to search: {}_", self.search);
        page.body()
            .line(Style::Plain, &sides(&search, &place, width));
        if page.roomy() {
            page.body().space();
        }
        page.body().line(Style::Faint, &heading(width));

        let here = self.found.get(self.current).copied();
        page.message(&self.notice);
        let space = match here {
            Some(index) if self.chosen.contains(&index) => "Remove",
            _ => "Choose",
        };
        page.keys(&[(ARROWS, "Move"), ("Space", space)]);
        let escape = match &*self.search {
            "" => "Back",
            _ => "Clear search",
        };
        page.steps(Some(("Esc", escape)), Some(("Enter", "Continue")), &[]);

        let below = 7; // Two frames, with two lines and one line
        self.height = page.free().saturating_sub(below).max(1);
        for place in window(self.current, self.found.len(), self.height) {
            let index = self.found[place];
            let item = &self.software[index];
            let blocked = matches!(item.check, Check::Blocked(_));
            let size = if blocked {
                String::new()
            } else {
                bytes(self.adds(index).download)
            };
            let (marker, style) = match place == self.current {
                true => (">", Style::Current),
                false if blocked => (" ", Style::Faint),
                false => (" ", Style::Plain),
            };
            let mark = format!("{marker} {}", self.mark(index));
            page.body().line(
                style,
                &columns(width, &mark, &item.name, &item.version, &size),
            );
        }
        page.section("Details");
        let summary = here.map_or("", |index| &self.software[index].summary);
        page.body().line(Style::Plain, summary);
        let detail = here.map_or(String::new(), |index| self.detail(index));
        page.body().line(Style::Plain, &detail);
        page.section("Your choice");
        page.body().line(Style::Plain, &self.status(width));
        page
    }

    /// Everything that was chosen, on one page before anything starts
    fn check(&self, size: (usize, usize)) -> Page {
        let mut page = Page::new(size, "Check your software");
        let width = page.width();
        page.body()
            .text("Nothing is downloaded before you confirm. [P] is your primary application.");
        page.body().space();
        page.body().line(Style::Faint, &heading(width));
        let count = match self.chosen.len() {
            1 => "1 application".into(),
            count => format!("{count} applications"),
        };
        page.steps(Some(("Esc", "Back")), Some(("Enter", "Install")), &[]);
        let below = 3; // A frame with one line
        for place in window(0, self.chosen.len(), page.free().saturating_sub(below)) {
            let (index, before) = (self.chosen[place], &self.chosen[..place]);
            // Each one adds to those above it, so that the column sums up to the total.
            let size = |items: &[usize]| self.size(items.iter().copied()).download;
            let adds = bytes(size(&self.chosen[..=place]) - size(before));
            let (item, mark) = (&self.software[index], format!("  {}", self.mark(index)));
            let line = columns(width, &mark, &item.name, &item.version, &adds);
            page.body().line(Style::Plain, &line);
        }
        page.section("Total");
        page.body()
            .line(Style::Plain, &sides(&count, &self.total(), width));
        page
    }
}

fn columns(width: usize, mark: &str, name: &str, version: &str, size: &str) -> String {
    let name = cell(name, width.saturating_sub(6 + 2 + VERSION + 2 + SIZE));
    let version = cell(version, VERSION);
    format!("{mark:<6}{name}  {version}  {size:>SIZE$}")
}

fn heading(width: usize) -> String {
    columns(width, "", "Name", "Version", "Download")
}

fn bytes(count: u64) -> String {
    match count as f64 / 1e6 {
        small if small < 9.95 => format!("{small:.1} MB"),
        medium if medium < 999.5 => format!("{medium:.0} MB"),
        large => format!("{:.1} GB", large / 1e3),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const CONSOLE: (usize, usize) = (25, 80);
    const SPACE: Key = Key::Char(' ');

    fn item(name: &str, megabytes: u64, libraries: &[usize], check: Check) -> Software {
        Software {
            id: format!("org.example.{}", name.replace(' ', "")),
            name: name.into(),
            version: "1.2".into(),
            summary: format!("Summary of {name}"),
            size: Size {
                download: megabytes * 1_000_000,
                disk: megabytes * 3_000_000,
            },
            libraries: libraries.to_vec(),
            check,
        }
    }

    /// Four applications that can be chosen, one that cannot, and two shared libraries.
    fn chooser() -> Chooser {
        let blocked = Check::Blocked("needs X11".into());
        let mut editor = item("photo editor", 100, &[0, 1], Check::Tested);
        editor.summary = "Change pictures".into();
        let software = vec![
            item("Viewer", 20, &[0], Check::Expected),
            editor,
            item("Old Photo Tool", 5, &[], blocked),
            item("Album", 2, &[], Check::Expected),
            item(
                "My Photo Book",
                900,
                &[1],
                Check::Limited("without cameras".into()),
            ),
        ];
        let library = |megabytes: u64| Size {
            download: megabytes * 1_000_000,
            disk: megabytes * 2_000_000,
        };
        Chooser::new(software, vec![library(300), library(50)])
    }

    /// The highlighted row
    fn current(page: &Page) -> String {
        page.styled(Style::Current).unwrap()
    }

    fn type_text(chooser: &mut Chooser, text: &str) {
        for letter in text.chars() {
            assert_eq!(chooser.press(Key::Char(letter)), None);
        }
    }

    fn press(chooser: &mut Chooser, keys: &[Key]) {
        for key in keys {
            assert_eq!(chooser.press(*key), None);
        }
    }

    fn names(chooser: &Chooser) -> Vec<&str> {
        chooser
            .found
            .iter()
            .map(|index| &*chooser.software[*index].name)
            .collect()
    }

    fn screen(chooser: &mut Chooser) -> String {
        chooser.page(CONSOLE).plain()
    }

    #[test]
    fn the_list_is_alphabetical_and_leaves_out_what_cannot_run() {
        let mut chooser = chooser();
        assert_eq!(
            names(&chooser),
            ["Album", "My Photo Book", "photo editor", "Viewer"]
        );
        let text = screen(&mut chooser);
        for part in [
            "Choose your software",
            "Name",
            "Version",
            "Download",
            "1 of 4",
            "Type to search: _",
            "\u{2191} \u{2193} Move   Space Choose",
            "Esc Back   ",
            "   Enter Continue",
        ] {
            assert!(text.contains(part), "{part}");
        }
        assert!(text.contains("Nothing chosen yet.") && !text.contains("Old Photo Tool"));
        let page = chooser.page(CONSOLE);
        assert!(
            current(&page).starts_with("> [ ] Album "),
            "{}",
            current(&page)
        );
        assert!(current(&page).ends_with("  1.2                 2.0 MB"));
    }

    #[test]
    fn a_search_prefers_names_and_explains_what_is_missing() {
        let mut chooser = chooser();
        type_text(&mut chooser, "PHOTO");
        assert_eq!(
            names(&chooser),
            ["photo editor", "My Photo Book", "Old Photo Tool"]
        );
        press(&mut chooser, &[Key::End]);
        assert!(screen(&mut chooser).contains("Not available yet: needs X11."));
        for key in [Key::Char(' '), Key::Enter] {
            press(&mut chooser, &[key]);
            assert!(screen(&mut chooser).contains("Old Photo Tool cannot be chosen."));
            assert!(chooser.chosen.is_empty() && !chooser.checking);
        }
        // The space bar chooses, so a name is found without its spaces.
        press(&mut chooser, &[Key::Escape]);
        type_text(&mut chooser, "photoe");
        assert_eq!(names(&chooser), ["photo editor"]);

        press(&mut chooser, &[Key::Escape]);
        type_text(&mut chooser, "pictures");
        assert_eq!(names(&chooser), ["photo editor"]);
        press(&mut chooser, &[Key::Escape]);
        // Every ID here starts with org.example, which no name or summary contains.
        type_text(&mut chooser, "example.my");
        assert_eq!(names(&chooser), ["My Photo Book"]);
        let text = screen(&mut chooser);
        assert!(text.contains("Should run without cameras, not tested yet."));
        press(&mut chooser, &[Key::Escape]);
        type_text(&mut chooser, "picturesx");
        let text = screen(&mut chooser);
        assert!(text.contains("None found") && text.contains("Esc Clear search"));
        press(
            &mut chooser,
            &[
                Key::Enter,
                Key::Char(' '),
                Key::Down,
                Key::PageDown,
                Key::End,
                Key::Backspace,
            ],
        );
        assert_eq!(names(&chooser), ["photo editor"]);
        // Clearing the search shows the same application among its neighbors.
        press(&mut chooser, &[Key::Escape]);
        assert!(current(&chooser.page(CONSOLE)).contains("photo editor"));
        assert_eq!(names(&chooser).len(), 4);
    }

    #[test]
    fn the_first_choice_is_the_primary_application() {
        let mut chooser = chooser();
        press(&mut chooser, &[Key::End, SPACE]);
        let text = screen(&mut chooser);
        assert!(text.contains("> [P] Viewer") && text.contains("Primary: Viewer"));
        assert!(text.contains("Space Remove"));
        press(&mut chooser, &[Key::Home, SPACE, Key::Down]);
        let text = screen(&mut chooser);
        assert!(text.contains("\n[x] Album") && text.contains("Primary: Viewer   Also: Album"));
        let continued = |chooser: &mut Chooser| {
            press(chooser, &[Key::Enter]);
            chooser.press(Key::Enter)
        };
        let ids = |names: &[&str]| {
            let ids = names.iter().map(|name| format!("org.example.{name}"));
            Some(Answer::Continue(ids.collect()))
        };
        assert_eq!(continued(&mut chooser), ids(&["Viewer", "Album"]));
        // Removing it hands the role to the next choice.
        press(&mut chooser, &[Key::Escape, Key::End, SPACE]);
        assert!(screen(&mut chooser).contains("Primary: Album  "));
        assert_eq!(continued(&mut chooser), ids(&["Album"]));
        press(&mut chooser, &[Key::Escape, Key::Home, SPACE]);
        assert!(screen(&mut chooser).contains("Nothing chosen yet."));
    }

    #[test]
    fn enter_goes_on_and_escape_goes_back() {
        let mut chooser = chooser();
        type_text(&mut chooser, "photo");
        press(&mut chooser, &[SPACE, Key::Down, Key::Enter]);
        let text = screen(&mut chooser);
        for part in [
            "Check your software",
            "Esc Back   ",
            "   Enter Install",
            "[P] photo editor",
            "\n1 application  ",
        ] {
            assert!(text.contains(part), "{part}");
        }
        // Only Enter installs. Esc shows the list as it was, and there it goes one step back.
        press(&mut chooser, &[Key::Tab, Key::Down, SPACE, Key::Char('x')]);
        assert!(screen(&mut chooser).contains("Check your software"));
        press(&mut chooser, &[Key::Escape, Key::Up]);
        assert!(screen(&mut chooser).contains("Type to search: photo_"));
        assert!(current(&chooser.page(CONSOLE)).starts_with("> [P] photo editor "));
        press(&mut chooser, &[Key::Escape]);
        assert!(screen(&mut chooser).contains("Type to search: _"));
        assert_eq!(chooser.press(Key::Escape), Some(Answer::Back));
    }

    #[test]
    fn enter_alone_takes_the_highlighted_application() {
        let mut chooser = chooser();
        press(&mut chooser, &[Key::Enter]);
        assert!(screen(&mut chooser).contains("[P] Album"));
        // Back in the list nothing is chosen, so that another one can take its place.
        press(&mut chooser, &[Key::Escape]);
        assert!(screen(&mut chooser).contains("Nothing chosen yet."));
        press(&mut chooser, &[Key::End, Key::Enter]);
        let ids = vec!["org.example.Viewer".into()];
        assert_eq!(chooser.press(Key::Enter), Some(Answer::Continue(ids)));
        // What was chosen with the space bar stays.
        press(&mut chooser, &[Key::Escape, SPACE, Key::Enter, Key::Escape]);
        assert!(screen(&mut chooser).contains("Primary: Viewer"));
    }

    #[test]
    fn shared_libraries_are_counted_once() {
        let mut chooser = chooser();
        let size = |chooser: &Chooser, name: &str| {
            let index = chooser
                .software
                .iter()
                .position(|item| item.name == name)
                .unwrap();
            chooser.adds(index).download / 1_000_000
        };
        assert_eq!(size(&chooser, "photo editor"), 450);
        assert_eq!(size(&chooser, "Viewer"), 320);
        press(&mut chooser, &[Key::End, SPACE]);
        assert_eq!(size(&chooser, "photo editor"), 150);
        assert_eq!(
            size(&chooser, "Viewer"),
            320,
            "its own size does not depend on itself"
        );
        press(&mut chooser, &[Key::Up, SPACE]);
        assert_eq!(size(&chooser, "Viewer"), 20);
        let text = screen(&mut chooser);
        assert!(text.contains("Download 470 MB, 1.1 GB on disk\n"), "{text}");
        assert!(text.contains("Tested on SoftwareOS."));
        // On the second page the column sums up to the total.
        press(&mut chooser, &[Key::Enter]);
        let text = screen(&mut chooser);
        let rows = text.lines().filter(|line| line.starts_with('['));
        let rows: Vec<_> = rows
            .map(|row| row.split_whitespace().collect::<Vec<_>>())
            .collect();
        assert_eq!(rows[0], ["[P]", "Viewer", "1.2", "320", "MB"]);
        assert_eq!(rows[1], ["[x]", "photo", "editor", "1.2", "150", "MB"]);
        assert!(text.contains("2 applications ") && text.contains("Download 470 MB, 1.1 GB"));
    }

    #[test]
    fn a_long_list_moves_by_page_on_every_console() {
        let all = (0..500).map(|n| item(&format!("App {n:03}"), n + 1, &[], Check::Expected));
        let mut chooser = Chooser::new(all.collect(), Vec::new());
        for (size, rows) in [((25, 80), 9), ((67, 240), 42), ((24, 80), 8)] {
            press(&mut chooser, &[Key::Home]);
            assert_eq!(chooser.page(size).plain().matches("[ ] App").count(), rows);
            press(&mut chooser, &[Key::PageDown]);
            assert!(current(&chooser.page(size)).contains(&format!("App {rows:03}")));
            press(&mut chooser, &[Key::End, Key::PageUp]);
            assert!(current(&chooser.page(size)).contains(&format!("App {:03}", 499 - rows)));
        }
        // Even a console that is too small shows no broken row, on either page.
        press(&mut chooser, &[SPACE]);
        for size in [(12, 30), (5, 10), (1, 1)] {
            for keys in [[Key::Down, Key::PageDown], [Key::Enter, Key::Escape]] {
                assert_eq!(chooser.page(size).lines().len(), size.0);
                press(&mut chooser, &keys[..1]);
                assert_eq!(chooser.page(size).lines().len(), size.0);
                press(&mut chooser, &keys[1..]);
            }
        }
        assert!(
            Chooser::new(Vec::new(), Vec::new())
                .page(CONSOLE)
                .plain()
                .contains("None found")
        );
    }

    #[test]
    fn sizes_are_short() {
        let sizes = [
            0,
            400_000,
            9_960_000,
            808_600_000,
            999_700_000,
            2_249_000_000,
        ];
        let text = ["0.0 MB", "0.4 MB", "10 MB", "809 MB", "1.0 GB", "2.2 GB"];
        assert_eq!(sizes.map(bytes), text);
    }
}

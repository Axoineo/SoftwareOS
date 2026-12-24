// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! The software list of a first start. One application becomes the primary one and more can
//! follow. The caller loads the list and acts on the answer. Nothing here opens a file or a
//! network connection.

use super::terminal::{Key, Line, Page, Style, cell, sides, window};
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

#[derive(Clone, Copy, PartialEq, Eq)]
enum Focus {
    List,
    Continue,
    Back,
}

pub struct Chooser {
    software: Vec<Software>,
    libraries: Vec<Size>,
    search: String,
    found: Vec<usize>,
    current: usize,
    chosen: Vec<usize>,
    focus: Focus,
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
            focus: Focus::List,
            height: 1,
            notice: String::new(),
        };
        chooser.find();
        chooser
    }

    /// Without a search, list everything that can be chosen. A search looks in names first,
    /// then in IDs, which often hold a shorter name, and in summaries. It ends with
    /// software that is not available, so that a person learns why.
    fn find(&mut self) {
        let text = self.search.trim().to_lowercase();
        let rank = |item: &Software| {
            let name = item.name.to_lowercase();
            let blocked = matches!(item.check, Check::Blocked(_));
            let place = if text.is_empty() {
                return (!blocked).then_some(0);
            } else if name.starts_with(&text) {
                0
            } else if name.contains(&text) {
                1
            } else if item.id.to_lowercase().contains(&text) {
                2
            } else if item.summary.to_lowercase().contains(&text) {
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

    /// Act on a key. The answer comes from one of the two buttons.
    pub fn press(&mut self, key: Key) -> Option<Answer> {
        self.notice.clear();
        let last = self.found.len().saturating_sub(1);
        match (key, self.focus) {
            // Typing always searches, wherever the highlight is.
            (Key::Char(' '), _) if self.search.is_empty() => {}
            (Key::Char(letter), _) => {
                self.focus = Focus::List;
                self.search.push(letter);
                self.find();
            }
            (Key::Backspace, _) => {
                self.focus = Focus::List;
                self.search.pop();
                self.find();
            }
            (Key::Escape, _) => {
                self.focus = Focus::List;
                self.search.clear();
                let item = self.found.get(self.current).copied();
                self.find();
                let place = self.found.iter().position(|index| Some(*index) == item);
                self.current = place.unwrap_or(0);
            }
            (Key::Up, Focus::List) => self.current = self.current.saturating_sub(1),
            (Key::Down, Focus::List) => self.current = (self.current + 1).min(last),
            (Key::PageUp, Focus::List) => self.current = self.current.saturating_sub(self.height),
            (Key::PageDown, Focus::List) => self.current = (self.current + self.height).min(last),
            (Key::Home, Focus::List) => self.current = 0,
            (Key::End, Focus::List) => self.current = last,
            (Key::Enter, Focus::List) => self.choose(),
            (Key::Tab, Focus::List) | (Key::Up | Key::BackTab, Focus::Back) => {
                self.focus = Focus::Continue;
            }
            (Key::BackTab, Focus::List) | (Key::Down | Key::Tab, Focus::Continue) => {
                self.focus = Focus::Back;
            }
            (Key::Up | Key::BackTab, Focus::Continue) | (Key::Tab, Focus::Back) => {
                self.focus = Focus::List;
            }
            (Key::Enter, Focus::Continue) if self.chosen.is_empty() => {
                self.focus = Focus::List;
                self.notice = "Choose at least one application first.".into();
            }
            (Key::Enter, Focus::Continue) => {
                let ids = self
                    .chosen
                    .iter()
                    .map(|index| self.software[*index].id.clone());
                return Some(Answer::Continue(ids.collect()));
            }
            (Key::Enter, Focus::Back) => return Some(Answer::Back),
            _ => {}
        }
        None
    }

    fn choose(&mut self) {
        let Some(&index) = self.found.get(self.current) else {
            return;
        };
        let name = &self.software[index].name;
        self.notice = if let Check::Blocked(_) = self.software[index].check {
            format!("{name} cannot be chosen.")
        } else if let Some(place) = self.chosen.iter().position(|chosen| *chosen == index) {
            self.chosen.remove(place);
            match self.chosen.first() {
                Some(next) if place == 0 => format!(
                    "{name} removed. {} is the primary application now.",
                    self.software[*next].name
                ),
                _ => format!("{name} removed."),
            }
        } else {
            self.chosen.push(index);
            if self.chosen.len() == 1 {
                format!("{name} is your primary application. Choose more or press Tab.")
            } else {
                format!("{name} added.")
            }
        };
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

    fn total(&self, width: usize) -> String {
        let names: Vec<_> = self
            .chosen
            .iter()
            .map(|index| &*self.software[*index].name)
            .collect();
        let Some((primary, more)) = names.split_first() else {
            return "Nothing chosen yet.".into();
        };
        let mut text = format!("Primary: {primary}");
        if !more.is_empty() {
            text += &format!("   Also: {}", more.join(", "));
        }
        let size = self.size(self.chosen.iter().copied());
        let size = format!(
            "Download {}, {} on disk",
            bytes(size.download),
            bytes(size.disk)
        );
        sides(&text, &size, width)
    }

    pub fn page(&mut self, size: (usize, usize)) -> Page {
        let mut page = Page::new(size, "Choose your software");
        let width = page.width();
        page.body.text(
            "Type to search, move with the arrow keys and press Enter to choose. \
             The first one becomes your primary application.",
        );
        page.body.space();
        let place = match self.found.len() {
            0 => "None found".into(),
            count => format!("{} of {count}", self.current + 1),
        };
        let search = format!("Search: {}_", self.search);
        page.body.line(Style::Plain, &sides(&search, &place, width));
        if page.roomy() {
            page.body.space();
        }
        let name = width.saturating_sub(6 + 2 + VERSION + 2 + SIZE);
        let columns = |mark: &str, title: &str, version: &str, size: &str| {
            let (title, version) = (cell(title, name), cell(version, VERSION));
            format!("{mark:<6}{title}  {version}  {size:>SIZE$}")
        };
        page.body
            .line(Style::Faint, &columns("", "Name", "Version", "Download"));

        let here = self.found.get(self.current).copied();
        page.foot.space();
        page.foot.line(
            Style::Plain,
            here.map_or("", |index| &self.software[index].summary),
        );
        let detail = here.map_or("Press Esc to clear the search.".into(), |i| self.detail(i));
        page.foot.line(Style::Plain, &detail);
        page.foot.space();
        page.foot.line(Style::Plain, &self.total(width));
        page.foot.line(Style::Plain, &self.notice);
        if page.roomy() {
            page.foot.space();
        }
        // The way out of a long list stands beside the button, not only in a sentence far above.
        let way = match self.focus {
            Focus::List => "  press Tab",
            _ => "",
        };
        for (focus, button, way) in [
            (Focus::Continue, "[ Continue ]", way),
            (Focus::Back, "[ Back     ]", ""),
        ] {
            let indent = width.saturating_sub(button.len()) / 2;
            let text = format!("{button}{way}");
            page.foot.push(Line {
                style: highlight(self.focus == focus),
                indent,
                text: cell(&text, text.len().min(width - indent)),
            });
        }

        self.height = page.free().max(1);
        for place in window(self.current, self.found.len(), page.free()) {
            let index = self.found[place];
            let item = &self.software[index];
            let blocked = matches!(item.check, Check::Blocked(_));
            let marker = if place == self.current { ">" } else { " " };
            let mark = match self.chosen.iter().position(|chosen| *chosen == index) {
                Some(0) => "[P]",
                Some(_) => "[x]",
                None if blocked => "",
                None => "[ ]",
            };
            let size = if blocked {
                String::new()
            } else {
                bytes(self.adds(index).download)
            };
            let style = match highlight(place == self.current && self.focus == Focus::List) {
                Style::Plain if blocked => Style::Faint,
                style => style,
            };
            let mark = format!("{marker} {mark}");
            page.body
                .line(style, &columns(&mark, &item.name, &item.version, &size));
        }
        page
    }
}

fn highlight(current: bool) -> Style {
    if current {
        Style::Current
    } else {
        Style::Plain
    }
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

    /// The highlighted row or button
    fn current(page: &Page) -> String {
        let mut lines = page.lines().into_iter().flatten();
        let line = lines.find(|line| line.style == Style::Current).unwrap();
        line.text.trim_end().to_owned()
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
            "Search: _",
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
        type_text(&mut chooser, " PHOTO");
        assert_eq!(
            names(&chooser),
            ["photo editor", "My Photo Book", "Old Photo Tool"]
        );
        press(&mut chooser, &[Key::End]);
        assert!(screen(&mut chooser).contains("Not available yet: needs X11."));
        press(&mut chooser, &[Key::Enter]);
        assert!(screen(&mut chooser).contains("Old Photo Tool cannot be chosen."));
        assert!(chooser.chosen.is_empty());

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
        assert!(text.contains("None found") && text.contains("Press Esc to clear"));
        press(
            &mut chooser,
            &[
                Key::Enter,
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
        press(&mut chooser, &[Key::End, Key::Enter]);
        let text = screen(&mut chooser);
        assert!(text.contains("> [P] Viewer") && text.contains("Primary: Viewer"));
        assert!(text.contains("Viewer is your primary application."));
        press(&mut chooser, &[Key::Home, Key::Enter, Key::Down]);
        let text = screen(&mut chooser);
        assert!(text.contains("  [x] Album") && text.contains("Primary: Viewer   Also: Album"));
        let continued = |chooser: &mut Chooser| {
            press(chooser, &[Key::Tab]);
            chooser.press(Key::Enter)
        };
        let ids = |names: &[&str]| {
            let ids = names.iter().map(|name| format!("org.example.{name}"));
            Some(Answer::Continue(ids.collect()))
        };
        assert_eq!(continued(&mut chooser), ids(&["Viewer", "Album"]));
        // Removing it hands the role to the next choice.
        press(&mut chooser, &[Key::Up, Key::End, Key::Enter]);
        assert!(screen(&mut chooser).contains("Album is the primary application now."));
        assert_eq!(continued(&mut chooser), ids(&["Album"]));
        press(&mut chooser, &[Key::Up, Key::Home, Key::Enter]);
        assert!(screen(&mut chooser).contains("Album removed."));
        assert!(screen(&mut chooser).contains("Nothing chosen yet."));
    }

    #[test]
    fn continue_needs_a_choice_and_back_does_not() {
        let mut chooser = chooser();
        assert!(screen(&mut chooser).contains("[ Continue ]  press Tab\n"));
        press(&mut chooser, &[Key::Tab]);
        assert_eq!(current(&chooser.page(CONSOLE)), "[ Continue ]");
        assert!(!screen(&mut chooser).contains("press Tab"));
        press(&mut chooser, &[Key::Enter]);
        assert!(screen(&mut chooser).contains("Choose at least one application first."));
        assert!(current(&chooser.page(CONSOLE)).contains("Album"));
        press(&mut chooser, &[Key::Tab, Key::Down, Key::Down]);
        assert_eq!(current(&chooser.page(CONSOLE)), "[ Back     ]");
        assert_eq!(chooser.press(Key::Enter), Some(Answer::Back));
        // Tab goes around, Shift+Tab goes back, and typing returns to the list.
        press(&mut chooser, &[Key::Tab]);
        assert!(current(&chooser.page(CONSOLE)).contains("Album"));
        press(&mut chooser, &[Key::BackTab, Key::BackTab]);
        assert_eq!(current(&chooser.page(CONSOLE)), "[ Continue ]");
        type_text(&mut chooser, "v");
        assert!(current(&chooser.page(CONSOLE)).contains("Viewer"));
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
        press(&mut chooser, &[Key::End, Key::Enter]);
        assert_eq!(size(&chooser, "photo editor"), 150);
        assert_eq!(
            size(&chooser, "Viewer"),
            320,
            "its own size does not depend on itself"
        );
        press(&mut chooser, &[Key::Up, Key::Enter]);
        assert_eq!(size(&chooser, "Viewer"), 20);
        let text = screen(&mut chooser);
        assert!(text.contains("Download 470 MB, 1.1 GB on disk\n"), "{text}");
        assert!(text.contains("Tested on SoftwareOS."));
    }

    #[test]
    fn a_long_list_moves_by_page_on_every_console() {
        let all = (0..500).map(|n| item(&format!("App {n:03}"), n + 1, &[], Check::Expected));
        let mut chooser = Chooser::new(all.collect(), Vec::new());
        for (size, rows) in [((25, 80), 10), ((67, 240), 47), ((24, 80), 9)] {
            press(&mut chooser, &[Key::Home]);
            assert_eq!(chooser.page(size).plain().matches("[ ] App").count(), rows);
            press(&mut chooser, &[Key::PageDown]);
            assert!(current(&chooser.page(size)).contains(&format!("App {rows:03}")));
            press(&mut chooser, &[Key::End, Key::PageUp]);
            assert!(current(&chooser.page(size)).contains(&format!("App {:03}", 499 - rows)));
        }
        // Even a console that is too small shows no broken row.
        for size in [(12, 30), (5, 10), (1, 1)] {
            assert_eq!(chooser.page(size).lines().len(), size.0);
            press(&mut chooser, &[Key::Down, Key::PageDown]);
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

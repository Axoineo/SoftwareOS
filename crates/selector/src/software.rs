// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! The list of software. A person chooses what to install, what to remove and which application
//! is the primary one. The caller loads the list and acts on the answer. Nothing here opens a
//! file or a network connection.

use super::flathub::{self, Installed};
use super::terminal::{self, ARROWS, Key, Page, Style, cell, sides, window};
use std::collections::BTreeSet;

const VERSION: usize = 16;
const SIZE: usize = 9;

/// Bytes to download and bytes on disk
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Size {
    pub download: u64,
    pub disk: u64,
}

#[derive(Debug, PartialEq, Eq)]
enum Check {
    /// It has run on SoftwareOS. The list names the version if Flathub has another one now.
    Tested(Option<String>),
    /// It passed the compatibility check, but nobody has run it here yet.
    Expected,
    Blocked(String),
}

#[derive(Debug, PartialEq, Eq)]
struct Software {
    id: String,
    name: String,
    version: String,
    summary: String,
    note: String,
    size: Size,
    /// Positions of the shared libraries it needs. Each one is downloaded once.
    libraries: Vec<usize>,
    check: Check,
    /// What it asks for and does not get here yet
    limits: String,
    installed: bool,
}

/// Something that several applications share, such as org.gnome.Platform/x86_64/51
#[derive(Debug, PartialEq, Eq)]
struct Library {
    name: String,
    size: Size,
    installed: bool,
}

#[derive(Debug, Default, PartialEq, Eq)]
pub struct List {
    /// The day of the last change on Flathub that it contains
    pub day: String,
    software: Vec<Software>,
    libraries: Vec<Library>,
}

impl List {
    /// Read what tools/flathub.py has written, which also describes the fields. A list with a
    /// broken line is of no use.
    pub fn read(text: &str) -> Option<Self> {
        let mut list = Self::default();
        let size = |download: &str, disk: &str| {
            Some(Size {
                download: download.parse().ok()?,
                disk: disk.parse().ok()?,
            })
        };
        for line in text.lines() {
            match line.split('\t').collect::<Vec<_>>()[..] {
                ["list", day] => list.day = day.into(),
                ["library", name, download, disk] => {
                    list.libraries.push(Library {
                        name: name.into(),
                        size: size(download, disk)?,
                        installed: false,
                    });
                }
                [
                    "application",
                    id,
                    name,
                    version,
                    download,
                    disk,
                    libraries,
                    check,
                    limits,
                    summary,
                    note,
                ] => {
                    let known = |place: &str| {
                        let place = place.parse().ok()?;
                        (place < list.libraries.len()).then_some(place)
                    };
                    list.software.push(Software {
                        id: flathub::is_id(id).then(|| id.into())?,
                        name: name.into(),
                        version: version.into(),
                        summary: summary.into(),
                        note: note.into(),
                        size: size(download, disk)?,
                        libraries: libraries
                            .split_terminator(',')
                            .map(known)
                            .collect::<Option<_>>()?,
                        check: match check.split_once(':').unwrap_or((check, "")) {
                            ("tested", "") => Check::Tested(None),
                            ("tested", version) => Check::Tested(Some(version.into())),
                            ("expected", "") => Check::Expected,
                            ("blocked", reason) if !reason.is_empty() => {
                                Check::Blocked(reason.into())
                            }
                            _ => return None,
                        },
                        limits: limits.into(),
                        installed: false,
                    });
                }
                _ => return None,
            }
        }
        (!list.software.is_empty()).then_some(list)
    }

    /// Look which libraries are installed. They cost nothing any more.
    pub fn with_installed(mut self, installed: impl Fn(&str) -> bool) -> Self {
        for library in &mut self.libraries {
            library.installed = installed(&library.name);
        }
        self
    }
}

/// What this PC has when the list opens
#[derive(Default)]
pub struct Here {
    /// The primary application comes first.
    pub installed: Vec<Installed>,
    /// Bytes for more software
    pub room: u64,
    /// Software is only kept in memory.
    pub memory: bool,
    /// The list could not be loaded again.
    pub old: bool,
    /// What Esc does on the first page
    pub leave: &'static str,
}

/// One application to install, with everything that it adds to those before it
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Wanted {
    pub id: String,
    pub name: String,
    pub download: u64,
    /// The names of its shared libraries
    pub libraries: Vec<String>,
}

#[derive(Debug, Default, PartialEq, Eq)]
pub struct Plan {
    /// The primary application comes first if it is one of them.
    pub install: Vec<Wanted>,
    pub remove: Vec<Installed>,
    pub primary: Installed,
    /// The new ones only fit after the libraries that nothing needs any more are gone.
    pub clean: bool,
}

impl Plan {
    /// What to say after everything that needed no download
    pub fn done(&self) -> String {
        let names: Vec<_> = self.remove.iter().map(|app| &*app.name).collect();
        match names.is_empty() {
            true => String::new(),
            false => format!("Removed: {}", names.join(", ")),
        }
    }
}

#[derive(Debug, PartialEq, Eq)]
pub enum Answer {
    Back,
    Continue(Plan),
}

pub struct Chooser {
    list: List,
    here: Here,
    search: String,
    found: Vec<usize>,
    current: usize,
    /// What the PC shall have in the end, the primary application first
    chosen: Vec<usize>,
    /// The second page shows what will happen. Only an answer from there leads on.
    checking: bool,
    /// The current line of the second page
    line: usize,
    /// Enter took this application because nothing else was to do. Going back undoes that.
    taken: Option<usize>,
    /// What was chosen before the space bar was pressed in a search
    before: Option<Vec<usize>>,
    height: usize,
    notice: String,
}

impl Chooser {
    /// Start with what is installed, or with an earlier choice.
    pub fn new(mut list: List, here: Here, earlier: &[String]) -> Self {
        for app in &here.installed {
            if let Some(item) = list.software.iter_mut().find(|item| item.id == app.id) {
                item.installed = true;
                item.version.clone_from(&app.version);
            } else {
                // Flathub does not offer it any more, but a person can still remove it.
                list.software.push(Software {
                    id: app.id.clone(),
                    name: app.name.clone(),
                    version: app.version.clone(),
                    summary: String::new(),
                    note: String::new(),
                    size: Size::default(),
                    libraries: Vec::new(),
                    check: Check::Expected,
                    limits: String::new(),
                    installed: true,
                });
            }
        }
        list.software
            .sort_by_cached_key(|item| (item.name.to_lowercase(), item.id.clone()));
        let place = |id: &String| list.software.iter().position(|item| item.id == *id);
        let chosen = if earlier.is_empty() {
            here.installed
                .iter()
                .filter_map(|app| place(&app.id))
                .collect()
        } else {
            earlier.iter().filter_map(place).collect()
        };
        let mut chooser = Self {
            list,
            here,
            search: String::new(),
            found: Vec::new(),
            current: 0,
            chosen,
            checking: false,
            line: 0,
            taken: None,
            before: None,
            height: 1,
            notice: String::new(),
        };
        chooser.find();
        // Begin with the primary application, so that Enter alone changes nothing.
        let mut places = chooser.found.iter();
        let primary = places.position(|index| Some(index) == chooser.chosen.first());
        chooser.current = primary.unwrap_or(0);
        chooser
    }

    /// Say something above the keys until the next one is pressed.
    pub fn say(&mut self, notice: String) {
        self.notice = notice;
    }

    /// The IDs that are marked, for `new`
    pub fn choice(&self) -> Vec<String> {
        let ids = self.chosen.iter();
        ids.map(|index| self.list.software[*index].id.clone())
            .collect()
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
            let blocked = matches!(item.check, Check::Blocked(_)) && !item.installed;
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
        let items = self.list.software.iter().enumerate();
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
            return self.press_check(key);
        }
        let last = self.found.len().saturating_sub(1);
        let before = self.before.take();
        match key {
            Key::Char(' ') => {
                let now = (!self.search.is_empty()).then(|| self.chosen.clone());
                self.before = before.or(now);
                self.choose();
            }
            Key::Char(letter) => {
                self.search.extend(before.as_ref().map(|_| ' '));
                self.search.push(letter);
                self.find();
                if before.is_some() && !self.names_have_the_search() {
                    // The space chose something, and the next search begins.
                    self.search = letter.into();
                    self.find();
                } else if let Some(chosen) = before {
                    // The space belongs to a longer name, such as "gnu image".
                    self.chosen = chosen;
                }
            }
            Key::Backspace => {
                self.search.pop();
                self.search.truncate(self.search.trim_end().len());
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
                let here = self.found.get(self.current).copied();
                if self.is_unchanged() && here.is_some_and(|index| !self.is_chosen(index)) {
                    self.choose();
                    self.taken = here.filter(|index| self.is_chosen(*index));
                    self.checking = self.taken.is_some();
                } else {
                    self.checking = !self.chosen.is_empty() || !self.is_unchanged();
                }
                self.line = 0;
            }
            _ => {}
        }
        None
    }

    fn press_check(&mut self, key: Key) -> Option<Answer> {
        let last = self.lines().len().saturating_sub(1);
        match key {
            Key::Enter => return Some(Answer::Continue(self.plan())),
            Key::Escape => {
                self.checking = false;
                let taken = self.taken.take();
                self.chosen.retain(|index| Some(*index) != taken);
            }
            Key::Up => self.line = self.line.saturating_sub(1),
            Key::Down => self.line = (self.line + 1).min(last),
            Key::Home => self.line = 0,
            Key::End => self.line = last,
            Key::Char('p' | 'P') if (1..self.chosen.len()).contains(&self.line) => {
                let index = self.chosen.remove(self.line);
                self.chosen.insert(0, index);
                self.line = 0;
            }
            _ => {}
        }
        None
    }

    /// Whether a name has the search with its spaces. Only then the space bar was part of a name.
    fn names_have_the_search(&self) -> bool {
        let text = self.search.to_lowercase();
        let mut names = (self.found.iter()).map(|index| &self.list.software[*index].name);
        names.any(|name| name.to_lowercase().contains(&text))
    }

    fn is_chosen(&self, index: usize) -> bool {
        self.chosen.contains(&index)
    }

    /// Everything that is installed and shall go
    fn removed(&self) -> impl Iterator<Item = usize> + '_ {
        let items = self.list.software.iter().enumerate();
        items
            .filter(|(index, item)| item.installed && !self.is_chosen(*index))
            .map(|(index, _)| index)
    }

    /// Everything that is chosen and not installed yet
    fn new_ones(&self) -> impl Iterator<Item = usize> + '_ {
        let chosen = self.chosen.iter().copied();
        chosen.filter(|index| !self.list.software[*index].installed)
    }

    /// Whether the PC has everything that is marked, and nothing else.
    fn is_unchanged(&self) -> bool {
        self.removed().next().is_none() && self.new_ones().next().is_none()
    }

    /// What the second page lists: everything that stays or comes, then everything that goes
    fn lines(&self) -> Vec<usize> {
        self.chosen.iter().copied().chain(self.removed()).collect()
    }

    fn plan(&self) -> Plan {
        let mut before = Vec::new();
        let mut install = Vec::new();
        for index in self.new_ones() {
            let without = self.size(before.iter().copied());
            before.push(index);
            let item = &self.list.software[index];
            install.push(Wanted {
                id: item.id.clone(),
                name: item.name.clone(),
                download: self.size(before.iter().copied()).download - without.download,
                libraries: (item.libraries.iter())
                    .map(|library| self.list.libraries[*library].name.clone())
                    .collect(),
            });
        }
        let app = |index: usize| {
            let item = &self.list.software[index];
            Installed {
                id: item.id.clone(),
                name: item.name.clone(),
                version: item.version.clone(),
            }
        };
        let room = self.here.room.saturating_add(self.own(self.removed()));
        Plan {
            clean: self.size(self.new_ones()).disk > room,
            install,
            remove: self.removed().map(app).collect(),
            primary: self
                .chosen
                .first()
                .map_or_else(Installed::default, |first| app(*first)),
        }
    }

    fn choose(&mut self) {
        let Some(&index) = self.found.get(self.current) else {
            return;
        };
        let item = &self.list.software[index];
        if let Some(place) = self.chosen.iter().position(|chosen| *chosen == index) {
            self.chosen.remove(place);
        } else if let (Check::Blocked(reason), false) = (&item.check, item.installed) {
            self.notice = format!("{} cannot be chosen: {reason}.", item.name);
        } else if self.fits(index) {
            self.chosen.push(index);
        } else {
            let name = &item.name;
            self.notice = format!("{name} does not fit. {}", self.space(index));
        }
    }

    /// Bytes on disk that some applications take without any library
    fn own(&self, items: impl Iterator<Item = usize>) -> u64 {
        items.map(|index| self.list.software[index].size.disk).sum()
    }

    /// Bytes on disk of the installed libraries that are left over if only these applications stay
    fn unused(&self, stay: impl Iterator<Item = usize>) -> u64 {
        let needed: BTreeSet<_> = stay
            .flat_map(|index| &self.list.software[index].libraries)
            .collect();
        let libraries = self.list.libraries.iter().enumerate();
        libraries
            .filter(|(index, library)| library.installed && !needed.contains(index))
            .map(|(_, library)| library.size.disk)
            .sum()
    }

    /// Bytes that are free after everything that goes is gone
    fn freed(&self) -> u64 {
        self.own(self.removed()) + self.unused(self.chosen.iter().copied())
    }

    /// Bytes for new software
    fn room(&self) -> u64 {
        self.here.room.saturating_add(self.freed())
    }

    /// Whether an application fits next to the others that are chosen.
    fn fits(&self, index: usize) -> bool {
        let new = self.new_ones().filter(|other| *other != index);
        self.list.software[index].installed || self.size(new.chain([index])).disk <= self.room()
    }

    fn space(&self, index: usize) -> String {
        let new = self.new_ones().filter(|other| *other != index);
        let used = self.size(new).disk;
        let (needs, free) = (self.adds(index).disk, self.room().saturating_sub(used));
        let place = if self.here.memory { " in memory" } else { "" };
        format!(
            "It needs {} and {} is free{place}.",
            bytes(needs),
            bytes(free)
        )
    }

    /// What some new applications need together. A shared library counts once, and not at all if
    /// it is installed.
    fn size(&self, items: impl Iterator<Item = usize>) -> Size {
        let mut libraries = BTreeSet::<usize>::new();
        let mut total = Size::default();
        let mut add = |size: Size| {
            total.download += size.download;
            total.disk += size.disk;
        };
        for index in items {
            let item = &self.list.software[index];
            add(item.size);
            libraries.extend(&item.libraries);
        }
        let libraries = libraries.iter().map(|index| &self.list.libraries[*index]);
        libraries
            .filter(|library| !library.installed)
            .for_each(|library| add(library.size));
        total
    }

    /// What one application adds to the others that are new.
    fn adds(&self, index: usize) -> Size {
        let others = || self.new_ones().filter(|other| *other != index);
        let (with, without) = (self.size(others().chain([index])), self.size(others()));
        Size {
            download: with.download - without.download,
            disk: with.disk - without.disk,
        }
    }

    fn detail(&self, index: usize) -> String {
        let item = &self.list.software[index];
        if item.installed {
            let others = || (self.chosen.iter().copied()).filter(|other| *other != index);
            let libraries = self.unused(others()) - self.unused(others().chain([index]));
            let size = bytes(item.size.disk + libraries);
            return format!("Installed. Removing it frees {size}. Its files stay.");
        }
        let mut detail = match &item.check {
            Check::Blocked(reason) => return format!("Not available yet: {reason}."),
            _ if !self.is_chosen(index) && !self.fits(index) => {
                return format!("Not enough space. {}", self.space(index));
            }
            Check::Tested(None) => "Tested on SoftwareOS.".into(),
            Check::Tested(Some(version)) => format!("Version {version} was tested on SoftwareOS."),
            Check::Expected => String::from("Should run, not tested yet."),
        };
        if !item.limits.is_empty() {
            detail += &format!(" No {}.", item.limits);
        }
        if !item.note.is_empty() {
            detail += &format!(" {}", item.note);
        }
        detail
    }

    /// The mark in front of a line
    fn mark(&self, index: usize) -> &'static str {
        let item = &self.list.software[index];
        match self.chosen.iter().position(|chosen| *chosen == index) {
            Some(0) => "[P]",
            Some(_) => "[x]",
            None if item.installed => "[ ]",
            None if matches!(item.check, Check::Blocked(_)) || !self.fits(index) => "",
            None => "[ ]",
        }
    }

    /// What the last column says: a download, or what happens to something installed
    fn state(&self, index: usize, download: u64) -> String {
        match (self.list.software[index].installed, self.is_chosen(index)) {
            (true, true) => "Installed".into(),
            (true, false) => "Remove".into(),
            (false, _) => bytes(download),
        }
    }

    /// What all changes need or free together
    fn total(&self) -> String {
        let size = self.size(self.new_ones());
        if size.disk > 0 {
            let (download, disk) = (bytes(size.download), bytes(size.disk));
            let place = if self.here.memory {
                "in memory"
            } else {
                "on disk"
            };
            return format!("Download {download}, {disk} {place}");
        }
        match self.removed().next() {
            None => String::new(),
            Some(_) => format!("Frees {}", bytes(self.freed())),
        }
    }

    /// What was chosen
    fn status(&self, width: usize) -> String {
        let mut names = (self.chosen.iter()).map(|index| &*self.list.software[*index].name);
        let Some(primary) = names.next() else {
            return match self.removed().next() {
                Some(_) => sides("All software will be removed.", &self.total(), width),
                None => "Nothing chosen yet. Enter continues with the highlighted application."
                    .to_owned(),
            };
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
            self.choices(size)
        }
    }

    fn choices(&mut self, size: (usize, usize)) -> Page {
        let mut page = Page::new(size, "Choose your software");
        let width = page.width();
        page.body().text(if self.here.installed.is_empty() {
            "Your first choice is the primary application. More are optional."
        } else {
            "Mark what you want to install. Remove the mark of what shall go."
        });
        if page.roomy() {
            page.body().space();
        }
        let mut place = match self.found.len() {
            0 => "None found".into(),
            count => format!("{} of {count}", self.current + 1),
        };
        if self.here.old {
            place = format!("List of {}, {place}", self.list.day);
        }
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
            Some(index) if self.is_chosen(index) => "Remove",
            _ => "Choose",
        };
        page.keys(&[(ARROWS, "Move"), ("Space", space)]);
        let escape = match &*self.search {
            "" => self.here.leave,
            _ => "Clear search",
        };
        page.steps(Some(("Esc", escape)), Some(("Enter", "Continue")), &[]);

        let below = 7; // Two frames, with two lines and one line
        self.height = page.free().saturating_sub(below).max(1);
        for place in window(self.current, self.found.len(), self.height) {
            let index = self.found[place];
            let item = &self.list.software[index];
            let mark = self.mark(index);
            let blocked = matches!(item.check, Check::Blocked(_)) && !item.installed;
            // The last column says at once what cannot be chosen. The details say why.
            let size = match mark.is_empty() {
                true if blocked => "Not yet".into(),
                true => "No space".into(),
                false => self.state(index, self.adds(index).download),
            };
            let (marker, style) = match terminal::mark(place == self.current) {
                (marker, Style::Plain) if mark.is_empty() => (marker, Style::Faint),
                other => other,
            };
            let mark = format!("{marker} {mark}");
            page.body().line(
                style,
                &columns(width, &mark, &item.name, &item.version, &size),
            );
        }
        // Several applications can have the same name. Only the ID says which one it is.
        let item = here.map(|index| &self.list.software[index]);
        page.section(&item.map_or("Details".into(), |item| format!("Details: {}", item.id)));
        let summary = item.map_or("", |item| &item.summary);
        page.body().line(Style::Plain, summary);
        let detail = here.map_or(String::new(), |index| self.detail(index));
        page.body().line(Style::Plain, &detail);
        page.section("Your choice");
        page.body().line(Style::Plain, &self.status(width));
        page
    }

    /// Everything that will happen, on one page before anything starts
    fn check(&self, size: (usize, usize)) -> Page {
        let mut page = Page::new(size, "Check your software");
        let width = page.width();
        let (plan, lines) = (self.plan(), self.lines());
        page.body()
            .text("Nothing changes before you confirm. [P] is your primary application.");
        page.body().space();
        page.body().line(Style::Faint, &heading(width));
        page.message(&self.notice);
        let mut keys = Vec::new();
        if lines.len() > 1 {
            keys.push((ARROWS, "Move"));
        }
        if (1..self.chosen.len()).contains(&self.line) {
            keys.push(("P", "Make primary"));
        }
        page.keys(&keys);
        let next = match (plan.install.len(), plan.remove.len()) {
            (0, 0) => "Done",
            (0, _) => "Remove",
            _ => "Install",
        };
        page.steps(Some(("Esc", "Back")), Some(("Enter", next)), &[]);
        let below = if self.here.memory { 4 } else { 3 }; // A frame with one or two lines
        for place in window(self.line, lines.len(), page.free().saturating_sub(below)) {
            let index = lines[place];
            let item = &self.list.software[index];
            // Each one adds to those above it, so that the column sums up to the total.
            let new = plan.install.iter().find(|wanted| wanted.id == item.id);
            let state = self.state(index, new.map_or(0, |wanted| wanted.download));
            let (marker, style) = terminal::mark(place == self.line);
            let mark = format!("{marker} {}", self.mark(index));
            let line = columns(width, &mark, &item.name, &item.version, &state);
            page.body().line(style, &line);
        }
        page.section("Total");
        let counts = [
            (plan.install.len(), "install"),
            (plan.remove.len(), "remove"),
        ];
        let counts = counts.iter().filter(|(count, _)| *count > 0);
        let counts: Vec<_> = counts.map(|(n, word)| format!("{n} to {word}")).collect();
        let counts = match counts.is_empty() {
            true => "Nothing to install or remove".into(),
            false => counts.join(", "),
        };
        page.body()
            .line(Style::Plain, &sides(&counts, &self.total(), width));
        if self.here.memory {
            page.body().line(Style::Plain, MEMORY);
        }
        page
    }
}

/// What a person has to know on a system that runs from a stick
pub const MEMORY: &str = "Software and files are only in memory. They are gone after a shutdown.";

fn columns(width: usize, mark: &str, name: &str, version: &str, size: &str) -> String {
    let name = cell(name, width.saturating_sub(6 + 2 + VERSION + 2 + SIZE));
    let version = cell(version, VERSION);
    format!("{mark:<6}{name}  {version}  {size:>SIZE$}")
}

fn heading(width: usize) -> String {
    columns(width, "", "Name", "Version", "Download")
}

pub fn bytes(count: u64) -> String {
    match count as f64 / 1e6 {
        tiny if tiny < 0.9995 => format!("{:.0} kB", tiny * 1e3),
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

    fn line(name: &str, megabytes: u64, libraries: &str, check: &str, limits: &str) -> String {
        let (id, download) = (name.replace(' ', ""), megabytes * 1_000_000);
        let disk = download * 3;
        format!(
            "application\torg.example.{id}\t{name}\t1.2\t{download}\t{disk}\t{libraries}\t\
             {check}\t{limits}\tSummary of {name}\t\n"
        )
    }

    /// Four applications that can be chosen, one that cannot, and two shared libraries
    fn text() -> String {
        let editor = line("photo editor", 100, "0,1", "tested", "");
        [
            "list\t26 December 2026\n",
            "library\torg.example.Platform/x86_64/1\t300000000\t600000000\n",
            "library\torg.example.Codecs/x86_64/1\t50000000\t100000000\n",
            &line("Viewer", 20, "0", "tested:1.1", ""),
            &editor.replace(
                "Summary of photo editor\t",
                "Change pictures\tIt cannot print.",
            ),
            &line("Old Photo Tool", 5, "", "blocked:needs X11", ""),
            &line("Album", 2, "", "expected", ""),
            &line("My Photo Book", 900, "1", "expected", "cameras, printing"),
        ]
        .concat()
    }

    fn here(names: &[&str]) -> Here {
        let app = |name: &&str| Installed {
            id: format!("org.example.{}", name.replace(' ', "")),
            name: (*name).into(),
            version: "1.0".into(),
        };
        Here {
            installed: names.iter().map(app).collect(),
            room: u64::MAX,
            leave: "Back",
            ..Here::default()
        }
    }

    fn with(here: Here) -> Chooser {
        Chooser::new(List::read(&text()).unwrap(), here, &[])
    }

    fn chooser() -> Chooser {
        with(here(&[]))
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
        let found = chooser.found.iter();
        found
            .map(|index| &*chooser.list.software[*index].name)
            .collect()
    }

    fn screen(chooser: &mut Chooser) -> String {
        chooser.page(CONSOLE).plain()
    }

    /// Continue twice, and name what will be installed and removed
    fn plan(chooser: &mut Chooser) -> (Vec<String>, Vec<String>, String) {
        press(chooser, &[Key::Enter]);
        let Some(Answer::Continue(plan)) = chooser.press(Key::Enter) else {
            panic!("no plan");
        };
        (
            plan.install.into_iter().map(|app| app.name).collect(),
            plan.remove.into_iter().map(|app| app.name).collect(),
            plan.primary.name,
        )
    }

    fn named(
        install: &[&str],
        remove: &[&str],
        primary: &str,
    ) -> (Vec<String>, Vec<String>, String) {
        let owned = |names: &[&str]| names.iter().map(|name| (*name).into()).collect();
        (owned(install), owned(remove), primary.into())
    }

    #[test]
    fn a_list_with_a_broken_line_is_refused() {
        assert_eq!(List::read(&text()).unwrap().day, "26 December 2026");
        let good = line("Album", 2, "", "expected", "");
        for bad in [
            String::new(),
            "list\t26 December 2026\n".into(),
            good.replace("org.example.Album", "../Album"),
            good.replace("expected", "maybe"),
            good.replace("2000000", "-2"),
            good.replace("\t1.2", ""),
            line("Album", 2, "0", "expected", ""),
            good + "odd\n",
        ] {
            assert_eq!(List::read(&bad), None, "{bad}");
        }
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
            "Your first choice is the primary application.",
            "Name",
            "Version",
            "Download",
            "  1 of 4",
            "Type to search: _",
            "\u{2191} \u{2193} Move   Space Choose",
            "Esc Back   ",
            "   Enter Continue",
        ] {
            assert!(text.contains(part), "{part}");
        }
        assert!(text.contains("Nothing chosen yet.") && !text.contains("Old Photo Tool"));
        let page = chooser.page(CONSOLE);
        let row = current(&page);
        assert!(row.starts_with("> [ ] Album "), "{row}");
        assert!(row.ends_with("  1.2                  2.0 MB"), "{row}");
    }

    #[test]
    fn a_first_start_can_go_on_without_software() {
        let mut chooser = with(Here {
            leave: "Continue without software",
            old: true,
            ..here(&[])
        });
        let text = screen(&mut chooser);
        assert!(text.contains("Esc Continue without software   Enter Continue"));
        assert!(text.contains("List of 26 December 2026, 1 of 4"));
        chooser.say("Flathub does not answer.".into());
        assert!(screen(&mut chooser).contains("Flathub does not answer."));
        press(&mut chooser, &[Key::Down]);
        assert!(!screen(&mut chooser).contains("Flathub does not answer."));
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
        for key in [SPACE, Key::Enter] {
            press(&mut chooser, &[key]);
            assert!(screen(&mut chooser).contains("Old Photo Tool cannot be chosen: needs X11."));
            assert!(chooser.chosen.is_empty() && !chooser.checking);
        }
        // The space bar chooses, so a name is found without its spaces.
        press(&mut chooser, &[Key::Escape]);
        type_text(&mut chooser, "photoe");
        assert_eq!(names(&chooser), ["photo editor"]);

        press(&mut chooser, &[Key::Escape]);
        type_text(&mut chooser, "photo e");
        assert_eq!(names(&chooser), ["photo editor"]);
        assert!(chooser.chosen.is_empty());
        press(&mut chooser, &[Key::Backspace]);
        assert_eq!(chooser.search, "photo");
        // The next name starts a new search, and the choice stays.
        type_text(&mut chooser, "ed v");
        assert_eq!(names(&chooser), ["Viewer"]);
        assert_eq!(chooser.choice(), ["org.example.photoeditor"]);
        press(&mut chooser, &[SPACE, Key::Escape]);
        chooser.chosen.clear();
        // A choice that was taken back stays away.
        type_text(&mut chooser, "photo  e");
        assert!(chooser.search == "photo e" && chooser.chosen.is_empty());
        press(&mut chooser, &[Key::Escape]);

        type_text(&mut chooser, "pictures");
        assert_eq!(names(&chooser), ["photo editor"]);
        press(&mut chooser, &[Key::Escape]);
        // The next search does not take the choice back because a summary has both words.
        type_text(&mut chooser, "change p");
        assert_eq!(chooser.choice(), ["org.example.photoeditor"]);
        assert_eq!(chooser.search, "p");
        chooser.chosen.clear();
        press(&mut chooser, &[Key::Escape]);
        // Every ID here starts with org.example, which no name or summary contains.
        type_text(&mut chooser, "example.my");
        assert_eq!(names(&chooser), ["My Photo Book"]);
        press(&mut chooser, &[Key::Escape]);
        type_text(&mut chooser, "picturesx");
        let text = screen(&mut chooser);
        assert!(text.contains("None found") && text.contains("Esc Clear search"));
        press(
            &mut chooser,
            &[
                Key::Enter,
                SPACE,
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
    fn what_cannot_be_chosen_always_has_a_reason() {
        assert_eq!(List::read(&line("Tool", 5, "", "blocked:", "")), None);
        let mut chooser = chooser();
        type_text(&mut chooser, "old");
        assert!(current(&chooser.page(CONSOLE)).ends_with("Not yet"));
        let little = Here {
            room: 1,
            ..here(&[])
        };
        let mut chooser = with(little);
        assert!(current(&chooser.page(CONSOLE)).ends_with("No space"));
        assert!(screen(&mut chooser).contains("Not enough space. It needs 6.0 MB and 0 kB"));
    }

    #[test]
    fn the_details_say_what_is_known() {
        let mut chooser = chooser();
        for (place, text) in [
            (0, "Should run, not tested yet. "),
            (1, "Should run, not tested yet. No cameras, printing."),
            (2, "Tested on SoftwareOS. It cannot print."),
            (3, "Version 1.1 was tested on SoftwareOS."),
        ] {
            chooser.current = place;
            let page = screen(&mut chooser) + " ";
            assert!(page.contains(text.trim_end()), "{text}");
        }
        assert!(screen(&mut chooser).contains("Details: org.example.Viewer"));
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
        assert_eq!(
            plan(&mut chooser),
            named(&["Viewer", "Album"], &[], "Viewer")
        );
        // Removing it hands the role to the next choice.
        press(&mut chooser, &[Key::Escape, Key::End, SPACE]);
        assert!(screen(&mut chooser).contains("Primary: Album  "));
        assert_eq!(plan(&mut chooser), named(&["Album"], &[], "Album"));
        press(&mut chooser, &[Key::Escape, Key::Home, SPACE]);
        assert!(screen(&mut chooser).contains("Nothing chosen yet."));
    }

    #[test]
    fn the_second_page_can_change_the_primary_application() {
        let mut chooser = chooser();
        press(&mut chooser, &[SPACE, Key::End, SPACE, Key::Enter]);
        let text = screen(&mut chooser);
        assert!(text.contains("> [P] Album") && !text.contains("Make primary"));
        press(&mut chooser, &[Key::Down]);
        assert!(screen(&mut chooser).contains("P Make primary"));
        press(&mut chooser, &[Key::Char('p')]);
        let text = screen(&mut chooser);
        assert!(text.contains("> [P] Viewer") && text.contains("\n[x] Album"));
        let Some(Answer::Continue(plan)) = chooser.press(Key::Enter) else {
            panic!("no plan");
        };
        assert_eq!(plan.primary.id, "org.example.Viewer");
        // The primary application is the first one, and only that one brings the library.
        let sizes: Vec<_> = plan.install.iter().map(|app| app.download).collect();
        assert_eq!(sizes, [320_000_000, 2_000_000]);
        assert_eq!(plan.install[0].libraries, ["org.example.Platform/x86_64/1"]);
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
            "\n1 to install  ",
        ] {
            assert!(text.contains(part), "{part}\n{text}");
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
        press(&mut chooser, &[Key::End]);
        assert_eq!(plan(&mut chooser), named(&["Viewer"], &[], "Viewer"));
        // What was chosen with the space bar stays.
        press(&mut chooser, &[Key::Escape, SPACE, Key::Enter, Key::Escape]);
        assert!(screen(&mut chooser).contains("Primary: Viewer"));
    }

    #[test]
    fn installed_software_stays_until_its_mark_goes() {
        let mut chooser = with(here(&["Viewer", "Gone"]));
        // Flathub has no "Gone" any more, but it is still here.
        assert_eq!(names(&chooser).len(), 5);
        let text = screen(&mut chooser);
        assert!(text.contains("Mark what you want to install."));
        assert!(text.contains("[x] Gone") && text.contains("[P] Viewer"));
        press(&mut chooser, &[Key::End]);
        let text = screen(&mut chooser);
        assert!(text.contains("1.0               Installed"), "{text}");
        assert!(text.contains("Installed. Removing it frees 60 MB. Its files stay."));
        // Nothing changes, so Enter on something new takes it.
        press(&mut chooser, &[Key::Enter]);
        let text = screen(&mut chooser);
        assert!(text.contains("Nothing to install or remove") && text.contains("Enter Done"));
        press(&mut chooser, &[Key::Escape, Key::Home]);
        assert_eq!(plan(&mut chooser), named(&["Album"], &[], "Viewer"));
        // Removing the primary one hands its role to the next one.
        press(&mut chooser, &[Key::Escape, Key::End, SPACE]);
        let text = screen(&mut chooser);
        assert!(text.contains("> [ ] Viewer") && text.contains("Remove"));
        assert!(
            text.contains("Primary: Gone") && text.contains("Frees 60 MB"),
            "{text}"
        );
        press(&mut chooser, &[Key::Enter]);
        let text = screen(&mut chooser);
        assert!(
            text.contains("1 to remove") && text.contains("Enter Remove"),
            "{text}"
        );
        press(&mut chooser, &[Key::Escape]);
        assert_eq!(plan(&mut chooser), named(&[], &["Viewer"], "Gone"));
        press(&mut chooser, &[Key::Escape, Key::Home, Key::Down, SPACE]);
        let (install, remove, primary) = plan(&mut chooser);
        assert!(install.is_empty() && primary.is_empty());
        assert_eq!(remove, ["Gone", "Viewer"]);
    }

    #[test]
    fn an_earlier_choice_is_still_marked() {
        let list = || List::read(&text()).unwrap();
        let mut one = Chooser::new(list(), here(&["Viewer"]), &[]);
        press(&mut one, &[Key::Home, SPACE, Key::End, SPACE]);
        let choice = one.choice();
        assert_eq!(choice, ["org.example.Album"]);
        let mut again = Chooser::new(list(), here(&["Viewer"]), &choice);
        assert_eq!(plan(&mut again), named(&["Album"], &["Viewer"], "Album"));
    }

    #[test]
    fn shared_libraries_are_counted_once() {
        let mut one = chooser();
        let size = |chooser: &Chooser, name: &str| {
            let mut items = chooser.list.software.iter();
            let index = items.position(|item| item.name == name).unwrap();
            chooser.adds(index).download / 1_000_000
        };
        assert_eq!(size(&one, "photo editor"), 450);
        assert_eq!(size(&one, "Viewer"), 320);
        press(&mut one, &[Key::End, SPACE]);
        assert_eq!(size(&one, "photo editor"), 150);
        assert_eq!(
            size(&one, "Viewer"),
            320,
            "its own size does not depend on itself"
        );
        press(&mut one, &[Key::Up, SPACE]);
        assert_eq!(size(&one, "Viewer"), 20);
        let text = screen(&mut one);
        assert!(text.contains("Download 470 MB, 1.1 GB on disk\n"), "{text}");
        // On the second page the column sums up to the total.
        press(&mut one, &[Key::Enter]);
        let text = screen(&mut one);
        let rows = text.lines().filter(|line| line.starts_with(['[', '>']));
        let rows: Vec<_> = rows
            .map(|row| row.split_whitespace().collect::<Vec<_>>())
            .collect();
        assert_eq!(rows[0], [">", "[P]", "Viewer", "1.2", "320", "MB"]);
        assert_eq!(rows[1], ["[x]", "photo", "editor", "1.2", "150", "MB"]);
        assert!(text.contains("2 to install ") && text.contains("Download 470 MB, 1.1 GB"));
        // A library that is installed costs nothing.
        let list = List::read(&super::tests::text()).unwrap();
        let list = list.with_installed(|name| name == "org.example.Platform/x86_64/1");
        let one = Chooser::new(list, here(&[]), &[]);
        assert_eq!(size(&one, "photo editor"), 150);
        assert_eq!(size(&one, "Viewer"), 20);
    }

    #[test]
    fn what_does_not_fit_cannot_be_chosen() {
        let room = |room, names: &[&str]| {
            with(Here {
                room,
                memory: true,
                ..here(names)
            })
        };
        let mut one = room(700_000_000, &[]);
        // Viewer needs 60 MB and its library 600 MB. My Photo Book needs 2.7 GB alone.
        press(&mut one, &[Key::Down]);
        let text = screen(&mut one);
        assert!(text.contains("\n>     My Photo Book") || text.contains(">     My Photo Book"));
        assert!(text.contains("Not enough space. It needs 2.8 GB and 700 MB is free in memory."));
        press(&mut one, &[SPACE]);
        assert!(one.chosen.is_empty());
        assert!(screen(&mut one).contains("My Photo Book does not fit."));
        press(&mut one, &[Key::End, SPACE, Key::Home]);
        let text = screen(&mut one);
        assert!(text.contains("Download 320 MB, 660 MB in memory"));
        press(&mut one, &[SPACE, Key::Enter]);
        assert!(screen(&mut one).contains(MEMORY));
        press(&mut one, &[Key::Escape]);
        // photo editor needs 300 MB and another library now, which is too much.
        press(&mut one, &[Key::Down, Key::Down, SPACE]);
        assert!(screen(&mut one).contains("photo editor does not fit. It needs 400 MB and 34 MB"));
        // Removing something makes room.
        let mut one = room(0, &["Viewer"]);
        press(&mut one, &[Key::Home, SPACE]);
        assert!(screen(&mut one).contains("Album does not fit."));
        press(&mut one, &[Key::End, SPACE, Key::Home, SPACE]);
        assert_eq!(plan(&mut one), named(&["Album"], &["Viewer"], "Album"));
    }

    #[test]
    fn libraries_that_nothing_needs_make_room() {
        let start = |room, names: &[&str], marked: &[String]| {
            let list = List::read(&text()).unwrap().with_installed(|_| true);
            let here = Here {
                room,
                ..here(names)
            };
            Chooser::new(list, here, marked)
        };
        // Viewer takes 60 MB and photo editor 300 MB. Both need the platform with 600 MB, and
        // only photo editor needs the codecs with 100 MB.
        let mut one = start(0, &["photo editor", "Viewer"], &[]);
        press(&mut one, &[Key::End]);
        assert!(screen(&mut one).contains("Removing it frees 60 MB."));
        press(&mut one, &[Key::Up]);
        assert!(screen(&mut one).contains("Removing it frees 400 MB."));
        press(&mut one, &[SPACE]);
        assert!(screen(&mut one).contains("Frees 400 MB"));
        press(&mut one, &[Key::End, SPACE]);
        let text = screen(&mut one);
        assert!(text.contains("All software will be removed.") && text.contains("Frees 1.1 GB"));
        // Album with 6 MB fits as soon as the applications are gone. My Photo Book with 2.7 GB
        // needs the space of the libraries, too.
        for (room, name, clean) in [(0, "album", false), (2_000_000_000, "myphoto", true)] {
            let mut one = start(room, &["photo editor", "Viewer"], &[]);
            press(&mut one, &[Key::End, SPACE, Key::Up, SPACE]);
            type_text(&mut one, name);
            press(&mut one, &[SPACE, Key::Enter]);
            let Some(Answer::Continue(plan)) = one.press(Key::Enter) else {
                panic!("no plan");
            };
            assert_eq!((plan.install.len(), plan.clean), (1, clean), "{name}");
        }
        // The libraries of a canceled application do not count as removed software.
        let mut one = start(0, &["Viewer"], &[]);
        assert!(!screen(&mut one).contains("Frees"));
        assert_eq!(one.room(), 100_000_000);
    }

    #[test]
    fn a_long_list_moves_by_page_on_every_console() {
        let all = (0..500).map(|n| line(&format!("App {n:03}"), n + 1, "", "expected", ""));
        let list = List::read(&all.collect::<String>()).unwrap();
        let mut chooser = Chooser::new(list, here(&[]), &[]);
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
        let mut empty = Chooser::new(List::default(), here(&[]), &[]);
        assert!(screen(&mut empty).contains("None found"));
    }

    #[test]
    fn sizes_are_short() {
        let sizes = [
            0,
            400_000,
            999_600,
            9_960_000,
            808_600_000,
            999_700_000,
            2_249_000_000,
        ];
        let text = [
            "0 kB", "400 kB", "1.0 MB", "10 MB", "809 MB", "1.0 GB", "2.2 GB",
        ];
        assert_eq!(sizes.map(bytes), text);
    }
}

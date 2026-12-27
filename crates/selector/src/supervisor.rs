// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

use super::flathub::Installed;
use super::terminal::Key;
use softwareos_catalog::Entry;
use std::io;

/// An application on the start screen
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Choice {
    pub id: String,
    pub name: String,
    pub version: String,
    pub missing: Vec<&'static str>,
}

/// The version its makers gave an application. The package system stores "17:5.3.1-2" for
/// release 5.3.1, with a counter of its own on both sides.
pub fn release(version: &str) -> &str {
    let version = version.split_once(':').map_or(version, |(_, rest)| rest);
    version.rsplit_once('-').map_or(version, |(rest, _)| rest)
}

/// Software of the image
impl From<Entry> for Choice {
    fn from(entry: Entry) -> Self {
        let app = entry.application();
        Self {
            id: app.id.into(),
            name: app.name.into(),
            version: entry.version().map_or("", release).into(),
            missing: entry.missing_packages().to_vec(),
        }
    }
}

/// Software from Flathub
impl From<Installed> for Choice {
    fn from(app: Installed) -> Self {
        Self {
            id: app.id,
            name: app.name,
            version: app.version,
            missing: Vec::new(),
        }
    }
}

pub enum State {
    Error(String),
    Ready {
        entries: Vec<Choice>,
        /// Position of the highlighted entry
        current: usize,
    },
}

pub struct Supervisor(State, Option<Choice>);

impl Supervisor {
    pub fn new(load: impl FnOnce() -> io::Result<Vec<Choice>>) -> Self {
        let state = match load() {
            Ok(entries) => State::Ready {
                entries,
                current: 0,
            },
            Err(e) => State::Error(
                e.to_string()
                    .chars()
                    .map(|c| if c.is_ascii_graphic() { c } else { ' ' })
                    .take(140)
                    .collect(),
            ),
        };
        Self(state, None)
    }

    /// The application confirmed by the last key, for the caller to start once.
    pub fn take_launch(&mut self) -> Option<Choice> {
        self.1.take()
    }

    pub fn state(&self) -> &State {
        &self.0
    }

    pub fn is_ready(&self) -> bool {
        matches!(self.0, State::Ready { .. })
    }

    /// Whether everything is fine, but there is no application
    pub fn is_empty(&self) -> bool {
        matches!(&self.0, State::Ready { entries, .. } if entries.is_empty())
    }

    pub fn current(&self) -> Option<&Choice> {
        match &self.0 {
            State::Ready { entries, current } => entries.get(*current),
            State::Error(_) => None,
        }
    }

    /// Load the catalog again and stay on the same application, wherever it is listed now.
    /// Returns whether it is still there.
    pub fn reload(&mut self, load: impl FnOnce() -> io::Result<Vec<Choice>>) -> bool {
        let id = self.current().map(|entry| entry.id.clone());
        *self = Self::new(load);
        if let State::Ready { entries, current } = &mut self.0
            && let Some(position) = entries
                .iter()
                .position(|entry| Some(&entry.id) == id.as_ref())
        {
            *current = position;
            return true;
        }
        false
    }

    /// Act on a key and return the message for it, which is empty for a plain move.
    pub fn press(&mut self, key: Key, load: impl FnOnce() -> io::Result<Vec<Choice>>) -> String {
        let failed = matches!(self.0, State::Error(_));
        if matches!(key, Key::Char('r' | 'R')) || failed && key == Key::Enter {
            self.reload(load);
            return "Reload requested".into();
        }
        let State::Ready { entries, current } = &mut self.0 else {
            return "Press Enter to try again".into();
        };
        if entries.is_empty() {
            return "Press Enter to choose software".into();
        }
        let last = entries.len().saturating_sub(1);
        match key {
            Key::Up => *current = current.saturating_sub(1),
            Key::Down => *current = (*current + 1).min(last),
            Key::Home | Key::PageUp => *current = 0,
            Key::End | Key::PageDown => *current = last,
            Key::Escape => {
                *current = 0;
                return "Selection cancelled".into();
            }
            Key::Enter => return self.confirm(load),
            _ => return "Use the arrow keys, then press Enter".into(),
        }
        String::new()
    }

    /// Check the highlighted ID again, never a position in a changed catalog.
    fn confirm(&mut self, load: impl FnOnce() -> io::Result<Vec<Choice>>) -> String {
        let listed = self.reload(load);
        match self.current() {
            None => "Selection cleared".into(),
            Some(_) if !listed => "Selection no longer listed".into(),
            Some(entry) if !entry.missing.is_empty() => {
                format!("{} unavailable - missing packages", entry.name)
            }
            Some(entry) => {
                let app = entry.clone();
                let message = format!("Starting {}", app.name);
                self.1 = Some(app);
                message
            }
        }
    }
}

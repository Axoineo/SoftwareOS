// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

use super::terminal::Key;
use softwareos_catalog::{Application, Entry};
use std::io;

pub struct Choice {
    pub app: &'static Application,
    pub version: Option<String>,
    pub missing: Vec<&'static str>,
}

impl From<Entry> for Choice {
    fn from(entry: Entry) -> Self {
        Self {
            app: entry.application(),
            version: entry.version().map(str::to_owned),
            missing: entry.missing_packages().to_vec(),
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

pub struct Supervisor(State, Option<&'static Application>);

impl Supervisor {
    pub fn new(load: impl FnOnce() -> io::Result<Vec<Choice>>) -> Self {
        let state = match load() {
            Ok(entries) if !entries.is_empty() => State::Ready {
                entries,
                current: 0,
            },
            Ok(_) => State::Error("Catalog is empty".into()),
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
    pub fn take_launch(&mut self) -> Option<&'static Application> {
        self.1.take()
    }

    pub fn state(&self) -> &State {
        &self.0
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
        let id = self.current().map(|entry| entry.app.id);
        *self = Self::new(load);
        if let State::Ready { entries, current } = &mut self.0
            && let Some(position) = entries.iter().position(|entry| Some(entry.app.id) == id)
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
        match key {
            Key::Up => *current = current.saturating_sub(1),
            Key::Down => *current = (*current + 1).min(entries.len() - 1),
            Key::Home | Key::PageUp => *current = 0,
            Key::End | Key::PageDown => *current = entries.len() - 1,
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
                format!("{} unavailable - missing packages", entry.app.name)
            }
            Some(entry) => {
                let app = entry.app;
                self.1 = Some(app);
                format!("Starting {}", app.name)
            }
        }
    }
}

// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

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
        selected: Option<&'static str>,
    },
}

pub struct Supervisor(State, Option<&'static Application>);

impl Supervisor {
    pub fn new(load: impl FnOnce() -> io::Result<Vec<Choice>>) -> Self {
        match load() {
            Ok(entries) if !entries.is_empty() => Self(
                State::Ready {
                    entries,
                    selected: None,
                },
                None,
            ),
            Ok(_) => Self(State::Error("Catalog is empty".into()), None),
            Err(e) => Self(
                State::Error(
                    e.to_string()
                        .chars()
                        .map(|c| if c.is_ascii_graphic() { c } else { ' ' })
                        .take(140)
                        .collect(),
                ),
                None,
            ),
        }
    }

    /// The application confirmed by the last command, for the caller to start once.
    pub fn take_launch(&mut self) -> Option<&'static Application> {
        self.1.take()
    }

    pub fn state(&self) -> &State {
        &self.0
    }

    pub fn command(
        &mut self,
        input: &str,
        load: impl FnOnce() -> io::Result<Vec<Choice>>,
    ) -> String {
        if input.eq_ignore_ascii_case("r") {
            *self = Self::new(load);
            return "Reload requested".into();
        }
        let State::Ready { entries, selected } = &mut self.0 else {
            return "Press R then Enter to retry".into();
        };
        if input.eq_ignore_ascii_case("c") || input == "\x1b" {
            *selected = None;
            return "Selection cancelled".into();
        }
        if input.is_empty() {
            let Some(id) = *selected else {
                return "Select a number first".into();
            };
            // Revalidate the original ID, never a position in a changed catalog.
            *self = Self::new(load);
            let State::Ready { entries, .. } = &self.0 else {
                return "Selection cleared".into();
            };
            return match entries.iter().find(|entry| entry.app.id == id) {
                None => "Selection no longer listed".into(),
                Some(entry) if !entry.missing.is_empty() => {
                    format!("{} unavailable - missing packages", entry.app.name)
                }
                Some(entry) => {
                    let app = entry.app;
                    self.1 = Some(app);
                    format!("Starting {}", app.name)
                }
            };
        }
        let entry = input
            .parse::<usize>()
            .ok()
            .and_then(|n| n.checked_sub(1))
            .and_then(|i| entries.get(i));
        *selected = entry.map(|entry| entry.app.id);
        if selected.is_some() {
            String::new()
        } else {
            "Unknown choice - enter a listed number".into()
        }
    }
}

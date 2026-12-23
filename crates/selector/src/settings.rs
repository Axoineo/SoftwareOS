// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

use super::{Choice, State};
use std::{collections::HashSet, env, path::Path, process::Command};

const STORE: &str = "/usr/lib/softwareos/state/preferences.py";

#[derive(Default)]
pub struct Settings {
    pub enabled: bool,
    pub alphabetical: bool,
    pub pins: HashSet<String>,
}

impl Settings {
    pub fn current() -> (Self, String) {
        if !Path::new(STORE).is_file() {
            return (Self::default(), String::new());
        }
        let settings = Self {
            enabled: true,
            alphabetical: env::var("SOFTWAREOS_ORDER").as_deref() == Ok("name"),
            pins: env::var("SOFTWAREOS_PINS")
                .unwrap_or_default()
                .split_ascii_whitespace()
                .map(String::from)
                .collect(),
        };
        let notice = env::var("SOFTWAREOS_NOTICE").unwrap_or_default();
        (
            settings,
            notice
                .chars()
                .filter(|c| !c.is_control())
                .take(220)
                .collect(),
        )
    }

    pub fn arrange(&self, items: &mut [Choice]) {
        if self.alphabetical {
            items.sort_by_cached_key(|entry| entry.app.name.to_lowercase());
        }
        items.sort_by_key(|entry| !self.pins.contains(entry.app.id));
    }

    pub fn change(&mut self, input: &str, state: &State) -> Option<String> {
        if !self.enabled {
            return None;
        }
        let mut cmd = Command::new("/usr/bin/python3");
        cmd.args(["-IB", STORE, "set"]);
        if input.eq_ignore_ascii_case("o") {
            self.alphabetical = !self.alphabetical;
            cmd.args([
                "selector.order",
                if self.alphabetical {
                    "\"name\""
                } else {
                    "\"catalog\""
                },
            ]);
        } else if input.eq_ignore_ascii_case("p") {
            let State::Ready {
                selected: Some(id), ..
            } = state
            else {
                return Some("Select a number to pin or unpin".into());
            };
            let value = if self.pins.remove(*id) {
                "false"
            } else {
                self.pins.insert((*id).to_owned());
                "true"
            };
            cmd.args(["--app", id, "pinned", value]);
        } else {
            return None;
        }
        Some(
            match cmd.output().ok().and_then(|out| out.status.code()) {
                Some(0) => "Preferences saved",
                Some(3) => "Read-only home. Change applies to this session only",
                Some(4) => "Storage full. Free space to save changes",
                _ => "Could not save. Change applies to this session only",
            }
            .into(),
        )
    }
}

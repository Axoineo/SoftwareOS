// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! The order of the start screen and its pinned software. A disk keeps them in the person's own
//! folder. A stick has none, because it would forget them.

use super::Choice;
use std::{collections::HashSet, fs, process::Command};

const STORE: &str = "/usr/lib/softwareos/preferences.py";

#[derive(Default)]
pub struct Settings {
    pub enabled: bool,
    pub alphabetical: bool,
    pub pins: HashSet<String>,
}

fn store(arguments: &[&str]) -> Command {
    let mut command = Command::new("/usr/bin/python3");
    command.args(["-IB", STORE]).args(arguments);
    command
}

impl Settings {
    /// The saved preferences, and what is wrong with them
    pub fn current() -> (Self, String) {
        let options = fs::read_to_string("/proc/cmdline").unwrap_or_default();
        if !options.contains("softwareos.system=") {
            return (Self::default(), String::new());
        }
        let result = store(&["start-screen"]).output();
        let text = result.map(|result| String::from_utf8_lossy(&result.stdout).into_owned());
        Self::read(&text.unwrap_or_default())
    }

    fn read(text: &str) -> (Self, String) {
        let mut settings = Self {
            enabled: true,
            ..Self::default()
        };
        let mut notices = Vec::new();
        for (word, value) in text.lines().filter_map(|line| line.split_once(' ')) {
            match word {
                "order" => settings.alphabetical = value == "name",
                "pin" => drop(settings.pins.insert(value.into())),
                "notice" => notices.push(value),
                _ => {}
            }
        }
        (settings, notices.join(" "))
    }

    pub fn arrange(&self, items: &mut [Choice]) {
        if self.alphabetical {
            items.sort_by_cached_key(|entry| entry.name.to_lowercase());
        }
        items.sort_by_key(|entry| !self.pins.contains(&entry.id));
    }

    /// Save the preference that belongs to a letter. Without software there is none.
    pub fn change(&mut self, letter: char, current: Option<&Choice>) -> Option<String> {
        let current = current.filter(|_| self.enabled)?;
        let mut command = store(&["set"]);
        if letter == 'o' {
            self.alphabetical = !self.alphabetical;
            command.args([
                "selector.order",
                if self.alphabetical {
                    "\"name\""
                } else {
                    "\"catalog\""
                },
            ]);
        } else if letter == 'p' {
            let id = &current.id;
            let value = if self.pins.remove(id) {
                "false"
            } else {
                self.pins.insert(id.clone());
                "true"
            };
            command.args(["--app", id, "pinned", value]);
        } else {
            return None;
        }
        Some(
            match command.output().ok().and_then(|out| out.status.code()) {
                Some(0) => "Preferences saved",
                Some(3) => "Read-only home. Change applies to this session only",
                Some(4) => "Storage full. Free space to save changes",
                _ => "Could not save. Change applies to this session only",
            }
            .into(),
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reads_what_the_store_prints() {
        let text =
            "order name\npin blender\npin org.gimp.GIMP\nnotice Damaged. \nnotice Full.\nodd\n";
        let (settings, notice) = Settings::read(text);
        assert!(settings.enabled && settings.alphabetical);
        assert_eq!(settings.pins.len(), 2);
        assert!(settings.pins.contains("org.gimp.GIMP"));
        assert_eq!(notice, "Damaged.  Full.");
        let (settings, notice) = Settings::read("");
        assert!(settings.enabled && !settings.alphabetical && settings.pins.is_empty());
        assert_eq!(notice, "");
    }
}

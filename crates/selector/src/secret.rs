// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! A password while a person types it, and the box for it in the middle of a page.

use super::terminal::{Key, Page, Style};
use std::ops::RangeInclusive;

#[derive(Default)]
pub struct Secret {
    text: String,
    shown: bool,
}

impl Secret {
    /// Go on with a password that was typed before.
    pub fn new(text: String) -> Self {
        let shown = false;
        Self { text, shown }
    }

    pub fn press(&mut self, key: Key, length: &RangeInclusive<usize>) {
        match key {
            Key::Tab => self.shown = !self.shown,
            Key::Backspace => {
                self.text.pop();
            }
            Key::Char(letter) if self.text.len() < *length.end() => self.text.push(letter),
            _ => {}
        }
    }

    /// The password, once it is long enough
    pub fn ready(&self, length: &RangeInclusive<usize>) -> Option<&str> {
        length.contains(&self.text.len()).then_some(&*self.text)
    }

    /// Put the question and the box into a page that has its message and its steps.
    pub fn draw(&self, page: &mut Page, question: &str, length: &RangeInclusive<usize>) {
        let show = if self.shown { "Hide" } else { "Show" };
        page.keys(&[("Tab", show), ("Backspace", "Delete")]);
        let text = match self.shown {
            true => self.text.clone(),
            false => "*".repeat(self.text.len()),
        };
        let rows = 7; // Of the question, a third of the way down
        for _ in 0..page.free().saturating_sub(rows) / 3 {
            page.body().space();
        }
        let (least, most) = length.clone().into_inner();
        let body = page.body();
        body.centered(Style::Title, question);
        body.space();
        body.field("Password", &text, most);
        body.space();
        body.centered(Style::Faint, &format!("{least} to {most} characters"));
    }
}

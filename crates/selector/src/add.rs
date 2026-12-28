// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! The way from the network to installed software. A first start begins with it, and the start
//! screen opens it again to add or to remove software.

use super::flathub::Store;
use super::install::{self, End, Start};
use super::logo;
use super::network::{self, Visit};
use super::software::{Answer, Chooser, Here, List, Plan};
use super::terminal::{self, Key, Keys, Page, Style};
use std::io::{self, BufRead, BufReader, Read, Write};
use std::process::{Child, Command};
use std::sync::mpsc::{Receiver, channel};
use std::time::{Duration, Instant};
use std::{mem, thread};

/// After this long without progress the page says that it waits.
const QUIET: Duration = Duration::from_secs(5);

/// How the list of software arrived
enum Load {
    Done,
    Failed(String),
    Canceled,
}

/// The program that loads the list
struct Loader {
    child: Child,
    shares: Receiver<u64>,
}

impl Loader {
    fn start(mut command: Command) -> io::Result<Self> {
        let mut child = command.spawn()?;
        let (sender, shares) = channel();
        if let Some(output) = child.stdout.take() {
            thread::spawn(move || {
                for line in BufReader::new(output).lines().map_while(Result::ok) {
                    if line
                        .trim()
                        .parse()
                        .is_ok_and(|share| sender.send(share).is_err())
                    {
                        break;
                    }
                }
            });
        }
        Ok(Self { child, shares })
    }

    /// The sentence that explains why it failed
    fn reason(&mut self) -> String {
        let mut text = String::new();
        if let Some(errors) = &mut self.child.stderr {
            let _ = errors.take(1 << 14).read_to_string(&mut text);
        }
        let last = text.lines().rfind(|line| !line.trim().is_empty());
        last.unwrap_or("The list of software cannot be loaded.")
            .into()
    }
}

impl Drop for Loader {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

struct Way<'a, R, W> {
    keys: &'a mut Keys<R>,
    out: &'a mut W,
    store: &'a Store,
    /// What Esc does on the way to the list
    leave: &'static str,
}

impl<R: BufRead, W: Write> Way<'_, R, W> {
    /// Whether the internet works. A person who has no connection yet can make one.
    fn connect(&mut self, leave: &'static str) -> io::Result<bool> {
        if !network::available() {
            return Ok(true);
        }
        Ok(network::show(self.keys, self.out, Visit::Need(leave))?.0)
    }

    fn page(title: &str) -> Page {
        Page::new(terminal::size(), title)
    }

    fn load(&mut self) -> io::Result<Load> {
        let mut loader = Loader::start(self.store.loader())?;
        let mut share = 0;
        let (mut moved, mut quiet) = (Instant::now(), false);
        self.keys.hurry(1)?;
        let mut changed = true;
        let load = loop {
            // The program is asked first, so that its last lines are not lost.
            let status = loader.child.try_wait()?;
            while let Ok(new) = loader.shares.try_recv() {
                (share, changed, moved) = (new, true, Instant::now());
            }
            let waits = moved.elapsed() > QUIET;
            changed |= waits != mem::replace(&mut quiet, waits);
            match status {
                Some(status) if status.success() => break Load::Done,
                Some(_) => break Load::Failed(loader.reason()),
                None => {}
            }
            if changed | logo::refresh() {
                let mut page = Self::page("Choose your software");
                page.body()
                    .text("Loading the list of software from Flathub...");
                page.body().space();
                page.body().bar(share, 100);
                if quiet {
                    page.message("Waiting for data from Flathub...");
                }
                page.steps(Some(("Esc", self.leave)), None, &[]);
                page.show(self.out)?;
                changed = false;
            }
            if self.keys.wait()? == Some(Key::Escape) {
                break Load::Canceled;
            }
        };
        self.keys.hurry(0)?;
        Ok(load)
    }

    /// The list of software, and why it is an old one if it is. None goes back.
    fn list(&mut self) -> io::Result<Option<(List, Option<String>)>> {
        let read = |store: &Store| List::read(&store.list().ok()?);
        if self.store.is_fresh()
            && let Some(list) = read(self.store)
        {
            return Ok(Some((list, None)));
        }
        loop {
            let reason = match self.load()? {
                Load::Canceled => return Ok(None),
                Load::Done => match read(self.store) {
                    Some(list) => return Ok(Some((list, None))),
                    None => "The list of software is damaged.".into(),
                },
                Load::Failed(reason) => reason,
            };
            if let Some(list) = read(self.store) {
                return Ok(Some((list, Some(reason))));
            }
            let mut page = Self::page("Choose your software");
            page.body().text(&reason);
            page.steps(Some(("Esc", self.leave)), Some(("Enter", "Try again")), &[]);
            page.show(self.out)?;
            loop {
                match self.keys.wait()? {
                    None | Some(Key::Escape) => return Ok(None),
                    Some(Key::Enter) => break,
                    Some(_) => {}
                }
            }
        }
    }

    fn choose(&mut self, marked: &[String]) -> io::Result<Option<(Plan, Vec<String>)>> {
        let Some((list, reason)) = self.list()? else {
            return Ok(None);
        };
        let mut installed = self.store.installed()?;
        let primary = self.store.primary();
        installed.sort_by_key(|app| Some(&app.id) != primary.as_ref());
        let here = Here {
            installed,
            room: self.store.room(),
            memory: self.store.in_memory(),
            old: reason.is_some(),
            leave: self.leave,
        };
        let list = list.with_installed(|name| self.store.has_library(name));
        let mut chooser = Chooser::new(list, here, marked);
        chooser.say(reason.unwrap_or_default());
        loop {
            chooser.page(terminal::size()).show(self.out)?;
            let Some(key) = self.keys.wait()? else {
                return Ok(None);
            };
            match chooser.press(key) {
                Some(Answer::Continue(plan)) => return Ok(Some((plan, chooser.choice()))),
                Some(Answer::Back) => return Ok(None),
                None => {}
            }
        }
    }

    fn remove(&mut self, plan: &Plan) -> io::Result<()> {
        for app in &plan.remove {
            let mut page = Self::page("Remove software");
            let text = format!("Removing {}...", app.name);
            page.body().line(Style::Plain, &text);
            page.show(self.out)?;
            self.store.remove(&app.id)?;
        }
        Ok(())
    }

    /// Returns what to say in the end.
    fn run(&mut self, first: bool, start: Start) -> io::Result<String> {
        let mut marked = Vec::new();
        let mut partial = None;
        loop {
            // Without a connection an old list still shows what is installed.
            let connect = first || self.store.list().is_err();
            if connect && !self.connect(self.leave)? {
                return Ok(String::new());
            }
            let Some((plan, choice)) = self.choose(&marked)? else {
                return Ok(String::new());
            };
            marked = choice;
            self.remove(&plan)?;
            if self.store.is_installed(&plan.primary.id) {
                self.store.set_primary(&plan.primary.id)?;
            }
            if plan.install.is_empty() {
                return Ok(plan.done());
            }
            if plan.clean {
                self.store.clean()?;
            }
            if !self.connect("Back")? {
                continue;
            }
            if partial.is_some_and(|id| !plan.install.iter().any(|app| app.id == id)) {
                self.store.drop_parts()?;
            }
            let work = (plan.install, &plan.primary);
            match install::run(self.keys, self.out, self.store, work, start)? {
                End::Left(notice) => return Ok(notice),
                End::Canceled(id) => partial = id,
            }
        }
    }
}

/// Let a person choose software, then install and remove it. Returns what to say on the start
/// screen. A first start has nothing else to offer, so there Esc goes on without software.
pub fn run(
    keys: &mut Keys<impl BufRead>,
    out: &mut impl Write,
    store: &Store,
    first: bool,
    start: Start,
) -> io::Result<String> {
    let leave = match first {
        true => "Continue without software",
        false => "Back",
    };
    let mut way = Way {
        keys,
        out,
        store,
        leave,
    };
    let result = way.run(first, start);
    keys.hurry(0)?;
    // Nothing stays of what was canceled, skipped or removed.
    let cleaned = store.clean();
    result.and_then(|notice| cleaned.map(|()| notice))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::process::Stdio;

    fn loader(script: &str) -> Loader {
        let mut command = Command::new("/usr/bin/sh");
        command.args(["-c", script]);
        command.stdout(Stdio::piped()).stderr(Stdio::piped());
        Loader::start(command).unwrap()
    }

    #[test]
    fn a_loader_reports_its_progress_and_its_reason() {
        let mut one =
            loader("echo 10; echo odd; echo 90; echo first >&2; echo 'Why. ' >&2; exit 1");
        assert!(!one.child.wait().unwrap().success());
        let shares: Vec<_> = one.shares.iter().collect();
        assert_eq!(shares, [10, 90]);
        assert_eq!(one.reason(), "Why. ");
        let mut silent = loader("exit 1");
        silent.child.wait().unwrap();
        assert!(silent.reason().contains("cannot be loaded"));
    }
}

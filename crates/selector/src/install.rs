// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! Install what a person has chosen, one application after the other, and show how far it is.
//! Flatpak does the work and says in the end whether it succeeded. Its text is only read to
//! draw the progress.

use super::flathub::{self, Installed, Store};
use super::software::{MEMORY, Wanted, bytes};
use super::terminal::{self, Key, Keys, Page, Style, cell, sides, window};
use super::{logo, network};
use std::collections::VecDeque;
use std::io::{self, BufRead, BufReader, Read, Write};
use std::process::{Child, Command};
use std::sync::mpsc::{Receiver, TryRecvError, channel};
use std::thread;
use std::time::{Duration, Instant};
use std::{fs, mem};

/// A download without any data for this long has lost its connection.
const STALL: Duration = Duration::from_secs(20);
/// After this long without data the page says so.
const QUIET: Duration = Duration::from_secs(5);
/// How often a lost connection is tried again
const RETRY: Duration = Duration::from_secs(5);
/// How often a download may end early without anything new while the internet works
const TRIES: usize = 3;
/// Flatpak counts the download of a part up to this percentage and needs no network afterwards.
const LOADED: u64 = 97;

#[derive(Clone, Debug, PartialEq, Eq)]
enum State {
    Waiting,
    Downloading,
    Installing,
    Ready,
    Skipped,
    Failed(String),
}

struct Job {
    app: Wanted,
    state: State,
    /// Bytes of it that are here
    got: u64,
    /// The name and the size of everything it needs, also of what is here already
    parts: Vec<(String, u64)>,
}

impl Job {
    /// Take over the plan of a try and what it has loaded. After a lost connection the next plan
    /// names only the parts that are still missing. Returns whether something new has arrived.
    fn follow(&mut self, plan: &[(String, u64)], got: u64) -> bool {
        self.parts
            .retain(|(name, _)| plan.iter().all(|(missing, _)| missing != name));
        let size = |parts: &[(String, u64)]| parts.iter().map(|(_, size)| size).sum::<u64>();
        let got = size(&self.parts) + got;
        self.parts.extend_from_slice(plan);
        self.app.download = size(&self.parts);
        // Another try starts at the beginning and soon arrives where the last one ended.
        let more = got > self.got;
        self.got = self.got.max(got);
        more
    }
}

#[derive(Debug, PartialEq, Eq)]
enum Act {
    /// Stop and go back to the list.
    Cancel,
    Back,
    Skip,
    Again,
    Start,
    Network,
}

#[derive(Default)]
struct Screen {
    jobs: Vec<Job>,
    /// The first one is the primary application. Otherwise that is installed already.
    leads: bool,
    offline: bool,
    /// Nothing arrives, and it is not known yet whether the connection is gone.
    quiet: bool,
    speed: u64,
    memory: bool,
    notice: String,
}

impl Screen {
    fn new(apps: Vec<Wanted>, leads: bool, memory: bool) -> Self {
        let job = |app| Job {
            app,
            state: State::Waiting,
            got: 0,
            parts: Vec::new(),
        };
        Self {
            jobs: apps.into_iter().map(job).collect(),
            leads,
            memory,
            ..Self::default()
        }
    }

    fn primary_failed(&self) -> bool {
        self.leads && matches!(self.jobs[0].state, State::Failed(_))
    }

    fn primary_ready(&self) -> bool {
        !self.leads || self.jobs[0].state == State::Ready
    }

    /// The application that loads, or the next one. Without the primary one nothing goes on.
    fn active(&self) -> Option<usize> {
        if self.primary_failed() {
            return None;
        }
        self.jobs.iter().position(|job| {
            matches!(
                job.state,
                State::Waiting | State::Downloading | State::Installing
            )
        })
    }

    fn can_skip(&self) -> bool {
        self.active().is_some_and(|index| index > 0 || !self.leads)
    }

    fn can_repeat(&self) -> bool {
        let failed = |job: &Job| matches!(job.state, State::Failed(_));
        self.active().is_none() && self.jobs.iter().any(failed)
    }

    fn press(&mut self, key: Key) -> Option<Act> {
        self.notice.clear();
        match key {
            Key::Escape if self.active().is_some() => Some(Act::Cancel),
            Key::Escape => Some(Act::Back),
            Key::Enter if self.primary_failed() => Some(Act::Again),
            Key::Enter if self.primary_ready() => Some(Act::Start),
            Key::Char('s' | 'S') if self.can_skip() => Some(Act::Skip),
            Key::Char('r' | 'R') if self.can_repeat() && !self.primary_failed() => Some(Act::Again),
            Key::Char('n' | 'N') if self.offline && network::available() => Some(Act::Network),
            _ => None,
        }
    }

    /// Bytes that are here and bytes that all of them need. What was skipped does not count.
    fn progress(&self) -> (u64, u64) {
        let wanted = |job: &&Job| !matches!(job.state, State::Skipped | State::Failed(_));
        let jobs = || self.jobs.iter().filter(wanted);
        (
            jobs().map(|job| job.got).sum(),
            jobs().map(|job| job.app.download).sum(),
        )
    }

    fn page(&self, size: (usize, usize)) -> Page {
        let mut page = Page::new(size, "Install your software");
        let width = page.width();
        // The state may say why something failed, so it takes what a long name leaves.
        let name = width.saturating_sub(34 + 2 + 7 + 2).min(34);
        let state = width.saturating_sub(name + 2 + 7 + 2);
        let columns = |title: &str, role: &str, text: &str| {
            let (title, role) = (cell(title, name), cell(role, 7));
            format!("{title}  {role}  {}", cell(text, state))
        };
        self.hints(&mut page);
        let heading = columns("Name", "", "State");
        page.body().line(Style::Faint, &heading);
        let progress = 4 + usize::from(self.memory); // Its frame and its lines
        let current = self.active().unwrap_or(self.jobs.len());
        for index in window(
            current,
            self.jobs.len(),
            page.free().saturating_sub(progress),
        ) {
            let job = &self.jobs[index];
            let role = match index {
                0 if self.leads => "Primary",
                _ => "",
            };
            let (style, text) = match &job.state {
                State::Waiting => (Style::Faint, "Waiting".into()),
                State::Downloading if self.offline || self.quiet => {
                    (Style::Plain, "Waiting".into())
                }
                State::Downloading => (Style::Title, "Downloading".into()),
                State::Installing => (Style::Title, "Installing".into()),
                State::Ready => (Style::Plain, "Ready".into()),
                State::Skipped => (Style::Faint, "Skipped".into()),
                State::Failed(reason) => (Style::Plain, format!("Failed: {reason}")),
            };
            let line = columns(&job.app.name, role, &text);
            page.body().line(style, &line);
        }

        page.section("Progress");
        let (got, total) = self.progress();
        page.body().bar(got, total);
        let (loaded, time) = match self.active() {
            _ if total == 0 => (String::new(), String::new()),
            None => (bytes(got), String::new()),
            Some(_) if self.speed == 0 || self.offline || self.quiet => {
                (format!("{} of {}", bytes(got), bytes(total)), String::new())
            }
            Some(_) => (
                format!("{} of {}", bytes(got), bytes(total)),
                format!(
                    "{}/s   {} left",
                    bytes(self.speed),
                    duration((total - got.min(total)) / self.speed)
                ),
            ),
        };
        let line = sides(&loaded, &time, width);
        page.body().line(Style::Plain, &line);
        if self.memory {
            page.body().line(Style::Plain, MEMORY);
        }
        page
    }

    /// What happens now, and the keys for it
    fn hints(&self, page: &mut Page) {
        page.message(if !self.notice.is_empty() {
            &self.notice
        } else if self.offline && self.active().is_some() {
            "The connection is gone. The download goes on as soon as it is back."
        } else if self.quiet && self.active().is_some() {
            "No data arrives. Checking the connection..."
        } else if self.primary_failed() {
            "Without the primary application nothing else is installed."
        } else if self.can_repeat() {
            "Not everything could be installed."
        } else if self.active().is_none() {
            "Everything is done. Ctrl+Alt+Del ends an open application at any time."
        } else {
            ""
        });
        let mut keys = Vec::new();
        if self.can_skip() {
            keys.push(("S", "Skip"));
        }
        if self.can_repeat() && !self.primary_failed() {
            keys.push(("R", "Try again"));
        }
        if self.offline && self.active().is_some() && network::available() {
            keys.push(("N", "Network"));
        }
        page.keys(&keys);
        let leave = match self.active() {
            Some(_) => "Cancel",
            None => "Back",
        };
        // Without the primary application there is nothing to start.
        let next = if self.primary_failed() {
            Some(("Enter", "Try again"))
        } else {
            self.primary_ready()
                .then_some(("Enter", "Start the primary"))
        };
        page.steps(Some(("Esc", leave)), next, &[]);
    }
}

fn duration(seconds: u64) -> String {
    match seconds {
        0..60 => "less than a minute".into(),
        60..5400 => format!("about {} minutes", seconds.div_ceil(60)),
        _ => format!("about {} hours", (seconds + 1800) / 3600),
    }
}

#[derive(Debug, PartialEq, Eq)]
enum Event {
    /// The plan has another part, such as org.gnome.Platform/x86_64/51, with this size.
    Part(String, u64),
    /// Flatpak works on this part, counted from 1, and has so many percent of it.
    Share(usize, u64),
}

/// One line of Flatpak's text, for example
/// ` 2.<tab> <tab>org.gnome.Platform<tab>51<tab>i<tab>flathub<tab>< 435.0 MB` in its plan and
/// `Installing 2/3... ####  45%  1.2 MB/s  00:12` later.
fn read_line(line: &str) -> Option<Event> {
    if let [number, _, name, branch, _, _, size, ..] = line.split('\t').collect::<Vec<_>>()[..] {
        number.trim().strip_suffix('.')?.parse::<usize>().ok()?;
        let mut words = size.split_whitespace().filter(|word| *word != "<");
        let count: f64 = words.next()?.parse().ok()?;
        let unit = match words.next()? {
            "kB" => 1e3,
            "MB" => 1e6,
            "GB" => 1e9,
            _ => 1.0,
        };
        let (name, branch) = (name.trim(), branch.trim());
        // Of these texts Flatpak loads one language, which is a small part.
        let part = if name.ends_with(".Locale") { 0.01 } else { 1.0 };
        let name = format!("{name}/x86_64/{branch}");
        return Some(Event::Part(name, (count * unit * part) as u64));
    }
    let mut words = line.split_whitespace();
    let mut first = words.next()?.chars();
    first
        .all(|c| c.is_alphabetic() || c == '\u{2026}')
        .then_some(())?;
    let share = |word: &str| word.strip_suffix('%')?.parse().ok();
    let rest: Vec<_> = words.collect();
    // A plan with a single part has no number.
    let step = rest.first().and_then(|word| word.split_once('/'));
    let step = step.map_or(Some(1), |(step, _)| step.parse().ok())?;
    let step = Some(step).filter(|step| *step > 0)?;
    Some(Event::Share(
        step,
        rest.iter().find_map(|word| share(word))?,
    ))
}

/// Flatpak at work on one application
struct Worker {
    child: Child,
    events: Receiver<Event>,
    errors: Receiver<String>,
    /// The name and the size of everything it installs
    parts: Vec<(String, u64)>,
    /// The part that it works on, counted from 1, and its percentage
    share: (usize, u64),
    /// It has begun to load, so the list of parts is complete.
    begun: bool,
}

impl Worker {
    fn start(mut command: Command) -> io::Result<Self> {
        let mut child = command.spawn()?;
        let (sender, events) = channel();
        if let Some(output) = child.stdout.take() {
            thread::spawn(move || {
                let lines = BufReader::new(output).split(b'\n');
                for line in lines.map_while(Result::ok) {
                    let event = read_line(&String::from_utf8_lossy(&line));
                    if event.is_some_and(|event| sender.send(event).is_err()) {
                        break;
                    }
                }
            });
        }
        let (sender, errors) = channel();
        if let Some(output) = child.stderr.take() {
            thread::spawn(move || {
                let mut text = Vec::new();
                let _ = output.take(1 << 16).read_to_end(&mut text);
                let _ = sender.send(String::from_utf8_lossy(&text).into_owned());
            });
        }
        Ok(Self {
            child,
            events,
            errors,
            parts: Vec::new(),
            share: (1, 0),
            begun: false,
        })
    }

    /// Take over what Flatpak has written since the last time. Returns whether there was more.
    fn read(&mut self) -> bool {
        let before = self.share;
        while let Ok(event) = self.events.try_recv() {
            match event {
                Event::Part(name, size) => self.parts.push((name, size)),
                Event::Share(step, share) => {
                    (self.share, self.begun) = ((step, share.min(100)), true);
                }
            }
        }
        self.share != before
    }

    /// The name of the part that it works on
    fn part(&self) -> &str {
        let (step, _) = self.share;
        self.parts.get(step - 1).map_or("", |(name, _)| name)
    }

    fn is_waiting_for_data(&self) -> bool {
        self.share.1 < LOADED
    }

    fn got(&self) -> u64 {
        let (step, share) = self.share;
        let sizes = || self.parts.iter().map(|(_, size)| size);
        let done: u64 = sizes().take(step - 1).sum();
        done + sizes().nth(step - 1).map_or(0, |size| size * share / 100)
    }

    /// Whether everything is here and Flatpak only puts it into its place.
    fn is_loaded(&self) -> bool {
        !self.parts.is_empty() && self.share == (self.parts.len(), 100)
    }

    /// The end of the work, and what Flatpak said if it failed
    fn ended(&mut self) -> io::Result<Option<Result<(), String>>> {
        let Some(status) = self.child.try_wait()? else {
            return Ok(None);
        };
        if status.success() {
            return Ok(Some(Ok(())));
        }
        let text = self.errors.recv_timeout(Duration::from_secs(2));
        Ok(Some(Err(text.unwrap_or_default())))
    }

    /// Ask Flatpak to stop. It keeps what it has, so that the next try goes on from there.
    fn stop(mut self) -> io::Result<()> {
        if self.child.try_wait()?.is_none() {
            let id = self.child.id().to_string();
            Command::new("/usr/bin/kill")
                .args(["-TERM", &id])
                .status()?;
            let deadline = Instant::now() + Duration::from_secs(5);
            while self.child.try_wait()?.is_none() && Instant::now() < deadline {
                thread::sleep(Duration::from_millis(20));
            }
        }
        // The program is gone, or it does not listen.
        let _ = self.child.kill();
        self.child.wait().map(drop)
    }
}

/// Counts what arrives on all network cards.
struct Meter {
    samples: VecDeque<(Instant, u64)>,
    /// The last time that data arrived
    active: Instant,
}

impl Meter {
    fn new() -> Self {
        Self {
            samples: VecDeque::new(),
            active: Instant::now(),
        }
    }

    /// The speed of the last ten seconds in bytes per second, or 0 while it is too early to say.
    /// Call it about once a second.
    fn read(&mut self, now: Instant, count: u64) -> u64 {
        // A download that does nothing still gets a few packets.
        if (self.samples.back()).is_none_or(|(_, before)| count.saturating_sub(*before) > 3000) {
            self.active = now;
        }
        self.samples.push_back((now, count));
        while self.samples.len() > 11 {
            self.samples.pop_front();
        }
        if self.samples.len() < 4 {
            return 0;
        }
        let (start, before) = self.samples[0];
        let time = now.duration_since(start).as_millis() as u64;
        (count.saturating_sub(before) * 1000)
            .checked_div(time)
            .unwrap_or(0)
    }
}

/// Bytes that all network cards have received, and whether one of them has a connection
fn cards() -> (u64, bool) {
    let (mut count, mut link) = (0, false);
    for card in fs::read_dir("/sys/class/net")
        .into_iter()
        .flatten()
        .flatten()
    {
        if card.file_name() == "lo" {
            continue;
        }
        let read = |name: &str| {
            let text = fs::read_to_string(card.path().join(name)).unwrap_or_default();
            text.trim().parse::<u64>().unwrap_or(0)
        };
        count += read("statistics/rx_bytes");
        link |= read("carrier") == 1;
    }
    (count, link)
}

/// Whether Flathub can be reached
enum Link {
    Fine,
    Checking(Receiver<String>),
    Gone(Instant),
}

/// How the work ended
#[derive(Debug, PartialEq, Eq)]
pub enum End {
    /// Back to the start screen, with something to say there
    Left(String),
    /// Back to the list. This application has loaded in part.
    Canceled(Option<String>),
}

/// Starts an application and returns after its end, with something to say
pub type Start<'a> = &'a mut dyn FnMut(&Installed) -> io::Result<String>;

/// Install all of them. The primary application is the first one, or it is installed already.
pub fn run(
    keys: &mut Keys<impl BufRead>,
    out: &mut impl Write,
    store: &Store,
    (apps, primary): (Vec<Wanted>, &Installed),
    start: Start,
) -> io::Result<End> {
    let leads = apps.first().is_some_and(|app| app.id == primary.id);
    let mut screen = Screen::new(apps, leads, store.in_memory());
    let mut work: Option<(usize, Worker)> = None;
    let mut link = Link::Fine;
    let (mut meter, mut second, mut tries) = (Meter::new(), Instant::now(), 0);
    keys.hurry(1)?;
    let mut changed = true;
    loop {
        // What has the program done?
        if let Some((index, worker)) = &mut work {
            let job = &mut screen.jobs[*index];
            changed |= worker.read();
            if worker.begun && job.follow(&worker.parts, worker.got()) {
                tries = 0;
            }
            if worker.is_loaded() && job.state != State::Installing {
                (job.state, changed) = (State::Installing, true);
            }
            if let Some(end) = worker.ended()? {
                work = None;
                changed = true;
                // What was said before is over now.
                screen.notice.clear();
                match end {
                    Ok(()) => {
                        (job.state, job.got) = (State::Ready, job.app.download);
                        if job.app.id == primary.id {
                            store.set_primary(&primary.id)?;
                        }
                    }
                    Err(text) if flathub::is_connection(&text) && tries < TRIES => {
                        tries += 1;
                        link = Link::Checking(network::reach());
                    }
                    Err(text) => {
                        job.state = State::Failed(flathub::reason(&text));
                        store.drop_parts()?;
                    }
                }
            }
        }
        // What does the network do?
        if second.elapsed() >= Duration::from_secs(1) {
            second = Instant::now();
            let (count, connected) = cards();
            let speed = meter.read(second, count);
            let loads = (work.as_ref()).is_some_and(|(_, worker)| worker.is_waiting_for_data());
            if !loads {
                meter.active = second;
            }
            if loads && (!connected || meter.active.elapsed() > STALL) {
                if let Some((_, worker)) = work.take() {
                    worker.stop()?;
                }
                link = Link::Checking(network::reach());
                screen.offline |= !connected;
            }
            screen.speed = if loads { speed } else { 0 };
            changed |= loads;
        }
        link = match link {
            Link::Checking(answer) => match answer.try_recv() {
                Ok(word) if word == "done" => {
                    meter = Meter::new();
                    (screen.offline, changed) = (false, true);
                    Link::Fine
                }
                Err(TryRecvError::Empty) => Link::Checking(answer),
                _ => {
                    (screen.offline, changed) = (true, true);
                    Link::Gone(Instant::now() + RETRY)
                }
            },
            Link::Gone(next) if Instant::now() >= next => Link::Checking(network::reach()),
            other => other,
        };
        let silent = (work.as_ref()).is_some_and(|(_, worker)| worker.is_waiting_for_data())
            && meter.active.elapsed() > QUIET;
        let quiet = silent || matches!(link, Link::Checking(_));
        changed |= quiet != mem::replace(&mut screen.quiet, quiet);
        // What comes next?
        if work.is_none()
            && matches!(link, Link::Fine)
            && let Some(index) = screen.active()
        {
            let job = &mut screen.jobs[index];
            job.state = State::Downloading;
            work = Some((index, Worker::start(store.install(&job.app.id)?)?));
            (meter, changed) = (Meter::new(), true);
        }
        if mem::take(&mut changed) | logo::refresh() {
            screen.page(terminal::size()).show(out)?;
        }

        let Some(key) = keys.wait()? else {
            continue;
        };
        changed = true;
        let Some(act) = screen.press(key) else {
            continue;
        };
        if act == Act::Back {
            keys.hurry(0)?;
            return Ok(match screen.primary_failed() {
                true => End::Canceled(None),
                false => End::Left(String::new()),
            });
        }
        // Everything else needs the program to stop first.
        let index = screen.active();
        let mut part = String::new();
        if let Some((_, worker)) = work.take() {
            worker.part().clone_into(&mut part);
            worker.stop()?;
        }
        let stopped = index.map(|index| &mut screen.jobs[index]);
        let mut start_now = act == Act::Start;
        match act {
            Act::Cancel => {
                keys.hurry(0)?;
                return Ok(End::Canceled(stopped.map(|job| job.app.id.clone())));
            }
            Act::Skip => {
                if let Some(job) = stopped {
                    job.state = State::Skipped;
                }
                // The next one goes on with a library that both of them need.
                let next = screen.active().map(|next| &screen.jobs[next].app.libraries);
                if !next.is_some_and(|libraries| libraries.contains(&part)) {
                    store.drop_parts()?;
                }
                // After the last one there is nothing left to wait for.
                if screen.active().is_none() {
                    if !leads {
                        keys.hurry(0)?;
                        return Ok(End::Left(String::new()));
                    }
                    start_now = true;
                }
            }
            Act::Again => {
                for job in &mut screen.jobs {
                    if matches!(job.state, State::Failed(_)) {
                        (job.state, job.got) = (State::Waiting, 0);
                    }
                }
                tries = 0;
            }
            Act::Network => {
                keys.hurry(0)?;
                let (works, _) = network::show(keys, out, network::Visit::Need("Back"))?;
                keys.hurry(1)?;
                if works {
                    (link, screen.offline) = (Link::Fine, false);
                }
            }
            Act::Start | Act::Back => {}
        }
        if start_now {
            // The primary application gets the whole PC. The others go on after it.
            keys.hurry(0)?;
            if screen.active().is_none() {
                // What was skipped must not take memory from it.
                store.clean()?;
            }
            let notice = start(primary)?;
            if screen.active().is_none() {
                return Ok(End::Left(notice));
            }
            keys.forget()?;
            keys.hurry(1)?;
            screen.notice = notice;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const CONSOLE: (usize, usize) = (25, 80);

    fn screen(states: &[State], leads: bool) -> Screen {
        let apps = ["Blender", "GIMP", "Wireshark"].iter().zip(states);
        let apps = apps.map(|(name, _)| Wanted {
            id: format!("org.example.{name}"),
            name: (*name).into(),
            download: 100_000_000,
            ..Wanted::default()
        });
        let mut screen = Screen::new(apps.collect(), leads, false);
        for (job, state) in screen.jobs.iter_mut().zip(states) {
            job.state = state.clone();
            job.got = match state {
                State::Ready => 100_000_000,
                State::Downloading => 40_000_000,
                _ => 0,
            };
        }
        screen
    }

    fn failed() -> State {
        State::Failed("there is not enough space".into())
    }

    /// The keys of a page, and what each of them does
    fn keys(screen: &mut Screen) -> (String, Vec<Option<Act>>) {
        let text = screen.page(CONSOLE).plain();
        let mut hints: Vec<_> = text.lines().rev().take(2).collect();
        hints.retain(|line| ["S ", "R ", "Esc "].iter().any(|key| line.starts_with(key)));
        hints.reverse();
        let keys = [Key::Escape, Key::Enter, Key::Char('s'), Key::Char('r')];
        let acts = keys.map(|key| screen.press(key));
        let hints = hints.join(" | ");
        (
            hints.split_whitespace().collect::<Vec<_>>().join(" "),
            acts.into(),
        )
    }

    #[test]
    fn every_situation_has_its_keys() {
        use State::{Downloading, Ready, Skipped, Waiting};
        let (cancel, back) = (Some(Act::Cancel), Some(Act::Back));
        let start = || Some(Act::Start);
        for (states, leads, hints, acts) in [
            (
                [Downloading, Waiting, Waiting],
                true,
                "Esc Cancel",
                [cancel, None, None, None],
            ),
            (
                [Ready, Downloading, Waiting],
                true,
                "S Skip | Esc Cancel Enter Start the primary",
                [Some(Act::Cancel), start(), Some(Act::Skip), None],
            ),
            (
                [failed(), Waiting, Waiting],
                true,
                "Esc Back Enter Try again",
                [back, Some(Act::Again), None, None],
            ),
            (
                [Ready, Ready, Skipped],
                true,
                "Esc Back Enter Start the primary",
                [Some(Act::Back), start(), None, None],
            ),
            (
                [Ready, failed(), Ready],
                true,
                "R Try again | Esc Back Enter Start the primary",
                [Some(Act::Back), start(), None, Some(Act::Again)],
            ),
            // The primary application was there before, so each of these can be skipped.
            (
                [Downloading, Waiting, Waiting],
                false,
                "S Skip | Esc Cancel Enter Start the primary",
                [Some(Act::Cancel), start(), Some(Act::Skip), None],
            ),
        ] {
            let mut screen = screen(&states, leads);
            let (shown, pressed) = keys(&mut screen);
            assert_eq!(shown, hints, "{states:?}");
            assert_eq!(pressed, acts, "{states:?}");
        }
    }

    #[test]
    fn the_page_names_every_state() {
        use State::{Downloading, Ready, Waiting};
        let mut screen = screen(&[Ready, Downloading, Waiting], true);
        screen.speed = 2_000_000;
        let text = screen.page(CONSOLE).plain();
        for part in [
            "Install your software",
            "Primary  Ready",
            "Downloading",
            "Waiting",
            "\u{2588}\u{2591}",
            "  46 %",
            "140 MB of 300 MB",
            "2.0 MB/s   about 2 minutes left",
        ] {
            assert!(text.contains(part), "{part}\n{text}");
        }
        // Without data there is no speed and no time that would be true.
        for (offline, message) in [
            (false, "No data arrives."),
            (true, "The connection is gone."),
        ] {
            (screen.quiet, screen.offline) = (true, offline);
            let text = screen.page(CONSOLE).plain();
            assert!(
                text.contains(message) && text.contains("140 MB of 300 MB"),
                "{text}"
            );
            assert!(
                !["Downloading", "MB/s", "left"]
                    .iter()
                    .any(|part| text.contains(part))
            );
        }
        screen.memory = true;
        screen.jobs[1].state = failed();
        screen.jobs[2].state = State::Installing;
        let text = screen.page(CONSOLE).plain();
        assert!(text.contains("Failed: there is not enough space") && text.contains(MEMORY));
        assert!(text.contains("100 MB of 200 MB"), "{text}");
    }

    #[test]
    fn another_try_counts_what_is_here() {
        let part = |name: &str, size| (name.to_owned(), size);
        let whole = [part("library", 300), part("driver", 150), part("app", 250)];
        let mut screen = screen(&[State::Waiting], true);
        let job = &mut screen.jobs[0];
        assert!(job.follow(&whole, 480));
        assert_eq!((job.got, job.app.download), (480, 700));
        // The library and the driver are here, and the application begins again.
        assert!(!job.follow(&whole[2..], 0));
        assert_eq!((job.got, job.app.download), (480, 700));
        assert!(job.follow(&whole[2..], 40));
        assert_eq!((job.got, job.app.download), (490, 700));
        // One more try, and then the end
        assert!(!job.follow(&whole[2..], 10));
        assert!(job.follow(&whole[2..], 250));
        assert_eq!((job.got, job.app.download), (700, 700));
    }

    #[test]
    fn flatpaks_text_is_read() {
        for (line, event) in [
            (
                " 2.\t   \torg.gnome.Platform\t51\ti\tflathub\t< 435.0\u{a0}MB",
                Some(Event::Part(
                    "org.gnome.Platform/x86_64/51".into(),
                    435_000_000,
                )),
            ),
            (
                "12.\t \torg.gimp.GIMP.Locale\tstable\ti\tflathub\t< 1.5\u{a0}GB (partial)",
                Some(Event::Part(
                    "org.gimp.GIMP.Locale/x86_64/stable".into(),
                    15_000_000,
                )),
            ),
            (
                " 1.\t \torg.x.Y\tstable\ti\tflathub\t< 900\u{a0}bytes",
                Some(Event::Part("org.x.Y/x86_64/stable".into(), 900)),
            ),
            ("Installing 2/3\u{2026}", None),
            (
                "Installing 2/3\u{2026} \u{2588}\u{2588}\u{258c}      45%  1.2\u{a0}MB/s  00:12",
                Some(Event::Share(2, 45)),
            ),
            (
                "Installing\u{2026} \u{2588} 7%  0\u{a0}bytes/s",
                Some(Event::Share(1, 7)),
            ),
            ("Installing 0/3\u{2026} 5%", None),
            ("Looking for matches\u{2026}", None),
            ("    ipc\tnetwork\twayland\tdevices", None),
            ("Installation complete.", None),
            ("", None),
        ] {
            assert_eq!(read_line(line), event, "{line:?}");
        }
    }

    #[test]
    fn a_program_reports_its_parts_and_its_end() {
        let run = |script: &str| {
            let mut command = Command::new("/usr/bin/sh");
            command.args(["-c", script]);
            command
                .stdout(std::process::Stdio::piped())
                .stderr(std::process::Stdio::piped());
            Worker::start(command).unwrap()
        };
        let wait = |worker: &mut Worker| {
            loop {
                if let Some(end) = worker.ended().unwrap() {
                    thread::sleep(Duration::from_millis(50));
                    worker.read();
                    return end;
                }
                thread::sleep(Duration::from_millis(5));
            }
        };
        let plan =
            r"printf ' 1.\t \ta.b.C\t1\ti\tf\t< 30.0 MB\n 2.\t \ta.b.D\t1\ti\tf\t< 10.0 MB\n'";
        let mut worker = run(&format!(
            "{plan}; echo 'Installing 2/2 50%'; echo 'error: x' >&2; exit 1"
        ));
        assert_eq!(wait(&mut worker), Err("error: x\n".into()));
        assert!(worker.begun);
        assert_eq!((worker.parts.len(), worker.got()), (2, 35_000_000));
        assert_eq!(worker.part(), "a.b.D/x86_64/1");
        assert!(!worker.is_loaded());
        let mut worker = run(&format!("{plan}; echo 'Installing 2/2 100%'"));
        assert_eq!(wait(&mut worker), Ok(()));
        assert!(worker.is_loaded() && worker.got() == 40_000_000);
        // Stopping does not wait for the program's own end.
        let began = Instant::now();
        run("exec sleep 60").stop().unwrap();
        assert!(began.elapsed() < Duration::from_secs(5));
    }

    #[test]
    fn the_meter_notices_a_silent_connection() {
        let (mut meter, start) = (Meter::new(), Instant::now());
        let at = |seconds| start + Duration::from_secs(seconds);
        for second in 0..3 {
            assert_eq!(meter.read(at(second), second * 2_000_000), 0);
        }
        assert_eq!(meter.read(at(3), 6_000_000), 2_000_000);
        for second in 4..30 {
            meter.read(at(second), 6_000_000 + second);
        }
        assert_eq!(meter.active, at(3));
        assert!(meter.read(at(30), 6_000_030) < 10);
        assert_eq!(duration(59), "less than a minute");
        assert_eq!(duration(301), "about 6 minutes");
        assert_eq!(duration(7000), "about 2 hours");
    }
}

// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! The network screen: a cable or one Wi-Fi network, and only when a person chooses it.
//! `softwareos-network` does the work as root, behind a socket that takes a few fixed requests.

use super::terminal::logo::{Sign, sign};
use super::terminal::{self, ARROWS, Key, Keys, Page, Style, cell, sides, window};
use std::io::{self, BufRead, BufReader, Write};
use std::net::{Shutdown, TcpStream, ToSocketAddrs};
use std::os::unix::net::UnixStream;
use std::path::Path;
use std::sync::mpsc::{Receiver, RecvTimeoutError, TryRecvError, channel};
use std::thread;
use std::time::{Duration, Instant};

const SOCKET: &str = "/run/softwareos/network";
/// Where the software comes from. A connection that does not reach it is of no use here, so no
/// other server is asked whether the internet works. Nothing is sent to it.
const SERVER: &str = "dl.flathub.org:443";
/// The list renews itself after this time, so that nobody has to ask for it.
const RENEW: Duration = Duration::from_secs(10);
const DAMAGED: &str = "The network service gave no answer. Restart the PC and try again.";

pub fn available() -> bool {
    Path::new(SOCKET).exists()
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Lock {
    Open,
    Secured,
    /// A company network with a user name, or protection that was broken long ago
    Unsupported(&'static str),
}

#[derive(Clone, Debug, PartialEq, Eq)]
struct Wifi {
    /// The name that the helper knows, such as `4c616220_psk`
    id: String,
    name: String,
    lock: Lock,
    signal: i32,
    /// One search can miss a network that is there, so it stays until the next one.
    missed: bool,
}

impl Wifi {
    fn parse(id: &str, signal: &str) -> Option<Self> {
        let (hex, kind) = id.split_once('_')?;
        let bytes: Option<Vec<u8>> = (hex.as_bytes().chunks(2))
            .map(|pair| u8::from_str_radix(std::str::from_utf8(pair).ok()?, 16).ok())
            .collect();
        Some(Self {
            id: id.to_owned(),
            name: String::from_utf8_lossy(&bytes?).into_owned(),
            lock: match kind {
                "open" => Lock::Open,
                "psk" => Lock::Secured,
                "8021x" => Lock::Unsupported("Needs a user name"),
                _ => Lock::Unsupported("Unsafe (WEP)"),
            },
            signal: signal.parse().ok()?,
            missed: false,
        })
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
enum Place {
    /// A cable that is plugged in
    Ethernet,
    Wifi(Wifi),
}

impl Place {
    fn name(&self) -> &str {
        match self {
            Place::Ethernet => "Ethernet",
            Place::Wifi(wifi) => &wifi.name,
        }
    }

    fn same(&self, other: &Place) -> bool {
        match (self, other) {
            (Place::Ethernet, Place::Ethernet) => true,
            (Place::Wifi(one), Place::Wifi(two)) => one.id == two.id,
            _ => false,
        }
    }
}

/// Why the page opens
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Visit {
    /// A person wants to see or to change the connection.
    #[default]
    Look,
    /// Something needs the internet, so the page closes as soon as that works. Esc gives up, and
    /// this says what happens then.
    Need(&'static str),
}

/// How far the connection is that a person has asked for
#[derive(Clone, Debug, PartialEq, Eq)]
enum Work {
    Checking,
    Connecting(Place),
    Disconnecting,
}

#[derive(Debug, PartialEq, Eq)]
enum Act {
    Back,
    Search,
    Connect(Place, String),
    Disconnect,
}

struct Password {
    place: Place,
    text: String,
    shown: bool,
}

#[derive(Default)]
struct Screen {
    visit: Visit,
    places: Vec<Place>,
    current: usize,
    connected: Option<Place>,
    /// Whether the person's connection waits for its cable or its router
    waits: bool,
    /// Whether the last check has reached the internet
    works: bool,
    /// None without a Wi-Fi card, false if a switch has turned it off
    radio: Option<bool>,
    password: Option<Password>,
    work: Option<Work>,
    /// Whether a search has ended since the page was opened
    searched: bool,
    notice: String,
    height: usize,
}

impl Screen {
    /// Take over the helper's description of every card and network.
    fn update(&mut self, lines: &[String]) {
        let before = self.places.get(self.current).cloned();
        let old = std::mem::take(&mut self.places);
        (self.connected, self.radio, self.waits) = (None, None, false);
        let mut listed = false;
        for line in lines {
            let (place, connected) = match line.split(' ').collect::<Vec<_>>()[..] {
                ["cable", state @ ("ready" | "connected")] => {
                    (Place::Ethernet, state == "connected")
                }
                ["wifi", state] => {
                    self.radio = Some(state != "blocked");
                    listed = state == "on";
                    continue;
                }
                ["waits"] => {
                    self.waits = true;
                    continue;
                }
                ["network", id, signal, ref mark @ ..] => match Wifi::parse(id, signal) {
                    Some(wifi) => (Place::Wifi(wifi), mark == ["connected"]),
                    None => continue,
                },
                _ => continue,
            };
            if connected {
                self.connected = Some(place.clone());
            }
            // A PC with two cable sockets has one entry for them.
            if !self.places.iter().any(|known| known.same(&place)) {
                self.places.push(place);
            }
        }
        // Without its service the card knows no networks, but they are still there.
        for mut place in old {
            if let Place::Wifi(wifi) = &mut place
                && self.radio == Some(true)
                && !(listed && wifi.missed)
                && !self
                    .places
                    .iter()
                    .any(|known| matches!(known, Place::Wifi(now) if now.id == wifi.id))
            {
                wifi.missed = listed;
                self.places.push(place);
            }
        }
        let before = before.or_else(|| self.connected.clone());
        let same = |place: &Place| before.as_ref().is_some_and(|old| old.same(place));
        self.current = self.places.iter().position(same).unwrap_or(0);
    }

    fn is_connected(&self, place: &Place) -> bool {
        self.connected.as_ref().is_some_and(|now| now.same(place))
    }

    /// What Enter does with the current line, if it does anything
    fn next(&self) -> Option<&'static str> {
        match self.places.get(self.current)? {
            place if self.is_connected(place) => Some("Disconnect"),
            Place::Wifi(wifi) if matches!(wifi.lock, Lock::Unsupported(_)) => None,
            _ => Some("Connect"),
        }
    }

    fn press(&mut self, key: Key) -> Option<Act> {
        if self.password.is_some() {
            return self.type_password(key);
        }
        self.notice.clear();
        let last = self.places.len().saturating_sub(1);
        match key {
            Key::Up => self.current = self.current.saturating_sub(1),
            Key::Down => self.current = (self.current + 1).min(last),
            Key::PageUp => self.current = self.current.saturating_sub(self.height),
            Key::PageDown => self.current = (self.current + self.height).min(last),
            Key::Home => self.current = 0,
            Key::End => self.current = last,
            Key::Escape => return Some(Act::Back),
            Key::Char('r' | 'R') => return Some(Act::Search),
            Key::Enter => {
                self.next()?;
                let place = self.places[self.current].clone();
                if self.is_connected(&place) {
                    return Some(Act::Disconnect);
                }
                if matches!(&place, Place::Wifi(wifi) if wifi.lock == Lock::Secured) {
                    self.ask_password(place, String::new());
                    return None;
                }
                return Some(Act::Connect(place, String::new()));
            }
            _ => {}
        }
        None
    }

    fn ask_password(&mut self, place: Place, text: String) {
        let shown = false;
        self.password = Some(Password { place, text, shown });
    }

    fn type_password(&mut self, key: Key) -> Option<Act> {
        let password = self.password.as_mut()?;
        self.notice.clear();
        match key {
            Key::Escape => self.password = None,
            Key::Tab => password.shown = !password.shown,
            Key::Backspace => {
                password.text.pop();
            }
            Key::Char(letter) if password.text.len() < 63 => password.text.push(letter),
            Key::Enter if password.text.len() >= 8 => {
                let password = self.password.take()?;
                return Some(Act::Connect(password.place, password.text));
            }
            _ => {}
        }
        None
    }

    fn page(&mut self, size: (usize, usize)) -> Page {
        if self.password.is_some() {
            return self.password_page(size);
        }
        let mut page = Page::new(size, "Network");
        if let Some(work) = &self.work {
            page.message(&match work {
                Work::Checking => "Checking the connection...".into(),
                Work::Connecting(place) => format!("Connecting to {}...", place.name()),
                Work::Disconnecting => "Disconnecting...".into(),
            });
            let cancel = (*work != Work::Disconnecting).then_some(("Esc", "Cancel"));
            page.steps(cancel, None, &[]);
        } else {
            page.message(&self.notice);
            let mut keys = Vec::new();
            if self.places.len() > 1 {
                keys.push((ARROWS, "Move"));
            }
            keys.push(("R", "Refresh"));
            page.keys(&keys);
            let next = self.next().map(|word| ("Enter", word));
            let leave = match self.visit {
                Visit::Look => "Back",
                Visit::Need(leave) => leave,
            };
            page.steps(Some(("Esc", leave)), next, &[]);
        }

        let search = if self.searched { "" } else { "Searching..." };
        let status = sides(&self.status(), search, page.width());
        page.body().line(Style::Plain, &status);
        page.body().space();
        if self.radio == Some(false) {
            page.body()
                .text("Wi-Fi is turned off by a key or a switch on this PC.");
        }
        if self.places.is_empty() {
            page.body().text(match self.radio {
                _ if !self.searched => "Searching for networks...",
                Some(true) => "No network found.",
                _ => "Plug in a network cable, or a Wi-Fi stick that SoftwareOS can use.",
            });
            return page;
        }
        let name = page.width().saturating_sub(43);
        let columns = |marker: &str, kind: String, title: &str, lock: String, end: &str| {
            let (title, end) = (cell(title, name), cell(end, 14));
            format!("{marker} {kind} {title}  {lock}  {end}")
        };
        let words = |lock: String, word: &str| format!("{lock} {}", cell(word, 17));
        let blank = || "  ".to_owned();
        let heading = columns(" ", blank(), "Name", words(blank(), "Security"), "Signal");
        page.body().line(Style::Faint, &heading);
        self.height = page.free().max(1);
        for index in window(self.current, self.places.len(), self.height) {
            let place = &self.places[index];
            let (kind, lock, signal) = match place {
                Place::Ethernet => (sign(Sign::Ethernet), words(blank(), ""), ""),
                Place::Wifi(wifi) => {
                    let (bars, signal) = match wifi.signal {
                        -60.. => (Sign::Strong, "Strong"),
                        -75..-60 => (Sign::Good, "Good"),
                        _ => (Sign::Weak, "Weak"),
                    };
                    let lock = match wifi.lock {
                        Lock::Open => words(blank(), "Open"),
                        Lock::Secured => words(sign(Sign::Lock), "Secured"),
                        Lock::Unsupported(reason) => words(sign(Sign::Lock), reason),
                    };
                    (sign(bars), lock, signal)
                }
            };
            let state = match &self.work {
                Some(Work::Connecting(target)) if target.same(place) => "Connecting...",
                _ if self.is_connected(place) => "Connected",
                _ => signal,
            };
            let (marker, style) = if index == self.current {
                (">", Style::Current)
            } else {
                (" ", Style::Plain)
            };
            let line = columns(marker, kind, place.name(), lock, state);
            // Every part has gone through `cell` or `sign`.
            page.body().row(vec![(style, line)]);
        }
        page
    }

    /// The question for a password, in the middle of the screen
    fn password_page(&self, size: (usize, usize)) -> Page {
        let mut page = Page::new(size, "Network");
        let Some(password) = &self.password else {
            return page;
        };
        page.message(&self.notice);
        let show = if password.shown { "Hide" } else { "Show" };
        page.keys(&[("Tab", show), ("Backspace", "Delete")]);
        let ready = password.text.len() >= 8;
        page.steps(
            Some(("Esc", "Back")),
            ready.then_some(("Enter", "Connect")),
            &[],
        );
        let text = if password.shown {
            password.text.clone()
        } else {
            "*".repeat(password.text.len())
        };
        let question = 7; // Its rows, a third of the way down
        for _ in 0..page.free().saturating_sub(question) / 3 {
            page.body().space();
        }
        let body = page.body();
        body.centered(
            Style::Title,
            &format!("Connect to {}", password.place.name()),
        );
        body.space();
        body.field("Password", &text, 63);
        body.space();
        body.centered(Style::Faint, "8 to 63 characters");
        page
    }

    fn status(&self) -> String {
        match &self.connected {
            Some(place) => format!("Connected to {}.", place.name()),
            None => "Not connected.".into(),
        }
    }
}

/// A sentence for each word with which the helper refuses a request
fn reason(word: &str, place: &Place) -> String {
    let name = place.name();
    match (word, place) {
        ("blocked", _) => "Wi-Fi is turned off by a key or a switch on this PC.".into(),
        ("no-card", _) => "The network card is gone. Plug it in again.".into(),
        ("no-cable", _) => "The network cable is unplugged.".into(),
        ("no-address", _) => {
            format!("{name} gave this PC no IP address. Try again or restart the router.")
        }
        ("password", _) => format!("Incorrect password for {name}. Try again."),
        // Many routers only hang up after a wrong password, so this says what a person can check.
        ("refused", Place::Wifi(wifi)) if wifi.lock == Lock::Secured => {
            format!("Could not connect to {name}. Check the password and try again.")
        }
        ("refused", _) => format!("Could not connect to {name}. Try again."),
        _ => DAMAGED.into(),
    }
}

/// Send one request and pass on each line of the answer.
fn ask(request: &str) -> io::Result<(UnixStream, Receiver<String>)> {
    let mut stream = UnixStream::connect(SOCKET)?;
    stream.write_all(format!("{request}\n").as_bytes())?;
    let (sender, receiver) = channel();
    let lines = BufReader::new(stream.try_clone()?).lines();
    thread::spawn(move || {
        for line in lines.map_while(Result::ok) {
            if sender.send(line).is_err() {
                break;
            }
        }
    });
    Ok((stream, receiver))
}

/// Whether the internet works, as one word: done or failed. A new connection may need a moment
/// until names are found.
pub fn reach() -> Receiver<String> {
    let (sender, receiver) = channel();
    thread::spawn(move || {
        let reached = (0..4).any(|attempt| {
            thread::sleep(Duration::from_millis(500 * attempt));
            let addresses = SERVER.to_socket_addrs().into_iter().flatten().take(4);
            let limit = Duration::from_secs(3);
            addresses
                .into_iter()
                .any(|address| TcpStream::connect_timeout(&address, limit).is_ok())
        });
        let _ = sender.send(if reached { "done" } else { "failed" }.into());
    });
    receiver
}

/// A search that runs while the person moves in the list
struct Search {
    stream: UnixStream,
    answer: Receiver<String>,
    lines: Vec<String>,
}

impl Search {
    fn start(request: &str) -> Option<Self> {
        let (stream, answer) = ask(request).ok()?;
        Some(Self {
            stream,
            answer,
            lines: Vec::new(),
        })
    }

    /// Whether the answer is complete
    fn ended(&mut self) -> bool {
        loop {
            match self.answer.try_recv() {
                Ok(line) => self.lines.push(line),
                Err(TryRecvError::Empty) => return false,
                Err(TryRecvError::Disconnected) => return true,
            }
        }
    }
}

impl Drop for Search {
    /// The helper sees this and stops, so that the next request does not have to wait.
    fn drop(&mut self) {
        let _ = self.stream.shutdown(Shutdown::Both);
    }
}

enum Outcome {
    Done(Vec<String>),
    /// Why, and what is true now
    Failed(String, Vec<String>),
    Canceled,
}

struct Session<'a, R, W> {
    keys: &'a mut Keys<R>,
    out: &'a mut W,
}

impl<R: BufRead, W: Write> Session<'_, R, W> {
    fn draw(&mut self, screen: &mut Screen) -> io::Result<()> {
        screen.page(terminal::size()).show(self.out)
    }

    /// Collect an answer. None means that the person canceled it with Esc.
    fn wait(&mut self, answer: &Receiver<String>, cancel: bool) -> io::Result<Option<Vec<String>>> {
        let mut lines = Vec::new();
        loop {
            match answer.recv_timeout(Duration::from_millis(50)) {
                Ok(line) => lines.push(line),
                Err(RecvTimeoutError::Timeout) => {
                    if self.keys.next()? == Some(Key::Escape) && cancel {
                        return Ok(None);
                    }
                }
                Err(RecvTimeoutError::Disconnected) => return Ok(Some(lines)),
            }
        }
    }

    fn request(&mut self, line: &str) -> io::Result<Outcome> {
        let Ok((stream, answer)) = ask(line) else {
            return Ok(Outcome::Failed("service".into(), Vec::new()));
        };
        // Switching off always goes on to its end.
        Ok(match self.wait(&answer, line != "off")? {
            None => {
                // The helper sees this and stops what it does.
                let _ = stream.shutdown(Shutdown::Both);
                Outcome::Canceled
            }
            Some(lines) => match lines.last().map(|last| last.split_once(' ')) {
                Some(Some(("failed", word))) => Outcome::Failed(word.to_owned(), lines),
                Some(None) if lines.last().is_some_and(|last| last == "done") => {
                    Outcome::Done(lines)
                }
                _ => Outcome::Failed("service".into(), lines),
            },
        })
    }

    fn connect(&mut self, screen: &mut Screen, place: Place, password: String) -> io::Result<()> {
        screen.work = Some(Work::Connecting(place.clone()));
        self.draw(screen)?;
        let line = match &place {
            Place::Ethernet => "cable".to_owned(),
            Place::Wifi(wifi) => format!("join {}\n{password}", wifi.id),
        };
        let outcome = self.request(&line)?;
        match outcome {
            Outcome::Done(lines) => {
                screen.update(&lines);
                self.check(screen)?;
            }
            Outcome::Failed(word, lines) => {
                screen.update(&lines);
                screen.notice = reason(&word, &place);
                if matches!(&*word, "password" | "refused") && !password.is_empty() {
                    screen.ask_password(place, password);
                }
            }
            Outcome::Canceled => return self.disconnect(screen, "Canceled."),
        }
        screen.work = None;
        Ok(())
    }

    /// Find out whether the internet works. The connection stays, also when nobody waits for the
    /// answer.
    fn check(&mut self, screen: &mut Screen) -> io::Result<()> {
        let answer = self.wait(&reach(), true)?;
        screen.works = answer.as_deref().is_some_and(|words| words == ["done"]);
        screen.notice = match answer {
            None => "",
            Some(_) if screen.works => "The internet works.",
            Some(_) => "Connected, but there is no internet.",
        }
        .into();
        Ok(())
    }

    /// The same for a connection that was there before
    fn check_again(&mut self, screen: &mut Screen) -> io::Result<()> {
        if screen.visit != Visit::Look && screen.connected.is_some() {
            screen.work = Some(Work::Checking);
            self.draw(screen)?;
            self.check(screen)?;
            screen.work = None;
        }
        Ok(())
    }

    fn disconnect(&mut self, screen: &mut Screen, done: &str) -> io::Result<()> {
        screen.work = Some(Work::Disconnecting);
        self.draw(screen)?;
        screen.notice = match self.request("off")? {
            Outcome::Done(lines) => {
                screen.update(&lines);
                done.into()
            }
            _ => DAMAGED.into(),
        };
        screen.work = None;
        Ok(())
    }

    /// Show the networks and do what the person asks for until they go back.
    fn run(&mut self, screen: &mut Screen) -> io::Result<()> {
        let mut search: Option<Search> = None;
        let mut next = Instant::now();
        let (mut asked, mut changed) = (false, true);
        self.check_again(screen)?;
        while screen.visit == Visit::Look || !screen.works {
            if search.is_none() && Instant::now() >= next {
                // A search interrupts a Wi-Fi connection for a moment, so only a person starts it.
                let wifi = matches!(screen.connected, Some(Place::Wifi(_)));
                search = Search::start(if wifi && !asked { "state" } else { "search" });
                (asked, next) = (false, Instant::now() + RENEW);
            }
            if let Some(ended) = search.take_if(|search| search.ended()) {
                match ended.lines.last().map(String::as_str) {
                    None | Some("failed service") => screen.notice = DAMAGED.into(),
                    _ => screen.update(&ended.lines),
                }
                screen.searched = true;
                next = Instant::now() + RENEW;
                changed = true;
            }
            // A graphics driver can still take over the console soon after the start.
            if changed | terminal::logo::refresh() {
                self.draw(screen)?;
            }
            let act = match self.keys.next()? {
                Some(key) => screen.press(key),
                None => {
                    changed = false;
                    continue;
                }
            };
            changed = true;
            let Some(act) = act else {
                continue;
            };
            // One request at a time, and the person comes first.
            search = None;
            next = Instant::now();
            match act {
                Act::Search => {
                    (asked, screen.searched) = (true, false);
                    self.check_again(screen)?;
                }
                Act::Connect(place, password) => {
                    self.connect(screen, place, password)?;
                }
                Act::Disconnect => self.disconnect(screen, "Disconnected.")?,
                Act::Back => return Ok(()),
            }
        }
        Ok(())
    }
}

/// Show the networks until the person goes back. Returns whether the internet has answered, and
/// what to say in the menu.
pub fn show(
    keys: &mut Keys<impl BufRead>,
    out: &mut impl Write,
    visit: Visit,
) -> io::Result<(bool, String)> {
    let mut session = Session { keys, out };
    let mut screen = Screen {
        visit,
        ..Screen::default()
    };
    match ask("state") {
        Ok((_stream, answer)) => screen.update(&answer.iter().collect::<Vec<_>>()),
        Err(_) => return Err(io::Error::other(DAMAGED)),
    }
    session.keys.hurry(1)?;
    let result = session.run(&mut screen);
    session.keys.hurry(0)?;
    // The page has started services to search. Only those of the connection stay on, and nobody
    // has to wait until the others have stopped.
    let (stream, answer) = ask("close")?;
    thread::spawn(move || {
        answer.iter().for_each(drop);
        drop(stream);
    });
    result?;
    let notice = match screen.connected {
        None if !screen.waits => "Network off".into(),
        _ => screen.status(),
    };
    Ok((screen.works, notice))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn lines(text: &str) -> Vec<String> {
        text.lines().map(str::to_owned).collect()
    }

    /// "Lab Guest", "Cafe" without protection, a company network and a name that is not ASCII
    const FOUND: &str = "cable ready\nwifi on\nnetwork 4c6162204775657374_psk -48\n\
        network 43616665_open -70\nnetwork 436f7270_8021x -71\nnetwork e0a498_psk -88\ndone";

    fn screen(text: &str) -> Screen {
        let mut screen = Screen::default();
        screen.update(&lines(text));
        screen
    }

    fn shown(screen: &mut Screen) -> String {
        let page = screen.page((30, 100));
        page.plain()
            .lines()
            .map(|line| line.split_whitespace().collect::<Vec<_>>().join(" "))
            .collect::<Vec<_>>()
            .join("\n")
    }

    fn press(screen: &mut Screen, keys: &str) -> Option<Act> {
        let mut act = None;
        for key in keys.chars() {
            assert_eq!(act, None, "a key after the end of {keys}");
            act = screen.press(match key {
                '\n' => Key::Enter,
                '\t' => Key::Tab,
                '\x1b' => Key::Escape,
                '\x08' => Key::Backspace,
                'v' => Key::Down,
                '^' => Key::Up,
                letter => Key::Char(letter),
            });
        }
        act
    }

    #[test]
    fn lists_every_network_with_its_protection() {
        let mut screen = screen(FOUND);
        let text = shown(&mut screen);
        for row in [
            "Not connected. Searching...",
            "Name Security Signal",
            "> Ethernet",
            "Lab Guest Secured Strong",
            "Cafe Open Good",
            "Corp Needs a user name Good",
            "Secured Weak",
            "Move R Refresh",
        ] {
            assert!(text.contains(row), "{row} in {text}");
        }
        // Without a cable in its socket there is nothing to choose.
        screen.update(&lines(&FOUND.replace("cable ready\n", "")));
        assert!(!shown(&mut screen).contains("Ethernet"));
        assert!(text.contains("Esc Back") && text.contains("Enter Connect"));
        // A key that does nothing here is not shown.
        assert_eq!(press(&mut screen, "vv"), None);
        assert!(!shown(&mut screen).contains("Enter"));
        assert_eq!(press(&mut screen, "\n"), None);
    }

    #[test]
    fn asks_for_a_password_and_hides_it() {
        let mut screen = screen(FOUND);
        assert_eq!(press(&mut screen, "v\nshort"), None);
        let text = shown(&mut screen);
        assert!(text.contains("Connect to Lab Guest") && text.contains("*****"));
        assert!(text.contains("\nPassword\n") && text.contains("8 to 63 characters"));
        assert!(!text.contains("short") && !text.contains("Enter"), "{text}");
        assert_eq!(press(&mut screen, "\n\x08\x08er one\t"), None);
        let text = shown(&mut screen);
        assert!(text.contains("shoer one") && text.contains("Tab Hide"));
        assert!(text.contains("Enter Connect"));
        // The answer belongs to its network, also when that has left the list meanwhile.
        screen.update(&lines("wifi blocked\ndone"));
        let Some(Act::Connect(Place::Wifi(wifi), password)) = press(&mut screen, "\n") else {
            panic!("no connection");
        };
        assert_eq!(
            (&*wifi.id, &*password),
            ("4c6162204775657374_psk", "shoer one")
        );
        // Esc leads back to the list, and the next Esc leaves the page.
        screen.update(&lines(FOUND));
        assert_eq!(press(&mut screen, "v\nsecret 1\x1b"), None);
        assert!(shown(&mut screen).contains("Not connected."));
        assert_eq!(press(&mut screen, "\x1b"), Some(Act::Back));
    }

    #[test]
    fn a_long_password_ends_where_the_standard_does() {
        let mut screen = screen(FOUND);
        press(&mut screen, "v\n");
        press(&mut screen, &"x".repeat(70));
        assert_eq!(screen.password.unwrap().text.len(), 63);
    }

    #[test]
    fn enter_on_the_current_connection_ends_it() {
        let connected = FOUND.replace("-70", "-70 connected");
        // The screen opens on the connection in use.
        let mut screen = screen(&connected);
        let text = shown(&mut screen);
        assert!(text.contains("Connected to Cafe.") && text.contains("> Cafe Open Connected"));
        assert!(text.contains("Enter Disconnect"));
        assert_eq!(press(&mut screen, "\n"), Some(Act::Disconnect));
        // A new list keeps the current line on the same network.
        screen.update(&lines("wifi on\nnetwork 43616665_open -50\ndone"));
        assert_eq!(screen.places[screen.current].name(), "Cafe");
        // Two sockets share one entry.
        screen.update(&lines("cable connected\ncable ready\ndone"));
        let text = shown(&mut screen);
        assert!(text.contains("Connected to Ethernet.") && screen.places.len() == 1);
        assert!(text.contains("> Ethernet Connected") && !text.contains("Move"));
    }

    #[test]
    fn a_network_leaves_the_list_only_after_two_searches() {
        let mut screen = screen(FOUND);
        press(&mut screen, "vv");
        let names = |screen: &Screen| {
            screen
                .places
                .iter()
                .map(|now| now.name().to_owned())
                .collect::<Vec<_>>()
        };
        let all = names(&screen);
        // Between two connections the Wi-Fi service is off for a moment.
        for _ in 0..3 {
            screen.update(&lines("cable ready\nwifi off\ndone"));
            assert_eq!(names(&screen), all);
        }
        let without = FOUND.replace("network 43616665_open -70\n", "");
        assert!(!without.contains("43616665"));
        screen.update(&lines(&without));
        assert_eq!(
            (names(&screen).len(), screen.places[screen.current].name()),
            (5, "Cafe")
        );
        // It counts from the start when the network has answered in between.
        screen.update(&lines(FOUND));
        screen.update(&lines(&without));
        assert!(names(&screen).contains(&"Cafe".into()));
        screen.update(&lines(&without));
        assert!(!names(&screen).contains(&"Cafe".into()));
        // Without a card or with its switch off there are none.
        screen.update(&lines("cable ready\nwifi blocked\ndone"));
        assert_eq!(names(&screen), ["Ethernet"]);
    }

    #[test]
    fn the_list_stays_while_a_connection_is_made() {
        let mut screen = screen(FOUND);
        screen.work = Some(Work::Connecting(screen.places[1].clone()));
        let text = shown(&mut screen);
        for row in [
            "Connecting to Lab Guest...",
            "Lab Guest Secured Connecting...",
            "Cafe Open Good",
            "Esc Cancel",
        ] {
            assert!(text.contains(row), "{row} in {text}");
        }
        assert!(!text.contains("Enter") && !text.contains("Refresh"));
        screen.work = Some(Work::Disconnecting);
        assert!(
            !shown(&mut screen).contains("Esc"),
            "this always ends by itself"
        );
    }

    #[test]
    fn says_what_is_missing() {
        let mut none = screen("done");
        assert!(shown(&mut none).contains("Searching for networks..."));
        none.searched = true;
        let text = shown(&mut none);
        assert!(
            text.contains("Plug in a network cable, or a Wi-Fi stick") && !text.contains("Enter")
        );
        assert_eq!(press(&mut none, "\n"), None);
        assert_eq!(press(&mut none, "r"), Some(Act::Search));
        let mut blocked = screen("cable ready\nwifi blocked\ndone");
        let text = shown(&mut blocked);
        assert!(text.contains("turned off by a key") && text.contains("> Ethernet"));
        let mut empty = screen("wifi on\ndone");
        empty.searched = true;
        assert!(shown(&mut empty).contains("No network found."));
        // Damaged lines of an answer are left out.
        let odd = "network zz_psk -40\nnetwork 41_psk x\nnetwork\n\u{1b}[2J\nnetwork 41 -4";
        assert!(screen(odd).places.is_empty());
        let words = [
            "no-card",
            "blocked",
            "no-cable",
            "no-address",
            "password",
            "refused",
        ];
        let places = screen(FOUND).places;
        for word in words {
            assert_ne!(reason(word, &places[0]), DAMAGED);
        }
        assert_eq!(reason("anything", &places[0]), DAMAGED);
        // Only a network with a password can have a wrong one.
        assert!(reason("password", &places[1]).starts_with("Incorrect password for Lab Guest"));
        assert!(reason("refused", &places[1]).contains("Check the password"));
        assert_eq!(
            reason("refused", &places[2]),
            "Could not connect to Cafe. Try again."
        );
    }
}

// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! The network screen: a cable or one Wi-Fi network, and only when a person chooses it.
//! `softwareos-network` does the work as root, behind a socket that takes a few fixed requests.

use super::terminal::{self, ARROWS, Key, Keys, Page, Style, cell, window};
use std::io::{self, BufRead, BufReader, Write};
use std::net::{Shutdown, TcpStream, ToSocketAddrs};
use std::os::unix::net::UnixStream;
use std::path::Path;
use std::sync::mpsc::{Receiver, RecvTimeoutError, channel};
use std::thread;
use std::time::Duration;

const SOCKET: &str = "/run/softwareos/network";
/// Where the software comes from. A connection that does not reach it is of no use here, so no
/// other server is asked whether the internet works. Nothing is sent to it.
const SERVER: &str = "dl.flathub.org:443";
const DAMAGED: &str = "The network service gave no answer. Restart the PC and try again.";

pub fn available() -> bool {
    Path::new(SOCKET).exists()
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Lock {
    Open,
    Password,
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
                "psk" => Lock::Password,
                "8021x" => Lock::Unsupported("Needs a user name"),
                _ => Lock::Unsupported("Unsafe protection"),
            },
            signal: signal.parse().ok()?,
        })
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
enum Place {
    Cable,
    Wifi(Wifi),
}

impl Place {
    fn name(&self) -> &str {
        match self {
            Place::Cable => "Cable",
            Place::Wifi(wifi) => &wifi.name,
        }
    }

    fn same(&self, other: &Place) -> bool {
        match (self, other) {
            (Place::Cable, Place::Cable) => true,
            (Place::Wifi(one), Place::Wifi(two)) => one.id == two.id,
            _ => false,
        }
    }
}

#[derive(Debug, PartialEq, Eq)]
enum Act {
    Back,
    Search,
    Connect(Place, String),
    Disconnect,
}

struct Password {
    text: String,
    shown: bool,
}

#[derive(Default)]
struct Screen {
    places: Vec<Place>,
    current: usize,
    connected: Option<Place>,
    /// None without a Wi-Fi card, false if a switch has turned it off
    radio: Option<bool>,
    password: Option<Password>,
    notice: String,
    height: usize,
}

impl Screen {
    /// Take over the helper's description of every card and network.
    fn update(&mut self, lines: &[String]) {
        let before = self.places.get(self.current).cloned();
        (self.places, self.connected, self.radio) = (Vec::new(), None, None);
        for line in lines {
            let (place, connected) = match line.split(' ').collect::<Vec<_>>()[..] {
                ["cable", state] => (Place::Cable, state == "connected"),
                ["wifi", state] => {
                    self.radio = Some(state != "blocked");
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
            Key::Char('r' | 'R') if self.radio == Some(true) => return Some(Act::Search),
            Key::Enter => {
                self.next()?;
                let place = self.places[self.current].clone();
                if self.is_connected(&place) {
                    return Some(Act::Disconnect);
                }
                if matches!(&place, Place::Wifi(wifi) if wifi.lock == Lock::Password) {
                    self.ask_password(String::new());
                    return None;
                }
                return Some(Act::Connect(place, String::new()));
            }
            _ => {}
        }
        None
    }

    fn ask_password(&mut self, text: String) {
        let shown = false;
        self.password = Some(Password { text, shown });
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
                let text = self.password.take()?.text;
                return Some(Act::Connect(self.places[self.current].clone(), text));
            }
            _ => {}
        }
        None
    }

    fn page(&mut self, size: (usize, usize)) -> Page {
        let mut page = Page::new(size, "Network");
        page.foot.space();
        page.foot.text(&self.notice);
        page.foot.space();
        if let Some(password) = &self.password {
            let show = if password.shown { "Hide" } else { "Show" };
            page.foot.keys(&[("Tab", show), ("Backspace", "Delete")]);
            let ready = password.text.len() >= 8;
            page.foot.steps(
                Some(("Esc", "Back")),
                ready.then_some(("Enter", "Connect")),
                &[],
            );
            let name = self.places.get(self.current).map_or("", Place::name);
            page.body.text(&format!("Password for {name}"));
            page.body.space();
            let text = if password.shown {
                password.text.clone()
            } else {
                "*".repeat(password.text.len())
            };
            page.body.line(Style::Current, &format!(" {text}_"));
            page.body.space();
            let hint = "A Wi-Fi password has 8 to 63 characters.";
            page.body.line(Style::Faint, hint);
            return page;
        }
        let mut keys = Vec::new();
        if self.places.len() > 1 {
            keys.push((ARROWS, "Move"));
        }
        if self.radio == Some(true) {
            keys.push(("R", "Search again"));
        }
        if !keys.is_empty() {
            page.foot.keys(&keys);
        }
        let next = self.next().map(|word| ("Enter", word));
        page.foot.steps(Some(("Esc", "Back")), next, &[]);

        page.body.text(&self.status());
        page.body.space();
        if self.places.is_empty() {
            page.body
                .text("This PC has no network card that SoftwareOS can use.");
            return page;
        }
        let name = page.width().saturating_sub(42);
        let columns = |marker: &str, title: &str, lock: &str, signal: &str| {
            let (title, lock) = (cell(title, name), cell(lock, 18));
            format!("{marker} {title}  {lock}  {signal}")
        };
        page.body
            .line(Style::Faint, &columns(" ", "Name", "Protection", "Signal"));
        self.height = page.free().saturating_sub(2).max(1);
        for index in window(self.current, self.places.len(), self.height) {
            let place = &self.places[index];
            let (lock, signal) = match place {
                Place::Cable => ("", ""),
                Place::Wifi(wifi) => (
                    match wifi.lock {
                        Lock::Open => "None",
                        Lock::Password => "Password",
                        Lock::Unsupported(reason) => reason,
                    },
                    match wifi.signal {
                        -60.. => "Strong",
                        -75..-60 => "Good",
                        _ => "Weak",
                    },
                ),
            };
            let state = if self.is_connected(place) {
                "Connected"
            } else {
                signal
            };
            let (marker, style) = if index == self.current {
                (">", Style::Current)
            } else {
                (" ", Style::Plain)
            };
            page.body
                .line(style, &columns(marker, place.name(), lock, state));
        }
        if self.radio == Some(false) {
            page.body.space();
            page.body
                .text("Wi-Fi is turned off by a key or a switch on this PC.");
        }
        page
    }

    fn status(&self) -> String {
        match &self.connected {
            Some(Place::Cable) => "Connected by cable.".into(),
            Some(place) => format!("Connected to {}.", place.name()),
            None => "Not connected. Nothing connects before you choose it.".into(),
        }
    }
}

/// A sentence for each word with which the helper refuses a request
fn reason(word: &str, place: &str) -> String {
    match word {
        "no-card" => "This PC has no card for that.".into(),
        "blocked" => "Wi-Fi is turned off by a key or a switch on this PC.".into(),
        "no-cable" => "No cable is plugged in, or the other end is switched off.".into(),
        "no-address" => {
            format!("{place} answers, but gives this PC no address. Restart the router.")
        }
        "password" => format!("{place} refused the password. Check it and try again."),
        "refused" => format!("{place} does not answer. Move closer or try again."),
        _ => DAMAGED.into(),
    }
}

/// What the helper does at the moment
fn step(word: &str, place: &str) -> String {
    match word {
        "cable" => "Looking for a cable...".into(),
        "join" => format!("Joining {place}..."),
        _ => format!("Waiting for an address from {place}..."),
    }
}

/// Send one request and pass on each line of the answer.
fn ask(request: &str) -> io::Result<(UnixStream, Receiver<String>)> {
    let mut stream = UnixStream::connect(SOCKET)?;
    stream.write_all(request.as_bytes())?;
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

/// Whether the internet works. A new connection may need a moment until names are found.
fn internet() -> Receiver<String> {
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

struct Session<'a, R, W> {
    keys: &'a mut Keys<R>,
    out: &'a mut W,
}

impl<R: BufRead, W: Write> Session<'_, R, W> {
    fn working(&mut self, message: &str, cancel: bool) -> io::Result<()> {
        let mut page = Page::new(terminal::size(), "Network");
        page.body.text(message);
        page.foot
            .steps(cancel.then_some(("Esc", "Cancel")), None, &[]);
        page.show(self.out)
    }

    /// Show each step until the answer is complete. None means that the person canceled it.
    fn finish(
        &mut self,
        answer: &Receiver<String>,
        message: &str,
        place: &str,
        cancel: bool,
    ) -> io::Result<Option<Vec<String>>> {
        self.working(message, cancel)?;
        self.keys.hurry(true)?;
        let mut lines = Vec::new();
        let result = loop {
            match answer.recv_timeout(Duration::from_millis(50)) {
                Ok(line) => {
                    if let Some(word) = line.strip_prefix("step ") {
                        self.working(&step(word, place), cancel)?;
                        continue;
                    }
                    let last = line == "done" || line.starts_with("failed");
                    lines.push(line);
                    if last {
                        break Some(lines);
                    }
                }
                Err(RecvTimeoutError::Timeout) => {
                    if self.keys.next()? == Some(Key::Escape) && cancel {
                        break None;
                    }
                }
                Err(RecvTimeoutError::Disconnected) => break Some(lines),
            }
        };
        self.keys.hurry(false)?;
        Ok(result)
    }

    fn request(&mut self, line: &str, message: &str, place: &str) -> io::Result<Outcome> {
        let Ok((stream, answer)) = ask(&format!("{line}\n")) else {
            return Ok(Outcome::Failed("service".into(), Vec::new()));
        };
        // Switching off always goes on to its end.
        Ok(match self.finish(&answer, message, place, line != "off")? {
            None => {
                // The helper sees this and stops what it does.
                let _ = stream.shutdown(Shutdown::Both);
                Outcome::Canceled
            }
            Some(lines) => match lines.last().and_then(|last| last.strip_prefix("failed ")) {
                Some(word) => Outcome::Failed(word.to_owned(), lines),
                None if lines.last().is_some_and(|last| last == "done") => Outcome::Done(lines),
                None => Outcome::Failed("service".into(), lines),
            },
        })
    }

    fn connect(&mut self, screen: &mut Screen, place: Place, password: String) -> io::Result<()> {
        let name = match &place {
            Place::Cable => "the cable",
            Place::Wifi(wifi) => &wifi.name,
        };
        let line = match &place {
            Place::Cable => "cable".to_owned(),
            Place::Wifi(wifi) => format!("join {}\n{password}", wifi.id),
        };
        match self.request(&line, "Starting the network...", name)? {
            Outcome::Done(lines) => {
                screen.update(&lines);
                let message = "Checking the internet...";
                let works = self.finish(&internet(), message, name, true)?;
                screen.notice = match works.as_deref() {
                    Some([word]) if word == "done" => "The internet works.",
                    None => "",
                    _ => "The connection works, but there is no internet behind it.",
                }
                .into();
            }
            Outcome::Failed(word, lines) => {
                screen.update(&lines);
                screen.notice = reason(&word, name);
                let current = screen.places.get(screen.current);
                if word == "password" && current.is_some_and(|now| now.same(&place)) {
                    screen.ask_password(password);
                }
            }
            Outcome::Canceled => self.disconnect(screen, "Canceled. Nothing is connected.")?,
        }
        Ok(())
    }

    fn disconnect(&mut self, screen: &mut Screen, done: &str) -> io::Result<()> {
        let result = self.request("off", "Disconnecting...", "")?;
        screen.notice = match result {
            Outcome::Done(lines) => {
                screen.update(&lines);
                done.into()
            }
            _ => DAMAGED.into(),
        };
        Ok(())
    }

    fn search(&mut self, screen: &mut Screen) -> io::Result<()> {
        match self.request("search", "Searching for Wi-Fi networks...", "")? {
            Outcome::Done(lines) => screen.update(&lines),
            Outcome::Failed(word, lines) => {
                screen.update(&lines);
                screen.notice = reason(&word, "");
            }
            Outcome::Canceled => {}
        }
        Ok(())
    }
}

enum Outcome {
    Done(Vec<String>),
    /// Why, and what is true now
    Failed(String, Vec<String>),
    Canceled,
}

/// Show the networks until the person goes back, and return what to say in the menu.
pub fn show(keys: &mut Keys<impl BufRead>, out: &mut impl Write) -> io::Result<String> {
    let mut session = Session { keys, out };
    let mut screen = Screen::default();
    match session.request("state", "Checking the network cards...", "")? {
        Outcome::Done(lines) => screen.update(&lines),
        Outcome::Failed(word, _) => return Err(io::Error::other(reason(&word, ""))),
        Outcome::Canceled => return Ok(String::new()),
    }
    if screen.radio == Some(true) && screen.connected.is_none() {
        session.search(&mut screen)?;
    }
    loop {
        screen.page(terminal::size()).show(session.out)?;
        let act = match session.keys.next()? {
            Some(key) => screen.press(key),
            None => Some(Act::Back),
        };
        match act {
            None => {}
            Some(Act::Search) => session.search(&mut screen)?,
            Some(Act::Connect(place, password)) => session.connect(&mut screen, place, password)?,
            Some(Act::Disconnect) => session.disconnect(&mut screen, "Disconnected.")?,
            Some(Act::Back) => break,
        }
    }
    if screen.connected.is_none() {
        // The search has started the Wi-Fi service. Without a connection nothing stays on.
        session.disconnect(&mut screen, "")?;
        return Ok("Network off".into());
    }
    Ok(screen.status())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn lines(text: &str) -> Vec<String> {
        text.lines().map(str::to_owned).collect()
    }

    /// "Lab Guest", "Cafe" without protection, a company network and a name that is not ASCII
    const FOUND: &str = "cable off\nwifi on\nnetwork 4c6162204775657374_psk -48\n\
        network 43616665_open -70\nnetwork 436f7270_8021x -71\nnetwork e0a498_psk -88\ndone";

    fn screen(text: &str) -> Screen {
        let mut screen = Screen::default();
        screen.update(&lines(text));
        screen
    }

    fn shown(screen: &mut Screen) -> String {
        let page = screen.page((30, 100));
        let rows = page.lines().into_iter().map(|line| {
            let parts = line.into_iter().flatten();
            parts.map(|(_, text)| &**text).collect::<String>()
        });
        let text = rows.collect::<Vec<_>>().join("\n");
        text.lines()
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
    fn lists_the_cable_and_each_network_with_its_protection() {
        let mut screen = screen(FOUND);
        let text = shown(&mut screen);
        for row in [
            "Not connected. Nothing connects before you choose it.",
            "> Cable",
            "Lab Guest Password Strong",
            "Cafe None Good",
            "Corp Needs a user name Good",
            "Password Weak",
            "Move R Search again",
        ] {
            assert!(text.contains(row), "{row} in {text}");
        }
        assert!(text.contains("Esc Back") && text.contains("Enter Connect"));
        // A key that does nothing here is not shown.
        assert_eq!(press(&mut screen, "vvv"), None);
        assert!(!shown(&mut screen).contains("Enter"));
        assert_eq!(press(&mut screen, "\n"), None);
    }

    #[test]
    fn asks_for_a_password_and_hides_it() {
        let mut screen = screen(FOUND);
        assert_eq!(press(&mut screen, "v\nshort"), None);
        let text = shown(&mut screen);
        assert!(text.contains("Password for Lab Guest") && text.contains("*****_"));
        assert!(!text.contains("short") && !text.contains("Enter"), "{text}");
        assert_eq!(press(&mut screen, "\n\x08\x08er one\t"), None);
        let text = shown(&mut screen);
        assert!(text.contains("shoer one_") && text.contains("Tab Hide"));
        assert!(text.contains("Enter Connect"));
        let Some(Act::Connect(Place::Wifi(wifi), password)) = press(&mut screen, "\n") else {
            panic!("no connection");
        };
        assert_eq!(
            (&*wifi.id, &*password),
            ("4c6162204775657374_psk", "shoer one")
        );
        // Esc leads back to the list, and the next Esc leaves the screen.
        assert_eq!(press(&mut screen, "\nsecret 1\x1b"), None);
        assert!(shown(&mut screen).contains("Nothing connects before"));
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
        assert!(text.contains("Connected to Cafe.") && text.contains("> Cafe None Connected"));
        assert!(text.contains("Enter Disconnect"));
        assert_eq!(press(&mut screen, "\n"), Some(Act::Disconnect));
        // A new list keeps the current line on the same network.
        screen.update(&lines(
            "cable off\nwifi on\nnetwork 43616665_open -50\ndone",
        ));
        assert_eq!(screen.places[screen.current].name(), "Cafe");
        screen.update(&lines("cable connected\ncable off\nwifi off\ndone"));
        let text = shown(&mut screen);
        assert!(text.contains("Connected by cable.") && screen.places.len() == 1);
        assert!(!text.contains("Move"));
    }

    #[test]
    fn says_what_is_missing() {
        let mut none = screen("done");
        let text = shown(&mut none);
        assert!(text.contains("no network card") && !text.contains("Enter"));
        assert_eq!(press(&mut none, "\n"), None);
        assert_eq!(press(&mut none, "r"), None);
        let mut blocked = screen("cable off\nwifi blocked\ndone");
        let text = shown(&mut blocked);
        assert!(text.contains("turned off by a key") && !text.contains("Search"));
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
        for word in words {
            assert_ne!(reason(word, "Cafe"), DAMAGED);
        }
        assert_eq!(reason("anything", "Cafe"), DAMAGED);
    }
}

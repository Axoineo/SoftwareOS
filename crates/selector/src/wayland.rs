// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! What a session itself asks labwc. Its applications have libraries for this. Two questions
//! need only a few messages, see https://wayland.app/protocols.

use std::io::{Read, Result, Write};
use std::os::unix::net::UnixStream;
use std::path::Path;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;

// The numbers of the objects on our side of the connection. The first one is always the display.
const DISPLAY: u32 = 1;
const REGISTRY: u32 = 2;
const DONE: u32 = 3;
const SEAT: u32 = 3;
const WINDOWS: u32 = 4;

struct Event {
    object: u32,
    kind: u32,
    body: Vec<u8>,
}

impl Event {
    fn words(&self) -> impl Iterator<Item = u32> {
        let words = self.body.as_chunks().0.iter();
        words.map(|word| u32::from_ne_bytes(*word))
    }

    /// Whether the compositor offers an object with this interface. Its number and the length of
    /// the name come first.
    fn offers(&self, interface: &[u8]) -> bool {
        let name = self.body.get(8..).unwrap_or_default();
        (self.object, self.kind) == (REGISTRY, 0)
            && name.starts_with(interface)
            && name.get(interface.len()) == Some(&0)
    }
}

struct Server<S>(S);

impl<S: Read + Write> Server<S> {
    /// Ask at once for everything that the compositor offers.
    fn new(stream: S) -> Result<Self> {
        let mut server = Self(stream);
        server.send(DISPLAY, 1, &REGISTRY.to_ne_bytes())?;
        Ok(server)
    }

    /// The second word of a message holds its length in bytes and its kind.
    fn send(&mut self, object: u32, kind: u32, body: &[u8]) -> Result<()> {
        let size = u32::try_from(8 + body.len()).map_err(std::io::Error::other)?;
        let head = [object, size << 16 | kind].map(u32::to_ne_bytes);
        self.0.write_all(&[head.as_flattened(), body].concat())
    }

    fn next(&mut self) -> Result<Event> {
        let mut head = [[0; 4]; 2];
        self.0.read_exact(head.as_flattened_mut())?;
        let [object, word] = head.map(u32::from_ne_bytes);
        let mut body = vec![0; (word >> 16).saturating_sub(8) as usize];
        self.0.read_exact(&mut body)?;
        Ok(Event {
            object,
            kind: word & 0xffff,
            body,
        })
    }

    /// Take an offered object in its first version, which ends the offer, under a number of ours.
    fn bind(&mut self, offer: &Event, number: u32) -> Result<()> {
        let name = &offer.body[..offer.body.len() - 4];
        let body = [name, &1u32.to_ne_bytes(), &number.to_ne_bytes()].concat();
        self.send(REGISTRY, 0, &body)
    }
}

/// Whether the compositor offers a screen to its clients
pub fn offers_screen(socket: &Path, limit: Duration) -> Result<bool> {
    let stream = UnixStream::connect(socket)?;
    stream.set_read_timeout(Some(limit))?;
    let mut server = Server::new(stream)?;
    // The answer to this comes after all offers.
    server.send(DISPLAY, 0, &DONE.to_ne_bytes())?;
    let mut found = false;
    loop {
        let event = server.next()?;
        if event.object == DONE {
            return Ok(found);
        }
        found |= event.offers(b"wl_output");
    }
}

struct Window {
    number: u32,
    hidden: bool,
}

/// Show every window again that an application hides, until the compositor ends. Note in `opened`
/// that there was a window.
///
/// SoftwareOS has no taskbar, so a person would sit in front of an empty screen. labwc has no
/// setting against it, and an application can have a button for it in a title bar of its own.
pub fn keep_windows(stream: impl Read + Write, opened: &AtomicBool) -> Result<()> {
    // Requests and events of a zwlr_foreign_toplevel_handle_v1, and its states
    const SHOW: u32 = 3;
    const ACTIVATE: u32 = 4;
    const DESTROY: u32 = 7;
    const STATE: u32 = 4;
    const CLOSED: u32 = 6;
    const MINIMIZED: u32 = 1;
    const ACTIVATED: u32 = 2;

    let mut server = Server::new(stream)?;
    // The window that a person used last is at the end.
    let mut windows: Vec<Window> = Vec::new();
    loop {
        let event = server.next()?;
        if event.offers(b"wl_seat") {
            server.bind(&event, SEAT)?;
        } else if event.offers(b"zwlr_foreign_toplevel_manager_v1") {
            server.bind(&event, WINDOWS)?;
        } else if (event.object, event.kind) == (WINDOWS, 0) {
            opened.store(true, Ordering::Relaxed);
            windows.extend(event.words().next().map(|number| Window {
                number,
                hidden: false,
            }));
        }
        let place = windows.iter().position(|w| w.number == event.object);
        let Some(place) = place else {
            continue;
        };
        let number = event.object;
        match event.kind {
            STATE => {
                // The length of the list comes first.
                let states: Vec<_> = event.words().skip(1).collect();
                windows[place].hidden = states.contains(&MINIMIZED);
                if states.contains(&ACTIVATED) {
                    let window = windows.remove(place);
                    windows.push(window);
                } else if windows[place].hidden {
                    server.send(number, SHOW, &[])?;
                    // It comes back in front. Another window was wanted there.
                    let mut others = windows.iter().rev().filter(|w| !w.hidden);
                    if let Some(other) = others.next() {
                        server.send(other.number, ACTIVATE, &SEAT.to_ne_bytes())?;
                    }
                }
            }
            CLOSED => {
                windows.remove(place);
                server.send(number, DESTROY, &[])?;
            }
            _ => {}
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{Error, ErrorKind};

    /// Plays the compositor: gives all its messages at once, then ends. Keeps the requests.
    struct Compositor {
        events: std::io::Cursor<Vec<u8>>,
        requests: Vec<u8>,
    }

    impl Read for &mut Compositor {
        fn read(&mut self, buffer: &mut [u8]) -> Result<usize> {
            self.events.read(buffer)
        }
    }

    impl Write for &mut Compositor {
        fn write(&mut self, bytes: &[u8]) -> Result<usize> {
            self.requests.extend_from_slice(bytes);
            Ok(bytes.len())
        }

        fn flush(&mut self) -> Result<()> {
            Ok(())
        }
    }

    fn message(object: u32, kind: u32, words: &[u32]) -> Vec<u8> {
        let size = 8 + 4 * u32::try_from(words.len()).unwrap();
        let head = [object, size << 16 | kind];
        let all = head.iter().chain(words);
        all.flat_map(|word| word.to_ne_bytes()).collect()
    }

    fn offer(number: u32, interface: &str, version: u32) -> Vec<u8> {
        let mut name = interface.as_bytes().to_vec();
        name.push(0);
        let length = u32::try_from(name.len()).unwrap();
        name.resize(name.len().next_multiple_of(4), 0);
        let (words, _) = name.as_chunks();
        let words = words.iter().map(|word| u32::from_ne_bytes(*word));
        let body: Vec<_> = [number, length]
            .into_iter()
            .chain(words)
            .chain([version])
            .collect();
        message(REGISTRY, 0, &body)
    }

    /// The requests after those for the seat and the windows, as object and kind
    fn requests(events: &[Vec<u8>]) -> Vec<(u32, u32)> {
        let offers = [
            offer(1, "wl_output", 4),
            offer(7, "wl_seat", 9),
            offer(9, "zwlr_foreign_toplevel_manager_v1", 3),
            offer(11, "zwlr_foreign_toplevel_manager_v1_other", 1),
        ];
        let mut compositor = Compositor {
            events: std::io::Cursor::new([offers.concat(), events.concat()].concat()),
            requests: Vec::new(),
        };
        let opened = AtomicBool::new(false);
        let ended: Error = keep_windows(&mut compositor, &opened).unwrap_err();
        assert_eq!(ended.kind(), ErrorKind::UnexpectedEof);
        let some = events
            .iter()
            .any(|event| event.starts_with(&WINDOWS.to_ne_bytes()));
        assert_eq!(opened.into_inner(), some);
        let mut server = Server(std::io::Cursor::new(compositor.requests));
        let mut found = Vec::new();
        while let Ok(request) = server.next() {
            found.push(request);
        }
        // Each object is taken once, under its number, in its first version.
        let bound: Vec<_> = found
            .iter()
            .filter(|request| request.object == REGISTRY)
            .map(|request| {
                let words: Vec<_> = request.words().collect();
                (words[0], words[words.len() - 2], words[words.len() - 1])
            })
            .collect();
        assert_eq!(bound, [(7, 1, SEAT), (9, 1, WINDOWS)]);
        found
            .iter()
            .filter(|request| request.object > WINDOWS)
            .map(|request| (request.object, request.kind))
            .collect()
    }

    const ONE: u32 = 0xff00_0000;
    const TWO: u32 = 0xff00_0001;

    fn opened(number: u32) -> Vec<u8> {
        message(WINDOWS, 0, &[number])
    }

    fn state(number: u32, states: &[u32]) -> Vec<u8> {
        let length = 4 * u32::try_from(states.len()).unwrap();
        message(number, 4, &[&[length], states].concat())
    }

    #[test]
    fn a_hidden_window_comes_back_at_once() {
        let title = message(ONE, 0, &[4, u32::from_ne_bytes(*b"Art\0")]);
        let events = [opened(ONE), title, state(ONE, &[2])];
        assert_eq!(requests(&events), []);
        let hidden = [state(ONE, &[1])];
        assert_eq!(requests(&[&events[..], &hidden].concat()), [(ONE, 3)]);
        // It can be maximized as well, and it can happen again and again.
        let more = [
            state(ONE, &[0, 1]),
            state(ONE, &[0, 2]),
            state(ONE, &[0, 1]),
        ];
        assert_eq!(
            requests(&[&events[..], &more].concat()),
            [(ONE, 3), (ONE, 3)]
        );
    }

    #[test]
    fn it_comes_back_behind_the_window_that_was_used_last() {
        const THREE: u32 = 0xff00_0002;
        let events = [
            opened(ONE),
            opened(TWO),
            opened(THREE),
            state(ONE, &[]),
            state(TWO, &[2]),
            state(TWO, &[]),
            state(THREE, &[2]),
        ];
        let hidden = [state(THREE, &[1])];
        assert_eq!(
            requests(&[&events[..], &hidden].concat()),
            [(THREE, 3), (TWO, 4)]
        );
        // A closed window is no longer there for it.
        let closed = [message(TWO, 6, &[]), state(THREE, &[1])];
        assert_eq!(
            requests(&[&events[..], &closed].concat()),
            [(TWO, 7), (THREE, 3), (ONE, 4)]
        );
    }

    #[test]
    fn a_compositor_without_windows_or_with_odd_messages_does_no_harm() {
        for events in [
            vec![message(WINDOWS, 0, &[])],
            vec![message(DISPLAY, 0, &[REGISTRY, 0])],
            vec![opened(ONE), message(ONE, 4, &[])],
            vec![vec![1, 2, 3]],
        ] {
            assert_eq!(requests(&events), []);
        }
    }
}

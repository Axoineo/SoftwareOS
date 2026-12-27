// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! Answers the start screen's network requests as root. systemd starts one of these for each
//! connection to a socket that only the live user can open.
//!
//! A request is one line: `state`, `search`, `cable`, `join NETWORK`, `off` or `close`. The password
//! of a protected network follows on a second line. Everything else is refused, and no part of a
//! request becomes a command, an option or a path that has not been checked.
#![forbid(unsafe_code)]

use std::fs::{self, File, OpenOptions, Permissions};
use std::io::{self, BufRead, Read, Write};
use std::os::fd::AsFd;
use std::os::unix::fs::{OpenOptionsExt, PermissionsExt, symlink};
use std::os::unix::net::UnixStream;
use std::path::Path;
use std::process::{Command, Output, Stdio};
use std::thread::sleep;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

const CARDS: &str = "/sys/class/net";
/// iwd's folder in memory with a file for each network. Only root can read these files.
const PASSWORDS: &str = "/run/iwd";
/// The settings that give a cable an address, and the place where they replace those that only show
/// whether one is plugged in. The link exists only while a person uses the cable.
const CABLE: [&str; 2] = [
    "/usr/lib/softwareos/cable.network",
    "/run/systemd/network/50-softwareos-cable.network",
];
const IWD: &str = "net.connman.iwd";
const ADDRESSES: [&str; 2] = ["systemd-networkd.service", "systemd-resolved.service"];
/// Everything that a connection starts. The sockets would start their service again.
const RUNNING: [&str; 9] = [
    "iwd.service",
    "systemd-networkd.socket",
    "systemd-networkd-varlink.socket",
    "systemd-networkd-varlink-metrics.socket",
    "systemd-networkd-resolve-hook.socket",
    "systemd-networkd.service",
    "systemd-resolved-varlink.socket",
    "systemd-resolved-monitor.socket",
    "systemd-resolved.service",
];

/// Why a request failed. The start screen has a sentence for each of these words.
type Reason = &'static str;

#[derive(Debug, PartialEq, Eq)]
enum Request {
    State,
    Search,
    Cable,
    Join(Network, String),
    /// End the connection.
    Off,
    /// The person leaves the page: stop whatever the connection does not need.
    Close,
}

/// A Wi-Fi network as iwd names it: the bytes of its name and the kind of protection.
#[derive(Clone, Debug, PartialEq, Eq)]
struct Network {
    name: Vec<u8>,
    kind: String,
}

impl Network {
    /// Read the last part of iwd's object path, such as `4c616220_psk`.
    fn parse(id: &str) -> Option<Self> {
        let (hex, kind) = id.split_once('_')?;
        let digit = |c: &u8| c.is_ascii_digit() || (b'a'..=b'f').contains(c);
        let valid = hex.len().is_multiple_of(2)
            && (2..=64).contains(&hex.len())
            && hex.as_bytes().iter().all(digit)
            && ["open", "psk", "8021x", "wep"].contains(&kind);
        let byte = |pair: &[u8]| u8::from_str_radix(std::str::from_utf8(pair).ok()?, 16).ok();
        Some(Self {
            name: hex.as_bytes().chunks(2).map(byte).collect::<Option<_>>()?,
            kind: kind.to_owned(),
        })
        .filter(|_| valid)
    }

    fn id(&self) -> String {
        format!("{}_{}", hex(&self.name), self.kind)
    }

    /// The file name that iwd.network(5) gives this network. It never has a dot or a slash.
    fn file(&self) -> String {
        let plain = |c: &u8| c.is_ascii_alphanumeric() || b" _-".contains(c);
        let name = if self.name.iter().all(plain) {
            String::from_utf8_lossy(&self.name).into_owned()
        } else {
            format!("={}", hex(&self.name))
        };
        format!("{name}.{}", self.kind)
    }
}

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|byte| format!("{byte:02x}")).collect()
}

/// A password that WPA allows
fn valid(password: &str) -> bool {
    (8..=63).contains(&password.len()) && password.bytes().all(|c| (b' '..=b'~').contains(&c))
}

fn request(input: impl Read) -> Result<Request, Reason> {
    let mut lines = io::BufReader::new(input.take(256)).lines();
    let mut line = || lines.next().and_then(io::Result::ok).ok_or("request");
    let first = line()?;
    Ok(match first.split_once(' ') {
        None if first == "state" => Request::State,
        None if first == "search" => Request::Search,
        None if first == "cable" => Request::Cable,
        None if first == "off" => Request::Off,
        None if first == "close" => Request::Close,
        Some(("join", id)) => {
            let network = Network::parse(id).ok_or("request")?;
            let password = match &*network.kind {
                "open" => String::new(),
                "psk" => line()?,
                _ => return Err("unsupported"),
            };
            if network.kind == "psk" && !valid(&password) {
                return Err("password");
            }
            Request::Join(network, password)
        }
        _ => return Err("request"),
    })
}

/// A network card with a cable or with Wi-Fi
#[derive(Debug, PartialEq, Eq)]
struct Card {
    name: String,
    /// The numbers of the radio and of the card, which make up iwd's object path
    radio: Option<String>,
    /// Whether something answers at the other end of the cable. A card that is off cannot tell.
    signal: bool,
    blocked: bool,
}

/// Every real card. Tunnels and the loopback have no device behind them.
fn cards(folder: &Path) -> Vec<Card> {
    let entries = fs::read_dir(folder).into_iter().flatten().flatten();
    let mut cards: Vec<_> = entries
        .filter_map(|entry| {
            let path = entry.path();
            let read = |name: &str| fs::read_to_string(path.join(name)).unwrap_or_default();
            if !path.join("device").exists() || read("type").trim() != "1" {
                return None;
            }
            let radio = path.join("phy80211");
            let switches = fs::read_dir(&radio).into_iter().flatten().flatten();
            let on = |file: &Path| fs::read_to_string(file).is_ok_and(|text| text.trim() == "1");
            Some(Card {
                name: entry.file_name().into_string().ok()?,
                radio: radio.exists().then(|| {
                    let (radio, card) = (read("phy80211/index"), read("ifindex"));
                    format!("/net/connman/iwd/{}/{}", radio.trim(), card.trim())
                }),
                signal: read("carrier").trim() == "1",
                blocked: switches
                    .filter(|entry| entry.file_name().as_encoded_bytes().starts_with(b"rfkill"))
                    .any(|entry| on(&entry.path().join("soft")) || on(&entry.path().join("hard"))),
            })
        })
        .collect();
    cards.sort_by(|a, b| a.name.cmp(&b.name));
    cards
}

/// Each program is named where it is used, and nothing from a request chooses it.
fn run(mut program: Command, args: &[&str]) -> io::Result<Output> {
    program
        .env_clear()
        .env("LC_ALL", "C")
        .args(args)
        .stdin(Stdio::null())
        .output()
}

fn text(program: Command, args: &[&str]) -> String {
    run(program, args).map_or_else(
        |_| String::new(),
        |out| String::from_utf8_lossy(&out.stdout).into_owned(),
    )
}

fn systemctl(action: &str, units: &[&str]) -> Result<(), Reason> {
    let args = [&[action, "--quiet"], units].concat();
    let done = run(Command::new("/usr/bin/systemctl"), &args).is_ok_and(|out| out.status.success());
    done.then_some(()).ok_or("service")
}

fn active(unit: &str) -> bool {
    systemctl("is-active", &[unit]).is_ok()
}

fn networkctl(args: &[&str]) -> String {
    let fixed = ["--no-legend", "--no-pager", "--no-ask-password"];
    text(
        Command::new("/usr/bin/networkctl"),
        &[&fixed, args].concat(),
    )
}

/// Ask iwd. Its answers name their type first, such as `s "connected"`.
fn iwd(verb: &str, path: &str, rest: &[&str]) -> io::Result<Output> {
    let fixed = [
        "--system",
        "--auto-start=no",
        "--timeout=30",
        verb,
        IWD,
        path,
    ];
    run(Command::new("/usr/bin/busctl"), &[&fixed, rest].concat())
}

fn station(path: &str, property: &str) -> String {
    iwd("get-property", path, &["net.connman.iwd.Station", property])
        .map_or_else(|_| String::new(), |out| last_word(&out.stdout))
}

fn last_word(answer: &[u8]) -> String {
    let answer = String::from_utf8_lossy(answer);
    let word = answer.split_whitespace().last().unwrap_or_default();
    word.trim_matches('"').to_owned()
}

/// The networks in iwd's order, the best one first: `a(on) 2 "/.../4c6162_psk" -4300 ...`
fn networks(answer: &str) -> Vec<(Network, i32)> {
    let words: Vec<_> = answer.split_whitespace().skip(2).collect();
    words
        .chunks_exact(2)
        .filter_map(|pair| {
            let id = pair[0].trim_matches('"').rsplit('/').next()?;
            Some((Network::parse(id)?, pair[1].parse::<i32>().ok()? / 100))
        })
        .collect()
}

/// Whether the person has canceled the request. The start screen closes its end then.
fn canceled() -> bool {
    let Ok(input) = io::stdin().as_fd().try_clone_to_owned() else {
        return true;
    };
    let mut person = UnixStream::from(input);
    person.set_nonblocking(true).is_err() || matches!(person.read(&mut [0]), Ok(0))
}

/// Ask again until something is true, the time is over or the person cancels.
fn wait(seconds: u64, mut done: impl FnMut() -> bool) -> bool {
    let end = Instant::now() + Duration::from_secs(seconds);
    loop {
        if done() {
            return true;
        }
        if Instant::now() >= end || canceled() {
            return false;
        }
        sleep(Duration::from_millis(200));
    }
}

/// Whether a card has an address that reaches further than the next device.
fn has_address(name: &str) -> bool {
    // Number, name, type, state and setup of one card
    networkctl(&["list", name]).split_whitespace().nth(3) == Some("routable")
}

fn say(line: &str) {
    // The person may have left the screen. The request still has to end in a known state.
    let mut out = io::stdout();
    let _ = writeln!(out, "{line}").and_then(|()| out.flush());
}

/// The cards for a cable
fn sockets() -> impl Iterator<Item = Card> {
    let cards = cards(Path::new(CARDS)).into_iter();
    cards.filter(|card| card.radio.is_none())
}

/// Whether a person has chosen the cable. It can be unplugged for a while.
fn uses_cable() -> bool {
    fs::symlink_metadata(CABLE[1]).is_ok()
}

/// Whether a person has connected to a Wi-Fi network. Its router can be off for a while.
fn uses_wifi(folder: &Path) -> bool {
    let mut files = fs::read_dir(folder).into_iter().flatten().flatten();
    files.any(|file| {
        let name = file.file_name();
        [".open", ".psk"]
            .iter()
            .any(|kind| name.as_encoded_bytes().ends_with(kind.as_bytes()))
    })
}

fn cable_connected() -> bool {
    sockets().any(|card| card.signal && has_address(&card.name)) && active(ADDRESSES[0])
}

fn state() {
    let (served, wireless) = (active(ADDRESSES[0]), active(RUNNING[0]));
    let mut waits = uses_cable() || uses_wifi(Path::new(PASSWORDS));
    for card in cards(Path::new(CARDS)) {
        let connected = served && card.signal && has_address(&card.name);
        waits &= !connected;
        let Some(path) = &card.radio else {
            if card.signal {
                let state = if connected { "connected" } else { "ready" };
                say(&format!("cable {state}"));
            }
            continue;
        };
        if card.blocked {
            say("wifi blocked");
            continue;
        }
        say(&format!("wifi {}", if wireless { "on" } else { "off" }));
        if !wireless {
            continue;
        }
        let current = station(path, "ConnectedNetwork");
        let current = current.rsplit('/').next().unwrap_or_default();
        let found = iwd(
            "call",
            path,
            &["net.connman.iwd.Station", "GetOrderedNetworks"],
        )
        .map_or_else(
            |_| Vec::new(),
            |out| networks(&String::from_utf8_lossy(&out.stdout)),
        );
        for (network, signal) in found {
            let id = network.id();
            let mark = if connected && id == current {
                " connected"
            } else {
                ""
            };
            say(&format!("network {id} {signal}{mark}"));
        }
    }
    if waits {
        say("waits");
    }
}

fn radio() -> Result<Card, Reason> {
    let mut found = cards(Path::new(CARDS)).into_iter();
    let card = found.find(|card| card.radio.is_some()).ok_or("no-card")?;
    if card.blocked {
        Err("blocked")
    } else {
        Ok(card)
    }
}

/// Start iwd and return the path of its station.
fn wireless() -> Result<String, Reason> {
    radio()?;
    systemctl("start", &RUNNING[..1])?;
    let mut path = String::new();
    let ready = wait(10, || {
        path = radio().ok().and_then(|card| card.radio).unwrap_or_default();
        !path.is_empty() && !station(&path, "State").is_empty()
    });
    ready.then_some(path).ok_or("service")
}

fn search() -> Result<(), Reason> {
    // systemd-networkd switches the cards on. Such a card gets no address and sends nothing, but
    // it shows whether a cable is plugged in.
    let woken = !active(ADDRESSES[0]);
    systemctl("start", &ADDRESSES[..1])?;
    let start = Instant::now();
    if radio().is_ok() {
        let path = wireless()?;
        // An error means that iwd searches already.
        let _ = iwd("call", &path, &["net.connman.iwd.Station", "Scan"]);
        wait(15, || station(&path, "Scanning") == "false");
    }
    if woken {
        // A card and the other end of its cable need up to four seconds to find each other.
        let rest = 5_u64.saturating_sub(start.elapsed().as_secs());
        wait(rest, || sockets().all(|card| card.signal));
    }
    Ok(())
}

/// End the use of the cable. The card stays on.
fn unplug() {
    if fs::remove_file(CABLE[1]).is_ok() {
        networkctl(&["reload"]);
    }
}

fn cable() -> Result<(), Reason> {
    if sockets().next().is_none() {
        return Err("no-card");
    }
    systemctl("start", &ADDRESSES)?;
    if !wait(5, || sockets().any(|card| card.signal)) {
        return Err("no-cable");
    }
    let _ = fs::remove_file(CABLE[1]);
    symlink(CABLE[0], CABLE[1]).map_err(|_| "service")?;
    networkctl(&["reload"]);
    if !wait(20, cable_connected) {
        return Err("no-address");
    }
    // One connection at a time, so nobody has to guess which one is in use.
    if active(RUNNING[0]) {
        systemctl("stop", &RUNNING[..1])?;
    }
    forget();
    Ok(())
}

/// Put the password where iwd looks for it. No other program sees it.
fn remember(folder: &Path, network: &Network, password: &str) -> io::Result<()> {
    let (target, draft) = (folder.join(network.file()), folder.join(".softwareos"));
    let _ = fs::remove_file(&draft);
    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&draft)?;
    file.set_permissions(Permissions::from_mode(0o600))?;
    // iwd.network(5) gives the backslash a meaning, and cuts spaces at the start.
    let value = password.replace('\\', "\\\\").replace(' ', "\\s");
    file.write_all(format!("[Security]\nPassphrase={value}\n").as_bytes())?;
    fs::rename(draft, target)
}

fn forget() {
    for entry in fs::read_dir(PASSWORDS).into_iter().flatten().flatten() {
        if entry.file_type().is_ok_and(|kind| kind.is_file()) {
            let _ = fs::remove_file(entry.path());
        }
    }
}

/// Why iwd could not join. D-Bus only says "Operation failed", so read the events that iwd logs:
/// `event: connect-failed, reason: 15` if iwd gave up, or `event: disconnect-info, reason: 2` if
/// the router hung up.
fn refusal(log: &str) -> Reason {
    // IEEE 802.11 gives these numbers to a key exchange that failed. With WPA3 it is a status.
    let wrong = [
        "reason: 2",
        "reason: 14",
        "reason: 15",
        "reason: 23",
        "status: 15",
    ];
    let events = ["event: connect-failed, ", "event: disconnect-info, "];
    let mut ends = log
        .lines()
        .filter_map(|line| events.iter().find_map(|event| line.strip_prefix(event)));
    if ends.any(|end| wrong.contains(&end)) {
        "password"
    } else {
        "refused"
    }
}

fn join(network: &Network, password: &str) -> Result<(), Reason> {
    let path = wireless()?;
    systemctl("start", &ADDRESSES)?;
    // Only the network in use has its password here.
    forget();
    if network.kind == "psk" && remember(Path::new(PASSWORDS), network, password).is_err() {
        return Err("service");
    }
    let since = SystemTime::now().duration_since(UNIX_EPOCH);
    let since = format!("--since=@{}", since.map_or(0, |time| time.as_secs()));
    let target = format!("{path}/{}", network.id());
    let connect = || {
        let answer = iwd("call", &target, &["net.connman.iwd.Network", "Connect"]);
        answer.map_err(|_| "service")
    };
    let mut answer = connect()?;
    if String::from_utf8_lossy(&answer.stderr).contains("No Agent registered") {
        // After a refused password iwd wants to ask for the next one, once. Then it reads the file.
        answer = connect()?;
    }
    if !answer.status.success() {
        eprintln!("{}", String::from_utf8_lossy(&answer.stderr).trim());
        let _ = run(Command::new("/usr/bin/journalctl"), &["--sync"]);
        let log = ["--quiet", "--unit=iwd", "--output=cat", &since];
        return Err(refusal(&text(Command::new("/usr/bin/journalctl"), &log)));
    }
    let name = radio()?.name;
    if !wait(20, || has_address(&name)) {
        return Err("no-address");
    }
    unplug(); // One connection at a time
    Ok(())
}

/// After a failure neither the network nor its password stays.
fn leave() {
    if let Some(path) = radio().ok().and_then(|card| card.radio) {
        let _ = iwd("call", &path, &["net.connman.iwd.Station", "Disconnect"]);
    }
    forget();
}

fn off() -> Result<(), Reason> {
    unplug();
    for card in sockets() {
        networkctl(&["down", &card.name]);
    }
    let stopped = systemctl("stop", &RUNNING);
    forget();
    stopped
}

/// A connection that the person has made stays until they end it, also while it waits for its
/// cable or its router.
fn close() -> Result<(), Reason> {
    if uses_cable() {
        systemctl("stop", &RUNNING[..1])
    } else if uses_wifi(Path::new(PASSWORDS)) {
        Ok(())
    } else {
        off()
    }
}

/// Do what the person asked for, then describe what is true now, also after a failure.
fn answer(request: Request) -> Result<(), Reason> {
    if request == Request::Off {
        // This ends a connection that iwd is still making, so nobody waits for the lock.
        systemctl("stop", &RUNNING[..1])?;
    }
    // One request at a time. Else a canceled one could still start what `off` has stopped.
    let folder = File::open(PASSWORDS).map_err(|_| "service")?;
    folder.lock().map_err(|_| "service")?;
    let connects = matches!(request, Request::Cable | Request::Join(..));
    let stops = matches!(request, Request::Off | Request::Close);
    let result = match request {
        _ if !stops && canceled() => Err("canceled"),
        Request::State => Ok(()),
        Request::Search => search(),
        Request::Cable => cable().inspect_err(|_| unplug()),
        Request::Join(network, password) => join(&network, &password).inspect_err(|_| leave()),
        Request::Off => off(),
        Request::Close => close(),
    };
    if connects && canceled() {
        return off();
    }
    state();
    result
}

fn main() {
    match request(io::stdin()).and_then(answer) {
        Ok(()) => say("done"),
        Err(reason) => say(&format!("failed {reason}")),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn read(text: &str) -> Result<Request, Reason> {
        request(text.as_bytes())
    }

    fn network(id: &str) -> Network {
        Network::parse(id).unwrap()
    }

    #[test]
    fn takes_only_the_fixed_requests() {
        assert_eq!(read("state\n"), Ok(Request::State));
        assert_eq!(read("off\nstate\n"), Ok(Request::Off));
        assert_eq!(read("close\n"), Ok(Request::Close));
        let lab = network("4c6162_psk");
        assert_eq!(
            read("join 4c6162_psk\n two  words \n"),
            Ok(Request::Join(lab, " two  words ".into()))
        );
        let open = Request::Join(network("4c6162_open"), String::new());
        assert_eq!(read("join 4c6162_open\n"), Ok(open));
        for bad in [
            "",
            "\n",
            "State\n",
            "state now\n",
            "cable eth0\n",
            "join\n",
            "join \n",
            "join 4c6162\n",
            "join ../../etc_psk\n12345678\n",
            "join 4C_psk\n12345678\n",
            "join 4c616_psk\n12345678\n",
            "join _psk\n12345678\n",
            "join 4c_wpa\n12345678\n",
            "join 4c_psk\n",
            "systemctl start sshd\n",
        ] {
            assert_eq!(read(bad), Err("request"), "{bad:?}");
        }
        let long = format!("join {}_psk\n12345678\n", "4c".repeat(33));
        assert_eq!(read(&long), Err("request"));
        assert_eq!(read("join 4c_8021x\n"), Err("unsupported"));
        for password in [
            "1234567",
            &"x".repeat(64),
            "tab\there",
            "\u{e4}\u{e4}\u{e4}\u{e4}\u{e4}",
        ] {
            let text = format!("join 4c_psk\n{password}\n");
            assert_eq!(read(&text), Err("password"), "{password:?}");
        }
    }

    #[test]
    fn names_the_file_as_iwd_does() {
        assert_eq!(network("4c61622d312032_psk").file(), "Lab-1 2.psk");
        assert_eq!(network("2e2e2f61_psk").file(), "=2e2e2f61.psk");
        assert_eq!(network("e0a498_open").file(), "=e0a498.open");
        assert_eq!(network("e0a498_open").id(), "e0a498_open");
    }

    #[test]
    fn stores_a_password_for_root_only() {
        let folder = std::env::temp_dir().join(format!("softwareos-net-{}", std::process::id()));
        fs::create_dir(&folder).unwrap();
        // iwd's own note about radio channels is not a network.
        fs::write(folder.join(".known_network.freq"), "").unwrap();
        assert!(!uses_wifi(&folder));
        let lab = network("4c6162_psk");
        for _ in 0..2 {
            remember(&folder, &lab, " a\\b c ").unwrap();
        }
        let file = folder.join("Lab.psk");
        let text = fs::read_to_string(&file).unwrap();
        assert_eq!(text, "[Security]\nPassphrase=\\sa\\\\b\\sc\\s\n");
        assert_eq!(file.metadata().unwrap().permissions().mode() & 0o777, 0o600);
        assert_eq!(fs::read_dir(&folder).unwrap().count(), 2);
        assert!(uses_wifi(&folder));
        fs::remove_dir_all(folder).unwrap();
    }

    #[test]
    fn reads_the_answers_of_iwd() {
        let answer = "a(on) 3 \"/net/connman/iwd/0/4/4c6162_psk\" -4300 \
                      \"/net/connman/iwd/0/4/43616665_open\" -7150 \"/net/connman/iwd/0/4/x\" 1\n";
        let found = networks(answer);
        assert_eq!(
            found,
            [
                (network("4c6162_psk"), -43),
                (network("43616665_open"), -71)
            ]
        );
        assert!(networks("a(on) 0\n").is_empty() && networks("").is_empty());
        assert_eq!(last_word(b"s \"connected\"\n"), "connected");
        assert_eq!(last_word(b"b false\n"), "false");
        assert_eq!(last_word(b""), "");
    }

    #[test]
    fn tells_a_wrong_password_from_a_silent_router() {
        let log = |end: &str| {
            refusal(&format!(
                "event: connect-info, ssid: reason: 15, bss: 02:00, signal: -30\n{end}\n\
                 event: state, old: connecting, new: disconnected\n"
            ))
        };
        assert_eq!(log("event: connect-failed, reason: 15"), "password");
        assert_eq!(log("event: connect-failed, status: 15"), "password");
        // Many routers hang up themselves, and iwd may add another event.
        assert_eq!(log("event: disconnect-info, reason: 2"), "password");
        let both = "event: disconnect-info, reason: 15\nevent: connect-timeout, reason: 1";
        assert_eq!(log(both), "password");
        assert_eq!(log("event: disconnect-info, reason: 3"), "refused");
        assert_eq!(log("event: connect-failed, reason: 25"), "refused");
        assert_eq!(log("event: connect-failed, status: 17"), "refused");
        assert_eq!(log("event: connect-timeout, reason: 2"), "refused");
        assert_eq!(log(""), "refused");
        assert_eq!(refusal(""), "refused");
    }

    #[test]
    fn finds_real_cards_and_their_switches() {
        let root = std::env::temp_dir().join(format!("softwareos-cards-{}", std::process::id()));
        let put = |name: &str, text: &str| {
            let path = root.join(name);
            fs::create_dir_all(path.parent().unwrap()).unwrap();
            fs::write(path, text).unwrap();
        };
        for (name, kind) in [
            ("lo", "772"),
            ("eno1", "1"),
            ("wlan0", "1"),
            ("tun0", "65534"),
        ] {
            put(&format!("{name}/type"), kind);
        }
        for name in ["eno1", "wlan0", "tun0"] {
            put(&format!("{name}/device/uevent"), "");
        }
        put("veth0/type", "1\n");
        put("eno1/carrier", "1\n");
        put("wlan0/ifindex", "7\n");
        put("wlan0/phy80211/index", "2\n");
        put("wlan0/phy80211/rfkill3/soft", "0\n");
        put("wlan0/phy80211/rfkill3/hard", "0\n");
        let found = cards(&root);
        let names: Vec<_> = found.iter().map(|card| &*card.name).collect();
        assert_eq!(names, ["eno1", "wlan0"]);
        assert!(found[0].signal && found[0].radio.is_none());
        assert_eq!(found[1].radio.as_deref(), Some("/net/connman/iwd/2/7"));
        assert!(!found[1].blocked);
        put("wlan0/phy80211/rfkill3/hard", "1\n");
        assert!(cards(&root)[1].blocked);
        assert!(cards(&root.join("none")).is_empty());
        fs::remove_dir_all(root).unwrap();
    }
}

// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! Asks for the password of this PC before the start screen opens. systemd runs it as root on
//! tty1, only if the system started from a disk. The first start chooses the password.
//!
//! The system itself never changes, so the state partition keeps the hash of the password and
//! every start gives it to the account again. The tools of the system make the hash and compare
//! it. The password reaches them through a pipe and is not stored anywhere.
#![forbid(unsafe_code)]

use softwareos_selector::secret::Secret;
use softwareos_selector::terminal::{self, Key, Keys, Page, Raw};
use std::fs::{self, File};
use std::io::{self, BufRead, Error, ErrorKind, Write};
use std::ops::RangeInclusive;
use std::path::Path;
use std::process::{Command, ExitStatus, Stdio};
use std::thread;
use std::time::Duration;

const FOLDER: &str = "/var/lib/softwareos";
const LENGTH: RangeInclusive<usize> = 8..=64;
/// After a wrong password, so that nobody can try many of them
const PAUSE: Duration = Duration::from_secs(2);
/// After so many wrong passwords the screen says what helps.
const TRIES: usize = 3;

const FIRST: &str = "SoftwareOS asks for it whenever this PC starts.";
const DIFFERENT: &str = "The two passwords are not the same. Choose one again.";
const WRONG: &str = "This password is not right. Try again.";
const FORGOTTEN: &str = "This password is not right. If you do not know it any more, start this PC \
                         from a stick with SoftwareOS and install it again. Your files can stay.";

/// The account and its hash as chpasswd and /etc/shadow write them. Anything else stops the
/// start, because a damaged file must not open the PC.
fn account(line: &str) -> io::Result<String> {
    let mut fields = line.trim_end_matches('\n').split(':');
    match (fields.next(), fields.next()) {
        (Some("live"), Some(hash))
            if hash.starts_with("$y$") && hash.bytes().all(|c| c.is_ascii_graphic()) =>
        {
            Ok(format!("live:{hash}\n"))
        }
        _ => Err(Error::other("the saved password is damaged")),
    }
}

fn run(program: &str, arguments: &[&str], input: &str) -> io::Result<ExitStatus> {
    let mut child = Command::new(format!("/usr/bin/{program}"))
        .args(arguments)
        .env_clear()
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .spawn()?;
    if let Some(mut stdin) = child.stdin.take() {
        stdin.write_all(input.as_bytes())?;
    }
    child.wait()
}

fn give(arguments: &[&str], account: &str) -> io::Result<()> {
    if run("chpasswd", arguments, account)?.success() {
        return Ok(());
    }
    Err(Error::other("the account cannot get its password"))
}

/// Whether it is the password of the account
fn is_right(password: &str) -> io::Result<bool> {
    let input = format!("{password}\0");
    match run("unix_chkpwd", &["live", "nonull"], &input)?.code() {
        Some(0) => Ok(true),
        // PAM_AUTH_ERR
        Some(7) => Ok(false),
        _ => Err(Error::other("the password cannot be checked")),
    }
}

/// Write the whole file before it gets its name, so that a power cut leaves none or all of it.
fn save(folder: &Path, account: &str) -> io::Result<()> {
    let new = folder.join("password.new");
    let mut file = File::create(&new)?;
    file.write_all(account.as_bytes())?;
    file.sync_all()?;
    fs::rename(&new, folder.join("password"))?;
    File::open(folder)?.sync_all()
}

fn page(size: (usize, usize), secret: &Secret, question: &str, message: &str, back: bool) -> Page {
    let mut page = Page::new(size, "Sign in");
    page.message(message);
    let next = secret.ready(&LENGTH).map(|_| ("Enter", "Continue"));
    page.steps(back.then_some(("Esc", "Back")), next, &[]);
    secret.draw(&mut page, question, &LENGTH);
    page
}

/// Ask for a password. Nothing comes back if a person went back.
fn ask(
    keys: &mut Keys<impl BufRead>,
    out: &mut impl Write,
    question: &str,
    message: &str,
    back: bool,
) -> io::Result<Option<String>> {
    let mut secret = Secret::default();
    loop {
        let show = || page(terminal::size(), &secret, question, message, back).show(out);
        match keys.ask(show)? {
            None => return Err(ErrorKind::UnexpectedEof.into()),
            Some(Key::Escape) if back => return Ok(None),
            Some(Key::Enter) => {
                if let Some(password) = secret.ready(&LENGTH) {
                    return Ok(Some(password.into()));
                }
            }
            Some(key) => secret.press(key, &LENGTH),
        }
    }
}

fn choose(keys: &mut Keys<impl BufRead>, out: &mut impl Write) -> io::Result<String> {
    let mut message = FIRST;
    loop {
        let Some(password) = ask(keys, out, "Choose a password for this PC", message, false)?
        else {
            continue;
        };
        message = match ask(keys, out, "Type the same password again", FIRST, true)? {
            Some(again) if again == password => return Ok(password),
            Some(_) => DIFFERENT,
            None => FIRST,
        };
    }
}

fn sign_in(keys: &mut Keys<impl BufRead>, out: &mut impl Write) -> io::Result<()> {
    let mut message = "";
    for wrong in 1.. {
        if let Some(password) = ask(keys, out, "Type your password", message, false)? {
            if is_right(&password)? {
                break;
            }
            thread::sleep(PAUSE);
            keys.forget()?;
            message = if wrong < TRIES { WRONG } else { FORGOTTEN };
        }
    }
    Ok(())
}

fn main() -> io::Result<()> {
    if fs::read_link("/proc/self/fd/0")? != Path::new("/dev/tty1") {
        return Err(Error::other("only for the first console"));
    }
    let folder = Path::new(FOLDER);
    let saved = match fs::read_to_string(folder.join("password")) {
        Ok(text) => Some(account(&text)?),
        Err(error) if error.kind() == ErrorKind::NotFound => None,
        Err(error) => return Err(error),
    };
    let _raw = Raw::new()?;
    let mut keys = Keys::new(io::stdin().lock());
    let mut out = io::stdout().lock();
    keys.forget()?;
    if let Some(account) = saved {
        give(&["--encrypted"], &account)?;
        return sign_in(&mut keys, &mut out);
    }
    let password = choose(&mut keys, &mut out)?;
    give(
        &["--crypt-method", "YESCRYPT"],
        &format!("live:{password}\n"),
    )?;
    let shadow = fs::read_to_string("/etc/shadow")?;
    let line = shadow.lines().find(|line| line.starts_with("live:"));
    save(folder, &account(line.unwrap_or_default())?)
}

#[cfg(test)]
mod tests {
    use super::*;

    const HASH: &str = "$y$j9T$F5Jx5fExrKuPp53xLKQ..1$X3DX6M94c7o.9agCG9G317fhZg9SqC.5i5rd.RhAtQ7";

    #[test]
    fn a_damaged_file_does_not_open_the_pc() {
        let line = format!("live:{HASH}\n");
        assert_eq!(account(&line).unwrap(), line);
        // The line of /etc/shadow has more fields.
        let shadow = format!("live:{HASH}:20814:0:99999:7:::");
        assert_eq!(account(&shadow).unwrap(), line);
        let odd = [
            String::new(),
            "live:\n".into(),
            "live:!\n".into(),
            "live::20814\n".into(),
            format!("root:{HASH}\n"),
            format!("live:{HASH} x\n"),
            format!("live:{HASH}\nroot:{HASH}\n"),
        ];
        for text in odd {
            assert!(account(&text).is_err(), "{text:?}");
        }
    }

    #[test]
    fn the_file_is_complete_or_missing() {
        let folder = std::env::temp_dir().join(format!("softwareos-in-{}", std::process::id()));
        fs::create_dir_all(&folder).unwrap();
        // A power cut left a part of it.
        fs::write(
            folder.join("password.new"),
            "live:$y$j9T$F5Jx5fExrKuPp53xLKQ..1$X3",
        )
        .unwrap();
        for text in ["live:first\n", "live:second\n"] {
            save(&folder, text).unwrap();
            assert_eq!(fs::read_to_string(folder.join("password")).unwrap(), text);
        }
        assert_eq!(fs::read_dir(&folder).unwrap().count(), 1);
        fs::remove_dir_all(folder).unwrap();
    }

    #[test]
    fn enter_works_only_with_a_whole_password() {
        let mut secret = Secret::default();
        let size = (25, 80);
        for letter in "secret1".chars() {
            secret.press(Key::Char(letter), &LENGTH);
        }
        let text = page(size, &secret, "Type your password", WRONG, false).plain();
        assert!(text.contains("*******") && !text.contains("secret1"));
        assert!(text.contains("8 to 64 characters") && text.contains("not right"));
        assert!(!text.contains("Enter") && !text.contains("Esc"));
        secret.press(Key::Char('2'), &LENGTH);
        let text = page(size, &secret, "Type your password", FORGOTTEN, true).plain();
        assert!(text.contains("Enter Continue") && text.contains("Esc Back"));
        assert!(text.contains("Your files can stay."), "{text}");
    }
}

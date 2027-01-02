// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! The software that Flatpak has installed for the live user, and the fixed commands that read
//! and change it. An application is only ever named by an ID with the form that Flatpak allows.

use std::env;
use std::ffi::OsStr;
use std::fs::{self, DirEntry};
use std::io::{self, Error, ErrorKind};
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};
use std::time::{Duration, SystemTime};

/// Loads the list of software, see tools/flathub.py
const LOADER: &str = "/usr/lib/softwareos/flathub.py";
/// Flatpak refuses to use the last 500 MB of a disk, see min-free-space-size in its repository.
/// Parts that arrive before they are unpacked need some more.
const RESERVE: u64 = 600_000_000;
/// What an application needs to run next to software that is stored in memory
const MEMORY: u64 = 1 << 30;
const DAY: Duration = Duration::from_secs(24 * 60 * 60);

/// Whether this image can load software.
pub fn available() -> bool {
    Path::new(LOADER).exists() && Path::new("/usr/bin/flatpak").exists()
}

/// Three or more names with dots between them, such as org.gimp.GIMP. No option of a program
/// and no path has this form.
pub fn is_id(text: &str) -> bool {
    let name = |part: &str| {
        part.starts_with(|c: char| c.is_ascii_alphabetic() || c == '_')
            && part
                .bytes()
                .all(|c| c.is_ascii_alphanumeric() || matches!(c, b'_' | b'-'))
    };
    text.len() <= 255 && text.split('.').count() >= 3 && text.split('.').all(name)
}

/// The full name of an application on Flathub
fn reference(id: &str) -> io::Result<String> {
    if !is_id(id) {
        return Err(Error::other("not the ID of an application"));
    }
    Ok(format!("app/{id}/x86_64/stable"))
}

/// An application that is installed, or will be
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Installed {
    pub id: String,
    pub name: String,
    pub version: String,
}

fn read_installed(text: &str) -> Vec<Installed> {
    let entry = |line: &str| {
        let mut fields = line.split('\t').map(str::trim);
        let id = fields.next().filter(|id| is_id(id))?;
        let name = fields.next().filter(|name| !name.is_empty());
        Some(Installed {
            id: id.into(),
            name: name.or(id.rsplit('.').next())?.into(),
            version: fields.next().unwrap_or_default().into(),
        })
    };
    let mut found: Vec<_> = text.lines().filter_map(entry).collect();
    found.sort_by_cached_key(|item| (item.name.to_lowercase(), item.id.clone()));
    found
}

/// Whether the system runs from a stick and keeps every change in memory.
fn in_memory(options: &str) -> bool {
    let has = |name: &str| {
        options
            .split_whitespace()
            .any(|word| word.starts_with(name))
    };
    has("softwareos.medium=") && !has("softwareos.changes=")
}

/// One value of /proc/meminfo in bytes
fn memory(text: &str, name: &str) -> Option<u64> {
    let line = text.lines().find_map(|line| line.strip_prefix(name))?;
    let kib: u64 = line
        .trim_start_matches(':')
        .split_whitespace()
        .next()?
        .parse()
        .ok()?;
    Some(kib * 1024)
}

/// What a folder contains, or nothing if there is no such folder
fn entries(folder: &Path) -> io::Result<Vec<DirEntry>> {
    match fs::read_dir(folder) {
        Err(error) if error.kind() == ErrorKind::NotFound => Ok(Vec::new()),
        entries => entries?.collect(),
    }
}

/// Bytes on disk that a file or a folder takes with everything in it
fn taken(path: &Path) -> u64 {
    let Ok(file) = fs::symlink_metadata(path) else {
        return 0;
    };
    let inside = match file.is_dir() {
        true => entries(path).unwrap_or_default(),
        false => Vec::new(),
    };
    file.blocks() * 512 + inside.iter().map(|entry| taken(&entry.path())).sum::<u64>()
}

/// The software of one person
/// How an application wants to be started from a menu
#[derive(Debug, Default, PartialEq, Eq)]
pub struct Start {
    /// The program in its sandbox, as an option of `flatpak run`
    pub command: Option<String>,
    pub words: Vec<String>,
    /// It has no window and needs a terminal, such as Vim.
    pub terminal: bool,
}

/// The words of a line in a desktop file. Quotes hold a word with spaces together.
fn words(line: &str) -> Vec<String> {
    let mut words = Vec::new();
    let mut word: Option<String> = None;
    let (mut quoted, mut letters) = (false, line.chars());
    while let Some(letter) = letters.next() {
        match letter {
            '"' => {
                quoted = !quoted;
                word.get_or_insert_default();
            }
            '\\' if quoted => word.get_or_insert_default().extend(letters.next()),
            ' ' if !quoted => words.extend(word.take()),
            _ => word.get_or_insert_default().push(letter),
        }
    }
    words.extend(word);
    words
}

/// Read the line that Flatpak has written into the application's desktop file. Only what the
/// application itself gets is taken from it, and no other option of Flatpak.
fn read_start(text: &str, id: &str) -> Start {
    let line = text.lines().find_map(|line| line.strip_prefix("Exec="));
    let mut all = words(line.unwrap_or_default()).into_iter();
    let options: Vec<_> = all.by_ref().take_while(|word| word != id).collect();
    let command = options.into_iter().find(|w| w.starts_with("--command="));
    // Places for files that a person opens, such as "@@u %U @@"
    let is_place = |word: &str| word.starts_with("@@") || word.len() == 2 && word.starts_with('%');
    let words = all.filter(|word| !is_place(word));
    // Other parts of the file describe more ways to start it, such as a new window.
    let mut main = (text.lines().map(str::trim))
        .skip_while(|line| *line != "[Desktop Entry]")
        .skip(1)
        .take_while(|line| !line.starts_with('['));
    let terminal = main.any(|line| {
        line.split_once('=')
            .is_some_and(|(key, value)| key.trim() == "Terminal" && value.trim() == "true")
    });
    Start {
        terminal,
        command,
        words: words.map(|word| word.replace("%%", "%")).collect(),
    }
}

pub struct Store {
    home: PathBuf,
}

impl Store {
    pub fn new(home: &Path) -> Self {
        Self { home: home.into() }
    }

    fn installation(&self) -> PathBuf {
        self.home.join(".local/share/flatpak")
    }

    /// A file that belongs to the list of software
    fn file(&self, name: &str) -> PathBuf {
        self.home.join(".local/share/softwareos").join(name)
    }

    fn prepare<'a>(&self, command: &'a mut Command) -> &'a mut Command {
        command
            .env_clear()
            .env("HOME", &self.home)
            .env("PATH", "/usr/bin")
            .env("LANG", "C.UTF-8")
            .envs(env::var_os("XDG_RUNTIME_DIR").map(|folder| ("XDG_RUNTIME_DIR", folder)))
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
    }

    fn flatpak(&self, arguments: &[&str]) -> Command {
        let mut command = Command::new("/usr/bin/flatpak");
        self.prepare(&mut command).arg("--user").args(arguments);
        command
    }

    fn run(&self, arguments: &[&str]) -> io::Result<Output> {
        let output = self.flatpak(arguments).output()?;
        if !output.status.success() {
            let text = String::from_utf8_lossy(&output.stderr);
            return Err(Error::other(reason(&text)));
        }
        Ok(output)
    }

    /// Load the list again. It prints one percentage per line.
    pub fn loader(&self) -> Command {
        let mut command = Command::new("/usr/bin/python3");
        self.prepare(&mut command).args(["-IB", LOADER]);
        command
    }

    pub fn list(&self) -> io::Result<String> {
        fs::read_to_string(self.file("software"))
    }

    /// Whether the list was loaded within the last day.
    pub fn is_fresh(&self) -> bool {
        let changed = fs::metadata(self.file("software")).and_then(|file| file.modified());
        changed.is_ok_and(|time| {
            SystemTime::now()
                .duration_since(time)
                .is_ok_and(|age| age < DAY)
        })
    }

    /// Every application that Flatpak has installed, by name
    pub fn installed(&self) -> io::Result<Vec<Installed>> {
        // Without this folder there is none, and the start does not wait for Flatpak.
        if !self.installation().join("app").is_dir() {
            return Ok(Vec::new());
        }
        let output = self.run(&["list", "--app", "--columns=application,name,version"])?;
        Ok(read_installed(&String::from_utf8_lossy(&output.stdout)))
    }

    /// Without a desktop file the application starts as its sandbox says.
    pub fn start(&self, id: &str) -> Start {
        let file = format!("exports/share/applications/{id}.desktop");
        let text = fs::read_to_string(self.installation().join(file));
        read_start(&text.unwrap_or_default(), id)
    }

    pub fn is_installed(&self, id: &str) -> bool {
        is_id(id) && self.has(&format!("app/{id}/current"))
    }

    /// Whether a shared library is installed, such as org.gnome.Platform/x86_64/51.
    pub fn has_library(&self, name: &str) -> bool {
        self.has(&format!("runtime/{name}"))
    }

    fn has(&self, name: &str) -> bool {
        self.installation()
            .join(name)
            .join("active/metadata")
            .is_file()
    }

    pub fn primary(&self) -> Option<String> {
        let id = fs::read_to_string(self.file("primary")).ok()?;
        self.is_installed(&id).then_some(id)
    }

    pub fn set_primary(&self, id: &str) -> io::Result<()> {
        reference(id)?;
        let new = self.file("primary.new");
        fs::create_dir_all(self.file(""))?;
        fs::write(&new, id)?;
        fs::rename(new, self.file("primary"))
    }

    pub fn install(&self, id: &str) -> io::Result<Command> {
        let mut command = self.flatpak(&["install", "--assumeyes", "flathub"]);
        command.arg(reference(id)?);
        Ok(command)
    }

    /// Remove an application. What it saved stays.
    pub fn remove(&self, id: &str) -> io::Result<()> {
        let id = reference(id)?;
        self.run(&["uninstall", "--assumeyes", "--noninteractive", &id])
            .map(drop)
    }

    /// Remove what no installed application needs: parts of a stopped download and libraries.
    pub fn clean(&self) -> io::Result<()> {
        if !self.installation().is_dir() {
            return Ok(());
        }
        self.drop_parts()?;
        self.run(&["uninstall", "--unused", "--assumeyes", "--noninteractive"])
            .map(drop)
    }

    /// The parts of a stopped download. OSTree keeps them to go on from there.
    fn parts(&self) -> io::Result<Vec<DirEntry>> {
        let mut parts = entries(&self.installation().join("repo/tmp"))?;
        let is_part = |name: &OsStr| name.as_encoded_bytes().starts_with(b"staging-");
        parts.retain(|entry| is_part(&entry.file_name()));
        Ok(parts)
    }

    pub fn drop_parts(&self) -> io::Result<()> {
        for part in self.parts()? {
            if part.file_type()?.is_dir() {
                fs::remove_dir_all(part.path())?;
            } else {
                fs::remove_file(part.path())?;
            }
        }
        Ok(())
    }

    /// Whether software is gone after the PC turns off.
    pub fn in_memory(&self) -> bool {
        fs::read_to_string("/proc/cmdline").is_ok_and(|options| in_memory(&options))
    }

    /// Bytes that new software can take. A stopped download goes on or makes room.
    pub fn room(&self) -> u64 {
        let parts = self.parts().unwrap_or_default();
        let parts: u64 = parts.iter().map(|part| taken(&part.path())).sum();
        self.free().saturating_add(parts)
    }

    fn free(&self) -> u64 {
        let mut stat = Command::new("/usr/bin/stat");
        self.prepare(&mut stat)
            .args(["--file-system", "--format=%a %S"])
            .arg(&self.home);
        let output = stat
            .output()
            .map(|output| output.stdout)
            .unwrap_or_default();
        let text = String::from_utf8_lossy(&output).into_owned();
        let mut sizes = text.split_whitespace().map(|word| word.parse::<u64>().ok());
        let free = match (sizes.next().flatten(), sizes.next().flatten()) {
            (Some(blocks), Some(size)) => blocks.saturating_mul(size),
            _ => return u64::MAX, // Flatpak checks again and says if it is too much.
        };
        let room = free.saturating_sub(RESERVE);
        if !self.in_memory() {
            return room;
        }
        let text = fs::read_to_string("/proc/meminfo").unwrap_or_default();
        let memory = memory(&text, "MemAvailable").unwrap_or(0);
        room.min(memory.saturating_sub(MEMORY))
    }
}

/// Why Flatpak failed, in words for the person
pub fn reason(text: &str) -> String {
    let last = text.lines().rfind(|line| line.starts_with("error: "));
    let has = |words: &[&str]| words.iter().any(|word| text.contains(word));
    if has(&["min-free-space", "No space left"]) {
        "there is not enough space".into()
    } else if has(&["GPG", "signature"]) {
        "its signature is not valid".into()
    } else if has(&["HTTP 4"]) {
        "missing on Flathub".into()
    } else if is_connection(text) {
        "Flathub does not answer".into()
    } else {
        // Flatpak names every step first, so the cause is at the end.
        let cause = last.and_then(|line| line.rsplit(": ").next());
        cause.unwrap_or("Flatpak stopped").to_owned()
    }
}

/// Whether the connection was the problem. Then another try can help.
pub fn is_connection(text: &str) -> bool {
    [
        "While fetching",
        "Unable to load summary",
        "Could not connect",
        "Timeout",
    ]
    .iter()
    .any(|words| text.contains(words))
        && !text.contains("min-free-space")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn an_application_gets_the_words_of_its_desktop_file() {
        let read = |line: &str| read_start(&format!("[Desktop Entry]\n{line}\n"), "io.mpv.Mpv");
        let start = |command: &str, words: &[&str]| Start {
            command: Some(format!("--command={command}")),
            words: words.iter().map(|word| word.to_string()).collect(),
            terminal: false,
        };
        let line = "Exec=/usr/bin/flatpak run --branch=stable --arch=x86_64 --command=mpv \
            --file-forwarding io.mpv.Mpv --player-operation-mode=pseudo-gui -- @@u %U @@";
        assert_eq!(
            read(line),
            start("mpv", &["--player-operation-mode=pseudo-gui", "--"])
        );
        let line = "Exec=/usr/bin/flatpak run --share=network --command=\"my player\" io.mpv.Mpv \
            --title \"100%% \\\"loud\\\"\" %f\nExec=/usr/bin/flatpak run io.mpv.Mpv --other";
        assert_eq!(
            read(line),
            start("my player", &["--title", "100% \"loud\""])
        );
        for nothing in ["", "Name=mpv", "Exec=/usr/bin/other --command-line --all"] {
            assert_eq!(read(nothing), Start::default(), "{nothing}");
        }
    }

    #[test]
    fn a_desktop_file_says_whether_its_program_needs_a_terminal() {
        let read = |text: &str| read_start(text, "org.vim.Vim").terminal;
        let exec = "Exec=/usr/bin/flatpak run --command=vim org.vim.Vim";
        assert!(read(&format!("[Desktop Entry]\n{exec}\nTerminal=true\n")));
        assert!(read("# Vim\n\n[Desktop Entry]\nTerminal = true \n"));
        for no in [
            "",
            "Terminal=true",
            "[Desktop Entry]\nTerminal=false",
            "[Desktop Entry]\nX-Terminal=true\nName=Terminal=true",
            "[Desktop Entry]\nName=Vim\n[Desktop Action shell]\nTerminal=true",
        ] {
            assert!(!read(no), "{no}");
        }
    }

    #[test]
    fn only_flatpaks_form_is_an_id() {
        for id in [
            "org.gimp.GIMP",
            "io.github._0xzer0x.reader",
            "a.b.c-d",
            "org.x_y.z.Z9",
        ] {
            assert!(is_id(id) && reference(id).is_ok(), "{id}");
        }
        let long = format!("org.example.{}", "x".repeat(250));
        for id in [
            "",
            ".",
            "gimp",
            "org.gimp",
            "org..GIMP",
            "org.gimp.",
            "-a.b.c",
            "org.gimp.-x",
            "org.gimp.GIMP//stable",
            "org.gimp.GI MP",
            "org.gimp.9",
            "../a.b.c",
            "org.gimp.G\n",
            "org.gimp.G\u{e9}",
            &long,
        ] {
            assert!(!is_id(id), "{id:?}");
            assert!(reference(id).is_err());
        }
    }

    #[test]
    fn the_installed_list_has_a_name_for_everything() {
        let text = "org.gimp.GIMP\tGNU Image Manipulation Program\t3.2.8\n\
                    org.example.album\t\t\nbroken line\n\norg.blender.Blender\tBlender\t5.3\n";
        let found = read_installed(text);
        let names: Vec<_> = found
            .iter()
            .map(|item| (&*item.name, &*item.version))
            .collect();
        assert_eq!(
            names,
            [
                ("album", ""),
                ("Blender", "5.3"),
                ("GNU Image Manipulation Program", "3.2.8")
            ]
        );
    }

    #[test]
    fn memory_only_counts_on_a_stick_without_a_disk_for_changes() {
        assert!(in_memory("quiet softwareos.medium=2026-12-16-00 splash"));
        assert!(!in_memory("softwareos.medium=1 softwareos.changes=test"));
        assert!(!in_memory("root=UUID=1 quiet"));
        let text = "MemTotal:        8000 kB\nMemAvailable:    2048 kB\n";
        assert_eq!(memory(text, "MemAvailable"), Some(2 << 20));
        assert_eq!(memory(text, "SwapFree"), None);
    }

    #[test]
    fn a_failure_is_explained_in_a_few_words() {
        let full = "Installing 2/3\nerror: Failed to install org.example.Platform: While pulling \
                    runtime/org.example.Platform/x86_64/1 from remote flathub: opcode close: \
                    min-free-space-size 500MB would be exceeded, at least 242 bytes requested\n";
        assert_eq!(reason(full), "there is not enough space");
        let gone = "error: Failed to install org.example.Book: While pulling app/org.example.Book/\
                    x86_64/stable from remote flathub: While fetching https://dl.flathub.org/repo/\
                    objects/83/1a.filez: [7] Could not connect to server\n";
        assert_eq!(reason(gone), "Flathub does not answer");
        assert!(is_connection(gone) && !is_connection(full));
        let other = "Warning: odd\nerror: org.example.Book/x86_64/stable: app is broken\n";
        assert_eq!(reason(other), "app is broken");
        assert_eq!(
            reason("GPG verification enabled, but no signatures"),
            "its signature is not valid"
        );
        assert_eq!(reason(""), "Flatpak stopped");
    }

    #[test]
    fn the_primary_application_has_to_be_installed() {
        let home = env::temp_dir().join(format!("softwareos-store-{}", std::process::id()));
        let store = Store::new(&home);
        assert_eq!(store.installed().unwrap(), []);
        assert_eq!(store.primary(), None);
        assert!(store.set_primary("../../etc/passwd").is_err());
        store.set_primary("org.example.Book").unwrap();
        assert_eq!(store.primary(), None);
        let app = store
            .installation()
            .join("app/org.example.Book/current/active");
        fs::create_dir_all(&app).unwrap();
        fs::write(app.join("metadata"), "").unwrap();
        assert_eq!(store.primary().as_deref(), Some("org.example.Book"));
        assert!(!store.is_installed("org.example.Draw") && !store.is_fresh());
        // Only the parts of a download go.
        let parts = store.installation().join("repo/tmp");
        for name in ["staging-1", "cache"] {
            fs::create_dir_all(parts.join(name)).unwrap();
        }
        fs::write(parts.join("staging-1-lock"), "").unwrap();
        fs::write(parts.join("staging-1/one"), vec![1; 1 << 20]).unwrap();
        assert!((1 << 20..1 << 21).contains(&taken(&parts.join("staging-1"))));
        store.drop_parts().unwrap();
        let left: Vec<_> = fs::read_dir(&parts).unwrap().collect();
        assert_eq!(left.len(), 1);
        assert!(parts.join("cache").is_dir());
        fs::remove_dir_all(home).unwrap();
    }
}

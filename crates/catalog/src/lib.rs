// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! Validate reviewed live applications without launching a process from a manifest.
#![forbid(unsafe_code)]

use std::collections::BTreeMap;
use std::fs;
use std::io::{self, Error, ErrorKind};
use std::os::unix::fs::MetadataExt;
use std::path::{Component, Path, PathBuf};
use std::process::Command;
use toml::{Table, Value};

const CATALOG: &str = "/usr/share/softwareos/catalog";
const PACMAN: &str = "/usr/bin/pacman";
const DB: &str = "/var/lib/pacman";
const MAX_BYTES: u64 = 16 * 1024;

/// Schema 1 allows only these reviewed, argument-free Wayland profiles.
#[derive(Debug, PartialEq, Eq)]
pub struct Application {
    pub id: &'static str,
    pub name: &'static str,
    pub packages: &'static [&'static str],
    pub executable: &'static str,
    pub profile: &'static str,
}

static APPLICATIONS: [Application; 2] = [
    Application {
        id: "blender",
        name: "Blender",
        packages: &["blender"],
        executable: "/usr/bin/blender",
        profile: "graphics",
    },
    Application {
        id: "wireshark",
        name: "Wireshark",
        packages: &["wireshark-qt", "wireshark-cli"],
        executable: "/usr/bin/wireshark",
        profile: "offline-analysis",
    },
];

#[derive(Debug, PartialEq, Eq)]
pub struct Entry {
    application: &'static Application,
    version: Option<String>,
    missing: Vec<&'static str>,
}

impl Entry {
    pub fn application(&self) -> &'static Application {
        self.application
    }

    /// Installed version of the package owning the executable.
    pub fn version(&self) -> Option<&str> {
        self.version.as_deref()
    }

    pub fn missing_packages(&self) -> &[&'static str] {
        &self.missing
    }

    pub fn is_available(&self) -> bool {
        self.missing.is_empty()
    }
}

fn invalid(reason: &str) -> Error {
    Error::new(ErrorKind::InvalidData, reason.to_owned())
}

/// Check the schema only. A parsed manifest alone conveys no installation trust.
pub fn parse_manifest(text: &str) -> io::Result<&'static Application> {
    if text.len() as u64 > MAX_BYTES {
        return Err(invalid("manifest exceeds 16 KiB"));
    }
    let table = text
        .parse::<Table>()
        .map_err(|e| Error::new(ErrorKind::InvalidData, e))?;
    const FIELDS: [&str; 8] = [
        "schema",
        "id",
        "name",
        "packages",
        "executable",
        "args",
        "display",
        "profile",
    ];
    if table.len() != FIELDS.len() || !FIELDS.iter().all(|key| table.contains_key(*key)) {
        return Err(invalid("unknown or missing manifest field"));
    }
    if table["schema"].as_integer() != Some(1) {
        return Err(invalid("expected integer schema 1"));
    }
    let app = APPLICATIONS
        .iter()
        .find(|app| table["id"].as_str() == Some(app.id))
        .ok_or_else(|| invalid("unreviewed application ID"))?;
    for (key, expected) in [
        ("name", app.name),
        ("profile", app.profile),
        ("display", "wayland"),
        ("executable", app.executable),
    ] {
        if table[key].as_str() != Some(expected) {
            return Err(invalid(&format!("unapproved {key} for {}", app.id)));
        }
    }
    if !table["args"].as_array().is_some_and(Vec::is_empty) {
        return Err(invalid("schema 1 requires empty args"));
    }
    let packages = table["packages"]
        .as_array()
        .ok_or_else(|| invalid("expected package list"))?;
    if !packages
        .iter()
        .map(Value::as_str)
        .eq(app.packages.iter().copied().map(Some))
    {
        return Err(invalid("unexpected package list"));
    }
    Ok(app)
}

#[derive(Clone, Copy)]
enum Kind {
    Directory,
    Manifest,
    Executable,
}

struct System<'a> {
    root: &'a Path,
    uid: u32,
}

impl System<'_> {
    // Each parent must be trusted before inspecting the next component.
    // Only the private test harness substitutes a temporary root and owner.
    fn checked(&self, absolute: &Path, kind: Kind) -> io::Result<PathBuf> {
        let mut path = self.root.to_owned();
        let relative = absolute
            .strip_prefix("/")
            .map_err(|_| invalid("expected absolute path"))?;
        let mut parts = relative.components().peekable();
        check_node(&path, self.uid, Kind::Directory)?;
        while let Some(part) = parts.next() {
            let Component::Normal(name) = part else {
                return Err(invalid("unsafe path component"));
            };
            path.push(name);
            check_node(
                &path,
                self.uid,
                if parts.peek().is_some() {
                    Kind::Directory
                } else {
                    kind
                },
            )?;
        }
        Ok(path)
    }
}

fn check_node(path: &Path, uid: u32, kind: Kind) -> io::Result<()> {
    let meta = fs::symlink_metadata(path)?;
    let mode = meta.mode();
    let valid = match kind {
        Kind::Directory => meta.is_dir(),
        Kind::Manifest => meta.is_file() && meta.len() <= MAX_BYTES,
        Kind::Executable => meta.is_file() && mode & 0o6000 == 0 && mode & 0o001 != 0,
    };
    if !valid || meta.uid() != uid || mode & 0o022 != 0 {
        return Err(Error::new(
            ErrorKind::PermissionDenied,
            format!("untrusted {}", path.display()),
        ));
    }
    Ok(())
}

trait Packages {
    fn installed(&self) -> io::Result<BTreeMap<String, String>>;
    fn owner(&self, executable: &str) -> io::Result<String>;
}

struct Pacman;

impl Pacman {
    fn query(args: &[&str]) -> io::Result<String> {
        let result = Command::new(PACMAN)
            .env_clear()
            .env("LC_ALL", "C")
            .args(["--config", "/dev/null", "--dbpath", DB])
            .args(args)
            .output()?;
        if !result.status.success() {
            return Err(Error::other(format!(
                "pacman query failed ({})",
                result.status
            )));
        }
        String::from_utf8(result.stdout).map_err(|_| invalid("invalid pacman output"))
    }
}

impl Packages for Pacman {
    fn installed(&self) -> io::Result<BTreeMap<String, String>> {
        let mut installed = BTreeMap::new();
        for row in Self::query(&["-Q"])?.lines() {
            let (name, version) = row
                .split_once(' ')
                .ok_or_else(|| invalid("invalid package record"))?;
            if name.is_empty()
                || version.is_empty()
                || !version.bytes().all(|b| b.is_ascii_graphic())
                || installed
                    .insert(name.to_owned(), version.to_owned())
                    .is_some()
            {
                return Err(invalid("invalid or duplicate package record"));
            }
        }
        Ok(installed)
    }

    fn owner(&self, executable: &str) -> io::Result<String> {
        Ok(Self::query(&["-Qqo", "--", executable])?
            .trim_end()
            .to_owned())
    }
}

/// Read the installed system catalog. Recheck at each launch boundary.
/// An error invalidates the snapshot, so callers must discard any previous entries.
pub fn load() -> io::Result<Vec<Entry>> {
    let system = System {
        root: Path::new("/"),
        uid: 0,
    };
    system.checked(Path::new(PACMAN), Kind::Executable)?;
    system.checked(&Path::new(DB).join("local"), Kind::Directory)?;
    load_from(&system, &Pacman)
}

fn load_from(system: &System<'_>, packages: &impl Packages) -> io::Result<Vec<Entry>> {
    let directory = system.checked(Path::new(CATALOG), Kind::Directory)?;
    let mut apps = Vec::new();
    for child in fs::read_dir(directory)? {
        let name = child?.file_name();
        let path = Path::new(CATALOG).join(name);
        if path.extension().is_none_or(|ext| ext != "toml") {
            continue;
        }
        let file = system.checked(&path, Kind::Manifest)?;
        let app = parse_manifest(&fs::read_to_string(file)?)
            .map_err(|e| invalid(&format!("{}: {e}", path.display())))?;
        if apps.contains(&app) {
            return Err(invalid(&format!("duplicate ID {}", app.id)));
        }
        apps.push(app);
    }
    if apps.is_empty() {
        return Err(invalid("empty system catalog"));
    }
    apps.sort_by_key(|app| app.id);
    let installed = packages.installed()?;
    let mut entries = Vec::new();
    for app in apps {
        let missing: Vec<_> = app
            .packages
            .iter()
            .copied()
            .filter(|p| !installed.contains_key(*p))
            .collect();
        if missing.is_empty() {
            system.checked(Path::new(app.executable), Kind::Executable)?;
            if packages.owner(app.executable)? != app.packages[0] {
                return Err(invalid(&format!(
                    "unexpected package owner of {}",
                    app.executable
                )));
            }
        }
        entries.push(Entry {
            application: app,
            version: installed.get(app.packages[0]).cloned(),
            missing,
        });
    }
    Ok(entries)
}

#[cfg(test)]
mod tests;

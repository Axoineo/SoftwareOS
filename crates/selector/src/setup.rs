// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! Puts SoftwareOS on a disk. Every program that writes is started here, and only after a person
//! has confirmed the disk.
//!
//! The disk gets the same two files that are on the stick. The system goes into a partition as it
//! is, with its hashes. The boot file knows the first of these hashes and comes last, so a disk
//! starts only once everything on it has been checked.

use super::disks::{Disk, LAYOUT, MIB};
use std::fmt::Write as _;
use std::fs::{self, File, OpenOptions};
use std::io::{self, Error, Read, Write};
use std::ops::RangeInclusive;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

/// This service's own folder in memory
const FOLDER: &str = "/run/softwareos-installer";
/// The system on the stick, under the name that it had when this PC started from it
const RUNNING: &str = "/medium/softwareos/system.erofs";
/// The name of the system for the kernel while it compares every block with the hashes
const CHECKED: &str = "softwareos-check";
const BLOCK: u64 = 4096;
/// So much is written before the disk has to confirm it. The progress stays honest that way.
const PIECE: u64 = 16 * MIB;
/// What each partition of `LAYOUT` is for, see
/// https://uapi-group.org/specifications/specs/discoverable_partitions_specification/
const PURPOSES: [&str; 5] = [
    "c12a7328-f81f-11d2-ba4b-00a0c93ec93b",
    "4f68bce3-e8cd-4db1-96e7-fbcaf984b709",
    "4f68bce3-e8cd-4db1-96e7-fbcaf984b709",
    "4d21b016-b534-45c2-a9fb-5c16e091fd2d",
    "933ac7e1-2eb4-4f13-b844-0e14e2aef915",
];

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Step {
    Stick,
    Prepare,
    Copy,
    Check,
    Finish,
}

impl Step {
    pub const ALL: [(Step, &'static str); 5] = [
        (Step::Stick, "Check the stick"),
        (Step::Prepare, "Prepare the disk"),
        (Step::Copy, "Copy SoftwareOS"),
        (Step::Check, "Check the copy"),
        (Step::Finish, "Make the disk ready to start"),
    ];
}

/// Shows the step and how much of the whole work is done.
type Report<'a> = &'a mut dyn FnMut(Step, u64, u64) -> io::Result<()>;

/// Run a program and return its last error if it does not end with one of these numbers.
fn run_with(
    program: &str,
    arguments: &[&str],
    input: &str,
    good: RangeInclusive<i32>,
) -> io::Result<()> {
    let mut child = Command::new(format!("/usr/bin/{program}"))
        .args(arguments)
        .env_clear()
        .env("LC_ALL", "C")
        .env("PATH", "/usr/bin")
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .stderr(Stdio::piped())
        .spawn()?;
    if let Some(mut stdin) = child.stdin.take() {
        // A program that fails early does not read it. Its own error says more.
        let _ = stdin.write_all(input.as_bytes());
    }
    let result = child.wait_with_output()?;
    if result
        .status
        .code()
        .is_some_and(|code| good.contains(&code))
    {
        return Ok(());
    }
    let errors = String::from_utf8_lossy(&result.stderr);
    // The last line of mount only names another place to look at.
    let says_why = |line: &&str| !line.trim().is_empty() && !line.contains("dmesg(1)");
    let last = errors.lines().rfind(says_why);
    let last = last.map_or_else(|| result.status.to_string(), str::to_owned);
    // The journal keeps all of it.
    eprint!("{program}: {errors}");
    Err(Error::other(format!("{program}: {last}")))
}

fn run(program: &str, arguments: &[&str], input: &str) -> io::Result<()> {
    run_with(program, arguments, input, 0..=0)
}

/// SoftwareOS on the stick or disc that this PC started from
#[derive(Debug)]
pub struct Source {
    system: PathBuf,
    boot: PathBuf,
    /// The hash of all hashes
    hash: String,
    /// The blocks of the system. Its hashes follow them.
    blocks: u64,
    size: u64,
}

/// The device of the stick in the list of losetup. A stick has the same file system under two
/// names, the whole stick and its first partition. The kernel opens only the one that is in use.
fn medium(list: &str) -> Option<String> {
    let mut rows = list.lines().filter_map(|row| row.trim().split_once(' '));
    let (number, _) = rows.find(|(_, file)| file.trim() == RUNNING)?;
    Some(format!("/dev/block/{number}"))
}

fn word<'a>(text: &'a str, name: &str) -> Option<&'a str> {
    text.split_whitespace()
        .find_map(|word| word.strip_prefix(name)?.strip_prefix('='))
}

impl Source {
    pub fn open() -> io::Result<Self> {
        let list = Command::new("/usr/bin/losetup")
            .env_clear()
            .args([
                "--noheadings",
                "--raw",
                "--output",
                "BACK-MAJ:MIN,BACK-FILE",
            ])
            .stdin(Stdio::null())
            .output()?;
        let medium = medium(&String::from_utf8_lossy(&list.stdout));
        let medium = medium.ok_or(Error::other("it is not in use"))?;
        let folder = mounted("medium", &["-r", &medium])?;
        Self::read(&folder.join("softwareos"))
    }

    fn read(folder: &Path) -> io::Result<Self> {
        let system = folder.join("system.erofs");
        let text = fs::read_to_string(folder.join("system.txt"))?;
        let hash = word(&text, "softwareos.system").filter(|hash| {
            hash.len() == 64 && hash.bytes().all(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f'))
        });
        let blocks = word(&text, "softwareos.blocks").and_then(|number| number.parse().ok());
        let size = system.metadata()?.len();
        match (hash, blocks) {
            (Some(hash), Some(blocks))
                if (1..size / BLOCK).contains(&blocks) && size <= LAYOUT[1].1 * MIB =>
            {
                Ok(Self {
                    system,
                    boot: folder.join("boot.efi"),
                    hash: hash.into(),
                    blocks,
                    size,
                })
            }
            _ => Err(Error::other("the description of the system is damaged")),
        }
    }

    /// The number of the partition with this system. The start file looks for it.
    fn number(&self) -> String {
        let part = |from, to| &self.hash[from..to];
        let parts = [
            part(0, 8),
            part(8, 12),
            part(12, 16),
            part(16, 20),
            part(20, 32),
        ];
        parts.join("-")
    }

    /// The partition table of a new disk, in the words of sfdisk
    fn table(&self) -> String {
        let mut table = String::from("label: gpt\n");
        for ((name, size), purpose) in LAYOUT.iter().zip(PURPOSES) {
            let _ = write!(table, "name={name}, type={purpose}");
            if *name == "system-a" {
                let _ = write!(table, ", uuid={}", self.number());
            }
            if *name != "home" {
                let _ = write!(table, ", size={size}MiB");
            }
            table.push('\n');
        }
        table
    }

    /// Read a whole system, which the kernel does only if every block has its hash.
    fn check(&self, place: &str, report: &mut dyn FnMut(u64) -> io::Result<()>) -> io::Result<()> {
        let offset = (self.blocks * BLOCK).to_string();
        let close = || run("veritysetup", &["close", CHECKED], "");
        if Path::new("/dev/mapper").join(CHECKED).exists() {
            close()?;
        }
        let open = [
            "open",
            "--hash-offset",
            &offset,
            place,
            CHECKED,
            place,
            &self.hash,
        ];
        run("veritysetup", &open, "")?;
        let mut read = || {
            let mut system = File::open(Path::new("/dev/mapper").join(CHECKED))?;
            let mut piece = vec![0; usize::try_from(MIB).unwrap_or(4096)];
            let mut done = 0;
            loop {
                let count = system.read(&mut piece)?;
                if count == 0 {
                    break;
                }
                done += count as u64;
                report(done)?;
            }
            if done != self.blocks * BLOCK {
                return Err(Error::other("the system is not complete"));
            }
            Ok(())
        };
        let result = read();
        let closed = close();
        result.and(closed)
    }

    fn copy(&self, place: &str, report: &mut dyn FnMut(u64) -> io::Result<()>) -> io::Result<()> {
        let mut system = File::open(&self.system)?;
        let mut disk = OpenOptions::new().write(true).open(place)?;
        let mut done = 0;
        loop {
            let count = io::copy(&mut (&mut system).take(PIECE), &mut disk)?;
            disk.sync_data()?;
            done += count;
            report(done)?;
            if count == 0 {
                break;
            }
        }
        if done != self.size {
            return Err(Error::other("the system was not copied completely"));
        }
        Ok(())
    }

    /// The loader and the boot file, which make the disk start
    fn start_files(&self, disk: &Disk) -> io::Result<()> {
        let release = fs::read_to_string("/etc/os-release")?;
        let version = release
            .lines()
            .find_map(|line| line.strip_prefix("IMAGE_VERSION="));
        let version = version.ok_or(Error::other("the system has no version"))?;
        let device = disk.part(1);
        let place = ["-t", "vfat", "-o", "umask=0077", &device];
        let folder = mounted("esp", &place)?;
        let boot = folder.join("EFI/Linux");
        fs::create_dir_all(&boot)?;
        let boot = boot.join(format!("softwareos-{version}.efi"));
        fs::copy(&self.boot, &boot)?;
        fs::create_dir_all(folder.join("loader"))?;
        // Nobody sees the menu without holding the space bar, and nobody changes an entry.
        fs::write(folder.join("loader/loader.conf"), "timeout 0\neditor no\n")?;
        // What a disk really has is known only after it was taken out of the memory.
        unmount("esp")?;
        mounted("esp", &place)?;
        if fs::read(&boot)? != fs::read(&self.boot)? {
            return Err(Error::other("the boot file was not copied correctly"));
        }
        // A disk that moves between PCs starts from the place that every firmware knows. For a
        // disk inside this PC the firmware also gets an entry with its name.
        let variables = format!(
            "--variables={}",
            if disk.is_internal() { "yes" } else { "no" }
        );
        let install = [
            "install",
            "--graceful",
            "--esp-path",
            &folder.to_string_lossy(),
            &variables,
            "--efi-boot-option-description=SoftwareOS",
        ];
        run("bootctl", &install, "")?;
        unmount("esp")
    }

    /// Install SoftwareOS. With `keep` the disk has it already, and its files stay.
    pub fn install(&self, disk: &Disk, keep: bool, report: Report) -> io::Result<()> {
        let system = disk.part(2);
        let total = 3 * self.size;
        report(Step::Stick, 0, total)?;
        self.check(&self.system.to_string_lossy(), &mut |done| {
            report(Step::Stick, done, total)
        })
        .map_err(|error| {
            Error::other(format!(
                "The stick is damaged ({error}). Write SoftwareOS to it again. No disk was changed."
            ))
        })?;
        report(Step::Prepare, self.size, total)?;
        if keep {
            // Repair only what is safe to repair, before anything else is written.
            // The number 1 says that it has repaired something and that all is well now.
            run_with("fsck.ext4", &["-p", &disk.part(5)], "", 0..=1).map_err(|error| {
                Error::other(format!(
                    "Your files cannot be kept ({error}). No disk was changed."
                ))
            })?;
            let number = self.number();
            run(
                "sfdisk",
                &["--lock", "--part-uuid", &disk.device(), "2", &number],
                "",
            )?;
        } else {
            let wipe = ["--lock", "--wipe", "always", "--wipe-partitions", "always"];
            let device = disk.device();
            run("sfdisk", &[&wipe[..], &[&device]].concat(), &self.table())?;
        }
        run("udevadm", &["settle", "--timeout=30"], "")?;
        // Without this partition's files the disk cannot start. They come back in the last step.
        run(
            "mkfs.fat",
            &["-F", "32", "-n", "SOFTWAREOS", &disk.part(1)],
            "",
        )?;
        // The system keeps its log only where this folder exists.
        let state = Path::new(FOLDER).join("state");
        fs::create_dir_all(state.join("log/journal"))?;
        let (state, label) = (state.to_string_lossy(), "softwareos-state");
        run(
            "mkfs.ext4",
            &["-F", "-L", label, "-d", &state, &disk.part(4)],
            "",
        )?;
        if !keep {
            let label = "softwareos-home";
            run(
                "mkfs.ext4",
                &["-F", "-L", label, "-m", "0", &disk.part(5)],
                "",
            )?;
        }
        self.copy(&system, &mut |done| {
            report(Step::Copy, self.size + done, total)
        })?;
        self.check(&system, &mut |done| {
            report(Step::Check, 2 * self.size + done, total)
        })?;
        report(Step::Finish, total, total)?;
        self.start_files(disk)?;
        run("blockdev", &["--flushbufs", &disk.device()], "")
    }
}

/// Mount something on a folder of this service. Nobody else sees it, and it ends with the service.
fn mounted(name: &str, arguments: &[&str]) -> io::Result<PathBuf> {
    let folder = Path::new(FOLDER).join(name);
    fs::create_dir_all(&folder)?;
    // A try that failed can have left it there.
    while unmount(name).is_ok() {}
    run(
        "mount",
        &[arguments, &[&folder.to_string_lossy()]].concat(),
        "",
    )?;
    Ok(folder)
}

fn unmount(name: &str) -> io::Result<()> {
    run("umount", &[&format!("{FOLDER}/{name}")], "")
}

#[cfg(test)]
mod tests {
    use super::*;

    const HASH: &str = "c99017ee2879956a4f16948bbb1cef53a969b1373862d56e4fd2cd953138eca1";

    fn source(text: &str, size: u64) -> io::Result<Source> {
        let name = format!("softwareos-setup-{}-{size}", std::process::id());
        let folder = std::env::temp_dir().join(name);
        fs::create_dir_all(&folder)?;
        fs::write(folder.join("system.txt"), text)?;
        File::create(folder.join("system.erofs"))?.set_len(size)?;
        let source = Source::read(&folder);
        fs::remove_dir_all(folder)?;
        source
    }

    #[test]
    fn opens_the_stick_under_the_name_that_is_in_use() {
        let list = "8:3 /home/live/other.img\n253:0 /medium/softwareos/system.erofs\n";
        assert_eq!(medium(list).as_deref(), Some("/dev/block/253:0"));
        assert_eq!(medium("8:3 /home/live/system.erofs\n"), None);
        assert_eq!(medium(""), None);
    }

    #[test]
    fn reads_what_the_stick_says_about_its_system() {
        let text = format!("softwareos.system={HASH} softwareos.blocks=100\n");
        let source = source(&text, 110 * BLOCK).unwrap();
        assert_eq!((&*source.hash, source.blocks), (HASH, 100));
        assert_eq!(source.number(), "c99017ee-2879-956a-4f16-948bbb1cef53");
        let table = source.table();
        let rows: Vec<_> = table.lines().collect();
        assert_eq!(rows.len(), 6);
        assert!(rows[2].contains("name=system-a") && rows[2].contains(&source.number()));
        assert!(rows[2].ends_with("size=4096MiB") && !rows[3].contains("uuid"));
        // The last partition takes the rest.
        assert!(rows[5].starts_with("name=home") && !rows[5].contains("size"));
    }

    #[test]
    fn refuses_a_damaged_description() {
        let line = |hash: &str, blocks: &str| {
            format!("softwareos.system={hash} softwareos.blocks={blocks}")
        };
        let odd = [
            String::new(),
            line(&HASH[1..], "100"),
            line(&HASH.replace('c', "C"), "100"),
            line(&HASH.replace('c', "/"), "100"),
            line(HASH, "0"),
            line(HASH, "-1"),
            // The hashes would be missing.
            line(HASH, "120"),
        ];
        for (number, text) in odd.iter().enumerate() {
            let size = 120 * BLOCK + number as u64;
            assert!(source(text, size).is_err(), "{text}");
        }
        // Larger than its partition
        assert!(source(&line(HASH, "100"), LAYOUT[1].1 * MIB + 1).is_err());
    }
}

// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! The disks of this PC: what a person needs to know to choose one, and why some of them cannot
//! be used. Nothing here writes.

use std::fs::OpenOptions;
use std::io::{self, Error};
use std::os::unix::fs::OpenOptionsExt;
use std::process::{Command, Stdio};

pub const MIB: u64 = 1 << 20;
/// The partitions that SoftwareOS makes, in this order, with their sizes in MiB. The last one
/// takes the rest of the disk. The second system is for a later update.
pub const LAYOUT: [(&str, u64); 5] = [
    ("esp", 512),
    ("system-a", 4096),
    ("system-b", 4096),
    ("state", 512),
    ("home", 4096),
];
/// An empty slot of a card reader and the small boot parts of some memory chips are no disks for
/// a person.
const TINY: u64 = 1 << 30;
/// Together with O_EXCL, Linux opens a disk only if nothing uses it or a part of it.
const ONLY_UNUSED: i32 = 0o200;

/// The least size of a disk, with room for the two tables at its ends
pub fn least() -> u64 {
    (LAYOUT.iter().map(|(_, size)| size).sum::<u64>() + 2) * MIB
}

/// A size as it is printed on the disk, such as `256 GB`
pub fn size(bytes: u64) -> String {
    let (unit, name) = match bytes {
        0..1_000_000_000 => (1_000_000, "MB"),
        1_000_000_000..1_000_000_000_000 => (1_000_000_000, "GB"),
        _ => (1_000_000_000_000, "TB"),
    };
    let tenths = (bytes * 10 + unit / 2) / unit;
    match (tenths / 10, tenths % 10) {
        (whole, tenth) if whole < 10 && tenth > 0 => format!("{whole}.{tenth} {name}"),
        _ => format!("{} {name}", (bytes + unit / 2) / unit),
    }
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Part {
    pub size: u64,
    /// The name of the partition itself
    name: String,
    /// The name of the file system in it
    label: String,
    /// The kind of file system, or nothing
    format: String,
    /// What the partition table says that it is for
    purpose: String,
}

impl Part {
    /// What it holds, in words that a person may know
    pub fn describe(&self) -> String {
        let kind = match &*self.format {
            "" => "Unknown",
            "ntfs" => "Windows (NTFS)",
            "BitLocker" => "Windows (BitLocker)",
            "vfat" => "FAT",
            "exfat" => "exFAT",
            "crypto_LUKS" => "Encrypted Linux",
            other => other,
        };
        match [&self.label, &self.name]
            .into_iter()
            .find(|n| !n.is_empty())
        {
            Some(name) => format!("{kind}, {name}"),
            None => kind.into(),
        }
    }
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Disk {
    /// Such as `sda`, which a person types to confirm
    pub name: String,
    pub model: String,
    pub size: u64,
    pub connection: String,
    /// Another disk that gets the same name later has another number.
    number: String,
    pub parts: Vec<Part>,
    /// The format of a disk that has no partitions
    whole: Part,
    write_protected: bool,
    used: bool,
}

impl Disk {
    pub fn device(&self) -> String {
        format!("/dev/{}", self.name)
    }

    /// The device of a partition. The kernel separates two numbers with a letter.
    pub fn part(&self, number: usize) -> String {
        let letter = if self.name.ends_with(|c: char| c.is_ascii_digit()) {
            "p"
        } else {
            ""
        };
        format!("{}{letter}{number}", self.device())
    }

    /// Whether it stays in this PC, so that the firmware should remember how to start it
    pub fn is_internal(&self) -> bool {
        self.connection != "USB"
    }

    /// Why SoftwareOS cannot be installed on it
    pub fn reason(&self) -> Option<String> {
        if self.used {
            Some("It is in use. SoftwareOS may have started from it.".into())
        } else if self.write_protected {
            Some("It is write-protected.".into())
        } else if self.size < least() {
            let least = size(least());
            Some(format!(
                "It is too small. SoftwareOS needs at least {least}."
            ))
        } else {
            None
        }
    }

    /// Whether it has the partitions of an installed SoftwareOS, whose files can stay
    pub fn has_softwareos(&self) -> bool {
        self.parts.len() == LAYOUT.len()
            && self.parts.iter().zip(LAYOUT).all(|(part, (name, size))| {
                part.name == name && part.size >= size.min(LAYOUT[3].1) * MIB
            })
            && self.parts[1].size >= LAYOUT[1].1 * MIB
            && self.parts[4].format == "ext4"
    }

    /// One or two words about what is on it
    pub fn contents(&self) -> &'static str {
        let parts = || self.parts.iter().chain([&self.whole]);
        let format = |names: &[&str]| parts().any(|part| names.contains(&&*part.format));
        // The partition that Windows reserves for itself
        let reserved = "e3c9e316-0b5c-4db8-817d-f92df00215ae";
        if self.has_softwareos() {
            "SoftwareOS"
        } else if format(&["BitLocker"]) || parts().any(|part| part.purpose == reserved) {
            "Windows"
        } else if format(&["ext4", "ext3", "btrfs", "xfs", "crypto_LUKS", "LVM2_member"]) {
            "Linux"
        } else if format(&["apfs", "hfsplus"]) {
            "macOS"
        } else if !self.parts.is_empty() || !self.whole.format.is_empty() {
            "Files"
        } else {
            "Empty"
        }
    }
}

/// Undo the way lsblk writes special characters, such as `\x20`. Other bytes become a question
/// mark, because the screens show only plain letters.
fn plain(value: &str) -> String {
    let mut text = String::new();
    let mut rest = value;
    while let Some((before, after)) = rest.split_once("\\x") {
        text.push_str(before);
        let code = after
            .get(..2)
            .and_then(|hex| u8::from_str_radix(hex, 16).ok());
        match code {
            Some(byte @ b' '..=b'~') => text.push(byte.into()),
            _ => text.push('?'),
        }
        rest = after.get(2..).unwrap_or_default();
    }
    text.push_str(rest);
    text.split_whitespace().collect::<Vec<_>>().join(" ")
}

/// The disks in the table of lsblk, which has one line of `NAME="value"` words for each device
pub fn read(table: &str) -> Vec<Disk> {
    let mut disks: Vec<Disk> = Vec::new();
    for line in table.lines() {
        let words = line.split("\" ").filter_map(|word| word.split_once("=\""));
        let words: Vec<_> = words.collect();
        let field = |name: &str| {
            let found = words.iter().find(|(key, _)| *key == name);
            plain(found.map_or("", |(_, value)| value.trim_end_matches('"')))
        };
        let name = field("NAME");
        let part = Part {
            size: field("SIZE").parse().unwrap_or(0),
            name: field("PARTLABEL"),
            label: field("LABEL"),
            format: field("FSTYPE"),
            purpose: field("PARTTYPE"),
        };
        if field("TYPE") == "part" {
            let owner = field("PKNAME");
            if let Some(disk) = disks.iter_mut().find(|disk| disk.name == owner) {
                disk.parts.push(part);
            }
        } else if field("TYPE") == "disk" && part.size >= TINY && !name.starts_with("zram") {
            let model = field("MODEL");
            disks.push(Disk {
                model: if model.is_empty() {
                    "Disk".into()
                } else {
                    model
                },
                size: part.size,
                connection: match &*field("TRAN") {
                    "usb" => "USB".into(),
                    "nvme" => "NVMe".into(),
                    "ata" | "sata" => "SATA".into(),
                    "mmc" => "Card".into(),
                    _ => "Internal".into(),
                },
                number: field("DISK-SEQ"),
                whole: part,
                write_protected: field("RO") != "0",
                name,
                ..Disk::default()
            });
        }
    }
    disks
}

/// Look at every disk again.
pub fn list() -> io::Result<Vec<Disk>> {
    let result = Command::new("/usr/bin/lsblk")
        .env_clear()
        .args(["--bytes", "--pairs", "--output"])
        .arg("NAME,PKNAME,TYPE,SIZE,RO,TRAN,MODEL,PARTLABEL,PARTTYPE,FSTYPE,LABEL,DISK-SEQ")
        .stdin(Stdio::null())
        .output()?;
    if !result.status.success() {
        return Err(Error::other("The PC cannot list its disks."));
    }
    let mut disks = read(&String::from_utf8_lossy(&result.stdout));
    for disk in &mut disks {
        let mut open = OpenOptions::new();
        let opened = open
            .read(true)
            .custom_flags(ONLY_UNUSED)
            .open(disk.device());
        disk.used = opened.is_err();
    }
    Ok(disks)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn disks() -> Vec<Disk> {
        read(include_str!("../tests/disks.txt"))
    }

    #[test]
    fn finds_the_disks_that_a_person_knows() {
        let disks = disks();
        let rows: Vec<_> = disks
            .iter()
            .map(|disk| {
                let (name, contents) = (&*disk.name, disk.contents());
                (name, &*disk.model, &*disk.connection, contents)
            })
            .collect();
        assert_eq!(
            rows,
            [
                ("nvme0n1", "Fast Drive 256", "NVMe", "Windows"),
                ("sda", "Old Disk", "SATA", "SoftwareOS"),
                ("sdc", "Disk", "USB", "Files"),
                ("sdd", "Stick", "USB", "Empty"),
            ]
        );
        let parts: Vec<_> = disks[0].parts.iter().map(Part::describe).collect();
        assert_eq!(
            parts,
            [
                "FAT, EFI system partition",
                "Unknown, Microsoft reserved partition",
                "Windows (NTFS), Work??",
            ]
        );
        assert_eq!(disks[0].part(2), "/dev/nvme0n1p2");
        assert_eq!(disks[1].part(2), "/dev/sda2");
        assert!(disks[0].is_internal() && !disks[3].is_internal());
    }

    #[test]
    fn refuses_a_disk_that_does_not_fit() {
        let mut disks = disks();
        let reason = |disk: &Disk| disk.reason().unwrap_or_default();
        assert_eq!(disks[0].reason(), None);
        assert!(reason(&disks[2]).contains("too small") && reason(&disks[2]).contains("14 GB"));
        assert!(reason(&disks[3]).contains("write-protected"));
        disks[0].used = true;
        assert!(reason(&disks[0]).contains("in use"));
        // A disk of exactly the least size fits, one byte less does not.
        disks[1].size = least();
        assert_eq!(disks[1].reason(), None);
        disks[1].size -= 1;
        assert!(disks[1].reason().is_some());
    }

    #[test]
    fn knows_an_installed_softwareos_by_all_of_its_partitions() {
        let disk = &disks()[1];
        assert!(disk.has_softwareos());
        let changed = |change: fn(&mut Disk)| {
            let mut disk = disk.clone();
            change(&mut disk);
            disk.has_softwareos()
        };
        assert!(!changed(|disk| disk.parts.truncate(4)));
        assert!(!changed(|disk| disk.parts.swap(1, 2)));
        assert!(!changed(|disk| disk.parts[4].name = "data".into()));
        assert!(!changed(|disk| disk.parts[1].size -= 1));
        // Without its files there is nothing to keep.
        assert!(!changed(|disk| disk.parts[4].format.clear()));
    }

    #[test]
    fn sizes_are_written_as_on_the_disk() {
        let sizes = [
            (104_857_600, "105 MB"),
            (1_500_000_000, "1.5 GB"),
            (4_000_000_000, "4 GB"),
            (15_833_497_600, "16 GB"),
            (256_060_514_304, "256 GB"),
            (2_000_398_934_016, "2 TB"),
        ];
        for (bytes, text) in sizes {
            assert_eq!(size(bytes), text);
        }
    }
}

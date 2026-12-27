// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! The sound screen: which output applications play through, and how loud. WirePlumber keeps both
//! in the person's folder. PipeWire runs while this screen or an application uses it.

use super::terminal::{self, ARROWS, Key, Keys, Page, SIDES, Style, cell, mark, window};
use std::fs;
use std::io::{self, BufRead, Error, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::{Mutex, MutexGuard, PoisonError};
use std::thread::{sleep, spawn};
use std::time::Duration;

pub fn available() -> bool {
    Path::new("/usr/bin/wpctl").exists()
}

/// WirePlumber writes a new volume into the person's folder one second after the change.
const SAVED: Duration = Duration::from_millis(1500);

/// How often something that can play sound was started
fn uses() -> MutexGuard<'static, u64> {
    static USES: Mutex<u64> = Mutex::new(0);
    USES.lock().unwrap_or_else(PoisonError::into_inner)
}

/// Run something that can play sound, and stop the services soon after it, unless the next one
/// has started by then. systemd still listens for that one.
pub fn during<T>(work: impl FnOnce() -> T) -> T {
    *uses() += 1;
    let result = work();
    let seen = *uses();
    spawn(move || {
        sleep(SAVED);
        let uses = uses();
        if *uses == seen {
            let _ = Command::new("/usr/bin/systemctl")
                .args(["--user", "--no-warn", "stop", "pipewire.service"])
                .stdin(Stdio::null())
                .output();
        }
    });
    result
}

#[derive(Debug, PartialEq, Eq)]
struct Output {
    id: String,
    name: String,
    percent: u32,
    muted: bool,
    /// Applications play through this one.
    used: bool,
}

/// One line below "Sinks:", such as ` │  *   58. Built-in Audio Analog Stereo  [vol: 0.40 MUTED]`
fn output(line: &str) -> Option<Output> {
    let line = line.trim_start_matches([' ', '\u{2502}']);
    let used = line.starts_with('*');
    let (id, rest) = line.trim_start_matches(['*', ' ']).split_once(". ")?;
    let (name, state) = rest.rsplit_once("[vol: ")?;
    let state = state.trim_end().strip_suffix(']')?;
    let (volume, muted) = match state.strip_suffix(" MUTED") {
        Some(volume) => (volume, true),
        None => (state, false),
    };
    let volume: f64 = volume.parse().ok()?;
    id.bytes().all(|b| b.is_ascii_digit()).then(|| Output {
        id: id.into(),
        name: name.trim().into(),
        percent: (volume * 100.0).round() as u32,
        muted,
        used,
    })
}

/// The outputs that `wpctl status` lists. Without a sound card it shows a dummy.
fn outputs(status: &str) -> Vec<Output> {
    let lines = status.lines().skip_while(|line| !line.ends_with("Sinks:"));
    let outputs = lines.skip(1).map_while(output);
    outputs.filter(|o| o.name != "Dummy Output").collect()
}

fn control(arguments: &[&str]) -> io::Result<String> {
    let result = Command::new("/usr/bin/wpctl")
        .args(arguments)
        .stdin(Stdio::null())
        .output()?;
    if !result.status.success() {
        return Err(Error::other("The sound service does not answer."));
    }
    Ok(String::from_utf8_lossy(&result.stdout).into_owned())
}

/// Two seconds are enough for PipeWire to start and find every card.
fn find() -> Vec<Output> {
    for _ in 0..20 {
        let found = control(&["status"]).map(|status| outputs(&status));
        if let Ok(found) = found
            && found.iter().any(|output| output.used)
        {
            return found;
        }
        sleep(Duration::from_millis(100));
    }
    Vec::new()
}

/// The number that `pw-play` wants. It is another one than that of `wpctl`.
fn serial(description: &str) -> Option<&str> {
    let mut lines = description.lines();
    let value = lines
        .find_map(|line| line.split_once("object.serial = "))?
        .1;
    Some(value.trim().trim_matches('"'))
}

/// A second of the concert pitch, 440 Hz, as a WAV file with one channel. It rises and falls
/// slowly, because a sudden start or end clicks.
fn tone() -> Vec<u8> {
    const RATE: u32 = 48_000;
    const FADE: u32 = RATE / 20;
    let samples = (0..RATE).flat_map(|place| {
        let angle = f64::from(place) * 440.0 * std::f64::consts::TAU / f64::from(RATE);
        let edge = place.min(RATE - place).min(FADE);
        let height = 0.5 * f64::from(edge) / f64::from(FADE);
        ((angle.sin() * height * f64::from(i16::MAX)) as i16).to_le_bytes()
    });
    let size = 2 * RATE;
    let mut file = Vec::new();
    file.extend(b"RIFF");
    file.extend((36 + size).to_le_bytes());
    file.extend(b"WAVEfmt ");
    file.extend(16u32.to_le_bytes());
    file.extend([1u16, 1].map(u16::to_le_bytes).as_flattened());
    file.extend([RATE, 2 * RATE].map(u32::to_le_bytes).as_flattened());
    file.extend([2u16, 16].map(u16::to_le_bytes).as_flattened());
    file.extend(b"data");
    file.extend(size.to_le_bytes());
    file.extend(samples);
    file
}

/// Play the tone through this output, and give up on one that takes no sound.
fn play(output: &Output) -> io::Result<()> {
    let failed = || Error::other("This output does not play the tone.");
    let description = control(&["inspect", &output.id])?;
    let target = serial(&description).ok_or_else(failed)?;
    let folder = std::env::var_os("XDG_RUNTIME_DIR").map(PathBuf::from);
    let file = folder.ok_or_else(failed)?.join("softwareos-tone.wav");
    fs::write(&file, tone())?;
    let mut player = Command::new("/usr/bin/pw-play")
        .args(["--target", target])
        .arg(&file)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()?;
    let mut ended = None;
    for _ in 0..40 {
        ended = player.try_wait()?;
        if ended.is_some() {
            break;
        }
        sleep(Duration::from_millis(100));
    }
    if ended.is_none() {
        player.kill()?;
        player.wait()?;
    }
    fs::remove_file(&file)?;
    match ended {
        Some(status) if status.success() => Ok(()),
        _ => Err(failed()),
    }
}

fn page(outputs: &[Output], current: usize, notice: &str, size: (usize, usize)) -> Page {
    let mut page = Page::new(size, "Sound");
    page.message(notice);
    let Some(chosen) = outputs.get(current) else {
        page.body().text("No sound output was found.");
        page.steps(Some(("Esc", "Back")), None, &[]);
        return page;
    };
    let mute = if chosen.muted { "Sound on" } else { "Mute" };
    let mut keys = vec![(SIDES, "Volume"), ("M", mute), ("T", "Test tone")];
    if outputs.len() > 1 {
        keys.insert(0, (ARROWS, "Move"));
    }
    page.keys(&keys);
    let next = (!chosen.used).then_some(("Enter", "Use this output"));
    page.steps(Some(("Esc", "Back")), next, &[]);
    let name = page.width().saturating_sub(26);
    let columns = |marker: &str, title: &str, volume: &str, state: &str| {
        format!(
            "{marker} {}  {}  {state}",
            cell(title, name),
            cell(volume, 8)
        )
    };
    let head = columns(" ", "Output", "Volume", "");
    page.body().line(Style::Faint, &head);
    for index in window(current, outputs.len(), page.free()) {
        let output = &outputs[index];
        let volume = if output.muted {
            "Muted".into()
        } else {
            format!("{} %", output.percent)
        };
        let state = if output.used { "In use" } else { "" };
        let (marker, style) = mark(index == current);
        page.body()
            .line(style, &columns(marker, &output.name, &volume, state));
    }
    page
}

pub fn show(keys: &mut Keys<impl BufRead>, out: &mut impl Write) -> io::Result<()> {
    let mut wait = Page::new(terminal::size(), "Sound");
    wait.body().text("Looking for sound outputs...");
    wait.show(out)?;
    let mut outputs = find();
    keys.forget()?;
    let mut current = outputs.iter().position(|o| o.used).unwrap_or_default();
    let mut notice = String::new();
    loop {
        page(&outputs, current, &notice, terminal::size()).show(out)?;
        notice.clear();
        let key = keys.wait()?;
        let Some(output) = outputs.get(current) else {
            match key {
                None | Some(Key::Escape) => break,
                Some(_) => continue,
            }
        };
        let id = output.id.as_str();
        let done = match key {
            None | Some(Key::Escape) => break,
            Some(Key::Up) => {
                current = current.saturating_sub(1);
                continue;
            }
            Some(Key::Down) => {
                current = (current + 1).min(outputs.len() - 1);
                continue;
            }
            Some(Key::Right) => control(&["set-volume", "--limit", "1", id, "5%+"]).map(drop),
            Some(Key::Left) => control(&["set-volume", id, "5%-"]).map(drop),
            Some(Key::Char('m' | 'M')) => control(&["set-mute", id, "toggle"]).map(drop),
            Some(Key::Char('t' | 'T')) => play(output),
            Some(Key::Enter) if !output.used => control(&["set-default", id]).map(drop),
            Some(_) => continue,
        };
        if let Err(error) = done {
            notice = error.to_string();
        }
        // Another card can appear or go at any time.
        let id = id.to_owned();
        outputs = find();
        current = outputs.iter().position(|o| o.id == id).unwrap_or_default();
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    /// What WirePlumber 0.5.21 printed for two outputs
    const STATUS: &str = "\
PipeWire 'pipewire-0' [1.6.12, live@softwareos, cookie:3361425208]
 \u{2514}\u{2500} Clients:
        31. pipewire                            [1.6.12, live@softwareos, pid:9]

Audio
 \u{251c}\u{2500} Devices:
 \u{2502}      40. Built-in Audio                      [alsa]
 \u{2502}  
 \u{251c}\u{2500} Sinks:
 \u{2502}      45. Monitor                             [vol: 1.00]
 \u{2502}  *   49. Speakers                            [vol: 0.40 MUTED]
 \u{2502}  
 \u{251c}\u{2500} Sources:
 \u{2502}  *   50. Microphone                          [vol: 1.00]
 \u{2502}  
Video
 \u{251c}\u{2500} Sinks:
";

    #[test]
    fn outputs_are_read_with_volume_and_use() {
        let output = |id: &str, name: &str, percent, muted, used| Output {
            id: id.into(),
            name: name.into(),
            percent,
            muted,
            used,
        };
        let found = outputs(STATUS);
        assert_eq!(
            found,
            [
                output("45", "Monitor", 100, false, false),
                output("49", "Speakers", 40, true, true)
            ]
        );
        assert_eq!(outputs("Audio\n"), []);
        let none = STATUS.replace("Monitor ", "Dummy Output ");
        assert_eq!(outputs(&none).len(), 1);
    }

    #[test]
    fn the_player_gets_the_number_that_it_knows() {
        let text = "id 45, type PipeWire:Interface:Node\n  * node.name = \"two\"\n  * object.serial = \"53\"\n";
        assert_eq!(serial(text), Some("53"));
        assert_eq!(serial("id 45\n"), None);
    }

    #[test]
    fn only_the_keys_that_do_something_are_shown() {
        let found = outputs(STATUS);
        let text = page(&found, 1, "", (25, 80)).plain();
        for part in ["> Speakers", "Muted", "In use", "100 %", "M Sound on"] {
            assert!(text.contains(part), "{part}: {text}");
        }
        assert!(!text.contains("Enter"));
        let text = page(&found, 0, "", (25, 80)).plain();
        assert!(text.contains("Enter Use this output") && text.contains("M Mute"));
        let text = page(&found[1..], 0, "", (25, 80)).plain();
        assert!(!text.contains("Move") && text.contains("Volume"));
        let text = page(&[], 0, "", (25, 80)).plain();
        assert!(text.contains("No sound output was found.") && !text.contains("Volume"));
    }

    #[test]
    fn the_tone_is_one_second_and_starts_and_ends_quietly() {
        let file = tone();
        assert_eq!(file.len(), 44 + 96_000);
        assert_eq!(file[4..8], (36 + 96_000u32).to_le_bytes());
        let samples: Vec<_> = file[44..]
            .chunks(2)
            .map(|pair| i16::from_le_bytes([pair[0], pair[1]]))
            .collect();
        assert!(samples[..20].iter().all(|sample| sample.abs() < 200));
        assert!(samples[47_980..].iter().all(|sample| sample.abs() < 200));
        let loudest = samples.iter().max().copied().unwrap_or_default();
        assert!((16_000..=16_384).contains(&loudest), "{loudest}");
    }
}

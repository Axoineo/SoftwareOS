// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! Shared lifecycle for the two fixed labwc test backends.

use std::fs::{self, DirBuilder, File};
use std::io::{self, Error, Result};
use std::os::unix::fs::{DirBuilderExt, FileTypeExt};
use std::os::unix::process::ExitStatusExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, ExitStatus, Stdio};
use std::time::{Duration, Instant};

struct Owned(Child);

impl Owned {
    fn start(cmd: &mut Command, dir: &Path) -> Result<Self> {
        let child = cmd
            .env("HOME", dir)
            .env("XDG_RUNTIME_DIR", dir)
            .env("XDG_CONFIG_HOME", dir)
            .env("XDG_CONFIG_DIRS", dir)
            .env("PATH", "/usr/bin")
            .env("LANG", "C.UTF-8")
            .current_dir(dir)
            .stdin(Stdio::null())
            .spawn()?;
        println!("started {:?} pid={}", cmd.get_program(), child.id());
        Ok(Self(child))
    }

    fn running(&mut self) -> Result<()> {
        if let Some(status) = self.0.try_wait()? {
            return Err(Error::other(format!(
                "pid={} exited early {status}",
                self.0.id()
            )));
        }
        Ok(())
    }

    fn exit(&mut self) -> Result<ExitStatus> {
        until(|| self.0.try_wait())?;
        let status = self.0.wait()?;
        println!("stopped pid={} {status}", self.0.id());
        Ok(status)
    }
}

impl Drop for Owned {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

fn until<T>(mut check: impl FnMut() -> Result<Option<T>>) -> Result<T> {
    let deadline = Instant::now() + Duration::from_secs(30);
    loop {
        if let Some(value) = check()? {
            return Ok(value);
        }
        if Instant::now() >= deadline {
            return Err(Error::new(
                io::ErrorKind::TimedOut,
                "graphics transition timed out",
            ));
        }
        std::thread::sleep(Duration::from_millis(20));
    }
}

#[derive(Debug, Clone, Copy)]
enum Case {
    Close,
    KillWindow,
    KillCompositor,
}

fn claim(dir: &Path) -> Result<File> {
    let lock = File::open(dir)?;
    lock.try_lock()?;
    Ok(lock)
}

fn trial(
    dir: &Path,
    case: Case,
    delay: Duration,
    (mut labwc, mut fixture): (Command, Command),
) -> Result<()> {
    let _primary = claim(dir)?;
    fs::write(
        dir.join("rc.xml"),
        include_str!("../../../tests/graphics/rc.xml"),
    )?;
    labwc.arg("-C").arg(dir).env("WLR_RENDERER", "pixman");
    let mut compositor = Owned::start(&mut labwc, dir)?;
    until(|| {
        compositor.running()?;
        Ok(fs::metadata(dir.join("wayland-0"))
            .is_ok_and(|m| m.file_type().is_socket())
            .then_some(()))
    })?;
    let mut window = Owned::start(
        fixture
            .env("WAYLAND_DISPLAY", "wayland-0")
            .env("GSETTINGS_BACKEND", "memory")
            .env("NO_AT_BRIDGE", "1"),
        dir,
    )?;
    until(|| {
        compositor.running()?;
        window.running()?;
        Ok(dir.join("painted").is_file().then_some(()))
    })?;
    println!("window mapped and painted");
    match claim(dir) {
        Err(error) if error.kind() == io::ErrorKind::WouldBlock => {}
        Err(error) => return Err(error),
        Ok(_) => return Err(Error::other("duplicate accepted")),
    }
    println!("duplicate denied");
    std::thread::sleep(delay);
    compositor.running()?;
    window.running()?;
    match case {
        Case::Close => fs::write(dir.join("close"), [])?,
        Case::KillWindow => window.0.kill()?,
        Case::KillCompositor => compositor.0.kill()?,
    }
    if matches!(case, Case::KillCompositor) {
        if compositor.exit()?.signal() != Some(9) {
            return Err(Error::other("expected compositor crash"));
        }
        window.0.kill()?;
        window.exit()?;
    } else {
        let status = window.exit()?;
        if !matches!(case, Case::Close if status.success())
            && !matches!(case, Case::KillWindow if status.signal() == Some(9))
        {
            return Err(Error::other(format!("unexpected window exit {status}")));
        }
        compositor.running()?;
        let sent = Command::new("/usr/bin/kill")
            .args(["-TERM", &compositor.0.id().to_string()])
            .status()?;
        if !sent.success() || !compositor.exit()?.success() {
            return Err(Error::other("labwc did not stop cleanly"));
        }
    }
    Ok(())
}

fn scope() -> Result<PathBuf> {
    let membership = fs::read_to_string("/proc/self/cgroup")?;
    let name = membership
        .trim()
        .strip_prefix("0::/")
        .filter(|s| s.ends_with("/softwareos-g01.scope"))
        .ok_or_else(|| Error::other("use make graphics-test in a cgroup v2 user session"))?;
    Ok(Path::new("/sys/fs/cgroup").join(name).join("cgroup.procs"))
}

pub fn run(
    base: &Path,
    first_hold: Duration,
    commands: impl Fn() -> (Command, Command),
) -> Result<()> {
    let procs = scope()?;
    let cases =
        std::iter::repeat_n(Case::Close, 10).chain([Case::KillWindow, Case::KillCompositor]);
    for (i, case) in cases.enumerate() {
        println!("trial {} {case:?}", i + 1);
        let dir = base.join(format!("softwareos-g01-{}-{i}", std::process::id()));
        DirBuilder::new().mode(0o700).create(&dir)?;
        let delay = if i == 0 { first_hold } else { Duration::ZERO };
        let result = trial(&dir, case, delay, commands());
        fs::remove_dir_all(dir)?;
        result?;
        let remaining = fs::read_to_string(&procs)?;
        if remaining.trim() != std::process::id().to_string() {
            return Err(Error::other(
                "unexpected processes remain in graphics scope",
            ));
        }
        // Allow logind to release the compositor's devices before the next trial.
        if !first_hold.is_zero() {
            std::thread::sleep(Duration::from_millis(400));
        }
    }
    println!("12 trials passed, no remaining children");
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn an_active_primary_blocks_another_claim_until_drop() -> Result<()> {
        let dir = std::env::temp_dir().join(format!("softwareos-lock-{}", std::process::id()));
        DirBuilder::new().mode(0o700).create(&dir)?;
        let first = claim(&dir)?;
        assert_eq!(claim(&dir).unwrap_err().kind(), io::ErrorKind::WouldBlock);
        drop(first);
        // A parallel process test can inherit the descriptor between fork and exec.
        // Only retry contention after release. The live duplicate check stays immediate.
        drop(until(|| match claim(&dir) {
            Ok(file) => Ok(Some(file)),
            Err(err) if err.kind() == io::ErrorKind::WouldBlock => Ok(None),
            Err(err) => Err(err),
        })?);
        fs::remove_dir(dir)
    }

    #[test]
    fn early_return_reaps_the_owned_child() -> Result<()> {
        let owned = Owned::start(
            Command::new("/usr/bin/sleep").env_clear().arg("30"),
            &std::env::temp_dir(),
        )?;
        let process = PathBuf::from(format!("/proc/{}", owned.0.id()));
        assert!(process.exists());
        drop(owned);
        assert!(!process.exists());
        Ok(())
    }

    #[test]
    fn a_failed_start_cannot_be_reported_as_a_window() -> Result<()> {
        let mut owned = Owned::start(
            Command::new("/usr/bin/false").env_clear(),
            &std::env::temp_dir(),
        )?;
        assert!(!owned.exit()?.success());
        assert!(owned.running().is_err());
        Ok(())
    }
}

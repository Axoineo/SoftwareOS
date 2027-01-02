// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! Shared lifecycle for application sessions and the labwc graphics checks.

use super::{end, wayland};
use std::fs::{self, DirBuilder, File};
use std::io::{self, BufRead, BufReader, Error, Result};
use std::os::unix::fs::{DirBuilderExt, FileTypeExt};
use std::os::unix::net::UnixStream;
use std::os::unix::process::ExitStatusExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, ExitStatus, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, mpsc};
use std::time::{Duration, Instant};

/// The kernel's list of GPUs and their connectors.
const DRM: &str = "/sys/class/drm";

// Let labwc choose a renderer for the DRM backend. The basic VGA VM has no
// render node, so keep its known software path independent of the host GPU.
pub fn live_compositor(session: &std::ffi::OsStr) -> Command {
    let has_render_node = fs::read_dir("/dev/dri").is_ok_and(|mut entries| {
        entries.any(|entry| {
            entry.is_ok_and(|node| {
                node.file_name().as_encoded_bytes().starts_with(b"renderD")
                    && node.file_type().is_ok_and(|kind| kind.is_char_device())
            })
        })
    });
    let mut labwc = compositor(session, has_render_node);
    if let Some(gpus) = gpu_order(Path::new(DRM)) {
        labwc.env("WLR_DRM_DEVICES", gpus);
    }
    labwc
}

/// The order in which wlroots should open the GPUs, or nothing if its own order is right.
///
/// wlroots renders on the GPU that showed the firmware's screen. In a PC with two GPUs the
/// display can be plugged into the other one, so the GPU with a display goes first.
fn gpu_order(drm: &Path) -> Option<String> {
    let entries = fs::read_dir(drm).ok()?.flatten();
    let names: Vec<String> = entries
        .filter_map(|entry| entry.file_name().into_string().ok())
        .collect();
    let is = |file: PathBuf, value: &str| fs::read_to_string(file).is_ok_and(|s| s.trim() == value);
    let mut gpus: Vec<(bool, bool, u32)> = names
        .iter()
        .filter_map(|name| name.strip_prefix("card")?.parse().ok())
        .map(|number: u32| {
            let card = format!("card{number}");
            let connector = format!("{card}-");
            let connected = names.iter().any(|name| {
                name.starts_with(&connector) && is(drm.join(name).join("status"), "connected")
            });
            let boot = is(drm.join(&card).join("boot_display"), "1")
                || is(drm.join(&card).join("device/boot_vga"), "1");
            (!connected, !boot, number)
        })
        .collect();
    gpus.sort_unstable();
    match gpus.first()? {
        (false, true, _) if gpus.len() > 1 => {
            let paths = gpus.iter().map(|(.., n)| format!("/dev/dri/card{n}"));
            Some(paths.collect::<Vec<_>>().join(":"))
        }
        _ => None,
    }
}

/// Whether a display is plugged into any GPU.
fn display_connected(drm: &Path) -> bool {
    fs::read_dir(drm).is_ok_and(|entries| {
        entries.flatten().any(|entry| {
            fs::read_to_string(entry.path().join("status")).is_ok_and(|s| s.trim() == "connected")
        })
    })
}

fn compositor(session: &std::ffi::OsStr, has_render_node: bool) -> Command {
    let mut labwc = Command::new("/usr/bin/labwc");
    labwc
        .env_clear()
        .env("XDG_SESSION_ID", session)
        .env("XDG_SEAT", "seat0")
        .env("XDG_VTNR", "1")
        .env("LIBSEAT_BACKEND", "logind")
        .env("WLR_BACKENDS", "drm,libinput")
        .env("WLR_NO_HARDWARE_CURSORS", "1");
    if !has_render_node {
        labwc.env("WLR_RENDERER", "pixman");
    }
    labwc
}

/// Added to a notice when labwc only started without the GPU.
pub const SOFTWARE: &str = "GPU failed so software rendering was used";

/// Time for logind to take back the compositor's devices.
pub const DEVICE_RELEASE: Duration = Duration::from_millis(400);

/// Start labwc and wait until it can show something. The flag tells whether the GPU had to be
/// left out.
///
/// A GPU can offer a render node that Mesa cannot use. wlroots only chooses software rendering by
/// itself when there is no render node. labwc then exits before it creates its socket, or it
/// keeps running without a screen because the GPU cannot draw into the display's buffers.
fn start_labwc(labwc: &mut Command, dir: &Path, drm: &Path) -> Result<(Owned, bool)> {
    let socket = dir.join("wayland-0");
    let attempt = |labwc: &mut Command| {
        let mut compositor = Owned::start(labwc, dir)?;
        until(|| {
            compositor.running()?;
            Ok(fs::metadata(&socket)
                .is_ok_and(|m| m.file_type().is_socket())
                .then_some(()))
        })?;
        // The kernel already knows the display, so labwc gets one second to add it.
        for wait in [0, 250, 750].map(Duration::from_millis) {
            std::thread::sleep(wait);
            if !display_connected(drm) || wayland::offers_screen(&socket, LIMIT)? {
                return Ok(compositor);
            }
        }
        compositor.stop()?;
        Err(Error::other("labwc cannot use the connected display"))
    };
    match attempt(labwc) {
        Err(error) if !labwc.get_envs().any(|(name, _)| name == "WLR_RENDERER") => {
            eprintln!("{error}, trying software rendering");
            std::thread::sleep(DEVICE_RELEASE);
            let _ = fs::remove_file(&socket);
            // Any GPU will do now, so the order goes back to wlroots.
            labwc.env_remove("WLR_DRM_DEVICES");
            attempt(labwc.env("WLR_RENDERER", "pixman")).map(|compositor| (compositor, true))
        }
        started => started.map(|compositor| (compositor, false)),
    }
}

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

    /// Wait this long. Returns early, and true, if the program ends before.
    fn ends_within(&mut self, time: Duration) -> Result<bool> {
        let deadline = Instant::now() + time;
        while self.0.try_wait()?.is_none() {
            if Instant::now() >= deadline {
                return Ok(false);
            }
            std::thread::sleep(Duration::from_millis(20));
        }
        Ok(true)
    }

    fn stop(&mut self) -> Result<ExitStatus> {
        let sent = Command::new("/usr/bin/kill")
            .args(["-TERM", &self.0.id().to_string()])
            .status()?;
        if !sent.success() {
            return Err(Error::other("cannot stop labwc"));
        }
        self.exit()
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

/// Time for one step of a session's start or end.
const LIMIT: Duration = Duration::from_secs(30);

fn until<T>(mut check: impl FnMut() -> Result<Option<T>>) -> Result<T> {
    let deadline = Instant::now() + LIMIT;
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
    drm: &Path,
    case: Case,
    delay: Duration,
    (mut labwc, mut fixture): (Command, Command),
) -> Result<bool> {
    let _primary = claim(dir)?;
    fs::write(
        dir.join("rc.xml"),
        include_str!("../../../tests/graphics/rc.xml"),
    )?;
    labwc.arg("-C").arg(dir);
    let (mut compositor, software) = start_labwc(&mut labwc, dir, drm)?;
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
    let closed = window.ends_within(delay)?;
    compositor.running()?;
    match (case, closed) {
        // A person closed the window before the check did, which is the same for labwc.
        (Case::Close, true) => {}
        (_, true) => window.running()?,
        (Case::Close, false) => fs::write(dir.join("close"), [])?,
        (Case::KillWindow, false) => window.0.kill()?,
        (Case::KillCompositor, false) => compositor.0.kill()?,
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
        if !compositor.stop()?.success() {
            return Err(Error::other("labwc did not stop cleanly"));
        }
    }
    Ok(software)
}

fn scope_named(unit: &str) -> Result<PathBuf> {
    let membership = fs::read_to_string("/proc/self/cgroup")?;
    let name = membership
        .trim()
        .strip_prefix("0::/")
        .filter(|s| s.ends_with(&format!("/{unit}")))
        .ok_or_else(|| Error::other(format!("expected to run in {unit}")))?;
    Ok(Path::new("/sys/fs/cgroup").join(name).join("cgroup.procs"))
}

fn scope() -> Result<PathBuf> {
    scope_named("softwareos-g01.scope")
        .map_err(|_| Error::other("use make graphics-test in a cgroup v2 user session"))
}

/// Scope for one reviewed application session. The selector starts exactly one at a time.
pub const APP_SCOPE: &str = "softwareos-app.scope";

/// Every process of the session except this one. Flatpak moves a sandbox into a scope of its own
/// beside this one, and only one application runs at a time.
fn others(procs: &Path) -> Result<Vec<String>> {
    let own = std::process::id().to_string();
    let mut found = fs::read_to_string(procs)?;
    let slice = procs.ancestors().nth(2).map(fs::read_dir);
    for scope in slice.into_iter().flatten().flatten().flatten() {
        if (scope.file_name().as_encoded_bytes()).starts_with(b"app-flatpak-") {
            // A scope can end in this moment.
            found += &fs::read_to_string(scope.path().join("cgroup.procs")).unwrap_or_default();
        }
    }
    Ok(found
        .split_whitespace()
        .filter(|pid| *pid != own)
        .map(str::to_owned)
        .collect())
}

#[derive(Debug, PartialEq, Eq)]
pub enum Ending {
    Closed,
    Failed(ExitStatus),
    /// A person ended it with Ctrl+Alt+Del.
    Ended,
    CompositorStopped(ExitStatus),
}

/// How a session went, for the selector's one-line notice.
#[derive(Debug, PartialEq, Eq)]
pub struct Report {
    pub ending: Ending,
    /// The application had a window.
    pub opened: bool,
    /// The GPU was left out.
    pub software: bool,
    /// Another start without the GPU failed as well.
    pub twice: bool,
    /// What the application wrote last, which often tells why it failed
    pub last: String,
    /// How many of its helpers had to be stopped
    stray: usize,
}

impl Report {
    /// How a program on the console went. Its messages were on the screen.
    pub fn console(ending: Ending) -> Self {
        Self {
            ending,
            opened: true,
            software: false,
            twice: false,
            last: String::new(),
            stray: 0,
        }
    }

    /// Whether it failed before a person could do anything with it
    pub fn never_opened(&self) -> bool {
        !self.opened && matches!(self.ending, Ending::Failed(_))
    }

    pub fn describe(&self, name: &str) -> String {
        let mut text = match self.ending {
            Ending::Closed if self.opened => format!("{name} closed"),
            Ending::Closed => format!("{name} ended without a window"),
            Ending::Failed(status) => {
                // Flatpak and shells add 128 to the number of a signal.
                let code = status.code().unwrap_or_default();
                let signal = status.signal().or((code > 128).then_some(code - 128));
                let what = match signal {
                    Some(signal) => format!("crashed (signal {signal})"),
                    None => format!("stopped with error {code}"),
                };
                let opened = if self.opened { "" } else { "did not open, it " };
                let twice = if self.twice {
                    ", also without the graphics card"
                } else {
                    ""
                };
                format!("{name} {opened}{what}{twice}")
            }
            Ending::Ended => format!("{name} ended with {}", end::KEYS),
            Ending::CompositorStopped(status) => {
                format!("{name} ended - compositor stopped {status}")
            }
        };
        if self.software {
            text += &format!(", {SOFTWARE}");
        }
        let fault = !matches!(self.ending, Ending::Closed | Ending::Ended);
        if fault && !self.last.is_empty() {
            text += &format!(". Last message: {}", self.last);
        }
        text
    }
}

/// The last line that the programs behind this pipe write, once all of them have ended
fn last_line(pipe: io::PipeReader) -> mpsc::Receiver<String> {
    const LONGEST: usize = 120;
    let (sender, receiver) = mpsc::channel();
    std::thread::spawn(move || {
        let mut last = String::new();
        let mut line = Vec::new();
        let mut pipe = BufReader::new(pipe);
        while pipe.read_until(b'\n', &mut line).is_ok_and(|size| size > 0) {
            let text = String::from_utf8_lossy(&line);
            if !text.trim().is_empty() {
                last = text.trim().chars().take(LONGEST).collect();
            }
            line.clear();
        }
        let _ = sender.send(last);
    });
    receiver
}

/// Run one application under a private labwc until either exits, then leave the scope
/// holding only this process. The caller supplies a reviewed program. Its
/// environment is replaced. Both start without a shell and with no inherited input.
pub fn session(runtime: &Path, home: &Path, labwc: Command, program: Command) -> Result<Report> {
    let procs = scope_named(APP_SCOPE)?;
    session_in(&procs, Path::new(DRM), runtime, home, labwc, program)
}

fn session_in(
    procs: &Path,
    drm: &Path,
    runtime: &Path,
    home: &Path,
    mut labwc: Command,
    mut program: Command,
) -> Result<Report> {
    if !others(procs)?.is_empty() {
        return Err(Error::other("application scope is not empty"));
    }
    let dir = runtime.join(format!("softwareos-app-{}", std::process::id()));
    DirBuilder::new().mode(0o700).create(&dir)?;
    let opened = Arc::new(AtomicBool::new(false));
    let result = (|| {
        let _primary = claim(&dir)?;
        fs::write(
            dir.join("rc.xml"),
            include_str!("../../../tests/graphics/rc.xml"),
        )?;
        labwc.arg("-C").arg(&dir);
        // Its volume keys talk to the sound service of the person's account.
        labwc.env("PIPEWIRE_RUNTIME_DIR", runtime);
        let (mut compositor, software) = start_labwc(&mut labwc, &dir, drm)?;
        // This ends with labwc.
        if let Ok(stream) = UnixStream::connect(dir.join("wayland-0")) {
            let opened = Arc::clone(&opened);
            std::thread::spawn(move || wayland::keep_windows(stream, &opened));
        }
        let (reader, writer) = io::pipe()?;
        let last = last_line(reader);
        let child = environment(&mut program, &dir, runtime, home)
            .env("WAYLAND_DISPLAY", "wayland-0")
            .env("XDG_SESSION_TYPE", "wayland")
            .env("QT_QPA_PLATFORM", "wayland")
            .env("GDK_BACKEND", "wayland")
            .env("NO_AT_BRIDGE", "1")
            // Electron from before 2026 looks for X11 first without it.
            .env("ELECTRON_OZONE_PLATFORM_HINT", "wayland")
            .stdin(Stdio::null())
            .stdout(writer.try_clone()?)
            .stderr(writer)
            .spawn()?;
        println!("started {:?} pid={}", program.get_program(), child.id());
        // It holds the pipe open as well.
        drop(program);
        let mut app = Owned(child);
        // A person closes the application, so there is no deadline here.
        let ending = loop {
            if let Some(status) = app.0.try_wait()? {
                break if status.success() {
                    Ending::Closed
                } else {
                    Ending::Failed(status)
                };
            }
            if let Some(status) = compositor.0.try_wait()? {
                app.0.kill()?;
                app.exit()?;
                // Only Ctrl+Alt+Del ends labwc without an error.
                break if status.success() {
                    Ending::Ended
                } else {
                    Ending::CompositorStopped(status)
                };
            }
            // The keys came before labwc had the keyboard.
            if end::asked(runtime) {
                app.0.kill()?;
                app.exit()?;
                break Ending::Ended;
            }
            std::thread::sleep(Duration::from_millis(100));
        };
        if compositor.0.try_wait()?.is_none() {
            compositor.stop()?;
        }
        Ok((ending, software, last))
    })();
    // Direct children have been reaped. Try both cleanup steps even when
    // startup failed or the compositor exited unexpectedly.
    let helpers = stop_helpers(procs);
    let runtime = fs::remove_dir_all(&dir);
    match (result, helpers, runtime) {
        (Ok((ending, software, last)), Ok(stray), Ok(())) => Ok(Report {
            ending,
            opened: opened.load(Ordering::Relaxed),
            software,
            twice: false,
            last: last.recv_timeout(DEVICE_RELEASE).unwrap_or_default(),
            stray,
        }),
        (Err(err), Ok(_), Ok(())) => Err(err),
        (session, helpers, runtime) => {
            let mut errors = Vec::new();
            if let Err(err) = session {
                errors.push(format!("session: {err}"));
            }
            if let Err(err) = helpers {
                errors.push(format!("scope cleanup: {err}"));
            }
            if let Err(err) = runtime {
                errors.push(format!("runtime cleanup: {err}"));
            }
            Err(Error::other(errors.join(", ")))
        }
    }
}

/// What every application gets, with a window or on the console
fn environment<'a>(
    program: &'a mut Command,
    dir: &Path,
    runtime: &Path,
    home: &Path,
) -> &'a mut Command {
    program
        .env_clear()
        .env("HOME", home)
        .env("USER", "live")
        .env("LOGNAME", "live")
        .env("XDG_RUNTIME_DIR", dir)
        .env(
            "PULSE_SERVER",
            format!("unix:{}/pulse/native", runtime.display()),
        )
        .env("PIPEWIRE_RUNTIME_DIR", runtime)
        .env("PATH", "/usr/bin")
        .env("LANG", "C.UTF-8")
        // No application reaches the bus of the system. This is the bus that a sandbox gets
        // for itself, and nothing of the system is on it.
        .env(
            "DBUS_SYSTEM_BUS_ADDRESS",
            format!("unix:path={}/bus", dir.display()),
        )
        .current_dir(home)
}

/// Run an application without a window on the terminal of this program.
pub fn console(runtime: &Path, home: &Path, program: Command) -> Result<Ending> {
    console_in(&scope_named(APP_SCOPE)?, runtime, home, program)
}

fn console_in(procs: &Path, runtime: &Path, home: &Path, mut program: Command) -> Result<Ending> {
    if !others(procs)?.is_empty() {
        return Err(Error::other("application scope is not empty"));
    }
    // The folder stays if this program itself was killed.
    let dir = runtime.join("softwareos-app-console");
    if dir.symlink_metadata().is_ok() {
        fs::remove_dir_all(&dir)?;
    }
    DirBuilder::new().mode(0o700).create(&dir)?;
    let result: Result<Ending> = (|| {
        let child = environment(&mut program, &dir, runtime, home)
            .env("XDG_SESSION_TYPE", "tty")
            .env("TERM", "linux")
            // `script` starts everything through the shell of the account, and that is the start
            // screen.
            .env("SHELL", "/usr/bin/bash")
            // Otherwise Flatpak writes on the terminal that no menu would show its applications.
            .env(
                "XDG_DATA_DIRS",
                format!(
                    "{}/.local/share/flatpak/exports/share:/var/lib/flatpak/exports/share:/usr/share",
                    home.display()
                ),
            )
            .spawn()?;
        let mut app = Owned(child);
        loop {
            if let Some(status) = app.0.try_wait()? {
                return Ok(if status.success() {
                    Ending::Closed
                } else {
                    Ending::Failed(status)
                });
            }
            if end::asked(runtime) {
                app.0.kill()?;
                app.exit()?;
                return Ok(Ending::Ended);
            }
            std::thread::sleep(Duration::from_millis(100));
        }
    })();
    let helpers = stop_helpers(procs);
    let removed = fs::remove_dir_all(&dir);
    let ending = result?;
    helpers?;
    removed?;
    Ok(ending)
}

fn stop_helpers(procs: &Path) -> Result<usize> {
    let stray = others(procs)?;
    if !stray.is_empty() {
        if stray
            .iter()
            .any(|pid| !matches!(pid.parse::<i32>(), Ok(2..)))
        {
            return Err(Error::other("invalid helper PID in application scope"));
        }
        let mut kill = Command::new("/usr/bin/kill");
        kill.arg("-KILL").args(&stray);
        // A helper can exit between listing and signalling. The scope itself
        // determines whether the session has drained.
        kill.status()?;
        until(|| Ok(others(procs)?.is_empty().then_some(())))?;
    }
    Ok(stray.len())
}

/// Run the twelve trials. Returns whether the GPU was left out.
pub fn run(
    base: &Path,
    first_hold: Duration,
    commands: impl Fn() -> (Command, Command),
) -> Result<bool> {
    run_in(&scope()?, Path::new(DRM), base, first_hold, commands)
}

fn run_in(
    procs: &Path,
    drm: &Path,
    base: &Path,
    first_hold: Duration,
    commands: impl Fn() -> (Command, Command),
) -> Result<bool> {
    let mut software = false;
    let cases =
        std::iter::repeat_n(Case::Close, 10).chain([Case::KillWindow, Case::KillCompositor]);
    for (i, case) in cases.enumerate() {
        println!("trial {} {case:?}", i + 1);
        let dir = base.join(format!("softwareos-g01-{}-{i}", std::process::id()));
        DirBuilder::new().mode(0o700).create(&dir)?;
        let delay = if i == 0 { first_hold } else { Duration::ZERO };
        let (mut labwc, window) = commands();
        if software {
            labwc.env("WLR_RENDERER", "pixman");
        }
        let result = trial(&dir, drm, case, delay, (labwc, window));
        fs::remove_dir_all(dir)?;
        software |= result?;
        let remaining = fs::read_to_string(procs)?;
        if remaining.trim() != std::process::id().to_string() {
            return Err(Error::other(
                "unexpected processes remain in graphics scope",
            ));
        }
        if !first_hold.is_zero() {
            std::thread::sleep(DEVICE_RELEASE);
        }
    }
    println!("12 trials passed, no remaining children");
    Ok(software)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_fallback_forces_a_software_renderer() {
        for native in [true, false] {
            let cmd = compositor("42".as_ref(), native);
            let env = cmd.get_envs().collect::<std::collections::BTreeMap<_, _>>();
            assert_eq!(
                env.get(std::ffi::OsStr::new("WLR_RENDERER"))
                    .copied()
                    .flatten(),
                (!native).then_some("pixman".as_ref())
            );
            assert_eq!(
                env[std::ffi::OsStr::new("WLR_BACKENDS")],
                Some("drm,libinput".as_ref())
            );
            assert_eq!(
                env[std::ffi::OsStr::new("LIBSEAT_BACKEND")],
                Some("logind".as_ref())
            );
        }
    }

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

    /// Binds the Wayland socket like labwc, then lives for the given seconds.
    fn fake_compositor(seconds: &str) -> Command {
        let mut cmd = Command::new("/usr/bin/python3");
        cmd.env_clear().args([
            "-c",
            "import socket, sys, time\ns = socket.socket(socket.AF_UNIX)\ns.bind('wayland-0')\ntime.sleep(float(sys.argv[1]))\nsys.exit(sys.argv[2] == 'crash')",
            seconds,
        ]);
        cmd
    }

    fn sandbox(name: &str) -> Result<(PathBuf, PathBuf)> {
        sandbox_in(&std::env::temp_dir(), name)
    }

    fn sandbox_in(dir: &Path, name: &str) -> Result<(PathBuf, PathBuf)> {
        let base = dir.join(format!("softwareos-{name}-{}", std::process::id()));
        DirBuilder::new().mode(0o700).create(&base)?;
        let procs = base.join("cgroup.procs");
        fs::write(&procs, std::process::id().to_string())?;
        Ok((base, procs))
    }

    fn program(script: &str) -> Command {
        let mut cmd = Command::new("/usr/bin/sh");
        cmd.env_clear().env("SECRET", "leak").args(["-c", script]);
        cmd
    }

    #[test]
    fn a_closed_application_stops_its_compositor_and_cleans_up() -> Result<()> {
        let (base, procs) = sandbox("close")?;
        let report = session_in(
            &procs,
            &base,
            &base,
            &base,
            fake_compositor("60"),
            program("echo one; echo two >&2; echo; exit 0"),
        )?;
        assert_eq!(report.ending, Ending::Closed);
        assert_eq!((report.software, report.stray), (false, 0));
        assert_eq!(report.last, "two");
        assert_eq!(report.describe("App"), "App ended without a window");
        assert_eq!(fs::read_dir(&base)?.count(), 1, "runtime directory removed");
        fs::remove_dir_all(base)
    }

    #[test]
    fn failed_application_spawn_still_stops_scope_helpers() -> Result<()> {
        let (base, procs) = sandbox("spawn-error")?;
        // Model a helper that appears after the initial empty-scope check. Only
        // this test's own sleep process is registered in the simulated scope.
        let mut helper = Owned(Command::new("/usr/bin/sleep").arg("60").spawn()?);
        let pid = helper.0.id();
        let mut compositor = Command::new("/usr/bin/python3");
        compositor.env_clear().args([
            "-c",
            "import pathlib, socket, sys, time
pathlib.Path('../cgroup.procs').write_text(sys.argv[1])
s = socket.socket(socket.AF_UNIX)
s.bind('wayland-0')
time.sleep(60)",
            &pid.to_string(),
        ]);
        let scope = procs.clone();
        let watcher = std::thread::spawn(move || -> Result<bool> {
            let deadline = Instant::now() + Duration::from_secs(5);
            while helper.0.try_wait()?.is_none() {
                if Instant::now() > deadline {
                    fs::write(scope, "")?;
                    return Ok(false);
                }
                std::thread::sleep(Duration::from_millis(10));
            }
            fs::write(scope, "")?;
            Ok(true)
        });
        let failure = session_in(
            &procs,
            &base,
            &base,
            &base,
            compositor,
            Command::new(base.join("absent-application")),
        );
        let stopped = watcher.join().unwrap()?;
        let remaining = fs::read_dir(&base)?.count();
        fs::remove_dir_all(base)?;
        assert_eq!(failure.unwrap_err().kind(), io::ErrorKind::NotFound);
        assert_eq!(remaining, 1, "private runtime directory should be gone");
        assert!(stopped, "helper survived failed startup");
        Ok(())
    }

    #[test]
    fn an_application_crash_is_reported_not_hidden() -> Result<()> {
        let (base, procs) = sandbox("crash")?;
        // Flatpak reports the signal of its application in its own exit status.
        for script in ["echo no font; kill -SEGV $$", "echo no font; exit 139"] {
            let mut report = session_in(
                &procs,
                &base,
                &base,
                &base,
                fake_compositor("60"),
                program(script),
            )?;
            assert!(report.never_opened());
            assert_eq!(
                report.describe("App"),
                "App did not open, it crashed (signal 11). Last message: no font"
            );
            report.twice = true;
            assert_eq!(
                report.describe("App"),
                "App did not open, it crashed (signal 11), also without the graphics card. Last message: no font"
            );
            report.twice = false;
            report.opened = true;
            assert!(!report.never_opened());
            assert!(
                report
                    .describe("App")
                    .starts_with("App crashed (signal 11)")
            );
        }
        fs::remove_dir_all(base)
    }

    #[test]
    fn a_compositor_crash_ends_the_application() -> Result<()> {
        let (base, procs) = sandbox("compositor")?;
        let mut crash = fake_compositor("0.5");
        crash.arg("crash");
        let report = session_in(&procs, &base, &base, &base, crash, program("exec sleep 60"))?;
        assert!(matches!(report.ending, Ending::CompositorStopped(status) if !status.success()));
        assert!(!report.never_opened());
        fs::remove_dir_all(base)
    }

    #[test]
    fn a_person_ends_an_application_that_never_opened_a_window() -> Result<()> {
        // labwc ends without an error, or the keys came before it had the keyboard.
        for (name, seconds, early) in [("end-labwc", "0.5", false), ("end-early", "60", true)] {
            let (base, procs) = sandbox(name)?;
            let runtime = base.join("runtime");
            DirBuilder::new().create(&runtime)?;
            if early {
                fs::write(runtime.join("softwareos-end"), "")?;
                assert!(end::asked(&runtime));
            }
            let started = Instant::now();
            let report = session_in(
                &procs,
                &base,
                &runtime,
                &base,
                fake_compositor(seconds),
                program("echo noise; trap '' TERM INT HUP; while :; do sleep 1; done"),
            )?;
            assert_eq!(report.ending, Ending::Ended);
            assert!(started.elapsed() < Duration::from_secs(10));
            assert!(!report.never_opened(), "it must not start a second time");
            assert_eq!(report.describe("Vim"), "Vim ended with Ctrl+Alt+Del");
            end::forget(&runtime);
            assert!(!end::asked(&runtime));
            assert_eq!(fs::read_dir(&runtime)?.count(), 0);
            fs::remove_dir_all(base)?;
        }
        Ok(())
    }

    #[test]
    fn a_program_on_the_console_ends_by_itself_or_with_the_keys() -> Result<()> {
        let (base, procs) = sandbox("console")?;
        let run = |script: &str| console_in(&procs, &base, &base, program(script));
        // What a killed session has left behind is replaced, and nothing stays afterwards.
        let old = base.join("softwareos-app-console/old");
        fs::create_dir_all(&old)?;
        let check = r#"test -z "$SECRET$WAYLAND_DISPLAY" && test "$TERM" = linux && test ! -e "$XDG_RUNTIME_DIR/old" && test "$PWD" = "$HOME""#;
        assert_eq!(run(check)?, Ending::Closed);
        assert!(matches!(run("exit 3")?, Ending::Failed(status) if status.code() == Some(3)));
        fs::write(base.join("softwareos-end"), "")?;
        let started = Instant::now();
        let hangs = "trap '' TERM INT HUP; while :; do sleep 1; done";
        assert_eq!(run(hangs)?, Ending::Ended);
        assert!(started.elapsed() < Duration::from_secs(10));
        assert!(!base.join("softwareos-app-console").exists());
        fs::remove_dir_all(base)
    }

    #[test]
    fn the_application_gets_only_the_session_environment() -> Result<()> {
        let (base, procs) = sandbox("env")?;
        let home = base.join("home");
        DirBuilder::new().mode(0o700).create(&home)?;
        let check = r#"test -z "$SECRET" && test "$PWD" = "$HOME" && test "$USER" = live && test "$WAYLAND_DISPLAY" = wayland-0 && test -S "$XDG_RUNTIME_DIR/wayland-0" && test "$QT_QPA_PLATFORM" = wayland && test "$PATH" = /usr/bin && test "$DBUS_SYSTEM_BUS_ADDRESS" = "unix:path=$XDG_RUNTIME_DIR/bus" && test ! -t 0"#;
        let report = session_in(
            &procs,
            &base,
            &base,
            &home,
            fake_compositor("60"),
            program(check),
        )?;
        assert_eq!(report.ending, Ending::Closed);
        fs::remove_dir_all(base)
    }

    /// Notes each start. Without software rendering it fails like labwc on a GPU that Mesa
    /// cannot use, and leaves a file where the next start needs its socket.
    fn labwc_without_gpu(software_works: bool) -> Command {
        let mut cmd = Command::new("/usr/bin/python3");
        cmd.env_clear().args([
            "-c",
            "import os, signal, socket, sys, time
renderer = os.environ.get('WLR_RENDERER', 'gpu')
with open('../starts', 'a') as log:
    log.write(renderer + os.environ.get('WLR_DRM_DEVICES', '') + ' ')
if renderer != 'pixman' or sys.argv[1] != 'true':
    open('wayland-0', 'w').close()
    sys.exit('unable to create renderer')
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
s = socket.socket(socket.AF_UNIX)
s.bind('wayland-0')
time.sleep(60)",
            &software_works.to_string(),
        ]);
        cmd
    }

    #[test]
    fn an_application_still_starts_when_the_gpu_fails() -> Result<()> {
        let (base, procs) = sandbox("no-gpu")?;
        let mut labwc = labwc_without_gpu(true);
        labwc.env("WLR_DRM_DEVICES", ":card1:card0");
        let report = session_in(&procs, &base, &base, &base, labwc, program("exit 0"))?;
        assert_eq!((report.ending, report.software), (Ending::Closed, true));
        assert_eq!(
            fs::read_to_string(base.join("starts"))?,
            "gpu:card1:card0 pixman "
        );
        fs::remove_dir_all(base)
    }

    /// Answers like labwc and notes each start and end. The argument lists the renderers that can
    /// show a screen, and from which question on.
    fn labwc_with_screen(works: &str) -> Command {
        let mut cmd = Command::new("/usr/bin/python3");
        cmd.env_clear().args([
            "-c",
            "import os, signal, socket, struct, sys
renderer = os.environ.get('WLR_RENDERER', 'gpu')
works = dict(one.split(':') for one in sys.argv[1].split())
def note(text):
    with open('../starts', 'a') as log:
        log.write(text + ' ')
def end(*_):
    note('end')
    sys.exit(0)
def item(number, name):
    name = name.encode() + b'\\0'
    body = struct.pack('<II', number, len(name)) + name.ljust(-(-len(name) // 4) * 4, b'\\0')
    return struct.pack('<II', 2, 12 + len(body) << 16) + body + struct.pack('<I', 4)
note(renderer)
signal.signal(signal.SIGTERM, end)
s = socket.socket(socket.AF_UNIX)
s.bind('wayland-0.part')
s.listen()
os.rename('wayland-0.part', 'wayland-0')
asked = 0
while True:
    client = s.accept()[0]
    asked += 1
    assert client.recv(24, socket.MSG_WAITALL) == struct.pack('<6I', 1, 786433, 2, 1, 786432, 3)
    names = ['wl_compositor', 'zwlr_output_manager_v1']
    if asked >= int(works.get(renderer, 99)):
        names.append('wl_output')
    client.sendall(b''.join(item(i, name) for i, name in enumerate(names))
                   + struct.pack('<3I', 3, 12 << 16, 0))",
            works,
        ]);
        cmd
    }

    #[test]
    fn a_desktop_without_a_screen_is_started_again_in_software() -> Result<()> {
        let unusable = "labwc cannot use the connected display";
        for (status, works, forced, expected, starts) in [
            ("connected", "gpu:1", false, Ok(false), "gpu end "),
            ("connected", "gpu:3", false, Ok(false), "gpu end "),
            (
                "connected",
                "pixman:1",
                false,
                Ok(true),
                "gpu end pixman end ",
            ),
            ("connected", "", false, Err(unusable), "gpu end pixman end "),
            ("connected", "gpu:1", true, Err(unusable), "pixman end "),
            ("disconnected", "", false, Ok(false), "gpu end "),
        ] {
            // The path of a socket holds 107 bytes, too few for some TMPDIRs.
            let (base, procs) = sandbox_in(Path::new("/tmp"), "screen")?;
            let drm = base.join("drm");
            fs::create_dir_all(drm.join("card0-DP-1"))?;
            fs::write(drm.join("card0-DP-1/status"), format!("{status}\n"))?;
            let mut labwc = labwc_with_screen(works);
            if forced {
                labwc.env("WLR_RENDERER", "pixman");
            }
            let result = session_in(&procs, &drm, &base, &base, labwc, program("exit 0"));
            let seen = fs::read_to_string(base.join("starts"))?;
            fs::remove_dir_all(base)?;
            let result = result
                .map(|report| (report.ending, report.software))
                .map_err(|error| error.to_string());
            let wanted = expected
                .map(|software| (Ending::Closed, software))
                .map_err(str::to_owned);
            assert_eq!(
                (result, seen.as_str()),
                (wanted, starts),
                "{status} {works}"
            );
        }
        Ok(())
    }

    #[test]
    fn the_gpu_with_the_display_goes_first() -> Result<()> {
        // GPU number, file that marks the firmware's GPU, status of each connector
        type Gpu = (u32, Option<&'static str>, &'static [&'static str]);
        const VGA: Option<&str> = Some("device/boot_vga");
        const NEW: Option<&str> = Some("boot_display");
        let cases: [(&[Gpu], Option<&str>); 11] = [
            (&[], None),
            (&[(1, None, &["connected"])], None),
            (&[(0, VGA, &["connected"]), (1, None, &[])], None),
            (&[(0, None, &["connected"]), (1, VGA, &["connected"])], None),
            (&[(0, None, &["connected"]), (1, NEW, &["connected"])], None),
            (
                &[(0, None, &["disconnected"]), (1, VGA, &["unknown"])],
                None,
            ),
            (&[(3, None, &["disconnected"]), (4, None, &[])], None),
            (
                &[(1, None, &["disconnected", "connected"]), (2, VGA, &[])],
                Some("/dev/dri/card1:/dev/dri/card2"),
            ),
            (
                &[(0, NEW, &[]), (1, None, &["connected"])],
                Some("/dev/dri/card1:/dev/dri/card0"),
            ),
            // The display of card10 is not one of card1.
            (
                &[(1, VGA, &[]), (2, None, &[]), (10, None, &["connected"])],
                Some("/dev/dri/card10:/dev/dri/card1:/dev/dri/card2"),
            ),
            (
                &[(3, None, &[]), (4, None, &["connected"])],
                Some("/dev/dri/card4:/dev/dri/card3"),
            ),
        ];
        for (gpus, expected) in cases {
            let (base, _) = sandbox("gpus")?;
            let drm = base.join("drm");
            fs::create_dir_all(drm.join("renderD128"))?;
            fs::write(drm.join("version"), "drm 1.1.0")?;
            for (number, boot, connectors) in gpus {
                let card = drm.join(format!("card{number}"));
                fs::create_dir_all(card.join("device"))?;
                fs::write(card.join("device/boot_vga"), "0\n")?;
                if let Some(file) = boot {
                    fs::write(card.join(file), "1\n")?;
                }
                for (i, status) in connectors.iter().enumerate() {
                    let connector = drm.join(format!("card{number}-DP-{i}"));
                    fs::create_dir(&connector)?;
                    fs::write(connector.join("status"), format!("{status}\n"))?;
                }
            }
            assert_eq!(gpu_order(&drm).as_deref(), expected, "{gpus:?}");
            fs::remove_dir_all(base)?;
        }
        assert_eq!(gpu_order(Path::new("/nonexistent")), None);
        Ok(())
    }

    #[test]
    fn software_rendering_is_tried_only_once() -> Result<()> {
        for (name, starts) in [("neither", "gpu pixman "), ("forced", "pixman ")] {
            let (base, procs) = sandbox(name)?;
            let mut labwc = labwc_without_gpu(false);
            if name == "forced" {
                labwc.env("WLR_RENDERER", "pixman");
            }
            let error =
                session_in(&procs, &base, &base, &base, labwc, program("exit 0")).unwrap_err();
            assert!(error.to_string().contains("exited early"), "{error}");
            assert_eq!(fs::read_to_string(base.join("starts"))?, starts);
            fs::remove_dir_all(base)?;
        }
        Ok(())
    }

    #[test]
    fn the_graphics_check_reports_and_remembers_a_failed_gpu() -> Result<()> {
        let window = "touch painted; until test -e close; do sleep 0.02; done";
        for (name, forced, starts) in [
            ("check-gpu", false, format!("gpu {}", "pixman ".repeat(12))),
            ("check-forced", true, "pixman ".repeat(12)),
        ] {
            let (base, procs) = sandbox(name)?;
            let software = run_in(&procs, &base, &base, Duration::ZERO, || {
                let mut labwc = labwc_without_gpu(true);
                if forced {
                    labwc.env("WLR_RENDERER", "pixman");
                }
                (labwc, program(window))
            })?;
            assert_eq!(software, !forced);
            assert_eq!(fs::read_to_string(base.join("starts"))?, starts);
            fs::remove_dir_all(base)?;
        }
        Ok(())
    }

    #[test]
    fn a_person_may_close_the_window_of_the_graphics_check() -> Result<()> {
        let (base, _) = sandbox("by-hand")?;
        let closes = |name: &str, case, script| {
            let dir = base.join(name);
            DirBuilder::new().mode(0o700).create(&dir)?;
            let mut labwc = labwc_without_gpu(true);
            labwc.env("WLR_RENDERER", "pixman");
            trial(&dir, &base, case, LIMIT, (labwc, program(script)))
        };
        let started = Instant::now();
        assert!(!closes(
            "closed",
            Case::Close,
            "touch painted; exec sleep 0.2"
        )?);
        // A window that ends in any other way, or that the check wanted to end itself, still fails.
        for (name, case, script) in [
            ("crashed", Case::Close, "touch painted; sleep 0.2; exit 3"),
            ("gone", Case::KillWindow, "touch painted; exec sleep 0.2"),
        ] {
            let error = closes(name, case, script).unwrap_err().to_string();
            assert!(error.contains("exit"), "{error}");
        }
        assert!(started.elapsed() < LIMIT);
        fs::remove_dir_all(base)
    }

    #[test]
    fn a_session_refuses_a_scope_that_is_already_in_use() -> Result<()> {
        let (base, procs) = sandbox("busy")?;
        fs::write(&procs, format!("{}\n1\n", std::process::id()))?;
        let error = session_in(
            &procs,
            &base,
            &base,
            &base,
            fake_compositor("60"),
            program("exit 0"),
        )
        .unwrap_err();
        assert!(error.to_string().contains("not empty"));
        fs::remove_dir_all(base)
    }
}

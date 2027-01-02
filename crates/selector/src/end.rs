// SPDX-FileCopyrightText: Copyright © 2027 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! Ctrl+Alt+Del ends whatever is open and leads back to the start screen.
//!
//! In a graphics session labwc gets the keys and ends. On the console the kernel hands them to
//! systemd, whose own answer would be to restart the PC. There softwareos-end.service leaves a
//! file instead, and whoever runs the application or the terminal looks for it.

use std::fs;
use std::path::Path;

pub const KEYS: &str = "Ctrl+Alt+Del";
/// The folder of the person's session
pub const RUNTIME: &str = "/run/user/1000";
const FILE: &str = "softwareos-end";

pub fn asked(runtime: &Path) -> bool {
    runtime.join(FILE).exists()
}

/// Keys that were pressed while nothing was open must not end what starts next.
pub fn forget(runtime: &Path) {
    let _ = fs::remove_file(runtime.join(FILE));
}

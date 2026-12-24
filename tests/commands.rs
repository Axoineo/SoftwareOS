// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

//! Exercise the public Make interface without building images or using devices.
use std::path::Path;
use std::process::{Command, Output};

const PENDING: [(&str, &str); 3] = [
    ("upgrade-test", "R04"),
    ("recovery-test", "R04"),
    ("release-check", "L01"),
];

fn make(target: &str) -> Output {
    Command::new("make")
        .current_dir(Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap())
        .env_remove("MAKEFLAGS")
        .env_remove("MFLAGS")
        .args(["--no-print-directory", target])
        .output()
        .expect("GNU Make must be installed")
}

#[test]
fn unavailable_commands_fail_with_the_owning_ticket() {
    for (target, ticket) in PENDING {
        let result = make(target);
        let error = String::from_utf8_lossy(&result.stderr);
        assert!(!result.status.success(), "make {target} must fail");
        assert!(
            error.contains(target) && error.contains(ticket),
            "make {target} should report {ticket}, got {error}"
        );
    }
}

#[test]
fn help_describes_available_and_pending_commands() {
    let result = make("help");
    assert!(result.status.success());
    let help = String::from_utf8(result.stdout).unwrap();
    let words: Vec<_> = help.split_whitespace().collect();
    for target in [
        "setup",
        "bench",
        "check",
        "check-plan",
        "fixtures",
        "fixtures-verify",
        "format",
        "lint",
        "test",
        "build",
        "clean",
        "vm",
        "vm-selector",
        "vm-graphics",
        "vm-hardware",
        "vm-fallback",
        "vm-hardening",
        "vm-blender",
        "vm-wireshark",
        "smoke",
        "graphics-test",
        "resolve",
        "iso",
        "image",
        "vm-image",
        "installer-preview",
        "vm-installer",
        "login-image",
        "vm-state",
        "progress",
        "rebuild-check",
    ] {
        assert!(words.contains(&target), "missing make {target}");
    }
    for (target, ticket) in PENDING {
        let pair = format!("{target}:{ticket}");
        assert!(words.contains(&pair.as_str()), "missing {pair}");
    }
}

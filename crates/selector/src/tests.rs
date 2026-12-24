// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

use super::*;

use softwareos_catalog::Application;

const EDITOR: Application = Application {
    id: "editor",
    name: "Editor",
    packages: &["editor"],
    executable: "/usr/bin/editor",
    profile: "graphics",
};
const VIEWER: Application = Application {
    id: "viewer",
    name: "Viewer",
    packages: &["viewer-ui", "viewer-data"],
    executable: "/usr/bin/viewer",
    profile: "documents",
};
const PLAYER: Application = Application {
    id: "player",
    name: "Player",
    packages: &["player"],
    executable: "/usr/bin/player",
    profile: "media",
};

fn catalog() -> io::Result<Vec<Choice>> {
    Ok(vec![
        Choice {
            app: &EDITOR,
            version: Some("4.5-1".into()),
            missing: vec![],
        },
        Choice {
            app: &VIEWER,
            version: None,
            missing: vec!["viewer-ui", "viewer-data"],
        },
    ])
}

fn bad_catalog() -> io::Result<Vec<Choice>> {
    softwareos_catalog::parse_manifest("root = true")?;
    panic!("bad manifest unexpectedly passed")
}

fn screen(supervisor: &Supervisor, notice: &str) -> String {
    let mut out = Vec::new();
    draw(&mut out, supervisor, notice, &Settings::default()).unwrap();
    String::from_utf8(out).unwrap()
}

#[test]
fn a_notice_keeps_the_end_of_the_last_lines() {
    let log = "Traceback\n  File \"a.py\", line 3\n\tvalue = \x1b[31mread()\nOSError: \u{e9}\n";
    assert_eq!(last_lines(log.as_bytes(), 1), "OSError: ");
    assert_eq!(
        last_lines(log.as_bytes(), 3),
        "File \"a.py\", line 3 value = [31mread() OSError: "
    );
    let long = "x".repeat(400) + " the cause";
    let kept = last_lines(long.as_bytes(), 2);
    assert_eq!(kept.len(), 250);
    assert!(kept.ends_with("x the cause"));
    assert_eq!(last_lines(b"", 2), "");
}

#[test]
fn preferences_reorder_available_choices_without_changing_their_launch_state() {
    let mut items = catalog().unwrap();
    items.reverse();
    let mut settings = Settings {
        enabled: true,
        alphabetical: true,
        ..Settings::default()
    };
    settings.arrange(&mut items);
    assert_eq!(items[0].app.id, "editor");
    settings.pins.insert("absent".into());
    settings.pins.insert("viewer".into());
    settings.arrange(&mut items);
    assert_eq!(items.len(), 2);
    assert_eq!(items[0].app.id, "viewer");
    assert!(!items[0].missing.is_empty());
    let supervisor = Supervisor::new(|| Ok(items));
    let mut screen = Vec::new();
    draw(&mut screen, &supervisor, "Storage full", &settings).unwrap();
    let text = String::from_utf8(screen).unwrap();
    for term in [
        "Installed application selector",
        "Pinned",
        "Order (name)",
        "Storage full",
    ] {
        assert!(text.contains(term));
    }
    assert!(
        settings
            .change("P", supervisor.state())
            .unwrap()
            .contains("Select")
    );
}

#[test]
fn live_menu_does_not_expose_or_save_installed_preferences() {
    let mut settings = Settings::default();
    let supervisor = Supervisor::new(catalog);
    for key in ["p", "O"] {
        assert_eq!(settings.change(key, supervisor.state()), None);
    }
    assert!(!settings.alphabetical);
    assert!(!screen(&supervisor, "").contains("Pin or unpin"));
}

#[test]
fn single_alternative_application_can_be_selected_and_rechecked() {
    fn alternative() -> io::Result<Vec<Choice>> {
        Ok(vec![Choice {
            app: &PLAYER,
            version: None,
            missing: vec!["player"],
        }])
    }
    let mut supervisor = Supervisor::new(alternative);
    let menu = screen(&supervisor, "");
    assert!(menu.contains("Player"));
    assert!(!menu.contains("Editor") && !menu.contains("Viewer"));
    supervisor.command("1", alternative);
    assert!(screen(&supervisor, "").contains("Selected player"));
    assert!(
        supervisor
            .command("", alternative)
            .contains("Player unavailable")
    );
}

#[test]
fn console_shows_versions_missing_dependencies_and_keys() {
    let text = screen(&Supervisor::new(catalog), "");
    for label in [
        "Ready",
        "Editor",
        "4.5-1",
        "Viewer",
        "viewer-data",
        "Number + Enter",
        "C + Enter",
        "R + Enter",
        "G + Enter",
    ] {
        assert!(text.contains(label), "{label}");
    }
}

#[test]
fn keyboard_selects_cancels_and_checks_availability() {
    let mut supervisor = Supervisor::new(catalog);
    for cancel in ["C", "c", "\x1b"] {
        supervisor.command("1", catalog);
        assert!(screen(&supervisor, "").contains("Selected editor"));
        assert!(supervisor.command(cancel, catalog).contains("cancelled"));
        assert!(!screen(&supervisor, "").contains("Selected"));
    }
    supervisor.command("2", catalog);
    assert!(
        supervisor
            .command("", catalog)
            .contains("Viewer unavailable")
    );
    assert!(supervisor.take_launch().is_none());
    supervisor.command("1", catalog);
    assert_eq!(supervisor.command("", catalog), "Starting Editor");
    assert_eq!(supervisor.take_launch().map(|app| app.id), Some("editor"));
    assert!(supervisor.take_launch().is_none(), "a launch is taken once");
}

#[test]
fn only_a_confirmed_installed_entry_requests_a_launch() {
    let mut supervisor = Supervisor::new(catalog);
    for input in ["1", "C", "r", "2", "", "sudo", ""] {
        supervisor.command(input, catalog);
        assert!(supervisor.take_launch().is_none(), "{input:?}");
    }
    // A selection that disappears or loses its packages before Enter starts nothing.
    supervisor.command("1", catalog);
    supervisor.command("", || {
        let mut items = catalog()?;
        items[0].missing = vec!["editor"];
        Ok(items)
    });
    assert!(supervisor.take_launch().is_none());
    supervisor.command("1", catalog);
    supervisor.command("", bad_catalog);
    assert!(supervisor.take_launch().is_none());
    assert!(screen(&supervisor, "").contains("selection disabled"));
}

#[test]
fn installed_entries_say_enter_starts_them() {
    let mut supervisor = Supervisor::new(catalog);
    supervisor.command("1", catalog);
    let text = screen(&supervisor, "");
    assert!(text.contains("Installed - Enter starts a session"));
    assert!(text.contains("Selected editor   /   Enter to start"));
}

#[test]
fn error_blocks_selection_and_retry_restores_only_a_valid_catalog() {
    let mut supervisor = Supervisor::new(bad_catalog);
    assert!(screen(&supervisor, "").contains("selection disabled"));
    supervisor.command("1", catalog);
    supervisor.command("r", bad_catalog);
    assert!(!screen(&supervisor, "").contains("Editor"));
    supervisor.command("R", catalog);
    assert!(screen(&supervisor, "").contains("Editor"));
    supervisor.command("1", catalog);
    supervisor.command("", bad_catalog);
    assert!(!screen(&supervisor, "").contains("Editor"));
    supervisor.command("r", catalog);
    assert!(!screen(&supervisor, "").contains("Selected"));
}

#[test]
fn confirm_rechecks_id_instead_of_reusing_position() {
    let mut supervisor = Supervisor::new(catalog);
    supervisor.command("1", catalog);
    let message = supervisor.command("", || {
        let mut items = catalog()?;
        items.remove(0);
        Ok(items)
    });
    assert!(message.contains("no longer listed"));
    assert!(!screen(&supervisor, "").contains("Selected"));
}

#[test]
fn invalid_input_never_confirms_a_stale_selection() {
    let mut supervisor = Supervisor::new(catalog);
    for input in ["0", "3", "-1", "sudo", "1;sh", "999999999999999999999999"] {
        supervisor.command("1", catalog);
        supervisor.command(input, catalog);
        assert_eq!(supervisor.command("", catalog), "Select a number first");
    }
}

#[test]
fn empty_catalog_and_terminal_control_bytes_fail_safely() {
    let mut supervisor = Supervisor::new(|| Ok(vec![]));
    assert!(screen(&supervisor, "").contains("Catalog is empty"));
    supervisor.command("r", || Err(io::Error::other("\x1b[31munsafe\r\n")));
    let text = screen(&supervisor, "");
    assert!(!text.contains("\x1b[31m"));
    assert!(!text.contains('\r'));
}

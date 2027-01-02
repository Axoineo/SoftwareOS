// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

use super::*;

fn choice(name: &str, version: &str, missing: &[&'static str]) -> Choice {
    Choice {
        id: name.to_lowercase(),
        name: name.into(),
        version: version.into(),
        missing: missing.to_vec(),
    }
}

fn catalog() -> io::Result<Vec<Choice>> {
    Ok(vec![
        choice("Editor", "4.5", &[]),
        choice("Viewer", "", &["viewer-ui", "viewer-data"]),
    ])
}

fn bad_catalog() -> io::Result<Vec<Choice>> {
    softwareos_catalog::parse_manifest("root = true")?;
    panic!("bad manifest unexpectedly passed")
}

fn screen(supervisor: &Supervisor, notice: &str) -> String {
    menu(supervisor, notice, &Extra::default(), (25, 80)).plain()
}

fn current(supervisor: &Supervisor) -> &str {
    &supervisor.current().unwrap().id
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
fn a_long_notice_stays_readable_on_the_smallest_console() {
    let notice = format!("Graphics failed - {} the cause", "x".repeat(240));
    let text = screen(&Supervisor::new(catalog), &notice);
    assert!(text.contains("the cause\n"));
    assert_eq!(text.matches('x').count(), 240);
    for label in ["Editor", "Viewer", "R Reload", "Enter Start"] {
        assert!(text.contains(label), "{label}");
    }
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
    assert_eq!(items[0].id, "editor");
    settings.pins.insert("absent".into());
    settings.pins.insert("editor".into());
    settings.arrange(&mut items);
    assert_eq!(items.len(), 2);
    let mut extra = Extra {
        settings,
        ..Extra::default()
    };
    let supervisor = Supervisor::new(|| Ok(items));
    let text = menu(&supervisor, "Storage full", &extra, (25, 80)).plain();
    for term in [
        "Software",
        "Pinned",
        "P Pin",
        "O Sort by catalog",
        "Storage full",
    ] {
        assert!(text.contains(term), "{term}");
    }
    extra.settings.pins = ["viewer".into()].into();
    let mut items = catalog().unwrap();
    extra.settings.arrange(&mut items);
    assert_eq!(items[0].id, "viewer");
    assert!(!items[0].missing.is_empty());
    assert_eq!(
        extra.settings.change('p', None),
        None,
        "a broken catalog has no pin"
    );
}

#[test]
fn live_menu_does_not_expose_or_save_installed_preferences() {
    let mut settings = Settings::default();
    let supervisor = Supervisor::new(catalog);
    for key in ['p', 'o'] {
        assert_eq!(settings.change(key, supervisor.current()), None);
    }
    assert!(!settings.alphabetical);
    assert!(!screen(&supervisor, "").contains("P Pin"));
}

#[test]
fn single_alternative_application_can_be_selected_and_rechecked() {
    fn alternative() -> io::Result<Vec<Choice>> {
        Ok(vec![choice("Player", "", &["player"])])
    }
    let mut supervisor = Supervisor::new(alternative);
    let text = screen(&supervisor, "");
    assert!(text.contains("> Player") && text.contains("Missing packages: player"));
    assert!(!text.contains("Editor") && !text.contains("Viewer"));
    let message = supervisor.press(Key::Enter, alternative);
    assert!(message.contains("Player unavailable"));
    assert!(supervisor.take_launch().is_none());
}

#[test]
fn console_shows_versions_missing_dependencies_and_keys() {
    let mut supervisor = Supervisor::new(catalog);
    let text = screen(&supervisor, "");
    for label in [
        "SoftwareOS",
        "Software",
        "Details",
        "> Editor",
        " 4.5",
        "\nViewer",
        "Missing",
        "Editor is ready to start. Ctrl+Alt+Del ends it at any time.",
        "\u{2191} \u{2193} Move",
        "Enter Start",
        "R Reload",
        "G Graphics check",
    ] {
        assert!(text.contains(label), "{label}");
    }
    supervisor.press(Key::Down, catalog);
    let text = screen(&supervisor, "");
    assert!(text.contains("> Viewer") && text.contains("Enter Check again"));
    assert!(text.contains("Missing packages: viewer-ui, viewer-data"));
}

#[test]
fn versions_appear_as_their_makers_wrote_them() {
    for (stored, shown) in [
        ("17:5.3.1-2", "5.3.1"),
        ("5.0.0-1", "5.0.0"),
        ("2026-12-01-1", "2026-12-01"),
        ("1.2", "1.2"),
        ("", ""),
    ] {
        assert_eq!(supervisor::release(stored), shown);
    }
}

#[test]
fn keyboard_selects_cancels_and_checks_availability() {
    let mut supervisor = Supervisor::new(catalog);
    supervisor.press(Key::Down, catalog);
    assert_eq!(current(&supervisor), "viewer");
    assert!(supervisor.press(Key::Escape, catalog).contains("cancelled"));
    assert_eq!(current(&supervisor), "editor");
    assert!(supervisor.take_launch().is_none());
    // Moves stop at both ends of the list.
    for (keys, id) in [
        ([Key::Down, Key::Down, Key::Down], "viewer"),
        ([Key::Up, Key::Up, Key::Up], "editor"),
        ([Key::Home, Key::End, Key::PageDown], "viewer"),
        ([Key::End, Key::PageUp, Key::Home], "editor"),
        ([Key::Up, Key::Down, Key::Down], "viewer"),
    ] {
        for key in keys {
            assert_eq!(
                supervisor.press(key, bad_catalog),
                "",
                "a move loads nothing"
            );
        }
        assert_eq!(current(&supervisor), id);
    }
    let message = supervisor.press(Key::Enter, catalog);
    assert!(message.contains("Viewer unavailable"));
    assert_eq!(current(&supervisor), "viewer");
    assert!(supervisor.take_launch().is_none());
    supervisor.press(Key::Up, catalog);
    assert_eq!(supervisor.press(Key::Enter, catalog), "Starting Editor");
    assert_eq!(supervisor.take_launch().unwrap().id, "editor");
    assert!(supervisor.take_launch().is_none(), "a launch is taken once");
}

#[test]
fn only_a_confirmed_installed_entry_requests_a_launch() {
    let mut supervisor = Supervisor::new(catalog);
    let other = [
        Key::Tab,
        Key::Backspace,
        Key::Left,
        Key::Right,
        Key::Unknown,
    ];
    for key in "12sudo;c ".chars().map(Key::Char).chain(other) {
        let message = supervisor.press(key, bad_catalog);
        assert_eq!(message, "Use the arrow keys, then press Enter", "{key:?}");
        assert_eq!(current(&supervisor), "editor");
        assert!(supervisor.take_launch().is_none(), "{key:?}");
    }
    // An entry that loses its packages before Enter starts nothing.
    supervisor.press(Key::Enter, || {
        let mut items = catalog()?;
        items[0].missing = vec!["editor"];
        Ok(items)
    });
    assert!(supervisor.take_launch().is_none());
    supervisor.press(Key::Enter, bad_catalog);
    assert!(supervisor.take_launch().is_none());
    assert!(screen(&supervisor, "").contains("selection disabled"));
}

#[test]
fn error_blocks_selection_and_retry_restores_only_a_valid_catalog() {
    let mut supervisor = Supervisor::new(bad_catalog);
    let text = screen(&supervisor, "");
    assert!(text.contains("selection disabled") && text.contains("Enter Try again"));
    for key in [Key::Down, Key::Escape, Key::Char('g')] {
        assert_eq!(supervisor.press(key, catalog), "Press Enter to try again");
        assert!(supervisor.take_launch().is_none());
    }
    supervisor.press(Key::Char('r'), bad_catalog);
    assert!(!screen(&supervisor, "").contains("Editor"));
    supervisor.press(Key::Char('R'), catalog);
    assert!(screen(&supervisor, "").contains("Editor"));
    supervisor.press(Key::Enter, bad_catalog);
    assert!(!screen(&supervisor, "").contains("Editor"));
    // Enter tries again, and it starts nothing with the same press.
    supervisor.press(Key::Enter, catalog);
    assert_eq!(current(&supervisor), "editor");
    assert!(supervisor.take_launch().is_none());
}

#[test]
fn confirm_rechecks_id_instead_of_reusing_position() {
    let shorter = || {
        let mut items = catalog()?;
        items.remove(0);
        Ok(items)
    };
    let mut supervisor = Supervisor::new(catalog);
    let message = supervisor.press(Key::Enter, shorter);
    assert!(message.contains("no longer listed"));
    assert!(supervisor.take_launch().is_none());
    // An application that moved in the list is still the one that starts.
    let reversed = || catalog().map(|items| items.into_iter().rev().collect());
    let mut supervisor = Supervisor::new(catalog);
    supervisor.press(Key::Char('r'), reversed);
    assert_eq!(current(&supervisor), "editor");
    supervisor.press(Key::Enter, catalog);
    assert_eq!(supervisor.take_launch().unwrap().id, "editor");
}

#[test]
fn terminal_control_bytes_fail_safely() {
    let mut supervisor = Supervisor::new(catalog);
    supervisor.press(Key::Char('r'), || {
        Err(io::Error::other("\x1b[31munsafe\r\n"))
    });
    let text = screen(&supervisor, "\x1b[2Jnotice");
    assert!(text.contains("[31munsafe") && text.contains("[2Jnotice"));
    assert!(!text.contains(['\x1b', '\r']));
}

#[test]
fn software_from_flathub_is_added_from_the_start_screen() {
    let mut extra = Extra {
        more: true,
        ..Extra::default()
    };
    let mut empty = Supervisor::new(|| Ok(vec![]));
    assert!(empty.is_empty() && empty.current().is_none());
    let text = menu(&empty, "", &extra, (25, 80)).plain();
    assert!(text.contains("No software is installed yet."));
    assert!(text.contains("Enter Choose software") && text.contains("G Graphics check"));
    // The graphics check needs no application, and other keys say what to do.
    assert!(empty.is_ready());
    for key in [Key::Up, Key::Escape, Key::Char('x')] {
        let message = empty.press(key, || Ok(vec![]));
        assert_eq!(message, "Press Enter to choose software", "{key:?}");
    }
    assert!(!text.contains("Move") && !text.contains("Add or remove"));
    let installed = || {
        let mut items = catalog()?;
        items.push(Choice::from(flathub::Installed {
            id: "org.gimp.GIMP".into(),
            name: "GIMP".into(),
            version: "3.2-beta".into(),
        }));
        Ok(items)
    };
    let mut supervisor = Supervisor::new(installed);
    assert!(!supervisor.is_empty());
    supervisor.press(Key::End, installed);
    let text = menu(&supervisor, "", &extra, (25, 80)).plain();
    assert!(text.contains("A Add or remove") && text.contains("GIMP is ready to start."));
    assert!(text.contains("3.2-beta") && !text.contains(software::MEMORY));
    supervisor.press(Key::Enter, installed);
    assert_eq!(supervisor.take_launch().unwrap().id, "org.gimp.GIMP");
    extra.memory = true;
    let text = menu(&supervisor, "", &extra, (25, 80)).plain();
    assert!(text.contains(software::MEMORY), "{text}");
}

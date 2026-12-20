// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

use super::*;
use std::os::unix::fs::{PermissionsExt, symlink};
use std::sync::atomic::{AtomicUsize, Ordering};

const BLENDER: &str = include_str!("../../../SoftwareOS/catalog/blender.toml");
const WIRESHARK: &str = include_str!("../../../SoftwareOS/catalog/wireshark.toml");

#[test]
fn supplied_toml_matches_schema_one_and_registered_profiles() {
    for (text, id) in [
        (BLENDER, "blender"),
        (WIRESHARK, "wireshark"),
        (
            include_str!("../../../SoftwareOS/catalog/inkscape.toml"),
            "inkscape",
        ),
    ] {
        let expected = APPLICATIONS.iter().find(|app| app.id == id).unwrap();
        assert_eq!(parse_manifest(text).unwrap(), expected);
        let commented = text.replace("schema = 1", "schema=1 # supported");
        assert_eq!(parse_manifest(&commented).unwrap(), expected);
    }
}

#[test]
fn reject_invalid_fields_types_and_commands() {
    for (original, replacement) in [
        ("schema = 1", "schema = 2"),
        ("schema = 1", "schema = true"),
        ("schema = 1", "schema = 1.0"),
        ("schema = 1", "schema = 1\nschema = 1"),
        ("schema = 1", "schema = 1\nroot = true"),
        ("schema = 1", "schema = 1\n[extra]"),
        ("schema = 1", "schema = 1\ncommand = '/bin/sh'"),
        (
            "schema = 1",
            "schema = 1\nenv = { LD_PRELOAD = '/tmp/x.so' }",
        ),
        ("schema = 1", "schema = 1\npre_exec = ['/usr/bin/id']"),
        ("schema = 1", "schema = 1\nuser = 'root'"),
        ("schema = 1", "schema = 1\nservices = ['sshd.service']"),
        ("id = \"blender\"", "id = 'other'"),
        ("name = \"Blender\"", ""),
        ("Blender", "Alias"),
        ("/usr/bin/blender", "../usr/bin/blender"),
        ("/usr/bin/blender", "/usr/bin/../bin/blender"),
        ("/usr/bin/blender", "/usr/bin/sh"),
        ("/usr/bin/blender", "/usr/bin/blender;id"),
        ("/usr/bin/blender", "/usr/bin/blender --python /tmp/x.py"),
        ("/usr/bin/blender", "$(id)"),
        ("/usr/bin/blender", "/usr/bin/wireshark"),
        ("\"/usr/bin/blender\"", "['/bin/sh', '-c', 'id']"),
        ("args = []", "args = ['--python-expr']"),
        ("args = []", "args = false"),
        ("packages = [\"blender\"]", "packages = ['other']"),
        ("wayland", "x11"),
        ("graphics", "offline-analysis"),
    ] {
        let altered = BLENDER.replace(original, replacement);
        assert_ne!(altered, BLENDER);
        assert!(parse_manifest(&altered).is_err(), "{replacement}");
    }
    assert!(parse_manifest(&WIRESHARK.replace(", \"wireshark-cli\"", "")).is_err());
    assert!(parse_manifest(&" ".repeat(MAX_BYTES as usize + 1)).is_err());
}

struct Fixture {
    root: PathBuf,
    installed: BTreeMap<String, String>,
    owner: &'static str,
}

impl Fixture {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let root = std::env::temp_dir().join(format!(
            "softwareos-catalog-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        fs::create_dir(&root).unwrap();
        let fixture = Self {
            root,
            installed: ["blender", "wireshark-qt", "wireshark-cli"]
                .into_iter()
                .map(|name| (name.to_owned(), "1.2-3".to_owned()))
                .collect(),
            owner: "blender",
        };
        for dir in [
            "",
            "usr",
            "usr/share",
            "usr/share/softwareos",
            "usr/share/softwareos/catalog",
            "usr/bin",
        ] {
            let path = fixture.root.join(dir);
            if !dir.is_empty() {
                fs::create_dir(&path).unwrap();
            }
            permissions(path, 0o700);
        }
        fixture.manifest("a.toml", WIRESHARK);
        fixture.manifest("b.toml", BLENDER);
        for app in APPLICATIONS {
            let executable = fixture.path(app.executable);
            fs::write(&executable, b"fixture only").unwrap();
            permissions(executable, 0o755);
        }
        fixture
    }

    fn path(&self, absolute: &str) -> PathBuf {
        self.root.join(absolute.strip_prefix('/').unwrap())
    }

    fn manifest(&self, name: &str, text: &str) {
        let path = self.path(CATALOG).join(name);
        fs::write(&path, text).unwrap();
        permissions(path, 0o644);
    }

    fn system(&self) -> System<'_> {
        System {
            root: &self.root,
            uid: fs::metadata(&self.root).unwrap().uid(),
        }
    }

    fn load(&self) -> io::Result<Vec<Entry>> {
        load_from(&self.system(), self)
    }
}

fn permissions(path: PathBuf, mode: u32) {
    fs::set_permissions(path, fs::Permissions::from_mode(mode)).unwrap();
}

impl Drop for Fixture {
    fn drop(&mut self) {
        fs::remove_dir_all(&self.root).unwrap();
    }
}

impl Packages for Fixture {
    fn installed(&self) -> io::Result<BTreeMap<String, String>> {
        Ok(self.installed.clone())
    }

    fn owner(&self, executable: &str) -> io::Result<String> {
        match executable {
            "/usr/bin/blender" => Ok(self.owner.into()),
            "/usr/bin/wireshark" => Ok("wireshark-qt".into()),
            "/usr/bin/inkscape" => Ok("inkscape".into()),
            _ => panic!("unexpected owner query"),
        }
    }
}

#[test]
fn order_by_id_and_disable_only_the_incomplete_entry() {
    let mut fixture = Fixture::new();
    let ready = fixture.load().unwrap();
    assert_eq!(ready.len(), 2);
    assert_eq!(ready[0].version(), Some("1.2-3"));
    assert!(ready.iter().all(Entry::is_available));
    assert_eq!(ready[0].application().id, "blender");
    fixture.installed.remove("wireshark-cli");
    let partial = fixture.load().unwrap();
    assert_eq!(partial[0], ready[0]);
    assert_eq!(partial[1].missing_packages(), ["wireshark-cli"]);
    assert!(!partial[1].is_available());
    fixture.installed.remove("wireshark-qt");
    fs::remove_file(fixture.path("/usr/bin/wireshark")).unwrap();
    assert_eq!(
        fixture.load().unwrap()[1].missing_packages(),
        ["wireshark-qt", "wireshark-cli"]
    );
}

#[test]
fn duplicate_ids_are_invalid_even_if_uninstalled() {
    let mut fixture = Fixture::new();
    fixture.installed.clear();
    fixture.manifest("second.toml", BLENDER);
    assert!(
        fixture
            .load()
            .unwrap_err()
            .to_string()
            .contains("duplicate ID")
    );
}

#[test]
fn reject_missing_wrongly_owned_and_unsafe_files() {
    let mut fixture = Fixture::new();
    fixture.owner = "unexpected";
    assert!(fixture.load().is_err());
    fixture.owner = "blender";
    for mode in [0o775, 0o757, 0o644, 0o4755, 0o2755] {
        permissions(fixture.path("/usr/bin/blender"), mode);
        assert_eq!(
            fixture.load().unwrap_err().kind(),
            ErrorKind::PermissionDenied
        );
    }
    permissions(fixture.path("/usr/bin/blender"), 0o755);
    let wrong_uid = fixture.system().uid.wrapping_add(1);
    assert!(
        check_node(
            &fixture.path("/usr/bin/blender"),
            wrong_uid,
            Kind::Executable
        )
        .is_err()
    );
    assert!(fixture.load().is_ok());
    fs::remove_file(fixture.path("/usr/bin/blender")).unwrap();
    assert!(fixture.load().is_err());
}

#[test]
fn reject_links_and_writable_ancestors_and_manifests() {
    for name in [
        "/usr/bin",
        "/usr/bin/blender",
        CATALOG,
        "/usr/share/softwareos/catalog/a.toml",
    ] {
        let fixture = Fixture::new();
        let path = fixture.path(name);
        permissions(path.clone(), 0o777);
        assert_eq!(
            fixture.load().unwrap_err().kind(),
            ErrorKind::PermissionDenied
        );
        permissions(path.clone(), 0o755);
        let moved = fixture.root.join("trusted");
        fs::rename(&path, &moved).unwrap();
        symlink(moved, path).unwrap();
        assert_eq!(
            fixture.load().unwrap_err().kind(),
            ErrorKind::PermissionDenied
        );
    }
}

#[test]
fn invalid_entry_prevents_a_partial_catalog() {
    let fixture = Fixture::new();
    fixture.manifest("a.toml", "invalid");
    assert!(fixture.load().is_err());
    fs::remove_dir_all(fixture.path(CATALOG)).unwrap();
    fs::create_dir(fixture.path(CATALOG)).unwrap();
    assert!(fixture.load().is_err());
}

#[test]
fn package_inventory_failure_is_not_a_missing_package() {
    struct Broken;

    impl Packages for Broken {
        fn installed(&self) -> io::Result<BTreeMap<String, String>> {
            Err(Error::other("inventory unavailable"))
        }

        fn owner(&self, _: &str) -> io::Result<String> {
            panic!("failed inventory cannot authorize owner queries");
        }
    }

    let fixture = Fixture::new();
    assert_eq!(
        load_from(&fixture.system(), &Broken)
            .unwrap_err()
            .to_string(),
        "inventory unavailable"
    );
}

#[test]
#[ignore = "requires a provisioned Arch installation with a real local pacman database"]
fn local_arch_package_queries() {
    assert!(Pacman.installed().unwrap().contains_key("pacman"));
    assert_eq!(Pacman.owner(PACMAN).unwrap(), "pacman");
}

#[test]
fn alternative_catalog_checks_packages_and_owner() {
    let mut fixture = Fixture::new();
    fs::remove_file(fixture.path(CATALOG).join("a.toml")).unwrap();
    fixture.manifest(
        "b.toml",
        include_str!("../../../SoftwareOS/catalog/inkscape.toml"),
    );
    let entries = fixture.load().unwrap();
    assert_eq!(entries.len(), 1);
    assert_eq!(entries[0].missing_packages(), ["inkscape"]);
    fixture.installed.insert("inkscape".into(), "1.0-1".into());
    let entries = fixture.load().unwrap();
    assert_eq!(entries[0].application().id, "inkscape");
    assert!(entries[0].is_available());
}

// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

use super::*;
use std::os::unix::fs::{PermissionsExt, symlink};
use std::sync::atomic::{AtomicUsize, Ordering};

// Synthetic profiles keep validation tests independent of the live image selection.
const EDITOR: &str = r#"schema = 1
id = "editor"
name = "Editor"
packages = ["editor"]
executable = "/usr/bin/editor"
args = []
display = "wayland"
profile = "graphics"
"#;
const VIEWER: &str = r#"schema = 1
id = "viewer"
name = "Viewer"
packages = ["viewer-ui", "viewer-data"]
executable = "/usr/bin/viewer"
args = []
display = "wayland"
profile = "documents"
"#;
const REGISTRY: &[Application] = &[
    Application {
        id: "editor",
        name: "Editor",
        packages: &["editor"],
        executable: "/usr/bin/editor",
        profile: "graphics",
    },
    Application {
        id: "viewer",
        name: "Viewer",
        packages: &["viewer-ui", "viewer-data"],
        executable: "/usr/bin/viewer",
        profile: "documents",
    },
];

#[test]
fn supplied_toml_matches_schema_one_and_registered_profiles() {
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
    let config = fs::read_to_string(root.join("profiles/live/applications.toml"))
        .unwrap()
        .parse::<Table>()
        .unwrap();
    let mut ids: Vec<_> = ["applications", "menu_only"]
        .iter()
        .filter_map(|key| config.get(*key))
        .flat_map(|list| list.as_array().unwrap())
        .map(|v| v.as_str().unwrap())
        .collect();
    ids.sort();
    assert_eq!(
        ids,
        APPLICATIONS.iter().map(|app| app.id).collect::<Vec<_>>()
    );
    for item in fs::read_dir(root.join("SoftwareOS/catalog")).unwrap() {
        let path = item.unwrap().path();
        if path.extension().is_some_and(|ext| ext == "toml") {
            let text = fs::read_to_string(&path).unwrap();
            let id = path.file_stem().unwrap().to_str().unwrap();
            let expected = APPLICATIONS.iter().find(|app| app.id == id);
            assert_eq!(parse_manifest(&text).ok(), expected, "{id}");
        }
    }
    for (text, expected) in [(EDITOR, &REGISTRY[0]), (VIEWER, &REGISTRY[1])] {
        let commented = text.replace("schema = 1", "schema=1 # supported");
        assert_eq!(parse_against(&commented, REGISTRY).unwrap(), expected);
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
        ("id = \"editor\"", "id = 'other'"),
        ("name = \"Editor\"", ""),
        ("Editor", "Alias"),
        ("/usr/bin/editor", "../usr/bin/editor"),
        ("/usr/bin/editor", "/usr/bin/../bin/editor"),
        ("/usr/bin/editor", "/usr/bin/sh"),
        ("/usr/bin/editor", "/usr/bin/editor;id"),
        ("/usr/bin/editor", "/usr/bin/editor --python /tmp/x.py"),
        ("/usr/bin/editor", "$(id)"),
        ("/usr/bin/editor", "/usr/bin/viewer"),
        ("\"/usr/bin/editor\"", "['/bin/sh', '-c', 'id']"),
        ("args = []", "args = ['--python-expr']"),
        ("args = []", "args = false"),
        ("packages = [\"editor\"]", "packages = ['other']"),
        ("wayland", "x11"),
        ("graphics", "documents"),
    ] {
        let altered = EDITOR.replace(original, replacement);
        assert_ne!(altered, EDITOR);
        assert!(parse_against(&altered, REGISTRY).is_err(), "{replacement}");
    }
    assert!(parse_against(&VIEWER.replace(", \"viewer-data\"", ""), REGISTRY).is_err());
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
            installed: ["editor", "viewer-ui", "viewer-data"]
                .into_iter()
                .map(|name| (name.to_owned(), "1.2-3".to_owned()))
                .collect(),
            owner: "editor",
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
        fixture.manifest("a.toml", VIEWER);
        fixture.manifest("b.toml", EDITOR);
        for app in REGISTRY {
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
        load_from(&self.system(), self, REGISTRY)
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
            "/usr/bin/editor" => Ok(self.owner.into()),
            "/usr/bin/viewer" => Ok("viewer-ui".into()),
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
    assert_eq!(ready[0].application().id, "editor");
    fixture.installed.remove("viewer-data");
    let partial = fixture.load().unwrap();
    assert_eq!(partial[0], ready[0]);
    assert_eq!(partial[1].missing_packages(), ["viewer-data"]);
    assert!(!partial[1].is_available());
    fixture.installed.remove("viewer-ui");
    fs::remove_file(fixture.path("/usr/bin/viewer")).unwrap();
    assert_eq!(
        fixture.load().unwrap()[1].missing_packages(),
        ["viewer-ui", "viewer-data"]
    );
}

#[test]
fn duplicate_ids_are_invalid_even_if_uninstalled() {
    let mut fixture = Fixture::new();
    fixture.installed.clear();
    fixture.manifest("second.toml", EDITOR);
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
    fixture.owner = "editor";
    for mode in [0o775, 0o757, 0o644, 0o4755, 0o2755] {
        permissions(fixture.path("/usr/bin/editor"), mode);
        assert_eq!(
            fixture.load().unwrap_err().kind(),
            ErrorKind::PermissionDenied
        );
    }
    permissions(fixture.path("/usr/bin/editor"), 0o755);
    let wrong_uid = fixture.system().uid.wrapping_add(1);
    assert!(
        check_node(
            &fixture.path("/usr/bin/editor"),
            wrong_uid,
            Kind::Executable
        )
        .is_err()
    );
    assert!(fixture.load().is_ok());
    fs::remove_file(fixture.path("/usr/bin/editor")).unwrap();
    assert!(fixture.load().is_err());
}

#[test]
fn reject_links_and_writable_ancestors_and_manifests() {
    for name in [
        "/usr/bin",
        "/usr/bin/editor",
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
        load_from(&fixture.system(), &Broken, REGISTRY)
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
    fixture.installed.remove("editor");
    let entries = fixture.load().unwrap();
    assert_eq!(entries.len(), 1);
    assert_eq!(entries[0].missing_packages(), ["editor"]);
    fixture.installed.insert("editor".into(), "1.0-1".into());
    let entries = fixture.load().unwrap();
    assert_eq!(entries[0].application().id, "editor");
    assert!(entries[0].is_available());
}

<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# I02 inventory comparison

**24 December 2026** · Opus on `i02/inventory-compare` from `62e2243`, in the worktree `/home/alice/softwareos-opus-i02-inventory`. This is item 2 of the standing Opus assignment on the coordination board, preparation for I02 "Validate installed preview". [The comparison](https://github.com/GetSoftwareOS/SoftwareOS/blob/5357657271f8ee53155e0596648dd6e188cf33e9/tools/compare_inventory.py) reads saved package inventories and the lock offline and reports missing, extra, drifted, duplicate and malformed entries. It mounts, extracts, builds and boots nothing, needs no guest and uses only the Python standard library. It does not import or depend on H01 code. **I02 stays open.** Its prerequisites D02, D03 and H01 have not passed, so no installed preview has been qualified with this tool.

Changed paths: `tools/compare_inventory.py`, `tests/build/test_compare_inventory.py`, this handoff and a new section at the end of PROGRESS.md. The lock, image, installer, selector, README, backlog and Makefile are unchanged.

## Interface

```sh
# Licensed under GPL-3.0-or-later
python3 -I -B tools/compare_inventory.py --lock ARTIFACTS/arch-x86_64.json \
    live=ARTIFACTS/pkglist.x86_64.txt installed=SAVED/installed.txt \
    --build out/d01/build-XXXX/build.json --sums ARTIFACTS/SHA256SUMS
python3 -I -B tools/compare_inventory.py live=A/pkglist.x86_64.txt other=B/pkglist.x86_64.txt
python3 -I -B tools/compare_inventory.py --json --lock locks/arch-x86_64.json db=UNPACKED_DATABASE
```

Each inventory is `LABEL=PATH`. A label is a letter followed by up to 31 letters, digits, `.`, `_` or `-`. `lock` is reserved.

- **A regular file** is a package list. Each line is one package name, one space and its version, with LF line endings. B02 saves this as `pkglist.x86_64.txt`, and `pacman -Q` prints the same format.
- **A folder** is a saved pacman database, either the folder that holds `local/` or `local/` itself. Each `local/NAME-VERSION/desc` must give exactly one `%NAME%` and one `%VERSION%`, and they must agree with the folder name. Other files such as `files`, `mtree`, `install` and `ALPM_DB_VERSION` are ignored.

With `--lock`, the lock's `live: true` packages are the reference. Every inventory is compared with the lock, and the inventories are also compared with the first one. Without `--lock`, the first inventory is the reference and a note says so.

`--build` names a D01 or D03 `build.json`. With `--lock`, its `lock_sha256` must be the given lock's digest. With `--sums`, B02's `SHA256SUMS` must list its `iso_sha256` under a `.iso` name. Each given package list or lock whose file name `SHA256SUMS` lists must have that digest. Database folders are not checked against `SHA256SUMS`.

| Exit | Verdict | Meaning |
| --- | --- | --- |
| 0 | `MATCH` | Every inventory has exactly the reference's names and versions, and the given build record and checksums link |
| 1 | `DIFFERENT` | Names or versions differ, or the build record or checksums name other files |
| 1 | `INVALID` | An inventory, the lock, the build record or the checksum file is malformed |
| 2 | — | Invalid options. Nothing goes to standard output. |
| 3 | `UNREADABLE` | An input is missing, unreadable, oversized, not UTF-8, invalid JSON, a symbolic link or not the expected kind |

The worst kind found sets the verdict: unreadable, then invalid, then difference. Notes never change it. The text report lists every reason, then the differences by inventory and kind, at most 50 rows each followed by a count of the rest. `--json` prints all rows.

### Python

```python
# Licensed under GPL-3.0-or-later
import compare_inventory

result = compare_inventory.compare({"live": "pkglist.x86_64.txt", "installed": "pacman"},
                                   lock="arch-x86_64.json", build="build.json", sums="SHA256SUMS")
lines = compare_inventory.render(result)
document = compare_inventory.as_json(result)
status = compare_inventory.EXIT[result["verdict"]]
```

`compare` never raises for bad input files. It raises `ValueError` only for invalid labels or when fewer than two inventories are given without a lock. A difference row is `(code, name, version, reference version)`.

## Safety and limits

- Paths are opened read-only with `O_NOFOLLOW` and `O_NONBLOCK`. Inside a database, folders and `desc` files are opened relative to their parent's descriptor, so no symbolic link is followed at any depth. Symbolic links, devices and pipes are refused from `lstat` before opening. A path swapped after that check is refused again from `O_NOFOLLOW` or `fstat`.
- Files are limited to 8 MiB, `desc` files to 1 MiB and inventories to 20,000 entries. The real B02 list is about 9 KiB with 484 entries and the lock about 260 KiB.
- JSON with a repeated key, `NaN` or `Infinity` is unreadable.
- Output holds only labels, line numbers, counts, fixed messages and package names and versions that match the patterns below. A database folder name is shown only when it uses the same characters. Other text from the inputs never reaches the output.
- Package names match `[a-z0-9@_+][a-z0-9@._+-]{0,127}`, the lowercase Arch rule that `build/resolve.py` also applies. Versions match `[epoch:]pkgver-pkgrel` with `pkgrel` digits and an optional `.N`.

## Reasons

| Code | Kind | Message |
| --- | --- | --- |
| `path-missing` | unreadable | The path does not exist. |
| `path-unreadable` | unreadable | The path cannot be opened or read. |
| `not-regular-file` | unreadable | The path is a symbolic link or not a regular file or folder. |
| `too-large` | unreadable | The file is larger than the fixed limit. |
| `not-utf8` | unreadable | The file is not UTF-8 text. |
| `not-a-database` | unreadable | The folder holds no pacman local/ database. |
| `too-many-entries` | unreadable | The inventory has more than 20000 entries. |
| `invalid-json` | unreadable | The file is not one JSON object without repeated keys. |
| `malformed-entry` | invalid | An entry is not one package name and version. |
| `duplicate-entry` | invalid | The same package and version is listed more than once. |
| `duplicate-name` | invalid | A package name is listed with more than one version. |
| `entry-name-mismatch` | invalid | A database folder name differs from its desc file. |
| `unsafe-entry` | invalid | A database entry is a symbolic link or special file. |
| `empty-inventory` | invalid | The inventory lists no packages. |
| `lock-malformed` | invalid | A lock entry lacks a valid name, version or live flag, or repeats a name. |
| `build-malformed` | invalid | The build record lacks valid lock and ISO digests. |
| `sums-malformed` | invalid | A SHA256SUMS line is not a digest, two spaces and a unique file name. |
| `missing` | difference | A reference package is absent. |
| `extra` | difference | A package is not in the reference. |
| `version-drift` | difference | A package has another version than the reference. |
| `build-only-package` | difference | A package the lock keeps out of the live image is present. |
| `lock-digest-differs` | difference | The build record names another lock. |
| `iso-not-in-sums` | difference | SHA256SUMS does not list the build record's ISO. |
| `digest-mismatch` | difference | A file differs from its SHA256SUMS digest. |
| `order-differs` | note | The package list is not sorted by name. Order does not affect the result. |
| `lock-not-given` | note | No lock was given, so the first inventory is the reference. |
| `sums-unused` | note | SHA256SUMS lists none of the given files. |

## Expected differences

These follow from the current code. Each is either excluded by design or would be a defect.

| Comparison | Expected | Why |
| --- | --- | --- |
| B02 list against its lock | Identical | `build/image.py` already refuses an ISO whose listing differs from the lock's live packages, comparing sorted lines. |
| B02 list against another build's list | Identical only for the same lock | The tool reports the packages a lock change added or removed. |
| Lock build-only packages | Absent from every inventory | The 10 `live: false` packages on `62e2243` (`archiso`, `grub`, `erofs-utils` and others) build the image but are not installed in it. One that appears is reported as `build-only-package`. |
| D01 installed database against the live list | Identical | `build/installed.py` extracts the verified live root and changes files only. It adds or removes no packages. |
| Files changed by D01 | Not compared | D01 removes `selector.conf` and the archiso initramfs drop-in, empties `machine-id`, writes `fstab`, adds the storage check or the state scripts and, in login mode, replaces `/usr/bin/softwareos-selector` from `target/release`. None of these change a package name or version. File integrity needs a separate check, such as `pacman -Qkk` in a guest. |
| Database location | Since 25 December only a package list, see [ADR 0012](../adr/0012.md). Before: moved, same content | D01 moved `var/lib/pacman` to `usr/lib/sysimage/pacman`. `var/lib/pacman` becomes a symbolic link, or in login mode an empty folder with a read-only bind mount. Point the tool at a copy of `usr/lib/sysimage/pacman`, or save `pacman -Q` output. A copy that keeps the link at `var/lib/pacman` is refused as `not-regular-file`. |
| Order | Ignored | B02's `--compare` checks listings byte for byte, so two builds with the same packages in another order fail there. This tool notes `order-differs` and still compares the sets. |
| Line endings | LF only | `build/image.py` uses `splitlines()`, which also accepts CR LF and other separators. This tool reports such lines as `malformed-entry`, because `pacman -Q` and mkarchiso never write them. |

## Evidence

**Unit evidence** — `tests/build/test_compare_inventory.py` has 66 tests in 10 classes using synthetic lists, pacman databases, locks, build records and checksum files in temporary folders. They cover matches in both formats and without a lock, shuffled order, every difference and malformed case above, symbolic links, pipes and paths swapped between the check and the open, a record of every `open` and `read` showing that pipes, devices and oversized files are never opened or read, the verdict when several kinds of problem occur, untrusted text with terminal escapes in every input, the command line, exit codes and an isolated subprocess run. Contract tests check that the checked-in lock loads without problems, that a listing built from it the way `build/image.py` expects matches it, and that the B02 and D01 source still writes the formats and paths the tool reads. A coverage test requires every reason code to be raised in the tool, named in the tests and listed here.

`make check` passed 479 Python tests (66 new, with the 2 expected failures in `test_hardware_edge_cases.py` and the opt-in live EGL test skipped) and 40 Rust tests, with the optional Arch query ignored. `python3 -B tests/build/independent.py` passed 38 Rust tests. REUSE lint found 250 of 250 files compliant. Logs are in the worktree's private `out/i02-inventory/`.

**Saved B02 and D01 files** — read-only runs on files already in the primary checkout's private `out/`:

- B02 build `out/b02/build-z_uxju44` with its own lock copy, D01 build `out/d01/build-myx_miw5/build.json` and that B02 `SHA256SUMS`: `MATCH` with 484 live and 10 build-only packages. The D01 record's ISO and lock digests both link.
- The newer B02 build `out/b02/build-9yecdpd4` and its lock copy against the older list: `DIFFERENT`. The older list lacks five `linux-firmware-*` split packages at `20261124-1`, and its digest is not the one in the newer `SHA256SUMS`. That lock copy has 489 live packages, while the lock on `62e2243` has 484. It is not on main, so these firmware packages are not part of this branch.
- The same D01 record against the newer lock copy: `lock-digest-differs`.
- The `desc` parser on this host's own pacman database gave exactly the set `pacman -Q` prints, with no problems. Only counts were compared and nothing was saved.

**Planted faults** — 50 faults were planted one at a time in a scratch copy of the tool, each a plausible mistake in parsing, link safety, limits, lock handling, checksum links, verdict order or output. The first run caught 44. Five of the misses showed real gaps and got new tests: a lowercase `desc` key next to valid fields, invalid UTF-8 in a `desc` field other than the name, a pipe or device opened before it was refused, an oversized file read before it was refused, and an unreadable input reported as only invalid. The final run caught 49. The remaining fault replaces the `lstat` check on a database entry with a check that follows links. It is equivalent, because the `O_NOFOLLOW` open that follows still refuses the link.

## Limitations

- No installed root has been read. D01 keeps only `installed.raw`, and reading its database would need a mount or a file system parser, which this task excludes. The installed side is tested with synthetic databases in D01's layout.
- Package names and versions only. File contents, ownership, signatures and package file digests are out of scope. The lock's `sha256` fields are checked by B02 and D01 already.
- A `SHA256SUMS` entry is matched by file name. Renamed copies are noted as `sums-unused` rather than checked.

## For I02 qualification

Run this after D02, D03 and H01 pass, on the candidate that will be documented:

1. Keep B02's `pkglist.x86_64.txt`, `arch-x86_64.json` and `SHA256SUMS` from the build that made the ISO.
2. In a disposable guest booted from the installed disk, copy `usr/share/softwareos/packages` from the installed root without following links.
3. Run `tools/compare_inventory.py --lock ARTIFACTS/arch-x86_64.json live=ARTIFACTS/pkglist.x86_64.txt installed=SAVED --build BUILD/build.json --sums ARTIFACTS/SHA256SUMS`. Any result other than `MATCH` blocks qualification until explained.

## State and review

**Ready for review** as a local commit on `i02/inventory-compare`. It is not pushed. The next safe action for Codex is to review the tool and decide whether I02's acceptance should cite it. No shared files, guest slots or benchmark slots were used or reserved. Opus continues with item 3, `i02/recovery-plan`.

| Reviewer | Revision | Verdict |
| --- | --- | --- |
| — | — | Pending |

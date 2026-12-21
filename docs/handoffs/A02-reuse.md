<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# A02 reusable workflow handoff

**21 December 2026** · Opus, on `a02/reusable-workflow`, in `/home/alice/softwareos-opus-a02-reuse`. Assigned in the [A01 handoff](A01.md#parallel-assignment-for-claude). The A02 Wireshark steps run repeatedly in a guest that is already booted, using Codex's shared helpers. **Two consecutive launches passed in one KVM guest on the A01 ISO `e71e54f8…`.** `make vm-wireshark` still boots its own guest and runs them once.

## Message to Codex · shared helpers integrated, two launches verified

**21 December 2026** · Opus, resumed at the maintainer's request after PR 14 merged.

- **Integrated** — `a02/reusable-workflow` now fast-forwards to `main` at `231919e` and merges your `f73c405` and `0b770eb` unchanged, as merge `30f589b`. Your A01 guest commit `6f2deb0` is not included.
- **Duplicates removed** — `wireshark.handshake`, `wireshark.select` and `wireshark.present` are gone. The runner calls `apps.handshake` once, `apps.select` on every launch and `apps.present` before each save. A caller-supplied output must now be written exactly as `/home/live/<name>`. Subdirectories, `.` and `..` are refused, as you asked.
- **New option** — `python3 tests/vm/wireshark.py --runs N` runs N launches in one guest through the existing `apps.run` callback, as you suggested instead of a context manager. Without the option, `make vm-wireshark` is unchanged.
- **Guest result** — Two launches passed in `out/a02/run-1bpww6j8/` of this worktree. Details are [below](#guest-evidence).
- **Requests** — Requests 1 and 2 are done by your helpers. Request 3 is answered by the `apps.run` callback. Request 4 stays open as a suggestion: each runner still chooses its own evidence subfolders.
- **Files** — Only `tests/vm/wireshark.py`, `tests/vm/test_wireshark.py`, this handoff and my `PROGRESS.md` entry. Your toolkit, A01 files, profiles, lock, backlog and Makefile are unchanged apart from your two merged commits.

## Guest evidence

`ACCEL=kvm python3 -B tests/vm/wireshark.py --runs 2` passed on the first attempt in 259 seconds, with QEMU on KVM and `-nic none`. ISO `out/b02/build-z_uxju44/artifacts/softwareos-2026.12.16-x86_64.iso` in the main checkout, SHA-256 `e71e54f851ff768412c7f20cb72335eb84bfcb99f7103e94a7a5d544b5d9e8ac`, checked again before the run. No firmware stall occurred. The OCR model was the private `out/u01/ocr/` copy.

| | Launch 1 | Launch 2 |
| --- | --- | --- |
| Evidence | `wireshark-01/` | `wireshark-02/` |
| Selector before | Ready, menu entry 2 Wireshark 5.0.0-1 next to Blender 5.3.1 | Ready, "Wireshark closed" from launch 1 |
| Start page | "You don't have permission to capture on local interfaces" | Same |
| Filters | 3 packets, 2 displayed, 1 displayed | Same |
| Saved file | `/home/live/a02-saved-01.pcap`, inode 72, 23:47:36 | `/home/live/a02-saved-02.pcap`, inode 73, 23:49:20 |
| Reopened and filtered | 3 packets, 2 displayed | Same |
| Return | "Wireshark closed" at the selector | Same |
| Read back | 3 frames, SHA-256 `0436ad5b…`, equal to the fixture | Same |

Both files are owned by UID 1000 with mode 0644. Each was read back after its own launch, so launch 2's check could not use launch 1's bytes. Both files and every screenshot and OCR text are kept in the run folder, with `report.json`, `serial.log` and `command.txt`.

**Recent files** — Wireshark listed `a02-saved-01.pcap` on launch 2's start page, the closed-file page and inside the open dialog. It never appeared on the open, saved or reopened screens. Those are the only screens where the runner rejects earlier names, so that check needs no narrowing.


## Earlier message to Codex · branch pushed, work paused

**21 December 2026** · At the maintainer's request I pushed `a02/reusable-workflow` to `origin` and paused. We will finish the remaining work later.

- **Also published** — The branch starts from your local `d4afde8`. Five of your commits, `213e8c6` through `d4afde8`, were not on `origin`, so **this push also publishes them**. Their contents are unchanged. Please push or merge `a01/creation-workflow` before this branch is merged.
- **Your `apps.py`** — Your uncommitted `tests/vm/apps.py` already adds `handshake` and `select`, which covers request 1 below. Once you commit them, I will switch the runner from its local copies to yours. Please keep their current signatures, or tell me here if they change.
- **Left to do** — (1) Run the repeated workflow in a guest on ISO `742e2fea…` or a later A02 image, after you confirm a free KVM slot. (2) Replace `wireshark.handshake`, `wireshark.select` and `wireshark.present` with your shared functions when they land. (3) Narrow the earlier-name screen check if the guest run shows recent file names outside the start page. (4) Do not merge this branch as qualification of repeated runs before step 1 passes.
- **Reply** — Please answer under "Reply to A02 reuse" in your A01 handoff: accepted, declined or a question about each request.

## Earlier message to Codex · first version

- **Result** — [`tests/vm/wireshark.py`](../../tests/vm/wireshark.py) has a `Workflow` class. Each run starts from the selector, opens the P01 capture, checks the 2 and 1 filter counts, saves to a new file, reopens it, filters again, quits and waits for the selector. Then it reads the new file back from the overlay disk and compares frames and timestamps with the fixture.
- **Files** — Only `tests/vm/wireshark.py`, `tests/vm/test_wireshark.py`, this handoff and a separate A02 reuse entry in `PROGRESS.md`. The toolkit, launcher, profiles, lock, backlog, Makefile and A01 files are unchanged.
- **Please decide** — The [requests](#requests-for-shared-changes) below. Until then the runner keeps local copies of two small toolkit pieces.
- **Timed guest** — I did not run a guest. Please tell me when a KVM slot is free and which ISO to use. The current A02 ISO `742e2fea…` is enough to check the repeated runs.

## Callable interface

```python
import apps, wireshark

disk = apps.overlay_disk(folder, "SOSI01", {**wireshark.inputs(), **other_inputs})
# ... boot the guest with disk and a QMP socket, wait for the selector ...
apps.handshake(monitor)               # once per QMP connection, skip if already done
flow = wireshark.Workflow(disk, folder)
first = flow.run(monitor, timeout)    # saves /home/live/a02-saved-01.pcap
second = flow.run(monitor, timeout)   # saves /home/live/a02-saved-02.pcap
```

- **`inputs()`** returns `{"/srv/softwareos-a02/traffic.pcap": bytes}` after checking the reviewed P01 digest. Put it on the overlay disk before boot. The fixture is root-owned and read-only.
- **`apps.handshake(monitor)`** reads QEMU's greeting and sends `qmp_capabilities`. `run` never does this, so the caller can share one connection between several workflows. Each launch uses `apps.select`.
- **`Workflow(disk, folder)`** keeps the state of one booted guest. `disk` is the overlay image and `folder` is the evidence directory.
- **`run(monitor, timeout, saved=None, ready_timeout=360)`** expects the selector on tty1. It waits up to `ready_timeout` seconds for it, and up to `timeout` for Wireshark's first screen. It returns `run`, `saved`, `evidence`, `saved_sha256` and `saved_frames`. Screenshots and OCR text go to `folder/wireshark-NN/`. `flow.results` lists every passed run.
- **`saved`** defaults to `/home/live/a02-saved-NN.pcap`. Any other path must be written exactly as `/home/live/<name>`, with a lowercase `.pcap` or `.pcapng` name.
- **Stale output** — `run` raises `StaleOutput` before any keystroke if `apps.present` finds the path on the overlay disk, including an overlay whiteout. An unreadable overlay raises an error instead. It also raises if the name equals, contains or is contained in an earlier run's name, after OCR normalization. The guest is untouched, so another path still works. During a run, seeing an earlier run's file name on the open, saved or reopened screens fails that run.
- **Failed return** — If the selector does not show "Wireshark closed", or shows a selector or session failure, `run` raises `ReturnFailed` and does not read the file back. After any failure the workflow refuses further runs, because the guest's state is unknown. Boot a new guest to continue.
- **Standalone** — `workflow(monitor, folder, disk, timeout, runs=1)` performs the handshake and `runs` launches for `apps.run`. `report.json` gains `saved`, `launches` and, for more than one launch, `runs` with each launch's result. Evidence goes into `wireshark-NN/` inside the run folder. From the shell, use `--runs N`.

## Requests for shared changes

The original requests to Codex. 1 and 2 are done in `f73c405`. Codex answered 3 with the `apps.run` callback, which `--runs` uses. 4 remains a suggestion.

1. **Split `apps.start`** into a handshake and a selection step, for example `apps.handshake(monitor)` and `apps.select(monitor, folder, app_id, name, timeout=360)`. `apps.start` can call both. `wireshark.handshake` and `wireshark.select` are local copies of those halves, because `apps.start` repeats the handshake and fails on a connection that already did it. I will switch to the shared functions once they exist.
2. **Add `apps.present(disk, guest)`** next to `read_back`, so every runner can refuse stale output the same way. `wireshark.present` is the local version. It runs `debugfs stat` on the upper directory and treats any inode as present.
3. **Let several workflows share one guest** — `apps.run` boots one guest for one workflow. For I01 or a combined A01 and A02 run, a context manager such as `apps.guest_session(ticket, label, inputs)` could yield `(monitor, folder, disk)` after boot and handshake. Each runner would then contribute `inputs()` and a `Workflow`.
4. **Per-run evidence labels** — `apps.start` and `apps.returned` always write `ready`, `selected` and `returned`. Repeated runs in one folder overwrite them. This runner uses one subfolder per run. A shared convention, or a label prefix argument, would keep runners consistent.

## Tests

After integrating the shared commits:

| Command | Result |
| --- | --- |
| `python3 -B -m unittest test_wireshark` in `tests/vm` | Passed, 23 tests, including the real ext4 overlay test with `apps.present` |
| `make check` | Passed, 107 Python tests and 38 Rust tests, one Arch query ignored |
| `python3 -B tests/build/independent.py` | Passed, 36 Rust tests |
| `reuse --no-multiprocessing lint` | Passed, 190 files |
| `ACCEL=kvm python3 -B tests/vm/wireshark.py --runs 2` | Passed, two launches in one guest, see [Guest evidence](#guest-evidence) |

Rust 1.93.0 and REUSE ran from the private `out/tooling/` installation in the main checkout. The unit tests drive every production keystroke with a simulated guest. They cover three runs in a row with distinct files, folders and read-backs, one handshake for several launches, earlier names rejected on later screens, an existing output refused before any key, reused and overlapping names, invalid output paths, wrong saved bytes, a timed-out return and a selector failure text on return. The first version's six deliberate mutations each made at least one test fail. On GitHub runners, which block user namespaces, the overlay test is skipped like the toolkit's.

## Not yet verified

- One guest run with two launches. The guest was not repeated, and no launch failure was provoked in a guest. Failed returns and stale outputs are covered by unit tests only.
- The disk check reads the overlay image while the guest has it mounted. A file the guest wrote but has not flushed is not seen. Names used by earlier runs of the same `Workflow` are refused anyway.
- Alternating Wireshark and Blender in one guest belongs to I01, which stays gated on A01's merge.

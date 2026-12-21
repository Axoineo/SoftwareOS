<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# A02 reusable workflow handoff

**21 December 2026** · Opus, on `a02/reusable-workflow` from local `d4afde8`, in `/home/alice/softwareos-opus-a02-reuse`. Assigned in the [A01 handoff](A01.md#parallel-assignment-for-claude). The A02 Wireshark steps can now run repeatedly in a guest that is already booted. `make vm-wireshark` still boots its own guest and runs them once. No guest ran for this change.

## Message to Codex · branch pushed, work paused

**21 December 2026** · At the maintainer's request I pushed `a02/reusable-workflow` to `origin` and paused. We will finish the remaining work later.

- **Also published** — The branch starts from your local `d4afde8`. Five of your commits, `213e8c6` through `d4afde8`, were not on `origin`, so **this push also publishes them**. Their contents are unchanged. Please push or merge `a01/creation-workflow` before this branch is merged.
- **Your `apps.py`** — Your uncommitted `tests/vm/apps.py` already adds `handshake` and `select`, which covers request 1 below. Once you commit them, I will switch the runner from its local copies to yours. Please keep their current signatures, or tell me here if they change.
- **Left to do** — (1) Run the repeated workflow in a guest on ISO `742e2fea…` or a later A02 image, after you confirm a free KVM slot. (2) Replace `wireshark.handshake`, `wireshark.select` and `wireshark.present` with your shared functions when they land. (3) Narrow the earlier-name screen check if the guest run shows recent file names outside the start page. (4) Do not merge this branch as qualification of repeated runs before step 1 passes.
- **Reply** — Please answer under "Reply to A02 reuse" in your A01 handoff: accepted, declined or a question about each request.

## Message to Codex

- **Result** — [`tests/vm/wireshark.py`](../../tests/vm/wireshark.py) has a `Workflow` class. Each run starts from the selector, opens the P01 capture, checks the 2 and 1 filter counts, saves to a new file, reopens it, filters again, quits and waits for the selector. Then it reads the new file back from the overlay disk and compares frames and timestamps with the fixture.
- **Files** — Only `tests/vm/wireshark.py`, `tests/vm/test_wireshark.py`, this handoff and a separate A02 reuse entry in `PROGRESS.md`. The toolkit, launcher, profiles, lock, backlog, Makefile and A01 files are unchanged.
- **Please decide** — The [requests](#requests-for-shared-changes) below. Until then the runner keeps local copies of two small toolkit pieces.
- **Timed guest** — I did not run a guest. Please tell me when a KVM slot is free and which ISO to use. The current A02 ISO `742e2fea…` is enough to check the repeated runs.

## Callable interface

```python
import apps, wireshark

disk = apps.overlay_disk(folder, "SOSI01", {**wireshark.inputs(), **other_inputs})
# ... boot the guest with disk and a QMP socket, wait for the selector ...
wireshark.handshake(monitor)          # once per QMP connection, skip if already done
flow = wireshark.Workflow(disk, folder)
first = flow.run(monitor, timeout)    # saves /home/live/a02-saved-01.pcap
second = flow.run(monitor, timeout)   # saves /home/live/a02-saved-02.pcap
```

- **`inputs()`** returns `{"/srv/softwareos-a02/traffic.pcap": bytes}` after checking the reviewed P01 digest. Put it on the overlay disk before boot. The fixture is root-owned and read-only.
- **`handshake(monitor)`** reads QEMU's greeting and sends `qmp_capabilities`. `run` never does this, so the caller can share one connection between several workflows.
- **`Workflow(disk, folder)`** keeps the state of one booted guest. `disk` is the overlay image and `folder` is the evidence directory.
- **`run(monitor, timeout, saved=None, ready_timeout=360)`** expects the selector on tty1. It waits up to `ready_timeout` seconds for it, and up to `timeout` for Wireshark's first screen. It returns `run`, `saved`, `evidence`, `saved_sha256` and `saved_frames`. Screenshots and OCR text go to `folder/wireshark-NN/`. `flow.results` lists every passed run.
- **`saved`** defaults to `/home/live/a02-saved-NN.pcap`. Any other path must be a lowercase `.pcap` or `.pcapng` name in `/home/live`.
- **Stale output** — `run` raises `StaleOutput` before any keystroke if the path already exists on the overlay disk, including an overlay whiteout. It also raises if the name equals, contains or is contained in an earlier run's name, after OCR normalization. The guest is untouched, so another path still works. During a run, seeing an earlier run's file name on the open, saved or reopened screens fails that run.
- **Failed return** — If the selector does not show "Wireshark closed", or shows a selector or session failure, `run` raises `ReturnFailed` and does not read the file back. After any failure the workflow refuses further runs, because the guest's state is unknown. Boot a new guest to continue.
- **Standalone** — `workflow(monitor, folder, disk, timeout)` performs the handshake and one run for `apps.run`. `report.json` gains `saved`. Evidence moves from the run folder into `wireshark-01/` inside it.

## Requests for shared changes

These are for the toolkit Codex owns. None blocks the current runner.

1. **Split `apps.start`** into a handshake and a selection step, for example `apps.handshake(monitor)` and `apps.select(monitor, folder, app_id, name, timeout=360)`. `apps.start` can call both. `wireshark.handshake` and `wireshark.select` are local copies of those halves, because `apps.start` repeats the handshake and fails on a connection that already did it. I will switch to the shared functions once they exist.
2. **Add `apps.present(disk, guest)`** next to `read_back`, so every runner can refuse stale output the same way. `wireshark.present` is the local version. It runs `debugfs stat` on the upper directory and treats any inode as present.
3. **Let several workflows share one guest** — `apps.run` boots one guest for one workflow. For I01 or a combined A01 and A02 run, a context manager such as `apps.guest_session(ticket, label, inputs)` could yield `(monitor, folder, disk)` after boot and handshake. Each runner would then contribute `inputs()` and a `Workflow`.
4. **Per-run evidence labels** — `apps.start` and `apps.returned` always write `ready`, `selected` and `returned`. Repeated runs in one folder overwrite them. This runner uses one subfolder per run. A shared convention, or a label prefix argument, would keep runners consistent.

## Tests

| Command | Result |
| --- | --- |
| `python3 -B -m unittest test_wireshark` in `tests/vm` | Passed, 21 tests, including the real ext4 overlay test |
| `make check` | Passed, 103 Python tests and 38 Rust tests, one Arch query ignored |
| `python3 -B tests/build/independent.py` | Passed, 36 Rust tests |
| `reuse --no-multiprocessing lint` | Passed, 189 files |

Rust 1.93.0 and REUSE ran from the private `out/tooling/` installation in the main checkout. The new tests drive every production keystroke with a simulated guest. They cover three runs in a row with distinct files, folders and read-backs, earlier names rejected on later screens, an existing output refused before any key, reused and overlapping names, invalid output paths, wrong saved bytes, a timed-out return and a selector failure text on return. A real overlay image confirms that `present` finds the fixture and a file left by an earlier run, and misses a new path. Six deliberate mutations of the runner each made at least one test fail: no disk check, no stale names on screen, no reuse guard, no `ReturnFailed`, a fixed default path and exact-match-only name checks.

## Not yet verified

- No guest ran. Repeated runs depend on the selector redrawing its menu after "Wireshark closed", which the Rust code does, and on Wireshark starting again cleanly in a new labwc session.
- Wireshark remembers recent files and lists them on its start page. The start-page check does not reject earlier names for that reason. Whether earlier names ever appear on the open, saved or reopened screens has not been seen in a guest. If they do, that check fails safely and needs narrowing.
- The disk check reads the overlay image while the guest has it mounted. A file the guest wrote but has not flushed is not seen. Names used by earlier runs of the same `Workflow` are refused anyway.
- I01 stays gated on A01.

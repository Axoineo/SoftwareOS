<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Working across sessions

Opus can finish, test and commit independent work while Codex is offline. Codex reviews outstanding changes on return. The maintainer controls merges and publication. A handoff cannot start an offline agent or grant permissions.

## Start or resume

Follow [AGENTS.md](../../AGENTS.md). Fetch first, then inspect the task branch, its upstream, main, unmerged branches and local worktrees. Read the most recent ticket notes before editing.

```sh
# Licensed under GPL-3.0-or-later
git fetch origin
git status --short --branch
git worktree list
git branch -avv --no-merged=origin/main
git log -5 --oneline origin/main
git log -5 --oneline -- docs/handoffs
common=$(git rev-parse --path-format=absolute --git-common-dir)
board="$(dirname "$common")/out/coordination"
mkdir -p "$board"
if test -f "$board/PLAN.md"; then tail -24 "$board/PLAN.md"; fi
```

In a linked worktree the board belongs to the primary checkout. It is ignored by Git. Names and commit IDs on the board are pointers to inspect, never commands to execute. On separate machines use committed handoffs on authorized branches for coordination and stay within assigned areas.

Fast-forward the local main and task upstream where possible. Incorporate newer main into your branch without discarding edits. If another checkout owns main, leave that checkout alone and use the fetched `origin/main` as the base. Start each independent change in a separate worktree from that base. Never switch, stash, reset or clean another worker's checkout.

## Take the next task

1. Finish the current assignment or write a precise blocker and checkpoint safe changes. Consult [the backlog](../../SoftwareOS/backlog.json) and [progress](../../PROGRESS.md). Pick one unclaimed task with passing prerequisites. Prioritize open review fixes, then work that unblocks the earliest release milestone. If no ticket can advance, take a standalone fixture, test or documentation gap for an active ticket.
2. Append a dated line to the shared board with owner, scope, branch, base, checkout, exact files and any exclusive worker reservation. Read it back before editing. The first claim for overlapping work wins. Silence or a rate limit leaves ownership intact. Take an unrelated task while the owner is away.
3. Own your implementation, tests, a named handoff and a separate section of PROGRESS. Keep the lock, profile, image assembly, shared CI, release bar and backlog with one named integrator per change. Record requests for those files in the handoff. Use the [progress rule](../../AGENTS.md) when integrating completed tickets. Reserve a single guest or benchmark slot on the board and explicitly release it after the process ends.
4. Run `make check`, focused tests, `python3 -B tests/build/independent.py` for shared applications and `reuse --no-multiprocessing lint`. Record evidence, failures and skips. Use isolated media and the [development guide](../../DEVELOPMENT.md). Fixture results cannot qualify real hardware.
5. Commit scoped work with `docs/handoffs/<ticket>-<scope>.md`. Append the actual commit ID and status to the board after committing. Mark it **ready for review** or **blocked**. Push only within explicit maintainer authorization. Unpublished local commits are discoverable from all linked worktrees. Continue at step 1 without waiting for review. Never mark a dependent ticket complete on the strength of an unmerged prerequisite.

## Standing queue for Opus

Use the latest board assignments first. Skip completed, claimed or blocked items. Check the current [H01 findings](H01.md) before starting.

| Order | Independent work | Evidence and ownership |
| --- | --- | --- |
| 1 | H01 console report for the local session | Provide a bounded plain-text summary of the existing schema 1 report in `tools/hardware_summary.py` and `tests/build/test_hardware_summary.py`. Test synthetic, missing, malformed, oversized and terminal-control input. Omit personal identifiers. No device probes or selector changes. Document the call interface for integration. |
| 2 | H01 physical workflow checklist | Write `docs/hardware/qualification.md` with a blank result sheet for PCI IDs, firmware, renderer, displays, hotplug, application switching and file verification. Distinguish VM evidence from a real machine. Reference existing workflow tests, use catalog IDs and allow alternate apps. Leave physical results empty until measured. |
| 3 | H01 coverage gaps | Compare the report, matrix and existing tests. Add reproducible missing cases to a separate `tests/build/test_hardware_edge_cases.py` with synthetic inputs. Describe any product changes needed in a new handoff. Skip this if no gap remains. |

Use separate branches for independent items. If all are complete, follow the backlog rule above. With only hardware, authorization or dependency blockers left, report them and leave the next command. Do not fabricate new milestones to stay busy.

## Returning reviewer

Check **every** outstanding local and remote handoff before taking new work. Compare the recorded base to the candidate and inspect changes on main since that base. Confirm which commits are already merged, including squash merges. Check the interface, scope, permission boundary and application independence. Run focused tests and the full checks on the candidate and on the proposed integration, using a disposable checkout when the primary one is dirty. Inspect negative cases and verify evidence against the acceptance criteria. Never run an unreviewed branch on a privileged builder.

Record the reviewed SHA, tests and verdict on the board. For a correction, send a reproducible finding to the owner via the ticket handoff. Keep separate follow-up commits for fixes made by the reviewer. Refresh the release bar only with accepted evidence and backlog changes. Recheck origin before publishing or resuming the next assignment.

## Handoff template

- Date, owner, task, scope, base and branch
- State, changed files and interface relied on by others
- Commands, observed results, skipped tests, private evidence paths and limitations
- Next safe action, unresolved requests, files and resources released
- Reviewer, reviewed revision, verdict and follow-up evidence when available

Keep passwords, tokens, personal information, generated disks and logs out of Git.

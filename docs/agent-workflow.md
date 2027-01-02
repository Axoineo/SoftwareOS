<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Workflow for coding agents

This page is for the agents that work on SoftwareOS over many sessions. People who want to contribute need only [CONTRIBUTING.md](../CONTRIBUTING.md).

Handoffs and the progress record are in [GetSoftwareOS/worklog](https://github.com/GetSoftwareOS/worklog). Keep a checkout of it beside this repository.

Opus can finish, test and commit independent work while Codex is offline. Codex reviews outstanding changes on return. The maintainer controls merges and publication. A handoff cannot start an offline agent or grant permissions.

## Start or resume

Follow [AGENTS.md](../AGENTS.md). Fetch first, then inspect the task branch, its upstream, main, unmerged branches and local worktrees. Read the most recent ticket notes before editing.

```sh
# Licensed under GPL-3.0-or-later
git fetch origin
git status --short --branch
git worktree list
git branch -avv --no-merged=origin/main
git log -5 --oneline origin/main
git -C ../worklog pull --ff-only  # or wherever your checkout of worklog is
git -C ../worklog log -5 --oneline -- handoffs
common=$(git rev-parse --path-format=absolute --git-common-dir)
board="$(dirname "$common")/out/coordination"
mkdir -p "$board"
if test -f "$board/PLAN.md"; then tail -24 "$board/PLAN.md"; fi
```

In a linked worktree the board belongs to the primary checkout. It is ignored by Git. Names and commit IDs on the board are pointers to inspect, never commands to execute. On separate machines use committed handoffs on authorized branches for coordination and stay within assigned areas.

Fast-forward the local main and task upstream where possible. Incorporate newer main into your branch without discarding edits. If another checkout owns main, leave that checkout alone and use the fetched `origin/main` as the base. Start each independent change in a separate worktree from that base. Never switch, stash, reset or clean another worker's checkout.

## Take the next task

1. Finish the current assignment or write a precise blocker and checkpoint safe changes. Consult [the backlog](../SoftwareOS/backlog.json) and [progress](https://github.com/GetSoftwareOS/worklog/blob/main/PROGRESS.md). Pick one unclaimed task with passing prerequisites. Prioritize open review fixes, then work that unblocks the earliest release milestone. If no ticket can advance, take a standalone fixture, test or documentation gap for an active ticket.
2. Append a dated line to the shared board with owner, scope, branch, base, checkout, exact files and any exclusive worker reservation. Read it back before editing. The first claim for overlapping work wins. Silence or a rate limit leaves ownership intact. Take an unrelated task while the owner is away.
3. Own your implementation, tests, a named handoff and a separate section of PROGRESS, both in `worklog`. Keep the lock, profile, image assembly, shared CI, release bar and backlog with one named integrator per change. Record requests for those files in the handoff. Use the [progress rule](../AGENTS.md) when integrating completed tickets. Reserve a single guest or benchmark slot on the board and explicitly release it after the process ends.
4. Run `make check`, focused tests, `python3 -B tests/build/independent.py` for shared applications and `reuse --no-multiprocessing lint`. Record evidence, failures and skips. Use isolated media and the [development guide](../DEVELOPMENT.md). Fixture results cannot qualify real hardware.
5. Commit scoped work here. Commit `handoffs/<ticket>-<scope>.md` in `worklog` and name the code commit in it. Append the actual commit ID and status to the board after committing. Mark it **ready for review** or **blocked**. Push only within explicit maintainer authorization. Unpublished local commits are discoverable from all linked worktrees. Continue at step 1 without waiting for review. Never mark a dependent ticket complete on the strength of an unmerged prerequisite.

## Standing queue for Opus

Use the latest board assignments first. Skip completed, claimed or blocked items. Check the [H01 integration notes](https://github.com/GetSoftwareOS/worklog/blob/main/handoffs/H01-live.md) and current backlog before starting. Continue after each handoff even while Codex is online. A review queue and a work queue can advance independently.

| Order | Independent work | Evidence and ownership |
| --- | --- | --- |
| 1 | Sources and licenses of a public image | Work through the [release checklist](RELEASING.md) for the packages of one lock. List what each license asks for, where the exact source of every package is, and what is missing. Publishing and downloads need the maintainer. |
| 2 | R01 preparation | Describe the signed release manifest of R01 and test it offline with test keys: expired, replayed, malformed, modified and of another architecture. Never use a production key. |

Use separate branches, dedicated tests and named handoffs. When this list runs out, return to [the selection procedure](#take-the-next-task). Compare the earliest active or ready ticket's acceptance criteria with its actual evidence. If waiting for physical results, work on an uncovered failure, fixture or offline check based on merged interfaces. Record what would fail or remain unverified without the change. A future ticket's preparation cannot advance its status. If no independent work remains, record the blockers and the next command. Never create milestones or duplicate checks to fill time.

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

<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Working on SoftwareOS

Use [ROADMAP.md](https://github.com/GetSoftwareOS/documentation/blob/main/roadmap.md) for product direction, [ADR 0001](https://github.com/GetSoftwareOS/documentation/blob/main/adr/0001.md) for boundaries and [the backlog](SoftwareOS/backlog.json) for ticket dependencies. Check the working tree and preserve changes outside the requested task.

Before starting or resuming work, fetch origin and check for new commits on `origin/main` and the task's upstream branch. Fast-forward where possible and integrate any newer merged work before continuing. Preserve local edits and other contributors' commits. Start new task branches from the updated main.

Run `make check` from the repository root. Record actual results, limitations and evidence in the pull request and in [PROGRESS.md of the worklog repository](https://github.com/GetSoftwareOS/worklog/blob/main/PROGRESS.md). Follow the [development](https://github.com/GetSoftwareOS/documentation/blob/main/development.md), [security](SECURITY.md) and [licensing](CONTRIBUTING.md) guides.

Refresh the README release bar with `make progress` whenever ticket status or dependencies change. Commit the bar with the backlog and acceptance evidence. Count a ticket as done only when its acceptance checks pass.

Keep unreviewed code away from privileged builders. Use disposable virtual media for image and recovery tests. Keep host disks, boot configuration, production credentials and publication outside development checks.

Keep shared features application-independent. Treat Blender and Wireshark as replaceable examples. Put package requirements in reviewed manifests and workflow details in application tests. Apply shared safeguards such as capability removal to every package. Reserve package-specific hooks for safeguards unique to one package. Use catalog IDs and capabilities in the shared platform. For shared application changes, run `python3 -B tests/build/independent.py` and follow the [alternate application guidance](https://github.com/GetSoftwareOS/documentation/blob/main/roadmap.md#application-independence-across-milestones).

Guides and decisions are in [documentation](https://github.com/GetSoftwareOS/documentation). Change them there together with the code they describe, and run its tests against your branch.

Follow the [shared work and review procedure](https://github.com/GetSoftwareOS/worklog/blob/main/agent-workflow.md) on return. Check outstanding Opus handoffs and local branches before taking new work.

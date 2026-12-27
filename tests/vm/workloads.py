# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Reviewed VM test adapters. Never import code specified by a catalog file."""
import hashlib
from pathlib import Path

import apps
import blender
import wireshark


class Creation:
    """Save once, interrupt the first reopen, then verify fresh renders."""

    app_id = "blender"

    @staticmethod
    def inputs():
        return {**blender.inputs(), "/srv/a01/recovery-test": b"interrupt first reopen\n"}

    @staticmethod
    def first(monitor, folder, disk, timeout):
        return blender.create(monitor, folder / "create", disk, timeout)

    @staticmethod
    def interrupt(monitor, folder, disk, timeout, first):
        marker = "/home/live/interrupted.json"
        if apps.present(disk, marker):
            raise RuntimeError("stale interruption marker")
        session = folder / "interrupt"
        blender.launch(monitor, session)
        apps.screen(monitor, session, "returned", ["ready", "blender crashed (signal 9)"], timeout)
        apps.press(monitor, "home")  # Any key takes the message away, before the next start.
        result = apps.read_back(disk, folder, marker,
                                lambda data: blender.read_report(data, ("project_sha256",)), 60)
        if result["pid"] == first["pid"] or result["project_sha256"] != first["project_sha256"]:
            raise RuntimeError("wrong project or process at interruption")
        return result

    @staticmethod
    def revisit(monitor, folder, disk, timeout, first, number):
        base = f"/home/live/render-{number:02d}"
        return blender.reopen(monitor, folder / "reopen", disk, timeout, first,
                              base + ".json", base + ".png")

    @staticmethod
    def verify(disk, folder, first):
        return apps.read_back(disk, folder, blender.PROJECT,
                              lambda data: blender.verify(data, first["project_sha256"]), 30)


class Analysis:
    """Exercise the full offline workflow, then reopen its saved capture on each visit."""

    app_id = wireshark.APP_ID
    inputs = staticmethod(wireshark.inputs)

    @staticmethod
    def first(monitor, folder, disk, timeout):
        return wireshark.Workflow(disk, folder).run(monitor, timeout)

    @staticmethod
    def revisit(monitor, folder, disk, timeout, first, number):
        name = wireshark.NAME
        apps.select(monitor, folder, name)
        apps.screen(monitor, folder, "welcome", [*wireshark.START, "permission to capture"], timeout)
        apps.press(monitor, "ctrl", "o")
        wireshark.in_dialog(monitor, folder, "open-dialog", first["saved"])
        apps.screen(monitor, folder, "reopened", [Path(first["saved"]).name, *wireshark.ALL],
                    60, reject=wireshark.REJECT)
        apps.press(monitor, "ctrl", "q")
        apps.returned(monitor, folder, name)
        return {"saved": first["saved"], "visit": number}

    @staticmethod
    def verify(disk, folder, first):
        data = apps.read_back(disk, folder, first["saved"], wireshark.verify, 30)
        digest = hashlib.sha256(data).hexdigest()
        if digest != first["saved_sha256"]:
            raise RuntimeError("saved capture changed")
        return digest


REVIEWED = {entry.app_id: entry for entry in (Creation, Analysis)}

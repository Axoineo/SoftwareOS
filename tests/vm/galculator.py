# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check keyboard input, calculation and relaunch with a replacement catalog."""
import re
import subprocess
import sys

import apps


def workflow(monitor, folder, _disk, timeout):
    apps.start(monitor, folder, "galculator", "Galculator")
    results = []
    for cycle in (1, 2):
        if cycle == 2:
            number = apps.listed_number(folder, "ready", "Galculator")
            apps.type_text(monitor, number + "\n")
            apps.screen(monitor, folder, "reselected", ["selected galculator"], 20)
            apps.press(monitor, "ret")
        apps.screen(monitor, folder, f"window-{cycle}", ["file", "edit", "view", "help"], timeout)
        apps.press(monitor, "esc")
        apps.type_text(monitor, "123")
        apps.press(monitor, "kp_add")
        apps.type_text(monitor, "456\n")
        label = f"result-{cycle}"
        apps.screen(monitor, folder, label, ["file", "edit", "view", "help"], 20)
        # Sparse text mode reads the large isolated numeric display.
        text = subprocess.check_output(
            ["tesseract", folder / f"{label}.png", "stdout", "-l", "eng", "--psm", "12"],
            text=True, timeout=15, stderr=subprocess.DEVNULL,
        )
        (folder / f"{label}-digits.txt").write_text(text)
        if not re.search(r"(?m)^[ \t]*579[ \t]*$", text):
            raise RuntimeError(f"expected 123 + 456 = 579 in {label}.png")
        results.append(579)
        apps.press(monitor, "alt", "f4")
        apps.screen(monitor, folder, f"closed-{cycle}", ["ready", "galculator closed"], 120)
        apps.type_text(monitor, "r\n")
        apps.screen(monitor, folder, f"reload-{cycle}", ["ready", "reload requested"], 20)
    return {"expression": "123 + 456", "results": results}


if __name__ == "__main__":
    try:
        apps.run("galculator", "SOSCALC", {}, workflow)
    except (KeyError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Calculator VM failed: {error}")

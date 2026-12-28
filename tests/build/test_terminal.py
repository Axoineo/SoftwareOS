# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tests for the settings of the terminal's shell, in a terminal like the one it gets.

The shell runs on the developer's PC, which has the commands that SoftwareOS lacks. So the tests
only call the function with the explanation and never such a command.
"""

import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

SETTINGS = (Path(__file__).resolve().parents[2]
            / "profiles/live/system/usr/share/softwareos/terminal.bash")
BAR = "\x1b7the bar\x1b8"


class TerminalTests(unittest.TestCase):
    def run_shell(self, *lines):
        with tempfile.TemporaryDirectory() as home:
            env = {"HOME": home, "PATH": "/usr/bin", "TERM": "linux", "SHELL": "/usr/bin/bash",
                   "SOFTWAREOS_BAR": BAR, "SOFTWAREOS_ROWS": "19"}
            command = f"exec /usr/bin/bash --rcfile {SETTINGS} -i"
            done = subprocess.run(["/usr/bin/script", "--quiet", "--command", command, os.devnull],
                                  input="".join(line + "\n" for line in (*lines, "exit")),
                                  capture_output=True, text=True, timeout=30, env=env, cwd=home)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        # systemd marks the start and the end of a command with sequences that no screen shows.
        return re.sub(r"\x1b\]3008;.*?\x1b\\", "", done.stdout)

    def test_the_bar_comes_back_before_each_command(self):
        text = self.run_shell("true", "stty size", "echo \"[$SOFTWAREOS_BAR$SOFTWAREOS_ROWS]\"")
        self.assertEqual(text.count(BAR), 4)
        self.assertIn("Type exit to go back", text)
        self.assertRegex(text, r"(?m)^19 \d+")
        self.assertRegex(text, r"(?m)^\[\]")  # Programs do not inherit the two values.

    def test_missing_commands_are_explained(self):
        text = self.run_shell("command_not_found_handle dnf", "echo status $?",
                              "command_not_found_handle some-program", "type -t su", "type suspend")
        self.assertIn("SoftwareOS has no dnf. The system is read-only", text)
        self.assertIn("press A on the start screen", text)
        self.assertRegex(text, r"(?m)^status 127")
        self.assertIn("some-program: command not found", text)
        self.assertRegex(text, r"(?m)^function")
        self.assertIn("suspend: not found", text)


if __name__ == "__main__":
    unittest.main()

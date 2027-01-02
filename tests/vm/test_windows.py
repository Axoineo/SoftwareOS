# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check the session's window rules and the finder that the mouse test relies on, offline."""
from pathlib import Path
import unittest
import xml.etree.ElementTree as ElementTree

import windows

RULES = Path(__file__).resolve().parents[1] / "graphics/rc.xml"
BAR = bytes.fromhex("e1dedb")
BLACK = bytes(3)


def screenshot(width, height, *parts):
    """A PPM image with parts of (left, top, right, bottom, colour) on black."""
    rows = [bytearray(BLACK * width) for _ in range(height)]
    for left, top, right, bottom, color in parts:
        for row in rows[top:bottom]:
            row[3 * left:3 * right] = color * (right - left)
    return b"P6\n%d %d\n255\n" % (width, height) + b"".join(rows)


class WindowRules(unittest.TestCase):
    """One rule of its own turns off all of labwc's defaults, as the H01 test PC showed."""

    def setUp(self):
        self.config = ElementTree.parse(RULES).getroot()
        self.mouse = {(context.get("name"), bind.get("button"), bind.get("action")):
                      [action.get("name") for action in bind]
                      for context in self.config.iter("context") for bind in context}

    def test_every_window_button_and_drag_has_a_rule(self):
        for place, wanted in {
            ("Close", "Left", "Click"): "Close",
            ("Maximize", "Left", "Click"): "ToggleMaximize",
            ("Title", "Left", "DoubleClick"): "ToggleMaximize",
            ("Title", "Left", "Drag"): "Move",
            ("Border", "Left", "Drag"): "Resize",
        }.items():
            with self.subTest(place=place):
                self.assertEqual(self.mouse.get(place), [wanted])
        for place in (("TitleBar", "Left"), ("Border", "Left"),
                      ("Client", "Left"), ("Client", "Middle"), ("Client", "Right")):
            with self.subTest(place=place):
                self.assertEqual(self.mouse.get((*place, "Press")), ["Focus", "Raise"])

    def test_every_button_on_the_title_bar_works(self):
        shown = self.config.findtext("theme/titlebar/layout").replace(":", ",").split(",")
        self.assertEqual(shown, ["icon", "max", "close"])
        contexts = {"max": "Maximize", "close": "Close"}
        for button in shown[1:]:
            self.assertIn((contexts[button], "Left", "Click"), self.mouse)

    def test_keyboard_closes_and_changes_windows(self):
        keys = {bind.get("key"): [action.get("name") for action in bind]
                for bind in self.config.iter("keybind")
                if not bind.get("key").startswith("XF86Audio")}
        self.assertEqual(keys, {"C-A-Delete": ["Exit"], "A-F4": ["Close"], "A-Tab": ["NextWindow"],
                                "A-S-Tab": ["PreviousWindow"]})

    def test_volume_keys_work_and_no_other_program_starts(self):
        started = [(bind.get("key"), action.get("command")) for bind in self.config.iter("keybind")
                   for action in bind if action.get("name") == "Execute"]
        output = "@DEFAULT_AUDIO_SINK@"
        self.assertEqual(started, [
            ("XF86AudioRaiseVolume", f"wpctl set-volume --limit 1 {output} 5%+"),
            ("XF86AudioLowerVolume", f"wpctl set-volume {output} 5%-"),
            ("XF86AudioMute", f"wpctl set-mute {output} toggle")])
        self.assertEqual(len(self.config.findall(".//action[@name='Execute']")), len(started))

    def test_only_three_keys_end_the_session(self):
        self.assertIsNone(self.config.find(".//default"), "labwc's defaults open menus")
        end, = (bind for bind in self.config.iter("keybind") if bind.find("action[@name='Exit']") is not None)
        # An application cannot keep them for itself, and it cannot lock the screen against them.
        self.assertEqual(end.attrib, {"key": "C-A-Delete", "overrideInhibition": "yes",
                                      "allowWhenLocked": "yes"})
        end.clear()
        used = {action.get("name") for action in self.config.iter("action")}
        self.assertLessEqual(used, {"Close", "Execute", "Focus", "Move", "NextWindow",
                                    "PreviousWindow", "Raise", "Resize", "ToggleMaximize"})


class TitleBar(unittest.TestCase):
    def find(self, *parts):
        return windows.title_bar(screenshot(400, 120, *parts))

    def test_no_window(self):
        self.assertIsNone(self.find())

    def test_bar_with_round_corners_title_and_icons(self):
        found = self.find((58, 20, 342, 21, BAR), (50, 21, 350, 46, BAR),
                          (60, 25, 80, 40, BLACK), (170, 25, 230, 40, BLACK),
                          (330, 25, 340, 40, BLACK))
        self.assertEqual(found, (50, 20, 350, (400, 120)))
        self.assertEqual(found.width, 300)

    def test_short_and_unaligned_matches_do_not_count(self):
        self.assertIsNone(self.find((50, 20, 100, 46, BAR)))
        # The same bytes, one byte later, are another colour.
        shifted = BAR[2:] + BAR[:2]
        self.assertIsNone(self.find((50, 20, 350, 46, shifted)))

    def test_text_below_the_bar_does_not_move_it(self):
        found = self.find((50, 20, 350, 46, BAR), (0, 90, 400, 91, BAR))
        self.assertEqual(found[:3], (50, 20, 350))

    def test_a_button_under_the_pointer_shortens_the_bar(self):
        # That is why click() moves the pointer away before the next reading.
        found = self.find((50, 20, 350, 46, BAR), (298, 20, 324, 46, bytes([200] * 3)))
        self.assertEqual(found[:3], (50, 20, 298))


if __name__ == "__main__":
    unittest.main()

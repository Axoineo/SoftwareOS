# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check the guest test of the start offline: what it takes for a picture, and what it accepts."""
from pathlib import Path
import re
import struct
import tempfile
import unittest
from unittest.mock import Mock, patch

import boot
import start

ROOT = Path(__file__).resolve().parents[2]
WIDTH, HEIGHT = 640, 400
WHITE = b"\xff" * 3


def shot(*pixels):
    """A black PPM screenshot with some pixels at (x, y, color)."""
    data = bytearray(3 * WIDTH * HEIGHT)
    for x, y, color in pixels:
        data[3 * (y * WIDTH + x):3 * (y * WIDTH + x + 1)] = color
    return b"P6\n%d %d\n255\n" % (WIDTH, HEIGHT) + bytes(data)


class KindTests(unittest.TestCase):
    logo = 320, 335, start.BLUE
    maker = 330, 130, WHITE
    circle = 320, 270, WHITE
    line = 250, 300, WHITE

    def test_screens_are_told_apart(self):
        bar = [(x, 0, start.BAR) for x in range(WIDTH)]
        for pixels, expected in (
                ([], "empty"), ([self.maker], "empty"), ([self.logo], "picture"),
                ([self.logo, self.circle, self.maker, self.line], "picture"),
                ([self.logo, (0, 0, WHITE)], "text"), ([(639, 399, WHITE)], "text"),
                ([self.logo, (0, 300, WHITE)], "text"), ([self.logo, (320, 322, WHITE)], "text"),
                (bar, "selector"), (bar[1:], "text")):
            with self.subTest(pixels=pixels[:4]):
                self.assertEqual(start.kind(shot(*pixels))[0], expected)

    def test_stripes_from_top_to_bottom_are_no_text(self):
        """A guest's card showed them once between two pictures, while its driver took it over."""
        stripes = [(x, y, WHITE) for x in range(6, WIDTH, 8) for y in range(HEIGHT)]
        self.assertEqual(start.kind(shot(*stripes))[0], "empty")
        self.assertEqual(start.kind(shot(*stripes[1:]))[0], "text")

    def test_the_makers_logo_and_the_circle_are_cut_out(self):
        _, maker, circle = start.kind(shot(self.logo, self.maker))
        self.assertIn(WHITE, maker)
        self.assertFalse(any(circle))
        turning = {start.kind(shot(self.logo, (310 + step, 270, WHITE)))[2] for step in range(3)}
        self.assertEqual([len(circle) for circle in turning], [3 * 32 * 32] * 3)

    def test_places_and_colors_match_the_image(self):
        theme = (ROOT / "profiles/live/system/usr/share/plymouth/themes/softwareos"
                 / "softwareos.plymouth").read_text()
        values = {key: float(value) for key, value in re.findall(r"^(\w+)=(\.\d+)$", theme, re.M)}
        self.assertEqual(start.CIRCLE[1], (values["HorizontalAlignment"], values["VerticalAlignment"]))
        self.assertEqual(start.LOGO[1], (values["WatermarkHorizontalAlignment"],
                                         values["WatermarkVerticalAlignment"]))
        logo = (ROOT / "assets/branding/boot/plymouth-full-256.png").read_bytes()
        self.assertEqual(struct.unpack(">II", logo[16:24]), start.LOGO[0])
        dark = (ROOT / "assets/branding/variants/SoftwareOS-Full-DarkBG.svg").read_text()
        self.assertIn(f'#{start.BLUE.hex()}', dark.lower())


class TitleTests(unittest.TestCase):
    def test_the_logo_is_compared_dot_by_dot(self):
        size, bits = start.TITLE.read_bytes().split(b"\n", 2)[1:]
        self.assertEqual(size, b"224 64")
        letters = "".join(f"{byte:08b}" for byte in bits)
        left = (WIDTH - 224) // 2
        bar = {(x, y): start.BAR for y in range(start.TITLE_HEIGHT) for x in range(WIDTH)}
        logo = {(left + dot % 224, dot // 224): WHITE for dot, bit in enumerate(letters)
                if bit == "1" and dot < 224 * start.TITLE_HEIGHT}
        self.assertGreater(len(logo), 1000)
        for change, expected in (({}, True), ({(0, 0): WHITE}, True), ({min(logo): start.BAR}, False),
                                 ({(left, 0): WHITE}, False), (dict.fromkeys(logo, start.BAR), False)):
            pixels = [(*place, color) for place, color in (bar | logo | change).items()]
            with self.subTest(change=len(change)):
                self.assertIs(start.has_logo(shot(*pixels)), expected)


class StageTests(unittest.TestCase):
    def guest(self, screens, logo=True):
        """A guest whose screen shows these kinds one after the other."""
        guest = start.Guest.__new__(start.Guest)
        guest.folder, guest.timeout = Path(self.enterContext(tempfile.TemporaryDirectory())), 1
        guest.stages, guest.last, guest.begin = [], None, 0
        guest.request, guest.keep, guest.text, guest.press = Mock(), Mock(), Mock(), Mock()
        guest.proc = Mock(**{"poll.return_value": None})
        (guest.folder / "screen.ppm").touch()
        (guest.folder / "serial.log").write_bytes(boot.LOADER)
        # A name with a star stands for a screen that shows the PC maker's logo.
        kinds = iter([(name.strip("*"), WHITE if "*" in name else b"", b"") for name in screens.split()])
        self.enterContext(patch.object(start, "kind", lambda _: next(kinds)))
        self.enterContext(patch.object(start, "has_logo", lambda _: logo))
        self.enterContext(patch.object(start.time, "sleep"))
        return guest

    def test_a_single_different_screen_does_not_count(self):
        guest = self.guest("empty empty picture text picture picture text text")
        self.assertEqual([guest.look()[0] for _ in range(3)], ["empty", "picture", "text"])
        self.assertEqual([stage for stage, _ in guest.stages], ["empty", "picture", "text"])

    def test_messages_between_the_picture_and_the_start_screen_fail(self):
        good = "text text picture picture empty empty selector selector selector"
        start.finish(self.guest(good))
        with self.assertRaisesRegex(RuntimeError, "no logo"):
            start.finish(self.guest(good, logo=False))
        guest = self.guest("text text picture picture text text empty empty selector selector")
        with self.assertRaisesRegex(RuntimeError, "between the picture and the start screen"):
            start.finish(guest)

    def test_the_circle_may_pause_while_the_driver_changes_but_not_for_text(self):
        for between, circles, error in (("picture", 9, None), ("empty", 9, None),
                                        ("text", 9, "stands still"), ("picture", 2, "stands still")):
            kinds = iter([(between if screen in (4, 5) else "picture", WHITE,
                           bytes([1 + screen // 2 % circles])) for screen in range(400)])
            guest = self.guest("")
            clock = (step / 20 for step in range(400))
            with self.subTest(between=between, circles=circles), patch("builtins.print"), \
                    patch.object(start, "kind", lambda _: next(kinds)), \
                    patch.object(start.time, "monotonic", side_effect=clock):
                if error:
                    self.assertRaisesRegex(RuntimeError, error, guest.picture)
                else:
                    self.assertEqual(guest.picture(), WHITE)

    def test_the_makers_logo_must_stay_until_the_picture(self):
        with patch.object(start.Guest, "picture", return_value=WHITE), patch.object(start, "finish"):
            start.normal(self.guest("text* text* picture* picture*"))
            with self.assertRaisesRegex(RuntimeError, "goes away before the picture"):
                start.normal(self.guest("text* text* empty empty picture* picture*"))

    def test_the_hidden_menu_opens_with_esc_and_stays_open(self):
        for answer, error in ((boot.MENU, None), (boot.MENU + b" grub>", "for a command line")):
            guest = self.guest("")
            log = guest.folder / "serial.log"
            # The first key is lost, the second one opens the menu.
            guest.press.side_effect = lambda *_: guest.press.call_count == 2 and log.write_bytes(
                boot.LOADER + answer)
            with self.subTest(answer=answer):
                if error:
                    with self.assertRaisesRegex(RuntimeError, error):
                        guest.start(down=1)
                else:
                    guest.start(down=1)
                    self.assertEqual([call.args for call in guest.press.call_args_list],
                                     [("esc",)] * 4 + [("down",), ("ret",)])

    def test_the_first_entry_starts_without_a_key(self):
        guest = self.guest("")
        guest.start()
        guest.press.assert_not_called()


class CaseTests(unittest.TestCase):
    def test_added_services_are_reached_by_their_target(self):
        for name, (_, inputs) in start.CASES.items():
            for unit in (path for path in inputs or () if path.endswith(".service")):
                with self.subTest(name=name, unit=unit):
                    drop, = (path for path in inputs if path.endswith(f"/{Path(unit).name}.conf"))
                    self.assertIn(f"={Path(unit).name}\n", inputs[drop].decode())
                    self.assertIn("Description=Example that is ", inputs[unit].decode())


if __name__ == "__main__":
    unittest.main()

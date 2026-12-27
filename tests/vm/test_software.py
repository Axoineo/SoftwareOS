# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check how the software runner judges a guest, without a guest."""
import contextlib
import io
import unittest
from unittest import mock

import software

REPORT = """home .var Documents Downloads Music Pictures Videos cache config data
dev console core dri fd full null ptmx pts random shm stderr stdin stdout tty udmabuf urandom zero
runtime bus wayland-0 app .flatpak flatpak-info
LANG en_US.UTF-8
DISPLAY
logind no
outside no
portal yes
manager no
sound yes
"""


def state(**changes):
    """What the guest says with Draw installed as the primary application"""
    return {"software": ["org.example.Draw"], "libraries": software.LIBRARIES, "parts": [],
            "lost": 0, "primary": "org.example.Draw", "programs": [], "scopes": []} | changes


class SoftwarePolicyTests(unittest.TestCase):
    def test_an_application_with_the_wanted_rights_passes(self):
        self.assertEqual(software.rights(REPORT), [])

    def test_every_other_right_is_named(self):
        for old, new, text in [
            (" Videos", "", "the folder Videos"),
            (" Videos", " Videos Private", "the folder Private"),
            (" dri", " dri input kvm", "the device input, the device kvm"),
            ("logind no", "logind yes", "logind: .'yes'."),
            ("outside no", "outside yes", "outside: .'yes'."),
            ("manager no", "manager yes", "manager: .'yes'."),
            ("portal yes", "portal no", "portal: .'no'."),
            ("sound yes", "sound no", "sound: .'no'."),
            ("LANG en_US.UTF-8", "LANG C.UTF-8", "LANG: .'C.UTF-8'."),
            ("DISPLAY", "DISPLAY :0", "DISPLAY: .':0'."),
        ]:
            with self.subTest(new=new):
                self.assertRegex(", ".join(software.rights(REPORT.replace(old, new))), f"^{text}$")

    def compare(self, found, *names, **wanted):
        guest = mock.Mock(look=mock.Mock(return_value=found))
        with contextlib.redirect_stdout(io.StringIO()):
            return software.Guest.has(guest, "step", *names, **wanted)

    def test_what_is_there_has_to_be_what_was_chosen(self):
        self.assertEqual(self.compare(state(), "Draw", primary="Draw"), state())
        nothing = state(software=[], libraries=[], primary="")
        self.assertEqual(self.compare(nothing), nothing)

    def test_everything_that_stays_behind_fails(self):
        for changes, text in [
            ({"software": ["org.example.Book", "org.example.Draw"]}, "software is"),
            ({"libraries": []}, "libraries is"),
            ({"primary": ""}, "primary is"),
            ({"parts": ["staging-1"]}, "parts of downloads"),
            ({"lost": 3}, "lost is 3"),
            ({"programs": ["app"]}, "programs is"),
            ({"scopes": ["app-flatpak-org.example.Draw-1.scope"]}, "still open"),
        ]:
            with self.subTest(changes=changes), self.assertRaisesRegex(RuntimeError, text):
                self.compare(state(**changes), "Draw", primary="Draw")

    def test_the_sound_services_may_need_a_moment_to_stop(self):
        playing = state(programs=["pipewire", "wireplumber"])
        for looks, error in (([playing, playing, state()], None), ([playing] * 20, "programs is")):
            guest = mock.Mock(look=mock.Mock(side_effect=looks))
            with (self.subTest(error=error), mock.patch.object(software.time, "sleep"),
                  contextlib.redirect_stdout(io.StringIO()),
                  self.assertRaisesRegex(RuntimeError, error) if error
                  else contextlib.nullcontext()):
                software.Guest.has(guest, "step", "Draw", primary="Draw")
            self.assertEqual(guest.look.call_count, len(looks))

    def test_a_canceled_download_keeps_its_parts(self):
        found = state(software=[], primary="", parts=["staging-1"], lost=9)
        self.compare(found, parts=True)
        with self.assertRaisesRegex(RuntimeError, "parts of downloads"):
            self.compare(found | {"parts": []}, parts=True)

    def test_a_guest_never_starts_beside_a_real_network(self):
        with self.assertRaisesRegex(RuntimeError, "network of this computer"):
            software.devices("folder")


if __name__ == "__main__":
    unittest.main()

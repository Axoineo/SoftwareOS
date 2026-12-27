# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check how the sound runner listens, without a guest."""
from array import array
import contextlib
import io
from math import sin, tau
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import sound


def recording(pitch=440, seconds=1.0, height=1000, silence=0.2):
    """A tone on both channels with silence around it"""
    rest = [0] * int(silence * sound.RATE)
    wave = [round(height * sin(tau * pitch * n / sound.RATE))
            for n in range(int(seconds * sound.RATE))]
    return array("h", (value for one in rest + wave + rest for value in (one, one))).tobytes()


class SoundTests(unittest.TestCase):
    def test_a_tone_is_measured(self):
        found = sound.tone(recording())
        self.assertAlmostEqual(found.seconds, 1, delta=0.02)
        self.assertAlmostEqual(found.pitch, 440, delta=2)
        self.assertEqual((found.height, found.pauses), (1000, 0))

    def test_a_pause_is_counted_and_not_measured(self):
        found = sound.tone(recording(seconds=0.5) + bytes(4 * 4000) + recording(seconds=0.5))
        self.assertAlmostEqual(found.seconds, 1, delta=0.02)
        self.assertAlmostEqual(found.pitch, 440, delta=3)
        self.assertEqual(found.pauses, 1)

    def test_silence_and_noise_of_the_last_bits_are_no_tone(self):
        self.assertIsNone(sound.tone(b""))
        self.assertIsNone(sound.tone(recording(height=sound.QUIET)))

    def listen(self, data, wanted=True):
        with tempfile.TemporaryDirectory() as folder:
            guest = mock.Mock(folder=Path(folder), place=sound.HEAD)
            (guest.folder / sound.RECORD).write_bytes(bytes(sound.HEAD) + data)
            with mock.patch.object(sound.time, "sleep"), \
                    mock.patch.object(sound.apps.selector, "request"), \
                    contextlib.redirect_stdout(io.StringIO()):
                found = sound.Guest.listen(guest, "step", wanted)
            self.assertEqual(guest.place, sound.HEAD + len(data))
            return found

    def test_only_the_tone_passes(self):
        self.assertEqual(self.listen(recording()).height, 1000)
        stutter = (recording(seconds=0.25) + bytes(4 * 4000)) * 4
        for data in (recording(pitch=880), recording(seconds=0.3), recording(height=0), stutter):
            with self.subTest(size=len(data)), self.assertRaisesRegex(RuntimeError, "not the tone"):
                self.listen(data)

    def test_muted_means_silence(self):
        self.assertIsNone(self.listen(b"", wanted=False))
        self.assertIsNone(self.listen(recording(height=0), wanted=False))
        with self.assertRaisesRegex(RuntimeError, "not silence"):
            self.listen(recording(), wanted=False)

    def test_the_file_for_the_terminal_holds_the_tone(self):
        data = sound.wav()
        self.assertEqual((data[:4], data[8:16]), (b"RIFF", b"WAVEfmt "))
        self.assertEqual(len(data), sound.HEAD + 96_000)

    def test_memory_counts_what_programs_lose(self):
        self.assertEqual(sound.needs({"available_kib": 4096}, {"available_kib": 1024}), 3)

    def test_a_service_that_stays_is_named(self):
        guest = mock.Mock(look=mock.Mock(return_value={"services": {"pipewire": True}}))
        with mock.patch.object(sound.time, "sleep"), \
                self.assertRaisesRegex(RuntimeError, "pipewire still runs"):
            sound.Guest.rests(guest, "end")


if __name__ == "__main__":
    unittest.main()

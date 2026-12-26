# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

import copy
import unittest

import network
import network_guest


def state(place=None):
    """A guest that follows ADR 0014 without a connection, by cable or by Wi-Fi."""
    wifi = place == network.WIFI
    active = {None: (), network.CABLE: ("systemd-networkd", "systemd-resolved"),
              network.WIFI: network_guest.UNITS}[place]
    return {
        "units": {unit: "active" if unit in active else "inactive" for unit in network_guest.UNITS},
        "sockets": ["systemd-networkd.service loaded active running"] if place else [],
        "passwords": {"Lab Guest.psk": "0o600"} if wifi else {},
        "ports": ["udp 0201A8C0:0044"] if place else [],
        "places": [place] if place else [],
        "password_logged": False,
    }


class NetworkPolicyTests(unittest.TestCase):
    def test_the_three_wanted_states_pass(self):
        for place in (None, network.CABLE, network.WIFI):
            self.assertEqual(network.problems(state(place), place), [])

    def test_every_difference_fails(self):
        for place, key, value, text in [
            (None, "sockets", ["systemd-resolved-varlink.socket"], "still on"),
            (None, "passwords", {"Lab Guest.psk": "0o600"}, "stored"),
            (None, "ports", ["udp 00000000:0044"], "open port"),
            (None, "places", [network.CABLE], "addresses"),
            (None, "password_logged", True, "in the log"),
            (network.CABLE, "passwords", {"Lab Guest.psk": "0o600"}, "stored"),
            (network.CABLE, "places", [], "addresses"),
            (network.CABLE, "places", [network.CABLE, network.WIFI], "addresses"),
            (network.CABLE, "ports", ["tcp 0100007F:0035"], "open port"),
            (network.CABLE, "ports", ["udp 00000000:14EB"], "open port"),
            (network.WIFI, "passwords", {"Lab Guest.psk": "0o644"}, "has mode 0o644"),
        ]:
            with self.subTest(place=place, key=key):
                changed = copy.deepcopy(state(place)) | {key: value}
                self.assertRegex(", ".join(network.problems(changed, place)), text)

    def test_a_program_that_should_not_run_fails(self):
        for place, unit, now in [(None, "iwd", "active"), (network.CABLE, "iwd", "active"),
                                 (network.WIFI, "iwd", "failed"),
                                 (network.CABLE, "systemd-resolved", "inactive")]:
            with self.subTest(place=place, unit=unit):
                changed = state(place)
                changed["units"][unit] = now
                self.assertIn(f"{unit} is {now}", network.problems(changed, place))

    def test_an_open_page_may_only_search(self):
        searching = state()
        searching["units"] |= {"iwd": "active", "systemd-networkd": "active"}
        self.assertEqual(network.problems(searching, page=True), [])
        self.assertEqual(network.problems(searching), ["iwd is active", "systemd-networkd is active"])
        searching["places"] = [network.CABLE]
        self.assertRegex(network.problems(searching, page=True)[0], "addresses")

    def test_only_packets_of_the_guest_count(self):
        def packet(source):
            data = bytes(6) + bytes.fromhex(source.replace(":", "")) + b"\x08\x00data"
            return bytes(8) + len(data).to_bytes(4, "little") * 2 + data
        router = packet("52:55:0a:00:02:02")
        self.assertEqual(network.sent(bytes(24)), 0)
        self.assertEqual(network.sent(bytes(24) + router), 0)
        self.assertEqual(network.sent(bytes(24) + router + packet(network.CARD) * 2 + router), 2)

    def test_memory_has_the_limit_of_the_decision(self):
        before = {"available_kib": 100 * 1024}
        self.assertEqual(network.memory(before, {"available_kib": 90 * 1024}), 10.0)
        with self.assertRaisesRegex(RuntimeError, "20.5 MiB"):
            network.memory(before, {"available_kib": 100 * 1024 - 20992})

    def test_the_cable_guest_cannot_reach_the_internet(self):
        words = " ".join(network.devices("/tmp/run"))
        self.assertIn("restrict=on", words)
        self.assertNotIn("hostfwd", words)


if __name__ == "__main__":
    unittest.main()

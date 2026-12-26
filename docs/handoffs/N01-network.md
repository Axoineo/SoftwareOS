<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Network on request, by cable and by Wi-Fi

**26 December 2026** · Opus on `n01/network` from `origin/main` `5e8e3a3`, in the worktree `/home/alice/softwareos-opus-first-run`. This is step 3 of the [first-run design](../proposals/first-run.md#network-and-first-start). **It connected on the test PC, and no second reviewer has looked at this work.** N01 is not in the backlog yet, so the release bar does not change.

## What changed

| Part | What it does |
| --- | --- |
| [Decision](../adr/0014.md) | Nothing connects by itself, nothing listens, one helper with six fixed requests |
| [Network page](../../crates/selector/src/network.rs) | Key `N` on the start screen. Lists the Wi-Fi networks and a plugged-in cable, asks for a password, names each step and says why a connection failed. |
| [One layout](../adr/0013.md) | [`Page`](../../crates/selector/src/terminal.rs) places the logo, framed sections, the message and the keys on every text screen. [The logo](../../crates/selector/src/logo.rs) is drawn with letters of the console font. |
| [Hardware report](../../tools/hardware_summary.py) | Named parts with a name in front of each value |
| [Helper](../../crates/selector/src/bin/softwareos-network.rs) with its [socket](../../profiles/live/system/usr/lib/systemd/system/softwareos-network.socket) | Runs as root for one request, only for the live user. Starts and stops `iwd`, `systemd-networkd` and `systemd-resolved`. |
| Settings for [iwd](../../profiles/live/system/etc/iwd/main.conf), [cards](../../profiles/live/system/usr/lib/systemd/network/50-softwareos-cable.network) and [names](../../profiles/live/system/usr/lib/systemd/resolved.conf.d/softwareos.conf) | A card tells whether a cable is plugged in and sends nothing until a person chooses it. No local name service and no other DNS server. |
| [Lock](../../locks/arch-x86_64.json) | Five more packages, 9.5 MB, approved by the maintainer on 26 December. 490 in all, SHA-256 `e86be16b…`. |
| [Guest test](../../tests/vm/network.py) | `make vm-network` with simulated routers for the cable and for Wi-Fi |

## Evidence

The image is `aa0e03b0…` of 26 December, built from commit `fa1f057` with the four Vulkan drivers. Later commits change documents, pictures and one guest test. All guests used KVM. Logs are in the worktree's private `out/n01/logs/` and `out/choose/pc/`, and in the folder of each runner. The image `21024418…` with the first version of the page passed the same tests before it ran on the PC.

| Check | Result |
| --- | --- |
| Checksums and inspection | Passed |
| Before a person asks | No network program, address, open port or stored password |
| Cable | Passed, `run-f07b3b95`. Ethernet appears in the list when the cable is plugged in, and nothing connects. Enter connects, and Enter again leaves nothing behind. 4.7 MiB of memory. |
| Wi-Fi | Passed, `run-n_63u224`. A wrong password is named and not stored, and the network stays in the list. The right one connects, with and without internet behind the router. The connection stays when the page is closed and ends on request. 7.3 MiB of memory. Nothing went out through the cable, which was plugged in all the time. |
| Cancel | Passed, `run-rc3k1t6c`. Esc during either connection leaves nothing running. |
| No network card | Passed, `run-ft2xorwn`. The page says so. |
| `make vm-start` | Passed all eight cases, `run-poj5m2n0` |
| `make vm-hardware`, `make vm-hardening` and `make vm` | Passed, `run-prievbc8`, `run-y9ptxhhh` and `run-pz9uayt8`. The virtual firmware stopped twice before it reached the loader, and that guest was started again. |
| `make vm-windows` | Passed in Blender and Wireshark, `run-vnptlvlj` |
| `make smoke` | Passed, `run-496mxtgi`: 20 switches, an interrupted start, the saved files and the return to the start screen. A first try beside another guest stopped because the test's text recognition took longer than 15 seconds. |
| `make login-image` and `make vm-state` | Passed, `build-jybnfy35` and `run-5f2a3r4c`: two independent installations |
| `make vm-recovery` | Passed all nine cases, the first four in `recovery-rkrrlxkn` and the other five in `recovery-l5widjmv`. The first run stopped at the damaged home folder: the screen was right, but the test's text recognition read `/hone` for `/home`. The test now accepts that. |
| A start through Ventoy | Passed three times without a key and once with Esc, on a virtual USB stick |
| Names | 315 files name Arch, as many as in the three images before |

**Weight** — The ISO grew by 11 MB to 3,197 MB. While the network is off it costs no memory: after closing an application, a median of 275 MiB was in use in 22 samples, from 253 to 307 MiB. It was 271 MiB with the first version of the page and 272 MiB with the last image without a network.

**Real internet** — Passed once with a private script, `run-ahk9xh0h`, on the image of 25 December with the new files added through a disk for changes. The guest found the address of Flathub's server and reached it.

**Tests** — All parts of `make check` passed, with 822 Python tests, 1 opt-in skip and 102 Rust tests. The independent checks and REUSE lint passed.

## What the run on the PC found

The maintainer used the page with the real Wi-Fi stick on 26 December, see the [record](../hardware/h01-2026-12-26.md). It connected, the internet worked, and the connection stayed while an application ran. So `iwd` works with this stick.

1. **A wrong password was reported as a network that does not answer.** iwd logs one of two events, and the helper knew only one. It now reads both.
2. **Networks left the list after Disconnect or Cancel.** Both stop iwd, whose list the page showed. It now keeps the networks it knows and searches again by itself.
3. **The screens did not look like one system.** Keys broke into a second row, the report had no structure, and some words were unusual. All of them now use one layout.

## What the guests found

1. **iwd takes the Wi-Fi card away when it stops.** It replaces each card with one of its own. The page then offered no second search. `DefaultInterface=*` makes it use the kernel's card.
2. **After a wrong password the right one failed too.** iwd then wants to ask a program for the next password in place of reading its file, once. The helper tries a second time.
3. **iwd names the reason only in its log.** D-Bus says "Operation failed" for everything. The helper reads the event line, which has the number of the reason.
4. **The firmware uses the cable too.** Two packets went out before SoftwareOS started. The test counts from the start screen on.
5. **A canceled request could have finished later.** The helper now notices that the page has closed its end, and only one request runs at a time.

## What the runs do not show

- **The message for a wrong password with a real router.** The log of the run on the PC is not kept, so the cause is likely but not proven.
- A real cable, and other Wi-Fi cards than the test PC's stick
- WPA3, networks with 5 GHz only, weak signals and moving between routers
- Networks with a login page. They connect, and the page says that there is no internet.
- An installed disk. It has the files, but nothing enables the socket there.

## Next safe action

1. The maintainer merges [the pull request](https://github.com/Axoineo/SoftwareOS/pull/40) when GitHub's checks have passed.
2. The real software list, step 4 of the [first-run design](../proposals/first-run.md).
3. One more look at the message for a wrong password on the PC, together with the next run that is needed there. The image on the USB stick may only be replaced after a yes.

**Reviewer** · None yet. **Released** · The guest slot is free.

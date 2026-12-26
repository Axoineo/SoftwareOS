<!--
SPDX-FileCopyrightText: Copyright © 2026 Axoineo
SPDX-License-Identifier: CC-BY-4.0
-->

# Network on request, by cable and by Wi-Fi

**26 December 2026** · Opus on `n01/network` from `origin/main` `5e8e3a3`, in the worktree `/home/alice/softwareos-opus-first-run`. This is step 3 of the [first-run design](../proposals/first-run.md#network-and-first-start). **No second reviewer has looked at this work, and no real Wi-Fi card has run it.** N01 is not in the backlog yet, so the release bar does not change.

## What changed

| Part | What it does |
| --- | --- |
| [Decision](../adr/0014.md) | Nothing connects by itself, nothing listens, one helper with five fixed requests |
| [Network page](../../crates/selector/src/network.rs) | Key `N` on the start screen. Lists the cable and the Wi-Fi networks, asks for a password, names each step and says why a connection failed. Follows [the rule for the keys](../adr/0013.md). |
| [Helper](../../crates/selector/src/bin/softwareos-network.rs) with its [socket](../../profiles/live/system/usr/lib/systemd/system/softwareos-network.socket) | Runs as root for one request, only for the live user. Starts and stops `iwd`, `systemd-networkd` and `systemd-resolved`. |
| Settings for [iwd](../../profiles/live/system/etc/iwd/main.conf), [cards](../../profiles/live/system/usr/lib/systemd/network/50-softwareos-cable.network) and [names](../../profiles/live/system/usr/lib/systemd/resolved.conf.d/softwareos.conf) | A plugged-in cable alone does nothing. No local name service and no other DNS server. |
| [Lock](../../locks/arch-x86_64.json) | Five more packages, 9.5 MB, approved by the maintainer on 26 December. 490 in all, SHA-256 `e86be16b…`. |
| [Guest test](../../tests/vm/network.py) | `make vm-network` with simulated routers for the cable and for Wi-Fi |

## Evidence

The image is `21024418…` of 26 December, built from commit `28b7280` with the four Vulkan drivers. Later commits change only documents. All guests used KVM. Logs are in the worktree's private `out/n01/logs/` and `out/choose/pc/`, and in the folder of each runner.

| Check | Result |
| --- | --- |
| Checksums and inspection | Passed |
| Before a person asks | No network program, address, open port or stored password |
| Cable | Passed, `run-y3a08r1s`. Without a cable the page says so. Plugging it in later connects nothing. Enter connects, and Enter again leaves nothing behind. 6.3 MiB of memory. |
| Wi-Fi | Passed, `run-x2khpp4m`. A wrong password is refused by name and not stored. The right one connects, with and without internet behind the router. The connection stays when the page is closed and ends on request. 6.0 MiB of memory. |
| Cancel | Passed, `run-czre6lzb`. Esc during either connection leaves nothing running, also when the cable is plugged in afterwards. |
| No network card | Passed, `run-i34bhnuu`. The page says so. |
| `make vm-start` | Passed all eight cases, `run-8zkt0wx4` |
| `make vm-hardware`, `make vm-hardening` and `make vm` | Passed, `run-pbe2josk`, `run-hpa1h13n` and `run-y5zkh1d7`. The firmware stopped once before it loaded the ISO, and the runner started that guest again. |
| `make vm-windows` | Passed in Blender and Wireshark, `run-adfozny5` |
| `make smoke` | Passed, `run-77qt3n40`: 20 switches, an interrupted start, the saved files and the return to the start screen |
| `make login-image` and `make vm-state` | Passed, `build-_pyciq3x` and `run-o7opsziq`: two independent installations |
| `make vm-recovery` | Passed all nine cases, `recovery-kbls9yoh` |
| A start through Ventoy | Passed three times without a key and once with Esc, on a virtual USB stick |
| Names | 315 files name Arch, as many as in the two images before |

**Weight** — The ISO grew by 11 MB to 3,197 MB. While the network is off it costs no memory: after closing an application, a median of 271 MiB was in use in 22 samples, and 272 MiB with the image before.

**Real internet** — Passed once with a private script, `run-ahk9xh0h`, on the image of 25 December with the new files added through a disk for changes. The guest found the address of Flathub's server and reached it.

**Tests** — All parts of `make check` passed, with 818 Python tests, 1 opt-in skip and 89 Rust tests. The independent checks and REUSE lint passed.

## What the guests found

1. **iwd takes the Wi-Fi card away when it stops.** It replaces each card with one of its own. The page then offered no second search. `DefaultInterface=*` makes it use the kernel's card.
2. **After a wrong password the right one failed too.** iwd then wants to ask a program for the next password in place of reading its file, once. The helper tries a second time.
3. **iwd names the reason only in its log.** D-Bus says "Operation failed" for everything. The helper reads the event line, which has the number of the reason.
4. **A canceled request could have finished later.** The helper now notices that the page has closed its end, and only one request runs at a time.

## What the runs do not show

- **A real Wi-Fi card.** The test PC's stick has the chip RTL8192EU, and people report trouble with its driver. wpa_supplicant is the fallback.
- WPA3, networks with 5 GHz only, weak signals and moving between routers
- Networks with a login page. They connect, and the page says that there is no internet.
- An installed disk. It has the files, but nothing enables the socket there.

## Next safe action

1. The maintainer decides about the push of `n01/network`.
2. A short run on the PC with the real stick. The image on the USB stick may only be replaced after a yes.

**Reviewer** · None yet. **Released** · The guest slot is free.

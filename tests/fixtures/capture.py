# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Build the P01 capture entirely in memory. No interfaces, sockets or input files."""

from ipaddress import IPv4Address
from struct import pack, unpack

CLIENT = (bytes.fromhex("020000000001"), IPv4Address("192.0.2.1").packed, 49152)
SERVER = (bytes.fromhex("020000000002"), IPv4Address("192.0.2.2").packed, 49153)
EPOCH = 1767225600  # 2026-01-01 00:00:00 UTC
PACKETS = (
    (CLIENT, SERVER, b"SoftwareOS P01 request 1"),
    (SERVER, CLIENT, b"SoftwareOS P01 reply 1"),
    (CLIENT, SERVER, b"SoftwareOS P01 request 2"),
)


def checksum(data):
    """Internet checksum for IPv4 and the UDP pseudo-header plus datagram."""
    padded = data + bytes(len(data) % 2)
    total = sum(unpack(f"!{len(padded) // 2}H", padded))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return total ^ 0xFFFF


def frame(number, src, dst, payload):
    src_mac, src_ip, src_port = src
    dst_mac, dst_ip, dst_port = dst
    length = 8 + len(payload)
    ports = pack("!HHH", src_port, dst_port, length)
    pseudo = src_ip + dst_ip + pack("!BBH", 0, 17, length)
    udp_sum = checksum(pseudo + ports + b"\x00\x00" + payload) or 0xFFFF
    udp = ports + pack("!H", udp_sum) + payload

    header = pack("!BBHHHBB", 0x45, 0, 20 + length, number, 0, 64, 17)
    ip_sum = checksum(header + b"\x00\x00" + src_ip + dst_ip)
    ip = header + pack("!H", ip_sum) + src_ip + dst_ip
    return dst_mac + src_mac + b"\x08\x00" + ip + udp


def capture():
    # Classic little-endian pcap 2.4, microsecond timestamps, Ethernet link type.
    data = bytearray(pack("<IHHIIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 1))
    for number, packet in enumerate(PACKETS, start=1):
        raw = frame(number, *packet)
        data += pack("<IIII", EPOCH, (number - 1) * 125000, len(raw), len(raw))
        data += raw
    return bytes(data)

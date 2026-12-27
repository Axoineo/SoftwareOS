# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Hide every window of the running application, as a button in its own title bar does.

Test guest only. windows.py hands this to a running guest, and it is never in an ISO. SoftwareOS's
own title bars have no such button, and no program of the image draws one of its own.
"""
from pathlib import Path
import socket
import struct

from guest_line import serve

MANAGER = b"zwlr_foreign_toplevel_manager_v1"
SET_MINIMIZED = 2  # Request of a zwlr_foreign_toplevel_handle_v1
DISPLAY, REGISTRY, ASKED, WINDOWS, SHOWN, HIDDEN = range(1, 7)


def message(target, opcode, body=b""):
    return struct.pack("<II", target, 8 + len(body) << 16 | opcode) + body


def text(value):
    data = value + b"\0"
    return struct.pack("<I", len(data)) + data.ljust(-(-len(data) // 4) * 4, b"\0")


def events(connection):
    """Every message that the compositor sends, as its object, its number and its content"""
    with connection.makefile("rb") as stream:
        while head := stream.read(8):
            target, word = struct.unpack("<II", head)
            yield target, word & 0xffff, stream.read((word >> 16) - 8)


def hide():
    path, = Path("/run/user/1000").glob("softwareos-app-*/wayland-0")
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(10)
        connection.connect(str(path))
        ask = lambda *words: connection.sendall(message(*words))
        ask(DISPLAY, 1, struct.pack("<I", REGISTRY))
        ask(DISPLAY, 0, struct.pack("<I", ASKED))
        windows = []
        for target, number, body in events(connection):
            if target == REGISTRY and number == 0 and body[8:].startswith(MANAGER + b"\0"):
                ask(REGISTRY, 0, body[:4] + text(MANAGER) + struct.pack("<II", 1, WINDOWS))
            elif target == ASKED:
                ask(DISPLAY, 0, struct.pack("<I", SHOWN))
            elif target == WINDOWS and number == 0:
                windows.append(*struct.unpack("<I", body))
            elif target == SHOWN:
                for window in windows:
                    ask(window, SET_MINIMIZED)
                ask(DISPLAY, 0, struct.pack("<I", HIDDEN))
            elif target == HIDDEN:
                return {"hidden": len(windows)}
    raise RuntimeError("the compositor ended the connection")


if __name__ == "__main__":
    serve(lambda command: {"hide": hide}[command]())

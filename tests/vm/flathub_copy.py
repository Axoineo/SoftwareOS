# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""A small copy of Flathub for the tests: made here, signed with a key of its own and served under
Flathub's name in a network that has no way out.

Nothing in it comes from Flathub. It has the same form: one shared library with the graphics
drivers beside it, a few applications, their descriptions and the signed index.
"""
import base64
import fcntl
import gzip
import http.server
import os
from pathlib import Path
import shutil
import socket
import ssl
import struct
import subprocess
import threading
import time
from xml.sax.saxutils import escape

from apps import FLATHUB

PLATFORM = "org.example.Platform"
LIBRARY = f"""[Runtime]
name={PLATFORM}
runtime={PLATFORM}/x86_64/1
sdk={PLATFORM}/x86_64/1

[Extension {PLATFORM}.GL]
version=1
directory=lib/gl
subdirectories=true
no-autodownload=true
download-if=active-gl-driver
"""
DRIVERS = f"[Runtime]\nname={PLATFORM}.GL.default\n\n[ExtensionOf]\nref=runtime/{PLATFORM}/x86_64/1\n"
APPLICATION = """[Application]
name={ident}
runtime={platform}/x86_64/1
sdk={platform}/x86_64/1
command=app

[Context]
shared=network;ipc;
sockets=session-bus;system-bus;{sockets}
devices=all;
filesystems=host;

[Session Bus Policy]
org.freedesktop.Flatpak=talk

[System Bus Policy]
org.freedesktop.login1=talk
"""
# Name, version, size in MB, how it draws and what it does. The rights above are more than any
# application may have, so its report shows what the session refuses.
APPLICATIONS = (
    ("Album", "1.2", 8, "wayland;", "Sort pictures & films"),
    ("Book", "3.0.1", 16, "wayland;fallback-x11;", "Read and write"),
    ("Chess", "12", 4, "wayland;", "Play chess"),
    ("Draw", "0.9", 2, "wayland;x11;pulseaudio;", "Draw lines"),
    ("Edit", "9", 1, "wayland;", "Edit text in a terminal"),
    ("Hang", "1", 1, "wayland;", "Never opens a window"),
    ("Old", "2", 1, "x11;", "An old tool"),
)
# What the desktop files of some of them say. The others have none.
DESKTOP = {"Edit": "Exec=app edit %F\nTerminal=true", "Hang": "Exec=app hang\nTerminal=false",
           "Vim": "Exec=vim %F\nTerminal=true"}
# This computer's own Vim, for the test that asks for it. Like Flathub's, its description does not
# say that it needs a terminal.
VIM = ("Vim", "9.2", 1, "wayland;x11;", "Edit text with the real Vim")


def ident(name):
    return f"org.example.{name}"


def component(name, version, summary):
    return (f'<component type="desktop-application"><id>{ident(name)}</id><name>{name}</name>'
            f"<summary>{escape(summary)}</summary>"
            f'<bundle type="flatpak" runtime="{PLATFORM}/x86_64/1">'
            f"app/{ident(name)}/x86_64/stable</bundle>"
            f'<releases><release version="{version}" timestamp="1"/></releases></component>')


class Copy:
    """The files of the server, and what a guest needs to trust them"""

    def __init__(self, folder, vim=False):
        self.folder = folder
        self.applications = (*APPLICATIONS, VIM) if vim else APPLICATIONS
        self.root = folder / "server"
        self.repository = self.root / "repo"
        self.root.mkdir(parents=True)
        self.keys = folder / "keys"
        self.keys.mkdir(mode=0o700)
        self.env = {**os.environ, "HOME": str(folder), "GNUPGHOME": str(self.keys),
                    "FLATPAK_USER_DIR": str(folder / "none"), "LANG": "C.UTF-8"}
        try:
            self.build()
        finally:
            self.run("gpgconf", "--kill", "all")
        self.certificates()

    def run(self, *words):
        return subprocess.run([str(word) for word in words], cwd=self.folder, env=self.env,
                              check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout

    def build(self):
        self.run("gpg", "--batch", "--passphrase", "", "--quick-generate-key",
                 "SoftwareOS test <test@softwareos.invalid>", "ed25519", "sign", "0")
        rows = self.run("gpg", "--batch", "--with-colons", "--list-secret-keys").decode()
        self.key = next(row.split(":")[9] for row in rows.splitlines() if row.startswith("fpr"))
        program = self.folder / "app"
        self.run("cc", "-static", "-O2", "-o", program, Path(__file__).with_name("software_app.c"))
        self.export(PLATFORM, LIBRARY, 12, "1", "--runtime")
        self.export(f"{PLATFORM}.GL.default", DRIVERS, 4, "1", "--runtime")
        for name, _, size, sockets, _ in self.applications:
            text = APPLICATION.format(ident=ident(name), platform=PLATFORM, sockets=sockets)
            self.export(ident(name), text, size, "stable", program=program)
        self.run("flatpak", "build-update-repo", "--generate-static-deltas", *self.signature(),
                 self.repository)
        parts = "".join(component(name, version, summary)
                        for name, version, _, _, summary in self.applications)
        descriptions = self.repository / "appstream/x86_64/appstream.xml.gz"
        descriptions.parent.mkdir(parents=True)
        descriptions.write_bytes(gzip.compress(
            f'<?xml version="1.0"?>\n<components version="0.8">{parts}</components>'.encode()))

    def signature(self):
        return f"--gpg-sign={self.key}", f"--gpg-homedir={self.keys}"

    def export(self, name, metadata, megabytes, branch, *options, program=None):
        """Put software with so many bytes that no compression makes smaller into the repository."""
        folder = self.folder / "build" / name
        files = folder / "files"
        (files / "bin").mkdir(parents=True)
        (folder / "metadata").write_text(metadata)
        for number in range(megabytes):
            (files / f"data-{number}").write_bytes(os.urandom(10**6))
        if program:
            shutil.copy(program, files / "bin/app")
            (folder / "export").mkdir()
            short = name.rsplit(".", 1)[1]
            if short == VIM[0]:
                self.vim(files)
            if text := DESKTOP.get(short):
                entries = folder / "export/share/applications"
                entries.mkdir(parents=True)
                (entries / f"{name}.desktop").write_text(
                    f"[Desktop Entry]\nType=Application\nName={short}\n{text}\n")
        else:
            (files / "lib/gl").mkdir(parents=True)
            options = (*options, "--files=files")
        self.run("flatpak", "build-export", "--disable-sandbox", *options, *self.signature(),
                 self.repository, folder, branch)

    def vim(self, files):
        """Put this computer's Vim with its libraries into an application."""
        source = Path(shutil.which("vim")).resolve()
        found = self.run("ldd", source).decode()
        libraries = [Path(word) for word in found.split() if word.startswith("/")]
        (files / "lib").mkdir(exist_ok=True)
        for library in libraries:
            shutil.copy(library.resolve(), files / "lib" / library.name)
        shutil.copy(source, files / "bin/vim.real")
        loader = next(library.name for library in libraries if library.name.startswith("ld-linux"))
        # The library of the copy has no shell, so a small program starts it, see software_app.c.
        (files / "bin/vim").symlink_to("app")
        (files / "lib/loader").symlink_to(loader)
        runtime = next(Path("/usr/share/vim").glob("vim[0-9]*"))
        for name in ("autoload", "syntax"):
            shutil.copytree(runtime / name, files / "share/vim" / name)
        for name in ("defaults.vim", "filetype.vim"):
            shutil.copy(runtime / name, files / "share/vim")

    def certificates(self):
        """An authority for this run alone, and a certificate for Flathub's name."""
        settings = self.folder / "openssl.cnf"
        settings.write_text("[req]\ndistinguished_name=name\n[name]\n")
        new = ("openssl", "req", "-x509", "-config", settings, "-newkey", "ec", "-pkeyopt",
               "ec_paramgen_curve:P-256", "-nodes", "-days", "2")
        self.run(*new, "-keyout", "authority.key", "-out", "authority.pem", "-subj",
                 "/CN=SoftwareOS test authority", "-addext", "basicConstraints=critical,CA:TRUE",
                 "-addext", "keyUsage=critical,keyCertSign",
                 "-addext", "subjectKeyIdentifier=hash")
        self.run(*new, "-CA", "authority.pem", "-CAkey", "authority.key", "-keyout", "server.key",
                 "-out", "server.pem", "-subj", f"/CN={FLATHUB}",
                 "-addext", f"subjectAltName=DNS:{FLATHUB}",
                 "-addext", "basicConstraints=critical,CA:FALSE",
                 "-addext", "keyUsage=critical,digitalSignature",
                 "-addext", "extendedKeyUsage=serverAuth",
                 "-addext", "authorityKeyIdentifier=keyid")

    def trust(self):
        """Files that let a guest trust this copy, and nothing else, as Flathub"""
        key = base64.b64encode(self.run("gpg", "--batch", "--export", self.key)).decode()
        return {
            "/usr/share/softwareos/flathub.flatpakrepo":
                f"[Flatpak Repo]\nTitle=Test\nUrl=https://{FLATHUB}/repo/\nGPGKey={key}\n".encode(),
            "/etc/ca-certificates/extracted/tls-ca-bundle.pem":
                (self.folder / "authority.pem").read_bytes(),
        }

    def files(self, name):
        """Where the server has what only this application needs"""
        rows = self.run("ostree", f"--repo={self.repository}", "ls", "-R", "-C",
                        f"app/{ident(name)}/x86_64/stable").decode().splitlines()
        sums = [row.split()[4] for row in rows if "/files/data-" in row]
        return [f"/repo/objects/{found[:2]}/{found[2:]}.filez" for found in sums]


class Answer(http.server.SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 60

    def do_GET(self):
        while self.server.still:
            time.sleep(0.1)
        if self.server.silent:
            self.close_connection = True
        elif self.path in self.server.missing:
            self.send_error(404)
        else:
            super().do_GET()

    def copyfile(self, source, outputfile):
        while block := source.read(2**14):
            if self.server.silent:
                raise ConnectionAbortedError
            if self.path in self.server.slow:
                with self.server.turn:
                    time.sleep(len(block) / self.server.SLOW)
            outputfile.write(block)
            self.server.sent += len(block)

    def log_message(self, *_):
        pass


class Server(http.server.ThreadingHTTPServer):
    """Serves the copy as Flathub does. A test can slow down or lose some of it. A still server keeps
    a person waiting, and a silent one hangs up."""
    daemon_threads = True
    SLOW = 50_000  # Bytes per second for everything that is slow

    def __init__(self, copy):
        self.copy, self.sent = copy, 0
        self.turn = threading.Lock()
        self.heal()
        super().__init__(("127.0.0.1", 443),
                         lambda *args: Answer(*args, directory=str(copy.root)))
        context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        context.load_cert_chain(copy.folder / "server.pem", copy.folder / "server.key")
        # Each connection does its own part, so a slow one does not stop the others.
        self.socket = context.wrap_socket(self.socket, server_side=True,
                                          do_handshake_on_connect=False)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def heal(self):
        self.slow, self.missing, self.silent, self.still = set(), set(), False, False

    def hold(self, *names):
        """Let these applications load so slowly that a test can look at them."""
        self.slow = {path for name in names for path in self.copy.files(name)}

    def lose(self, *names):
        """Answer that these applications have parts which are not there."""
        self.missing = {path for name in names for path in self.copy.files(name)}

    def handle_error(self, request, client_address):
        pass  # A guest that ends a connection is a part of the tests.


def alone():
    """Move this process into a network of its own, before it starts any thread.

    Its server, and QEMU with the guest behind it, then find each other and nothing else.
    """
    person, group = os.getuid(), os.getgid()
    os.unshare(os.CLONE_NEWUSER | os.CLONE_NEWNET)
    for name, text in (("setgroups", "deny"), ("uid_map", f"0 {person} 1"),
                       ("gid_map", f"0 {group} 1")):
        Path("/proc/self", name).write_text(text)
    up = struct.pack("16sH14x", b"lo", 1)  # The interface, and the flag that it is up
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as line:
        fcntl.ioctl(line, 0x8914, up)  # SIOCSIFFLAGS


def is_alone():
    return [name for _, name in socket.if_nameindex()] == ["lo"]

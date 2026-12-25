# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

"""Build a private, self-testing UEFI disk from an audited SoftwareOS ISO."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import disk
from image import inventory, live_manifests, medium
from resolve import LOCK, ROOT, digest, verify_file

OUT = ROOT / "out/d01"
PROFILE = ROOT / "profiles/installed"


def run(*args, **kwargs):
    subprocess.run(args, check=True, **kwargs)


def extract(iso, expected, work):
    if iso.suffix != ".iso" or not re.fullmatch("[a-f0-9]{64}", expected):
        raise ValueError("provide ISO and ISO_SHA256 from the trusted build")
    verify_file(iso, expected)
    inventory(iso, json.loads(LOCK.read_text())["packages"])
    fs = work / "airootfs.erofs"
    with fs.open("xb") as stream:
        run("bsdtar", "-xOf", iso, f"{medium()}/x86_64/airootfs.erofs", stdout=stream)
    tree = work / "tree"
    run("fsck.erofs", f"--extract={tree}", "--preserve", "--xattrs", fs,
        stdout=subprocess.DEVNULL)
    return tree


def install_login(tree):
    etc = tree / "etc"
    units = etc / "systemd/system"
    state = tree / "usr/lib/softwareos/state"
    state.mkdir()
    for name in ("preferences.py", "identity.py", "login.py"):
        shutil.copyfile(PROFILE / "state" / name, state / name)
        (state / name).chmod(0o755 if name == "login.py" else 0o644)
    shell = "/usr/lib/softwareos/state/login.py"
    passwd = etc / "passwd"
    old = "live:x:1000:1000:SoftwareOS Live:/home/live:/usr/bin/softwareos-selector"
    if old not in passwd.read_text().splitlines():
        raise ValueError("unexpected session account")
    passwd.write_text(passwd.read_text().replace(old, f"live:x:1000:1000:SoftwareOS:/home/live:{shell}"))
    with (etc / "shells").open("a") as stream:
        stream.write(f"\n{shell}\n")
    shutil.copyfile(PROFILE / "state/identity.service", units / "softwareos-identity.service")
    # tty1 is the only console, so it must return after any number of exits, as on the live system.
    (units / "getty@tty1.service.d/login.conf").write_text(
        "[Unit]\nRequires=softwareos-identity.service\nAfter=softwareos-identity.service\n"
        "StartLimitIntervalSec=0\n\n[Service]\nRestartSec=2s\n")
    binary = tree / "usr/bin/softwareos-selector"
    shutil.copyfile(ROOT / "target/release/softwareos-selector", binary)
    binary.chmod(0o755)


def configure(tree, parts, login=False):
    etc = tree / "etc"
    units = etc / "systemd/system"
    catalog = tree / "usr/share/softwareos/catalog"
    if ({p.name: p.read_bytes() for p in catalog.glob("*.toml")}
            != {p.name: p.read_bytes() for p in live_manifests()}):
        raise ValueError("installed catalog differs from current application profile")
    shadow = (etc / "shadow").read_text().splitlines()
    for user in ("root", "live"):
        if not any(row.startswith(f"{user}:!:") for row in shadow):
            raise ValueError(f"{user} must be locked")
    (units / "getty@tty1.service.d/selector.conf").unlink()
    if login:
        install_login(tree)
    else:
        (units / "getty.target.wants/getty@tty1.service").unlink()
        (units / "getty@.service").symlink_to("/dev/null")
    for name in ("serial-getty@", "console-getty"):
        (units / f"{name}.service").symlink_to("/dev/null")
    (etc / "mkinitcpio.conf.d/archiso.conf").unlink()
    (etc / "machine-id").write_text("")
    # The installed root must never depend on live media or an overlay. /var and /home are
    # checked before each mount and turn read-only if ext4 finds an error later.
    options = "nosuid,nodev,errors=remount-ro 0 2"
    (etc / "fstab").write_text(
        "/dev/mapper/root / ext4 ro 0 0\n"
        f"PARTUUID={parts['state'].uuid} /var ext4 {options}\n"
        f"PARTUUID={parts['home'].uuid} /home ext4 {options}\n"
        "tmpfs /tmp tmpfs mode=1777,nosuid,nodev,size=256M 0 0\n")
    if login:
        # The catalog checks each path component and refuses symlinks.
        with (etc / "fstab").open("a") as stream:
            stream.write("/usr/lib/sysimage/pacman /var/lib/pacman none bind,ro 0 0\n")
        return
    service = "softwareos-storage-check.service"
    shutil.copyfile(PROFILE / service, units / service)
    (units / "multi-user.target.wants" / service).symlink_to("../" + service)
    shutil.copyfile(PROFILE / "storage-check.sh", tree / "usr/lib/softwareos/storage-check.sh")


def initramfs(tree, work, version):
    # Use the target's mkinitcpio and modules. Expose only an empty output directory.
    boot = work / "boot"
    boot.mkdir()
    run("bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
        "--setenv", "PATH", "/usr/bin", "--ro-bind", tree, "/", "--dev", "/dev",
        "--proc", "/proc", "--tmpfs", "/tmp", "--ro-bind", PROFILE / "mkinitcpio.conf",
        "/tmp/installed.conf", "--bind", boot, "/boot", "--", "/usr/bin/mkinitcpio",
        "-n", "--nopost", "-t", "/tmp", "-c", "/tmp/installed.conf", "-k", version,
        "-g", "/boot/initrd")
    return boot / "initrd"


def filesystems(tree, work, parts, login=False):
    # Keep the package database with its matching binaries across slot changes.
    db = tree / "var/lib/pacman"
    target = tree / "usr/lib/sysimage/pacman"
    target.parent.mkdir(exist_ok=True)
    db.rename(target)
    if login:
        db.mkdir(mode=0o755)
    else:
        db.symlink_to("/usr/lib/sysimage/pacman")
    files = {}
    for label, source in (("state", "var"), ("home", "home"), ("system-a", None)):
        seed = tree
        if source:
            seed = work / source
            (tree / source).rename(seed)
            (tree / source).mkdir()
        path = work / f"{label}.ext4"
        disk.allocate(path, parts[label].size)
        options = [] if source else ["-O", "^has_journal"]
        run("mkfs.ext4", "-q", "-F", "-L", label, "-m", "0", "-d", seed, *options, path)
        files[label] = path
    hashes = files["verity-a"] = work / "verity-a"
    root = files["system-a"]
    run("veritysetup", "format", root, hashes, "--hash=sha256",
        "--root-hash-file", work / "roothash")
    roothash = (work / "roothash").read_text().strip()
    if not re.fullmatch("[a-f0-9]{64}", roothash):
        raise ValueError("missing SHA-256 root hash")
    run("veritysetup", "verify", root, hashes, roothash)
    return files, roothash


def command_line(parts, roothash, login=False):
    # The kernel's default console is the screen. A good start shows nothing there, a failed
    # service is always named, and a panic stays readable for 15 seconds before the restart.
    mode = "systemd.machine_id=firmware softwareos.login" if login else "softwareos.storage-check"
    return (f"ro root=/dev/mapper/root roothash={roothash} "
            f"systemd.verity_root_data=PARTUUID={parts['system-a'].uuid} "
            f"systemd.verity_root_hash=PARTUUID={parts['verity-a'].uuid} "
            "systemd.verity_root_options=panic-on-corruption panic=15 drm.panic_screen=user "
            "rd.systemd.mask=emergency.service rd.systemd.mask=rescue.service "
            "systemd.gpt_auto=0 systemd.getty_auto=0 quiet systemd.show_status=error "
            # Its start file has no start picture yet, so the units must not start one late.
            "plymouth.enable=0 "
            + mode)


def make_esp(tree, work, folder, kernel, initrd, cmdline, size):
    efi = tree / "usr/lib/systemd/boot/efi"
    loader, uki = work / "BOOTX64.EFI", work / "softwareos-a.efi"
    cert = folder / "test-cert.pem"
    # Never accept an external key or write a private key into the image or artifacts.
    with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp:
        key = Path(tmp) / "test.key"
        run("openssl", "req", "-new", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-subj", "/CN=SoftwareOS disposable VM only", "-days", "1",
            "-keyout", key, "-out", cert, stderr=subprocess.DEVNULL)
        run("ukify", "build", "--config=/dev/null", "--linux", kernel,
            "--uname", kernel.parent.name, "--initrd", initrd, "--cmdline", cmdline,
            "--stub", efi / "linuxx64.efi.stub", f"--os-release=@{tree / 'etc/os-release'}",
            "--output", work / "unsigned.efi")
        for src, dst in ((efi / "systemd-bootx64.efi", loader), (work / "unsigned.efi", uki)):
            run("sbsign", "--key", key, "--cert", cert, "--output", dst, src)
            run("sbverify", "--cert", cert, dst)
    config = work / "loader.conf"
    config.write_text("default softwareos-a.efi\ntimeout 0\neditor no\n")
    esp = work / "esp.fat"
    disk.allocate(esp, size)
    run("mformat", "-i", esp, "-F", "::")
    run("mmd", "-i", esp, "::/EFI", "::/EFI/BOOT", "::/EFI/Linux", "::/loader")
    for file, directory in ((loader, "EFI/BOOT"), (uki, "EFI/Linux"), (config, "loader")):
        run("mcopy", "-i", esp, file, f"::/{directory}/")
    return esp


def build(folder, work, tree, size, parts, expected, login=False):
    configure(tree, parts, login)
    kernel, = (tree / "usr/lib/modules").glob("*/vmlinuz")
    initrd = initramfs(tree, work, kernel.parent.name)
    files, roothash = filesystems(tree, work, parts, login)
    cmdline = command_line(parts, roothash, login)
    files["esp"] = make_esp(tree, work, folder, kernel, initrd, cmdline, parts["esp"].size)
    path = disk.assemble(folder, size, parts, files)
    report = {"iso_sha256": expected, "lock_sha256": digest(LOCK), "cmdline": cmdline,
              "kernel": kernel.parent.name, "disk_sha256": digest(path),
              "test_cert_sha256": digest(folder / "test-cert.pem")}
    (folder / "build.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"DISK={path} DISK_SHA256={report['disk_sha256']}")


def main():
    if sys.argv[1:] not in ([], ["--login"]):
        raise ValueError("only --login is supported")
    login = bool(sys.argv[1:])
    size = int(os.getenv("DISK_MIB", "20480"))
    parts = disk.plan(size)
    if os.getuid() != 0 or Path("/proc/self/uid_map").read_text().split()[1] == "0":
        raise ValueError("use make image as an ordinary user with subordinate IDs")
    os.umask(0o022)
    output = ROOT / "out/d03" if login else OUT
    output.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=output, prefix="build-"))
    print(f"Building private test disk in {folder}", flush=True)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        work = Path(tmp)
        expected = os.getenv("ISO_SHA256", "")
        tree = extract(Path(os.getenv("ISO", "")).absolute(), expected, work)
        build(folder, work, tree, size, parts, expected, login)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Installed image failed: {exc}")

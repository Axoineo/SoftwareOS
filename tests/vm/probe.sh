#!/usr/bin/sh
# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

# Test guest only. hardening.py places this on a disposable overlay disk, never in an ISO.
exec >/dev/virtio-ports/org.softwareos.probe 2>/dev/null
tries=0
until pgrep -u 1000 -f softwareos-selector >/dev/null || [ $tries -ge 90 ]; do
    tries=$((tries + 1))
    sleep 1
done
section() { printf '\n[%s]\n' "$1"; }
attempt() {
    name=$1
    shift
    if setpriv --reuid=1000 --regid=1000 --clear-groups "$@" </dev/null >/dev/null 2>&1; then
        echo "$name allowed"
    else
        echo "$name denied"
    fi
}
section network
ss -H -lntup
ss -H -l --vsock
section ssh
ls -d /run/ssh-unix-local /run/systemd/generator*/*ssh* /run/systemd/generator*/*/*ssh*
section units
systemctl list-units --plain --no-legend --state=active,activating --type=service,socket,timer | awk '{print $1}'
section failed
systemctl list-units --plain --no-legend --state=failed | awk '{print $1}'
section sessions
loginctl list-sessions --no-legend | awk '{print $3, $4}'
section processes
ps -eo user:32=,tty=,comm=
section setid
find / -xdev -type f -perm /6000
section sysctl
sysctl kernel.dmesg_restrict kernel.kptr_restrict kernel.kexec_load_disabled \
    kernel.unprivileged_bpf_disabled kernel.yama.ptrace_scope \
    dev.tty.ldisc_autoload dev.tty.legacy_tiocsti
section tty
stat -c '%U %a' /dev/tty1
section live
attempt control /usr/bin/true
attempt shadow cat /etc/shadow
attempt kernel-log dmesg
attempt system-journal sh -c 'journalctl -b _PID=1 -n 1 -q | grep -q .'
# logind gives the seat user the optical drive. Its contents are public. Disks are not.
attempt read-disk dd if=/dev/vda of=/dev/null bs=512 count=1
attempt write-disk sh -c ': >>/dev/vda'
attempt other-console sh -c ': </dev/tty2'
attempt sudo sudo -n true
attempt su su -c true
attempt start-unit systemctl --no-ask-password start debug-shell.service
attempt transient-root systemd-run --no-ask-password --wait true
attempt write-catalog touch /usr/share/softwareos/catalog/extra.toml
section sampler
attempt process-memory sh -c 'cat /proc/self/smaps_rollup /proc/self/stat'
attempt cgroup cat /sys/fs/cgroup/user.slice/memory.current /sys/fs/cgroup/user.slice/cpu.stat
attempt pressure cat /proc/pressure/cpu
section end
echo SOFTWAREOS-PROBE-DONE >/dev/ttyS0

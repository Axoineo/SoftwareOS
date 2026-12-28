# SPDX-FileCopyrightText: Copyright © 2026 Axoineo
# SPDX-License-Identifier: GPL-3.0-or-later

# The shell of the terminal. The start screen names the space below its bar with the logo.
stty rows "$SOFTWAREOS_ROWS"
softwareos_bar=$SOFTWAREOS_BAR
unset SOFTWAREOS_BAR SOFTWAREOS_ROWS

. /etc/profile
if [[ -r ~/.bashrc ]]; then
    . ~/.bashrc
fi

# A program may have used the whole screen, so the bar comes back before each command.
PROMPT_COMMAND+=('printf %s "$softwareos_bar"')
# Nobody could wake a stopped shell up again.
enable -n suspend

command_not_found_handle() {
    case $1 in
        sudo | su | doas | apt | apt-get | dnf)
            echo "SoftwareOS has no $1. The system is read-only, so no command can change it."
            echo "For more software type exit, then press A on the start screen."
            ;;
        *) echo "$1: command not found" ;;
    esac >&2
    return 127
}
# This one exists, but it cannot give more rights.
su() { command_not_found_handle su; }

echo "Type exit to go back to the start screen."

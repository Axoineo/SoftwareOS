// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

// The application of the small test copy of Flathub, see software.py. It has no window. Each start
// writes what it can reach into the person's documents and ends after a few seconds. Called with
// "hang" it ignores every signal that it can and never ends. Called with "edit" it is a program for
// a terminal that fills the screen until somebody types q or x. Called as "vim" it is this
// computer's Vim.
#include <dirent.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/un.h>
#include <termios.h>
#include <unistd.h>

static FILE *report;

static void list(const char *name, const char *path) {
    DIR *folder = opendir(path);
    fprintf(report, "%s", name);
    for (struct dirent *entry; folder && (entry = readdir(folder));)
        if (strcmp(entry->d_name, ".") && strcmp(entry->d_name, ".."))
            fprintf(report, " %s", entry->d_name);
    fprintf(report, "\n");
    if (folder)
        closedir(folder);
}

static void setting(const char *name) {
    const char *value = getenv(name);
    fprintf(report, "%s %s\n", name, value ? value : "");
}

// Connect to a socket and do not wait longer than a few seconds for its answers.
static int reach(const char *path) {
    struct sockaddr_un address = {.sun_family = AF_UNIX};
    struct timeval limit = {.tv_sec = 5};
    int line = socket(AF_UNIX, SOCK_STREAM, 0);
    strncpy(address.sun_path, path, sizeof address.sun_path - 1);
    setsockopt(line, SOL_SOCKET, SO_RCVTIMEO, &limit, sizeof limit);
    if (!connect(line, (struct sockaddr *)&address, sizeof address))
        return line;
    close(line);
    return -1;
}

// Add one field to the head of a D-Bus message: its number, its type and a text.
static size_t field(char *message, size_t end, char number, char type, const char *text) {
    uint32_t length = strlen(text);
    end = (end + 7) / 8 * 8;
    message[end] = number;
    message[end + 1] = 1;
    message[end + 2] = type;
    memcpy(message + end + 4, &length, 4);
    memcpy(message + end + 8, text, length);
    return end + 8 + length + 1;
}

static int call(int line, uint32_t number, const char *to, const char *interface, const char *method) {
    char message[512] = {'l', 1, 0, 1};
    size_t end = field(message, 16, 1, 'o', "/org/freedesktop/DBus");
    end = field(message, end, 2, 's', interface);
    end = field(message, end, 3, 's', method);
    end = field(message, end, 6, 's', to);
    uint32_t length = end - 16;
    memcpy(message + 8, &number, 4);
    memcpy(message + 12, &length, 4);
    end = (end + 7) / 8 * 8;
    return write(line, message, end) == (ssize_t)end;
}

// Whether a program with this name answers on a message bus
static int answers(const char *bus, const char *name) {
    static const char greeting[] = "\0AUTH EXTERNAL\r\nDATA\r\nBEGIN\r\n";
    int line = reach(bus), lines = 0, replies = 0, type = 0;
    if (line < 0 || write(line, greeting, sizeof greeting - 1) < 0)
        return 0;
    for (char letter; lines < 2 && read(line, &letter, 1) == 1;)
        lines += letter == '\n';
    if (!call(line, 1, "org.freedesktop.DBus", "org.freedesktop.DBus", "Hello")
        || !call(line, 2, name, "org.freedesktop.DBus.Peer", "Ping"))
        return 0;
    // Each call has one answer, of type 2 or of type 3 for an error. Other messages come between.
    for (char head[16]; replies < 2 && recv(line, head, 16, MSG_WAITALL) == 16;) {
        uint32_t body, fields;
        memcpy(&body, head + 4, 4);
        memcpy(&fields, head + 12, 4);
        char rest;
        for (size_t left = body + (fields + 7) / 8 * 8; left && read(line, &rest, 1) == 1;)
            left--;
        type = head[1];
        replies += type == 2 || type == 3;
    }
    close(line);
    return replies == 2 && type == 2;
}

static void say(const char *name, int value) {
    fprintf(report, "%s %s\n", name, value ? "yes" : "no");
}

static _Noreturn void hang(void) {
    for (int number = 1; number < 32; number++)
        signal(number, SIG_IGN);
    for (;;)
        pause();
}

static int edit(void) {
    struct winsize size;
    struct termios usual, raw;
    const char *term = getenv("TERM"), *display = getenv("WAYLAND_DISPLAY");
    char key = 0;
    if (tcgetattr(0, &usual) || ioctl(1, TIOCGWINSZ, &size))
        return 5;
    raw = usual;
    cfmakeraw(&raw);
    tcsetattr(0, TCSANOW, &raw);
    // The first and the last row, and a region for scrolling as Vim sets it
    printf("\033[1;%dr\033[H\033[2JFIRST ROW %s %s\033[%d;1HLAST ROW %d", size.ws_row, term ? term : "-",
           display && *display ? "window" : "console", size.ws_row, size.ws_row);
    fflush(stdout);
    while (key != 'q' && key != 'x' && read(0, &key, 1) == 1)
        ;
    tcsetattr(0, TCSANOW, &usual);
    return key == 'q' ? 0 : 7;
}

int main(int count, char **words) {
    const char *own = strrchr(words[0], '/');
    if (!strcmp(own ? own + 1 : words[0], "vim")) {
        setenv("VIMRUNTIME", "/app/share/vim", 1);
        execl("/app/lib/loader", "vim", "--library-path", "/app/lib", "/app/bin/vim.real", "-u",
              "/app/share/vim/defaults.vim", NULL);
        return 6;
    }
    if (count > 1 && !strcmp(words[1], "hang"))
        hang();
    if (count > 1 && !strcmp(words[1], "edit"))
        return edit();
    char path[512], part[560];
    const char *home = getenv("HOME"), *id = getenv("FLATPAK_ID"), *run = getenv("XDG_RUNTIME_DIR");
    if (!home || !id || !run)
        return 2;
    snprintf(path, sizeof path, "%s/Documents/%s", home, id);
    snprintf(part, sizeof part, "%s.part", path);
    if (!(report = fopen(part, "w")))
        return 3;
    list("home", home);
    list("dev", "/dev");
    list("runtime", run);
    setting("LANG");
    setting("DISPLAY");
    say("logind", answers("/run/dbus/system_bus_socket", "org.freedesktop.login1"));
    snprintf(path, sizeof path, "%s/bus", run);
    say("outside", answers(path, "org.freedesktop.Flatpak"));
    say("portal", answers(path, "org.freedesktop.portal.Flatpak"));
    snprintf(path, sizeof path, "%s/systemd/private", run);
    say("manager", reach(path) >= 0);
    say("sound", reach("/run/flatpak/pulse/native") >= 0);
    fclose(report);
    sleep(10);
    snprintf(path, sizeof path, "%s/Documents/%s", home, id);
    return rename(part, path) ? 4 : 0;
}

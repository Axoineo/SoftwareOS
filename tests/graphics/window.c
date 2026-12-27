// SPDX-FileCopyrightText: Copyright © 2026 Axoineo
// SPDX-License-Identifier: GPL-3.0-or-later

#include <gtk/gtk.h>

static void painted(GdkFrameClock *clock, GtkWidget *window) {
    (void)clock;
    if (gtk_widget_get_mapped(window) &&
        !g_file_set_contents("painted", "ready", -1, NULL))
        g_error("Could not report first paint");
}

static gboolean close_requested(gpointer window) {
    if (!g_file_test("close", G_FILE_TEST_EXISTS))
        return G_SOURCE_CONTINUE;
    gtk_window_close(GTK_WINDOW(window));
    return G_SOURCE_REMOVE;
}

int main(void) {
    gdk_set_allowed_backends("wayland");
    gtk_init(NULL, NULL);
    GtkWidget *window = gtk_window_new(GTK_WINDOW_TOPLEVEL);
    gtk_window_set_title(GTK_WINDOW(window), "SoftwareOS graphics check");
    gtk_window_set_default_size(GTK_WINDOW(window), 420, 180);
    gtk_container_add(GTK_CONTAINER(window),
                      gtk_label_new("The graphics check is running.\n"
                                    "This window closes by itself."));
    g_signal_connect(window, "destroy", G_CALLBACK(gtk_main_quit), NULL);
    gtk_widget_show_all(window);
    g_signal_connect(gtk_widget_get_frame_clock(window), "after-paint",
                     G_CALLBACK(painted), window);
    g_timeout_add(25, close_requested, window);
    gtk_main();
    return 0;
}

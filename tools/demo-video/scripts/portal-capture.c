/*
 * Window-only XDG ScreenCast portal -> PipeWire -> GStreamer MP4 capture helper.
 *
 * Build:
 *   gcc -O2 -Wall -Wextra tools/demo-video/scripts/portal-capture.c \
 *     -o tools/demo-video/scripts/portal-capture \
 *     $(pkg-config --cflags --libs gio-2.0 gstreamer-1.0)
 *
 * Usage:
 *   portal-capture <output.mp4> <duration_sec> [--cursor=hidden|embedded]
 */

#define _GNU_SOURCE
#include <errno.h>
#include <gio/gio.h>
#include <gio/gunixfdlist.h>
#include <glib-unix.h>
#include <gst/gst.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define PORTAL_DEST "org.freedesktop.portal.Desktop"
#define PORTAL_PATH "/org/freedesktop/portal/desktop"
#define PORTAL_SC_IFACE "org.freedesktop.portal.ScreenCast"
#define PORTAL_REQ_IFACE "org.freedesktop.portal.Request"
#define PORTAL_SES_IFACE "org.freedesktop.portal.Session"

typedef struct {
    GMainLoop *loop;
    bool got_response;
    bool timed_out;
    guint32 code;
    GVariant *results;
} RequestWait;

typedef struct {
    GMainLoop *loop;
    GstElement *pipeline;
    guint timer_id;
    guint sigint_id;
    guint sigterm_id;
    bool eos_sent;
    bool failed;
} RecordState;

static char *sender_token_from_unique_name(const char *unique_name) {
    const char *start = (unique_name[0] == ':') ? unique_name + 1 : unique_name;
    char *tok = g_strdup(start);
    for (char *p = tok; *p; p++) {
        if (*p == '.' || *p == '-') {
            *p = '_';
        }
    }
    return tok;
}

static void on_portal_response(GDBusConnection *conn G_GNUC_UNUSED,
                               const char *sender_name G_GNUC_UNUSED,
                               const char *object_path G_GNUC_UNUSED,
                               const char *interface_name G_GNUC_UNUSED,
                               const char *signal_name G_GNUC_UNUSED,
                               GVariant *parameters,
                               gpointer user_data) {
    RequestWait *rw = (RequestWait *)user_data;
    GVariant *results = NULL;
    g_variant_get(parameters, "(u@a{sv})", &rw->code, &results);
    rw->results = results;
    rw->got_response = true;
    g_main_loop_quit(rw->loop);
}

static gboolean on_wait_timeout(gpointer user_data) {
    RequestWait *rw = (RequestWait *)user_data;
    rw->timed_out = true;
    g_main_loop_quit(rw->loop);
    return G_SOURCE_REMOVE;
}

static GVariant *portal_call_and_wait(GDBusConnection *bus,
                                      const char *method_name,
                                      GVariant *params,
                                      const char *handle_token,
                                      guint timeout_sec,
                                      GError **error) {
    const char *unique = g_dbus_connection_get_unique_name(bus);
    char *sender_tok = sender_token_from_unique_name(unique);
    char *expected_req_path = g_strdup_printf(
        "/org/freedesktop/portal/desktop/request/%s/%s",
        sender_tok,
        handle_token);

    RequestWait rw = {0};
    rw.loop = g_main_loop_new(NULL, FALSE);

    guint sub_id = g_dbus_connection_signal_subscribe(
        bus,
        PORTAL_DEST,
        PORTAL_REQ_IFACE,
        "Response",
        expected_req_path,
        NULL,
        G_DBUS_SIGNAL_FLAGS_NONE,
        on_portal_response,
        &rw,
        NULL);

    GVariant *call_ret = g_dbus_connection_call_sync(
        bus,
        PORTAL_DEST,
        PORTAL_PATH,
        PORTAL_SC_IFACE,
        method_name,
        params,
        G_VARIANT_TYPE("(o)"),
        G_DBUS_CALL_FLAGS_NONE,
        30000,
        NULL,
        error);

    if (!call_ret) {
        g_dbus_connection_signal_unsubscribe(bus, sub_id);
        g_main_loop_unref(rw.loop);
        g_free(expected_req_path);
        g_free(sender_tok);
        return NULL;
    }

    const char *returned_path = NULL;
    g_variant_get(call_ret, "(&o)", &returned_path);
    if (g_strcmp0(returned_path, expected_req_path) != 0) {
        /* Fallback re-subscribe if portal returned a different handle path. */
        g_dbus_connection_signal_unsubscribe(bus, sub_id);
        sub_id = g_dbus_connection_signal_subscribe(
            bus,
            PORTAL_DEST,
            PORTAL_REQ_IFACE,
            "Response",
            returned_path,
            NULL,
            G_DBUS_SIGNAL_FLAGS_NONE,
            on_portal_response,
            &rw,
            NULL);
    }
    g_variant_unref(call_ret);

    guint timeout_id = g_timeout_add_seconds(timeout_sec, on_wait_timeout, &rw);
    g_main_loop_run(rw.loop);

    if (!rw.timed_out) {
        g_source_remove(timeout_id);
    }
    g_dbus_connection_signal_unsubscribe(bus, sub_id);
    g_main_loop_unref(rw.loop);
    g_free(expected_req_path);
    g_free(sender_tok);

    if (rw.timed_out) {
        g_set_error(error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT,
                    "Timed out waiting for portal %s response", method_name);
        return NULL;
    }
    if (!rw.got_response || rw.code != 0) {
        if (rw.results) {
            g_variant_unref(rw.results);
        }
        g_set_error(error, G_IO_ERROR, G_IO_ERROR_CANCELLED,
                    "Portal %s cancelled or failed (code=%u)", method_name, rw.code);
        return NULL;
    }
    return rw.results;
}

static void send_clean_eos(RecordState *rs) {
    if (!rs->eos_sent && rs->pipeline) {
        rs->eos_sent = true;
        gst_element_send_event(rs->pipeline, gst_event_new_eos());
    }
}

static gboolean on_record_timer(gpointer user_data) {
    RecordState *rs = (RecordState *)user_data;
    rs->timer_id = 0;
    send_clean_eos(rs);
    return G_SOURCE_REMOVE;
}

static gboolean on_eos_force_quit(gpointer user_data) {
    RecordState *rs = (RecordState *)user_data;
    fprintf(stderr, "Warning: EOS finalize timed out; quitting main loop.\n");
    g_main_loop_quit(rs->loop);
    return G_SOURCE_REMOVE;
}

static gboolean on_unix_signal(gpointer user_data) {
    RecordState *rs = (RecordState *)user_data;
    rs->sigint_id = 0;
    rs->sigterm_id = 0;
    send_clean_eos(rs);
    g_timeout_add_seconds(5, on_eos_force_quit, rs);
    return G_SOURCE_REMOVE;
}

static gboolean on_bus_message(GstBus *bus G_GNUC_UNUSED,
                               GstMessage *msg,
                               gpointer user_data) {
    RecordState *rs = (RecordState *)user_data;
    switch (GST_MESSAGE_TYPE(msg)) {
        case GST_MESSAGE_EOS:
            g_main_loop_quit(rs->loop);
            break;
        case GST_MESSAGE_ERROR: {
            GError *err = NULL;
            gchar *dbg = NULL;
            gst_message_parse_error(msg, &err, &dbg);
            fprintf(stderr, "GStreamer error: %s (%s)\n",
                    err ? err->message : "unknown",
                    dbg ? dbg : "no debug");
            if (err) g_error_free(err);
            g_free(dbg);
            rs->failed = true;
            g_main_loop_quit(rs->loop);
            break;
        }
        default:
            break;
    }
    return TRUE;
}

int main(int argc, char **argv) {
    if (argc < 3 || argc > 4) {
        fprintf(stderr, "Usage: %s <output.mp4> <duration_sec> [--cursor=hidden|embedded]\n",
                argv[0]);
        return 2;
    }

    const char *output_path = argv[1];
    char *endptr = NULL;
    long duration_sec = strtol(argv[2], &endptr, 10);
    if (!endptr || *endptr != '\0' || duration_sec <= 0 || duration_sec > 300) {
        fprintf(stderr, "Invalid duration_sec: %s (expected 1..300)\n", argv[2]);
        return 2;
    }

    guint32 cursor_mode = 1; /* 1 = hidden, 2 = embedded */
    if (argc == 4) {
        if (strcmp(argv[3], "--cursor=hidden") == 0) {
            cursor_mode = 1;
        } else if (strcmp(argv[3], "--cursor=embedded") == 0) {
            cursor_mode = 2;
        } else {
            fprintf(stderr, "Invalid flag: %s\n", argv[3]);
            return 2;
        }
    }

    gst_init(&argc, &argv);

    GError *error = NULL;
    GDBusConnection *bus = g_bus_get_sync(G_BUS_TYPE_SESSION, NULL, &error);
    if (!bus) {
        fprintf(stderr, "Failed to connect to session D-Bus: %s\n", error->message);
        g_error_free(error);
        return 1;
    }

    pid_t pid = getpid();
    char *tok_create = g_strdup_printf("pl_create_%ld", (long)pid);
    char *tok_session = g_strdup_printf("pl_sess_%ld", (long)pid);
    char *tok_select = g_strdup_printf("pl_select_%ld", (long)pid);
    char *tok_start = g_strdup_printf("pl_start_%ld", (long)pid);
    char *session_handle = NULL;
    int pw_fd = -1;
    int exit_code = 1;

    /* 1. CreateSession */
    {
        GVariantBuilder opts;
        g_variant_builder_init(&opts, G_VARIANT_TYPE_VARDICT);
        g_variant_builder_add(&opts, "{sv}", "handle_token", g_variant_new_string(tok_create));
        g_variant_builder_add(&opts, "{sv}", "session_handle_token", g_variant_new_string(tok_session));
        GVariant *res = portal_call_and_wait(
            bus, "CreateSession", g_variant_new("(a{sv})", &opts), tok_create, 30, &error);
        if (!res) {
            fprintf(stderr, "CreateSession failed: %s\n", error->message);
            goto cleanup;
        }
        if (!g_variant_lookup(res, "session_handle", "s", &session_handle)) {
            g_variant_unref(res);
            fprintf(stderr, "CreateSession response missing session_handle\n");
            goto cleanup;
        }
        g_variant_unref(res);
    }

    /* 2. SelectSources (types=2 -> window-only) */
    {
        GVariantBuilder opts;
        g_variant_builder_init(&opts, G_VARIANT_TYPE_VARDICT);
        g_variant_builder_add(&opts, "{sv}", "handle_token", g_variant_new_string(tok_select));
        g_variant_builder_add(&opts, "{sv}", "types", g_variant_new_uint32(2));
        g_variant_builder_add(&opts, "{sv}", "multiple", g_variant_new_boolean(FALSE));
        g_variant_builder_add(&opts, "{sv}", "cursor_mode", g_variant_new_uint32(cursor_mode));
        GVariant *res = portal_call_and_wait(
            bus, "SelectSources", g_variant_new("(oa{sv})", session_handle, &opts), tok_select, 30, &error);
        if (!res) {
            fprintf(stderr, "SelectSources failed: %s\n", error->message);
            goto cleanup;
        }
        g_variant_unref(res);
    }

    /* 3. Start (shows GNOME window-picker dialog) */
    guint32 node_id = 0;
    {
        fprintf(stderr, "Waiting for user to select PhoneLink window in GNOME Share dialog...\n");
        fflush(stderr);
        GVariantBuilder opts;
        g_variant_builder_init(&opts, G_VARIANT_TYPE_VARDICT);
        g_variant_builder_add(&opts, "{sv}", "handle_token", g_variant_new_string(tok_start));
        GVariant *res = portal_call_and_wait(
            bus, "Start", g_variant_new("(osa{sv})", session_handle, "", &opts), tok_start, 120, &error);
        if (!res) {
            fprintf(stderr, "Start failed: %s\n", error->message);
            goto cleanup;
        }
        GVariantIter *streams = NULL;
        if (!g_variant_lookup(res, "streams", "a(ua{sv})", &streams)) {
            g_variant_unref(res);
            fprintf(stderr, "Start response missing streams\n");
            goto cleanup;
        }
        GVariant *props = NULL;
        bool got_stream = g_variant_iter_next(streams, "(u@a{sv})", &node_id, &props);
        if (props) g_variant_unref(props);
        g_variant_iter_free(streams);
        g_variant_unref(res);
        if (!got_stream || node_id == 0) {
            fprintf(stderr, "Start returned no PipeWire node_id\n");
            goto cleanup;
        }
    }

    /* 4. OpenPipeWireRemote */
    {
        GVariantBuilder opts;
        g_variant_builder_init(&opts, G_VARIANT_TYPE_VARDICT);
        GUnixFDList *fd_list = NULL;
        GVariant *ret = g_dbus_connection_call_with_unix_fd_list_sync(
            bus,
            PORTAL_DEST,
            PORTAL_PATH,
            PORTAL_SC_IFACE,
            "OpenPipeWireRemote",
            g_variant_new("(oa{sv})", session_handle, &opts),
            G_VARIANT_TYPE("(h)"),
            G_DBUS_CALL_FLAGS_NONE,
            30000,
            NULL,
            &fd_list,
            NULL,
            &error);
        if (!ret || !fd_list) {
            if (ret) g_variant_unref(ret);
            if (fd_list) g_object_unref(fd_list);
            fprintf(stderr, "OpenPipeWireRemote failed: %s\n", error ? error->message : "no fd_list");
            goto cleanup;
        }
        gint32 fd_idx = -1;
        g_variant_get(ret, "(h)", &fd_idx);
        g_variant_unref(ret);
        pw_fd = g_unix_fd_list_get(fd_list, fd_idx, &error);
        g_object_unref(fd_list);
        if (pw_fd < 0) {
            fprintf(stderr, "Failed to extract PipeWire FD: %s\n", error ? error->message : "invalid fd");
            goto cleanup;
        }
    }

    /* 5. Record with GStreamer */
    {
        char *desc = g_strdup_printf(
            "pipewiresrc fd=%d path=%u do-timestamp=true ! "
            "videorate ! video/x-raw,framerate=60/1 ! "
            "videoconvert ! video/x-raw,format=I420 ! "
            "x264enc tune=zerolatency speed-preset=veryfast bitrate=12000 key-int-max=60 ! "
            "mp4mux ! filesink name=sink",
            pw_fd,
            node_id);

        GstElement *pipeline = gst_parse_launch(desc, &error);
        g_free(desc);
        if (!pipeline) {
            fprintf(stderr, "Failed to create GStreamer pipeline: %s\n", error->message);
            goto cleanup;
        }

        GstElement *sink = gst_bin_get_by_name(GST_BIN(pipeline), "sink");
        if (!sink) {
            fprintf(stderr, "Pipeline missing filesink 'sink'\n");
            gst_object_unref(pipeline);
            goto cleanup;
        }
        g_object_set(sink, "location", output_path, NULL);
        gst_object_unref(sink);

        RecordState rs = {
            .loop = g_main_loop_new(NULL, FALSE),
            .pipeline = pipeline,
            .timer_id = 0,
            .sigint_id = 0,
            .sigterm_id = 0,
            .eos_sent = false,
            .failed = false,
        };

        GstBus *gst_bus = gst_pipeline_get_bus(GST_PIPELINE(pipeline));
        guint bus_watch = gst_bus_add_watch(gst_bus, on_bus_message, &rs);
        gst_object_unref(gst_bus);

        GstStateChangeReturn scr = gst_element_set_state(pipeline, GST_STATE_PLAYING);
        if (scr == GST_STATE_CHANGE_FAILURE) {
            fprintf(stderr, "Failed to start GStreamer pipeline\n");
            g_source_remove(bus_watch);
            gst_object_unref(pipeline);
            g_main_loop_unref(rs.loop);
            goto cleanup;
        }

        printf("RECORDING_STARTED node=%u duration=%ld\n", node_id, duration_sec);
        fflush(stdout);

        rs.timer_id = g_timeout_add_seconds((guint)duration_sec, on_record_timer, &rs);
        rs.sigint_id = g_unix_signal_add(SIGINT, on_unix_signal, &rs);
        rs.sigterm_id = g_unix_signal_add(SIGTERM, on_unix_signal, &rs);

        g_main_loop_run(rs.loop);

        if (rs.timer_id) g_source_remove(rs.timer_id);
        if (rs.sigint_id) g_source_remove(rs.sigint_id);
        if (rs.sigterm_id) g_source_remove(rs.sigterm_id);
        g_source_remove(bus_watch);
        gst_element_set_state(pipeline, GST_STATE_NULL);
        gst_object_unref(pipeline);
        g_main_loop_unref(rs.loop);

        if (!rs.failed) {
            printf("RECORDING_DONE output=%s\n", output_path);
            fflush(stdout);
            exit_code = 0;
        }
    }

cleanup:
    if (error) g_error_free(error);
    if (pw_fd >= 0) close(pw_fd);
    if (session_handle) {
        GError *close_err = NULL;
        GVariant *res = g_dbus_connection_call_sync(
            bus, PORTAL_DEST, session_handle, PORTAL_SES_IFACE,
            "Close", NULL, NULL, G_DBUS_CALL_FLAGS_NONE, 5000, NULL, &close_err);
        if (res) g_variant_unref(res);
        if (close_err) g_error_free(close_err);
        g_free(session_handle);
    }
    g_free(tok_create);
    g_free(tok_session);
    g_free(tok_select);
    g_free(tok_start);
    g_object_unref(bus);
    return exit_code;
}

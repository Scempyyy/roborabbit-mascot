#!/usr/bin/env python3
"""RoboRabbitOS Animated Neon Mascot Renderer (GTK3 + Cairo + librsvg)."""

import argparse
import fcntl
import logging
import os
import pathlib
import signal
import subprocess
import sys
import time

os.environ["GDK_BACKEND"] = "wayland"

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Rsvg", "2.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, GtkLayerShell, Rsvg

SCRIPT_DIR = str(pathlib.Path(__file__).resolve().parent)
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from config import MascotConfig
from state_controller import StateController
from svg_builder import build_svg

LOG_FILE = pathlib.Path.home() / ".local/state/roborabbit/mascot.log"
RUNTIME_DIR = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/roborabbit-{os.getuid()}"
LOCK_FILE = os.path.join(RUNTIME_DIR, "roborabbit-mascot.lock")
PID_FILE = os.path.join(RUNTIME_DIR, "roborabbit-mascot.pid")


def setup_logger():
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=str(LOG_FILE),
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )


def _get_screen_size():
    try:
        disp = Gdk.Display.get_default()
        mon = disp.get_primary_monitor() or disp.get_monitor(0)
        if mon is not None:
            geo = mon.get_geometry()
            return max(1, geo.width), max(1, geo.height)
    except Exception:
        pass
    return 1920, 1080


def _get_current_ws_dbus() -> str:
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        res = bus.call_sync(
            "org.kde.KWin",
            "/VirtualDesktopManager",
            "org.freedesktop.DBus.Properties",
            "Get",
            GLib.Variant("(ss)", ("org.kde.KWin.VirtualDesktopManager", "current")),
            GLib.VariantType("(v)"),
            Gio.DBusCallFlags.NONE,
            500,
            None,
        )
        return str(res.unpack()[0] or "").strip()
    except Exception:
        return ""


def _is_mascot_pid(pid: int) -> bool:
    try:
        raw = pathlib.Path(f"/proc/{pid}/cmdline").read_bytes()
        cmd = raw.replace(b"\x00", b" ").decode("utf-8", errors="ignore")
        return "renderer.py" in cmd or "roborabbit-tty-mascot" in cmd
    except OSError:
        return False


class AnimatedMascotWindow(Gtk.Window):
    def __init__(self, x: int, y: int, w: int, h: int, duration: float, watch_ws: str = "", tty_pid: int = 0):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.cfg = MascotConfig()
        sw, sh = _get_screen_size()
        self.ctrl = StateController(self.cfg, screen_w=sw, screen_h=sh)
        self.box_w = w
        self.box_h = h
        self._watch_ws = watch_ws
        self._tty_pid = tty_pid
        self._last_tick = time.monotonic()
        self._last_params = None
        self._prev_state = None
        self._tick_count = 0
        self._cur_fps = self.cfg["frame_rate"]
        self._tick_id = 0

        self.set_title("roborabbit-tty-mascot")
        self.set_decorated(False)
        self.set_default_size(w, h)
        self.set_app_paintable(True)
        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None:
            self.set_visual(visual)

        GtkLayerShell.init_for_window(self)
        GtkLayerShell.set_layer(self, GtkLayerShell.Layer.OVERLAY)
        GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.NONE)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.LEFT, True)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.TOP, True)
        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.LEFT, x)
        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.TOP, y)

        css = Gtk.CssProvider()
        css.load_from_data(b"window { background-color: rgba(0, 0, 0, 0); }")
        Gtk.StyleContext.add_provider_for_screen(
            screen, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        self.img = Gtk.Image()
        self.img.set_size_request(w, h)
        self.img.set_halign(Gtk.Align.CENTER)
        self.img.set_valign(Gtk.Align.CENTER)
        self.add(self.img)

        self._update_frame()
        self._schedule_tick()
        if not self._watch_ws:
            self._watch_ws = _get_current_ws_dbus()
        if self._watch_ws:
            try:
                self._dbus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
                self._dbus.signal_subscribe(
                    "org.kde.KWin",
                    "org.kde.KWin.VirtualDesktopManager",
                    "currentChanged",
                    "/VirtualDesktopManager",
                    None,
                    Gio.DBusSignalFlags.NONE,
                    self._on_ws_changed,
                )
            except Exception:
                self._dbus = None
        if self._watch_ws or self._tty_pid > 0:
            GLib.timeout_add(150, self._check_ws_and_tty)
        if duration > 0:
            GLib.timeout_add(int(duration * 1000), self._quit)

    def _on_ws_changed(self, _conn, _sender, _path, _iface, _signal, params):
        cur = str(params.unpack()[0] or "").strip()
        if cur and self._watch_ws and cur != self._watch_ws:
            logging.info("Instant workspace shift (%s -> %s); closing mascot.", self._watch_ws, cur)
            self.hide()
            self._quit()

    def _schedule_tick(self):
        if self._tick_id:
            GLib.source_remove(self._tick_id)
        interval_ms = max(16, int(1000 / max(1, self._cur_fps)))
        self._tick_id = GLib.timeout_add(interval_ms, self._on_tick)

    def _check_ws_and_tty(self):
        if self._tty_pid > 0:
            try:
                os.kill(self._tty_pid, 0)
            except OSError:
                return self._quit()
        if self._watch_ws:
            cur = _get_current_ws_dbus()
            if cur and cur != self._watch_ws:
                logging.info("Workspace shifted (%s -> %s); closing mascot.", self._watch_ws, cur)
                self.hide()
                return self._quit()
        return True

    def _quit(self, *_args):
        self.ctrl.stop()
        if Gtk.main_level() > 0:
            Gtk.main_quit()
        return False

    def _get_pointer(self):
        try:
            disp = Gdk.Display.get_default()
            seat = disp.get_default_seat()
            ptr = seat.get_pointer()
            _, px, py = ptr.get_position()
            if px == 0 and py == 0:
                return None, None
            return float(px), float(py)
        except Exception:
            return None, None

    def _update_frame(self):
        cur = self.ctrl.params
        if self._last_params is not None:
            max_diff = max(abs(cur[k] - self._last_params[k]) for k in cur)
            if max_diff < 0.015:
                return
        self._last_params = dict(cur)
        svg_bytes = build_svg(cur, self.cfg)
        dim = min(self.box_w, self.box_h)
        sz = max(32, int(dim * 0.96))
        svg_bytes = svg_bytes.replace(b'width="280" height="280"', f'width="{sz}" height="{sz}"'.encode("ascii"), 1)
        handle = Rsvg.Handle.new_from_data(svg_bytes)
        pb = handle.get_pixbuf()
        if pb is not None:
            if pb.get_width() != sz or pb.get_height() != sz:
                pb = pb.scale_simple(sz, sz, GdkPixbuf.InterpType.BILINEAR)
            self.img.set_from_pixbuf(pb)

    def _on_tick(self):
        now = time.monotonic()
        dt = min(0.1, now - self._last_tick)
        self._last_tick = now

        self._tick_count += 1
        if (self._tick_count % 15) == 0:
            if self.cfg.reload() and self.cfg["frame_rate"] != self._cur_fps:
                self._cur_fps = self.cfg["frame_rate"]
                self._schedule_tick()
                return False

        px, py = self._get_pointer()
        self.ctrl.step(dt, px, py)

        if self.ctrl.active_state != self._prev_state:
            logging.info("State transition: %s -> %s", self._prev_state, self.ctrl.active_state)
            self._prev_state = self.ctrl.active_state

        self._update_frame()
        return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--svg", default="")
    ap.add_argument("--x", type=int, default=1100)
    ap.add_argument("--y", type=int, default=110)
    ap.add_argument("--w", type=int, default=600)
    ap.add_argument("--h", type=int, default=260)
    ap.add_argument("--duration", type=float, default=0.0)
    ap.add_argument("--watch-ws", default="", help="Exit immediately when active KWin desktop leaves this UUID")
    ap.add_argument("--tty-pid", type=int, default=0, help="Exit when this TTY PID exits")
    args = ap.parse_args()

    os.makedirs(RUNTIME_DIR, exist_ok=True)
    setup_logger()
    try:
        if os.path.exists(PID_FILE):
            old_pid = int(pathlib.Path(PID_FILE).read_text().strip() or 0)
            if old_pid > 0 and old_pid != os.getpid() and _is_mascot_pid(old_pid):
                os.kill(old_pid, signal.SIGTERM)
                time.sleep(0.08)
    except Exception:
        pass

    lock_fd = open(LOCK_FILE, "w")
    acquired = False
    for _ in range(10):
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            acquired = True
            break
        except BlockingIOError:
            time.sleep(0.05)
    if not acquired:
        logging.info("Another mascot instance is already running; exiting.")
        lock_fd.close()
        return

    pathlib.Path(PID_FILE).write_text(str(os.getpid()))

    logging.info("Starting animated mascot at (%d,%d %dx%d) ws=%s", args.x, args.y, args.w, args.h, args.watch_ws)
    win = AnimatedMascotWindow(args.x, args.y, args.w, args.h, args.duration, watch_ws=args.watch_ws, tty_pid=args.tty_pid)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, win._quit)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, win._quit)
    win.show_all()
    try:
        Gtk.main()
    finally:
        win.ctrl.stop()
        try:
            os.unlink(PID_FILE)
        except OSError:
            pass
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
        lock_fd.close()


if __name__ == "__main__":
    main()

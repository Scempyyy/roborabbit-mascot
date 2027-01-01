"""Event-driven state controller and smooth parameter interpolator."""

import json
import math
import os
import pathlib
import selectors
import tempfile
import threading
import time

try:
    import evdev
    from evdev import ecodes
except ImportError:
    evdev = None
    ecodes = None

STATE_DIR = pathlib.Path.home() / ".local/state/roborabbit"
CTL_FILE = STATE_DIR / "mascot_state.json"
LIVE_FILE = STATE_DIR / "mascot_live.json"

STATES = ("idle", "typing", "happy", "cursor")


def _damp(cur: float, target: float, speed: float, dt: float) -> float:
    alpha = 1.0 - math.exp(-max(0.01, speed) * max(0.001, dt))
    return cur + (target - cur) * alpha


class StateController:
    def __init__(self, cfg, screen_w: int = 1920, screen_h: int = 1080):
        self.cfg = cfg
        self.screen_w = max(1, screen_w)
        self.screen_h = max(1, screen_h)

        self.mode = "auto"          # "auto" or forced state name
        self.active_state = "idle"
        self.concerned_until = 0.0
        self.happy_until = 0.0
        self.happy_t0 = 0.0

        self.last_key_ts = 0.0
        self.key_pulse = 0.0
        self.last_cursor_ts = 0.0
        self.last_click_ts = 0.0
        self.cursor_x = screen_w / 2.0
        self.cursor_y = screen_h / 2.0
        self.cursor_speed = 0.0

        try:
            self._ctl_mtime_ns = CTL_FILE.stat().st_mtime_ns
        except OSError:
            self._ctl_mtime_ns = 0
        self._next_blink = time.monotonic() + 2.5
        self._blink_t0 = 0.0
        self._ear_twitch_t0 = 0.0
        self._next_twitch = time.monotonic() + 5.0
        self._last_live_write = 0.0
        self._abs_x = None
        self._abs_y = None
        self._lock = threading.Lock()

        # Current continuous visual state vector
        self.params = {
            "breath_y": 0.0,
            "head_rot": 0.0,
            "ear_l": 0.0,
            "ear_r": 0.0,
            "blink": 0.0,
            "eye_x": 0.0,
            "eye_y": 0.0,
            "eye_happy": 0.0,
            "eye_wide": 0.0,
            "mouth_happy": 0.0,
            "sparkle_a": 0.0,
            "heart_y": 0.0,
            "heart_a": 0.0,
            "whisker_t": 0.0,
        }

        self._stop = False
        if evdev is not None:
            threading.Thread(target=self._watch_inputs, daemon=True).start()

    def stop(self):
        self._stop = True

    def _watch_inputs(self):
        """Privacy-safe keypress & pointer/touchpad activity tracking (no keycodes stored)."""
        while not self._stop:
            sel = selectors.DefaultSelector()
            devs = []
            touch_max = {}
            for path in evdev.list_devices():
                try:
                    d = evdev.InputDevice(path)
                    caps = d.capabilities()
                    keys = caps.get(ecodes.EV_KEY, [])
                    rels = caps.get(ecodes.EV_REL, [])
                    abss = caps.get(ecodes.EV_ABS, [])
                    is_kbd = ecodes.KEY_A in keys and ecodes.KEY_SPACE in keys
                    is_rel_ptr = ecodes.REL_X in rels and ecodes.REL_Y in rels
                    abs_codes = [c[0] if isinstance(c, tuple) else c for c in abss]
                    is_abs_ptr = (ecodes.BTN_TOUCH in keys or ecodes.BTN_LEFT in keys) and (
                        ecodes.ABS_MT_POSITION_X in abs_codes or ecodes.ABS_X in abs_codes
                    )
                    if is_kbd or is_rel_ptr or is_abs_ptr:
                        sel.register(d, selectors.EVENT_READ)
                        devs.append(d)
                        if is_abs_ptr:
                            try:
                                ax = ecodes.ABS_MT_POSITION_X if ecodes.ABS_MT_POSITION_X in abs_codes else ecodes.ABS_X
                                ay = ecodes.ABS_MT_POSITION_Y if ecodes.ABS_MT_POSITION_Y in abs_codes else ecodes.ABS_Y
                                ix = d.absinfo(ax)
                                iy = d.absinfo(ay)
                                touch_max[d.fd] = (max(1, ix.max - ix.min), max(1, iy.max - iy.min), ix.min, iy.min)
                            except OSError:
                                pass
                except OSError:
                    continue
            if not devs:
                time.sleep(3)
                continue
            try:
                while not self._stop:
                    for key, _ in sel.select(timeout=0.5):
                        dev = key.fileobj
                        sens = max(0.2, self.cfg["cursor_sensitivity"])
                        for ev in dev.read():
                            if ev.type == ecodes.EV_KEY and ev.value == 1:
                                if ev.code in (ecodes.BTN_LEFT, ecodes.BTN_RIGHT, ecodes.BTN_MIDDLE, ecodes.BTN_TOUCH):
                                    self.last_click_ts = time.monotonic()
                                    self.last_cursor_ts = self.last_click_ts
                                    self.cursor_speed = min(1.0, self.cursor_speed + 0.55)
                                else:
                                    self.last_key_ts = time.monotonic()
                                    self.key_pulse = 1.0
                            elif ev.type == ecodes.EV_REL and ev.code in (ecodes.REL_X, ecodes.REL_Y):
                                now = time.monotonic()
                                with self._lock:
                                    if ev.code == ecodes.REL_X:
                                        self.cursor_x = max(0.0, min(self.screen_w, self.cursor_x + ev.value * sens))
                                    else:
                                        self.cursor_y = max(0.0, min(self.screen_h, self.cursor_y + ev.value * sens))
                                    self.last_cursor_ts = now
                                    self.cursor_speed = min(1.0, max(self.cursor_speed, abs(ev.value) / 60.0))
                            elif ev.type == ecodes.EV_ABS and dev.fd in touch_max:
                                mx, my, mnx, mny = touch_max[dev.fd]
                                if ev.code in (ecodes.ABS_MT_POSITION_X, ecodes.ABS_X):
                                    nx = ((ev.value - mnx) / mx) * self.screen_w
                                    with self._lock:
                                        if self._abs_x is not None:
                                            dx = (nx - self._abs_x) * 1.4 * sens
                                            if abs(dx) > 1.5:
                                                self.cursor_x = max(0.0, min(self.screen_w, self.cursor_x + dx))
                                                self.last_cursor_ts = time.monotonic()
                                                self.cursor_speed = min(1.0, max(self.cursor_speed, abs(dx) / 80.0))
                                        self._abs_x = nx
                                elif ev.code in (ecodes.ABS_MT_POSITION_Y, ecodes.ABS_Y):
                                    ny = ((ev.value - mny) / my) * self.screen_h
                                    with self._lock:
                                        if self._abs_y is not None:
                                            dy = (ny - self._abs_y) * 1.4 * sens
                                            if abs(dy) > 1.5:
                                                self.cursor_y = max(0.0, min(self.screen_h, self.cursor_y + dy))
                                                self.last_cursor_ts = time.monotonic()
                                                self.cursor_speed = min(1.0, max(self.cursor_speed, abs(dy) / 80.0))
                                        self._abs_y = ny
                            elif ev.type == ecodes.EV_KEY and ev.code == ecodes.BTN_TOUCH and ev.value == 0:
                                with self._lock:
                                    self._abs_x = None
                                    self._abs_y = None
            except OSError:
                pass
            finally:
                sel.close()
                for d in devs:
                    try:
                        d.close()
                    except OSError:
                        pass
                time.sleep(1)

    def feed_pointer(self, px: float, py: float, now: float):
        dx = px - self.cursor_x
        dy = py - self.cursor_y
        dist = math.hypot(dx, dy)
        sens = max(0.2, self.cfg["cursor_sensitivity"])
        # Deadzone of 6px * (1/sens) prevents jitter from triggering cursor state
        if dist > (6.0 / sens):
            self.cursor_x = px
            self.cursor_y = py
            self.last_cursor_ts = now
            self.cursor_speed = min(1.0, dist / 140.0)
        else:
            self.cursor_speed *= 0.85

    def _poll_ctl_file(self, now: float):
        try:
            st = CTL_FILE.stat()
            if st.st_mtime_ns <= self._ctl_mtime_ns:
                return
            self._ctl_mtime_ns = st.st_mtime_ns
            data = json.loads(CTL_FILE.read_text())
            cmd = str(data.get("command", "")).lower().strip()
            if cmd == "auto":
                self.mode = "auto"
            elif cmd in STATES:
                self.mode = cmd
                if cmd == "happy":
                    self.happy_t0 = now
            elif cmd == "event_happy":
                self.mode = "auto"
                self.happy_t0 = now
                self.happy_until = now + self.cfg["happy_duration_sec"]
            elif cmd == "event_error":
                self.mode = "auto"
                self.concerned_until = now + 1.8
        except Exception:
            pass

    def _resolve_state(self, now: float) -> str:
        if self.mode in STATES:
            return self.mode
        if now < self.happy_until:
            return "happy"
        typing_win = self.cfg["idle_timeout_sec"] / max(0.3, self.cfg["typing_sensitivity"])
        if (now - self.last_key_ts) <= typing_win:
            return "typing"
        if (now - self.last_cursor_ts) <= 1.6:
            return "cursor"
        return "idle"

    def step(self, dt: float, px: float = None, py: float = None):
        now = time.monotonic()
        self._poll_ctl_file(now)
        if px is not None and py is not None:
            self.feed_pointer(px, py, now)
        self.cursor_speed *= 0.88

        self.active_state = self._resolve_state(now)
        spd = max(0.2, self.cfg["animation_speed"])
        anim_s = max(0.2, self.cfg["animation_scale"])
        ear_i = max(0.0, self.cfg["ear_movement_intensity"])
        t_dur = max(0.08, self.cfg["transition_duration"])
        base_rate = 3.2 / t_dur

        # Periodic blink
        if now >= self._next_blink:
            self._blink_t0 = now
            self._next_blink = now + max(1.2, self.cfg["blink_frequency_sec"])
        blink_dt = now - self._blink_t0
        blink_target = math.sin((blink_dt / 0.18) * math.pi) if 0.0 <= blink_dt <= 0.18 else 0.0

        # Occasional subtle ear twitch in idle
        if now >= self._next_twitch:
            self._ear_twitch_t0 = now
            self._next_twitch = now + 4.5 + (now % 3.5)
        tw_dt = now - self._ear_twitch_t0
        twitch = math.sin((tw_dt / 0.28) * math.pi) * 2.5 * ear_i if 0.0 <= tw_dt <= 0.28 else 0.0

        # Target values per state
        breath_y = math.sin(now * 1.6 * spd) * 1.6 * anim_s
        head_rot = 0.0
        ear_l = twitch
        ear_r = -twitch * 0.4
        eye_x = 0.0
        eye_y = 0.0
        eye_happy = 0.0
        eye_wide = 0.0
        mouth_happy = 0.0
        sparkle_a = 0.0
        heart_y = 0.0
        heart_a = 0.0

        if self.active_state == "idle":
            # Subtle idle personality: gentle ambient gaze + occasional whisker twitch
            eye_x = math.sin(now * 0.45 * spd) * 1.4 * anim_s
            eye_y = math.cos(now * 0.35 * spd) * 0.6 * anim_s
            if now < self.concerned_until:
                ear_l = -4.5 * ear_i
                ear_r = 4.5 * ear_i
                head_rot = -3.0 * anim_s
                mouth_happy = -0.8
                eye_y = 1.2

        elif self.active_state == "typing":
            # Look downward toward terminal input & subtly follow typing activity
            self.key_pulse *= 0.90
            eye_y = 4.5 * anim_s
            eye_x = math.sin(now * 3.8 * spd) * (2.2 + 2.5 * self.key_pulse) * anim_s
            head_rot = 1.8 * anim_s
            ear_l = (-2.2 - 2.0 * self.key_pulse) * ear_i
            ear_r = (2.2 + 2.0 * self.key_pulse) * ear_i
            mouth_happy = 0.15

        elif self.active_state == "happy":
            ht = max(0.0, now - self.happy_t0)
            bounce = math.sin(ht * 7.5 * spd) * 4.5 * ear_i * anim_s
            ear_l = -bounce - 3.0 * ear_i
            ear_r = bounce + 3.0 * ear_i
            eye_happy = 1.0
            mouth_happy = 0.95
            breath_y = -abs(math.sin(ht * 5.0 * spd)) * 2.5 * anim_s
            sparkle_a = 0.45 + 0.55 * abs(math.sin(ht * 6.0 * spd))
            heart_y = -((ht * 14.0) % 24.0)
            heart_a = max(0.0, 1.0 - (abs(heart_y) / 24.0))

        elif self.active_state == "cursor":
            nx = max(-1.0, min(1.0, (self.cursor_x / self.screen_w) * 2.0 - 1.0))
            ny = max(-1.0, min(1.0, (self.cursor_y / self.screen_h) * 2.0 - 1.0))
            sens = max(0.2, self.cfg["cursor_sensitivity"])
            eye_x = max(-6.5, min(6.5, nx * 6.0 * sens * anim_s))
            eye_y = max(-4.5, min(4.5, ny * 4.2 * sens * anim_s))
            head_rot = max(-5.0, min(5.0, nx * 4.0 * sens * anim_s))
            click_perk = max(0.0, 1.0 - (now - self.last_click_ts) / 0.35)
            ear_l = (-self.cursor_speed * 5.5 + nx * 2.0 - click_perk * 5.0) * ear_i
            ear_r = (self.cursor_speed * 5.5 + nx * 2.0 + click_perk * 5.0) * ear_i
            eye_wide = min(1.0, self.cursor_speed * 1.1 + click_perk * 0.7)

        eye_spd = max(1.0, self.cfg["eye_movement_speed"])
        self.params["breath_y"] = _damp(self.params["breath_y"], breath_y, base_rate, dt)
        self.params["head_rot"] = _damp(self.params["head_rot"], head_rot, base_rate, dt)
        self.params["ear_l"] = _damp(self.params["ear_l"], ear_l, base_rate * 1.4, dt)
        self.params["ear_r"] = _damp(self.params["ear_r"], ear_r, base_rate * 1.4, dt)
        self.params["blink"] = _damp(self.params["blink"], blink_target, 28.0, dt)
        self.params["eye_x"] = _damp(self.params["eye_x"], eye_x, eye_spd, dt)
        self.params["eye_y"] = _damp(self.params["eye_y"], eye_y, eye_spd, dt)
        self.params["eye_happy"] = _damp(self.params["eye_happy"], eye_happy, base_rate * 1.6, dt)
        self.params["eye_wide"] = _damp(self.params["eye_wide"], eye_wide, base_rate * 1.6, dt)
        self.params["mouth_happy"] = _damp(self.params["mouth_happy"], mouth_happy, base_rate * 1.4, dt)
        self.params["sparkle_a"] = _damp(self.params["sparkle_a"], sparkle_a, base_rate * 1.5, dt)
        whisker_t = math.sin(now * 6.5 * spd) * (1.2 if self.active_state in ("happy", "typing") else 0.4) * anim_s
        self.params["heart_y"] = heart_y
        self.params["heart_a"] = _damp(self.params["heart_a"], heart_a, base_rate * 1.5, dt)
        self.params["whisker_t"] = _damp(self.params["whisker_t"], whisker_t, base_rate * 2.0, dt)

        if (now - self._last_live_write) >= 0.4:
            self._last_live_write = now
            try:
                STATE_DIR.mkdir(parents=True, exist_ok=True)
                payload = json.dumps({
                    "state": self.active_state,
                    "mode": self.mode,
                    "ts": round(now, 2),
                })
                fd, tmp = tempfile.mkstemp(dir=str(STATE_DIR), prefix=".mascot_live.", suffix=".tmp")
                with os.fdopen(fd, "w") as f:
                    f.write(payload)
                os.replace(tmp, LIVE_FILE)
            except Exception:
                pass

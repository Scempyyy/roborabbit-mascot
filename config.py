"""Configuration loader with live-reload and strict purple validation."""

import json
import math
import pathlib
import re

CONFIG_PATH = pathlib.Path.home() / ".config/roborabbit/mascot.json"

DEFAULTS = {
    "animation_speed": 1.0,
    "blink_frequency_sec": 3.8,
    "eye_movement_speed": 9.0,
    "ear_movement_intensity": 1.0,
    "glow_intensity": 0.85,
    "glow_radius": 2.4,
    "primary_purple": "#A020F0",
    "secondary_purple": "#8B00FF",
    "mascot_size": 1.0,
    "animation_scale": 1.0,
    "transition_duration": 0.35,
    "idle_timeout_sec": 2.5,
    "cursor_sensitivity": 1.0,
    "typing_sensitivity": 1.0,
    "happy_duration_sec": 2.6,
    "frame_rate": 15,
}

HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _is_purple_hex(val: str) -> bool:
    if not isinstance(val, str) or not HEX_RE.match(val):
        return False
    r = int(val[1:3], 16)
    g = int(val[3:5], 16)
    b = int(val[5:7], 16)
    # Enforce violet/purple: blue dominant, green low, red present but <= blue
    return b >= 120 and g <= 110 and 60 <= r <= b


class MascotConfig:
    def __init__(self, path: pathlib.Path = CONFIG_PATH):
        self.path = path
        self._mtime_ns = 0
        self.data = dict(DEFAULTS)
        self.reload(force=True)

    def reload(self, force: bool = False) -> bool:
        try:
            st = self.path.stat()
            if not force and st.st_mtime_ns <= self._mtime_ns:
                return False
            self._mtime_ns = st.st_mtime_ns
            raw = json.loads(self.path.read_text())
            merged = dict(DEFAULTS)
            for k, v in raw.items():
                if k in DEFAULTS:
                    if k in ("primary_purple", "secondary_purple"):
                        if _is_purple_hex(v):
                            merged[k] = v
                    elif isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
                        merged[k] = float(v)
            merged["frame_rate"] = max(10, min(60, int(merged["frame_rate"])))
            merged["animation_speed"] = max(0.1, min(5.0, merged["animation_speed"]))
            merged["animation_scale"] = max(0.1, min(3.0, merged["animation_scale"]))
            merged["eye_movement_speed"] = max(1.0, min(30.0, merged["eye_movement_speed"]))
            merged["ear_movement_intensity"] = max(0.0, min(3.0, merged["ear_movement_intensity"]))
            merged["cursor_sensitivity"] = max(0.1, min(5.0, merged["cursor_sensitivity"]))
            merged["typing_sensitivity"] = max(0.1, min(5.0, merged["typing_sensitivity"]))
            merged["blink_frequency_sec"] = max(1.0, min(30.0, merged["blink_frequency_sec"]))
            merged["transition_duration"] = max(0.08, min(3.0, merged["transition_duration"]))
            merged["idle_timeout_sec"] = max(0.5, min(30.0, merged["idle_timeout_sec"]))
            merged["happy_duration_sec"] = max(0.5, min(15.0, merged["happy_duration_sec"]))
            merged["glow_intensity"] = max(0.0, min(1.0, merged["glow_intensity"]))
            merged["glow_radius"] = max(0.0, min(5.0, merged["glow_radius"]))
            merged["mascot_size"] = max(0.5, min(1.0, merged["mascot_size"]))
            self.data = merged
            return True
        except Exception:
            if force and not self.path.exists():
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text(json.dumps(DEFAULTS, indent=2) + "\n")
            return False

    def __getitem__(self, key):
        return self.data[key]

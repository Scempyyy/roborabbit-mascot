#!/usr/bin/env python3
"""Control, inspect, and test the RoboRabbitOS animated mascot."""

import argparse
import json
import os
import pathlib
import tempfile
import time

STATE_DIR = pathlib.Path.home() / ".local/state/roborabbit"
CTL_FILE = STATE_DIR / "mascot_state.json"
LIVE_FILE = STATE_DIR / "mascot_live.json"


def send_cmd(cmd: str):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(STATE_DIR), prefix=".ctl_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump({"command": cmd, "ts": time.monotonic()}, f)
        os.replace(tmp, CTL_FILE)
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", choices=["auto", "idle", "typing", "happy", "cursor", "event_happy", "event_error"], help="Force or trigger mascot state")
    ap.add_argument("--status", action="store_true", help="Print current live mascot state")
    ap.add_argument("--test-all", action="store_true", help="Cycle through all 4 states and transitions")
    args = ap.parse_args()

    if args.status:
        if LIVE_FILE.exists():
            print(LIVE_FILE.read_text())
        else:
            print('{"state": "not_running"}')
        return

    if args.test_all:
        for st in ("idle", "typing", "happy", "cursor", "typing", "happy", "idle", "auto"):
            print(f"-> {st}", flush=True)
            send_cmd(st)
            time.sleep(1.2)
        return

    if args.state:
        send_cmd(args.state)
        print(f"Sent state: {args.state}")


if __name__ == "__main__":
    main()

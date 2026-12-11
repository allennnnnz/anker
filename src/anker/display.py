"""One owner for usage and notification cards on the A210C screen."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.error

from .client import request
from .codex_logs import CodexLogSource
from .config import state_dir
from .events import EventStore
from .notification_renderer import content_pages, render_jpeg as render_notification
from .protocol import crc16
from .usage_card import _ensure_api, _snapshot, _save_latest
from .usage_renderer import render_jpeg as render_usage


class DisplayController:
    def __init__(self, directory=None):
        self.directory = directory or state_dir() / "display"
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = self.directory / "cards.json"

    def _load(self):
        if not self.path.exists():
            return {"cards": {}, "owned": []}
        value = json.loads(self.path.read_text())
        if not isinstance(value.get("cards"), dict) or not isinstance(value.get("owned"), list):
            raise ValueError("Invalid display card state")
        return value

    def _save(self, state):
        _save_latest(self.path, state)

    def _adopt_usage_card(self, state, current):
        if state["cards"]:
            return
        legacy = state_dir() / "usage-card"
        manifest = legacy / "managed.json"
        jpeg_path = legacy / "current.jpg"
        if not manifest.exists() or not jpeg_path.exists():
            return
        record = json.loads(manifest.read_text())
        jpeg = jpeg_path.read_bytes()
        checksum = crc16(jpeg)
        if checksum == current and checksum in record.get("owned", []) and \
                request("GET", "/v1/screensaver/image") == jpeg:
            state["cards"]["usage"] = {"crc16": checksum, "sha256": hashlib.sha256(jpeg).hexdigest()}
            state["owned"].append(checksum)
            self._save(state)

    def publish(self, role, jpeg):
        if role not in ("usage", "notification"):
            raise ValueError("Unknown card role")
        checksum = crc16(jpeg)
        digest = hashlib.sha256(jpeg).hexdigest()
        if checksum == 0:
            raise ValueError("Reserved image CRC")
        _ensure_api()
        state = self._load()
        info = request("GET", "/v1/screensaver")
        current = info["current"]["crc16"]
        self._adopt_usage_card(state, current)
        card = state["cards"].get(role)

        if current == checksum and ((card and card.get("sha256") == digest) or
                                    request("GET", "/v1/screensaver/image") == jpeg):
            action = "unchanged"
        else:
            selected = False
            if card and card.get("crc16") == checksum and card.get("sha256") == digest:
                try:
                    request("POST", "/v1/screensaver/select", {"crc16": checksum})
                    selected = request("GET", "/v1/screensaver/image") == jpeg
                except (OSError, ValueError):
                    pass
            if selected:
                action = "selected"
            else:
                result = request("PUT", "/v1/screensaver/image", jpeg, "image/jpeg")
                if not result.get("verified") or result.get("sha256") != digest:
                    raise RuntimeError("Display image was not verified")
                action = "uploaded"

        target = {"crc16": checksum, "sha256": digest}
        if card != target:
            state["cards"][role] = target
            if checksum not in state["owned"]:
                state["owned"].append(checksum)
            self._save(state)
        self._cleanup(state)
        return {"role": role, "action": action, "crc16": checksum}

    def retire_notification(self):
        state = self._load()
        if "notification" in state["cards"]:
            del state["cards"]["notification"]
            self._save(state)
        self._cleanup(state)

    def _cleanup(self, state):
        retained = {card["crc16"] for card in state["cards"].values()}
        for checksum in list(state["owned"]):
            if checksum in retained:
                continue
            try:
                request("DELETE", "/v1/screensaver/image", {"crc16": checksum})
            except (OSError, ValueError):
                continue
            state["owned"].remove(checksum)
            self._save(state)


def _cached_usage():
    path = state_dir() / "usage-card" / "latest.json"
    if not path.exists():
        return None
    value = json.loads(path.read_text())
    for entry in value.get("providers", {}).values():
        entry["stale"] = True
    return value


def notification_page(event, now):
    pages = content_pages(event["title"])
    duration = min(10, 54 / len(pages))
    return int(max(0, now - event["created"]) / duration) % len(pages)


def run(interval=2):
    source = "openusage" if sys.platform == "darwin" else "codexbar"
    store = EventStore()
    codex_logs = CodexLogSource() if os.environ.get("ANKER_CODEX_LOGS", "1") != "0" else None
    controller = DisplayController()
    snapshot = _cached_usage()
    next_usage = 0
    last_event = None
    last_open_attempt = float("-inf")
    while True:
        now = time.monotonic()
        if now >= next_usage:
            next_usage = now + (10 if source == "openusage" else 60)
            try:
                snapshot = _snapshot(source)
                _save_latest(state_dir() / "usage-card" / "latest.json", snapshot)
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                print(f"Usage source pending: {error}", file=sys.stderr, flush=True)
                if isinstance(error, urllib.error.URLError) and source == "openusage" and \
                        now - last_open_attempt >= 300:
                    last_open_attempt = now
                    subprocess.run(["open", "-a", "OpenUsage"], capture_output=True, timeout=10)
        if codex_logs is not None:
            try:
                codex_logs.poll(store)
            except (OSError, ValueError) as error:
                print(f"Codex log source pending: {error}", file=sys.stderr, flush=True)
        events = store.active()
        try:
            if events:
                event = events[0]
                result = controller.publish("notification", render_notification(
                    event, notification_page(event, time.time())))
            elif snapshot is not None:
                result = controller.publish("usage", render_usage(snapshot))
                controller.retire_notification()
            else:
                result = None
            if result and (result != last_event or result["action"] != "unchanged"):
                print(json.dumps(result), flush=True)
            last_event = result
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            print(f"Display update pending: {error}", file=sys.stderr, flush=True)
        time.sleep(interval)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interval", type=float, default=2)
    args = parser.parse_args()
    if args.interval < 1:
        parser.error("--interval must be at least one second")
    run(args.interval)


if __name__ == "__main__":
    main()

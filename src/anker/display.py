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


def _error_detail(error):
    try:
        return json.loads(error.read()).get("error")
    except (ValueError, AttributeError):
        return None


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

    def _select_if_present(self, checksum):
        try:
            request("POST", "/v1/screensaver/select", {"crc16": checksum})
        except urllib.error.HTTPError as error:
            if error.code == 409 and _error_detail(error) == "Selected screensaver CRC did not match":
                return False
            raise
        return True

    def _record_card(self, state, role, card):
        checksum = card["crc16"]
        state["cards"][role] = card
        if checksum not in state["owned"]:
            state["owned"].append(checksum)
        if state.get("fallback") == checksum:
            state.pop("fallback")
        state.pop("pending_upload", None)
        self._save(state)

    def _recover_upload(self, state, current):
        pending = state.get("pending_upload")
        if not pending:
            return current
        role, card = pending["role"], pending["card"]
        checksum = card["crc16"]
        # The device can save the JPEG before the host receives the reply.
        if current == checksum or self._select_if_present(checksum):
            received = request("GET", "/v1/screensaver/image")
            if hashlib.sha256(received).hexdigest() != card["sha256"]:
                if current and current != checksum:
                    request("POST", "/v1/screensaver/select", {"crc16": current})
                state.pop("pending_upload")
                self._save(state)
                raise RuntimeError("Interrupted upload CRC matches a different image")
            self._record_card(state, role, card)
            return checksum
        state.pop("pending_upload")
        self._save(state)
        return current

    def _upload(self, state, role, card, jpeg):
        state["pending_upload"] = {"role": role, "card": card}
        self._save(state)
        result = request("PUT", "/v1/screensaver/image", jpeg, "image/jpeg")
        if not result.get("verified") or result.get("sha256") != card["sha256"]:
            raise RuntimeError("Display image was not verified")
        self._record_card(state, role, card)

    def _forget(self, state, checksum):
        if checksum in state["owned"]:
            state["owned"].remove(checksum)
        for role, card in list(state["cards"].items()):
            if card["crc16"] == checksum:
                del state["cards"][role]
        self._save(state)

    def _delete_owned(self, state, checksum):
        """Remove one of our images; a missing old image is only a state cleanup."""
        try:
            request("DELETE", "/v1/screensaver/image", {"crc16": checksum})
        except urllib.error.HTTPError as error:
            detail = _error_detail(error)
            if error.code != 409 or detail not in (
                    "Screensaver delete status: 1", "Screensaver delete status: 2"):
                raise
            before = request("GET", "/v1/screensaver")["current"]["crc16"]
            if before == checksum:
                raise RuntimeError("Refusing to forget the selected managed image")
            if not self._select_if_present(checksum):
                self._forget(state, checksum)
                return False
            request("POST", "/v1/screensaver/select", {"crc16": before})
            raise RuntimeError("Managed image still exists but could not be deleted")
        self._forget(state, checksum)
        return True

    def _make_room(self, state, role, force=False):
        """Free one slot using only a verified managed CRC, never an external image."""
        info = request("GET", "/v1/screensaver")
        if not force and info["carousel"]["count"] < state.get("upload_limit", 8):
            return
        current = info["current"]["crc16"]
        retained = {card["crc16"] for card in state["cards"].values()}
        for checksum in list(state["owned"]):
            if checksum != current and checksum not in retained:
                if self._delete_owned(state, checksum):
                    return

        if current in state["owned"]:
            handoffs = [card["crc16"] for card in state["cards"].values()
                        if card["crc16"] != current]
            fallback = state.get("fallback")
            if fallback and fallback not in state["owned"]:
                handoffs.append(fallback)
            for handoff in handoffs:
                try:
                    request("POST", "/v1/screensaver/select", {"crc16": handoff})
                except (OSError, ValueError):
                    continue
                if self._delete_owned(state, current):
                    return
                break
        else:
            ordered = list(state["owned"])
            if role == "usage" and "notification" in state["cards"]:
                notice = state["cards"]["notification"]["crc16"]
                ordered.sort(key=lambda checksum: checksum != notice)
            for checksum in ordered:
                if checksum != current and self._delete_owned(state, checksum):
                    return
        raise RuntimeError("Image storage is full; no managed image can be safely replaced")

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
        current = self._recover_upload(state, info["current"]["crc16"])
        self._adopt_usage_card(state, current)
        if state.get("fallback") in state["owned"]:
            state.pop("fallback")
            self._save(state)
        if current and current != checksum and current not in state["owned"] and not state.get("fallback"):
            state["fallback"] = current
            self._save(state)
        card = state["cards"].get(role)
        target = {"crc16": checksum, "sha256": digest}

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
                self._make_room(state, role)
                try:
                    self._upload(state, role, target, jpeg)
                except urllib.error.HTTPError as error:
                    detail = _error_detail(error)
                    if error.code != 409 or detail != "Device declined image upload: 1":
                        raise RuntimeError(detail or str(error)) from error
                    state.pop("pending_upload", None)
                    info = request("GET", "/v1/screensaver")
                    count = info["carousel"]["count"]
                    if count >= 7:
                        state["upload_limit"] = min(state.get("upload_limit", 8), count)
                    self._save(state)
                    if count < 7:
                        raise RuntimeError(detail) from error
                    self._make_room(state, role, force=True)
                    self._upload(state, role, target, jpeg)
                action = "uploaded"

        if state["cards"].get(role) != target and state.get("fallback") != checksum:
            self._record_card(state, role, target)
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
                self._delete_owned(state, checksum)
            except (OSError, ValueError):
                continue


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
    return min(len(pages) - 1, int(max(0, now - event["created"]) / duration))


def run(interval=2):
    source = "openusage" if sys.platform == "darwin" else "codexbar"
    store = EventStore()
    codex_logs = CodexLogSource() if os.environ.get("ANKER_CODEX_LOGS", "1") != "0" else None
    controller = DisplayController()
    snapshot = _cached_usage()
    next_usage = 0
    next_display_attempt = 0
    last_event = None
    last_display_error = None
    last_display_error_at = 0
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
        if now < next_display_attempt:
            time.sleep(interval)
            continue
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
            last_display_error = None
            next_display_attempt = 0
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            detail = str(error)
            if isinstance(error, urllib.error.HTTPError):
                detail = _error_detail(error) or detail
            if detail != last_display_error or now - last_display_error_at >= 60:
                print(f"Display update pending: {detail}", file=sys.stderr, flush=True)
                last_display_error = detail
                last_display_error_at = now
            next_display_attempt = now + 15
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

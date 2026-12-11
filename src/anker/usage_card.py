"""Preview or upload the latest Codex and Claude quota card."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.error

from .client import request
from .codexbar import fetch_codexbar, normalize_codexbar
from .config import state_dir
from .protocol import crc16
from .usage import fetch_openusage, normalize_openusage
from .usage_renderer import render, render_jpeg


def _save_latest(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    os.replace(temporary, path)


def _snapshot(source):
    if source == "openusage":
        return normalize_openusage(fetch_openusage())
    return normalize_codexbar(fetch_codexbar())


def _state(directory):
    path = directory / "managed.json"
    if not path.exists():
        return {"owned": []}
    value = json.loads(path.read_text())
    owned = value.get("owned")
    if not isinstance(owned, list) or any(type(n) is not int or not 0 < n <= 65535 for n in owned):
        raise ValueError("Invalid managed image state")
    digest = value.get("sha256")
    return {"owned": owned, "sha256": digest if isinstance(digest, str) else None}


def _ensure_api():
    try:
        request("GET", "/v1/health", timeout=2)
    except (OSError, ValueError):
        subprocess.run([sys.executable, "-m", "anker.manager", "start"],
                       check=True, capture_output=True, text=True, timeout=20)


def sync_once(directory, snapshot):
    """Publish one snapshot; retain only this host's latest managed image."""
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    jpeg = render_jpeg(snapshot)
    checksum = crc16(jpeg)
    digest = hashlib.sha256(jpeg).hexdigest()
    if checksum == 0:
        raise ValueError("Reserved image CRC")
    state = _state(directory)
    info = request("GET", "/v1/screensaver")
    current = info["current"]["crc16"]

    # Migrate the manually uploaded card only when its saved bytes match the device.
    previous_file = directory / "current.jpg"
    if not state["owned"] and previous_file.exists():
        previous = previous_file.read_bytes()
        if current == crc16(previous) and request("GET", "/v1/screensaver/image") == previous:
            state["owned"].append(current)
            state["sha256"] = hashlib.sha256(previous).hexdigest()
            _save_latest(directory / "managed.json", state)

    if current == checksum and (state.get("sha256") == digest or
                                request("GET", "/v1/screensaver/image") == jpeg):
        result = {"verified": True, "crc16": checksum, "action": "unchanged"}
    else:
        if checksum in state["owned"] and state.get("sha256") not in (None, digest):
            raise ValueError("Managed image CRC collision; refusing to replace an ambiguous card")
        result = None
        if checksum in state["owned"]:
            try:
                request("POST", "/v1/screensaver/select", {"crc16": checksum})
                if request("GET", "/v1/screensaver/image") == jpeg:
                    result = {"verified": True, "crc16": checksum, "action": "selected"}
            except (OSError, ValueError):
                pass
        if result is None:
            result = request("PUT", "/v1/screensaver/image", jpeg, "image/jpeg")
            result["action"] = "uploaded"
        if not result.get("verified"):
            raise RuntimeError("Image update was not verified")

    if checksum not in state["owned"] or state.get("sha256") != digest:
        state["sha256"] = digest
        if checksum not in state["owned"]:
            state["owned"].append(checksum)
        _save_latest(directory / "managed.json", state)
    _save_latest(directory / "latest.json", snapshot)
    render(snapshot).save(directory / "preview.png")
    previous_file.write_bytes(jpeg)
    for old in list(state["owned"]):
        if old == checksum:
            continue
        try:
            request("DELETE", "/v1/screensaver/image", {"crc16": old})
        except (OSError, ValueError) as error:
            print(f"Managed image {old} cleanup deferred: {error}", file=sys.stderr, flush=True)
            continue
        state["owned"].remove(old)
        _save_latest(directory / "managed.json", state)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("preview", "upload", "watch"))
    parser.add_argument("--source", choices=("openusage", "codexbar"),
                        default="openusage" if sys.platform == "darwin" else "codexbar")
    parser.add_argument("--interval", type=float, default=None,
                        help="poll interval in seconds (default: 10 on macOS, 60 on Linux)")
    args = parser.parse_args()
    if args.action == "watch":
        interval = args.interval if args.interval is not None else (10 if args.source == "openusage" else 60)
        if interval < 1:
            parser.error("--interval must be at least one second")
        directory = state_dir() / "usage-card"
        previous_result = None
        last_open_attempt = float("-inf")
        while True:
            try:
                snapshot = _snapshot(args.source)
                _ensure_api()
                result = sync_once(directory, snapshot)
                event = (result["action"], result["crc16"])
                if event != previous_result or result["action"] != "unchanged":
                    print(json.dumps(result, ensure_ascii=False), flush=True)
                previous_result = event
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                print(f"Usage update pending: {error}", file=sys.stderr, flush=True)
                if isinstance(error, urllib.error.URLError) and \
                        args.source == "openusage" and sys.platform == "darwin" and \
                        time.monotonic() - last_open_attempt >= 300:
                    last_open_attempt = time.monotonic()
                    subprocess.run(["open", "-a", "OpenUsage"],
                                   capture_output=True, text=True, timeout=10)
            time.sleep(interval)
    snapshot = _snapshot(args.source)
    directory = state_dir() / "usage-card"
    jpeg = render_jpeg(snapshot)
    output = {"preview": str(directory / "preview.png"), "jpegBytes": len(jpeg),
              "providers": snapshot["providers"]}
    if args.action == "upload":
        _ensure_api()
        output["device"] = sync_once(directory, snapshot)
    else:
        _save_latest(directory / "latest.json", snapshot)
        render(snapshot).save(directory / "preview.png")
        (directory / "current.jpg").write_bytes(jpeg)
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

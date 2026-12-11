"""CLI and Python client for the local Anker HTTP API."""
import argparse
import json
from pathlib import Path
import sys
import urllib.error
import urllib.request

from .config import state_dir


def request(method, route, data=None, content_type="application/json", timeout=120):
    directory = state_dir()
    metadata = json.loads((directory / "server.json").read_text())
    token = (directory / "api-token").read_text().strip()
    if isinstance(data, dict):
        data = json.dumps(data).encode()
    req = urllib.request.Request(
        metadata["url"] + route, data=data, method=method,
        headers={"Authorization": "Bearer " + token, "Content-Type": content_type},
    )
    with urllib.request.urlopen(req, timeout=timeout) as response:
        body = response.read()
        return json.loads(body) if response.headers.get_content_type() == "application/json" else body


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["status", "health", "read-image", "upload", "enable", "disable", "select"])
    parser.add_argument("value", nargs="?")
    args = parser.parse_args()
    if args.action in ("read-image", "upload", "select") and args.value is None:
        parser.error(f"{args.action} requires a path or CRC16 value")
    if args.action == "read-image":
        data = request("GET", "/v1/screensaver/image")
        Path(args.value).write_bytes(data)
        print(json.dumps({"bytes": len(data), "saved": args.value}))
        return
    if args.action == "upload":
        result = request("PUT", "/v1/screensaver/image", Path(args.value).read_bytes(), "image/jpeg")
    elif args.action in ("enable", "disable"):
        result = request("PUT", "/v1/screensaver/enabled", {"enabled": args.action == "enable"})
    elif args.action == "select":
        result = request("POST", "/v1/screensaver/select", {"crc16": int(args.value)})
    else:
        result = request("GET", "/v1/device" if args.action == "status" else "/v1/health")
    print(json.dumps(result, ensure_ascii=False, indent=2))


def main():
    try:
        run()
    except urllib.error.HTTPError as error:
        print(error.read().decode(), file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()

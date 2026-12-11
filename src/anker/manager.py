"""Start, inspect, or stop this project's local API process."""
import argparse
import json
import os
import shlex
import signal
import subprocess
import sys
import time

from .client import request
from .config import state_dir


def health():
    try:
        metadata = json.loads((state_dir() / "server.json").read_text())
        info = request("GET", "/v1/health", timeout=1)
        return info.get("ok") is True and info.get("processId") == metadata["pid"]
    except (OSError, ValueError):
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["start", "stop", "status"])
    args = parser.parse_args()
    directory = state_dir()
    if args.action == "status":
        print(json.dumps({"running": health()}))
        return
    if args.action == "stop":
        metadata_path = directory / "server.json"
        if not metadata_path.exists():
            print("Already stopped")
            return
        metadata = json.loads(metadata_path.read_text())
        pid = metadata["pid"]
        command = subprocess.run(["ps", "-p", str(pid), "-o", "args="], capture_output=True, text=True).stdout
        argv = shlex.split(command)
        ours = any(argv[i:i + 2] == ["-m", "anker.api"] for i in range(len(argv) - 1))
        if not ours or not health():
            print("No matching healthy API process was stopped")
            return
        os.kill(pid, signal.SIGTERM)
        print("Stopped local Anker API")
        return
    if health():
        print("Local Anker API is already running")
        return
    with (directory / "api.log").open("ab") as log:
        child = subprocess.Popen(
            [sys.executable, "-m", "anker.api"], stdin=subprocess.DEVNULL,
            stdout=log, stderr=log, start_new_session=True,
        )
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        if health():
            print("Started local Anker API: http://127.0.0.1:38471")
            return
        if child.poll() is not None:
            raise RuntimeError("API did not start; see the runtime api.log")
        time.sleep(.2)
    raise RuntimeError("API startup timed out; see the runtime api.log")


if __name__ == "__main__":
    main()

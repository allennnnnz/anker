"""Runtime files stay outside the source checkout by default."""
import os
from pathlib import Path
import sys


def state_dir():
    override = os.environ.get("ANKER_STATE_DIR")
    if override:
        path = Path(override).expanduser().resolve()
    elif sys.platform == "darwin":
        path = Path.home() / "Library/Application Support/AnkerDevice"
    else:
        path = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "anker-device"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path

"""Install the quota watcher as a per-user login service."""
import argparse
import os
from pathlib import Path
import plistlib
import shlex
import subprocess
import sys
import time

from .config import state_dir


LABEL = "com.allennnnnz.anker-usage-card"


def _command():
    source = "openusage" if sys.platform == "darwin" else "codexbar"
    return [sys.executable, "-m", "anker.usage_card", "watch", "--source", source]


def _mac_path():
    return Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"


def _linux_path():
    return Path.home() / ".config/systemd/user" / "anker-usage-card.service"


def install():
    if sys.platform == "darwin":
        path = _mac_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "Label": LABEL,
            "ProgramArguments": _command(),
            "RunAtLoad": True,
            "KeepAlive": True,
            "StandardOutPath": str(state_dir() / "watch.log"),
            "StandardErrorPath": str(state_dir() / "watch-error.log"),
        }
        path.write_bytes(plistlib.dumps(payload))
        domain = f"gui/{os.getuid()}"
        subprocess.run(["launchctl", "bootout", f"{domain}/{LABEL}"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for attempt in range(10):
            result = subprocess.run(["launchctl", "bootstrap", domain, str(path)],
                                    capture_output=True, text=True)
            if result.returncode == 0:
                break
            if attempt == 9:
                raise RuntimeError(f"launchctl bootstrap failed: {result.stderr.strip()}")
            time.sleep(.3)
        subprocess.run(["launchctl", "kickstart", f"{domain}/{LABEL}"], check=True)
    elif sys.platform.startswith("linux"):
        path = _linux_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        command = " ".join(shlex.quote(part) for part in _command())
        path.write_text("\n".join([
            "[Unit]", "Description=Anker A210C quota card watcher", "",
            "[Service]", "Type=simple", f"ExecStart={command}",
            "Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin:/bin",
            "Restart=always", "RestartSec=5", "", "[Install]",
            "WantedBy=default.target", "",
        ]))
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
        subprocess.run(["systemctl", "--user", "enable", "--now", "anker-usage-card.service"], check=True)
    else:
        raise RuntimeError("Autostart supports macOS and Linux")
    print(f"Installed {path}")


def uninstall():
    if sys.platform == "darwin":
        path = _mac_path()
        subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    elif sys.platform.startswith("linux"):
        path = _linux_path()
        subprocess.run(["systemctl", "--user", "disable", "--now", "anker-usage-card.service"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        raise RuntimeError("Autostart supports macOS and Linux")
    path.unlink(missing_ok=True)
    print(f"Removed {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "uninstall"))
    args = parser.parse_args()
    if args.action == "install":
        install()
    else:
        uninstall()


if __name__ == "__main__":
    main()

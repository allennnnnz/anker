"""Install local Codex and Claude event hooks without replacing existing hooks."""
import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import sys
import time


MARKER = "anker.agent_hook"
CODEX_EVENTS = ("PermissionRequest", "Stop", "PostToolUse", "UserPromptSubmit")
CLAUDE_EVENTS = ("PermissionRequest", "Notification", "Stop", "PostToolUse",
                 "PostToolUseFailure", "PermissionDenied", "UserPromptSubmit",
                 "PreToolUse", "ElicitationResult", "SessionEnd")


def _paths():
    codex = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "hooks.json"
    claude = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude")) / "settings.json"
    return (("codex", codex, CODEX_EVENTS), ("claude", claude, CLAUDE_EVENTS))


def _remove_ours(value):
    hooks = value.get("hooks") or {}
    for event in list(hooks):
        groups = []
        for group in hooks[event]:
            retained = [handler for handler in group.get("hooks", [])
                        if MARKER not in str(handler.get("command", ""))]
            if retained:
                groups.append({**group, "hooks": retained})
        if groups:
            hooks[event] = groups
        else:
            del hooks[event]
    return value


def _write(path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.exists():
        backup = path.with_name(path.name + f".anker-backup-{time.time_ns()}")
        shutil.copy2(path, backup)
        print(f"Backed up {path} to {backup}")
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    os.chmod(temporary, 0o600)
    os.replace(temporary, path)


def change(action):
    for source, path, events in _paths():
        if not path.exists() and action == "uninstall":
            continue
        value = json.loads(path.read_text()) if path.exists() else {}
        if not isinstance(value, dict) or not isinstance(value.get("hooks", {}), dict):
            raise ValueError(f"Unsupported settings shape in {path}")
        _remove_ours(value)
        if action == "install":
            command = shlex.join([sys.executable, "-m", MARKER, source])
            hooks = value.setdefault("hooks", {})
            for event in events:
                group = {"hooks": [{"type": "command", "command": command, "timeout": 3}]}
                if event == "PreToolUse":
                    group["matcher"] = "AskUserQuestion|ExitPlanMode"
                hooks.setdefault(event, []).append(group)
        _write(path, value)
        print(f"{action}: {source} hooks at {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "uninstall"))
    args = parser.parse_args()
    change(args.action)


if __name__ == "__main__":
    main()

"""Best-effort new-event scanner for local Codex session JSONL files."""
from datetime import datetime
import json
import os
from pathlib import Path
import time

from .agent_hook import _summary


def _timestamp(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0


class CodexLogSource:
    def __init__(self, root=None, now=None):
        self.root = root or Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "sessions"
        self.started = time.time() if now is None else now
        self.files = {}
        self.next_discovery = 0

    def _discover(self):
        for path in self.root.rglob("rollout-*.jsonl") if self.root.exists() else ():
            if path in self.files:
                continue
            try:
                stat = path.stat()
                if stat.st_mtime < self.started - 86400:
                    continue
                with path.open("rb") as stream:
                    first = json.loads(stream.readline() or b"{}")
                payload = first.get("payload") or {}
                project = Path(payload.get("cwd") or "").name or "Codex"
                session = payload.get("id") or path.stem[-36:]
                offset = 0 if stat.st_mtime >= self.started - 5 else stat.st_size
                self.files[path] = {"offset": offset, "session": str(session), "project": project}
            except (OSError, ValueError, TypeError):
                continue

    def poll(self, store, now=None):
        now = time.time() if now is None else now
        if now >= self.next_discovery:
            self._discover()
            self.next_discovery = now + 15
        for path, tracked in list(self.files.items()):
            try:
                size = path.stat().st_size
                if size < tracked["offset"]:
                    tracked["offset"] = 0
                if size == tracked["offset"]:
                    continue
                with path.open("rb") as stream:
                    stream.seek(tracked["offset"])
                    while True:
                        begin = stream.tell()
                        raw = stream.readline()
                        if not raw or not raw.endswith(b"\n"):
                            stream.seek(begin)
                            break
                        tracked["offset"] = stream.tell()
                        try:
                            value = json.loads(raw)
                        except ValueError:
                            continue
                        self._apply(tracked, value, store, now)
            except OSError:
                self.files.pop(path, None)

    def _apply(self, tracked, value, store, now):
        if not isinstance(value, dict):
            return
        payload = value.get("payload") or {}
        if not isinstance(payload, dict):
            return
        if value.get("type") in ("session_meta", "turn_context"):
            tracked["project"] = Path(payload.get("cwd") or "").name or tracked["project"]
            return
        if _timestamp(value.get("timestamp")) < self.started - 5:
            return
        session = tracked["session"]
        project = tracked["project"]
        if value.get("type") == "event_msg":
            event = payload.get("type")
            if event == "task_started":
                store.resolve("codex", session)
                store.clear_completed("codex", session)
            elif event in ("exec_approval_request", "apply_patch_approval_request",
                           "request_user_input", "elicitation_request"):
                labels = {"exec_approval_request": "Approve command",
                          "apply_patch_approval_request": "Approve file edit",
                          "request_user_input": "Agent asks a question",
                          "elicitation_request": "Agent needs input"}
                store.emit(f"codex:{session}:attention", "codex", session,
                           "needs_action", labels[event], now, project)
            elif event == "task_complete":
                store.resolve("codex", session)
                title = _summary({"last_assistant_message": payload.get("last_agent_message")}, project)
                store.emit(f"codex:{session}:completed", "codex", session,
                           "completed", title, now, project)
            elif event == "turn_aborted":
                store.resolve("codex", session)
        elif value.get("type") == "response_item" and payload.get("type") in ("function_call", "custom_tool_call"):
            store.resolve("codex", session)

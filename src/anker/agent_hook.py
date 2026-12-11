"""Convert Codex and Claude lifecycle hooks into local display events."""
import argparse
import json
from pathlib import Path
import re
import sqlite3
import sys
import time

from .events import EventStore


def _summary(payload, fallback):
    raw = payload.get("last_assistant_message") or payload.get("session_title") or ""
    if not isinstance(raw, str):
        return fallback
    raw = re.sub(r"```.*?```", " ", raw, flags=re.S)
    selected = []
    for line in raw.splitlines():
        line = re.sub(r"^\s*(?:#{1,6}\s*|[-*]\s*|\d+[.)]\s*)", "", line)
        line = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", line)
        line = re.sub(r"[*_`]", "", line).strip()
        if not line or line.casefold() in {"done", "summary", "complete", "completed", "完成", "已完成", "摘要"}:
            continue
        line = " ".join(line.split())
        selected.append(line)
        if len(selected) == 2:
            break
    if not selected:
        return fallback
    summary = " ".join(selected)
    return summary if len(summary) <= 300 else summary[:299].rstrip() + "…"


def handle(source, payload, store=None, now=None):
    if source not in ("codex", "claude") or not isinstance(payload, dict):
        raise ValueError("Unknown agent hook source")
    store = store or EventStore()
    now = time.time() if now is None else now
    event = payload.get("hook_event_name")
    session = payload.get("session_id") or payload.get("thread_id") or payload.get("thread-id")
    if not isinstance(session, str) or not session:
        raise ValueError("Agent hook has no session ID")
    project = Path(payload.get("cwd") or "").name or source.upper()
    project = "".join(ch for ch in project if ch.isprintable())[:28]
    key = f"{source}:{session}:attention"
    notification = payload.get("notification_type")
    tool = payload.get("tool_name") or ""
    tool_input = payload.get("tool_input") or {}
    if not isinstance(tool_input, dict):
        tool_input = {}
    if event == "PermissionRequest" or (event == "PreToolUse" and not payload.get("agent_id")
                                        and tool in ("AskUserQuestion", "ExitPlanMode")) or \
            (event == "Notification" and notification in
                                           ("permission_prompt", "agent_needs_input", "elicitation_dialog",
                                            "elicitation_url_dialog")):
        if tool == "AskUserQuestion":
            questions = tool_input.get("questions") or []
            question = questions[0].get("question") if questions and isinstance(questions[0], dict) else None
            title = question if isinstance(question, str) and question else "Question from agent"
        elif tool == "ExitPlanMode":
            title = "Review agent plan"
        elif tool:
            title = tool_input.get("description") or f"Approve {tool}"
        else:
            title = payload.get("message") or "Agent needs input"
        store.emit(key, source, session, "needs_action", str(title), now, project)
    elif event in ("PostToolUse", "PostToolUseFailure", "PermissionDenied", "UserPromptSubmit",
                   "ElicitationResult", "SessionEnd"):
        store.resolve(source, session)
        if event in ("UserPromptSubmit", "SessionEnd"):
            store.clear_completed(source, session)
    elif event == "Stop" or (event == "Notification" and notification == "agent_completed"):
        store.resolve(source, session)
        store.emit(f"{source}:{session}:completed", source, session,
                   "completed", _summary(payload, project), now, project)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", choices=("codex", "claude"))
    args = parser.parse_args()
    try:
        handle(args.source, json.load(sys.stdin))
    except (OSError, ValueError, sqlite3.Error) as error:
        print(f"Anker hook event skipped: {error}", file=sys.stderr)
    # Hooks must never decide an approval or prevent an agent from continuing.


if __name__ == "__main__":
    main()

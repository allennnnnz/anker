import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

from anker.agent_hook import handle
from anker.codex_logs import CodexLogSource
from anker.display import DisplayController, notification_page
from anker.events import EventStore
from anker.hooks_config import change as change_hooks
from anker.notification_renderer import content_pages, render_jpeg as render_notification
from anker.protocol import crc16
from anker.usage_renderer import render_jpeg as render_usage


class FakeDeviceApi:
    def __init__(self):
        self.current = 1234
        self.images = {1234: b"original photo"}
        self.uploads = 0

    def __call__(self, method, route, data=None, content_type="application/json"):
        if (method, route) == ("GET", "/v1/screensaver"):
            return {"current": {"crc16": self.current}}
        if (method, route) == ("GET", "/v1/screensaver/image"):
            return self.images[self.current]
        if (method, route) == ("POST", "/v1/screensaver/select"):
            self.current = data["crc16"]
            if self.current not in self.images:
                raise OSError("Image was not on device")
            return {"current": {"crc16": self.current}}
        if (method, route) == ("PUT", "/v1/screensaver/image"):
            self.current = crc16(data)
            self.images[self.current] = data
            self.uploads += 1
            return {"verified": True, "sha256": hashlib.sha256(data).hexdigest()}
        if (method, route) == ("DELETE", "/v1/screensaver/image"):
            assert data["crc16"] != self.current
            del self.images[data["crc16"]]
            return {"deleted": data["crc16"]}
        raise AssertionError((method, route))


class DisplayFrameworkTests(unittest.TestCase):
    def snapshot(self):
        entry = lambda session, weekly: {"stale": False,
            "session": {"remainingPercent": session}, "weekly": {"remainingPercent": weekly}}
        return {"providers": {"codex": entry(62, 53), "claude": entry(82, 47)}}

    def test_agent_hook_lifecycle_and_sixty_second_completion(self):
        with TemporaryDirectory() as root:
            store = EventStore(Path(root) / "events.sqlite3")
            basic = {"session_id": "session-1", "cwd": "/code/project"}
            handle("claude", {**basic, "hook_event_name": "PreToolUse",
                              "tool_name": "AskUserQuestion"}, store, now=100)
            self.assertEqual(store.active(now=101)[0]["kind"], "needs_action")
            handle("claude", {**basic, "hook_event_name": "PostToolUse"}, store, now=102)
            self.assertEqual(store.active(now=103), [])
            handle("claude", {**basic, "hook_event_name": "Stop"}, store, now=104)
            self.assertEqual(store.active(now=163)[0]["kind"], "completed")
            self.assertEqual(store.active(now=164), [])

    def test_completed_event_uses_answer_summary_and_project(self):
        with TemporaryDirectory() as root:
            store = EventStore(Path(root) / "events.sqlite3")
            handle("codex", {"session_id": "s1", "cwd": "/code/checkout",
                "hook_event_name": "Stop", "turn_id": "t1",
                "last_assistant_message": "## 完成\n修好了登入頁面的驗證錯誤。\n另外跑過測試。"}, store, now=100)
            event = store.active(now=101)[0]
            self.assertEqual(event["title"], "修好了登入頁面的驗證錯誤。 另外跑過測試。")
            self.assertEqual(event["project"], "checkout")
            self.assertLess(len(render_notification(event)), 65520)

    def test_long_notification_shows_every_character_across_pages(self):
        title = "修正通知內容顯示不完整。" * 30
        pages = content_pages(title)
        self.assertGreater(len(pages), 1)
        self.assertEqual("".join("".join(lines) for lines in pages), title)
        event = {"source": "codex", "kind": "completed", "title": title, "created": 1000}
        self.assertEqual(notification_page(event, 1000), 0)
        self.assertIn(len(pages) - 1, [notification_page(event, t) for t in range(1000, 1060)])
        self.assertNotEqual(render_notification(event, 0), render_notification(event, 1))
        self.assertTrue(all(len(render_notification(event, page)) < 65520
                            for page in range(len(pages))))
        with TemporaryDirectory() as root:
            store = EventStore(Path(root) / "events.sqlite3")
            store.emit("long", "codex", "s1", "completed", title, now=1000)
            self.assertEqual(store.active(now=1001)[0]["title"], title)

    def test_notification_restores_usage_without_reupload_and_keeps_photo(self):
        with TemporaryDirectory() as root, patch.dict(os.environ, {"ANKER_STATE_DIR": root}):
            api = FakeDeviceApi()
            controller = DisplayController(Path(root) / "display")
            usage = render_usage(self.snapshot())
            event = {"source": "codex", "kind": "needs_action", "title": "project"}
            notice = render_notification(event)
            with patch("anker.display.request", api), patch("anker.display._ensure_api"):
                self.assertEqual(controller.publish("usage", usage)["action"], "uploaded")
                usage_crc = api.current
                self.assertEqual(controller.publish("notification", notice)["action"], "uploaded")
                notice_crc = api.current
                self.assertEqual(controller.publish("usage", usage)["action"], "selected")
                controller.retire_notification()
            self.assertEqual(api.uploads, 2)
            self.assertEqual(api.current, usage_crc)
            self.assertIn(1234, api.images)
            self.assertNotIn(notice_crc, api.images)
            self.assertEqual(json.loads((Path(root) / "display/cards.json").read_text())["owned"], [usage_crc])

    def test_hook_install_preserves_existing_settings_and_uninstall_removes_only_ours(self):
        with TemporaryDirectory() as root, patch.dict(os.environ, {
                "CODEX_HOME": str(Path(root) / "codex"),
                "CLAUDE_CONFIG_DIR": str(Path(root) / "claude")}):
            claude_path = Path(root) / "claude/settings.json"
            claude_path.parent.mkdir()
            original = {"model": "opus", "hooks": {"Stop": [
                {"hooks": [{"type": "command", "command": "echo existing"}]}]}}
            claude_path.write_text(json.dumps(original))
            change_hooks("install")
            change_hooks("install")
            installed = json.loads(claude_path.read_text())
            self.assertEqual(installed["model"], "opus")
            self.assertEqual(len(installed["hooks"]["Stop"]), 2)
            change_hooks("uninstall")
            self.assertEqual(json.loads(claude_path.read_text()), original)

    def test_codex_log_source_only_uses_new_events(self):
        import time
        with TemporaryDirectory() as root:
            folder = Path(root)
            path = folder / "rollout-2026-12-12T00-00-00-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee.jsonl"
            old = {"timestamp": "2020-01-01T00:00:00Z", "type": "event_msg",
                   "payload": {"type": "task_complete", "last_agent_message": "old task"}}
            meta = {"type": "session_meta", "payload": {"id": "session-1", "cwd": "/code/shop"}}
            path.write_text(json.dumps(meta) + "\n" + json.dumps(old) + "\n")
            now = time.time()
            store = EventStore(folder / "events.sqlite3")
            scanner = CodexLogSource(folder, now=now)
            scanner.poll(store, now=now)
            self.assertEqual(store.active(now=now), [])
            timestamp = datetime.now(timezone.utc).isoformat()
            waiting = {"timestamp": timestamp, "type": "event_msg",
                       "payload": {"type": "request_user_input"}}
            done = {"timestamp": timestamp, "type": "event_msg",
                    "payload": {"type": "task_complete", "last_agent_message": "Fixed checkout."}}
            with path.open("a") as stream:
                stream.write(json.dumps(waiting) + "\n")
            scanner.poll(store, now=now+1)
            self.assertEqual(store.active(now=now+1)[0]["kind"], "needs_action")
            with path.open("a") as stream:
                stream.write(json.dumps(done) + "\n")
            scanner.poll(store, now=now+2)
            event = store.active(now=now+2)[0]
            self.assertEqual((event["kind"], event["title"], event["project"]),
                             ("completed", "Fixed checkout.", "shop"))


if __name__ == "__main__":
    unittest.main()

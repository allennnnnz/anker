import hashlib
import io
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest
from urllib.error import HTTPError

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
        self.selected = []
        self.max_upload_count = 8

    def __call__(self, method, route, data=None, content_type="application/json"):
        if (method, route) == ("GET", "/v1/screensaver"):
            return {"current": {"crc16": self.current},
                    "carousel": {"count": len(self.images)}}
        if (method, route) == ("GET", "/v1/screensaver/image"):
            return self.images[self.current]
        if (method, route) == ("POST", "/v1/screensaver/select"):
            if data["crc16"] not in self.images:
                raise HTTPError("local", 409, "Conflict", {}, io.BytesIO(
                    b'{"error":"Selected screensaver CRC did not match"}'))
            self.current = data["crc16"]
            self.selected.append(self.current)
            return {"current": {"crc16": self.current}}
        if (method, route) == ("PUT", "/v1/screensaver/image"):
            if len(self.images) >= self.max_upload_count:
                raise HTTPError("local", 409, "Conflict", {},
                                io.BytesIO(b'{"error":"Device declined image upload: 1"}'))
            self.current = crc16(data)
            self.images[self.current] = data
            self.uploads += 1
            return {"verified": True, "sha256": hashlib.sha256(data).hexdigest()}
        if (method, route) == ("DELETE", "/v1/screensaver/image"):
            assert data["crc16"] != self.current
            if data["crc16"] not in self.images:
                raise HTTPError("local", 409, "Conflict", {},
                                io.BytesIO(b'{"error":"Screensaver delete status: 1"}'))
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
        self.assertEqual(notification_page(event, 9999), len(pages) - 1)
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

    def test_full_slots_reuse_managed_cards_for_repeated_notification_pages(self):
        with TemporaryDirectory() as root, patch.dict(os.environ, {"ANKER_STATE_DIR": root}):
            api = FakeDeviceApi()
            usage, old_notice = b"managed usage", b"managed notice"
            usage_crc, old_crc = crc16(usage), crc16(old_notice)
            api.images.update({2000 + index: bytes([index]) for index in range(5)})
            api.images.update({usage_crc: usage, old_crc: old_notice})
            api.current = old_crc
            self.assertEqual(len(api.images), 8)
            controller = DisplayController(Path(root) / "display")
            controller._save({"cards": {
                "usage": {"crc16": usage_crc, "sha256": hashlib.sha256(usage).hexdigest()},
                "notification": {"crc16": old_crc, "sha256": hashlib.sha256(old_notice).hexdigest()}},
                "owned": [usage_crc, old_crc]})
            with patch("anker.display.request", api), patch("anker.display._ensure_api"):
                for page in range(3):
                    updated = f"notice page {page}".encode()
                    self.assertEqual(controller.publish("notification", updated)["action"], "uploaded")
                    self.assertEqual(len(api.images), 8)
                    self.assertIn(usage_crc, api.images)
                    self.assertIn(1234, api.images)
                    self.assertEqual(api.current, crc16(updated))
                self.assertEqual(controller.publish("usage", usage)["action"], "selected")
                controller.retire_notification()
            self.assertEqual(len(api.images), 7)
            self.assertEqual(api.current, usage_crc)
            self.assertGreaterEqual(api.selected.count(usage_crc), 3)

    def test_full_slots_with_external_selection_delete_only_managed_image(self):
        with TemporaryDirectory() as root, patch.dict(os.environ, {"ANKER_STATE_DIR": root}):
            api = FakeDeviceApi()
            usage, notice = b"managed usage", b"managed notice"
            usage_crc, notice_crc = crc16(usage), crc16(notice)
            api.images.update({2000 + index: bytes([index]) for index in range(5)})
            api.images.update({usage_crc: usage, notice_crc: notice})
            controller = DisplayController(Path(root) / "display")
            controller._save({"cards": {
                "usage": {"crc16": usage_crc, "sha256": hashlib.sha256(usage).hexdigest()},
                "notification": {"crc16": notice_crc, "sha256": hashlib.sha256(notice).hexdigest()}},
                "owned": [usage_crc, notice_crc]})
            with patch("anker.display.request", api), patch("anker.display._ensure_api"):
                result = controller.publish("usage", b"new usage")
            self.assertEqual(result["action"], "uploaded")
            self.assertIn(1234, api.images)
            self.assertEqual(len(api.images), 7)
            self.assertEqual(controller._load()["fallback"], 1234)

    def test_full_slots_use_known_external_image_as_safe_handoff(self):
        with TemporaryDirectory() as root, patch.dict(os.environ, {"ANKER_STATE_DIR": root}):
            api = FakeDeviceApi()
            usage = b"managed usage"
            usage_crc = crc16(usage)
            api.images.update({2000 + index: bytes([index]) for index in range(6)})
            api.images[usage_crc] = usage
            api.current = usage_crc
            controller = DisplayController(Path(root) / "display")
            controller._save({"cards": {
                "usage": {"crc16": usage_crc, "sha256": hashlib.sha256(usage).hexdigest()}},
                "owned": [usage_crc], "fallback": 1234})
            with patch("anker.display.request", api), patch("anker.display._ensure_api"):
                for page in range(2):
                    result = controller.publish("notification", f"page {page}".encode())
                    self.assertEqual(result["action"], "uploaded")
                    self.assertEqual(len(api.images), 8)
                    self.assertIn(1234, api.images)
            self.assertEqual(api.selected.count(1234), 2)

    def test_device_refusing_seventh_slot_learns_capacity_and_reuses_one_slot(self):
        with TemporaryDirectory() as root, patch.dict(os.environ, {"ANKER_STATE_DIR": root}):
            api = FakeDeviceApi()
            api.max_upload_count = 7
            usage = b"managed usage"
            usage_crc = crc16(usage)
            api.images.update({2000 + index: bytes([index]) for index in range(5)})
            api.images[usage_crc] = usage
            api.current = usage_crc
            controller = DisplayController(Path(root) / "display")
            controller._save({"cards": {
                "usage": {"crc16": usage_crc, "sha256": hashlib.sha256(usage).hexdigest()}},
                "owned": [usage_crc], "fallback": 1234})
            with patch("anker.display.request", api), patch("anker.display._ensure_api"):
                for page in range(3):
                    result = controller.publish("notification", f"page {page}".encode())
                    self.assertEqual(result["action"], "uploaded")
                    self.assertEqual(len(api.images), 7)
                    self.assertIn(1234, api.images)
            self.assertEqual(controller._load()["upload_limit"], 7)
            self.assertEqual(api.selected.count(1234), 3)

    def test_full_slots_never_delete_unknown_images(self):
        with TemporaryDirectory() as root, patch.dict(os.environ, {"ANKER_STATE_DIR": root}):
            api = FakeDeviceApi()
            api.images.update({2000 + index: bytes([index]) for index in range(7)})
            controller = DisplayController(Path(root) / "display")
            with patch("anker.display.request", api), patch("anker.display._ensure_api"):
                with self.assertRaisesRegex(RuntimeError, "no managed image"):
                    controller.publish("usage", b"new usage")
            self.assertEqual(len(api.images), 8)
            self.assertEqual(api.current, 1234)

    def test_missing_managed_image_is_removed_from_manifest(self):
        with TemporaryDirectory() as root, patch.dict(os.environ, {"ANKER_STATE_DIR": root}):
            api = FakeDeviceApi()
            controller = DisplayController(Path(root) / "display")
            controller._save({"cards": {}, "owned": [62942]})
            with patch("anker.display.request", api):
                controller._cleanup(controller._load())
            self.assertEqual(controller._load()["owned"], [])
            self.assertEqual(api.current, 1234)

    def test_interrupted_upload_recovers_without_losing_fallback_or_leaking_slots(self):
        with TemporaryDirectory() as root, patch.dict(os.environ, {"ANKER_STATE_DIR": root}):
            api = FakeDeviceApi()
            api.max_upload_count = 7
            api.images.update({2000 + index: bytes([index]) for index in range(5)})
            directory = Path(root) / "display"
            controller = DisplayController(directory)
            with patch("anker.display.request", api), patch("anker.display._ensure_api"):
                controller.publish("usage", b"initial quota")

            def dropped_reply(method, route, data=None, content_type="application/json"):
                result = api(method, route, data, content_type)
                if (method, route) == ("PUT", "/v1/screensaver/image"):
                    raise TimeoutError("Reply lost after the device wrote the image")
                return result

            with patch("anker.display.request", dropped_reply), patch("anker.display._ensure_api"):
                with self.assertRaises(TimeoutError):
                    controller.publish("notification", b"transient notice")

            # On restart the notification may already have expired and quota may have changed.
            controller = DisplayController(directory)
            with patch("anker.display.request", api), patch("anker.display._ensure_api"):
                result = controller.publish("usage", b"latest quota")
                controller.retire_notification()
            self.assertEqual(result["action"], "uploaded")
            self.assertEqual(len(api.images), 7)
            self.assertEqual(api.images[1234], b"original photo")
            self.assertNotIn(crc16(b"transient notice"), api.images)
            state = controller._load()
            self.assertEqual(state["fallback"], 1234)
            self.assertEqual(state["owned"], [crc16(b"latest quota")])
            self.assertNotIn("pending_upload", state)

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

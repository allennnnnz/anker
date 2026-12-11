import unittest

from anker.protocol import device_jpeg
from anker.usage import normalize_openusage
from anker.usage_renderer import render, render_jpeg


class UsageCardTests(unittest.TestCase):
    def setUp(self):
        self.source = {
            "schema": "openusage.limits.v1",
            "providers": {
                "codex": {"fetchedAt": "2026-12-11T10:00:00Z", "stale": False,
                          "resources": {"session": {"kind": "consumption", "unit": "percent", "used": 42, "resetsAt": "2026-12-11T15:00:00Z"},
                                        "weekly": {"kind": "consumption", "unit": "percent", "used": 8}}},
                "claude": {"fetchedAt": "2026-12-11T10:00:00Z", "stale": False,
                           "resources": {"session": {"kind": "consumption", "unit": "percent", "used": 0},
                                         "weekly": {"kind": "consumption", "unit": "percent", "used": 50}}},
            },
        }

    def test_four_quota_windows_and_real_zero(self):
        snapshot = normalize_openusage(self.source)
        self.assertEqual(snapshot["providers"]["codex"]["session"]["remainingPercent"], 58)
        self.assertEqual(snapshot["providers"]["codex"]["weekly"]["remainingPercent"], 92)
        self.assertEqual(snapshot["providers"]["claude"]["session"]["remainingPercent"], 100)
        self.assertEqual(snapshot["providers"]["claude"]["weekly"]["remainingPercent"], 50)
        self.assertEqual(set(snapshot["providers"]["codex"]), {"fetchedAt", "stale", "session", "weekly"})
        self.assertEqual(render(snapshot).size, (320, 240))
        self.assertEqual(device_jpeg(render_jpeg(snapshot)), render_jpeg(snapshot))

    def test_missing_quota_is_not_zero(self):
        del self.source["providers"]["claude"]["resources"]["weekly"]
        snapshot = normalize_openusage(self.source)
        self.assertIsNone(snapshot["providers"]["claude"]["weekly"])
        self.assertNotEqual(render_jpeg(snapshot), render_jpeg(normalize_openusage({
            **self.source,
            "providers": {**self.source["providers"], "claude": {
                **self.source["providers"]["claude"], "resources": {
                    **self.source["providers"]["claude"]["resources"],
                    "weekly": {"kind": "consumption", "unit": "percent", "used": 0},
                },
            }},
        })))

    def test_multiple_accounts_need_explicit_selection(self):
        self.source["providers"]["codex@second"] = self.source["providers"]["codex"]
        with self.assertRaisesRegex(ValueError, "multiple codex accounts"):
            normalize_openusage(self.source)

    def test_uses_provider_remaining_when_reported(self):
        self.source["providers"]["codex"]["resources"]["session"]["remaining"] = 57.5
        snapshot = normalize_openusage(self.source)
        self.assertEqual(snapshot["providers"]["codex"]["session"]["remainingPercent"], 57.5)


if __name__ == "__main__":
    unittest.main()

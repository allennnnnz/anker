import unittest

from anker.codexbar import normalize_codexbar


class CodexBarTests(unittest.TestCase):
    def setUp(self):
        self.data = [
            {"provider": "codex", "usage": {"updatedAt": "2026-12-11T10:00:00Z",
                "primary": {"usedPercent": 38, "windowMinutes": 300},
                "secondary": {"usedPercent": 47, "windowMinutes": 10080}}},
            {"provider": "claude", "usage": {"updatedAt": "2026-12-11T10:00:00Z",
                "primary": {"usedPercent": 18, "windowMinutes": 300},
                "secondary": {"usedPercent": 53, "windowMinutes": 10080}}},
        ]

    def test_window_cadence_and_remaining_percent(self):
        result = normalize_codexbar(self.data)["providers"]
        self.assertEqual(result["codex"]["session"]["remainingPercent"], 62)
        self.assertEqual(result["codex"]["weekly"]["remainingPercent"], 53)
        self.assertEqual(result["claude"]["session"]["remainingPercent"], 82)
        self.assertEqual(result["claude"]["weekly"]["remainingPercent"], 47)

    def test_missing_window_fails_instead_of_showing_false_zero(self):
        del self.data[0]["usage"]["secondary"]
        with self.assertRaisesRegex(ValueError, "verified session or weekly"):
            normalize_codexbar(self.data)

    def test_unknown_cadence_is_not_mislabelled(self):
        self.data[1]["usage"]["secondary"]["windowMinutes"] = 1440
        with self.assertRaisesRegex(ValueError, "verified session or weekly"):
            normalize_codexbar(self.data)


if __name__ == "__main__":
    unittest.main()

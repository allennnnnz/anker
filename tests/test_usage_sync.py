from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

from anker.protocol import crc16
from anker.usage_card import sync_once


class FakeApi:
    def __init__(self):
        self.current = 1234
        self.images = {1234: b"user photo"}
        self.uploads = 0
        self.deleted = []

    def __call__(self, method, route, data=None, content_type="application/json"):
        if (method, route) == ("GET", "/v1/screensaver"):
            return {"current": {"crc16": self.current}}
        if (method, route) == ("GET", "/v1/screensaver/image"):
            return self.images[self.current]
        if (method, route) == ("PUT", "/v1/screensaver/image"):
            checksum = crc16(data)
            self.images[checksum] = data
            self.current = checksum
            self.uploads += 1
            return {"verified": True, "crc16": checksum}
        if (method, route) == ("DELETE", "/v1/screensaver/image"):
            checksum = data["crc16"]
            if checksum == self.current:
                raise AssertionError("selected image deleted")
            del self.images[checksum]
            self.deleted.append(checksum)
            return {"deleted": checksum}
        raise AssertionError((method, route))


class UsageSyncTests(unittest.TestCase):
    def snapshot(self, percent):
        value = lambda n: {"remainingPercent": n, "resetsAt": None}
        return {"schema": "anker.usage-card.v1", "providers": {
            "codex": {"stale": False, "fetchedAt": None,
                      "session": value(percent), "weekly": value(53)},
            "claude": {"stale": False, "fetchedAt": None,
                       "session": value(82), "weekly": value(47)},
        }}

    def test_updates_only_on_change_and_deletes_only_own_previous_card(self):
        api = FakeApi()
        with TemporaryDirectory() as root, patch("anker.usage_card.request", api):
            directory = Path(root)
            first = sync_once(directory, self.snapshot(62))
            self.assertEqual(first["action"], "uploaded")
            first_crc = api.current
            self.assertIn(1234, api.images)
            self.assertEqual(sync_once(directory, self.snapshot(62))["action"], "unchanged")
            self.assertEqual(api.uploads, 1)
            second = sync_once(directory, self.snapshot(61))
            self.assertEqual(second["action"], "uploaded")
            self.assertEqual(api.uploads, 2)
            self.assertEqual(api.deleted, [first_crc])
            self.assertIn(1234, api.images)
            self.assertNotEqual(api.current, first_crc)


if __name__ == "__main__":
    unittest.main()

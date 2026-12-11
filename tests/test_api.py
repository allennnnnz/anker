import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest

from anker.api import make_server


class FakeService:
    def __init__(self):
        self.calls = 0

    def status(self):
        self.calls += 1
        return {"port": "test-device"}

    def enable(self, value):
        self.calls += 1
        return {"enabled": value}

    def delete_image(self, checksum):
        self.calls += 1
        return {"deleted": checksum}


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.service = FakeService()
        cls.server = make_server(0, Path(cls.directory.name), cls.service)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)
        cls.directory.cleanup()

    def setUp(self):
        self.service.calls = 0

    def call(self, method, route, body=None, auth=True, origin=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=2)
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = "Bearer " + self.server.api_token
        if origin:
            headers["Origin"] = origin
        connection.request(method, route, body, headers)
        response = connection.getresponse()
        result = response.status, json.loads(response.read())
        connection.close()
        return result

    def test_unauthenticated_request_never_touches_device(self):
        code, _ = self.call("GET", "/v1/device", auth=False)
        self.assertEqual(code, 401)
        self.assertEqual(self.service.calls, 0)

    def test_browser_origin_rejected_before_device_access(self):
        code, _ = self.call("GET", "/v1/device", origin="https://example.com")
        self.assertEqual(code, 403)
        self.assertEqual(self.service.calls, 0)

    def test_invalid_switch_value_rejected_before_device_access(self):
        code, _ = self.call("PUT", "/v1/screensaver/enabled", b'{"enabled":"false"}')
        self.assertEqual(code, 400)
        self.assertEqual(self.service.calls, 0)

    def test_authenticated_device_status(self):
        code, result = self.call("GET", "/v1/device")
        self.assertEqual(code, 200)
        self.assertEqual(result, {"port": "test-device"})
        self.assertEqual(self.service.calls, 1)

    def test_delete_requires_valid_crc_and_authentication(self):
        code, _ = self.call("DELETE", "/v1/screensaver/image", b'{"crc16":12}', auth=False)
        self.assertEqual(code, 401)
        code, _ = self.call("DELETE", "/v1/screensaver/image", b'{"crc16":0}')
        self.assertEqual(code, 400)
        self.assertEqual(self.service.calls, 0)
        code, result = self.call("DELETE", "/v1/screensaver/image", b'{"crc16":12}')
        self.assertEqual((code, result), (200, {"deleted": 12}))
        self.assertEqual(self.service.calls, 1)


if __name__ == "__main__":
    unittest.main()

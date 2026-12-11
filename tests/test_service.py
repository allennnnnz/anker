from contextlib import contextmanager
from pathlib import Path
import unittest

from anker.service import DeviceBusy, DeviceService, DeviceVerificationError

IMAGE = (Path(__file__).parent / "fixtures/screen-test.jpg").read_bytes()


class FakeDevice:
    def __init__(self, count=2, checksum=162, returned=IMAGE):
        self.count = count
        self.checksum = checksum
        self.returned = returned
        self.uploads = []
        self.selections = []

    def probe(self):
        return {"current": self.current(), "carousel": {"count": self.count}}

    def current(self):
        return {"slot": 1, "crc16": self.checksum}

    def read_image(self):
        return self.returned

    def upload(self, image):
        self.uploads.append(image)

    def select(self, checksum):
        self.selections.append(checksum)
        self.checksum = checksum


def service_for(device):
    @contextmanager
    def connector():
        yield device
    return DeviceService(connector)


class ServiceTests(unittest.TestCase):
    def test_identical_image_at_capacity_is_not_written(self):
        device = FakeDevice(count=8)
        result = service_for(device).put_image(IMAGE)
        self.assertTrue(result["verified"])
        self.assertEqual(device.uploads, [])
        self.assertEqual(device.selections, [])

    def test_full_slots_rejected_without_changing_originals(self):
        device = FakeDevice(count=8, checksum=45434)
        with self.assertRaises(DeviceBusy):
            service_for(device).put_image(IMAGE)
        self.assertEqual(device.uploads, [])
        self.assertEqual(device.selections, [])

    def test_readback_mismatch_never_reports_success(self):
        device = FakeDevice(returned=b"corrupt")
        with self.assertRaisesRegex(DeviceVerificationError, "readback"):
            service_for(device).put_image(IMAGE)

    def test_free_slot_upload_select_and_readback(self):
        device = FakeDevice(checksum=45434)
        result = service_for(device).put_image(IMAGE)
        self.assertTrue(result["verified"])
        self.assertEqual(device.uploads, [IMAGE])
        self.assertEqual(device.selections, [162])


if __name__ == "__main__":
    unittest.main()

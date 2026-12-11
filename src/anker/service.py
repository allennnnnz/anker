"""Serialize transactions and enforce image-slot and readback rules."""
from contextlib import contextmanager
import hashlib
import threading

from .device import connect
from .protocol import crc16, device_jpeg


class DeviceBusy(RuntimeError):
    pass


class DeviceVerificationError(RuntimeError):
    pass


class DeviceService:
    def __init__(self, connector=connect):
        self.connector = connector
        self.lock = threading.Lock()

    @contextmanager
    def transaction(self):
        if not self.lock.acquire(timeout=5):
            raise DeviceBusy("Another device transaction is running")
        try:
            with self.connector() as device:
                yield device
        finally:
            self.lock.release()

    def status(self):
        with self.transaction() as device:
            return device.probe()

    def image(self):
        with self.transaction() as device:
            return device.read_image()

    def enable(self, enabled):
        with self.transaction() as device:
            device.enable(enabled)
            return {"enabled": enabled}

    def select(self, checksum):
        with self.transaction() as device:
            device.select(checksum)
            return device.current()

    def delete_image(self, checksum):
        with self.transaction() as device:
            device.delete(checksum)
            return {"deleted": checksum, "current": device.current()}

    def put_image(self, raw):
        payload = device_jpeg(raw)
        checksum = crc16(payload)
        if checksum == 0:
            raise ValueError("Reserved CRC; re-encode the image")
        with self.transaction() as device:
            info = device.probe()
            if info["current"]["crc16"] != checksum:
                if info["carousel"]["count"] >= 8:
                    raise DeviceBusy("All 8 image slots are occupied; originals were retained")
                device.upload(payload)
                device.select(checksum)
            returned = device.read_image()
            if returned != payload:
                raise DeviceVerificationError("Device image readback did not match")
            return {
                "verified": True,
                "crc16": checksum,
                "imageBytes": len(payload),
                "sha256": hashlib.sha256(returned).hexdigest(),
                "current": device.current(),
            }

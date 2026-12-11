from pathlib import Path
import unittest

from anker.protocol import crc16, device_jpeg, upload_info
from anker.device import Device
from anker.transport import SerialTransport

FIXTURE = Path(__file__).parent / "fixtures/screen-test.jpg"


class FakeSerial:
    def __init__(self, chunks=()):
        self.chunks = list(chunks)
        self.writes = []

    @property
    def in_waiting(self):
        return len(self.chunks[0]) if self.chunks else 0

    def read(self, size):
        return self.chunks.pop(0) if self.chunks else b""

    def write(self, data):
        self.writes.append(data)
        return len(data)

    def flush(self):
        pass


def transport(chunks=()):
    result = SerialTransport.__new__(SerialTransport)
    result.serial = FakeSerial(chunks)
    result.buffer = bytearray()
    return result


class ProtocolTests(unittest.TestCase):
    def test_hardware_fixture_checksum_and_packet(self):
        image = FIXTURE.read_bytes()
        self.assertEqual(len(image), 19711)
        self.assertEqual(crc16(image), 162)
        self.assertEqual(device_jpeg(image), image)
        self.assertEqual(
            upload_info(image).hex(),
            "0220a101ffa2050300004cffa3020100a403020037a5050300000167a60200a2",
        )

    def test_truncated_jpeg_rejected(self):
        image = FIXTURE.read_bytes()
        for value in (b"", image[:-2], b"\xff\xd8\xff\xc0\xff\xff\xff\xd9"):
            with self.subTest(value=value[:12]):
                with self.assertRaises(ValueError):
                    device_jpeg(value)

    def test_empty_or_oversized_upload_rejected(self):
        for value in (b"", bytes(65521)):
            with self.assertRaises(ValueError):
                upload_info(value)

    def test_response_split_and_following_frame_retained(self):
        connection = transport([b"noise\x0a", b"\x18\x01\x00\xa2\x0a\x20\x00"])
        self.assertEqual(connection.receive(b"\x0a\x18", 5), b"\x0a\x18\x01\x00\xa2")
        self.assertEqual(connection.receive(b"\x0a\x20", 3), b"\x0a\x20\x00")

    def test_firmware_and_reset_commands_rejected_before_write(self):
        connection = transport()
        for value in (bytes([2, 96]), bytes([2, 163]), bytes([3, 10]), bytes([2, 41])):
            with self.assertRaises(ValueError):
                connection.send(value)
        self.assertEqual(connection.serial.writes, [])

    def test_delete_refuses_current_image_and_uses_crc_command(self):
        connection = transport([b"\x0a\x1a\x00"])
        device = Device(connection)
        device.current = lambda: {"crc16": 123}
        with self.assertRaisesRegex(RuntimeError, "selected"):
            device.delete(123)
        self.assertEqual(connection.serial.writes, [])
        device.delete(456)
        self.assertEqual(connection.serial.writes, [b"\x02\x1a\x01\xc8"])


if __name__ == "__main__":
    unittest.main()

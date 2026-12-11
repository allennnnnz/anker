"""Typed A210C device commands shared by the SDK and HTTP service."""
from contextlib import contextmanager
import math
import struct
import time
from .protocol import crc16, upload_info
from .relay import RelayLease
from .transport import SerialTransport


class Device:
    def __init__(self, transport=None):
        self.transport = transport if transport is not None else SerialTransport()

    @property
    def port(self):
        return self.transport.port

    def close(self):
        self.transport.close()

    def send(self, data):
        self.transport.send(data)

    def receive(self, prefix, length, timeout=5):
        return self.transport.receive(prefix, length, timeout)

    def query(self, command, length):
        self.send(bytes([2, command]))
        return self.receive(bytes([10, command]), length)

    def current(self):
        r = self.query(24, 5)
        return {'slot': r[2], 'crc16': int.from_bytes(r[3:5], 'big')}

    def probe(self):
        v = self.query(48, 18)
        s = self.query(22, 7)
        c = self.query(28, 8)
        return {
            'port': self.port,
            'mcuVersion': v[2:10].decode('ascii').strip('\0 '),
            'uiVersion': v[10:18].decode('ascii').strip('\0 '),
            'screen': {'brightness': s[2], 'lockTime': s[3], 'language': s[4], 'screensaverOn': s[5] == 1},
            'current': self.current(),
            'carousel': {'enabled': c[2] == 1, 'count': c[3], 'slot': c[4], 'bitmap': c[5], 'intervalSeconds': int.from_bytes(c[6:8], 'big')},
        }

    def read_image(self):
        self.send(bytes([3, 101]) + bytes(62))
        r = self.receive(b'\x0b\x65', 3)
        if r[2] != 0:
            raise RuntimeError(f'Screensaver read handshake status {r[2]}')
        self.send(bytes([2, 101]) + bytes(62))
        r = self.receive(b'\x0a\x65', 11, 8)
        if r[2] == 1:
            return b''
        if r[2] != 0:
            raise RuntimeError(f'Screensaver image info status {r[2]}')
        size, packets = struct.unpack('>II', r[3:11])
        if size > 65520 or packets != math.ceil(size/57):
            raise RuntimeError('Unexpected screensaver image size')
        parts = []
        for seq in range(packets):
            request = bytes([2, 101, 1]) + struct.pack('>I', seq)
            self.send(request + bytes(64-len(request)))
            r = self.receive(b'\x0a\x65', 7 + min(57, size-seq*57), 8)
            if r[2] or int.from_bytes(r[3:7], 'big') != seq:
                raise RuntimeError(f'Screensaver read sequence {seq} failed')
            parts.append(r[7:])
        return b''.join(parts)

    def upload(self, image):
        info = upload_info(image)
        checksum = crc16(image)
        packets = math.ceil(len(image)/55)
        self.send(info)
        r = self.receive(b'\x0a\x20',3,60)
        if r[2] != 0:
            raise RuntimeError(f'Device declined image upload: {r[2]}')
        for seq in range(packets):
            self.send(bytes([2,33])+struct.pack('>I',seq)+image[55*seq:55*(seq+1)])
        r = self.receive(b'\x0a\x21',13,60)
        if r[2] != 16:
            raise RuntimeError(f'Device image completion status: {r[2]}')
        return checksum, r.hex()

    def select(self, checksum):
        self.send(bytes([2,25])+struct.pack('>H',checksum))
        time.sleep(.3)
        if self.current()['crc16'] != checksum:
            raise RuntimeError('Selected screensaver CRC did not match')

    def delete(self, checksum):
        """Remove one image by CRC; never erases all screensaver images."""
        if not 0 < checksum <= 0xffff:
            raise ValueError('A nonzero CRC16 is required')
        if self.current()['crc16'] == checksum:
            raise RuntimeError('Refusing to delete the selected screensaver')
        self.send(bytes([2,26])+struct.pack('>H',checksum))
        response = self.receive(b'\x0a\x1a', 3, 5)
        if response[2] != 0:
            raise RuntimeError(f'Screensaver delete status: {response[2]}')

    def enable(self, value):
        self.send(bytes([2,31,int(value)]))
        time.sleep(.1)
        if (self.query(22,7)[5] == 1) != value:
            raise RuntimeError('Screensaver switch did not match')

@contextmanager
def connect():
    with RelayLease():
        device = Device()
        try:
            yield device
        finally:
            device.close()

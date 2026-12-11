"""POSIX USB CDC transport for the Anker A210C."""
import sys
import subprocess
import time
import serial
from serial.tools import list_ports


class SerialTransport:
    def __init__(self):
        prefixes = ('/dev/cu.',) if sys.platform == 'darwin' else ('/dev/ttyACM', '/dev/ttyUSB')
        ports = [p.device for p in list_ports.comports()
                 if p.vid == 0x291a and p.pid == 0x010c and p.device.startswith(prefixes)]
        if len(ports) != 1:
            raise RuntimeError(f'Expected one A210C, found {len(ports)}')
        self.port = ports[0]
        if sys.platform == 'darwin':
            owners = subprocess.run(['lsof', '-nP', self.port], capture_output=True, text=True)
            if owners.stdout.strip():
                raise RuntimeError('A210C serial port remains in use; no connection was forced.')
        self.serial = serial.Serial(self.port, 115200, timeout=.1, write_timeout=5, exclusive=True)
        self.serial.reset_input_buffer()
        self.buffer = bytearray()

    def close(self):
        self.serial.close()

    def send(self, data):
        # Explicit allowlist: query, screensaver upload/select/switch/delete/readback.
        if tuple(data[:2]) not in {(2,48), (2,22), (2,24), (2,28), (2,32), (2,33), (2,25), (2,31), (2,26), (3,101), (2,101)}:
            raise ValueError('Command is outside the screensaver proof-of-concept allowlist')
        if self.serial.write(data) != len(data):
            raise OSError('Incomplete serial write')
        self.serial.flush()

    def receive(self, prefix, length, timeout=5):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            pos = self.buffer.find(prefix)
            if pos >= 0 and len(self.buffer) >= pos + length:
                frame = bytes(self.buffer[pos:pos+length])
                del self.buffer[:pos+length]
                return frame
            self.buffer.extend(self.serial.read(max(1, self.serial.in_waiting)))
        raise TimeoutError(f'No complete response {prefix.hex()} ({length} bytes)')

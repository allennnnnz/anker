"""JPEG encoding and packet fields observed in ADM and verified on A210C."""
import binascii
import math
import struct

MAX_IMAGE_BYTES = 65520
UPLOAD_CHUNK_BYTES = 55
READ_CHUNK_BYTES = 57


def crc16(data):
    return binascii.crc_hqx(data, 0xffff)


def device_jpeg(data):
    """Validate a 320x240 baseline JPEG and emit the device's segment order."""
    if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
        raise ValueError("A complete JPEG is required")
    tables, huffman, sof, scan = [], [], None, None
    offset = 2
    while offset < len(data) - 1:
        if offset + 4 > len(data) or data[offset] != 0xff:
            raise ValueError("Invalid JPEG marker")
        marker = data[offset + 1]
        length = int.from_bytes(data[offset + 2:offset + 4], "big")
        if length < 2 or offset + 2 + length > len(data):
            raise ValueError("Truncated JPEG segment")
        if marker == 0xda:
            scan = data[offset:]
            break
        segment = data[offset:offset + 2 + length]
        if marker == 0xc0:
            if sof is not None or len(segment) < 13:
                raise ValueError("Invalid baseline JPEG frame")
            height, width = struct.unpack(">HH", segment[5:9])
            if (width, height) != (320, 240) or segment[4] != 8 or segment[9] != 3:
                raise ValueError("Use a 320x240 RGB baseline JPEG")
            sof = segment
        elif marker == 0xc2:
            raise ValueError("Progressive JPEG is unsupported")
        elif marker == 0xdb:
            tables.append(segment)
        elif marker == 0xc4:
            huffman.append(segment)
        offset += 2 + length
    if not sof or not scan or not tables or not huffman:
        raise ValueError("Baseline JPEG tables and scan are required")
    result = b"\xff\xd8" + sof + b"".join(tables) + b"".join(huffman) + scan
    if len(result) > MAX_IMAGE_BYTES:
        raise ValueError("JPEG exceeds A210C screensaver limit")
    return result


def upload_info(image):
    if not 0 < len(image) <= MAX_IMAGE_BYTES:
        raise ValueError("Invalid screensaver image length")
    checksum = crc16(image)
    if checksum == 0:
        raise ValueError("Reserved CRC; re-encode the image")
    packets = math.ceil(len(image) / UPLOAD_CHUNK_BYTES)
    info = bytearray([2, 32, 161, 1, 255, 162, 5, 3])
    info += struct.pack(">I", len(image))
    info += bytes([163, 2, 1, 0, 164, 3, 2]) + struct.pack(">H", UPLOAD_CHUNK_BYTES)
    info += bytes([165, 5, 3]) + struct.pack(">I", packets)
    info += bytes([166, 2]) + struct.pack(">H", checksum)
    return bytes(info)

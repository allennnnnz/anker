#!/usr/bin/env python3
"""A210C screensaver proof of concept. No firmware/OTA commands are used."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import struct
import time

from PIL import Image, ImageDraw, ImageFont
from anker.relay import RelayLease as Bridge
from anker import Device, crc16, device_jpeg
from anker.config import state_dir

ROOT = state_dir() / "screen-test"
ROOT.mkdir(parents=True, exist_ok=True)


def save_json(name, value):
    target = ROOT / name
    tmp = target.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2))
    tmp.replace(target)






def preview():
    im = Image.new('RGB', (320, 240), '#09121d')
    d = ImageDraw.Draw(im)
    def font(size):
        try:
            return ImageFont.truetype('/System/Library/Fonts/Supplemental/Arial Bold.ttf', size)
        except OSError:
            return ImageFont.load_default(size=size)
    d.rounded_rectangle((10, 10, 309, 229), 17, fill='#101f30', outline='#29435a', width=2)
    d.text((24, 21), 'SCREEN TEST', font=font(24), fill='#f0f7ff')
    d.text((25, 53), 'DEMO / NOT REAL USAGE', font=font(12), fill='#f6b456')
    for y, name, amount, color in [(83, 'CODEX', 35, '#69d2f0'), (145, 'CLAUDE', 62, '#e9ab88')]:
        d.text((25, y), name, font=font(17), fill='#d7e7f7')
        d.text((242, y-4), f'{amount}%', font=font(22), fill=color)
        d.rounded_rectangle((25, y+28, 294, y+38), 5, fill='#263b4e')
        d.rounded_rectangle((25, y+28, 25+int(269*amount/100), y+38), 5, fill=color)
    d.text((25, 207), 'USB IMAGE TRANSFER TEST', font=font(12), fill='#a9bfd0')
    im.save(ROOT / 'preview.png')
    output = io.BytesIO()
    im.save(output, format='JPEG', quality=90, subsampling=0, progressive=False)
    payload = device_jpeg(output.getvalue())
    (ROOT / 'test-card.jpg').write_bytes(payload)
    return payload






def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['preview','probe','upload','verify','restore'])
    args = parser.parse_args()
    if args.action == 'preview':
        data = preview()
        print(json.dumps({'imageBytes':len(data),'crc16':crc16(data)}))
        return
    with Bridge():
        dev = Device()
        try:
            before = dev.probe()
            if args.action == 'probe':
                save_json('device-probe.json', before)
                print(json.dumps(before))
                return
            if args.action == 'restore':
                original = json.loads((ROOT/'before-test.json').read_text())
                proof = json.loads((ROOT/'proof.json').read_text())
                if original['current']['crc16']:
                    dev.select(original['current']['crc16'])
                dev.enable(original['screen']['screensaverOn'])
                if proof['crc16'] != original['current']['crc16']:
                    dev.send(bytes([2,26])+struct.pack('>H',proof['crc16']))
                    reply = dev.receive(b'\x0a\x1a',3)
                    if reply[2] not in (0,1):
                        raise RuntimeError('Could not remove the test image')
                result = dev.probe()
                save_json('restored.json',result)
                print(json.dumps({'restored':True,'device':result}))
                return
            data = (ROOT/'test-card.jpg').read_bytes()
            checksum = crc16(data)
            if args.action == 'upload':
                if not (ROOT/'before-test.json').exists():
                    save_json('before-test.json',before)
                    if before['current']['crc16']:
                        backup = dev.read_image()
                        if crc16(backup) != before['current']['crc16']:
                            raise RuntimeError('Original image backup CRC did not match; stopped')
                        (ROOT/'original-screensaver.jpg').write_bytes(backup)
                if before['current']['crc16'] != checksum:
                    if before['carousel']['count'] >= 8:
                        raise RuntimeError('All image slots are occupied; no original images were removed')
                    checksum, ack = dev.upload(data)
                    save_json('upload-ack.json',{'crc16':checksum,'completionResponse':ack})
                dev.select(checksum)
                dev.enable(True)
                time.sleep(.3)
            if dev.current()['crc16'] != checksum:
                raise RuntimeError('Device has not selected the test image')
            returned = dev.read_image()
            (ROOT/'device-readback.jpg').write_bytes(returned)
            proof = {'verified':returned==data,'imageBytes':len(data),'crc16':checksum,
                     'sha256':hashlib.sha256(data).hexdigest(),
                     'readbackSha256':hashlib.sha256(returned).hexdigest(),
                     'device':dev.probe(),'testDataOnly':True}
            save_json('proof.json',proof)
            print(json.dumps(proof))
            if returned != data:
                raise RuntimeError('Readback bytes did not match the uploaded image')
        finally:
            dev.close()


if __name__ == '__main__':
    main()

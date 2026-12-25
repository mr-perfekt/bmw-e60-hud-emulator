"""Reads the HUD's programming files: Intel hex, where the last line of every block has the type 10 instead of 00."""
import hashlib
import os
import pickle
from pathlib import Path

PROGRAM, DATA = '9190879A.0pa', 'A9190881.0da'
SHA256 = {PROGRAM: '6c25532bd430bcc14c5b20b029f4f6cbf9f7b2dda34d8b7cca12bf5716815c16',
          DATA: '124cb1420719512dfa4c45fb8a85aa0c5925882396bedabc864754e992da6f41'}
FLASH_SIZE, PACKED = 0x800000, 0x800000
PACKED_HEADER = bytes.fromhex('9b5a0015')
IMAGE_AT = 0x800006         # where the unpacked display program belongs
END_OF_STREAM = 0xFFFFFFFF


class FirmwareError(Exception):
    pass


def find(folder):
    """The paths of both files in a folder, whatever the case of their names."""
    folder = Path(folder).expanduser()
    if not folder.is_dir():
        raise FirmwareError('There is no folder %s' % folder)
    there = {p.name.lower(): p for p in folder.iterdir()}
    missing = [name for name in (PROGRAM, DATA) if name.lower() not in there]
    if missing:
        raise FirmwareError('Not in %s: %s' % (folder, ', '.join(missing)))
    return [there[name.lower()] for name in (PROGRAM, DATA)]


def records(lines):
    """(address, data) of every data line."""
    base = 0
    for number, line in enumerate(lines, 1):
        if not line.startswith(':'):
            continue
        record = bytes.fromhex(line[1:].strip())
        if sum(record) & 0xFF:
            raise FirmwareError('Wrong check sum in line %d' % number)
        address, kind, data = record[1] << 8 | record[2], record[3], record[4:-1]
        if kind == 4:
            base = int.from_bytes(data, 'big') << 16
        elif kind in (0, 0x10):
            yield base + address, data


def unpack(packed):
    """An NRV2B stream with bits in single bytes, as the UCL library packs it."""
    out, at, held, left, distance = bytearray(), 0, 0, 0, 1

    def bit():
        nonlocal at, held, left
        if not left:
            held, left, at = packed[at], 8, at + 1
        left -= 1
        return held >> left & 1

    while True:
        while bit():
            out.append(packed[at])
            at += 1
        high = 1
        while True:
            high = high * 2 + bit()
            if bit():
                break
        if high != 2:
            distance = (high - 3 << 8) + packed[at]
            at += 1
            if distance == END_OF_STREAM:
                return bytes(out)
            distance += 1
        length = bit() * 2 + bit()
        if not length:
            length = 1
            while True:
                length = length * 2 + bit()
                if bit():
                    break
            length += 2
        length += 1 + (distance > 0xD00)
        start = len(out) - distance
        if start < 0:
            raise FirmwareError('The packed data is damaged')
        for n in range(length):
            out.append(out[start + n])


def load(folder, cache):
    """(flash, image): the flash from address 0 and the display program from address 0x800000."""
    paths = find(folder)
    texts = [p.read_bytes() for p in paths]
    for path, text, name in zip(paths, texts, (PROGRAM, DATA)):
        if hashlib.sha256(text).hexdigest() != SHA256[name]:
            raise FirmwareError('%s is not the version this emulator knows, or it is damaged' % path)
    kept = Path(cache) / 'firmware'
    if kept.exists():
        return pickle.loads(kept.read_bytes())
    memory = bytearray(FLASH_SIZE + 0x50000)
    for text in texts:
        for address, data in records(text.decode('latin-1').splitlines()):
            memory[address:address + len(data)] = data
    packed = bytes(memory[PACKED:])
    if not packed.startswith(PACKED_HEADER):
        raise FirmwareError('The packed display program was not found')
    image = bytes(IMAGE_AT - PACKED) + unpack(packed[len(PACKED_HEADER):])
    firmware = bytes(memory[:FLASH_SIZE]), image
    kept.parent.mkdir(parents=True, exist_ok=True)
    part = kept.with_suffix('.part')
    part.write_bytes(pickle.dumps(firmware))
    os.replace(part, kept)
    return firmware

"""What can be tested without the firmware."""
import unittest

from e60hud import flash, sci
from e60hud.car import Car, check_cruise, check_speed


class Flash(unittest.TestCase):
    def test_last_line_of_a_block_is_data(self):
        lines = [':020000040080' + '7A', ':02000000AABB' + '99', ':02000210CCDD' + '43', 'a comment', ':00000001FF']
        self.assertEqual(list(flash.records(lines)), [(0x800000, b'\xAA\xBB'), (0x800002, b'\xCC\xDD')])

    def test_wrong_check_sum(self):
        with self.assertRaises(flash.FirmwareError):
            list(flash.records([':02000000AABB00']))

    def test_unpack(self):
        p = Packer()
        for b in b'abc':
            p.literal(b)
        p.copy(3, 6)
        p.literal(ord('!'))
        p.copy(10, 10)
        p.end()
        self.assertEqual(flash.unpack(bytes(p.out)), b'abcabcabc!' * 2)

    def test_no_folder(self):
        with self.assertRaises(flash.FirmwareError):
            flash.find('/no/such/folder')


class Packer:
    """The other way round: just enough of NRV2B for a test."""

    def __init__(self):
        self.out, self.at, self.left = bytearray(), 0, 0

    def bit(self, value):
        if not self.left:
            self.at, self.left = len(self.out), 8
            self.out.append(0)
        self.left -= 1
        self.out[self.at] |= value << self.left

    def number(self, value):
        """The bits below the highest, each followed by whether it is the last."""
        for n in reversed(range(value.bit_length() - 1)):
            self.bit(value >> n & 1)
            self.bit(n == 0)

    def literal(self, value):
        self.bit(1)
        self.out.append(value)

    def distance(self, value):
        self.bit(0)
        self.number((value >> 8) + 3)
        self.out.append(value & 0xFF)

    def copy(self, distance, length):
        self.distance(distance - 1)
        length -= 1
        short = length if length < 4 else 0
        self.bit(short >> 1)
        self.bit(short & 1)
        if not short:
            self.number(length - 2)

    def end(self):
        self.distance(flash.END_OF_STREAM)


class Checks(unittest.TestCase):
    def test_serial_line(self):
        self.assertEqual(sci.check(bytes((1, 4, 0x20, 0x25))), 0)

    def test_speed(self):
        self.assertEqual(check_speed(0x1B4, bytes(7)), 0xB5)

    def test_cruise(self):
        self.assertEqual(check_cruise(0x193, bytes(8)), 0x94 // 16 + 0x94 % 16)


if __name__ == '__main__':
    unittest.main()

"""What can be tested without the firmware."""
import unittest

from e60hud import flash, sci
from e60hud.car import Car, check_cruise, check_speed
from e60hud.navigation import KINDS, SHAPES, Route, distance_text, rounded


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


class Navigation(unittest.TestCase):
    def test_every_manoeuvre_can_be_drawn(self):
        """The HUD takes 40 shapes and shows 100 x 100 points."""
        route, seen = Route(1), set()
        for _ in range(300):
            route.next()
            seen.add(route.kind)
            self.assertLessEqual(len(route.shapes), SHAPES)
            for shape in route.shapes:
                for x, y in shape if isinstance(shape, list) else [shape[:2]]:
                    self.assertTrue(0 <= x < 100 and 0 <= y < 100, (route.kind, x, y))
        self.assertEqual(seen, set(KINDS))

    def test_the_arrow_turns_on_the_way(self):
        route = Route(1)
        route.kinds, seen = ('direction',), set()
        for _ in range(2000):
            route.drive(5)
            seen.add(route.bearing)
            for corners in route.shapes:
                self.assertTrue(all(0 <= round(x) < 100 and 0 <= round(y) < 100 for x, y in corners), route.bearing)
        self.assertGreater(len(seen), 8)

    def test_distance(self):
        texts = [distance_text(*of) for of in ((950, False), (1000, False), (200, True), (1600, True))]
        self.assertEqual(texts, ['950 m', '1.0 km', '220 yd', '1.0 mi'])
        self.assertEqual([rounded(left) for left in (0.5, 291, 301, 1010)], [10, 300, 350, 1050])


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

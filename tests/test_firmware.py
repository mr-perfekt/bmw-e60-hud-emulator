"""The HUD's firmware itself. Needs its files: E60_HUD_FIRMWARE, or the folder the window was last started with."""
import os
import time
import unittest

from e60hud import coding, faults, flash
from e60hud.__main__ import CACHE, REMEMBERED
from e60hud.car import CHECK_CONTROL, CRUISE, LANE_WARNING, M_VIEW, NAVIGATION, SPEED
from e60hud.process import DARK, RESET_ASKED, SERVICE_MENU, Hud
from e60hud.snapshot import before_coding

FOLDER = os.environ.get('E60_HUD_FIRMWARE') or (REMEMBERED.read_text(encoding='utf-8') if REMEMBERED.exists() else None)
LETTER, FAULT, SET_SPEED, BAR = 0x403AD4, 0x441FFE, 0x403A9F, 0x403AE6
LOCK, UNLOCKING, RESET = 0x400B9C, 0xA2, 0xAD         # the lock of the service menu, and the states of two items
GREEN, YELLOW, RED = b'\x00\xFF\x00', b'\xFF\xFF\x00', b'\xFF\x00\x00'


@unittest.skipUnless(FOLDER, 'no firmware')
class Firmware(unittest.TestCase):
    def setUp(self):
        self.core, self.car = before_coding(flash.load(FOLDER, CACHE), CACHE)
        coding.write_all(self.core)
        self.car.speed = 50

    def tearDown(self):
        self.assertEqual(self.core.exceptions, [])
        self.assertEqual(self.core.display.unknown, set())

    def points(self, left, top, right, bottom):
        """The lit points of a part of the picture, as on the glass."""
        picture = self.core.display.screen(True)
        rows = (picture[3 * (360 * y + left):3 * (360 * y + right)] for y in range(top, bottom))
        return [row[i:i + 3] for row in rows for i in range(0, len(row), 3) if any(row[i:i + 3])]

    def test_m_view(self):
        self.car.contents, self.car.gear = SPEED | M_VIEW, '3'
        self.car.run(3500)
        self.assertEqual(self.core.r8(LETTER), ord('3'))
        self.assertTrue(self.points(60, 20, 300, 60))
        low = self.core.r16(BAR)
        self.car.rpm = 6000
        self.car.run(1500)
        self.assertLess(self.core.r16(BAR), low)
        for gear, letter in (('R', 'R'), ('N', 'N'), ('P', ' '), ('7', '7')):
            self.car.gear = gear
            self.car.run(300)
            self.assertEqual(self.core.r8(LETTER), ord(letter), gear)

    def test_menu(self):
        self.car.contents = CHECK_CONTROL
        self.car.run(4000)
        self.assertFalse(self.points(0, 0, 360, 180))
        self.assertEqual(self.car.reported[3], CHECK_CONTROL)
        self.car.contents = SPEED
        self.car.run(1000)
        self.assertTrue(self.points(0, 120, 180, 180))

    def test_check_control(self):
        self.car.contents = SPEED | CHECK_CONTROL
        self.car.run(3500)
        english = dict(faults.known(self.core))
        self.assertGreater(len(english), 250)
        self.assertFalse(self.points(0, 0, 360, 90))
        self.car.faults = [27]
        self.car.run(1000)
        self.assertEqual(self.core.r16(FAULT), 27)
        self.assertTrue(self.points(0, 0, 360, 90))
        self.car.language = 'German'
        self.car.faults = []
        self.car.run(1500)
        self.assertFalse(self.points(0, 0, 360, 90))
        self.assertNotEqual(dict(faults.known(self.core))[27], english[27])

    def test_messages_in_turn(self):
        """And they stay longer than the 15 seconds after which the HUD forgets one."""
        self.car.contents, self.car.faults = SPEED | CHECK_CONTROL, [27, 30, 71]
        self.car.run(4000)
        seen = []
        for _ in range(20):
            self.car.run(1000)
            self.assertTrue(self.points(0, 0, 360, 90))
            seen.append(self.core.r16(FAULT))
        self.assertEqual(set(seen), {27, 30, 71})
        self.car.faults = [30]
        self.car.run(500)
        self.assertEqual({self.core.r16(FAULT) for _ in range(18) if not self.car.run(1000)}, {30})
        self.assertTrue(self.points(0, 0, 360, 90))

    def test_cruise_control_and_turn_signals(self):
        self.car.contents, self.car.cruise, self.car.set_speed = SPEED | CRUISE, 'interrupted', 120
        self.car.run(3500)
        self.assertEqual(self.core.r8(SET_SPEED), 120)
        self.assertTrue(self.points(190, 110, 260, 180))
        self.assertNotIn(GREEN, self.points(120, 100, 180, 140))
        self.car.turn = 'left'
        self.car.run(200)
        self.assertIn(GREEN, self.points(126, 100, 149, 140))
        self.assertNotIn(GREEN, self.points(152, 100, 180, 140))
        self.car.turn, self.car.cruise = 'off', 'off'
        self.car.run(2000)
        self.assertFalse(self.points(120, 100, 260, 140))

    def test_active_cruise_control(self):
        self.car.contents, self.car.cruise, self.car.distance = SPEED | CRUISE, 'active', '1'
        self.car.run(3500)
        self.assertIn(GREEN, self.points(190, 110, 260, 180))
        car, bars = (280, 98, 335, 131), (262, 135, 355, 180)
        self.assertFalse(self.points(*car))
        few = len(self.points(*bars))
        self.car.distance, self.car.ahead = '4', 'yellow'
        self.car.run(700)
        self.assertGreater(len(self.points(*bars)), few)
        self.assertIn(YELLOW, self.points(*car))
        self.car.ahead = 'red'
        self.car.run(700)
        self.assertIn(RED, self.points(*car))
        self.car.contents = SPEED
        self.car.run(700)
        self.assertFalse(self.points(190, 90, 360, 180))

    def test_lane_departure(self):
        left, right = (255, 130, 285, 147), (330, 130, 360, 147)
        self.car.contents, self.car.lanes = SPEED | LANE_WARNING, 'on'
        self.car.run(4000)
        lines = {side: len(self.points(*side)) for side in (left, right)}
        self.assertTrue(self.points(255, 147, 360, 180))
        for lanes, more in (('left', {left}), ('right', {right}), ('both', {left, right})):
            self.car.lanes = lanes
            self.car.run(1200)
            self.assertEqual({side for side in lines if len(self.points(*side)) > lines[side]}, more, lanes)
        self.car.contents = SPEED
        self.car.run(700)
        self.assertFalse(self.points(255, 90, 360, 180))

    def press(self, ms):
        self.car.button = True
        self.car.run(ms)
        self.car.button = False
        self.car.run(300)

    def go_down_to(self, item):
        for _ in range(21):
            if self.core.r32(SERVICE_MENU) == item:
                return
            self.press(150)
        self.fail('no item %#x' % item)

    def test_button(self):
        self.car.run(3500)
        self.assertTrue(self.core.sci.lamp)
        self.press(150)
        self.assertFalse(self.core.sci.lamp)
        self.press(150)
        self.assertTrue(self.core.sci.lamp)

    def test_clicks_faster_than_the_firmware_looks(self):
        hud = Hud(FOLDER, CACHE, {'speed': 50})
        self.addCleanup(hud.stop)
        self.assertNotIn(self.last_picture(hud, 6), (None, DARK))
        for clicks, dark in ((3, True), (2, True), (1, False)):
            for _ in range(clicks):
                hud.tell({'button': True})
                hud.tell({'button': False})
            self.assertEqual(self.last_picture(hud, 2.5) == DARK, dark, clicks)

    @staticmethod
    def last_picture(hud, seconds):
        picture, end = None, time.monotonic() + seconds
        while time.monotonic() < end:
            picture = hud.news().get('picture', picture)
            time.sleep(.03)
        return picture

    def test_service_menu(self):
        self.car.run(3500)
        self.assertFalse(self.points(0, 20, 360, 90))
        self.press(10_800)
        self.assertTrue(self.core.sci.lamp)
        self.assertIn(YELLOW, self.points(10, 28, 170, 45))
        self.go_down_to(UNLOCKING)
        self.assertEqual(self.core.r8(LOCK), 1)
        self.press(3000)
        self.press(3000)
        self.assertEqual(self.core.r8(LOCK), 0)
        self.go_down_to(RESET)
        self.press(3000)
        self.press(3000)
        self.assertEqual(self.core.r32(SERVICE_MENU), RESET_ASKED)

    def test_navigation(self):
        picture, bar, words = (0, 0, 100, 100), (107, 6, 120, 95), (127, 0, 360, 106)
        self.car.contents, self.car.guidance = SPEED | NAVIGATION, 'roundabout'
        self.car.run(3000)
        self.car.route.left = 1000
        self.car.run(400)
        self.assertTrue(self.points(*picture))
        self.assertTrue(self.points(*words))
        self.assertFalse(self.points(*bar))
        lit = []
        for left in (250, 60):
            self.car.route.left = left
            self.car.run(600)
            lit.append(len(self.points(*bar)))
        self.assertGreater(lit[0], lit[1])
        self.assertGreater(lit[1], 0)
        self.car.guidance = 'off'
        self.car.run(600)
        self.assertFalse(self.points(0, 0, 360, 100))

    def test_long_run(self):
        """The bus stays alive: the HUD gives up after 26 seconds without what it waits for."""
        self.car.contents = SPEED | M_VIEW
        self.car.run(35_000)
        self.assertTrue(self.points(60, 20, 300, 60))


if __name__ == '__main__':
    unittest.main()

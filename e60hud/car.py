"""The car around the HUD: what its other units would send on the K-CAN.

The messages hold what this HUD's program reads from them. All other bits are only plausible.
"""
from .navigation import KINDS, Navigation, Route

# contents in 0x210 and 0x211
SPEED, ACTIVE_CRUISE, CRUISE, CHECK_CONTROL, NAVIGATION, M_VIEW = (1 << n for n in range(6))
LANE_WARNING = 1 << 9           # the second byte of the contents
KMH, MPH = 0x40, 0x80
LANGUAGES = {'English (UK)': 2, 'English (US)': 3, 'German': 1, 'French': 6, 'Italian': 5, 'Spanish': 4, 'Dutch': 8}
PARK, REVERSE, NEUTRAL, DRIVE = 1, 2, 4, 8
# lever and gear; the program takes a gear n as n + 4
GEARS = {'none': None, 'P': (PARK, 0), 'R': (REVERSE, 0), 'N': (NEUTRAL, 0),
         **{str(n): (DRIVE, n + 4) for n in range(1, 8)}}
CRUISE_STATES = {'off': 0, 'active': 1, 'interrupted': 0}         # the colour of the set speed: 1 green, 0 orange
CRUISE_ON = 0x40
DISTANCES = {'none': 0, '1': 2, '2': 3, '3': 4, '4': 5}
AHEAD = {'none': (0, 0), 'yellow': (0x10, 0), 'yellow, flashing': (0x40, 0), 'red': (0, 1), 'red, flashing': (0, 2)}
LANES = {'off': 0, 'on': 0x01, 'left': 0x11, 'right': 0x05, 'both': 0x15}
ROUTES = {'off': (), 'random': KINDS, **{kind: (kind,) for kind in KINDS}}
TURN_SIGNALS = {'off': 0, 'left': 1, 'right': 2, 'hazard': 3}
BLINK = 70                      # steps of 10 ms from one flash to the next
APPEARS, GOES = 2, 1            # the state of a Check Control message
TURN = 300                      # steps of 10 ms each message has, a guess; the HUD forgets one after 15 s
READY = 0x4420E8                # set when the display has started; what the navigation sends before is lost
GUIDE = 20                      # steps from one look at the route to the next
NO_CHANGE = 0xFF
BUTTON, PRESSED, RELEASED = 0x304A80, 0x198, 0x2F8       # the HUD's own button is an analogue input
STEP = 10                       # ms


def carried(total):
    return (total & 0xFF) + (total >> 8) & 0xFF


def check_speed(ident, data):
    """The check byte of 0x1B4: the sum of the identifier's and the data's bytes, with the carry added."""
    return carried((ident >> 8) + (ident & 0xFF) + sum(data))


def check_cruise(ident, data):
    """The check of 0x193, four bits: identifier and data, folded twice."""
    total = carried(ident + sum(data))
    return (total & 0xF) + (total >> 4) & 0xF


class Car:
    def __init__(self, core):
        self.core = core
        self.rpm, self.speed, self.warning = 800, 0, 7750
        self.contents, self.miles, self.language = SPEED | CHECK_CONTROL, False, 'English (UK)'
        self.gear, self.turn, self.lanes = 'none', 'off', 'off'
        self.cruise, self.set_speed, self.distance, self.ahead = 'off', 120, 'none', 'none'
        self.faults, self.faults_before, self.shown, self.fault_at = [], [], None, 0
        self.flashing, self.flash_at = 'off', 0
        self.button = False
        self.guidance, self.route, self.navigation = 'off', Route(), Navigation(core.most)
        self.count, self.reported = 0, None
        self.known, self.answer, self.last_token = False, None, 0

    def messages(self):
        """(identifier, period in ms, data)"""
        engine, road = int(self.rpm * 4), int(self.speed * 10)
        yield 0x130, 100, bytes((0x45, 0x42, 0x69, 0x8F, 0xE2))             # ignition on
        yield 0x0AA, 20, bytes((0x5F, 0x59, 0xFF, 0x00, engine & 0xFF, engine >> 8, 0x80, 0x99))
        yield 0x332, 200, bytes((int(self.warning / 50), 0xFF))
        yield 0x210, 100, bytes((self.contents & 0xFF, NO_CHANGE, self.contents >> 8))
        yield 0x1A0, 20, bytes((road & 0xFF, 0x80 | road >> 8, 0, 0, 0, 0, 0, 0))
        shown = bytes((road & 0xFF, 0xD0 | road >> 8, 0xE0, 0x30 | self.count // 10 & 0xF, 0xFF, 0, 0))
        yield 0x1B4, 100, shown + bytes((check_speed(0x1B4, shown),))
        yield 0x2F7, 500, bytes((LANGUAGES[self.language], 0, MPH if self.miles else KMH, 0xFF, 0xFF, 0xFF))
        yield 0x193, 100, self.cruise_control()
        yield 0x327, 500, bytes((0x50 | self.count // 50 % 15, 0x40 | LANES[self.lanes], 0x28, 0xF1))
        if GEARS[self.gear]:
            lever, gear = GEARS[self.gear]
            yield 0x1D2, 100, bytes(((lever ^ 0xF) << 4 | lever, gear << 4 | 0xC, 0x8F, 0x0C, 0xF0))
        yield 0x202, 200, bytes((0xFD, 0xFF))
        for ident in (0x314, 0x2C0, 0x330):         # with too few messages the HUD takes the bus for dead after 26 s
            yield ident, 200, bytes(8)

    def cruise_control(self):
        alive = self.count // 10 % 15 << 4
        on = CRUISE_ON if self.cruise != 'off' else 0
        data = bytes((alive, self.set_speed, CRUISE_STATES[self.cruise] << 2 | bool(self.miles), *AHEAD[self.ahead],
                      on | DISTANCES[self.distance], 0, 0))
        return bytes((alive | check_cruise(0x193, data),)) + data[1:]

    def guide(self):
        if not ROUTES[self.guidance]:
            self.navigation.end()
            return
        self.route.kinds = ROUTES[self.guidance]
        self.route.drive(self.speed / 3.6 * GUIDE * STEP / 1000)
        self.navigation.guide(self.route, self.language, self.miles)

    def turn_signals(self):
        """One message for each flash; the HUD times the light itself."""
        if self.turn == self.flashing and self.count < self.flash_at:
            return
        self.flashing, self.flash_at = self.turn, self.count + BLINK
        side = TURN_SIGNALS[self.turn]
        self.send(0x1F6, bytes((0x81 | side << 4, 0xF1)) if side else bytes((0x80, 0xF0)))

    def check_control(self):
        """The HUD holds one message only, so all that are active are sent in turn, a new one at once."""
        new = [n for n in self.faults if n not in self.faults_before]
        self.faults_before = list(self.faults)
        if self.shown is not None and self.shown not in self.faults:
            self.send(0x338, self.fault(self.shown, GOES))
            self.shown, self.fault_at = None, self.count + 10
        elif new or self.faults and self.count >= self.fault_at:
            after = self.faults.index(self.shown) + 1 if self.shown is not None else 0
            self.shown = new[0] if new else self.faults[after % len(self.faults)]
            self.fault_at = self.count + TURN
            self.send(0x338, self.fault(self.shown, APPEARS))

    @staticmethod
    def fault(number, state):
        return number.to_bytes(2, 'little') + bytes((state, 0, 0, 0, 0, 0xFF))

    def listen(self):
        """Takes what the HUD has sent since the last time."""
        sent = self.core.can_b.sent
        while sent:
            ident, data = sent.popleft()
            if ident == 0x211:
                self.reported = data
            elif ident == 0x4BD:
                self.network(*data[:2])
        self.core.can.sent.clear()

    def network(self, to, kind):
        """The other member of the network management's ring: takes the token from the HUD (3D) and gives it back."""
        if kind & 1 and not self.known:
            self.known, self.answer = True, (self.count + 3, 0x01)
        elif to == 0:
            self.answer = (self.count + 8, 0x02)

    def keep_ring(self):
        if self.answer and self.count >= self.answer[0]:
            kind, self.answer = self.answer[1], None
            self.last_token = self.count
            self.send(0x480, bytes((0x00 if kind == 1 else 0x3D, kind, 0, 0, 0, 0, 0, 0)))
            if kind == 1:
                self.answer = (self.count + 10, 0x02)
        elif not self.answer and self.count - self.last_token > 50:
            self.answer = (self.count + 1, 0x02)

    def send(self, ident, data):
        self.core.can.waiting.append((ident, data))
        self.core.can_b.waiting.append((ident, data))

    def run(self, ms):
        """Runs the firmware while the bus is alive."""
        for _ in range(ms // STEP):
            self.count += 1
            self.core.analog[BUTTON] = PRESSED if self.button else RELEASED
            for n, (ident, period, data) in enumerate(self.messages()):
                if (self.count + n) * STEP % period < STEP:
                    self.send(ident, data)
            self.turn_signals()
            self.check_control()
            if self.count % GUIDE == 0 and self.core.r8(READY):
                self.guide()
            self.listen()
            self.keep_ring()
            self.core.run(STEP * 1000)

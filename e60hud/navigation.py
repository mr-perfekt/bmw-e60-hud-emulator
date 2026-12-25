"""A made-up route, drawn the way the iDrive's navigation does it: it sends the HUD no arrow as such, but polygons,
discs and texts for areas it has created before.
"""
import math
import random
import struct

CREATE, SHOW, SHOW_OTHER, TEXT = 0x200, 0x204, 0x20E, 0x210
LINE_COLOUR, LINE_WIDTH, COLOUR = 0x218, 0x219, 0x21B
POLYGON, CIRCLE, CLEAR, BAR_VALUE, BAR_RANGE, ADD_TO_FRAME = 0x21D, 0x21E, 0x220, 0x227, 0x229, 0x22B
FRAME, STREET, DISTANCE, PICTURE_1, PICTURE_2, BAR = range(1, 7)
# kind, name, visible, place in the frame
AREAS = {FRAME: (8, 'TopFrame', None, None), STREET: (1, 'ComingStreet', 1, 3), DISTANCE: (1, 'Distance', 1, 5),
         PICTURE_1: (4, 'GuideIcon1', 1, 4), PICTURE_2: (4, 'GuideIcon2', 0, 4), BAR: (7, 'Bargraph', 0, 6)}
SHAPES = 40                     # the HUD takes no more in one picture
ORANGE = 2
FILLED, OUTLINE = 1, 3          # kinds of circles
CENTRE, REACH = 63, 32          # the navigation reckons with 126 x 126 points, of which the HUD shows 100 x 100
WIDE, NARROW = 9, 4             # the route and the other streets
HEAD, HEAD_WIDTH = 14, 22       # the arrow's head
RING = 16, 7                    # radius and width, the iDrive's own numbers
TIP = 36                        # where the arrow ends
GOAL = 9                        # radius of the disc for the destination
BEND = 100                      # metres after which the arrow to the destination turns
BAR_FROM, BAR_FULL = 300, 255   # metres before the manoeuvre from which on the bar is there, a guess
UNIT = 2                        # of the bar's numbers
MILE, YARD = 1609.344, 0.9144
KINDS = ('crossroads', 'roundabout', 'exit', 'direction', 'destination')
ANGLES = range(-135, 136, 45)   # clockwise, 0 is straight on
WAYS = {'crossroads': (-90, -45, 45, 90), 'roundabout': (-90, -45, 0, 45, 90)}
STREETS = {
    'English (UK)': ('Station Road', 'Church Lane', 'High Street', 'Mill Lane', 'Victoria Road', 'Park Avenue'),
    'English (US)': ('Main Street', 'Oak Avenue', '2nd Street', 'Lincoln Blvd', 'Maple Drive', 'Sunset Road'),
    'German': ('Bahnhofstraße', 'Lindenallee', 'Ringstraße', 'Marktplatz', 'Mühlweg', 'Schillerstraße'),
    'French': ('Rue de la Gare', 'Place du Marché', 'Avenue Foch', 'Rue des Écoles', 'Quai du Port', 'Rue Pasteur'),
    'Italian': ('Via Roma', 'Corso Italia', 'Via Garibaldi', 'Piazza Dante', 'Via Mazzini', 'Viale Europa'),
    'Spanish': ('Calle Mayor', 'Gran Vía', 'Plaza Nueva', 'Calle del Sol', 'Avenida del Mar', 'Paseo del Río'),
    'Dutch': ('Stationsweg', 'Kerkstraat', 'Dorpsstraat', 'Molenweg', 'Marktplein', 'Beatrixlaan')}


def point(angle, radius, centre=(CENTRE, CENTRE)):
    return centre[0] + radius * math.sin(math.radians(angle)), centre[1] - radius * math.cos(math.radians(angle))


def line(start, end, width):
    """The four corners of a straight piece of street."""
    length = math.dist(start, end)
    across = (end[1] - start[1]) / length * width / 2, (start[0] - end[0]) / length * width / 2
    return [(x + side * across[0], y + side * across[1]) for (x, y), side in
            ((start, 1), (end, 1), (end, -1), (start, -1))]


def head(angle, tip):
    base = point(angle, -HEAD, tip)
    return [tip, point(angle + 90, HEAD_WIDTH / 2, base), point(angle - 90, HEAD_WIDTH / 2, base)]


def crossroads(route, others, y=CENTRE):
    """Polygons, and circles as (x, y, radius) or (x, y, radius, width of the line).

    One angle for the route, more for the other streets.
    """
    centre = (CENTRE, y)
    tip = point(route, REACH, centre)
    return [line(centre, point(angle, REACH, centre), NARROW) for angle in others] + [
        line((CENTRE, CENTRE + REACH), centre, WIDE), (*centre, WIDE / 2),
        line(centre, point(route, REACH - HEAD, centre), WIDE), head(route, tip)]


def arrow(route, start, centre):
    """The route's last piece, from a point to the tip of the arrow."""
    return [line(start, point(route, TIP - HEAD + 1, centre), WIDE), head(route, point(route, TIP, centre))]


def roundabout(route, others):
    centre = (CENTRE, CENTRE - 1)
    return [(*centre, *RING)] + [line(point(a, RING[0], centre), point(a, REACH, centre), NARROW) for a in others] + [
        line((CENTRE, CENTRE + REACH), point(180, RING[0], centre), WIDE)] + arrow(
        route, point(route, RING[0], centre), centre)


def direction(angle):
    """Where the destination lies, for places without a road to show."""
    return arrow(angle, point(angle, -REACH), (CENTRE, CENTRE))


def destination():
    end = CENTRE, CENTRE - REACH + GOAL
    return [line((CENTRE, CENTRE + REACH), end, WIDE), (*end, GOAL)]


def rounded(metres):
    """In steps, because the HUD draws everything anew for each change."""
    step = 10 if metres < BAR_FROM else 50
    return math.ceil(metres / step) * step


def distance_text(metres, miles):
    if miles:
        yards = metres / YARD
        return '%d yd' % (round(yards / 10) * 10) if yards < 440 else '%.1f mi' % (metres / MILE)
    return '%d m' % metres if metres < 1000 else '%.1f km' % (metres / 1000)


class Route:
    """One manoeuvre after the other. The car's speed takes the distance away."""

    def __init__(self, seed=None):
        self.random = random.Random(seed)
        self.kinds, self.kind, self.street, self.left, self.bearing, self.shapes = KINDS, None, 0, 0, 0, []

    def next(self):
        self.kind = self.random.choice([kind for kind in self.kinds if kind != self.kind] or self.kinds)
        self.street = (self.street + self.random.randint(1, 5)) % 6
        self.left = self.random.randrange(200, 1500, 10)
        if self.kind == 'exit':
            side = self.random.choice((1, 1, 1, -1))
            self.shapes = crossroads(side * 40, [0], CENTRE + 8)
        elif self.kind == 'direction':
            self.bearing = self.random.randrange(-60, 61, 15)
            self.shapes = direction(self.bearing)
        elif self.kind == 'destination':
            self.shapes = destination()
        else:
            route = self.random.choice(WAYS[self.kind])
            others = self.random.sample([a for a in ANGLES if a != route], self.random.randint(1, 3))
            self.shapes = (crossroads if self.kind == 'crossroads' else roundabout)(route, others)

    def drive(self, metres):
        bend = self.left // BEND != (self.left - metres) // BEND
        self.left -= metres
        if self.left <= 0 or self.kind not in self.kinds:
            self.next()
        elif bend and self.kind == 'direction':
            self.bearing += self.random.choice((-30, -15, 15, 30))
            self.shapes = direction(self.bearing)


class Navigation:
    """Tells the HUD what has changed of a route."""

    def __init__(self, most):
        self.most, self.created, self.shown, self.told = most, False, PICTURE_1, {}

    def send(self, function, area, rest=b''):
        self.most.send(function, struct.pack('>H', area) + rest)

    def create(self):
        self.created = True
        for kind, name, _, _ in AREAS.values():
            self.send(CREATE, 0xFF, bytes((kind, 0, 1)) + name.encode() + b'\0')
        for area, (_, _, visible, place) in AREAS.items():
            if area != FRAME:
                self.send(ADD_TO_FRAME, FRAME, struct.pack('>HBH', area, visible, place))
        self.send(BAR_RANGE, BAR, struct.pack('>BiBiBiB', 0, 0, UNIT, BAR_FULL, UNIT, 1, UNIT))

    def changed(self, what, value):
        if self.told.get(what) == value:
            return False
        self.told[what] = value
        return True

    def write(self, area, text):
        if self.changed(area, text):
            self.send(TEXT, area, b'\0' + text.encode('utf-16-be') + b'\0\0')

    def show(self, area, on):
        if self.changed(('visible', area), on):
            self.send(SHOW, area, bytes((on,)))

    def draw(self, shapes):
        """Into the picture nobody sees, which is then shown instead of the other."""
        hidden = PICTURE_1 + PICTURE_2 - self.shown
        self.send(CLEAR, hidden)
        self.send(COLOUR, hidden, bytes((ORANGE,)))
        self.send(LINE_COLOUR, hidden, bytes((ORANGE,)))
        self.send(LINE_WIDTH, hidden, b'\1')
        for n, shape in enumerate(shapes[:SHAPES]):
            if isinstance(shape, list):
                corners = b''.join(struct.pack('>hh', round(x), round(y)) for x, y in shape)
                self.send(POLYGON, hidden, struct.pack('>HBB', n, 3, len(shape)) + corners)
                continue
            x, y, radius, *width = shape
            self.send(LINE_WIDTH, hidden, bytes(width or (1,)))
            kind = OUTLINE if width else FILLED
            self.send(CIRCLE, hidden, struct.pack('>HBhhhII', n, kind, round(x), round(y), round(radius), 0, 3600))
            self.send(LINE_WIDTH, hidden, b'\1')
        self.send(SHOW_OTHER, self.shown, struct.pack('>H', hidden))
        self.shown = hidden

    def guide(self, route, language, miles):
        if not self.created:
            self.create()
        if self.changed('shapes', route.shapes):
            self.draw(route.shapes)
        self.write(STREET, STREETS[language][route.street])
        left = rounded(route.left)
        self.write(DISTANCE, distance_text(left, miles))
        near = left <= BAR_FROM
        if near and self.changed('bar', BAR_FULL * left // BAR_FROM):
            self.send(BAR_VALUE, BAR, struct.pack('>iB', self.told['bar'], UNIT))
        self.show(BAR, near)
        self.show(FRAME, True)

    def end(self):
        if self.created:
            self.show(FRAME, False)

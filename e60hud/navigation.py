"""A made-up route, drawn the way the iDrive's navigation does it: it sends the HUD no arrow as such, but polygons,
discs and texts for areas it has created before.
"""
import math
import random
import struct

CREATE, SHOW, SHOW_OTHER, TEXT, COLOUR = 0x200, 0x204, 0x20E, 0x210, 0x21B
POLYGON, DISC, CLEAR, BAR_VALUE, BAR_RANGE, ADD_TO_FRAME = 0x21D, 0x21E, 0x220, 0x227, 0x229, 0x22B
FRAME, STREET, DISTANCE, PICTURE_1, PICTURE_2, BAR = range(1, 7)
# kind, name, visible, place in the frame
AREAS = {FRAME: (8, 'TopFrame', None, None), STREET: (1, 'ComingStreet', 1, 3), DISTANCE: (1, 'Distance', 1, 5),
         PICTURE_1: (4, 'GuideIcon1', 1, 4), PICTURE_2: (4, 'GuideIcon2', 0, 4), BAR: (7, 'Bargraph', 0, 6)}
SHAPES = 40                     # the HUD takes no more in one picture
ORANGE, BLACK = 2, 6
CENTRE, REACH = 63, 32          # the navigation reckons with 126 x 126 points, of which the HUD shows 100 x 100
WIDE, NARROW = 9, 4             # the route and the other streets
HEAD, HEAD_WIDTH = 14, 22       # the arrow's head
RING = 17
BAR_FROM, BAR_FULL = 300, 255   # metres before the manoeuvre from which on the bar is there, a guess
UNIT = 2                        # of the bar's numbers
MILE, YARD = 1609.344, 0.9144
KINDS = ('crossroads', 'roundabout', 'exit', 'destination')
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
    """Polygons, and discs as (x, y, radius). An angle for the route, more for the other streets."""
    centre = (CENTRE, y)
    tip = point(route, REACH, centre)
    return [line(centre, point(angle, REACH, centre), NARROW) for angle in others] + [
        line((CENTRE, CENTRE + REACH), centre, WIDE), (*centre, WIDE / 2),
        line(centre, point(route, REACH - HEAD, centre), WIDE), head(route, tip)]


def arc(start, end, width, centre):
    """A piece of the ring for every 15 degrees or so."""
    steps = max(1, round(abs(end - start) / 15))
    angles = [start + (end - start) * n / steps for n in range(steps + 1)]
    inside, outside = RING - width / 2, RING + width / 2
    return [[point(a, inside, centre), point(a, outside, centre), point(b, outside, centre), point(b, inside, centre)]
            for a, b in zip(angles, angles[1:])]


def roundabout(route, others):
    """Traffic keeps to the right, so the route goes round against the clock."""
    centre = (CENTRE, CENTRE - 2)
    return [(*centre, RING + NARROW / 2, ORANGE), (*centre, RING - NARROW / 2, BLACK)] + [
        line(point(angle, RING, centre), point(angle, REACH, centre), NARROW) for angle in others] + [
        line((CENTRE, CENTRE + REACH), point(180, RING - WIDE / 2, centre), WIDE)] + arc(180, route, WIDE, centre) + [
        line(point(route, RING - WIDE / 2, centre), point(route, REACH - HEAD + 4, centre), WIDE),
        head(route, point(route, REACH + 3, centre))]


def flag():
    left, top, size = CENTRE - 16, CENTRE - REACH, 9
    square = [(0, 0), (size, 0), (size, size), (0, size)]
    return [line((left, top), (left, CENTRE + REACH), NARROW)] + [
        [(left + 2 + column * size + x, top + row * size + y) for x, y in square]
        for row in range(4) for column in range(4) if (row + column) % 2 == 0]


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
        self.kinds, self.kind, self.street, self.left, self.shapes = KINDS, None, 0, 0, []

    def next(self):
        self.kind = self.random.choice([kind for kind in self.kinds if kind != self.kind] or self.kinds)
        self.street = (self.street + self.random.randint(1, 5)) % 6
        self.left = self.random.randrange(200, 1500, 10)
        if self.kind == 'exit':
            side = self.random.choice((1, 1, 1, -1))
            self.shapes = crossroads(side * 40, [0], CENTRE + 8)
        elif self.kind == 'destination':
            self.shapes = flag()
        else:
            route = self.random.choice(WAYS[self.kind])
            others = self.random.sample([a for a in ANGLES if a != route], self.random.randint(1, 3))
            self.shapes = (crossroads if self.kind == 'crossroads' else roundabout)(route, others)

    def drive(self, metres):
        self.left -= metres
        if self.left <= 0 or self.kind not in self.kinds:
            self.next()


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
        colour = None
        for n, shape in enumerate(shapes[:SHAPES]):
            disc = not isinstance(shape, list)
            wanted = shape[3] if disc and len(shape) > 3 else ORANGE
            if wanted != colour:
                colour = wanted
                self.send(COLOUR, hidden, bytes((colour,)))
            if disc:
                self.send(DISC, hidden, struct.pack('>HBhhhII', n, 1, *(round(v) for v in shape[:3]), 0, 0))
            else:
                corners = b''.join(struct.pack('>hh', round(x), round(y)) for x, y in shape)
                self.send(POLYGON, hidden, struct.pack('>HBB', n, 3, len(shape)) + corners)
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

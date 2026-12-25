"""The display controller: an Epson S1D13806 with its registers at REGISTERS and 8 or 16 bits a point.

The chip hangs on a big-endian bus: the program finds its byte n, of a register or of the picture memory, at n ^ 1. All
rows here are in the chip's own order. Only what this program needs is here: the picture memory, its start address and
the BitBLT engine.
"""
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE

REGISTERS, BLIT_DATA, MEMORY, MEMORY_SIZE = 0x8000000, 0x8100000, 0x8200000, 0x140000
CONTROL, FORMAT, ROP, OPERATION, SOURCE, TARGET, OFFSET, WIDTH, HEIGHT, BACK, FORE = \
    0x100, 0x101, 0x102, 0x103, 0x104, 0x108, 0x10C, 0x110, 0x112, 0x114, 0x118
WRITE, READ, MOVE_UP, MOVE_DOWN, WRITE_CLEAR, MOVE_CLEAR, PATTERN, PATTERN_CLEAR, EXPAND, EXPAND_CLEAR, MOVE_EXPAND, \
    MOVE_EXPAND_CLEAR, FILL = range(13)
COLOUR_ADDRESS, COLOUR_DATA = 0x1E2, 0x1E4
SCREEN_WIDTH, SCREEN_HEIGHT = 360, 180


DISPLAY_MODE, DISPLAY_START, DISPLAY_LINE = 0x40, 0x42, 0x46
INK_CONTROL, INK_START, INK_COLOURS = 0x70, 0x71, (0x76, 0x7A)
WITH_PALETTE, INK_ON = 3, 2


def colour(red, green, blue):
    """RGB bytes from 5, 6 and 5 bits."""
    return bytes(((red & 31) * 255 // 31, (green & 63) * 255 // 63, (blue & 31) * 255 // 31))


COLOURS = [colour(v >> 11, v >> 5, v) for v in range(65536)]


def swapped(data):
    out = bytearray(data)
    out[0::2], out[1::2] = data[1::2], data[0::2]
    return bytes(out)


class Display:
    def __init__(self, core):
        self.core, self.uc = core, core.uc
        self.wanted, self.data, self.out = 0, bytearray(), b''
        self.unknown = set()                # operations the program asked for and nobody wrote here
        self.palette, self.colour_at = bytearray(768), 0
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self.on_colour, None, REGISTERS + COLOUR_ADDRESS,
                         REGISTERS + COLOUR_DATA + 1)
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self.on_control, None, REGISTERS + CONTROL, REGISTERS + CONTROL + 1)
        self.uc.hook_add(UC_HOOK_MEM_READ, self.on_status, None, REGISTERS + CONTROL, REGISTERS + CONTROL + 1)
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self.on_data, None, BLIT_DATA, MEMORY - 1)
        self.uc.hook_add(UC_HOOK_MEM_READ, self.on_data_read, None, BLIT_DATA, MEMORY - 1)

    def reg(self, n, size=1):
        return sum(self.uc.mem_read(REGISTERS + (n + i ^ 1), 1)[0] << 8 * i for i in range(size))

    def on_colour(self, uc, access, address, size, value, _):
        register = address - REGISTERS ^ 1 if size == 1 else address - REGISTERS
        if register == COLOUR_ADDRESS:
            self.colour_at = (value & 0xFF) * 3
        elif register == COLOUR_DATA:
            self.palette[self.colour_at] = value & 0xF0
            self.colour_at = (self.colour_at + 1) % 768

    def on_control(self, uc, access, address, size, value, _):
        if (address & 1 or size == 2) and value & 0x80:
            self.start(value & 0xFF)

    def on_status(self, uc, access, address, size, value, _):
        busy = 0x80 if self.wanted else 0
        self.uc.mem_write(REGISTERS + (CONTROL ^ 1), bytes((busy | (0x70 if self.out else 0),)))

    def start(self, control):
        self.control, self.op = control, self.reg(OPERATION) & 15
        self.size = 1 + (self.reg(FORMAT) & 1)
        self.w, self.h = self.reg(WIDTH, 2) + 1, self.reg(HEIGHT, 2) + 1
        self.rop, self.source, self.target = self.reg(ROP) & 15, self.reg(SOURCE, 3), self.reg(TARGET, 3)
        self.fore, self.back = (self.reg(n, self.size).to_bytes(self.size, 'little') for n in (FORE, BACK))
        self.pitch = self.reg(OFFSET, 2) * 2
        if self.op in (WRITE, WRITE_CLEAR):
            self.line = (self.size * self.w + 1) // 2 * 2
            self.wanted, self.data = self.line * self.h, bytearray()
        elif self.op in (EXPAND, EXPAND_CLEAR):
            self.line = ((self.w + 7 - (self.rop & 7) + 15) // 16) * 2
            self.wanted, self.data = self.line * self.h, bytearray()
        elif self.op == READ:
            self.out = b''.join(self.row(self.source + y * self.pitch) for y in range(self.h))
        elif self.op == FILL:
            for y in range(self.h):
                self.put(y, self.fore * self.w, None)
        elif self.op in (MOVE_UP, MOVE_DOWN, MOVE_CLEAR):
            step = -1 if self.op == MOVE_DOWN else 1
            pitch = self.size * self.w if self.control & 1 else self.pitch
            rows = [self.row(self.source + step * y * pitch, step) for y in range(self.h)]
            for y, row in enumerate(rows):
                self.put(y, row, self.back if self.op == MOVE_CLEAR else None, step)
        else:
            self.unknown.add(self.op)

    def get(self, at, count):
        """Bytes of the picture memory in the chip's order."""
        at &= 0x1FFFFF
        return swapped(self.uc.mem_read(MEMORY + (at & ~1), (at & 1) + count + 1 & ~1))[at & 1:][:count]

    def set(self, at, row):
        at &= 0x1FFFFF
        first, last = at & ~1, at + len(row) + 1 & ~1
        whole = bytearray(swapped(self.uc.mem_read(MEMORY + first, last - first)))
        whole[at - first:at - first + len(row)] = row
        self.uc.mem_write(MEMORY + first, swapped(whole))

    def row(self, at, step=1):
        n = self.size * self.w
        return self.get(at if step > 0 else at - n + self.size, n)

    def put(self, y, row, clear, step=1):
        at = self.target + step * y * (self.size * self.w if self.control & 2 else self.pitch)
        at = at if step > 0 else at - self.size * self.w + self.size
        if clear is not None:
            old = self.get(at, len(row))
            n = self.size
            row = b''.join(row[i:i + n] if row[i:i + n] != clear else old[i:i + n] for i in range(0, len(row), n))
        elif self.op != FILL and self.rop != 12:
            old, new = int.from_bytes(self.get(at, len(row)), 'big'), int.from_bytes(row, 'big')
            ones = (1 << 8 * len(row)) - 1
            terms = ((~new & ~old, 1), (~new & old, 2), (new & ~old, 4), (new & old, 8))
            value = 0
            for bits, code in terms:
                value |= bits & ones if self.rop & code else 0
            row = value.to_bytes(len(row), 'big')
        self.set(at, row)

    def on_data(self, uc, access, address, size, value, _):
        if not self.wanted:
            return
        self.data += (value & (1 << 8 * size) - 1).to_bytes(size, 'big')
        if len(self.data) >= self.wanted:
            self.wanted, self.data = 0, swapped(self.data)
            if self.op in (EXPAND, EXPAND_CLEAR):
                self.expand()
            else:
                for y in range(self.h):
                    row = bytes(self.data[y * self.line:y * self.line + self.size * self.w])
                    self.put(y, row, self.back if self.op == WRITE_CLEAR else None)

    def expand(self):
        fore, back, n = self.fore, self.back, self.size
        first = 7 - (self.rop & 7)
        rop, self.rop = self.rop, 12
        for y in range(self.h):
            line = self.data[y * self.line:(y + 1) * self.line]
            bits = [line[i >> 3] >> (7 - (i & 7)) & 1 for i in range(first, first + self.w)]
            if self.op == EXPAND:
                self.put(y, b''.join(fore if b else back for b in bits), None)
            else:
                old = self.row(self.target + y * self.pitch)
                self.put(y, b''.join(fore if b else old[n * i:n * i + n] for i, b in enumerate(bits)), None)
        self.rop = rop

    def on_data_read(self, uc, access, address, size, value, _):
        if self.out:
            self.uc.mem_write(address, swapped(self.out[:size].ljust(size, b'\0')))
            self.out = self.out[size:]

    def screen(self, glass=False):
        """What the display shows, as RGB bytes; glass: as seen in the car, where nothing is blue."""
        start, line = 2 * (self.reg(DISPLAY_START, 3) & 0xFFFFF), 2 * (self.reg(DISPLAY_LINE, 2) & 0x7FF)
        if self.reg(DISPLAY_MODE) & 7 == WITH_PALETTE:
            colours = [bytes(v * 17 >> 4 for v in self.palette[3 * i:3 * i + 3]) for i in range(256)]
            points = [colours[p] for y in range(SCREEN_HEIGHT) for p in self.get(start + y * line, SCREEN_WIDTH)]
        else:
            rows = (self.get(start + y * line, 2 * SCREEN_WIDTH) for y in range(SCREEN_HEIGHT))
            points = [COLOURS[row[i] | row[i + 1] << 8] for row in rows for i in range(0, 2 * SCREEN_WIDTH, 2)]
        if self.reg(INK_CONTROL) & 3 == INK_ON:
            self.ink(points)
        if glass:
            points = [p[:2] + b'\0' for p in points]
        return b''.join(points)

    def ink(self, points):
        """The layer over the picture: colour 0, colour 1, clear or inverted."""
        inks = [colour(self.reg(n + 2), self.reg(n + 1), self.reg(n)) for n in INK_COLOURS]
        raw = self.get(MEMORY_SIZE - self.reg(INK_START) * 8192, SCREEN_WIDTH * SCREEN_HEIGHT // 4)
        for i in range(SCREEN_WIDTH * SCREEN_HEIGHT):
            code = raw[i >> 2] >> 6 - 2 * (i & 3) & 3
            if code < 2:
                points[i] = inks[code]
            elif code == 3:
                points[i] = bytes(255 - v for v in points[i])

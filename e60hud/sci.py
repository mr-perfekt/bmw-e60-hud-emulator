"""The serial line (SCI 1 of the QSMCM) and the second processor of the HUD at its other end.

A frame is: kind, length of the whole frame, what, data..., XOR of all before. Every frame is answered with
kind, 4, GOOD, XOR. The program restarts itself when it hears nothing for five seconds. It asks for the lamp with LAMP
(0 on, 1 off) and takes the lamp for broken until the second processor has said the same back.
"""
import collections

from unicorn import UC_HOOK_MEM_WRITE

QSMCM, PENDING = 0x305000, 0x307FA0
LEVEL, CONTROL, STATUS, DATA = QSMCM + 4, QSMCM + 0xA, QSMCM + 0xC, QSMCM + 0xE
EMPTY, DONE, FULL = 0x100, 0x80, 0x40
RECEIVER_ON = 4
PAUSE = 20_000                  # microseconds of silence after which a frame starts anew
ALIVE = 500_000                 # microseconds between two frames of the second processor
GOOD, BAD = 0x20, 0x30
LAMP = 0xE2


def check(frame):
    total = 0
    for b in frame:
        total ^= b
    return total


class Sci:
    def __init__(self, core):
        self.core, self.to_program, self.byte, self.sending = core, collections.deque(), None, False
        self.frame, self.quiet, self.last, self.offered = bytearray(), 0, 0, 0
        self.lamp = False
        core.on_read(STATUS, 2, lambda: core.w16(STATUS, self.status()))
        core.on_read(DATA, 2, self.taken)
        core.on_read(PENDING, 4, lambda: core.w32(PENDING, 1 << 31 - self.level() if self.wants() else 0))
        core.uc.hook_add(UC_HOOK_MEM_WRITE, self.written, None, DATA, DATA + 1)
        core.lines.append(lambda: 1 << 30 - 2 * min(self.level(), 7) if self.wants() else 0)

    def level(self):
        return self.core.r16(LEVEL) >> 8 & 0x1F

    def status(self):
        return (0 if self.sending else EMPTY | DONE) | (FULL if self.byte is not None else 0)

    def wants(self):
        # an enable bit is half its flag
        return bool(self.status() >> 1 & self.core.r16(CONTROL) & 0xE0)

    def taken(self):
        if self.byte is not None:
            self.core.w16(DATA, self.byte)
            self.byte = None

    def written(self, uc, access, address, size, value, _):
        if self.core.now - self.last > PAUSE:
            self.frame.clear()
        self.sending, self.last = True, self.core.now
        self.frame.append(value & 0xFF)

    def step(self):
        """One byte each way."""
        self.sending = False
        if self.byte is None and self.to_program:
            self.byte, self.offered = self.to_program.popleft(), self.core.now
        elif self.byte is not None and self.core.now - self.offered > PAUSE:
            # a busy program loses the rest of the frame, as on the real line
            self.byte = None
            self.to_program.clear()
        if len(self.frame) > 1 and len(self.frame) >= max(self.frame[1], 4):
            frame, self.frame = bytes(self.frame), bytearray()
            if check(frame) == 0 and (len(frame) != 4 or frame[2] not in (GOOD, BAD)):
                self.send(frame[0], GOOD)
                if frame[0] == LAMP and len(frame) == 5:
                    self.lamp = frame[3] == 0
                    self.send(LAMP, 0, frame[3:4])
        if self.core.now - self.quiet > ALIVE and not self.to_program and self.core.r16(CONTROL) & RECEIVER_ON:
            self.quiet = self.core.now
            self.send(1, 0, bytes(5))

    def send(self, kind, what, data=b''):
        frame = bytes((kind, len(data) + 4, what)) + data
        self.to_program.extend(frame + bytes((check(frame),)))

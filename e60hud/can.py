"""A TouCAN module of the MPC5xx: 16 message buffers."""
import collections

from unicorn import UC_HOOK_MEM_WRITE

INTERRUPTS, ENABLED, FLAGS, BUFFERS = 0x04, 0x22, 0x24, 0x80
MASK, MASK_14, MASK_15 = 0x10, 0x14, 0x18
RECEIVE_EMPTY, RECEIVE_FULL, RECEIVE_OVERRUN = 4, 2, 6
SEND, SENT = 0xC, 0x80
KEPT = 200                      # sent messages, for whoever reads them


class Can:
    def __init__(self, core, base):
        self.core, self.base = core, base
        self.sent, self.waiting = collections.deque(maxlen=KEPT), collections.deque()
        self.flags = self.read = 0
        core.on_read(base, 2, self.status)
        core.on_read(base + FLAGS, 2, self.show_flags)
        core.uc.hook_add(UC_HOOK_MEM_WRITE, self.on_flags, None, base + FLAGS, base + FLAGS + 1)

    def show_flags(self):
        self.read = self.flags
        self.core.w16(self.base + FLAGS, self.flags)

    def on_flags(self, uc, access, address, size, value, _):
        """A flag goes only if it was read as set and is written as zero."""
        if size == 1:
            value = value & 0xFF | 0xFF00 if address & 1 else (value & 0xFF) << 8 | 0xFF
        self.flags &= value | ~self.read & 0xFFFF

    def status(self):
        control = self.core.r16(self.base) & ~0x0B10
        if control & 0x5000 == 0x5000:
            control |= 0x0900
        self.core.w16(self.base, control)

    def running(self):
        return self.core.r16(self.base) & 0x1000 == 0

    def step(self):
        """Sends all that waits in the buffers and receives one message."""
        core = self.core
        if not self.running():
            return
        buffers = core.uc.mem_read(self.base + BUFFERS, 0x100)
        for n in range(16):
            at, state = self.base + BUFFERS + 16 * n, buffers[16 * n + 1]
            if state >> 4 & 0xF == SEND:
                self.sent.append((core.r16(at + 2) >> 5, bytes(core.uc.mem_read(at + 6, state & 0xF))))
                core.w16(at, state & 0x0F | SENT)
                self.flags |= 1 << n
        if self.waiting:
            self.receive(*self.waiting.popleft())

    def receive(self, ident, data):
        core = self.core
        for n in range(16):
            at = self.base + BUFFERS + 16 * n
            code = core.r16(at) >> 4 & 0xF
            mask = core.r16(self.base + {14: MASK_14, 15: MASK_15}.get(n, MASK)) >> 5
            if code in (RECEIVE_FULL, RECEIVE_EMPTY, RECEIVE_OVERRUN) and (core.r16(at + 2) >> 5 ^ ident) & mask == 0:
                core.uc.mem_write(at + 6, bytes(data))
                core.w16(at + 2, ident << 5)
                core.w16(at, (RECEIVE_FULL if code == RECEIVE_EMPTY else RECEIVE_OVERRUN) << 4 | len(data))
                self.flags |= 1 << n
                return

    def interrupt(self):
        """The interrupt level, or None; the program uses none above 7."""
        if self.flags & self.core.r16(self.base + ENABLED):
            return self.core.r16(self.base + INTERRUPTS) >> 8 & 7

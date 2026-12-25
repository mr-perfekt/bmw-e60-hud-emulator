"""The HUD's own firmware on Unicorn's PowerPC core, with stand-ins for what the MPC5xx has around it.

The flash files lack the boot block (0 to 7FFF), so the program is started at its operating system's entry. The empty
space of the boot block holds this file's own small helpers instead.
"""
import collections
import struct

from unicorn import (UC_ARCH_PPC, UC_HOOK_CODE, UC_HOOK_INTR, UC_HOOK_MEM_READ, UC_HOOK_MEM_UNMAPPED,
                     UC_HOOK_MEM_WRITE, UC_MODE_BIG_ENDIAN, UC_MODE_PPC32, Uc)
from unicorn.ppc_const import UC_CPU_PPC32_603E_V4_1, UC_PPC_REG_1, UC_PPC_REG_MSR, UC_PPC_REG_PC

from .can import Can
from .display import Display
from .most import Most
from .sci import Sci

ENTRY, EXTERNAL_INTERRUPT = 0x1D550, 0x1CE68
STUBS, STUBS_END = 0x4000, 0x7000
TAKE_INTERRUPT, OLD_PC, OLD_MSR = 0x3F00, 0x7030, 0x7034
TB_LOW, TB_HIGH, TB_SET, SAVED = 0x7000, 0x7004, 0x7008, 0x7020
EE = 0x8000
PER_MICROSECOND = 28            # instructions; a guess for 40 MHz
IDLE, IDLE_END = 0x1CAB4, 0x1CAD4   # where the operating system finds nothing to do, and lets all interrupts in again
IDLE_STEP = 400                 # microseconds to go on at once then, unless a timer is due
FRAME = 16700                   # microseconds between two pictures of the display, which interrupts at each
SLICE = 100                     # microseconds between two looks at the interrupts

SIPEND, SIMASK, SIVEC = 0x2FC010, 0x2FC014, 0x2FC01C
TBSCR, TBREF0, TBREF1, PISCR = 0x2FC200, 0x2FC204, 0x2FC208, 0x2FC240
FRAME_LINE = 1 << 23            # IRQ4
CAN_A, CAN_B = 0x307080, 0x307480


class Core:
    def __init__(self, flash, image):
        self.flash, self.image = bytearray(flash), bytearray(image)
        self.uc = uc = Uc(UC_ARCH_PPC, UC_MODE_PPC32 | UC_MODE_BIG_ENDIAN)
        uc.ctl_set_cpu_model(UC_CPU_PPC32_603E_V4_1)
        self.now = 0                        # microseconds, which is also the time base
        self.unmapped = collections.Counter()
        self.reads, self.lines = {}, []
        self.next_stub = STUBS
        self.patch(self.flash, 0, 0x8000, 0x5D960)
        self.patch(self.image, 0x800000, 0x800008, 0x960000)

        # Unicorn has no way to set SRR0 and SRR1, so the emulated program does it on its way into the interrupt.
        struct.pack_into('>7I', self.flash, TAKE_INTERRUPT, 0x91800000 | SAVED, 0x81800000 | OLD_PC, 0x7D9A03A6,
                         0x81800000 | OLD_MSR, 0x7D9B03A6, 0x81800000 | SAVED, 0x48000002 | EXTERNAL_INTERRUPT)
        uc.mem_map(0, 0x200000)
        uc.mem_write(0, bytes(self.flash[:0x200000]))
        for at, size in ((0x2F0000, 0x20000), (0x380000, 0x10000), (0x3F0000, 0x10000), (0x400000, 0x100000),
                         (0x700000, 0x100000), (0x800000, 0x200000), (0x8000000, 0x400000)):
            uc.mem_map(at, size)
        uc.mem_write(0x700000, bytes(self.flash[0x700000:0x800000]))
        uc.mem_write(0x800000, bytes(self.image))
        uc.reg_write(UC_PPC_REG_1, 0x3FFF00)
        uc.reg_write(UC_PPC_REG_MSR, 0x2000 | uc.reg_read(UC_PPC_REG_MSR))
        uc.hook_add(UC_HOOK_MEM_UNMAPPED, self.on_unmapped)
        uc.hook_add(UC_HOOK_MEM_READ, self.on_device_read, None, TB_LOW, TB_HIGH + 3)
        uc.hook_add(UC_HOOK_MEM_READ, self.on_device_read, None, 0x2FC000, 0x30FFFF)
        uc.hook_add(UC_HOOK_MEM_WRITE, self.on_time_base_flags, None, TBSCR, TBSCR + 1)
        uc.hook_add(UC_HOOK_INTR, self.on_exception)
        self.exceptions = []
        self.pc, self.polls, self.idle = ENTRY, 0, 0
        uc.hook_add(UC_HOOK_CODE, self.on_idle, None, IDLE, IDLE)
        uc.hook_add(UC_HOOK_CODE, self.on_idle_end, None, IDLE_END, IDLE_END)
        self.on_read(TB_LOW, 4, self.time_base)
        self.on_read(TB_HIGH, 4, self.time_base)
        for counter in (0x306030, 0x3060B0):
            self.on_read(counter, 2, lambda counter=counter: self.w16(counter, self.tick() & 0xFFFF))
        for base in (0x304000, 0x304400):
            self.tpu(base)
        self.analog = {a: 0x2F8 for a in range(0x304A80, 0x304A94, 2)}
        for base in (0x304800, 0x304C00):
            self.converter(base)
        self.display = Display(self)
        self.can, self.can_b = Can(self, CAN_A), Can(self, CAN_B)
        self.sci, self.most, self.next = Sci(self), Most(self), None
        self.frame, self.frame_line = 0, False
        self.tb_flags, self.looked, self.fired = 0, 0, {}

    def r8(self, address):
        return self.uc.mem_read(address, 1)[0]

    def r16(self, address):
        return struct.unpack('>H', self.uc.mem_read(address, 2))[0]

    def r32(self, address):
        return struct.unpack('>I', self.uc.mem_read(address, 4))[0]

    def w16(self, address, value):
        self.uc.mem_write(address, struct.pack('>H', value & 0xFFFF))

    def w32(self, address, value):
        self.uc.mem_write(address, struct.pack('>I', value & 0xFFFFFFFF))

    def on_read(self, address, size, action):
        for a in range(address, address + size):
            self.reads[a] = action

    def patch(self, code, base, start, end):
        """What the 603e lacks: EIE, EID and NRI (interrupts on and off) become small routines, the time base memory."""
        for a in range(start, end, 4):
            w = struct.unpack_from('>I', code, a - base)[0]
            if w >> 26 != 31:
                continue
            op, spr, reg = w >> 1 & 0x3FF, (w >> 11 & 31) << 5 | w >> 16 & 31, w >> 21 & 31
            new = None
            if op == 467 and spr in (80, 81, 82):
                new = 0x48000002 | self.stub(a, spr == 80)
            elif op == 371 and spr in (268, 269):
                new = 0x80000000 | reg << 21 | (TB_LOW if spr == 268 else TB_HIGH)
            elif op == 467 and spr in (284, 285):
                new = 0x90000000 | reg << 21 | (TB_SET + 4 * (spr - 284))
            if new and not (base and spr not in (80, 81, 82, 268, 269)):
                struct.pack_into('>I', code, a - base, new)

    def stub(self, site, on):
        at = self.next_stub
        words = [0x91800000 | SAVED, 0x7D8000A6, 0x618C8000 if on else 0x558C045E, 0x7D800124, 0x81800000 | SAVED,
                 0x48000002 | site + 4]
        struct.pack_into('>6I', self.flash, at, *words)
        self.next_stub += 24
        assert self.next_stub < STUBS_END
        return at

    def tpu(self, base):
        """A TPU's channels serve every request of the program at once."""
        served = [0]

        def asked(uc, access, address, size, value, _):
            first = 8 if address == base + 0x18 else 0
            served[0] |= sum(1 << first + n for n in range(8) if value >> 2 * n & 3)

        def status():
            for a in (0x18, 0x1A):
                self.w16(base + a, 0)
            self.w16(base + 0x20, self.r16(base + 0x20) | served[0])
            served[0] = 0

        self.uc.hook_add(UC_HOOK_MEM_WRITE, asked, None, base + 0x18, base + 0x1B)
        for a in (0x18, 0x1A, 0x20):
            self.on_read(base + a, 2, status)

    def converter(self, base):
        """A QADC: both queues are always done, every input reads the middle unless set in self.analog."""
        self.on_read(base + 0x10, 2, lambda: self.w16(base + 0x10, self.r16(base + 0x10) | 0xF000))
        for a in range(base + 0x280, base + 0x300, 2):
            self.on_read(a, 2, lambda a=a: self.w16(a, self.analog.get(a, 0x200)))

    def tick(self):
        self.polls += 1
        return self.now + self.polls // 2

    def time_base(self):
        t = self.tick()
        self.w32(TB_LOW, t)
        self.w32(TB_HIGH, t >> 32)

    def on_device_read(self, uc, access, address, size, value, _):
        action = self.reads.get(address)
        if action:
            action()

    def on_time_base_flags(self, uc, access, address, size, value, _):
        """The reference flags are cleared by writing ones."""
        self.tb_flags &= ~(value & 0xC0)

    def on_exception(self, uc, number, _):
        self.exceptions.append((number, uc.reg_read(UC_PPC_REG_PC)))
        if len(self.exceptions) > 20:
            uc.emu_stop()

    def on_unmapped(self, uc, access, address, size, value, _):
        self.unmapped[(address & ~0xFFF, uc.reg_read(UC_PPC_REG_PC))] += 1
        uc.mem_map(address & ~0xFFF, 0x1000)
        return True

    def on_idle(self, uc, address, size, _):
        self.idle += 1

    def on_idle_end(self, uc, address, size, _):
        if self.idle > 1:
            uc.emu_stop()

    def until_timer(self):
        """Microseconds that can pass at once while the program is idle."""
        if self.can.waiting or self.can_b.waiting or self.sci.to_program:
            return SLICE
        ahead = (self.r32(ref) - self.now & 0xFFFFFFFF for ref in (TBREF0, TBREF1))
        return max(SLICE, min(IDLE_STEP, *ahead))

    def pending(self):
        """SIPEND from all sources; bit 31 is IRQ0, then LVL0, IRQ1, LVL1 and so on."""
        lines = 0
        scr = self.r16(TBSCR)
        for ref, flag, enable in ((TBREF0, 0x80, 8), (TBREF1, 0x40, 4)):
            crossed = self.now - self.r32(ref) & 0xFFFFFFFF
            if crossed <= self.now - self.looked + SLICE and self.fired.get(ref) != self.r32(ref):
                self.fired[ref] = self.r32(ref)
                self.tb_flags |= flag
            if self.tb_flags & flag and scr & enable:
                level = 8 - (scr >> 8).bit_length()
                lines |= 1 << 30 - 2 * level
        self.looked = self.now
        self.w16(TBSCR, scr & 0xFF3F | self.tb_flags)
        pit = self.r16(PISCR)                   # the program uses it to interrupt itself, with a count of 0
        if pit & 5 == 5 and pit >> 8:
            lines |= 1 << 30 - 2 * (8 - (pit >> 8).bit_length())
        for can in (self.can, self.can_b):
            level = can.interrupt()
            if level is not None:
                lines |= 1 << 30 - 2 * level
        if self.now // FRAME != self.frame:
            self.frame, self.frame_line = self.now // FRAME, True
        if self.frame_line:
            lines |= FRAME_LINE
        for source in self.lines:
            lines |= source()
        return lines

    def go_to(self, address):
        """For a hook: stops here and goes on there."""
        self.next = address
        self.uc.emu_stop()

    def go(self, count):
        self.uc.emu_start(self.pc, 0x7F0000, count=count)
        self.pc = self.uc.reg_read(UC_PPC_REG_PC) if self.next is None else self.next
        self.next = None

    def run(self, microseconds):
        uc, end = self.uc, self.now + microseconds
        while self.now < end:
            self.idle = 0
            self.go(SLICE * PER_MICROSECOND)
            self.now += self.until_timer() if self.idle > 1 else SLICE + self.polls // 2
            self.polls = 0
            self.can.step()
            self.can_b.step()
            self.sci.step()
            self.interrupt()

    def interrupt(self):
        """Takes a pending interrupt, looking for the few instructions between EIE and EID if need be."""
        uc = self.uc
        lines = self.pending()
        self.w32(SIPEND, lines)
        for _ in range(120):
            allowed = lines & self.r32(SIMASK)
            if not allowed:
                return
            if uc.reg_read(UC_PPC_REG_MSR) & EE and self.whole():
                break
            self.go(1)
        else:
            return
        index = 31 - (allowed.bit_length() - 1)
        self.w32(SIVEC, index << 26)
        if 1 << 31 - index == FRAME_LINE:
            self.frame_line = False
        msr = uc.reg_read(UC_PPC_REG_MSR)
        self.w32(OLD_PC, self.pc)
        self.w32(OLD_MSR, msr)
        uc.reg_write(UC_PPC_REG_MSR, msr & ~EE)
        self.pc = TAKE_INTERRUPT

    def whole(self):
        """Not in the middle of one of the small routines, where a register is put aside."""
        return not TAKE_INTERRUPT <= self.pc < STUBS_END or STUBS <= self.pc and (self.pc - STUBS) % 24 in (0, 20)

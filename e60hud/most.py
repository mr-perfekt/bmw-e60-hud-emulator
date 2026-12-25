"""The MOST side: hands the iDrive's drawing commands to the firmware's own dispatcher, in the task that serves the
network. There is no network controller here, so the firmware's answers are dropped where it would send them.
"""
import collections
import struct

from unicorn import UC_HOOK_CODE
from unicorn.ppc_const import UC_PPC_REG_3, UC_PPC_REG_4, UC_PPC_REG_LR

SERVICE, DISPATCH, SEND_ANSWER, DROP_ANSWER = 0x82EF6C, 0x825E3C, 0x829FC0, 0x82A704
BACK, MESSAGE, ANSWER, ROOM = 0x3E00, 0x7200, 0x7600, 0x300
IDRIVE, HUD_TERMINAL, SET = 0x0100, 0x82, 6


class Most:
    def __init__(self, core):
        self.core, self.waiting, self.home = core, collections.deque(), None
        for address, action in ((SERVICE, self.serve), (BACK, self.back), (SEND_ANSWER, self.answered),
                                (DROP_ANSWER, self.answered)):
            core.uc.hook_add(UC_HOOK_CODE, lambda uc, at, size, _, action=action: action(uc), None, address, address)

    def send(self, function, data):
        self.waiting.append((function, bytes(data)))

    def serve(self, uc):
        if self.waiting and self.home is None:
            self.home = uc.reg_read(UC_PPC_REG_LR)
            self.call(uc)

    def call(self, uc):
        function, data = self.waiting.popleft()
        header = struct.pack('>HBBHBxH', IDRIVE, HUD_TERMINAL, 0, function, SET, len(data))
        uc.mem_write(MESSAGE, bytes(ROOM))
        uc.mem_write(ANSWER, bytes(ROOM))
        uc.mem_write(MESSAGE + 4, header + data)
        uc.reg_write(UC_PPC_REG_3, ANSWER)
        uc.reg_write(UC_PPC_REG_4, MESSAGE)
        uc.reg_write(UC_PPC_REG_LR, BACK)
        self.core.go_to(DISPATCH)

    def back(self, uc):
        if self.waiting:
            self.call(uc)
        else:
            uc.reg_write(UC_PPC_REG_LR, self.home)
            self.home = None
            self.core.go_to(SERVICE)

    def answered(self, uc):
        if uc.reg_read(UC_PPC_REG_3) == ANSWER:
            self.core.go_to(uc.reg_read(UC_PPC_REG_LR))

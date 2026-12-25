"""The HUD's coding blocks, written where the firmware keeps them (its standby memory)."""
SIZES = {0x3010: 0x30, 0x3015: 0x15, 0x3017: 0x3F, 0x301A: 0x15, 0x301C: 0x3F, 0x3020: 0x44, 0x3022: 0x3A, 0x3025: 0x17,
         0x302A: 0x40, 0x3030: 0x18, 0x3035: 0x38, 0x303A: 0x0E, 0x3040: 0x20, 0x3045: 0x08, 0x304A: 0x08, 0x3055: 0x23,
         0x305A: 0x07, 0x3060: 0x14, 0x3070: 0x1A, 0x3075: 0x0D}
POINTERS, STATES = 0x400C08, 0x3FF000
CODED = 0x80

CONTENTS, FUNCTIONS, M_VIEW = 0x3025, 0x305A, 0x3070
AT_FIRST = 0x5F                 # contents when nobody has chosen any, a bit each: all but M View
# cruise control with a set speed, lane departure warning in the looks A and D, turn signals always; no phone and no
# entertainment, which nobody here would send
WITH = bytes.fromhex('40 FF 92 71 51 CA')
AUTOMATIC = 0xFE
# seven engine speeds in steps of 50 rpm, then their seven places on the arc; without them M View draws no scale
ARC = bytes.fromhex('0E 3C 64 9B 9F A2 A5  D2 B4 87 3B 2E 21 14')
ARC_TIMES = bytes.fromhex('0A 10 80 19')


def write(core, block, body):
    """body: everything after the check sum, which is the XOR of it."""
    n = list(SIZES).index(block)
    body = bytes(body).ljust(SIZES[block] - 1, b'\xFF')
    check = 0
    for b in body:
        check ^= b
    core.uc.mem_write(core.r32(POINTERS + 4 * n), bytes((check,)) + body)
    core.uc.mem_write(STATES + n, bytes((core.r8(STATES + n) | CODED,)))


def write_all(core):
    write(core, FUNCTIONS, WITH)
    # one byte for each of five keys, after one for all
    write(core, CONTENTS, [0xFF] + [0] * 5 + [0xFF] + [AT_FIRST] * 5 + [0xFF] + [0] * 5)
    write(core, M_VIEW, bytes((AUTOMATIC,)) + ARC + ARC_TIMES)

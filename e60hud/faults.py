"""The Check Control messages the HUD's program knows, read from its own memory."""
NUMBERS, OPTIONS, TEXTS = 0x401778, 0x400D78, 0x403A4C
COUNT, LINES, LONGEST = 1000, 3, 80
SHOWN = 2                       # in the seventh byte of a message's options: the HUD shows it


def text(core, at):
    return bytes(core.uc.mem_read(at, LONGEST)).split(b'\0')[0].decode('latin-1').strip()


def known(core):
    """[(number, text)] in the language that is set."""
    texts, found = core.r32(TEXTS), []
    for number in range(1, COUNT):
        n = core.r16(NUMBERS + 2 * number)
        if n and core.r8(OPTIONS + 8 * n + 6) & SHOWN:
            lines = (text(core, core.r32(texts + 4 * (LINES * n + line))) for line in range(LINES))
            found.append((number, ' '.join(filter(None, lines))))
    return [(number, words) for number, words in found if words]

"""Keeps a HUD on disk as it is a moment before it reads its coding, so that only the first start takes long."""
import hashlib
import os
import pickle
from pathlib import Path

from unicorn import ppc_const

from .car import Car
from .core import Core

BEFORE_CODING = 6250            # ms after power on
MEMORY = ((0x7000, 0x1000), (0x2F0000, 0x20000), (0x380000, 0x10000), (0x3F0000, 0x10000), (0x400000, 0x100000),
          (0x8000000, 0x400000))
NAMES = [*map(str, range(32)), *('FPR%d' % n for n in range(32)), 'CR', 'LR', 'CTR', 'XER', 'MSR', 'FPSCR']
REGISTERS = [getattr(ppc_const, 'UC_PPC_REG_' + name) for name in NAMES]
KEPT = {'core': ('pc', 'now', 'tb_flags', 'looked', 'fired', 'frame', 'frame_line'),
        'can': ('flags', 'read'), 'can_b': ('flags', 'read'),
        'display': ('palette', 'colour_at'), 'sci': ('to_program', 'byte', 'frame', 'quiet', 'last', 'offered',
                                                                 'lamp'),
        'car': ('count', 'known', 'answer', 'last_token')}


def parts(core, car):
    return {'core': core, 'can': core.can, 'can_b': core.can_b, 'display': core.display, 'sci': core.sci, 'car': car}


def version():
    """A snapshot is good only for the code that made it."""
    code = hashlib.sha256()
    for path in sorted(Path(__file__).parent.glob('*.py')):
        if path.stem in ('core', 'can', 'sci', 'most', 'display', 'car', 'snapshot'):
            code.update(path.read_bytes())
    return code.hexdigest()


def save(core, car, path):
    kept = {name: {key: getattr(part, key) for key in KEPT[name]} for name, part in parts(core, car).items()}
    state = {'version': version(), 'memory': [(at, bytes(core.uc.mem_read(at, size))) for at, size in MEMORY],
             'registers': [(r, core.uc.reg_read(r)) for r in REGISTERS], 'parts': kept}
    part = path.with_suffix('.part')
    part.write_bytes(pickle.dumps(state))
    os.replace(part, path)


def load(core, car, path):
    """Whether there was one."""
    if not path.exists():
        return False
    state = pickle.loads(path.read_bytes())
    if state['version'] != version():
        return False
    for at, data in state['memory']:
        core.uc.mem_write(at, data)
    for register, value in state['registers']:
        core.uc.reg_write(register, value)
    for name, part in parts(core, car).items():
        for key, value in state['parts'][name].items():
            setattr(part, key, value)
    return True


def before_coding(firmware, cache):
    core = Core(*firmware)
    car = Car(core)
    path = Path(cache) / 'start'
    if not load(core, car, path):
        car.run(BEFORE_CODING)
        save(core, car, path)
    return core, car

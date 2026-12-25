"""The HUD's firmware in a process of its own, no faster than real time.

inbox:   ('set', {name of a value of the car: value}), ('fault', number, on), ('stop',)
outbox:  {'picture': RGB bytes} and {'faults': [(number, text)]}, or {'error': text}
"""
import multiprocessing
import queue
import time
import traceback

from . import coding, faults
from .flash import FirmwareError, load
from .snapshot import before_coding

STEP = 40                       # ms
BEHIND = 0.5                    # seconds after which a slow computer gives up catching up
READY = 0x4420E8                # set when the display has started


def work(inbox, outbox, folder, cache, values):
    try:
        run(inbox, outbox, folder, cache, values)
    except FirmwareError as error:
        outbox.put({'error': str(error)})
    except Exception:
        outbox.put({'error': traceback.format_exc()})


def run(inbox, outbox, folder, cache, values):
    core, car = before_coding(load(folder, cache), cache)
    coding.write_all(core)
    glass, texts, due = True, None, time.monotonic()
    window = multiprocessing.parent_process()
    # A window that was killed says no 'stop'; without this the firmware would run on forever.
    while window.is_alive():
        while not inbox.empty():
            what, *rest = inbox.get()
            if what == 'stop':
                outbox.cancel_join_thread()
                return
            if what == 'set':
                values.update(rest[0])
            else:
                car.check_control(*rest)
        for name, value in values.items():
            if name == 'glass':
                glass = value
            else:
                setattr(car, name, value)
        car.run(STEP)
        if core.exceptions:
            raise RuntimeError('The firmware stopped at %#x' % core.exceptions[0][1])
        news = {'picture': core.display.screen(glass)}
        if core.r8(READY) and core.r32(faults.TEXTS) != texts:
            texts = core.r32(faults.TEXTS)
            news['faults'] = faults.known(core)
        tell(outbox, news)
        due += STEP / 1000
        ahead = due - time.monotonic()
        if ahead > 0:
            time.sleep(ahead)
        elif -ahead > BEHIND:
            due = time.monotonic()
    outbox.cancel_join_thread()


def tell(outbox, news):
    """A picture nobody has time for is dropped, the list of faults is not."""
    if 'faults' in news:
        outbox.put(news)
        return
    try:
        outbox.put_nowait(news)
    except queue.Full:
        pass


class Hud:
    def __init__(self, folder, cache, values):
        there = multiprocessing.get_context('spawn')
        self.inbox, self.outbox = there.Queue(), there.Queue(3)
        self.process = there.Process(target=work, args=(self.inbox, self.outbox, folder, cache, values), daemon=True)
        self.process.start()

    def tell(self, *what):
        self.inbox.put(what)

    def news(self):
        """Everything new, the newest picture only."""
        got = {}
        try:
            while True:
                got.update(self.outbox.get_nowait())
        except queue.Empty:
            return got

    def stop(self):
        self.tell('stop')
        self.process.join(3)
        if self.process.is_alive():
            self.process.kill()

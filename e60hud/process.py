"""The HUD's firmware in a process of its own, no faster than real time.

inbox:   {name of a value of the car: value}, or None to stop
outbox:  {'picture': RGB bytes}, {'faults': [(number, text)]} and {'held': seconds the button is down},
         or {'error': text}
"""
import multiprocessing
import queue
import time
import traceback

from . import coding, faults
from .car import READY
from .display import SCREEN_HEIGHT, SCREEN_WIDTH
from .flash import FirmwareError, load
from .snapshot import before_coding

STEP = 40                       # ms
PRESS = 160                     # ms of the firmware's time the button stays as it is, so that it sees every click
BEHIND = 0.5                    # seconds after which a slow computer gives up catching up
SERVICE_MENU, RESET_ASKED = 0x471590, 0x1AA     # its state; the program then waits for a reset that never comes here
DARK = bytes(3 * SCREEN_WIDTH * SCREEN_HEIGHT)


def work(inbox, outbox, folder, cache, values):
    try:
        run(inbox, outbox, folder, cache, values)
    except FirmwareError as error:
        outbox.put({'error': str(error)})
    except Exception:
        outbox.put({'error': traceback.format_exc()})


def switched_on(folder, cache):
    core, car = before_coding(load(folder, cache), cache)
    coding.write_all(core)
    return core, car


def run(inbox, outbox, folder, cache, values):
    core, car = switched_on(folder, cache)
    glass, texts, shown, skipped, due = True, None, None, 0, time.monotonic()
    clock, next_change, pressed = 0, 0, None
    window = multiprocessing.parent_process()
    # A window that was killed says no 'stop'; without this the firmware would run on forever.
    while window.is_alive():
        while clock >= next_change and not inbox.empty():
            told = inbox.get()
            if told is None:
                outbox.cancel_join_thread()
                return
            if 'button' in told:
                next_change, pressed = clock + PRESS, clock if told['button'] else None
            values.update(told)
        for name, value in values.items():
            if name == 'glass':
                glass = value
            elif name == 'skipped':
                if value > skipped:
                    car.route.next()
                skipped = value
            else:
                setattr(car, name, value)
        car.run(STEP)
        clock += STEP
        if core.r32(SERVICE_MENU) == RESET_ASKED:
            core, car = switched_on(folder, cache)
        if core.exceptions:
            raise RuntimeError('The firmware stopped at %#x' % core.exceptions[0][1])
        picture, news = core.display.screen(glass) if core.sci.lamp else DARK, {}
        if picture != shown:            # to redraw one costs the window as much as the firmware needs to run
            news['picture'] = picture
        if core.r8(READY) and core.r32(faults.TEXTS) != texts:
            texts = core.r32(faults.TEXTS)
            news['faults'] = faults.known(core)
        if pressed is not None:         # in the firmware's time, which falls behind on a slow computer
            news['held'] = (clock - pressed) / 1000
        if news and tell(outbox, news):
            shown = picture
        due += STEP / 1000
        ahead = due - time.monotonic()
        if ahead > 0:
            time.sleep(ahead)
        elif -ahead > BEHIND:
            due = time.monotonic()
    outbox.cancel_join_thread()


def tell(outbox, news):
    """A picture nobody has time for is dropped, the list of faults is not. True if it went out."""
    if 'faults' in news:
        outbox.put(news)
        return True
    try:
        outbox.put_nowait(news)
        return True
    except queue.Full:
        return False


class Hud:
    def __init__(self, folder, cache, values):
        there = multiprocessing.get_context('spawn')
        self.inbox, self.outbox = there.Queue(), there.Queue(3)
        self.process = there.Process(target=work, args=(self.inbox, self.outbox, folder, cache, values), daemon=True)
        self.process.start()

    def tell(self, values):
        self.inbox.put(values)

    def news(self):
        """Everything new, the newest picture only."""
        got = {}
        try:
            while True:
                got.update(self.outbox.get_nowait())
        except queue.Empty:
            return got

    def stop(self):
        self.tell(None)
        self.process.join(3)
        if self.process.is_alive():
            self.process.kill()

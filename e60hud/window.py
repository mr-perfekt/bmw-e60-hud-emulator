"""The window: the HUD's picture, and below it what the car does."""
import time
import tkinter as tk
from tkinter import ttk

from PIL import Image

from .car import (ACTIVE_CRUISE, AHEAD, CHECK_CONTROL, CRUISE, CRUISE_STATES, DISTANCES, GEARS, LANE_WARNING, LANES,
                  LANGUAGES, M_VIEW, NAVIGATION, ROUTES, SPEED, TURN_SIGNALS)
from .display import SCREEN_HEIGHT, SCREEN_WIDTH
from .picture import SIZES, Picture
from .process import Hud

ZOOM, EVERY = 2, 30             # ms
# as in the iDrive, which has no item for the speed and always asks for it
MENU = (('Driver assistance', ACTIVE_CRUISE | CRUISE | LANE_WARNING, True), ('Navigation', NAVIGATION, True),
        ('Check Control', CHECK_CONTROL, True), ('M View', M_VIEW, False))
IDLE, TOP = 800, 8250           # rpm of a run up
UP, DOWN = 2000, 4000           # rpm a second
# what letting go of the button does after so many seconds, with some room above the firmware's own times
PRESSES = ((10.6, 'open or leave the service menu'), (6.5, 'leave the service menu'), (2.4, 'open or choose'),
           (0, 'next, or projection on and off'))
HINT = 'click: next; 3 s: open; 8 s: leave; 11 s: service menu'


class Window:
    def __init__(self, folder, cache):
        self.root = tk.Tk()
        self.root.title('BMW E60 head-up display')
        self.root.resizable(False, False)
        self.picture = Picture(self.root, SCREEN_WIDTH, SCREEN_HEIGHT, ZOOM)
        self.picture.pack()
        row = self.row()
        self.message = ttk.Label(row, text='Starting the firmware ...', wraplength=SCREEN_WIDTH * ZOOM - 230)
        self.message.pack(side='left')
        for size in reversed(SIZES):
            ttk.Radiobutton(row, text=size, value=size, variable=self.picture.size).pack(side='right', padx=4)

        row = self.row()
        self.speed = self.slider(row, 'Road speed, km/h', 0, 330, 1, 50)
        self.set_speed = self.slider(row, 'Set speed of the cruise control', 10, 250, 1, 120)
        row = self.row()
        self.rpm = self.slider(row, 'Engine speed, rpm (M View)', 0, 9000, 10, IDLE)
        self.warning = self.slider(row, 'Warning field from, rpm (M View)', 4000, 9000, 50, 7750)

        row = self.row()
        self.gear = self.choice(row, 'Gear', GEARS, 'none', 5)
        self.turn = self.choice(row, 'Turn signal', TURN_SIGNALS, 'off', 7)
        self.lanes = self.choice(row, 'Lane departure', LANES, 'off', 5)
        self.unit = self.choice(row, 'Unit', ('km/h', 'mph'), 'km/h', 5)
        ttk.Button(row, text='Rev up', command=self.rev).pack(side='right')

        row = self.row()
        self.cruise = self.choice(row, 'Cruise control', CRUISE_STATES, 'off', 10)
        self.distance = self.choice(row, 'Distance (ACC)', DISTANCES, 'none', 5)
        self.ahead = self.choice(row, 'Car ahead (ACC)', AHEAD, 'none', 13)

        row = self.row()
        self.guidance = self.choice(row, 'Route demo', ROUTES, 'off', 11)
        self.skipped = 0
        ttk.Button(row, text='Next', command=self.skip).pack(side='left')
        self.button, self.pressed = ttk.Button(row, text='HUD button'), False
        self.button.pack(side='right')
        self.button.bind('<ButtonPress-1>', self.press)
        self.button.bind('<ButtonRelease-1>', self.release)
        place = ttk.Frame(row)
        place.pack(side='right', padx=6)
        self.hint = ttk.Label(place, text=HINT)
        self.hint.grid(sticky='w')
        # the longest of its texts: a shorter one must not narrow the window
        place.columnconfigure(0, minsize=self.hint.winfo_reqwidth())

        row = self.row()
        ttk.Label(row, text="The driver's menu:").pack(side='left')
        self.menu = [(self.box(row, name, on), bits) for name, bits, on in MENU]
        self.glass = self.box(row, 'As on the glass', True, 'right')

        self.faults, self.listed, self.on = [], [], []
        self.fault_controls()

        self.run_up, self.told = None, None
        self.hud = Hud(folder, cache, self.values())
        self.root.protocol('WM_DELETE_WINDOW', self.close)

    def row(self):
        row = ttk.Frame(self.root)
        row.pack(fill='x', padx=12, pady=4)
        return row

    @staticmethod
    def slider(row, text, low, high, step, value):
        scale = tk.Scale(row, label=text, from_=low, to=high, resolution=step, orient='horizontal')
        scale.set(value)
        scale.pack(side='left', fill='x', expand=True, padx=(0, 6))
        return scale

    @staticmethod
    def choice(row, text, values, value, width):
        ttk.Label(row, text=text).pack(side='left')
        box = ttk.Combobox(row, values=list(values), state='readonly', width=width)
        box.set(value)
        box.pack(side='left', padx=(4, 12))
        return box

    @staticmethod
    def box(row, text, on, side='left'):
        value = tk.BooleanVar(value=on)
        ttk.Checkbutton(row, text=text, variable=value).pack(side=side, padx=6)
        return value

    def fault_controls(self):
        row = self.row()
        ttk.Label(row, text='Check Control message, number or words:').pack(side='left')
        self.wanted = tk.StringVar()
        self.wanted.trace_add('write', lambda *_: self.list_faults())
        field = ttk.Entry(row, textvariable=self.wanted, width=20)
        field.pack(side='left', padx=6)
        field.bind('<Return>', lambda _: self.add_faults())
        self.language = self.choice(row, 'Language', LANGUAGES, 'English (UK)', 12)
        row = self.row()
        self.known = self.fault_list(row, 'All messages', 'Add', self.add_faults)
        self.active = self.fault_list(row, 'Active, shown in turn', 'Remove', self.remove_faults)

    @staticmethod
    def fault_list(row, title, verb, action):
        side = ttk.Frame(row)
        side.pack(side='left', fill='both', expand=True, padx=(0, 6))
        ttk.Label(side, text=title).pack(anchor='w')
        ttk.Button(side, text=verb, command=action).pack(side='bottom', anchor='w', pady=(4, 0))
        box = tk.Listbox(side, height=6, exportselection=False, selectmode='extended')
        box.pack(side='left', fill='both', expand=True)
        bar = ttk.Scrollbar(side, command=box.yview)
        bar.pack(side='right', fill='y')
        box.config(yscrollcommand=bar.set)
        box.bind('<Double-Button-1>', lambda _: action())
        return box

    @staticmethod
    def fill(box, faults):
        box.delete(0, 'end')
        for number, text in faults:
            box.insert('end', '%4d  %s' % (number, text))

    def list_faults(self):
        """Those with the number, or with all the words."""
        words = self.wanted.get().lower().split()
        if len(words) == 1 and words[0].isdigit():
            self.listed = [f for f in self.faults if str(f[0]) == words[0]]
        else:
            self.listed = [f for f in self.faults if all(word in f[1].lower() for word in words)]
        self.fill(self.known, self.listed)
        if self.listed:
            self.known.selection_set(0)

    def list_active(self):
        texts = dict(self.faults)
        self.fill(self.active, [(number, texts.get(number, '')) for number in self.on])

    def add_faults(self):
        chosen = [self.listed[n][0] for n in self.known.curselection()]
        self.on += [number for number in chosen if number not in self.on]
        self.list_active()

    def remove_faults(self):
        """The chosen ones, or all if none is chosen."""
        chosen = self.active.curselection() or range(len(self.on))
        self.on = [number for n, number in enumerate(self.on) if n not in chosen]
        self.list_active()

    def values(self):
        return {'rpm': self.rpm.get(), 'speed': self.speed.get(), 'warning': self.warning.get(),
                'cruise': self.cruise.get(), 'set_speed': self.set_speed.get(), 'distance': self.distance.get(),
                'ahead': self.ahead.get(), 'lanes': self.lanes.get(), 'gear': self.gear.get(), 'turn': self.turn.get(),
                'miles': self.unit.get() == 'mph', 'language': self.language.get(), 'glass': self.glass.get(),
                'faults': list(self.on), 'guidance': self.guidance.get(), 'skipped': self.skipped,
                'contents': SPEED | sum(bits for value, bits in self.menu if value.get())}

    def skip(self):
        self.skipped += 1

    def press(self, _):
        self.pressed = True
        self.hud.tell({'button': True})

    def release(self, _):
        self.pressed = False
        self.hud.tell({'button': False})
        self.hint.config(text=HINT)

    def rev(self):
        self.run_up = time.monotonic()

    def revved(self):
        passed, rise = time.monotonic() - self.run_up, (TOP - IDLE) / UP
        if passed < rise:
            return IDLE + passed * UP
        speed = TOP - (passed - rise) * DOWN
        if speed > IDLE:
            return speed
        self.run_up = None
        return IDLE

    def refresh(self):
        if self.run_up:
            self.rpm.set(int(self.revved()))
        values = self.values()
        if values != self.told:
            self.hud.tell(values)
            self.told = values
        news = self.hud.news()
        if self.pressed and 'held' in news:
            held = news['held']
            self.hint.config(text='%.1f s: %s' % (held, next(text for least, text in PRESSES if held >= least)))
        if 'picture' in news:
            self.picture.show(Image.frombytes('RGB', (SCREEN_WIDTH, SCREEN_HEIGHT), news['picture']))
        if 'faults' in news:
            self.faults = news['faults']
            self.list_faults()
            self.list_active()
            self.message.config(text='The firmware is running and knows %d Check Control messages.' % len(self.faults))
        if 'error' in news:
            self.message.config(text=news['error'])
        self.again = self.root.after(EVERY, self.refresh)

    def close(self):
        self.root.after_cancel(self.again)
        self.hud.stop()
        self.root.destroy()

    def run(self):
        self.refresh()
        self.root.mainloop()

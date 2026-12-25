"""The display's picture in the window: large and smooth, or point for point.

On a Mac's Retina display Tk counts in pairs of the screen's points and smooths what it draws. For a picture point for
point a view of the system's own is laid over the window there.
"""
import ctypes
import ctypes.util
import sys
import tkinter as tk

from PIL import Image, ImageTk

LARGE = 'large'
SIZES = {LARGE: None, '100%': 1, '2x': 2}      # points of the screen for one of the picture
STRETCH, BYTES, COLOURS = 1, 3, b'NSDeviceRGBColorSpace'
BITMAP = ('initWithBitmapDataPlanes:pixelsWide:pixelsHigh:bitsPerSample:samplesPerPixel:hasAlpha:isPlanar:'
          'colorSpaceName:bytesPerRow:bitsPerPixel:')
Id, Long, Bool = ctypes.c_void_p, ctypes.c_long, ctypes.c_bool


class Rect(ctypes.Structure):
    _fields_ = [(name, ctypes.c_double) for name in ('x', 'y', 'width', 'height')]


class Overlay:
    """An NSImageView over a Tk window."""

    def __init__(self, title):
        self.objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library('objc'))
        self.objc.objc_getClass.restype = self.objc.sel_registerName.restype = Id
        self.view = None
        windows = self.ask(self.ask(self.named('NSApplication'), 'sharedApplication'), 'windows')
        for i in range(self.ask(windows, 'count', Long)):
            self.window = self.ask(windows, 'objectAtIndex:', Id, Long(i))
            name = self.ask(self.ask(self.window, 'title'), 'UTF8String', ctypes.c_char_p)
            if name and name.decode() == title:
                return
        raise LookupError('no window ' + title)

    def named(self, name):
        return self.objc.objc_getClass(name.encode())

    def ask(self, thing, what, gives=Id, *values):
        send = ctypes.CFUNCTYPE(gives, Id, Id, *map(type, values))(('objc_msgSend', self.objc))
        return send(thing, self.objc.sel_registerName(what.encode()), *values)

    def new(self, name, how='init', *values):
        return Id(self.ask(self.ask(self.named(name), 'alloc'), how, Id, *values))

    def density(self):
        """Points of the screen in one of Tk's, along one side."""
        return self.ask(self.window, 'backingScaleFactor', ctypes.c_double)

    def show(self, image, x, y):
        """x, y: the upper left corner in the window, in Tk's points."""
        width, height = image.width / self.density(), image.height / self.density()
        content = self.ask(self.window, 'contentView')
        if not self.ask(content, 'isFlipped', Bool):
            y = self.ask(content, 'frame', Rect).height - y - height
        if not self.view:
            self.view = self.new('NSImageView')
            self.ask(self.view, 'setImageScaling:', None, Long(STRETCH))
            self.ask(content, 'addSubview:', None, self.view)
        self.ask(self.view, 'setFrame:', None, Rect(x, y, width, height))
        self.ask(self.view, 'setHidden:', None, Bool(False))
        colours = Id(self.ask(self.named('NSString'), 'stringWithUTF8String:', Id, ctypes.c_char_p(COLOURS)))
        bitmap = self.new('NSBitmapImageRep', BITMAP, Id(None), Long(image.width), Long(image.height), Long(8),
                          Long(BYTES), Bool(False), Bool(False), colours, Long(image.width * BYTES), Long(8 * BYTES))
        ctypes.memmove(self.ask(bitmap, 'bitmapData'), image.tobytes(), image.width * image.height * BYTES)
        native = self.new('NSImage')
        self.ask(native, 'addRepresentation:', None, bitmap)
        self.ask(self.view, 'setImage:', None, native)
        self.ask(bitmap, 'release', None)
        self.ask(native, 'release', None)

    def hide(self):
        if self.view:
            self.ask(self.view, 'setHidden:', None, Bool(True))


class Picture(tk.Frame):
    def __init__(self, parent, width, height, zoom):
        super().__init__(parent, bg='black', width=width * zoom, height=height * zoom)
        self.zoom, self.image, self.overlay = zoom, Image.new('RGB', (width, height)), None
        self.label = tk.Label(self, bg='black', borderwidth=0)
        self.label.place(relx=0.5, rely=0.5, anchor='center')
        self.size = tk.StringVar(value=LARGE)
        self.size.trace_add('write', lambda *_: self.draw())
        self.bind('<Configure>', lambda _: self.draw())
        self.draw()

    def show(self, image):
        self.image = image
        self.draw()

    def draw(self):
        points = SIZES[self.size.get()]
        if points:
            image = self.image.resize((self.image.width * points, self.image.height * points), Image.NEAREST)
        else:
            image = self.image.resize((self.image.width * self.zoom, self.image.height * self.zoom), Image.BILINEAR)
        if points and sys.platform == 'darwin':
            self.overlay = self.overlay or Overlay(self.winfo_toplevel().title())
            self.shown = ''
            self.overlay.show(image, *self.corner(image))
        else:
            self.shown = ImageTk.PhotoImage(image)
            if self.overlay:
                self.overlay.hide()
        self.label.config(image=self.shown)

    def corner(self, image):
        window, density = self.winfo_toplevel(), self.overlay.density()
        return (self.winfo_rootx() - window.winfo_rootx() + (self.winfo_width() - image.width / density) // 2,
                self.winfo_rooty() - window.winfo_rooty() + (self.winfo_height() - image.height / density) // 2)

"""Starts the window: python -m e60hud [FOLDER WITH THE FIRMWARE]"""
import argparse
import sys
from pathlib import Path

from .flash import DATA, PROGRAM, FirmwareError, find

CACHE = Path(__file__).resolve().parent.parent / 'cache'
REMEMBERED = CACHE / 'folder.txt'


def folder_of(given):
    """The folder from the command line, the one of the last time, or one the user picks."""
    if given:
        return given
    if REMEMBERED.exists():
        return REMEMBERED.read_text(encoding='utf-8')
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    picked = filedialog.askdirectory(title='The folder with %s and %s' % (PROGRAM, DATA))
    root.destroy()
    if not picked:
        raise FirmwareError('No folder was chosen')
    return picked


def main():
    parser = argparse.ArgumentParser(prog='e60hud', description='The head-up display of the BMW E60 on a computer.')
    parser.add_argument('folder', nargs='?', help='the folder with your %s and %s' % (PROGRAM, DATA))
    try:
        folder = str(Path(folder_of(parser.parse_args().folder)).expanduser().resolve())
        find(folder)
    except FirmwareError as error:
        sys.exit('%s. The README says which files are needed.' % error)
    CACHE.mkdir(exist_ok=True)
    REMEMBERED.write_text(folder, encoding='utf-8')
    from .window import Window
    Window(folder, CACHE).run()


if __name__ == '__main__':
    main()

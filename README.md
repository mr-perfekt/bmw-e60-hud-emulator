# BMW E60 head-up display emulator

Runs the original firmware of the BMW E60 head-up display (E60, E61, E63, E64) on a computer. The program that
draws the picture is BMW's own, taken from your files; this project only plays the processor, the display controller
and the car around it.

It is meant for looking at what the HUD can show without sitting in the car: speed, M View, Check Control messages,
cruise control, turn signals, route guidance, the service menu.

<img src="docs/window.png" width="600" alt="The window: the picture of the HUD with a motorway exit and active cruise control, below it the controls">

**No BMW software is included, and please do not ask for it.** You need your own copy of these two files:

| File | SHA-256 |
|---|---|
| `9190879A.0pa` | `6c25532bd430bcc14c5b20b029f4f6cbf9f7b2dda34d8b7cca12bf5716815c16` |
| `A9190881.0da` | `124cb1420719512dfa4c45fb8a85aa0c5925882396bedabc864754e992da6f41` |

They are part of BMW's programming data for the E60, in the folder `HUDE60`. Other versions do not work, because the
emulator knows places in exactly this one.

## Start

Python 3.10 or newer with Tk.

    python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt
    .venv/bin/python -m e60hud path/to/HUDE60

On Windows it is `.venv\Scripts\pip` and `.venv\Scripts\python`. Without a path the program asks for the folder; it
remembers the last one. The first start takes a few seconds longer: the firmware is unpacked and started once, and the
result is kept in `cache/`. That folder holds BMW's software, so do not publish it.

So far it has only been tried on a Mac.

## What you can do

- **Road speed, engine speed**, and the engine speed from which the warning field begins. The engine control unit
  lowers that one while the engine is cold.
- **Rev up** runs the engine speed up and down once.
- **Gear:** P, R, N, 1 to 7. The HUD shows it in M View only, and P as an empty place.
- **Cruise control:** the set speed, green while the car keeps it and orange when it is interrupted. With active cruise
  control (ACC) also the distance, in four steps, and the car ahead.
- **Lane departure:** the display of the lane departure warning (KaFAS camera; TLC in BMW's coding): lines when it is
  on, an arrow at each marking it sees. The warning itself is felt in the steering wheel.
- **Turn signals**, **km/h or mph**, and the **language** of the messages.
- **M View** leaves room only for the arc, the speed and the gear; the program hides the rest. A Check Control message
  takes the place of the arc.
- **Route demo:** made-up manoeuvres one after the other: crossroads, roundabouts, exits, the destination, and the plain
  arrow towards it for places without a road to show. The distance falls with the road speed, **Next** skips one. The
  iDrive sends no arrow but polygons, circles and texts for areas of the HUD, and the demo does the same; the junctions,
  the street names and most of the proportions are mine.
- **HUD button:** a short press switches the projection off and on. Held for more than ten seconds it opens the HUD's
  own service menu: identification, test pictures, inputs, voltages, fault memory, reset. There a short press goes to
  the next item, a press of three to five seconds opens or chooses one, and seven to ten seconds leave the menu. While
  the button is held, the window says what letting go would do. From item 3 on it is locked: open "Unlocking" and enter
  the code, which is the sum of the last five digits of the VIN. The HUD here has no VIN, so the code is 0: hold the
  button for three seconds, and once more.
- **large, 100%, 2x:** the size of the picture. At 100% one point of the HUD is one point of your screen, at 2x it is
  two by two, both without smoothing. The HUD has 360 x 180 points.
- **The driver's menu:** the items of the iDrive menu for the HUD. The speed is not among them: the HUD could switch it
  off, but the CIC always asks for it.
- **Check Control messages:** search by number or by words and add as many as you like. The HUD holds only one and
  forgets it after 15 seconds; the car sends all that are active in turn, and so does the emulator. How long each has in
  the car is not known here, 3 seconds is a guess. The list is read from the firmware, so it is in the language that is
  set. The numbers are BMW's Check Control numbers, not the fault codes of a diagnostic tool.
- **As on the glass:** the program draws with blue as well, but in the car none of it is seen: what is pink in
  the picture is orange on the glass.

## What is missing

- Phone, entertainment and a real route, which come over MOST. The network itself is not there: commands are handed to
  the program where it would have taken them from the network.
- The brightness, and most of the second processor of the HUD: it gives its sign of life and switches the lamp.
- The identification in the service menu, which is not in the two files.
- The older kind of ACC, which has a message of its own (`190`) and needs another coding. It looks nearly the same.
- Messages with a value in them, such as a distance.
- Exact timing. The number of instructions per microsecond is a guess.

The coding is fixed: M View available, cruise control with a set speed, lane departure warning in the looks A and D,
turn signals on. It is not the coding of your car.

## Messages on the bus

What this firmware reads from the K-CAN, as far as the emulator uses it. Found by watching the program, so only the
named bits are certain. Bytes count from 0, words are little endian.

| Id | Content |
|---|---|
| `0AA` | bytes 4 and 5: engine speed times 4 |
| `193` | cruise control: byte 0 counter and check; byte 1 set speed; byte 2 bit 0 set for mph, bits 2 and 3 the colour of the set speed (0 orange, 1 green, 2 hidden); byte 3 bit 4 car ahead yellow, bit 6 the same flashing; byte 4 car ahead red (1) or red flashing (2); byte 5 bits 0 to 2 distance (2 to 5), bits 6 and 7 are `01` when switched on |
| `1B4` | bytes 0 and 1: speed times 10 in 12 bits; byte 2 bits 2 to 4 hide the cruise control; byte 7 check |
| `1D2` | byte 0: lever in the low half (1 P, 2 R, 4 N, 8 D), inverted in the high half; byte 1 high half: gear plus 4 |
| `1F6` | turn signals: byte 0 bits 4 and 5: 1 left, 2 right, 3 both; one message for each flash |
| `210` | from the iDrive: byte 0 contents, a bit each: speed, ACC, cruise control, Check Control, navigation, M View; byte 2 bit 1: lane departure warning |
| `211` | the HUD's answer, contents in byte 3 |
| `2F7` | byte 0: language; byte 2 bits 6 and 7: 1 km/h, 2 mph |
| `327` | lane departure warning: byte 0 low half a counter; byte 1 bits 0 and 1: 1 on, bits 2 and 3: 1 right, bits 4 and 5: 1 left |
| `332` | byte 0: start of the warning field in steps of 50 rpm |
| `338` | Check Control: bytes 0 and 1 number; byte 2 is 2 when it appears and 1 when it goes |

## How it works

| File | What it plays |
|---|---|
| `flash.py` | reads the programming files and unpacks the display program (NRV2B) |
| `core.py` | the MPC5xx: [Unicorn](https://www.unicorn-engine.org) with a PowerPC 603e, and what that lacks: interrupts, time base, timers, converters |
| `can.py`, `sci.py` | the two CAN modules; the serial line to the second processor |
| `most.py`, `navigation.py` | the way the iDrive's drawing commands take into the program; the made-up route |
| `display.py` | the Epson S1D13806 with its picture memory and BitBLT engine |
| `car.py` | the other units on the bus |
| `coding.py`, `faults.py` | the coding blocks; the list of messages |
| `snapshot.py`, `process.py`, `window.py`, `picture.py` | the kept start, the process, the window and its picture |

## Tests

    .venv/bin/python -m unittest

Those that need the firmware take the folder of the last start, or the one in `E60_HUD_FIRMWARE`.

## Licence

GPL-2.0-or-later, see `LICENSE`. The project uses Unicorn, which is under the GPL-2.0.

This is a hobby project. It has nothing to do with BMW, and BMW's names belong to BMW.

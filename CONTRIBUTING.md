# Contributing

The whole app is one file, [`batt.pyw`](batt.pyw), on purpose: you can read all of it. Keep it that way unless a
change really needs a second file.

## Run it

```powershell
pip install -r requirements.txt
python batt.pyw --selftest   # no keyboard needed; run before every commit, CI runs it too
pythonw batt.pyw             # run the app
python build.py              # build the installer (with Inno Setup 6) and the one-file app into dist\
```

Python 3.11 or newer, on Windows. Write files with LF line endings.

## Conventions

- Smallest change that fully works. New logic gets an assert in `selftest()`.
- A deliberate shortcut gets a comment: `shortcut: <the limit>, <when to revisit>`. Find them all with
  `git grep -n "shortcut:"`.
- Nothing is assumed about the machine: sizes, scale, theme and fonts are asked of Windows, with a fallback.
- Changes to what you see come with a before and after picture.

## A keyboard that isn't recognised, or a new model

Keyboards are found by what they report (Apple vendor ID, the battery collection `0xFF00`/`0x14`, "Keyboard" in
the name), not from a list of model IDs. If yours isn't found, open a *Keyboard report* issue with the output of:

```powershell
python -c "import hid; [print(d) for d in hid.enumerate() if d['vendor_id'] in (0x4C, 0x5AC)]"
```

Run it with the keyboard connected, and again over USB if you can. Please remove serial numbers.

The Globe and Touch ID keys need two byte patterns in the keyboard's Bluetooth description (`SWAPS` in `batt.pyw`). If the
app never offers to turn them on, say so in the report, with your model number.

## Pull requests

One topic per pull request. Say how you checked it. For anything visible, attach a screenshot cropped to the app.

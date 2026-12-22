# Magic Keyboard Battery

[![CI](https://github.com/codeNinja62/magic-keyboard-battery/actions/workflows/ci.yml/badge.svg)](https://github.com/codeNinja62/magic-keyboard-battery/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/codeNinja62/magic-keyboard-battery)](https://github.com/codeNinja62/magic-keyboard-battery/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Battery level and charging status for Apple's **Magic Keyboard with Touch ID** on Windows, right in the
taskbar, plus the key fixes that make a Mac keyboard comfortable on a PC. Free, no account, no internet.

![The tray icon on a dark and a light taskbar: 92 percent with a bolt while charging, 42 percent, 15 percent in red, and a dash when the keyboard is not connected](docs/icons.png)

## Download

1. Get `MagicKeyboardBattery.exe` from the [latest release](https://github.com/codeNinja62/magic-keyboard-battery/releases/latest).
2. Run it. The exe isn't code-signed, so Windows SmartScreen may warn on first run: choose **More info → Run anyway**.
   The release notes list its SHA256 if you want to check the file.
3. If the icon lands under **Show hidden icons (^)**, drag it onto the taskbar to keep it in view.

No Python needed. Windows 11; Windows 10 is untested.

## What it shows

- The battery percentage in the tray, drawn sharp at the tray's own size, with a bolt beside it while charging.
  Red at 20% or less on battery, and a dash while the keyboard is off or asleep. Hover for details.
- How long the battery should last, or how long until it's full, once the level has moved a few points.
- Notifications at 20% and 10% (or 30% and 10%, only 10%, or never: **Low Battery Alerts** in the menu), and when a
  charge finishes.
- Contrast themes are respected: the icon uses the theme's text colour.

## The menu

Click the icon (left or right) to open the menu; click it again to close it. Every item has a keyboard access key.

![The menu: Battery 92%, About 7 weeks left, Command Key submenu, Use F1–F12 as Special Keys, Use Right Option as Fn, Key Guide, Low Battery Alerts submenu, Bluetooth Settings, Start with Windows, Quit](docs/menu.png)

## The keys

Choose how the Command key behaves from **Command Key** in the menu:

| Mode | What it does |
| --- | --- |
| **Alt (Windows Layout)**, the default | Command is Alt, Option is the Windows key, as on a PC keyboard. |
| **Ctrl (Mac Shortcuts)** | Command+C, V, Z, W and the rest work as on a Mac. Command+Tab switches apps, Command+Q quits. Command+Left / Right go to the start / end of the line, Command+Up / Down to the top / bottom. Option+Left / Right and Option+Delete work a word at a time. Control is the Windows key; Control+Tab is the next tab. |
| **Windows (No Change)** | Every key does what Windows says it does. |

**Use F1–F12 as Special Keys:** F1 F2 brightness (laptop screens), F3 Task View, F4 Search, F5 Voice Typing,
F6 Notifications, F7–F9 media, F10 mute, F11 F12 volume. Right Option+F-key types the plain F-key (F5 to refresh).

**Use Right Option as Fn:** Right Option+Delete is forward delete; Right Option+arrows are Home, End, Page Up and
Page Down. Turn it off if you type with AltGr.

**Lock the PC:** Option+L (Windows Layout), Control+L (Mac Shortcuts), Command+L (No Change).

**Key Guide** in the menu shows the keys as you've set them, with the other settings under **Other Settings**.

<img src="docs/key-guide.png" width="570" alt="The Key Guide: Command Key: Alt (Windows Layout) as the heading, the keys in use below it, and Other Settings collapsed">

## Supported keyboards

| Keyboard | Bluetooth | USB cable |
| --- | --- | --- |
| Magic Keyboard with Touch ID | Tested | Expected |
| Magic Keyboard, Magic Keyboard with Numeric Keypad, Touch ID and Numeric Keypad (all generations) | Expected | Expected |

"Expected" means it should be found by the rule below, but nobody has confirmed it on that model yet. If you have
one, a [Keyboard report](https://github.com/codeNinja62/magic-keyboard-battery/issues/new/choose) takes a minute and
turns it into "Tested". Magic Trackpad and Magic Mouse are not supported.

**How a keyboard is recognised.** Not from a list of model IDs, which goes stale with every new model. The app
accepts any device from Apple's Bluetooth or USB vendor ID that has the battery collection (`0xFF00`/`0x14`) and
"Keyboard" in its name. Trackpads and mice carry the same collection, so the name is what tells them apart. Other
open-source battery tools match fixed product IDs, so each new model needs a code change.

## Known limits

- **The fn and Touch ID keys do nothing.** Windows keeps that part of the keyboard to itself, so no app can see
  them; Right Option stands in for fn. A real fn key would need a signed driver.
- **AltGr layouts:** Right Option as Fn takes over AltGr. Turn it off in the menu if you type with AltGr.
- **Every keyboard is remapped** while this one is connected, including a laptop's built-in keyboard.
- **Administrator windows** (Task Manager, an elevated terminal) get the keys unchanged: Windows keeps ordinary apps
  from acting on them.
- **Brightness keys** work on a laptop's own screen only, not external monitors.
- **"Fully Charged"** is inferred when the level reaches 100% on the cable; the keyboard's own full-charge flag
  isn't decoded yet.
- **Unsigned exe:** SmartScreen warns once, and some antivirus tools flag PyInstaller apps. Building it yourself
  from source (below) avoids both.
- **Tested on** one Magic Keyboard with Touch ID over Bluetooth, on Windows 11 (build 26100). Other Apple
  keyboards and USB connections should be detected but are untested. Reports welcome in Issues.

## Privacy

It makes no network connections and collects nothing. It reads the battery from the keyboard over HID and, to
remap keys, uses a standard low-level keyboard hook: it sees key presses only to swap them, and stores none of
them. `%APPDATA%\MagicKeyboard` holds two files: `settings.json`, and `history.json` with the last 400 battery
readings (time, percent, charging or not) for the time estimate. **Start with Windows** adds a `MagicKeyboard`
value under `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`. The whole app is one file,
[`batt.pyw`](batt.pyw), so you can read exactly what it does.

**Uninstall:** turn off Start with Windows, quit from the menu, then delete the exe and
`%APPDATA%\MagicKeyboard`.

## Run or build from source

```powershell
pip install -r requirements.txt
pythonw batt.pyw              # run it
python batt.pyw --selftest    # check the key logic without the keyboard
python build.py               # make dist\MagicKeyboardBattery.exe (runs the selftest first)
```

## How it works

The keyboard reports its battery in a vendor HID collection (usage page `0xFF00`, usage `0x14`): input report
`0x90` is `[0x90, flags, percent]`, and bit 1 of `flags` is set while charging. The key fixes are a
`WH_KEYBOARD_LL` hook that swaps keys with `SendInput`. Deliberate shortcuts in the code are marked
`shortcut:`, each with the limit it accepts and when to revisit it.

## License

[MIT](LICENSE). Not affiliated with or endorsed by Apple. Magic Keyboard and Touch ID are trademarks of Apple Inc.

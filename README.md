<div align="center">

<img src="docs/icon.png" width="96" alt="">

# Sugma Board

**What's Sugma Board? Glad you asked.**

The app that makes a Magic Keyboard feel at home on Windows. See its battery in the taskbar,<br>
use its Globe and Touch ID keys, and keep your Mac shortcuts.

Free and open source. No account, no driver, no internet connection.<br>
The name is a joke. The app isn't.

**[Download for Windows](https://github.com/codeNinja62/sugma-board/releases/latest/download/SugmaBoard.exe)** · [What's new](CHANGELOG.md) · [Report a problem](https://github.com/codeNinja62/sugma-board/issues/new/choose)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/hero-dark.png">
  <img src="docs/hero-light.png" width="800" alt="The corner of the Windows taskbar: the app's icon shows 92 with a charging bolt, next to the clock.">
</picture>

</div>

## Get started

1. **[Download the app](https://github.com/codeNinja62/sugma-board/releases/latest/download/SugmaBoard.exe)** and open it. There is nothing to install.
2. Choose **Turn On** when it offers the Globe and Touch ID keys, and approve the Windows prompt.

That's all. Your battery level is in the taskbar, and the keys work.

<img src="docs/setup.png" width="478" alt="The app's first question: Turn on the Globe and Touch ID keys? It explains what each key will do, that a USB cable will only charge the keyboard, and that Windows will ask for permission once.">

> [!NOTE]
> The app isn't code-signed yet, so Windows may say it protected your PC. Choose **More info**, then **Run anyway**.
> You can [check that the file is genuine](#check-your-download) first.
>
> Can't see the icon? Choose **Show hidden icons (^)** and drag it onto the taskbar.

## Battery at a glance

The number is the battery level. The bolt means it's charging. Red means 20% or less.

![The icon on a dark and a light taskbar: 92 with a bolt while charging, 42, 15 in red, and a dash when the keyboard isn't connected.](docs/icons.png)

- **Know how long it will last.** After the level has moved a few points, you also see the time left, or the time to full.
- **Get a reminder before it runs out**, at 20% and 10% or the levels you choose, and another when it's full.
- **Read it anywhere.** The icon is drawn for your display's exact scale, and follows light, dark and contrast themes.

## Every key does something

<p>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/keys-dark.png">
  <img src="docs/keys-light.png" width="800" alt="Three keys. Globe: emoji panel, or hold it for Fn. Command: Alt or Ctrl, your choice. Touch ID: lock the PC, or six other actions.">
</picture>
</p>

Windows ignores the Globe and Touch ID keys. This app turns them on, and they keep working while the keyboard charges.

| Key | What it does | Change it to |
| --- | --- | --- |
| **Globe**, tapped | Opens the emoji panel | Web browser, next input language, voice typing, screenshot, lock the PC, or nothing |
| **Globe**, held | Acts as Fn: forward delete, Home, End, Page Up, Page Down, and plain F1–F12 | |
| **Touch ID** | Locks the PC | Any of the same actions |

### Command, your way

Choose **Command Key** in the menu.

| Setting | Best if you |
| --- | --- |
| **Alt (Windows Layout)** | Want the keys where a PC keyboard has them. This is how it starts. |
| **Ctrl (Mac Shortcuts)** | Think in Mac: Command+C, V, Z, Tab and Q, Command with the arrows, and Option to move by word. |
| **Windows (No Change)** | Want Windows' own behaviour. |

### Everything is in one menu

<img src="docs/menu.png" width="320" alt="The menu: Battery 92%, About 7 weeks left, Command Key, Globe Key, Touch ID Key, Use F1–F12 as Special Keys, Use Right Option as Fn, Key Guide, Low Battery Alerts, Bluetooth Settings, Start with Windows, About, Quit.">

Click the icon to open it. **Key Guide** always shows what your keys do right now.

<details>
<summary><b>All keys and shortcuts</b></summary>

<br>

| Keys | What they do |
| --- | --- |
| F1, F2 | Screen brightness, on laptops |
| F3 | Task View |
| F4 | Search |
| F5 | Voice typing |
| F6 | Notifications |
| F7, F8, F9 | Previous, play or pause, next |
| F10, F11, F12 | Mute, volume down, volume up |
| Globe+F1–F12, or Right Option+F1–F12 | The plain F-key, such as F5 to refresh |
| Right Option+Delete, or +arrows | Forward delete; Home, End, Page Up, Page Down |
| Option+L, Control+L or Command+L | Lock the PC, in the Alt, Ctrl and Windows settings |

With **Ctrl (Mac Shortcuts)**:

| Keys | What they do |
| --- | --- |
| Command+C, V, X, Z, A, S, W and so on | As on a Mac |
| Command+Tab | Switch apps |
| Command+Q | Quit the app |
| Command+Left, Right | Start or end of the line |
| Command+Up, Down | Top or bottom |
| Option+Left, Right, Delete | A word at a time |
| Control | The Windows key |
| Control+Tab | Next tab |
| Control+Command+Q | Lock the PC |

<img src="docs/key-guide.png" width="640" alt="The Key Guide: the Command Key setting as its heading, then what the Globe, Touch ID, F1–F12 and Right Option keys do.">

</details>

## Good to know

- **Touch ID can't sign you in.** The key works; its fingerprint reader works only with a Mac.
- **Keep Bluetooth on.** With the Globe and Touch ID keys on, a USB cable charges the keyboard but doesn't connect it. To
  type by cable instead, choose **Turn Off Globe and Touch ID Keys…** in the Globe Key menu.
- **Paired the keyboard again?** Windows forgets the two keys, so the app offers to turn them back on.
- **Type with AltGr?** Turn off **Use Right Option as Fn** in the menu.
- **Using a laptop?** Its built-in keyboard follows the same settings while the Magic Keyboard is connected.
- **In administrator windows**, such as Task Manager, keys keep their Windows behaviour.

### Keyboards

| Keyboard | Status |
| --- | --- |
| Magic Keyboard with Touch ID (USB-C) | Tested on Windows 11 |
| Other Magic Keyboards, with or without Touch ID or a numeric keypad | Should work, not yet confirmed |

Have one of the others? [Tell us how it goes](https://github.com/codeNinja62/sugma-board/issues/new?template=keyboard_report.yml). It takes a minute.
The app offers the Globe and Touch ID keys only on models where it knows how to turn them on. Windows 10 is untested.

## Private by design

The app never connects to the internet. It sees key presses only to change what they do, and never saves them.

<details>
<summary><b>Everything it stores or changes on your PC</b></summary>

<br>

| What | Where |
| --- | --- |
| Your settings, and the last 400 battery readings for the time estimate | `%APPDATA%\MagicKeyboard` |
| **Start with Windows** | `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` |
| Globe and Touch ID keys: a few bytes of Windows' saved description of the keyboard | `HKLM\SYSTEM\CurrentControlSet\Services\BTHPORT\Parameters\Devices` |
| Globe and Touch ID keys: this keyboard model, on the list of USB devices Windows doesn't install | `HKLM\SOFTWARE\Policies\Microsoft\Windows\DeviceInstall\Restrictions` |

The last two need administrator permission, which the app asks for only then. Turning the keys off undoes both.
The whole app is one file, [`batt.pyw`](batt.pyw), so you can read exactly what it does.

</details>

<details>
<summary><b>Remove the app</b></summary>

<br>

1. In the **Globe Key** menu, choose **Turn Off Globe and Touch ID Keys…**, if they're on.
2. Turn off **Start with Windows**, then choose **Quit**.
3. Delete `SugmaBoard.exe` and the folder `%APPDATA%\MagicKeyboard`.

</details>

<details>
<summary><b id="check-your-download">Check your download</b></summary>

<br>

GitHub builds every release from this repository and signs a record of it. With the [GitHub CLI](https://cli.github.com):

```powershell
gh attestation verify SugmaBoard.exe --repo codeNinja62/sugma-board
```

Each release also lists the file's SHA256. Some antivirus apps flag anything built with PyInstaller; if yours does, you can
build the app yourself, below.

</details>

## For developers

You need Python 3.11 or newer, on Windows.

```powershell
pip install -r requirements.txt
pythonw batt.pyw              # run it
python batt.pyw --selftest    # test it, no keyboard needed
python build.py               # build dist\SugmaBoard.exe
```

<details>
<summary><b>How it works</b></summary>

<br>

**Battery.** The keyboard reports it in a vendor HID collection (usage page `0xFF00`, usage `0x14`). Input report `0x90` is
`[0x90, flags, percent]`, and bit 1 of `flags` is set while charging.

**Finding the keyboard.** By what it is, not by a list of model numbers: Apple's vendor ID, that battery collection, and
"Keyboard" in its name. A new model should work on the day it ships.

**Keys.** A low-level keyboard hook (`WH_KEYBOARD_LL`) swaps keys with `SendInput`.

**Globe and Touch ID.** The keyboard reports both with usages Windows ignores (`0xFF01`/`0x03` and Consumer `0x40`). Windows
keeps a copy of a Bluetooth keyboard's report description from when it was paired. In that copy, the app renames the two
keys to F24 and F23, which the hook can see. The change keeps the length, and the reverse swap undoes it exactly. USB has
no such copy, so a device installation policy keeps the keyboard on Bluetooth when you plug it in.

**Limits.** Each deliberate shortcut in the code is marked `shortcut:`, with what it can't do and when to revisit it.

</details>

[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changelog](CHANGELOG.md)

## Thanks

[NerdKeys](https://github.com/Gustavo-Castello/NerdKeys) and
[magic-keyboard-helper-windows](https://github.com/Mrlouder/magic-keyboard-helper-windows) worked out how to reach the Globe
and Touch ID keys without a driver.

---

<sub>[MIT License](LICENSE). For the licenses of the software inside the app, choose **About** in its menu. An independent project, not affiliated with or endorsed by Apple Inc. Magic Keyboard, Touch ID and
Mac are trademarks of Apple Inc. Windows is a trademark of the Microsoft group of companies.
Called Magic Keyboard Battery before version 1.3.0.</sub>

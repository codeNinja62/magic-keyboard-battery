<div align="center">

<img src="docs/icon.png" width="96" alt="">

# Sugma Board

**Your Magic Keyboard, at home on Windows.**

See its battery next to the clock. Make every key work.

<a href="https://github.com/codeNinja62/sugma-board/releases/latest/download/SugmaBoardSetup.exe"><img src="docs/download.png" width="320" alt="Download for Windows"></a>

Free. No account. Ready in a minute.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/hero-dark.png">
  <img src="docs/hero-light.png" width="800" alt="The Windows taskbar, showing 92 with a charging bolt next to the clock.">
</picture>

<br><br>

## 1. Open the download

If Windows stops it, choose **More info**, then **Run anyway**.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/warning-dark.png">
  <img src="docs/warning-light.png" width="800" alt="Windows protected your PC. First choose More info, then choose Run anyway.">
</picture>

Windows shows this because the app isn't code-signed yet. [Is it safe?](#is-it-safe)

<br>

## 2. Follow the pictures

Choose **Turn On**, then **Yes**. Press the keys it shows you.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/setup-dark.png">
  <img src="docs/setup-light.png" width="800" alt="The app's first two steps. Turn on two more keys, with a Turn On button. Then press the Globe key, shown at the bottom left of the keyboard.">
</picture>

That's it. You're done.

<br>

## Your battery, always in sight

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/battery-dark.png">
  <img src="docs/battery-light.png" width="800" alt="What the icon shows: 92 with a bolt means charging, 42 means on battery, 15 in red means getting low, and a dash means not connected.">
</picture>

It tells you when it's low, when it's full, and how long it will last.

<br>

## Two keys Windows ignores, working

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/keys-dark.png">
  <img src="docs/keys-light.png" width="800" alt="A Magic Keyboard. Globe, at the bottom left, opens emoji. Touch ID, at the top right, locks your PC.">
</picture>

Hold Globe and it's a real Fn key. Want them to do something else? Choose it in the menu.

<br>

## One click for everything else

<img src="docs/menu.png" width="265" alt="The menu: Battery 92%, About 7 weeks left, Globe Key, Touch ID Key, Command Key, Key Guide, Low Battery Alerts, More, Quit.">

Click the number by the clock. **Key Guide** shows what every key does.

<br>

</div>

## Questions

<details>
<summary><b>My browser won't keep the download</b></summary>

<br>

Open your browser's downloads list. Point to **SugmaBoardSetup.exe**, choose **⋯** or the arrow beside it, then **Keep**. Your
browser may ask once more.

</details>

<details>
<summary><b>I can't find the app</b></summary>

<br>

Look for the number next to the clock. If it isn't there, choose the **^** arrow beside it.

Or open **Sugma Board** from the Start menu, then choose **Always Show It**.

</details>

<details>
<summary><b>A key does nothing</b></summary>

<br>

Turn the keyboard off, then on again. If that doesn't help, restart the PC.

If you removed the keyboard from Bluetooth and paired it again, Windows forgets the two keys. The app offers to turn them back
on.

</details>

<details>
<summary><b>Can I use Command+C, like on a Mac?</b></summary>

<br>

Yes. The app asks how you copy the first time, and sets up the rest to match. To change it, click the number by the clock, then
**Command Key**.

</details>

<details>
<summary><b>Can I sign in with my fingerprint?</b></summary>

<br>

No. The Touch ID key works as a key, but its fingerprint reader works only with a Mac.

</details>

<details>
<summary><b>Can I type over a USB cable?</b></summary>

<br>

With the Globe and Touch ID keys on, the cable only charges the keyboard, and it stays on Bluetooth. That's what keeps the two
keys working. So keep Bluetooth on.

To type over the cable instead, choose **Turn Off Globe and Touch ID…** in the **Globe Key** menu.

</details>

<details>
<summary><b>Which keyboards work?</b></summary>

<br>

| Keyboard | Status |
| --- | --- |
| Magic Keyboard with Touch ID (USB-C) | Tested on Windows 11 |
| Other Magic Keyboards | Should work, not yet confirmed |

The app offers the Globe and Touch ID keys only on models where it knows how to turn them on. Have another one?
[Tell us how it goes](https://github.com/codeNinja62/sugma-board/issues/new?template=keyboard_report.yml). Windows 10 is untested.

</details>

<details>
<summary><b id="is-it-safe">Is it safe?</b></summary>

<br>

- It never connects to the internet.
- It sees key presses only to change what they do. It never saves them.
- All of it is [in one file](batt.pyw) that anyone can read.
- GitHub builds each download from that file and signs a record of it.

Windows warns about it because the app isn't code-signed yet, which costs money. To check your download yourself, with the
[GitHub CLI](https://cli.github.com):

```powershell
gh attestation verify SugmaBoardSetup.exe --repo codeNinja62/sugma-board
```

[Everything it stores or changes on your PC](SECURITY.md#what-the-app-touches)

</details>

<details>
<summary><b>How do I remove it?</b></summary>

<br>

Open **Settings**, then **Apps**, then **Installed apps**. Find **Sugma Board** and choose **Uninstall**. It puts everything back
as it was.

</details>

<details>
<summary><b>What's with the name?</b></summary>

<br>

What's Sugma Board? Glad you asked.

</details>

Something else? [Ask, or report a problem](https://github.com/codeNinja62/sugma-board/issues/new/choose).

## For developers

<details>
<summary><b>Run it, build it, and how it works</b></summary>

<br>

You need Python 3.11 or newer, on Windows. For the installer, also [Inno Setup 6](https://jrsoftware.org/isinfo.php).

```powershell
pip install -r requirements.txt
pythonw batt.pyw              # run it
python batt.pyw --selftest    # test it, no keyboard needed
python build.py               # build the installer and the one-file app into dist\
```

**Battery.** The keyboard reports it in a vendor HID collection (usage page `0xFF00`, usage `0x14`). Input report `0x90` is
`[0x90, flags, percent]`, and bit 1 of `flags` is set while charging. The app finds the keyboard by that, not by a list of
model numbers.

**Keys.** A low-level keyboard hook (`WH_KEYBOARD_LL`) swaps keys with `SendInput`.

**Globe and Touch ID.** The keyboard reports both with usages Windows ignores (`0xFF01`/`0x03` and Consumer `0x40`). Windows
keeps a copy of a Bluetooth keyboard's report description from when it was paired. In that copy, the app renames the two keys to
F24 and F23, which the hook can see. The change keeps the length, and the reverse swap undoes it exactly. USB has no such copy,
so a device installation policy keeps the keyboard on Bluetooth when you plug it in.

[NerdKeys](https://github.com/Gustavo-Castello/NerdKeys) and
[magic-keyboard-helper-windows](https://github.com/Mrlouder/magic-keyboard-helper-windows) worked out how to reach those two keys
without a driver. Thank you.

</details>

[What's new](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

<br>

<div align="center">

<sub>[MIT License](LICENSE). An independent project, not affiliated with or endorsed by Apple Inc.<br>
Magic Keyboard, Touch ID and Mac are trademarks of Apple Inc. Windows is a trademark of the Microsoft group of companies.<br>
Called Magic Keyboard Battery before version 1.3.0.</sub>

</div>

"""Sugma Board: Magic Keyboard with Touch ID on Windows, battery and charging in the tray, plus the key fixes it needs.

  dist\\SugmaBoard.exe run it, no Python needed (tray icon; click it for the menu)
  python build.py               make that exe (needs: pip install -r requirements.txt)
  pythonw batt.pyw              or run the script itself
  python batt.pyw --selftest    check the logic without the keyboard

Tray icon: the battery percentage, with a bolt beside it while charging; red at 20% or less on battery
(Contrast themes: the theme's text colour only). Hover for details: the level and, once the battery has moved a
few points, how long it should last. Notifications at a level you choose (20% and 10% unless changed), and when a
charge finishes. What the keys do is guide() below, which the menu's Key Guide shows.
"""
import ctypes
import io
import itertools
import json
import os
import queue
import subprocess
import sys
import threading
import time
import types
import uuid
import winreg
from ctypes import wintypes as W

import hid
import pystray
from PIL import Image, ImageDraw, ImageFont

__version__ = '1.4.0'  # the exe's file properties take it from here (build.py)

# --- battery ---------------------------------------------------------------------------------
APPLE = (0x004C, 0x05AC)  # vendor ID over Bluetooth, over USB
BATTERY = 0x90  # input report [0x90, flags, percent] in the vendor collection (page 0xFF00, usage 0x14)


def find_keyboard(devices=None):
    """The first Apple keyboard that reports its battery. Matched by what it is (vendor, the battery collection,
    "Keyboard" in its name), not by a product-ID list, so a model Apple hasn't shipped yet is found too."""
    for d in hid.enumerate() if devices is None else devices:
        if (d['vendor_id'] in APPLE and d['usage_page'] == 0xFF00 and d['usage'] == 0x14
                and 'Keyboard' in (d['product_string'] or '')):  # Magic Mouse/Trackpad have the same collection
            return d


CABLE = 'cable'  # show()'s name for a keyboard that is connected but can't report its battery


def by_cable(devices):
    """An Apple keyboard is typing over USB. Windows can't start its battery interface there (code 10 on 0x0321), so
    find_keyboard doesn't see it, but the key fixes should still work. Not a MacBook's own keyboard (Boot Camp)."""
    return any(d['vendor_id'] == APPLE[1] and (d['usage_page'], d['usage']) == (1, 6)
               and 'Keyboard' in (d['product_string'] or '') and 'Internal' not in d['product_string'] for d in devices)


def parse(r):
    """(percent, charging) from report 0x90; bit 1 = Charging (Battery System usage 0x44, as Linux reads it)."""
    # shortcut: "Fully Charged" is inferred, a charge that reaches 100% (charged()); bit 2 is declared FullyCharged
    # yet reads 1 at 76% unplugged and bit 0 is unknown, decode them once the flags at 100% on the cable are seen.
    if len(r) >= 3 and r[0] == BATTERY and r[2] <= 100:
        return r[2], bool(r[1] & 2)


def battery_loop(icon):
    h = None
    while True:
        try:
            if time.monotonic() < let_go_until:  # an open handle would stop Windows restarting the keyboard
                raise OSError('restarting')
            if h is None:
                devices = hid.enumerate()
                d = find_keyboard(devices)
                if not d:
                    show(icon, None, CABLE if by_cable(devices) else None)
                    time.sleep(1)  # a scan takes about 3 ms, and the key fixes are off until one finds it
                    continue
                h = hid.device()
                h.open_path(d['path'])
                name, state, quiet = d['product_string'][:64], None, 0  # a tooltip holds 127 characters
                r = h.get_input_report(BATTERY, 3)
            else:
                r = h.read(8, 1000)  # the keyboard pushes 0x90 itself whenever the level or charger changes
                quiet = 0 if r else quiet + 1
                if quiet >= 30:  # a cheap local check, in case a dropped Bluetooth link never errors the read
                    quiet = 0
                    if not find_keyboard():
                        raise OSError('keyboard gone')
            state = parse(r) or state
            show(icon, state, name)
        except Exception:  # turned off, out of range or asleep: drop the handle and look again
            if h is not None:
                h.close()
            h = None
            show(icon, None, None)
            time.sleep(1)


def low_alert(level, plugged, warned, at=20):
    """True once when the level first reaches `at` (the menu's choice, 0 is off), and again at 10%; plugging in
    re-arms both. So does a level well above them: it was charged where we couldn't see it."""
    if plugged or level > max(at, 10) + 5:  # + 5: a level that wavers by a point doesn't warn twice
        warned.clear()
        return False
    due = {t for t in {at, 10} if at and level <= t < min(warned, default=101)}  # raising `at` later isn't news
    warned |= due
    return bool(due)


def span(sec):
    """'about 40 minutes', 'about 3 weeks': the way a person rounds it."""
    for unit, size, limit in (('minute', 60, 3600), ('hour', 3600, 2 * 86400), ('day', 86400, 14 * 86400),
                              ('week', 604800, 60 * 86400), ('month', 2592000, float('inf'))):
        if sec < limit:
            n = max(5 * round(sec / 300), 5) if unit == 'minute' else max(round(sec / size), 1)
            return f'about {n} {unit}' + 's' * (n != 1)


def estimate(history):
    """'About 3 weeks left' / 'About 40 minutes to full', from the rate of the current run of readings (the same
    charger state, the level going one way), or None until it has moved 3 points: a guess from one reading is worse
    than no answer."""
    if not history:
        return None
    t, level, charging = history[-1]
    way, start = 1 if charging else -1, history[-1]
    for h in reversed(history[:-1]):  # back to where this run began
        if h[2] != charging or (start[1] - h[1]) * way < -2:  # a jump the wrong way: charged while the PC was off
            break
        start = h
    gained, took = (level - start[1]) * way, t - start[0]
    if gained < 3 or took < 120:  # too few points, or too short a run to mean anything
        return None
    left = ((100 - level) if charging else level) * took / gained
    if left > 365 * 86400 or (charging and level >= 100):
        return None
    return f'{span(left)} to full'.capitalize() if charging else f'{span(left)} left'.capitalize()


HISTORY = os.path.join(os.environ.get('APPDATA', '.'), 'MagicKeyboard', 'history.json')
history = []  # [unix time, percent, charging] each time the level or the charger changed, oldest first


def log(state):
    """Remember a reading if it differs from the last one; the keyboard only reports changes, so this is small."""
    if state and (not history or history[-1][1:] != [state[0], state[1]]):
        history.append([int(time.time()), state[0], state[1]])
        del history[:-400]  # months of a battery that moves 1% every few hours
        save_history()


def save_history():
    try:
        os.makedirs(os.path.dirname(HISTORY), exist_ok=True)
        with open(HISTORY, 'w') as f:
            json.dump(history, f)
    except OSError:  # unsaved just means a shorter memory after a restart
        pass


def load_history():
    try:
        with open(HISTORY) as f:
            saved = json.load(f)
        history[:] = [[int(t), int(p), bool(c)] for t, p, c in saved if 0 <= p <= 100][-400:]
    except (OSError, ValueError, TypeError):  # missing, unreadable or malformed: start fresh
        pass


def charged(was, now, done):
    """True once when a charge reaches 100%; a dip to 99% on the cable doesn't repeat it, running on battery
    below 100% re-arms it."""
    if now and now[0] < 100 and not now[1]:
        done.clear()
    if not done and was and now and was[1] and was[0] < 100 and now[0] == 100:
        done.add(100)
        return True
    return False


# --- tray ------------------------------------------------------------------------------------
RED = {False: (255, 69, 58), True: (215, 0, 21)}  # on dark / light taskbar; both clear 4.5:1
BOLT = [(20, 0), (4, 19), (14, 19), (11, 32), (28, 12), (18, 12)]  # on a 32 grid: x 4 to 28, y 0 to 32


def light_taskbar():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r'Software\Microsoft\Windows\CurrentVersion\Themes\Personalize') as k:
            return winreg.QueryValueEx(k, 'SystemUsesLightTheme')[0] == 1
    except OSError:
        return False


class HIGHCONTRASTW(ctypes.Structure):
    _fields_ = [('cbSize', W.UINT), ('dwFlags', W.DWORD), ('lpszDefaultScheme', W.LPWSTR)]


def contrast():
    """The Contrast theme's text colour while one is on, else None."""
    hc = HIGHCONTRASTW(ctypes.sizeof(HIGHCONTRASTW))
    if user32.SystemParametersInfoW(0x42, hc.cbSize, ctypes.byref(hc), 0) and hc.dwFlags & 1:  # SPI_GETHIGHCONTRAST, ON
        c = user32.GetSysColor(8)  # COLOR_WINDOWTEXT as 0x00BBGGRR; the taskbar sits on COLOR_WINDOW
        return c & 255, c >> 8 & 255, c >> 16 & 255


def tray_px():
    """The tray icon's width in pixels on the primary monitor (where the tray lives), at its scale right now."""
    try:
        mon, dpi = user32.MonitorFromPoint(W.POINT(0, 0), 1), W.UINT()  # MONITOR_DEFAULTTOPRIMARY
        shcore.GetDpiForMonitor(mon, 0, ctypes.byref(dpi), ctypes.byref(W.UINT()))  # MDT_EFFECTIVE_DPI
        return user32.GetSystemMetricsForDpi(49, dpi.value) or user32.GetSystemMetrics(49)  # SM_CXSMICON
    except (AttributeError, OSError):  # before Windows 10 1607 or 8.1: the system's value
        return user32.GetSystemMetrics(49)


def digits_font(size):
    try:
        font = ImageFont.truetype('bahnschrift.ttf', size)
        font.set_variation_by_name('SemiBold Condensed')
        return font
    except OSError:  # shortcut: Bahnschrift ships with Windows 10 1709+; without it Segoe UI Bold is wider, so the
        return ImageFont.truetype('segoeuib.ttf', size)  # digits come out a size smaller. Bundle a font if it matters.


def render(state, light, hc=None, n=32):
    """n×n icon, drawn at the tray's own size: the percentage, with a bolt beside it while charging.
    One colour throughout: red at 20% or less on battery, else the taskbar's text colour, or a Contrast theme's (hc)."""
    fg = hc or ((0, 0, 0) if light else (255, 255, 255))
    if state and state[0] <= 20 and not state[1] and not hc:
        fg = RED[light]  # red asks for the cable, so it goes once the cable is in
    bolt = state and state[1] and state[0] < 100  # at 100% the number says it; the menu says Charged
    bw = round(n * .3) if bolt else 0
    text, mask = str(state[0]) if state else '–', Image.new('L', (n, n))
    d = ImageDraw.Draw(mask)
    for size in range(n, 4, -1):  # digits at the real pixel size, so the font's hinting keeps them sharp
        font = digits_font(size)
        left, top, right, bottom = d.textbbox((0, 0), text, font=font)
        if right - left <= n - 1 - bw and bottom - top <= n - 2:
            break
    x, y = round((n - (right - left) - bw - (1 if bolt else 0)) / 2), round((n - (bottom - top)) / 2)
    d.text((x - left, y - top), text, font=font, fill=255 if state or hc else 150)
    if bolt:  # drawn 8x with rounded corners, then averaged down: sharp slanted tips this small look jagged
        S, r, bh = 8, n * .0225, round(n * .8)
        big, pts = Image.new('L', (bw * S, bh * S)), [((r + (bx - 4) / 24 * (bw - 2 * r)) * S, (r + by / 32 * (bh - 2 * r)) * S)
                                                       for bx, by in BOLT]
        ImageDraw.Draw(big).polygon(pts, fill=255)
        ImageDraw.Draw(big).line(pts + pts[:1], fill=255, width=round(2 * r * S), joint='curve')  # the rounding
        mask.paste(255, (x + right - left + 1, (n - bh) // 2), big.reduce(S))
    img = Image.new('RGBA', (n, n), fg)
    img.putalpha(mask)
    return img


def describe(state, name, eta=None):
    """(menu status line, tooltip); eta is estimate()'s line, shown under the level when there is one."""
    if name == CABLE:
        return 'Connected by Cable', "Magic Keyboard connected by cable\nWindows can't read its battery over USB."
    if state is None:
        return 'Keyboard Not Connected', 'Magic Keyboard not connected\nPress a key to wake it, and check that Bluetooth is on.'
    level, charging = state
    text = f'{level}%' + (' · Charged' if charging and level == 100 else ' · Charging' if charging else '')
    return f'Battery\t{text}', f'{name}\n{text}' + (f'\n{eta}' if eta else '')  # the tab right-aligns the menu value


kbd = None  # (percent, charging) while connected; the key fixes only run then, or while cabled
cabled = False
shown = status = eta = None
warned, full = set(), set()  # low alerts sent, and the Fully Charged one


def show(icon, state, name):
    global kbd, cabled, shown, status, eta
    light, hc, px = light_taskbar(), contrast(), tray_px()
    if (state, name, light, hc, px) == shown:  # px too: the icon is redrawn when the display scale changes
        return
    first, shown = shown is None, (state, name, light, hc, px)
    was, was_cabled, kbd, cabled = kbd, cabled, state, name == CABLE
    if (was or was_cabled) and not (kbd or cabled):
        release_all()
    log(state)
    eta = estimate(history) if state else None
    status, icon.title = describe(state, name, eta)
    try:  # shortcut: undocumented uxtheme ordinals, the only way to theme a Win32 popup menu; drop when pystray does
        uxtheme[135](0 if hc else 3 if light else 2)  # SetPreferredAppMode Default/ForceLight/ForceDark, as the taskbar
        uxtheme[136]()  # FlushMenuThemes
    except AttributeError:  # before Windows 10 1809 the menu just stays light
        pass
    icon.icon = render(state, light, hc, px)
    if state and low_alert(state[0], state[1], warned, settings['alert']):  # one notification per reading, low battery first
        icon.notify(f'{name} has {state[0]}% left. Connect the cable to charge it.', 'Low Battery')
    elif charged(was, state, full):
        icon.notify(f'{name} is at 100%.', 'Fully Charged')
    if first and not settings['hinted']:  # the first time, one window leads the way
        open_window(Setup(everything=True).page)
    elif not settings['keys_offered'] and globe_keys() is False:  # by itself, once: nobody has to find it
        settings['keys_offered'] = True
        save_settings()
        open_window(Setup().page)
    elif first and '--show' in sys.argv:  # just installed or updated: say that it's here
        open_window(home_page)


SETTINGS = os.path.join(os.environ.get('APPDATA', '.'), 'MagicKeyboard', 'settings.json')
settings = dict(command='alt', media=True, fn=True, hinted=False, alert=20, globe='emoji', touch='lock', keys_offered=False)
# the Low Battery Alerts choices; &: each its own access key, not A three times
ALERTS = {30: 'At &30% and 10%', 20: 'At &20% and 10%', 10: 'At &10%', 0: 'Off'}
RUN, RUN_NAME = r'Software\Microsoft\Windows\CurrentVersion\Run', 'MagicKeyboard'
APPROVED = r'Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run'  # Task Manager's on / off


def load_settings():
    try:
        with open(SETTINGS) as f:
            saved = json.load(f)
        settings.update({k: v for k, v in saved.items() if k in settings and type(v) is type(settings[k])})
    except (OSError, ValueError, AttributeError):  # missing, unreadable, or not a JSON object: defaults
        pass
    if settings['command'] not in LAYOUT:
        settings['command'] = 'alt'
    if settings['alert'] not in ALERTS:
        settings['alert'] = 20
    for key, usual in (('globe', 'emoji'), ('touch', 'lock')):
        if settings[key] not in ACTIONS:
            settings[key] = usual


def save_settings():
    try:
        os.makedirs(os.path.dirname(SETTINGS), exist_ok=True)
        with open(SETTINGS, 'w') as f:
            json.dump(settings, f)
    except OSError:  # unsaved just means the choice lasts until Quit
        pass


def toggle(key, value=None):
    """Menu action: flip a checkbox setting, or set a choice."""
    def flip(icon, item):
        settings[key] = not settings[key] if value is None else value
        save_settings()
    return flip


def launch():
    """The program and arguments that start this copy of the app."""
    if getattr(sys, 'frozen', False):  # the built exe; __file__ would be inside its temp unpack folder
        return [sys.executable]
    return [os.path.join(os.path.dirname(sys.executable), 'pythonw.exe'), os.path.abspath(__file__)]


def autostart(enable=None):
    """Whether it really starts with Windows (Task Manager or Settings can turn the entry off), or turn it on / off."""
    access = winreg.KEY_READ | winreg.KEY_SET_VALUE
    with (winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN, 0, access) as k,  # a new account may not have it yet
          winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, APPROVED, 0, access) as approved):
        if enable is None:
            try:
                winreg.QueryValueEx(k, RUN_NAME)
            except FileNotFoundError:
                return False
            try:
                return not winreg.QueryValueEx(approved, RUN_NAME)[0][0] & 1  # first byte: 2 on, 3 off
            except FileNotFoundError:  # never touched there: on
                return True
        try:  # turned on or off here, so an older choice in Task Manager no longer counts
            winreg.DeleteValue(approved, RUN_NAME)
        except FileNotFoundError:
            pass
        if not enable:
            winreg.DeleteValue(k, RUN_NAME)
        else:
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, ' '.join(f'"{part}"' for part in launch()))


def toggle_autostart(icon, item):
    autostart(not autostart())


def quit_app(icon):
    global kbd, cabled
    kbd, cabled = None, False
    release_all()
    icon.stop()


def key_guide(*_):
    open_window(guide_page)


# --- Globe and Touch ID keys -------------------------------------------------------------------
# The keyboard reports both, as usages Windows ignores: Globe (fn) on Apple's page 0xFF01, Touch ID / Lock on the
# Consumer page. Windows reads what a Bluetooth keyboard's reports mean from a copy it cached when pairing; there,
# these swaps call them F24 and F23, ordinary keys that the hook can see. Same length, and exactly undone by swapping
# back. Technique: NerdKeys (github.com/Gustavo-Castello/NerdKeys) and magic-keyboard-helper-windows, both MIT.
# A USB cable has no cached copy, and the keyboard leaves Bluetooth once Windows sets it up over USB. So a device
# installation policy tells Windows not to: the cable charges it, and it stays on Bluetooth with both keys working.
# shortcut: no typing by cable while Bluetooth is off or unpaired; both at once would take a signed driver.
SWAPS = [(bytes.fromhex(a), bytes.fromhex(b)) for a, b in (
    ('0601ff09038102', '06070009738102'),  # Globe: vendor 0xFF01/3 -> Keyboard F24
    ('050c0940950175018102', '05070972950175018102'),  # Touch ID, USB-C model (0x0321): Consumer 0x40 -> Keyboard F23
    ('050c09009501750181010a9e01', '050709009501750181010a7200'))]  # the Lightning one (0x029C): Consumer 0x19E -> F23
PAIRED = winreg.HKEY_LOCAL_MACHINE, r'SYSTEM\CurrentControlSet\Services\BTHPORT\Parameters\Devices'
DEVICES = r'SYSTEM\CurrentControlSet\Enum'
BLOCKED = winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Policies\Microsoft\Windows\DeviceInstall\Restrictions'
# Magic Keyboards by USB product ID (as Linux's hid-ids.h lists them), to undo the policy for one no longer paired.
MODELS = {0x0267, 0x026C, 0x029A, 0x029C, 0x029F, 0x0320, 0x0321, 0x0322}
let_go_until = 0.0  # battery_loop keeps the keyboard closed until then


def swap(data, on):
    """The cached description with the two keys turned on, or back to how it was; anything unexpected is left alone."""
    pairs = SWAPS if on else [(b, a) for a, b in SWAPS]
    if data.count(pairs[0][0]) == 1:  # a keyboard with a Globe / fn key, not yet swapped
        for a, b in pairs:
            if data.count(a) == 1:
                data = data.replace(a, b)
    return data


def subkeys(hive, path):
    try:
        with winreg.OpenKey(hive, path) as k:
            return [winreg.EnumKey(k, i) for i in range(winreg.QueryInfoKey(k)[0])]
    except OSError:  # no Bluetooth
        return []


def descriptions(*caches):
    """(model, address, key path, value name, bytes) of each paired Apple device's cached description."""
    hive, root = PAIRED
    for address in subkeys(hive, root):
        for cache in caches:
            path = rf'{root}\{address}\{cache}'
            try:
                with winreg.OpenKey(hive, rf'{root}\{address}') as k:
                    vendor, model = (winreg.QueryValueEx(k, v)[0] for v in ('VID', 'PID'))
                if vendor not in APPLE:
                    continue
                with winreg.OpenKey(hive, path) as k:
                    values = [winreg.EnumValue(k, i) for i in range(winreg.QueryInfoKey(k)[1])]
            except OSError:  # no such value or cache
                continue
            yield from ((model, address, path, name, data) for name, data, kind in values
                        if kind == winreg.REG_BINARY and data)


def usb_id(model):
    return f'USB\\VID_05AC&PID_{model:04X}'


def blocked_devices():
    """{value name: device} in Windows' list of devices not to install."""
    try:
        with winreg.OpenKey(BLOCKED[0], BLOCKED[1] + r'\DenyDeviceIDs') as k:
            return {name: str(device).upper() for name, device, _ in
                    (winreg.EnumValue(k, i) for i in range(winreg.QueryInfoKey(k)[1]))}
    except OSError:  # no such policy
        return {}


def globe_keys():
    """Whether the Globe and Touch ID keys are turned on, by cable too; None if no paired keyboard has them. Pairing
    again turns them off, so this is always read from Windows, never remembered."""
    off, on = SWAPS[0]
    found = [(model, on in data) for model, _, _, _, data in descriptions('CachedServices') if on in data or off in data]
    listed = blocked_devices().values()
    return all(swapped and usb_id(model) in listed for model, swapped in found) if found else None


def charge_only(ids, on):
    """Have Windows leave these USB devices alone, or stop doing so. Entries that aren't ours stay."""
    hive, path = BLOCKED
    with winreg.CreateKey(hive, path) as k, winreg.CreateKey(hive, path + r'\DenyDeviceIDs') as blocked:
        listed = blocked_devices()
        for name, device in list(listed.items()):
            if device in ids:
                winreg.DeleteValue(blocked, name)
                del listed[name]
        for device in ids if on else ():
            name = next(str(n) for n in itertools.count(1) if str(n) not in listed)
            winreg.SetValueEx(blocked, name, 0, winreg.REG_SZ, device)
            listed[name] = device
        if on:
            winreg.SetValueEx(k, 'DenyDeviceIDs', 0, winreg.REG_DWORD, 1)
        elif not listed:
            try:
                winreg.DeleteValue(k, 'DenyDeviceIDs')
            except FileNotFoundError:
                pass


def charge_only_left():
    """A keyboard was removed from Bluetooth with its keys on: the cable still only charges it."""
    return globe_keys() is None and any(usb_id(model) in blocked_devices().values() for model in MODELS)


def pnputil(*args):
    system = ctypes.create_unicode_buffer(260)
    kernel32.GetSystemDirectoryW(system, 260)  # not %SystemRoot%: this runs as administrator, and a user can set that
    subprocess.run([os.path.join(system.value, 'pnputil.exe'), *args], timeout=60,
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   creationflags=subprocess.CREATE_NO_WINDOW)


def set_globe_keys(on):
    """As administrator: swap the cached descriptions, keep the USB cable for charging, and have Windows read the
    descriptions again; or undo it all."""
    changed, models = set(), set() if on else set(MODELS)
    for model, address, path, name, data in list(descriptions('CachedServices', 'DynamicCachedServices')):
        if any(fn in data for fn in SWAPS[0]):
            models.add(model)
        if swap(data, on) != data:
            with winreg.OpenKey(PAIRED[0], path, 0, winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, name, 0, winreg.REG_BINARY, swap(data, on))
            changed.add(address.upper())
    cabled = [usb_id(model) for model in sorted(models)]
    charge_only(cabled, on)
    keyboards = [rf'BTHENUM\{device}\{instance}' for device in subkeys(winreg.HKEY_LOCAL_MACHINE, DEVICES + r'\BTHENUM')
                 if device.upper().startswith('{00001124')  # Bluetooth HID
                 for instance in subkeys(winreg.HKEY_LOCAL_MACHINE, rf'{DEVICES}\BTHENUM\{device}')
                 if any(address in instance.upper() for address in changed)]
    installed = [rf'{device}\{instance}' for device in cabled if on
                 for instance in subkeys(winreg.HKEY_LOCAL_MACHINE, rf'{DEVICES}\{device}')]
    if keyboards or installed:
        time.sleep(2)  # battery_loop, in the app that asked for this, closes the keyboard
    for device in installed:  # set up over USB before the policy, which only stops new ones
        pnputil('/remove-device', device, '/subtree')
    for keyboard in keyboards:  # one that is off just reads the new description when it connects
        pnputil('/restart-device', keyboard)
    if not on:
        pnputil('/scan-devices')  # a keyboard on the cable is set up over USB again


class SHELLEXECUTEINFOW(ctypes.Structure):
    _fields_ = [('cbSize', W.DWORD), ('fMask', W.ULONG), ('hwnd', W.HWND), ('lpVerb', W.LPCWSTR), ('lpFile', W.LPCWSTR),
                ('lpParameters', W.LPCWSTR), ('lpDirectory', W.LPCWSTR), ('nShow', ctypes.c_int), ('hInstApp', W.HINSTANCE),
                ('lpIDList', ctypes.c_void_p), ('lpClass', W.LPCWSTR), ('hkeyClass', W.HKEY), ('dwHotKey', W.DWORD),
                ('hIcon', W.HANDLE), ('hProcess', W.HANDLE)]


def change_keys(on):
    """Have set_globe_keys run as administrator, and wait for it: 'done', 'declined' (the UAC prompt) or 'failed'."""
    global let_go_until
    exe, *args = launch()
    args = ' '.join([f'"{a}"' for a in args] + ['--globe-keys', 'on' if on else 'off'])
    info = SHELLEXECUTEINFOW(ctypes.sizeof(SHELLEXECUTEINFOW), 0x40, None, 'runas', exe, args, None, 1)  # NOCLOSEPROCESS
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        return 'declined'
    let_go_until = time.monotonic() + 60
    kernel32.WaitForSingleObject(info.hProcess, 60000)
    kernel32.CloseHandle(info.hProcess)
    let_go_until = 0.0
    done = bool(globe_keys()) is on and not charge_only_left()
    settings['keys_offered'] = not (on and done)  # once on, offer again if pairing the keyboard again turns them off
    save_settings()
    return 'done' if done else 'failed'


# --- keys ------------------------------------------------------------------------------------
# shortcut: Right Option as fn breaks AltGr layouts, turn "Use Right Option as Fn" off on those; default it
# off for AltGr layouts (GetKeyboardLayout) once an AltGr typist reports it.
# shortcut: a low-level hook can't tell keyboards apart, so a laptop keyboard gets the same remaps
# while this one is connected; filter per device (Raw Input) once a laptop user reports remapped built-in keys.
VK_BACK, VK_TAB, VK_PRIOR, VK_NEXT, VK_END, VK_HOME = 0x08, 0x09, 0x21, 0x22, 0x23, 0x24
VK_LEFT, VK_UP, VK_RIGHT, VK_DOWN, VK_INSERT, VK_DELETE = 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E
VK_C, VK_H, VK_L, VK_N, VK_Q, VK_S, VK_LWIN, VK_RWIN = 0x43, 0x48, 0x4C, 0x4E, 0x51, 0x53, 0x5B, 0x5C
VK_F1, VK_F2, VK_F3, VK_F4, VK_F5, VK_F6, VK_F7, VK_F8, VK_F9, VK_F10, VK_F11, VK_F12 = range(0x70, 0x7C)
VK_LSHIFT, VK_RSHIFT, VK_LCONTROL, VK_RCONTROL, VK_LMENU, VK_RMENU = range(0xA0, 0xA6)
VK_VOLUME_MUTE, VK_VOLUME_DOWN, VK_VOLUME_UP, VK_NEXT_TRACK, VK_PREV_TRACK = range(0xAD, 0xB2)
VK_PLAY_PAUSE = 0xB3
VK_SPACE, VK_OEM_PERIOD = 0x20, 0xBE
VK_TOUCH, VK_GLOBE = 0x86, 0x87  # F23, F24: what the two keys send once turned on (SWAPS)
# decide() results that aren't keys: lock the PC (Windows ignores Win+L when the Win key is injected), dim, brighten,
# open the browser; TAP: the Globe key is down and nothing else was pressed, so letting go is a tap
LOCK, DIM, BRIGHTEN, BROWSER, TAP = -1, -2, -3, -4, -5
MASK = 0xE8  # unassigned; tapped before an injected Win or Alt is let go alone, so Start or the menu bar stays shut

MODS = {VK_LSHIFT, VK_RSHIFT, VK_LCONTROL, VK_RCONTROL, VK_LMENU, VK_RMENU, VK_LWIN, VK_RWIN}
LAYOUT = {  # Command Key choice: what each modifier sends
    'alt': {VK_LMENU: VK_LWIN, VK_LWIN: VK_LMENU, VK_RWIN: VK_RMENU, VK_RMENU: VK_RWIN},  # Option <-> Command
    'ctrl': {VK_LWIN: VK_LCONTROL, VK_RWIN: VK_RCONTROL, VK_LCONTROL: VK_LWIN},  # Command = Ctrl, Control = Win
    'win': {},
}
# Mac Shortcuts (Command Key: Ctrl), beyond Command = Ctrl:
MAC_TAPS = {VK_Q: (VK_LMENU, VK_F4)}  # Command+Q quits the app (Alt+F4), never on the desktop (shell_focused)
MAC_ENDS = {VK_LEFT: VK_HOME, VK_RIGHT: VK_END}  # Command+Left / Right: line start / end (Ctrl let go)
MAC_TOPS = {VK_UP: VK_HOME, VK_DOWN: VK_END}  # Command+Up / Down: top / bottom (Ctrl+Home / Ctrl+End)
WORD = {VK_LEFT, VK_RIGHT, VK_BACK}  # Option+these move or delete by word (Ctrl+these)
# shortcut: Command+Delete deletes a word (Ctrl+Backspace), not to the line start; Command+Space stays Ctrl+Space
# (autocomplete, input switching); Command+H / M / Shift+4 keep their Windows meanings. Add them if people ask.
FN_LAYER = {VK_BACK: VK_DELETE, VK_LEFT: VK_HOME, VK_RIGHT: VK_END, VK_UP: VK_PRIOR, VK_DOWN: VK_NEXT}
TOP_ROW = {VK_F1: DIM, VK_F2: BRIGHTEN, VK_F3: (VK_LWIN, VK_TAB), VK_F4: (VK_LWIN, VK_S),  # Task View, Search
           VK_F5: (VK_LWIN, VK_H), VK_F6: (VK_LWIN, VK_N),  # Voice Typing (Dictation), Notifications (Do Not Disturb)
           VK_F7: VK_PREV_TRACK, VK_F8: VK_PLAY_PAUSE, VK_F9: VK_NEXT_TRACK,
           VK_F10: VK_VOLUME_MUTE, VK_F11: VK_VOLUME_DOWN, VK_F12: VK_VOLUME_UP}
NAV = {VK_PRIOR, VK_NEXT, VK_END, VK_HOME, VK_LEFT, VK_UP, VK_RIGHT, VK_DOWN, VK_INSERT, VK_DELETE}
MODES = {  # Command Key: (label in the menu, what guide() says)
    'alt': ('Like a PC (Alt)', [('Command', 'Alt'), ('Option', 'Windows key'), ('Option+L', 'Lock PC')]),
    'ctrl': ('Like a Mac (Ctrl)', [
        ('Command+C, V, Z', 'Copy, paste, undo'), ('Command+Tab', 'Switch apps'), ('Command+Q', 'Quit'),
        ('Command+arrows', 'Start, end, top, bottom'), ('Option+arrows', 'A word at a time'), ('Control', 'Windows key'),
        ('Control+L', 'Lock PC')]),
    'win': ('No Change', [('Command', 'Windows key'), ('Option', 'Alt'), ('Command+L', 'Lock PC')])}


def tap(keys):
    """Events that press keys in order and let go in reverse: a Windows shortcut, typed once."""
    return tuple((k, True) for k in keys) + tuple((k, False) for k in reversed(keys))


ACTIONS = {  # the choices for the Globe and Touch ID keys: (label, what decide() returns, in a sentence)
    'emoji': ('Emoji Panel', tap((VK_LWIN, VK_OEM_PERIOD)), 'opens emoji'),
    'browser': ('Web Browser', BROWSER, 'opens your browser'),
    'language': ('Next Input Language', tap((VK_LWIN, VK_SPACE)), 'switches language'),
    'dictation': ('Voice Typing', tap((VK_LWIN, VK_H)), 'types what you say'),
    'screenshot': ('Screenshot', tap((VK_LWIN, VK_LSHIFT, VK_S)), 'takes a screenshot'),
    'lock': ('Lock PC', LOCK, 'locks the PC'),
    'none': ('Do Nothing', 0, 'does nothing')}


def hand_off(held, key, to):
    """A held modifier sends `to` from now until let go; the mask keeps the Win or Alt it sent from acting alone."""
    was, held[key] = held[key], to
    return (MASK, True), (MASK, False), (was, False), (to, True)


def decide(vk, down, held, s):
    """What to send for a physical key event: vk passes it through, 0 swallows it, another key is sent in
    its place, a tuple of (key, down) events is sent instead, LOCK / DIM / BRIGHTEN / BROWSER act.
    held maps each key that is down to what it sends now (0: nothing), so a release lets go of just that."""
    if vk in held:
        if down:
            if vk == VK_GLOBE:
                held[vk] = 0  # it repeats, so it is being held: not a tap
            return held[vk]
        out = held.pop(vk)
        return (0 if MODS & held.keys() else ACTIONS[s['globe']][1]) if out == TAP else out
    if not down:
        return vk  # pressed before we started, or already flushed by release_all
    if vk == VK_GLOBE:
        held[vk] = TAP
        return 0
    globe = VK_GLOBE in held
    if globe:
        held[VK_GLOBE] = 0  # used as Fn: letting go does nothing
    if vk == VK_TOUCH:  # once per press
        held[vk] = 0
        return ACTIONS[s['touch']][1]
    # Command in Mac Shortcuts: sending Ctrl, or 0 while Ctrl is let go for Command+Left / Right
    cmd = next((k for k in (VK_LWIN, VK_RWIN) if held.get(k) in (VK_LCONTROL, VK_RCONTROL, 0)), None)
    if (vk == VK_L and any(out in (VK_LWIN, VK_RWIN) and out != k for k, out in held.items())
            or vk == VK_Q and cmd and held.get(VK_LCONTROL) == VK_LWIN):  # Control+Command+Q, as on a Mac
        return LOCK
    fn = (globe or held.get(VK_RMENU) == 0) and vk in FN_LAYER
    pre = ()
    if cmd and vk in MAC_ENDS and not fn:
        if held[cmd]:
            pre, held[cmd] = ((held[cmd], False),), 0
        held[vk] = MAC_ENDS[vk]
        return pre + ((held[vk], True),) if pre else held[vk]
    if cmd and not held[cmd] and vk not in MODS:  # any other key brings Ctrl back
        held[cmd] = LAYOUT['ctrl'][cmd]
        pre = ((held[cmd], True),)
    if vk == VK_TAB and cmd:  # Command+Tab switches apps even while Command is Ctrl: it becomes Alt until let go
        held[vk], ctrl, held[cmd] = vk, held[cmd], VK_LMENU
        return pre + ((ctrl, False), (VK_LMENU, True), (vk, True))
    if cmd and vk in MAC_TAPS and MODS & held.keys() == {cmd} and not (vk == VK_Q and shell_focused()):
        held[vk], ctrl, held[cmd] = 0, held[cmd], 0  # typed once; Ctrl comes back with the next key
        return pre + ((ctrl, False),) + tap(MAC_TAPS[vk])
    if vk in WORD and held.get(VK_LMENU) == VK_LMENU and s['command'] == 'ctrl':
        pre += hand_off(held, VK_LMENU, VK_LCONTROL)  # Option+arrow / Delete: Option is Ctrl until let go
    if vk == VK_TAB and held.get(VK_LCONTROL) == VK_LWIN:
        pre += hand_off(held, VK_LCONTROL, VK_RCONTROL)  # Control+Tab switches tabs, as on a Mac (Right Ctrl, so
        # release_all knows it was sent: a key held as itself is one the system saw pressed)
    if s['fn'] and vk == VK_RMENU:
        out = 0
    elif fn:
        out = FN_LAYER[vk]
    elif cmd and vk in MAC_TOPS:
        out = MAC_TOPS[vk]
    elif s['media'] != globe and vk in TOP_ROW and not MODS & held.keys():  # Globe swaps F8 and play, as on a Mac;
        # Right Option as Fn counts as a modifier: with it, F8 is F8
        out = TOP_ROW[vk]
        if isinstance(out, tuple):  # a Windows shortcut, typed once on the press; repeats and release do nothing
            held[vk] = 0
            return pre + tap(out)
    else:
        out = LAYOUT[s['command']].get(vk, vk)
    held[vk] = out
    return pre + ((out, True),) if pre else out


user32 = ctypes.WinDLL('user32', use_last_error=True)
uxtheme = ctypes.WinDLL('uxtheme')
shcore = ctypes.WinDLL('shcore')
kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [('vkCode', W.DWORD), ('scanCode', W.DWORD), ('flags', W.DWORD), ('time', W.DWORD),
                ('dwExtraInfo', ctypes.c_size_t)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [('wVk', W.WORD), ('wScan', W.WORD), ('dwFlags', W.DWORD), ('time', W.DWORD),
                ('dwExtraInfo', ctypes.c_size_t)]


class MOUSEINPUT(ctypes.Structure):  # only here so the union, and INPUT, have the size SendInput checks
    _fields_ = [('dx', W.LONG), ('dy', W.LONG), ('mouseData', W.DWORD), ('dwFlags', W.DWORD),
                ('time', W.DWORD), ('dwExtraInfo', ctypes.c_size_t)]


class INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [('ki', KEYBDINPUT), ('mi', MOUSEINPUT)]
    _anonymous_ = ('u',)
    _fields_ = [('type', W.DWORD), ('u', _U)]


HOOKPROC = ctypes.WINFUNCTYPE(W.LPARAM, ctypes.c_int, W.WPARAM, W.LPARAM)
WINEVENTPROC = ctypes.WINFUNCTYPE(None, W.HANDLE, W.DWORD, W.HWND, W.LONG, W.LONG, W.DWORD, W.DWORD)
user32.SetWinEventHook.argtypes = (W.DWORD, W.DWORD, W.HMODULE, WINEVENTPROC, W.DWORD, W.DWORD, W.DWORD)
user32.SetWinEventHook.restype = W.HANDLE
user32.SetWindowsHookExW.argtypes = (ctypes.c_int, HOOKPROC, W.HINSTANCE, W.DWORD)
user32.SetWindowsHookExW.restype = W.HHOOK
user32.CallNextHookEx.argtypes = (W.HHOOK, ctypes.c_int, W.WPARAM, W.LPARAM)
user32.CallNextHookEx.restype = W.LPARAM
user32.SendInput.argtypes = (W.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
user32.SendInput.restype = W.UINT
user32.MapVirtualKeyW.argtypes = (W.UINT, W.UINT)
user32.MapVirtualKeyW.restype = W.UINT
user32.LockWorkStation.restype = W.BOOL
user32.GetForegroundWindow.restype = W.HWND
user32.GetClassNameW.argtypes = (W.HWND, W.LPWSTR, ctypes.c_int)
shell32 = ctypes.WinDLL('shell32')
user32.MessageBoxW.argtypes = (W.HWND, W.LPCWSTR, W.LPCWSTR, W.UINT)
user32.FindWindowW.argtypes = (W.LPCWSTR, W.LPCWSTR)
user32.FindWindowW.restype = W.HWND
user32.GetWindowThreadProcessId.argtypes = (W.HWND, ctypes.POINTER(W.DWORD))
user32.PostMessageW.argtypes = (W.HWND, W.UINT, W.WPARAM, W.LPARAM)
user32.CreateIconFromResourceEx.argtypes = (ctypes.c_char_p, W.DWORD, W.BOOL, W.DWORD, ctypes.c_int, ctypes.c_int, W.UINT)
user32.CreateIconFromResourceEx.restype = W.HICON
user32.MonitorFromPoint.argtypes = (W.POINT, W.DWORD)
user32.MonitorFromPoint.restype = W.HANDLE
user32.GetMonitorInfoW.argtypes = (W.HANDLE, ctypes.c_void_p)
user32.TrackPopupMenuEx.argtypes = (W.HANDLE, W.UINT, ctypes.c_int, ctypes.c_int, W.HWND, ctypes.c_void_p)
user32.GetSystemMetricsForDpi.argtypes = (ctypes.c_int, W.UINT)
shcore.GetDpiForMonitor.argtypes = (W.HANDLE, ctypes.c_int, ctypes.POINTER(W.UINT), ctypes.POINTER(W.UINT))


def shell_focused():
    """The desktop or taskbar has focus (or nothing does), where Alt+F4 opens Shut Down instead of closing an app."""
    hwnd, name = user32.GetForegroundWindow(), ctypes.create_unicode_buffer(32)
    user32.GetClassNameW(hwnd, name, 32)
    return not hwnd or name.value in ('Progman', 'WorkerW', 'Shell_TrayWnd', 'Shell_SecondaryTrayWnd')


class NOTIFYICONIDENTIFIER(ctypes.Structure):
    _fields_ = [('cbSize', W.DWORD), ('hWnd', W.HWND), ('uID', W.UINT), ('guidItem', ctypes.c_byte * 16)]


def clicked_icon(icon):
    """The menu just closed on a mouse-down over the tray icon, so that click's button-up is on its way."""
    # shortcut: uID 0 relies on pystray passing hID=, which isn't a NOTIFYICONDATAW field; recheck on a pystray upgrade
    nid = NOTIFYICONIDENTIFIER(ctypes.sizeof(NOTIFYICONIDENTIFIER), icon._hwnd, 0)
    rect, pt = W.RECT(), W.POINT()
    return (any(user32.GetAsyncKeyState(b) & 0x8000 for b in (1, 2))  # VK_LBUTTON / VK_RBUTTON still down
            and not ctypes.windll.shell32.Shell_NotifyIconGetRect(ctypes.byref(nid), ctypes.byref(rect))
            and user32.GetCursorPos(ctypes.byref(pt))
            and rect.left <= pt.x < rect.right and rect.top <= pt.y < rect.bottom)


kernel32.GetModuleHandleW.argtypes = (W.LPCWSTR,)
kernel32.GetModuleHandleW.restype = W.HMODULE
kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, W.BOOL, W.LPCWSTR)
kernel32.CreateMutexW.restype = W.HANDLE

WM_KEYDOWN, WM_SYSKEYDOWN, LLKHF_INJECTED = 0x100, 0x104, 0x10
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, INPUT_KEYBOARD = 1, 2, 1
lock = threading.Lock()
held = {}


def send(vk, down):
    sc = user32.MapVirtualKeyW(vk, 4)  # MAPVK_VK_TO_VSC_EX: 0xE0xx for extended keys
    ext = sc >> 8 == 0xE0 or vk in NAV  # nav keys map to numpad scan codes without the E0 prefix
    flags = (0 if down else KEYEVENTF_KEYUP) | (KEYEVENTF_EXTENDEDKEY if ext else 0)
    i = INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(vk, sc & 0xFF, flags, 0, 0))
    return user32.SendInput(1, ctypes.byref(i), ctypes.sizeof(INPUT))  # 0: refused


def release_all():
    """Let go of every key we sent. One that Windows refuses stays in held, for desktop_switched to try again."""
    with lock:
        sent = {vk: out for vk, out in held.items() if out > 0 and out != vk}  # not swallowed (0), DIM or BRIGHTEN
        held.clear()
    for vk, out in sent.items():  # outside the lock: the hook, which SendInput waits for, may be waiting for it
        if out in (VK_LWIN, VK_RWIN, VK_LMENU, VK_RMENU):  # let go alone, it would open Start or the menu bar
            send(MASK, True), send(MASK, False)
        if not send(out, False):
            with lock:
                held.setdefault(vk, out)


@WINEVENTPROC
def desktop_switched(*_):
    """The lock screen, Ctrl+Alt+Delete or a UAC prompt came or went. Keys let go there never reach the hook, so
    without this Ctrl stays down after Command+Shift+Enter, or F1-F12 stay plain after Command+L. Windows refuses
    our key-ups while it has the input and takes them on the way back."""
    release_all()


class GUID(ctypes.Structure):
    _fields_ = [('b', ctypes.c_ubyte * 16)]


class SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [('ACLineStatus', ctypes.c_ubyte), ('BatteryFlag', ctypes.c_ubyte), ('BatteryLifePercent', ctypes.c_ubyte),
                ('SystemStatusFlag', ctypes.c_ubyte), ('BatteryLifeTime', W.DWORD), ('BatteryFullLifeTime', W.DWORD)]


def power():
    s = SYSTEM_POWER_STATUS()
    kernel32.GetSystemPowerStatus(ctypes.byref(s))
    return s


powrprof = ctypes.WinDLL('powrprof')
VIDEO, BRIGHTNESS = (GUID((ctypes.c_ubyte * 16)(*uuid.UUID(g).bytes_le)) for g in
                     ('7516b95f-f776-4464-8c53-06167f40cc99', 'aded5e82-b909-4619-9949-f5d71dac0bcb'))
steps = queue.SimpleQueue()


def brighten(step):
    """Move the built-in screen's brightness by step percent, through the power plan as the Settings slider does."""
    # shortcut: the laptop's own screen only; an external monitor needs DDC/CI (dxva2 SetVCPFeature 0x10), add
    # it if desktop users ask.
    ac = power().ACLineStatus == 1
    read = powrprof.PowerReadACValueIndex if ac else powrprof.PowerReadDCValueIndex
    write = powrprof.PowerWriteACValueIndex if ac else powrprof.PowerWriteDCValueIndex
    scheme, value = ctypes.POINTER(GUID)(), W.DWORD()
    if powrprof.PowerGetActiveScheme(None, ctypes.byref(scheme)):
        return
    try:
        if not read(None, scheme, ctypes.byref(VIDEO), ctypes.byref(BRIGHTNESS), ctypes.byref(value)):
            write(None, scheme, ctypes.byref(VIDEO), ctypes.byref(BRIGHTNESS), min(100, max(0, value.value + step)))
            powrprof.PowerSetActiveScheme(None, scheme)
    finally:
        kernel32.LocalFree(scheme)


def brightness_loop():  # off the hook's thread: Windows drops a keyboard hook that answers slowly
    while True:
        step = steps.get()
        while not steps.empty():  # a held key repeats faster than the screen changes: apply the sum once
            step += steps.get_nowait()
        brighten(step)


def open_browser():
    """The default browser. Its media key (VK_BROWSER_HOME) does nothing on PCs with no app assigned to it."""
    exe, size = ctypes.create_unicode_buffer(1024), W.DWORD(1024)
    if not ctypes.windll.shlwapi.AssocQueryStringW(0, 2, 'https', 'open', exe, ctypes.byref(size)):  # its executable
        os.startfile(exe.value)


@HOOKPROC
def hook(code, wparam, lparam):
    if code == 0 and (kbd or cabled):
        k = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
        if not k.flags & LLKHF_INJECTED:  # our own SendInput, and other remappers', pass untouched
            down = wparam in (WM_KEYDOWN, WM_SYSKEYDOWN)
            if listening == 'keys' and k.vkCode in (VK_GLOBE, VK_TOUCH):  # Setup's Press the Globe Key: no emoji, no lock
                with lock:  # held as swallowed: people rest a finger on Touch ID, and its repeats must not lock the PC
                    if down:
                        heard.add(k.vkCode)
                        held[k.vkCode] = 0
                    else:
                        held.pop(k.vkCode, None)
                return 1
            with lock:
                out = decide(k.vkCode, down, held, settings)
                if listening == 'copy' and down and k.vkCode == VK_C:  # Setup's How Do You Copy?
                    heard.update({'ctrl'} if {VK_LWIN, VK_RWIN} & held.keys() else
                                 {'alt'} if {VK_LCONTROL, VK_RCONTROL} & held.keys() else ())
            if out != k.vkCode:
                if out == LOCK:
                    release_all()
                    user32.LockWorkStation()
                elif out in (DIM, BRIGHTEN):
                    if down:  # holding the key keeps going, as on a Mac
                        steps.put(10 if out == BRIGHTEN else -10)
                elif out == BROWSER:
                    threading.Thread(target=open_browser, daemon=True).start()
                elif isinstance(out, tuple):
                    for vk, d in out:
                        send(vk, d)
                elif out:
                    send(out, down)
                return 1
    return user32.CallNextHookEx(None, code, wparam, lparam)


# --- window ----------------------------------------------------------------------------------
# One window for everything the app has to say. Real Win32 text and buttons, so Narrator, Tab, Enter and Esc work;
# the picture is drawn at the display's own scale. A page is a dict, worked out again from the app's state ten times
# a second (App.page), so it moves on by itself when the keyboard connects or a key is pressed.
WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
gdi32, dwmapi = ctypes.WinDLL('gdi32'), ctypes.WinDLL('dwmapi')


class WNDCLASSW(ctypes.Structure):
    _fields_ = [('style', W.UINT), ('lpfnWndProc', WNDPROC), ('cbClsExtra', ctypes.c_int), ('cbWndExtra', ctypes.c_int),
                ('hInstance', W.HINSTANCE), ('hIcon', W.HICON), ('hCursor', W.HANDLE), ('hbrBackground', W.HBRUSH),
                ('lpszMenuName', W.LPCWSTR), ('lpszClassName', W.LPCWSTR)]


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [('hdc', W.HDC), ('fErase', W.BOOL), ('rcPaint', W.RECT), ('fRestore', W.BOOL), ('fIncUpdate', W.BOOL),
                ('rgbReserved', ctypes.c_byte * 32)]


class DRAWITEMSTRUCT(ctypes.Structure):
    _fields_ = [('CtlType', W.UINT), ('CtlID', W.UINT), ('itemID', W.UINT), ('itemAction', W.UINT), ('itemState', W.UINT),
                ('hwndItem', W.HWND), ('hDC', W.HDC), ('rcItem', W.RECT), ('itemData', ctypes.c_size_t)]


for lib, name, result, *args in (
        (user32, 'RegisterClassW', W.ATOM, ctypes.POINTER(WNDCLASSW)),
        (user32, 'CreateWindowExW', W.HWND, W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int,
         ctypes.c_int, W.HWND, W.HANDLE, W.HINSTANCE, ctypes.c_void_p),
        (user32, 'DefWindowProcW', ctypes.c_ssize_t, W.HWND, W.UINT, W.WPARAM, W.LPARAM),
        (user32, 'SendMessageW', ctypes.c_ssize_t, W.HWND, W.UINT, W.WPARAM, W.LPARAM),
        (user32, 'DestroyWindow', W.BOOL, W.HWND), (user32, 'SetFocus', W.HWND, W.HWND), (user32, 'GetFocus', W.HWND),
        (user32, 'SetForegroundWindow', W.BOOL, W.HWND), (user32, 'ShowWindow', W.BOOL, W.HWND, ctypes.c_int),
        (user32, 'IsDialogMessageW', W.BOOL, W.HWND, ctypes.POINTER(W.MSG)),
        (user32, 'InvalidateRect', W.BOOL, W.HWND, ctypes.c_void_p, W.BOOL),
        (user32, 'BeginPaint', W.HDC, W.HWND, ctypes.POINTER(PAINTSTRUCT)),
        (user32, 'EndPaint', W.BOOL, W.HWND, ctypes.POINTER(PAINTSTRUCT)),
        (user32, 'FillRect', ctypes.c_int, W.HDC, ctypes.POINTER(W.RECT), W.HBRUSH),
        (user32, 'DrawTextW', ctypes.c_int, W.HDC, W.LPCWSTR, ctypes.c_int, ctypes.POINTER(W.RECT), W.UINT),
        (user32, 'GetDC', W.HDC, W.HWND), (user32, 'ReleaseDC', ctypes.c_int, W.HWND, W.HDC),
        (user32, 'WindowFromPoint', W.HWND, W.POINT), (user32, 'LoadCursorW', W.HANDLE, W.HINSTANCE, ctypes.c_void_p),
        (user32, 'SetTimer', ctypes.c_size_t, W.HWND, ctypes.c_size_t, W.UINT, ctypes.c_void_p),
        (user32, 'NotifyWinEvent', None, W.DWORD, W.HWND, W.LONG, W.LONG),
        (user32, 'SetWindowPos', W.BOOL, W.HWND, W.HWND, *[ctypes.c_int] * 4, W.UINT),
        (gdi32, 'CreateSolidBrush', W.HBRUSH, W.COLORREF), (gdi32, 'DeleteObject', W.BOOL, W.HANDLE),
        (gdi32, 'SelectObject', W.HANDLE, W.HDC, W.HANDLE), (gdi32, 'SetTextColor', W.COLORREF, W.HDC, W.COLORREF),
        (gdi32, 'SetBkMode', ctypes.c_int, W.HDC, ctypes.c_int),
        (gdi32, 'SetDIBitsToDevice', ctypes.c_int, W.HDC, *[ctypes.c_int] * 2, *[W.DWORD] * 2, *[ctypes.c_int] * 2,
         *[W.UINT] * 2, ctypes.c_char_p, ctypes.c_void_p, W.UINT),
        (gdi32, 'CreateFontW', W.HANDLE, *[ctypes.c_int] * 5, *[W.DWORD] * 8, W.LPCWSTR),
        (dwmapi, 'DwmSetWindowAttribute', ctypes.c_long, W.HWND, W.DWORD, ctypes.c_void_p, W.DWORD)):
    getattr(lib, name).argtypes, getattr(lib, name).restype = args, result

LOOKS = {  # window, picture, text, quieter text, key, its edge, accent, text on it, accent as text; each pair clears 4.5:1
    'light': ((255, 255, 255), (243, 243, 245), (0, 0, 0), (90, 90, 95), (255, 255, 255), (208, 208, 213),
              (10, 100, 235), (255, 255, 255), (0, 88, 208)),
    'dark': ((30, 30, 32), (42, 42, 45), (255, 255, 255), (180, 180, 186), (66, 66, 70), (92, 92, 97),
             (10, 100, 235), (255, 255, 255), (120, 182, 255))}


def look():
    """The window's colours: the apps' light or dark, or a Contrast theme's own."""
    if contrast():
        window, text, face, face_text, mark, mark_text, link = (
            (c & 255, c >> 8 & 255, c >> 16 & 255) for c in map(user32.GetSysColor, (5, 8, 15, 18, 13, 14, 26)))
        return window, window, text, text, face, face_text, mark, mark_text, link
    return LOOKS['light' if light_apps() else 'dark']


def light_apps():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r'Software\Microsoft\Windows\CurrentVersion\Themes\Personalize') as k:
            return winreg.QueryValueEx(k, 'AppsUseLightTheme')[0] == 1
    except OSError:
        return True


def tile(n):
    """The app's icon, n pixels wide: the tray's bolt on a dark tile."""
    big = Image.new('RGBA', (1024, 1024))
    d, pts = ImageDraw.Draw(big), [(128 + x * 24, 128 + y * 24) for x, y in BOLT]
    d.rounded_rectangle((32, 32, 991, 991), 224, fill=(28, 28, 30))
    d.polygon(pts, fill='white')
    d.line(pts + pts[:1], fill='white', width=40, joint='curve')  # rounded corners, as in the tray
    return big.resize((n, n), Image.LANCZOS)


ROWS = [[14.5 / 14] * 14, [1] * 13 + [1.5], [1.5] + [1] * 13, [1.75] + [1] * 11 + [1.75], [2.25] + [1] * 10 + [2.25],
        [1, 1, 1, 1.25, 5, 1.25, 1, 1, 1, 1]]  # a Magic Keyboard's keys, in key widths


def picture(kind, w, h, c, scale):
    """The picture at the top of a page, w×h pixels. kind: (name, *what it shows)."""
    S = 3  # drawn 3x and averaged down, for smooth edges
    window, back, text, quiet, key, edge, accent, on_accent, _ = c
    img = Image.new('RGB', (w * S, h * S), back)
    d, u = ImageDraw.Draw(img), scale * S  # u: one 96-dpi pixel
    name, *shows = kind
    font = lambda px, bold=False: ImageFont.truetype('seguisb.ttf' if bold else 'segoeui.ttf', round(px * u))

    def cap(x, y, size, fill, line, label=None, icon=None, wide=1.0):
        half = size / 2 * u
        d.rounded_rectangle((x - half * wide, y - half, x + half * wide, y + half), size * .19 * u, fill=fill,
                            outline=line, width=max(round(1.2 * u), 1))
        ink, r, lw = on_accent if fill == accent else text, size * .23 * u, max(round(size * .035 * u), 1)
        if label:
            d.text((x, y), label, font=ImageFont.truetype('seguisym.ttf', round(size * .42 * u)) if label == '⌘'
                   else font(size * (.34 if len(label) == 1 else .25), True), fill=ink, anchor='mm')
        elif icon == 'globe':
            for ax, ay in ((r, r), (r * .45, r)):
                d.ellipse((x - ax, y - ay, x + ax, y + ay), outline=ink, width=lw)
            for dy, dx in ((0, r), (-r * .5, r * .86), (r * .5, r * .86)):
                d.line((x - dx, y + dy, x + dx, y + dy), fill=ink, width=lw)
        elif icon == 'touch':
            d.ellipse((x - r * 1.15, y - r * 1.15, x + r * 1.15, y + r * 1.15), outline=ink, width=lw)
        elif icon == 'tick':
            d.line([(x - r, y), (x - r * .25, y + r * .75), (x + r, y - r * .7)], fill=ink, width=lw * 2, joint='curve')

    cx, cy = w * S / 2, h * S / 2
    if name == 'keyboard':  # shows: {'globe' or 'touch': 'ask', 'quiet' or 'done'}
        kw, gap, rh = 24.5 * u, 3 * u, 19.5 * u
        small = dict(fill=back if key == window else key, outline=edge, width=max(round(.7 * u), 1))
        left, y = cx - 14.5 * kw / 2, cy - 3 * rh
        d.rounded_rectangle((left - 7 * u, y - 7 * u, left + 14.5 * kw + 4 * u, y + 6 * rh + 4 * u), 9 * u, fill=window, outline=edge,
                            width=max(round(u), 1))
        for i, row in enumerate(ROWS):
            x = left
            for j, units in enumerate(row):
                box = [x, y, x + units * kw - gap, y + rh - gap]
                if i == 5 and j == 8:  # up over down
                    mid = (box[1] + box[3]) / 2
                    d.rounded_rectangle((box[0], box[1], box[2], mid - u), 2 * u, **small)
                    box[1] = mid + u
                d.rounded_rectangle(box, 3.5 * u, **small)
                x += units * kw
            y += rh
        for which, x, y in (('globe', left + kw / 2, cy + 2.45 * rh), ('touch', left + 14 * kw, cy - 2.6 * rh)):
            state = shows[0].get(which)
            if state:  # the two keys, enlarged where they are, so people know where to look
                cap(x, y, 66, *((key, edge) if state == 'quiet' else (accent, accent)),
                    icon='tick' if state == 'done' else which)
    elif name == 'copy':  # shows: nothing; the same question as the two buttons
        for x, label in ((cx - 105 * u, '⌘'), (cx + 105 * u, 'control')):
            cap(x - 34 * u, cy, 62, key, edge, label)
            cap(x + 34 * u, cy, 62, key, edge, 'C')
    elif name == 'taskbar':  # shows: (percent, charging) or None
        light = sum(back) > 384
        glyph = render(shows[0], light, None if not contrast() else text, round(104 * u))
        img.paste(glyph, (round(cx - 52 * u), round(cy - 52 * u)), glyph)
        d.line([(cx - 122 * u, cy + 6 * u), (cx - 110 * u, cy - 6 * u), (cx - 98 * u, cy + 6 * u)], fill=quiet, width=round(3 * u),
               joint='curve')
        for dy, line in ((-14, time.strftime('%H:%M')), (14, time.strftime('%d %b'))):
            d.text((cx + 150 * u, cy + dy * u), line, font=font(19), fill=quiet, anchor='rm')
    elif name == 'tile':
        icon = tile(round(96 * u))
        img.paste(icon, (round(cx - 48 * u), round(cy - 48 * u)), icon)
    return img.resize((w, h), Image.LANCZOS)


class Window:
    """Shows page() until it returns None. Pages: title, text, picture, note, rows, progress, and up to two buttons,
    (label, what it does), the first one filled in."""
    WIDTH, HEIGHT = 460, 480

    def __init__(self, page, scale=None):
        self.page, self.scale, self.seen, self.hwnd, self.parts, self.hover = page, scale, None, None, {}, None
        self.progress = None

    def run(self):
        """Blocks until closed: give it its own thread, never the hook's."""
        if not self.scale:
            dpi = W.UINT(96)
            try:  # the primary monitor's, where it opens
                shcore.GetDpiForMonitor(user32.MonitorFromPoint(W.POINT(0, 0), 1), 0, ctypes.byref(dpi), ctypes.byref(W.UINT()))
            except AttributeError:  # before Windows 8.1
                pass
            self.scale = dpi.value / 96
        self.proc = WNDPROC(self.message)  # kept: Windows calls it as long as the window lives
        name = f'SugmaBoard{id(self)}'
        user32.RegisterClassW(ctypes.byref(WNDCLASSW(0, self.proc, 0, 0, None, None, user32.LoadCursorW(None, 32512), None,
                                                    None, name)))
        self.hwnd = user32.CreateWindowExW(0, name, 'Sugma Board', 0x02CA0000, 0, 0, 10, 10, None, None, None, None)
        self.icons = []
        for big in (0, 1):  # title bar, Alt+Tab
            png, n = io.BytesIO(), user32.GetSystemMetrics(11 if big else 49)
            tile(n).save(png, 'PNG')
            self.icons.append(user32.CreateIconFromResourceEx(png.getvalue(), png.tell(), True, 0x30000, n, n, 0))
            user32.SendMessageW(self.hwnd, 0x80, big, self.icons[-1])
        self.tick()
        user32.ShowWindow(self.hwnd, 5)
        user32.SetForegroundWindow(self.hwnd)
        user32.SetTimer(self.hwnd, 1, 100, None)
        msg = W.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if not user32.IsDialogMessageW(self.hwnd, ctypes.byref(msg)):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        for icon in self.icons:
            user32.DestroyIcon(icon)

    def px(self, n):
        return round(n * self.scale)

    def tick(self):
        page, colours = self.page(), look()
        if page is None:
            return user32.DestroyWindow(self.hwnd)
        seen = {**page, 'progress': None, 'buttons': [label for label, _ in page.get('buttons', ())]}, colours
        moved_on, self.does = self.seen is None or self.seen[0]['title'] != page['title'], [do for _, do in page.get('buttons', ())]
        if seen != self.seen:  # what people see, not the functions behind it, which are new each time
            self.seen = seen
            self.build(page, colours, moved_on)
        if page.get('progress') != self.progress:
            self.progress = page.get('progress')
            bar = W.RECT(0, self.px(196), self.px(self.WIDTH), self.px(200))
            user32.InvalidateRect(self.hwnd, ctypes.byref(bar), False)
        point = W.POINT()
        user32.GetCursorPos(ctypes.byref(point))
        over = user32.WindowFromPoint(point)
        if over != self.hover:
            for hwnd in (over, self.hover):
                if hwnd in self.parts:
                    user32.InvalidateRect(hwnd, None, False)
            self.hover = over

    def font(self, size, weight=400):
        face = 'Segoe UI Variable Display' if size > 18 else 'Segoe UI Variable Text'  # Windows 10 falls back to Segoe UI
        return gdi32.CreateFontW(-self.px(size), 0, 0, 0, weight, 0, 0, 0, 1, 0, 0, 5, 0, face)

    def height(self, text, font, width):
        dc, box = user32.GetDC(self.hwnd), W.RECT(0, 0, width, 0)
        old = gdi32.SelectObject(dc, font)
        user32.DrawTextW(dc, text, -1, ctypes.byref(box), 0x410)  # DT_CALCRECT, DT_WORDBREAK
        gdi32.SelectObject(dc, old)
        user32.ReleaseDC(self.hwnd, dc)
        return box.bottom

    def build(self, page, colours, moved_on):
        px, width = self.px, page.get('width', self.WIDTH)
        for hwnd in self.parts:
            user32.DestroyWindow(hwnd)
        for handle in getattr(self, 'handles', ()):
            gdi32.DeleteObject(handle)
        rgb = lambda c: c[0] | c[1] << 8 | c[2] << 16
        self.colours, self.parts = colours, {}
        self.back, title, body, small, strong = self.handles = (
            gdi32.CreateSolidBrush(rgb(colours[0])), self.font(24, 600), self.font(15), self.font(13), self.font(14, 600))
        self.button_font = strong

        def put(kind, text, x, y, w, h, font, colour, style, ident=0):
            hwnd = user32.CreateWindowExW(0, kind, text, 0x50000000 | style, x, y, w, h, self.hwnd, ident, None, None)
            user32.SendMessageW(hwnd, 0x30, font, 0)
            self.parts[hwnd] = rgb(colour), text, ident
            return hwnd

        y, side = px(24), px(36)
        if 'picture' in page:
            size = px(width), px(200)
            self.image = picture(page['picture'], *size, colours, self.scale).tobytes('raw', 'BGRX'), size
            y += px(200)
        else:
            self.image = None
        inner = px(width) - 2 * side
        for text, font, colour, gap in ((page['title'], title, colours[2], 8), (page.get('text'), body, colours[2], 14),
                                        (page.get('note'), small, colours[3], 0)):
            if text:
                h = self.height(text, font, inner)
                head = put('STATIC', text, side, y, inner, h, font, colour, 0x81)  # SS_CENTER, SS_NOPREFIX
                if font == title:
                    heading = head
                y += h + px(gap)
        if 'columns' in page:  # [[(keys, what they do)]]
            top, y = y + px(16), 0
            wide = inner // len(page['columns'])
            for n, rows in enumerate(page['columns']):
                x, row_y = side + n * wide, top
                for keys, does in rows:
                    h = max(self.height(keys, strong, px(150)), self.height(does, body, wide - px(170)))
                    put('STATIC', keys, x, row_y, px(150), h, strong, colours[2], 0x80)
                    put('STATIC', does, x + px(156), row_y, wide - px(170), h, body, colours[3], 0x80)
                    row_y += h + px(10)
                y = max(y, row_y)
        buttons = page.get('buttons', ())
        y = max(y + px(20), (px(self.HEIGHT) if self.image else 0) - px(24) - px(40 * len(buttons)))
        for i, (label, _) in enumerate(buttons, 1):
            tall = i == 1 or page.get('style') == 'equal'
            put('BUTTON', label, px(width / 2 - 120), y, px(240), px(40 if tall else 32), strong, colours[2],
                0x1000B, 100 + i)  # WS_TABSTOP, BS_OWNERDRAW
            y += px(48 if i == 1 else 32)
        y = max(y + px(24) - px(8) * (len(buttons) == 1), px(self.HEIGHT) if self.image else 0)
        dark = ctypes.c_int(sum(colours[0]) < 384)
        dwmapi.DwmSetWindowAttribute(self.hwnd, 20, ctypes.byref(dark), 4)  # DWMWA_USE_IMMERSIVE_DARK_MODE
        caption = ctypes.c_int(rgb(colours[1] if self.image else colours[0]))
        dwmapi.DwmSetWindowAttribute(self.hwnd, 35, ctypes.byref(caption), 4)  # DWMWA_CAPTION_COLOR, Windows 11
        frame, area = W.RECT(0, 0, px(width), y), W.RECT()
        user32.AdjustWindowRectExForDpi(ctypes.byref(frame), 0x02CA0000, False, 0, round(self.scale * 96))
        w, h = frame.right - frame.left, frame.bottom - frame.top
        user32.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0)  # SPI_GETWORKAREA
        if getattr(self, 'placed', None):  # keep its middle where it is
            user32.GetWindowRect(self.hwnd, ctypes.byref(area))
        self.placed = True
        user32.SetWindowPos(self.hwnd, None, (area.left + area.right - w) // 2, max((area.top + area.bottom - h) // 2, 0),
                            w, h, 0x14)  # SWP_NOZORDER, SWP_NOACTIVATE
        user32.InvalidateRect(self.hwnd, None, True)
        first = next((hwnd for hwnd, part in self.parts.items() if part[2] == 101), None)
        if first:
            user32.SetFocus(first)
        if moved_on:
            user32.NotifyWinEvent(2, heading, -4, 0)  # EVENT_SYSTEM_ALERT: Narrator reads the new page's title

    def press(self, number):
        if 0 < number <= len(self.does):
            self.does[number - 1]()
            self.tick()

    def message(self, hwnd, msg, wparam, lparam):
        if msg == 0x113:  # WM_TIMER
            self.tick()
        elif msg == 0x111 and wparam >> 16 == 0:  # WM_COMMAND: Esc (2, IDCANCEL), a click or Enter
            if wparam == 2:
                user32.DestroyWindow(hwnd)
            else:  # Enter comes as the first button, whichever has the focus
                self.press(self.parts.get(user32.GetFocus(), (0, 0, wparam))[2] - 100)
        elif msg == 0x400:  # DM_GETDEFID
            return 0x534B0065
        elif msg == 0x138:  # WM_CTLCOLORSTATIC
            gdi32.SetTextColor(wparam, self.parts.get(lparam, (0,))[0])
            gdi32.SetBkMode(wparam, 1)
            return self.back
        elif msg == 0x2B:  # WM_DRAWITEM
            self.draw_button(ctypes.cast(lparam, ctypes.POINTER(DRAWITEMSTRUCT)).contents)
            return 1
        elif msg == 0x14:  # WM_ERASEBKGND
            for box in ((0, self.px(200), 10000, 10000), (self.image[1][0], 0, 10000, 10000)) if self.image else ((0, 0, 10000, 10000),):
                user32.FillRect(wparam, ctypes.byref(W.RECT(*box)), self.back)  # around the picture, so that doesn't flicker
            return 1
        elif msg == 0x0F:  # WM_PAINT
            ps = PAINTSTRUCT()
            dc = user32.BeginPaint(hwnd, ctypes.byref(ps))
            if self.image:
                self.blit(dc, *self.image, 0, 0)
                if self.progress is not None:
                    bar = Image.new('RGB', (self.px(self.WIDTH), self.px(4)), self.colours[5])
                    bar.paste(self.colours[6], (0, 0, round(bar.width * self.progress), bar.height))
                    self.blit(dc, bar.tobytes('raw', 'BGRX'), bar.size, 0, self.px(196))
            user32.EndPaint(hwnd, ctypes.byref(ps))
        elif msg == 0x02:  # WM_DESTROY
            user32.PostQuitMessage(0)
        else:
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)
        return 0

    @staticmethod
    def blit(dc, data, size, x, y):
        w, h = size
        header = (ctypes.c_uint32 * 10)(40, w, -h & 0xFFFFFFFF, 1 | 32 << 16)
        gdi32.SetDIBitsToDevice(dc, x, y, w, h, 0, 0, 0, h, data, header, 0)

    def draw_button(self, item):
        window, back, text, _, key, edge, accent, on_accent, link = self.colours
        w, h, first = item.rcItem.right, item.rcItem.bottom, item.CtlID == 101 and not self.seen[0].get('style')
        lit = item.hwndItem == self.hover or item.itemState & 1  # hovered or pressed
        fill = tuple(round(a + (b - a) * (.12 if lit else 0)) for a, b in zip(accent, text if sum(window) < 384 else (0, 0, 0)))
        S, img = 4, Image.new('RGB', (w * 4, h * 4), window)
        d, r = ImageDraw.Draw(img), h * S / 2
        if first:
            d.rounded_rectangle((3 * S, 3 * S, (w - 3) * S - 1, (h - 3) * S - 1), r - 3 * S, fill=fill)
        elif lit or self.seen[0].get('style') == 'equal':
            d.rounded_rectangle((3 * S, 3 * S, (w - 3) * S - 1, (h - 3) * S - 1), r - 3 * S, fill=key if lit else back, outline=edge, width=S)
        if item.itemState & 0x10 and not item.itemState & 0x200:  # focused, and moving by keyboard
            d.rounded_rectangle((0, 0, w * S - 1, h * S - 1), r, outline=text, width=round(1.5 * self.scale * S))
        img = img.resize((w, h), Image.LANCZOS)
        self.blit(item.hDC, img.tobytes('raw', 'BGRX'), img.size, 0, 0)
        old, ink = gdi32.SelectObject(item.hDC, self.button_font), on_accent if first else link
        gdi32.SetTextColor(item.hDC, ink[0] | ink[1] << 8 | ink[2] << 16)
        gdi32.SetBkMode(item.hDC, 1)
        user32.DrawTextW(item.hDC, self.parts[item.hwndItem][1], -1, ctypes.byref(item.rcItem), 0x825)  # centred, no &
        gdi32.SelectObject(item.hDC, old)


# --- pages -----------------------------------------------------------------------------------
window, opening = None, threading.Lock()  # one window at a time


def open_window(page):
    """Show a page in the window, or in the one already open."""
    global window
    with opening:
        if window:
            hear(None)  # the page that was waiting for a key is gone
            window.page = page
            return user32.SetForegroundWindow(window.hwnd)
        window = Window(page)

    def run():
        global window
        try:
            window.run()
        finally:
            window = None
            hear(None)
    threading.Thread(target=run, daemon=True).start()  # its own thread: Windows drops a hook that stops answering


listening, heard = None, set()  # what the open page waits for ('keys' or 'copy'), and what the hook has seen


def hear(what):
    global listening
    if what != listening:
        heard.clear()
        listening = what


def opened_again():
    """The app was opened while it is running: bring its window forward, or show the battery."""
    if window:
        user32.SetForegroundWindow(window.hwnd)
    else:
        open_window(home_page)


def close():
    window.page = lambda: None


def in_taskbar(show=None):
    """Whether Windows keeps the icon in view instead of behind ^ (None: it hasn't noted this app yet, or is Windows 10),
    or have it do so."""
    # shortcut: undocumented, but what Settings > Taskbar itself writes; if it goes, the button for it does too.
    root, exe = r'Control Panel\NotifyIconSettings', sys.executable.lower()
    for key in subkeys(winreg.HKEY_CURRENT_USER, root):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf'{root}\{key}', 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
                if winreg.QueryValueEx(k, 'ExecutablePath')[0].lower() != exe:
                    continue
                if show:
                    winreg.SetValueEx(k, 'IsPromoted', 0, winreg.REG_DWORD, 1)
                try:
                    return winreg.QueryValueEx(k, 'IsPromoted')[0] == 1
                except FileNotFoundError:
                    return False
        except OSError:
            continue


BLUETOOTH_SETTINGS = ('Open Bluetooth Settings', lambda: os.startfile('ms-settings:bluetooth'))


def connect_page():
    return dict(title='Connect your Magic Keyboard', picture=('keyboard', {}),
                text='Turn it on, then add it in Bluetooth settings.',
                note='This moves on by itself once it’s connected.', buttons=[BLUETOOTH_SETTINGS])


class Setup:
    """The first minutes: connect, turn the two keys on, press them, choose how to copy, and see where the battery is.
    One idea and one main button per page. everything=False: only the two keys; on=False: turn them off."""

    def __init__(self, everything=False, on=True):
        self.everything, self.on, self.step, self.since = everything, on, 'start' if on else 'ask', time.monotonic()
        self.cable = False  # carry on with only a cable
        self.pressed = 0, 0.0  # how many of the two keys, and when the last one was

    def cable_page(self):
        return dict(title='Connect over Bluetooth', picture=('keyboard', {}),
                    text='Unplug the cable, turn the keyboard off and on,\nthen add it in Bluetooth settings.',
                    note='Over a cable, Windows can’t show the battery.',
                    buttons=[BLUETOOTH_SETTINGS, ('Use the Cable', lambda: setattr(self, 'cable', True))])

    def go(self, step):
        self.step, self.since = step, time.monotonic()
        hear({'try': 'keys', 'copy': 'copy'}.get(step))

    def change(self):
        self.go('wait')

        def run():
            try:
                result = change_keys(self.on)
            except OSError:
                result = 'failed'
            if result == 'done' and self.on:
                self.start_with_windows()  # now, in case the window is closed before the end
            self.go({'done': 'back' if self.on else 'off'}.get(result, result))
        threading.Thread(target=run, daemon=True).start()

    def start_with_windows(self):
        try:
            autostart(True)
        except OSError:  # Start with Windows in the menu shows that it is off
            pass

    def copies(self, command):
        settings['command'] = command
        save_settings()
        self.go('done')

    def page(self):
        waited, keyboard = time.monotonic() - self.since, lambda **keys: ('keyboard', keys)
        if self.step == 'start':
            on = globe_keys()
            if on is None and not kbd and not (cabled and self.cable):
                return self.cable_page() if cabled else connect_page()
            settings.update(hinted=True, keys_offered=True)
            save_settings()
            self.go({False: 'ask', True: 'try'}.get(on) or ('copy' if self.everything else 'done'))
        if self.step == 'ask' and self.on:
            return dict(title='Turn on two more keys', picture=keyboard(globe='quiet', touch='quiet'),
                        text=f"Globe {ACTIONS[settings['globe']][2]}. Touch ID {ACTIONS[settings['touch']][2]}.",
                        note='Windows will ask for permission. Choose Yes.\n'
                             'The keyboard stays on Bluetooth. A cable only charges it.\n'
                             'Sugma Board will open when Windows starts.',
                        buttons=[('Turn On', self.change), ('Not Now', lambda: self.go('copy' if self.everything else 'end'))])
        if self.step == 'ask':
            return dict(title='Turn off the two keys?', picture=keyboard(globe='quiet', touch='quiet'),
                        text='Globe and Touch ID will do nothing.',
                        note='Windows will ask for permission. Choose Yes.\nThe keyboard can type over a USB cable again.',
                        buttons=[('Turn Off', self.change), ('Cancel', close)])
        if self.step == 'wait' or self.step == 'back' and not kbd and waited < 15:
            return dict(title='One moment', picture=keyboard(globe='quiet', touch='quiet'),
                        text='If Windows asks for permission, choose Yes.\nYour keyboard will reconnect by itself.',
                        progress=round(min(.95, (.6 if self.step == 'back' else 0) + (1 - 2.7 ** (-waited / 8)) * .6), 2))
        if self.step == 'back':
            if not kbd:
                return dict(title='Wake your keyboard', picture=keyboard(globe='quiet', touch='quiet'),
                            text='Turn it off, then on again.\nIf it’s on a cable, unplug it and plug it back in.')
            self.go('try')
        if self.step == 'try':
            globe, touch, now = VK_GLOBE in heard, VK_TOUCH in heard, time.monotonic()
            if len(heard) != self.pressed[0]:
                self.pressed = len(heard), now
            since = now - max(self.since, self.pressed[1])
            if globe and touch and since > .9:  # long enough to see the second tick
                self.go('copy' if self.everything else 'done')
            else:
                states = dict(globe='done' if globe else 'ask', touch='done' if touch else 'ask' if globe else 'quiet')
                title = 'Both keys work' if globe and touch else 'Now press Touch ID' if globe else 'Press the Globe key'
                text = ('' if globe and touch else 'It’s at the top right.' if globe else 'It’s at the bottom left.')
                return dict(title=title, picture=keyboard(**states), text=text or 'Nicely done.',
                            note='Nothing happening? Turn the keyboard off and on, or restart the PC.' if since > 12 else None,
                            style='plain', buttons=[] if globe and touch else [('Skip', lambda: self.go('copy' if self.everything else 'done'))])
        if self.step == 'copy':
            if heard:
                self.copies(next(iter(heard)))
            else:
                return dict(title='How do you copy?', picture=('copy',), style='equal', text='Press it now, or choose one.',
                            note='Your other shortcuts will follow. You can change this in the menu.',
                            buttons=[('Command+C, like a Mac', lambda: self.copies('ctrl')),
                                     ('Control+C, like a PC', lambda: self.copies('alt'))])
        if self.step == 'done':
            if not hasattr(self, 'started'):
                self.started = True
                self.start_with_windows()
            return home_page('You’re all set', 'Your battery is by the clock. Click it any time.' if not cabled else
                             'The app is by the clock. Click it any time.',
                             'Sugma Board opens when Windows starts.')
        if self.step == 'off':
            return dict(title='The two keys are off', picture=keyboard(), text='You can turn them on again in the menu.',
                        buttons=[('Done', close)])
        if self.step == 'declined':
            return dict(title='Windows needs your OK', picture=keyboard(globe='quiet', touch='quiet'),
                        text='Choose Yes when Windows asks.', note='Nothing has changed so far.',
                        buttons=[('Try Again', self.change), ('Not Now', lambda: self.go('copy' if self.everything else 'end'))])
        if self.step == 'failed':
            return dict(title='That didn’t work', picture=keyboard(globe='quiet', touch='quiet'),
                        text='Turn the keyboard off and on, then try again.\nIf it still doesn’t work, restart the PC.',
                        buttons=[('Try Again', self.change), ('Not Now', lambda: self.go('copy' if self.everything else 'end'))])
        return None


def home_page(title=None, text=None, note=None):
    """The battery, and where to find it. Also what opening the app again shows."""
    if not title and not kbd and not cabled:
        if globe_keys() is None:
            return connect_page()
        return dict(title='Wake your keyboard', picture=('keyboard', {}), text='Press any key. If nothing happens, turn it on.',
                    note='This moves on by itself once it’s connected.', buttons=[('Done', close), BLUETOOTH_SETTINGS])
    level = 'Fully charged' if kbd == (100, True) else f'{kbd[0]}%' + (', charging' if kbd[1] else '') if kbd else 'Connected by cable'
    hidden = in_taskbar() is False
    main = (('Always Show It', lambda: in_taskbar(True)) if hidden else
            ('Turn On Globe and Touch ID', lambda: open_window(Setup().page)) if not title and globe_keys() is False else None)
    buttons = [main, ('Done', close)] if main else [('Done', close)] if title else [('Done', close), ('Key Guide', key_guide)]
    notes = ['Windows hides new icons behind the ^ arrow.'] * hidden + [note] * bool(note)
    return dict(title=title or level, picture=('taskbar', kbd), text=text or eta or 'Click the number by the clock for the menu.',
                note='\n'.join(notes) or None, buttons=buttons)


def guide(s, keys_on):
    """[(keys, what they do)] for settings s; keys_on: the Globe and Touch ID keys are turned on."""
    fn = 'Globe' if keys_on else 'Right Option' if s['fn'] else None
    rows = [(key, ACTIONS[s[which]][2].capitalize().replace('pc', 'PC')) for key, which in (('Globe', 'globe'), ('Touch ID', 'touch'))] if keys_on else []
    rows += MODES[s['command']][1]
    if s['media']:
        rows += [('F1, F2', 'Screen brightness')] if VK_F1 in TOP_ROW else []
        rows += [('F3, F4', 'Task View, Search'), ('F5, F6', 'Voice Typing, Notifications'), ('F7, F8, F9', 'Back, play, forward'),
                 ('F10, F11, F12', 'Mute, volume down, up')]
    if fn:
        rows += [(f'{fn}+Delete', 'Delete forward'), (f'{fn}+arrows', 'Home, End, Page Up, Page Down')]
        if s['media'] or keys_on:
            rows += [(f'{fn}+F5', 'Refresh. Any F-key works' if s['media'] else 'Voice Typing. Any F-key works')]
    return rows


def guide_page():
    rows = guide(settings, bool(globe_keys()))
    half = (len(rows) + 1) // 2
    return dict(title='Your keys', width=780, columns=[rows[:half], rows[half:]], buttons=[('Done', close)])


def about_page():
    """The version, and the licences of what the exe is built from, which build.py puts inside it."""
    licences = os.path.join(getattr(sys, '_MEIPASS', ''), 'LICENSES.txt')
    return dict(title='Sugma Board', picture=('tile',), text=f'Version {__version__}',
                note='For Magic Keyboard on Windows. Free and open source.\nAn independent project, not affiliated with Apple Inc.',
                buttons=[('Done', close)] + ([('View Licenses', lambda: os.startfile(licences))] if os.path.exists(licences) else []))


def other_copies():
    """{process ID: its tray windows} of the app's other copies, whichever version."""
    found = {}

    def look_at(hwnd, _):
        name, pid = ctypes.create_unicode_buffer(128), W.DWORD()
        user32.GetClassNameW(hwnd, name, 128)
        if name.value.startswith('MagicKeyboard') and name.value.endswith('SystemTrayIcon'):
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value != os.getpid():
                found.setdefault(pid.value, []).append(hwnd)
        return True
    user32.EnumWindows(ENUMPROC(look_at), 0)
    return found


def close_others():
    """Ask the app's other copies to quit, and wait until they have."""
    for pid, windows in other_copies().items():
        process = kernel32.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE
        for hwnd in windows:
            user32.PostMessageW(hwnd, 0x40A, 0, 0)  # pystray's WM_STOP
        if process:
            kernel32.WaitForSingleObject(process, 8000)
            kernel32.CloseHandle(process)


def same_program(pid):
    """Whether that process runs from the same file as this one."""
    process, path, size = kernel32.OpenProcess(0x1000, False, pid), ctypes.create_unicode_buffer(1024), W.DWORD(1024)
    if process:
        kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size))
        kernel32.CloseHandle(process)
    return path.value.lower() == sys.executable.lower()


ENUMPROC = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
kernel32.OpenProcess.argtypes, kernel32.OpenProcess.restype = (W.DWORD, W.BOOL, W.DWORD), W.HANDLE
kernel32.WaitForSingleObject.argtypes = (W.HANDLE, W.DWORD)
kernel32.CloseHandle.argtypes = (W.HANDLE,)
kernel32.QueryFullProcessImageNameW.argtypes = (W.HANDLE, W.DWORD, W.LPWSTR, ctypes.POINTER(W.DWORD))


# --- main ------------------------------------------------------------------------------------
def selftest():
    assert ctypes.sizeof(INPUT) == 40
    assert INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(VK_L, 0, 0, 0, 0)).ki.wVk == VK_L
    assert parse([0x90, 0x03, 42]) == (42, True)  # seen on the cable while the level rose
    assert parse([0x90, 0x04, 76]) == (76, False)  # seen on the live run, not charging
    assert parse([0x90, 0x00, 7, 0, 0]) == (7, False)
    assert parse([0x11, 0x03, 42]) is None and parse([]) is None and parse([0x90, 0, 200]) is None

    w = set()
    assert [low_alert(lv, False, w) for lv in (30, 20, 19, 12, 10, 3)] == [False, True, False, False, True, False]
    assert not low_alert(3, True, w) and not w and low_alert(15, False, w)
    assert low_alert(8, False, set())  # starting below 10% warns once
    w = {20, 10}
    assert not low_alert(21, False, w) and w and not low_alert(20, False, w)  # wavering around 20%: once
    assert not low_alert(90, False, w) and low_alert(20, False, w)  # charged unseen, from a wall plug: re-armed
    assert not low_alert(19, False, w, 30) and low_alert(10, False, w, 30)  # raised to 30% after the 20% alert

    s, h = dict(command='alt', media=True, fn=True, globe='emoji', touch='lock'), {}

    def keys(*events):  # +vk = press, -vk = release
        return [decide(abs(e), e > 0, h, s) for e in events]

    assert keys(VK_LMENU, -VK_LMENU, VK_LWIN, -VK_LWIN) == [VK_LWIN, VK_LWIN, VK_LMENU, VK_LMENU]
    assert keys(VK_RWIN, -VK_RWIN) == [VK_RMENU] * 2
    assert keys(VK_F8, VK_F8, -VK_F8) == [VK_PLAY_PAUSE] * 3  # key repeat keeps the mapping
    assert keys(VK_LCONTROL, VK_F8, -VK_F8, -VK_LCONTROL) == [VK_LCONTROL, VK_F8, VK_F8, VK_LCONTROL]
    assert keys(VK_RMENU, VK_BACK, -VK_BACK, VK_LEFT, -VK_LEFT, VK_F11, -VK_F11, -VK_RMENU) == \
        [0, VK_DELETE, VK_DELETE, VK_HOME, VK_HOME, VK_F11, VK_F11, 0]
    assert keys(VK_BACK, -VK_BACK) == [VK_BACK] * 2 and not h
    assert keys(VK_RMENU, VK_BACK, -VK_RMENU, -VK_BACK) == [0, VK_DELETE, 0, VK_DELETE]  # fn let go first
    assert keys(VK_LMENU) == [VK_LWIN]
    s['command'] = 'win'  # setting changed while the key is down: its release still matches its press
    assert keys(-VK_LMENU, VK_LMENU, -VK_LMENU) == [VK_LWIN, VK_LMENU, VK_LMENU] and not h
    assert keys(VK_LWIN, VK_L, -VK_L, -VK_LWIN) == [VK_LWIN, VK_L, VK_L, VK_LWIN]  # real Win+L: Windows locks
    s['command'] = 'alt'
    assert keys(VK_LMENU, VK_L) == [VK_LWIN, LOCK] and VK_L not in h
    assert keys(-VK_L) == [VK_L] and keys(-VK_LMENU) == [VK_LWIN] and not h
    assert keys(-VK_LMENU) == [VK_LMENU]  # stray release passes through untouched
    task_view = ((VK_LWIN, True), (VK_TAB, True), (VK_TAB, False), (VK_LWIN, False))
    assert keys(VK_F3, VK_F3, -VK_F3) == [task_view, 0, 0] and not h  # Task View once; repeats, release swallowed
    assert keys(VK_LCONTROL, VK_F3, -VK_F3, -VK_LCONTROL) == [VK_LCONTROL, VK_F3, VK_F3, VK_LCONTROL]
    assert keys(VK_RMENU, VK_F5, -VK_F5, -VK_RMENU) == [0, VK_F5, VK_F5, 0]  # fn+F5 refreshes
    assert keys(VK_F1, VK_F1, -VK_F1, VK_F2, -VK_F2) == [DIM, DIM, DIM, BRIGHTEN, BRIGHTEN] and not h
    emoji = ((VK_LWIN, True), (VK_OEM_PERIOD, True), (VK_OEM_PERIOD, False), (VK_LWIN, False))
    assert keys(VK_GLOBE, -VK_GLOBE) == [0, emoji] and not h  # tapped
    assert keys(VK_GLOBE, VK_GLOBE, -VK_GLOBE) == [0, 0, 0] and not h  # held, then let go: nothing
    assert keys(VK_GLOBE, VK_BACK, -VK_BACK, VK_LEFT, -VK_GLOBE, -VK_LEFT) == [0, VK_DELETE, VK_DELETE, VK_HOME, 0, VK_HOME]
    assert keys(VK_GLOBE, VK_F5, -VK_F5, -VK_GLOBE) == [0, VK_F5, VK_F5, 0] and not h  # as Fn, even with F1-F12 special
    assert keys(VK_GLOBE, VK_C, -VK_C, -VK_GLOBE) == [0, VK_C, VK_C, 0]
    assert keys(VK_LSHIFT, VK_GLOBE, -VK_GLOBE, -VK_LSHIFT) == [VK_LSHIFT, 0, 0, VK_LSHIFT] and not h
    assert keys(VK_TOUCH, VK_TOUCH, -VK_TOUCH) == [LOCK, 0, 0] and not h  # once per press
    for s['globe'], (_, does, _) in ACTIONS.items():
        s['touch'] = s['globe']
        assert keys(VK_GLOBE, -VK_GLOBE, VK_TOUCH, -VK_TOUCH) == [0, does, does, 0] and not h, s['globe']
    s.update(media=False, fn=False)
    assert keys(VK_GLOBE, VK_F8, -VK_F8, VK_UP, -VK_UP, -VK_GLOBE) == [0, VK_PLAY_PAUSE, VK_PLAY_PAUSE, VK_PRIOR, VK_PRIOR, 0]
    s.update(media=True, fn=True)
    s['command'] = 'ctrl'  # Mac shortcuts: Command+C copies, Command+Tab holds Alt until Command is let go
    switch = ((VK_LCONTROL, False), (VK_LMENU, True), (VK_TAB, True))
    assert keys(VK_LWIN, VK_C, -VK_C, VK_TAB, -VK_TAB, VK_TAB, -VK_TAB, -VK_LWIN) == \
        [VK_LCONTROL, VK_C, VK_C, switch, VK_TAB, VK_TAB, VK_TAB, VK_LMENU] and not h
    assert keys(VK_LCONTROL, VK_L) == [VK_LWIN, LOCK] and keys(-VK_L, -VK_LCONTROL) == [VK_L, VK_LWIN] and not h
    assert keys(VK_LMENU, -VK_LMENU) == [VK_LMENU] * 2  # Option stays Alt
    # Command+Left / Right: Ctrl is let go for Home / End (repeats too) and comes back with the next key
    ctrl_up, ctrl_down, mask = (VK_LCONTROL, False), (VK_LCONTROL, True), ((MASK, True), (MASK, False))
    assert keys(VK_LWIN, VK_LEFT, VK_LEFT, -VK_LEFT, VK_C, -VK_C, -VK_LWIN) == \
        [VK_LCONTROL, (ctrl_up, (VK_HOME, True)), VK_HOME, VK_HOME, (ctrl_down, (VK_C, True)), VK_C, VK_LCONTROL]
    assert keys(VK_LWIN, VK_RIGHT, -VK_LWIN, -VK_RIGHT) == [VK_LCONTROL, (ctrl_up, (VK_END, True)), 0, VK_END]
    assert keys(VK_LWIN, VK_UP, -VK_UP, -VK_LWIN) == [VK_LCONTROL, VK_HOME, VK_HOME, VK_LCONTROL] and not h
    assert keys(VK_LWIN, VK_RMENU, VK_LEFT, -VK_LEFT, -VK_RMENU, -VK_LWIN) == \
        [VK_LCONTROL, 0, VK_HOME, VK_HOME, 0, VK_LCONTROL] and not h  # fn+arrow still wins
    # Option+Left / Delete: Option is Ctrl until let go, masked so the menu bar doesn't open
    assert keys(VK_LMENU, VK_LEFT, -VK_LEFT, VK_BACK, -VK_BACK, -VK_LMENU) == [VK_LMENU, mask + (
        (VK_LMENU, False), ctrl_down, (VK_LEFT, True)), VK_LEFT, VK_BACK, VK_BACK, VK_LCONTROL] and not h
    assert keys(VK_LCONTROL, VK_TAB, -VK_TAB, VK_TAB, -VK_TAB, -VK_LCONTROL) == [VK_LWIN, mask + (
        (VK_LWIN, False), (VK_RCONTROL, True), (VK_TAB, True)), VK_TAB, VK_TAB, VK_TAB, VK_RCONTROL] and not h
    real_shell = globals()['shell_focused']
    try:  # Command+Q is Alt+F4 once, never on the desktop, where Alt+F4 means Shut Down
        globals()['shell_focused'] = lambda: False
        quit_keys = (ctrl_up, (VK_LMENU, True), (VK_F4, True), (VK_F4, False), (VK_LMENU, False))
        assert keys(VK_LWIN, VK_Q, VK_Q, -VK_Q, VK_C, -VK_C, -VK_LWIN) == \
            [VK_LCONTROL, quit_keys, 0, 0, (ctrl_down, (VK_C, True)), VK_C, VK_LCONTROL] and not h
        assert keys(VK_LSHIFT, VK_LWIN, VK_Q)[2] == VK_Q and keys(-VK_Q, -VK_LWIN, -VK_LSHIFT) and not h
        globals()['shell_focused'] = lambda: True
        assert keys(VK_LWIN, VK_Q, -VK_Q, -VK_LWIN) == [VK_LCONTROL, VK_Q, VK_Q, VK_LCONTROL] and not h
    finally:
        globals()['shell_focused'] = real_shell
    assert keys(VK_LCONTROL, VK_LWIN, VK_Q) == [VK_LWIN, VK_LCONTROL, LOCK]  # Control+Command+Q locks
    assert keys(-VK_Q, -VK_LWIN, -VK_LCONTROL) == [VK_Q, VK_LCONTROL, VK_LWIN] and not h
    for mode in ('alt', 'win'):  # none of the Mac Shortcuts outside Mac Shortcuts
        s['command'] = mode
        cmd, opt = (LAYOUT[mode].get(k, k) for k in (VK_LWIN, VK_LMENU))
        for mod, key in ((VK_LWIN, VK_LEFT), (VK_LWIN, VK_UP), (VK_LWIN, VK_Q), (VK_LMENU, VK_LEFT),
                         (VK_LMENU, VK_BACK), (VK_LCONTROL, VK_TAB)):
            out = {VK_LWIN: cmd, VK_LMENU: opt}.get(mod, mod)
            assert keys(mod, key, -key, -mod) == [out, key, key, out] and not h, (mode, mod, key)
    sent, real = [], globals()['send']
    globals()['send'] = lambda vk, down: sent.append((vk, down)) or 1
    try:  # quitting mid-press lets go of what we sent, never of a marker or a swallowed key
        held.update({VK_LWIN: VK_LMENU, VK_F1: DIM, VK_F3: 0, VK_C: VK_C})
        release_all()
        assert sent == [*mask, (VK_LMENU, False)] and not held  # masked: no menu bar, no Start behind the lock
        held.update({VK_LWIN: 0, VK_LEFT: VK_HOME, VK_LMENU: VK_LCONTROL, VK_LCONTROL: VK_RCONTROL})  # mid-chord
        release_all()
        assert sent[3:] == [(VK_HOME, False), (VK_LCONTROL, False), (VK_RCONTROL, False)] and not held
        held.update({VK_LSHIFT: VK_LSHIFT, VK_LWIN: VK_LCONTROL})  # a UAC prompt: refused now, let go on the way back
        globals()['send'] = lambda vk, down: 0
        desktop_switched(0, 0, 0, 0, 0, 0, 0)
        assert held == {VK_LWIN: VK_LCONTROL}
        globals()['send'] = lambda vk, down: 1
        desktop_switched(0, 0, 0, 0, 0, 0, 0)
        assert not held
    finally:
        globals()['send'] = real
    s['command'] = 'alt'
    s['media'] = s['fn'] = False
    assert keys(VK_F8, -VK_F8, VK_RMENU, -VK_RMENU) == [VK_F8, VK_F8, VK_RWIN, VK_RWIN]

    assert describe((42, True), 'K') == ('Battery\t42% · Charging', 'K\n42% · Charging')
    assert describe((76, False), 'K') == ('Battery\t76%', 'K\n76%')
    assert describe((100, True), 'K') == ('Battery\t100% · Charged', 'K\n100% · Charged')
    done = set()
    assert charged((99, True), (100, True), done) and not charged((100, True), (100, True), done)
    assert not charged((100, True), (99, True), done) and not charged((99, True), (100, True), done)  # dip: once
    assert not charged((100, False), (98, False), done) and charged((98, True), (100, False), done)  # re-armed
    assert not charged(None, (100, True), set()) and not charged((80, False), (100, False), set())

    class Icon:  # what show() needs of a tray icon, recording notification titles
        title = icon = None
        notes = []
        notify = staticmethod(lambda text, title: Icon.notes.append(title))

    w = set()  # the alert level is the user's: 30 warns earlier, 10 only at 10, 0 never
    assert low_alert(30, False, w, 30) and not low_alert(25, False, w, 30) and low_alert(10, False, w, 30)
    assert [low_alert(lv, False, set(), 10) for lv in (20, 11, 10)] == [False, False, True]
    assert not low_alert(3, False, set(), 0)
    assert [span(s) for s in (60, 40 * 60, 5400, 36 * 3600, 3 * 86400, 20 * 86400, 100 * 86400)] == [
        'about 5 minutes', 'about 40 minutes', 'about 2 hours', 'about 36 hours', 'about 3 days',
        'about 3 weeks', 'about 3 months']
    day = 86400  # 1% every 7 hours: the estimate comes from the run of readings, never from one
    drain = [[0, 80, False], [7 * 3600, 79, False], [14 * 3600, 78, False]]
    assert estimate(drain[:1]) is None and estimate(drain) is None  # under 3 points: no guess
    assert estimate(drain + [[21 * 3600, 77, False]]) == 'About 3 weeks left'  # 77% at 1% per 7 hours
    assert estimate([[0, 99, False], [day, 70, False], [day + 60, 70, True], [day + 600, 70, True]]) is None
    assert estimate([[0, 40, True], [30 * 60, 70, True]]) == 'About 30 minutes to full'  # 30 points per half hour
    assert estimate([[0, 20, True], [600, 100, True]]) is None and estimate([]) is None
    assert estimate([[0, 90, False], [day, 87, False], [2 * day, 99, True], [3 * day, 100, True]]) is None  # at 100
    assert estimate([[0, 100, False], [1, 99, False], [2, 98, False], [3, 97, False]]) is None  # 3 seconds of data: no guess
    unseen = [[0, 40, False], [day, 20, False], [5 * day, 100, False]]  # charged while the PC was off
    assert estimate(unseen + [[6 * day, 98, False]]) is None  # too little since the charge
    assert estimate(unseen + [[6 * day, 95, False], [7 * day, 90, False]]) == 'About 3 weeks left'  # 5% a day since
    assert estimate([[0, 90, False], [day, 88, False], [2 * day, 89, False], [3 * day, 84, False]]) == 'About 6 weeks left'
    real_keys, test_key = (RUN, APPROVED), r'Software\MagicKeyboardSelftest'  # never the real startup entry
    try:
        globals()['RUN'], globals()['APPROVED'] = test_key + r'\Run', test_key + r'\Approved'
        assert not autostart()  # also on a new account, without the key
        autostart(True)
        assert autostart()
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, APPROVED) as k:
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_BINARY, b'\3' + bytes(11))  # turned off in Task Manager
        assert not autostart()
        autostart(True)  # turned on again in the menu: it really is on
        assert autostart()
        autostart(False)
        assert not autostart()
    finally:
        for key in (RUN, APPROVED, test_key):
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
        globals()['RUN'], globals()['APPROVED'] = real_keys
    # the report description a Touch ID keyboard (0x0321) gives Windows, from "keys" to "end of the keys' collection"
    usb_c = bytes.fromhex('05010906a101850105071500250119e029e7750195088102950575010508190129059102950175039103'
                          '9508750115002501' '0600ff09038103' '95067508150025650507190029658100' '9501750115002501'
                          '050c090081019501' '7501' '0601ff09038102' '050c0940950175018102' '950175058103c0')
    lightning = bytes.fromhex('05010906a1010601ff09038102050c09009501750181010a9e01c0')  # 0x029C's part of it
    for data, f23 in ((usb_c, '0972'), (lightning, '0a7200')):
        on = swap(data, True)
        assert len(on) == len(data) and bytes.fromhex(f23) in on
        assert SWAPS[0][1] in on and SWAPS[0][0] not in on and swap(on, True) == on and swap(on, False) == data
    assert swap(usb_c * 2, True) == usb_c * 2 and swap(b'AirPods', True) == b'AirPods' and swap(usb_c, False) == usb_c
    real_paired, real_blocked, real_pnputil, ran = PAIRED, BLOCKED, pnputil, []
    try:  # turning them on and off, on a made-up paired keyboard; nothing is restarted: no device has its address
        globals()['PAIRED'] = winreg.HKEY_CURRENT_USER, r'Software\MagicKeyboardSelftest\Devices'
        globals()['BLOCKED'] = winreg.HKEY_CURRENT_USER, r'Software\MagicKeyboardSelftest\Policy'
        globals()['pnputil'] = lambda *args: ran.append(args[0])  # never this PC's devices
        assert globe_keys() is None
        with winreg.CreateKey(BLOCKED[0], BLOCKED[1] + r'\DenyDeviceIDs') as k:
            winreg.SetValueEx(k, '1', 0, winreg.REG_SZ, 'SOMEONE\\ELSES')
        for address, vid, data in (('nokeyboard1', 0x4C, usb_c), ('nokeyboard2', 0x46, usb_c), ('nokeyboard3', 0x4C, b'x')):
            with winreg.CreateKey(PAIRED[0], rf'{PAIRED[1]}\{address}') as k:
                winreg.SetValueEx(k, 'VID', 0, winreg.REG_DWORD, vid)
                winreg.SetValueEx(k, 'PID', 0, winreg.REG_DWORD, 0x0322)
            with winreg.CreateKey(PAIRED[0], rf'{PAIRED[1]}\{address}\CachedServices') as k:
                winreg.SetValueEx(k, '00010000', 0, winreg.REG_BINARY, data)
        stored = lambda: [data for *_, data in descriptions('CachedServices')]
        blocked = lambda: list(blocked_devices().values())
        assert globe_keys() is False
        set_globe_keys(True), set_globe_keys(True)  # twice: listed once
        assert blocked() == ['SOMEONE\\ELSES', r'USB\VID_05AC&PID_0322']
        assert globe_keys() is True and stored() == [swap(usb_c, True), b'x']  # only Apple's, only the keyboard
        charge_only(blocked()[1:], False)
        assert globe_keys() is False  # the keys work, but not by cable: the menu offers to turn them on again
        set_globe_keys(True)
        for address in subkeys(*PAIRED):  # removed from Bluetooth with the keys on: the menu can still undo the policy
            winreg.DeleteKey(PAIRED[0], rf'{PAIRED[1]}\{address}\CachedServices')
        assert globe_keys() is None and charge_only_left()
        set_globe_keys(False)
        assert not charge_only_left() and blocked() == ['SOMEONE\\ELSES']
        with winreg.CreateKey(PAIRED[0], rf'{PAIRED[1]}\nokeyboard1\CachedServices') as k:
            winreg.SetValueEx(k, '00010000', 0, winreg.REG_BINARY, usb_c)
        set_globe_keys(True), set_globe_keys(False)
        assert globe_keys() is False and stored() == [usb_c]
        assert blocked() == ['SOMEONE\\ELSES'] and set(ran) == {'/scan-devices'}
    finally:
        for address in subkeys(*PAIRED):
            for cache in subkeys(PAIRED[0], rf'{PAIRED[1]}\{address}'):
                winreg.DeleteKey(PAIRED[0], rf'{PAIRED[1]}\{address}\{cache}')
            winreg.DeleteKey(PAIRED[0], rf'{PAIRED[1]}\{address}')
        for key in (BLOCKED[1] + r'\DenyDeviceIDs', BLOCKED[1], PAIRED[1], r'Software\MagicKeyboardSelftest'):
            winreg.DeleteKey(PAIRED[0], key)
        globals()['PAIRED'], globals()['BLOCKED'], globals()['pnputil'] = real_paired, real_blocked, real_pnputil
    real_save, real_hist, saved_hist = globals()['save_settings'], globals()['save_history'], list(history)
    globals()['save_settings'] = globals()['save_history'] = lambda: None  # never touch the real files
    names = ('globe_keys', 'open_window', 'change_keys', 'autostart', 'in_taskbar')
    real_all, opened_pages = {n: globals()[n] for n in names}, []
    globals().update(globe_keys=lambda: None, open_window=opened_pages.append)  # not this PC's keyboard, and no windows
    try:  # one notification per reading, low battery first
        for st in ((15, False), (99, True), (100, True)):
            show(Icon, st, 'K')
        assert Icon.notes == ['Low Battery', 'Fully Charged'] and not settings['hinted']
        globals()['shown'] = None  # a later launch, keyboard off
        show(Icon, None, None)
        show(Icon, (50, False), 'K')
        assert len(Icon.notes) == 2 and len(opened_pages) == 2  # each launch until it's been seen; no notification beside it
        settings['hinted'] = True
        globals()['globe_keys'] = lambda: False
        show(Icon, (49, False), 'K'), show(Icon, (48, False), 'K')
        assert len(opened_pages) == 3 and settings['keys_offered']  # the two keys are offered by themselves, once
        show(Icon, None, CABLE)
        assert cabled and not kbd and status == 'Connected by Cable'  # the key fixes run
        show(Icon, None, None)
        assert not cabled
    finally:
        assert history[-1][1:] == [48, False] and len(history) == 6  # one entry per changed reading, none for the dash
        globals()['save_settings'], globals()['save_history'] = real_save, real_hist
        history[:] = saved_hist
        globals().update(real_all)
    for n in (16, 20, 32):  # the tray's sizes at 100%, 125% and 200%
        for light in (False, True):
            for st in (None, (5, False), (42, False), (100, False), (42, True), (5, True)):
                img = render(st, light, n=n)
                assert img.size == (n, n) and img.getbbox(), (st, light, n)
            assert render((42, True), light, n=n).tobytes() != render((42, False), light, n=n).tobytes()  # the bolt
            assert render((100, True), light, n=n).tobytes() == render((100, False), light, n=n).tobytes()
    colours = lambda img: {c[:3] for _, c in img.getcolors(4096) if c[3]}  # every pixel drawn, edges included
    assert colours(render((15, False), False, n=20)) == {RED[False]}  # low on battery: all red, bolt-free
    assert colours(render((15, True), False, n=20)) == {(255, 255, 255)}  # charging: red goes, the bolt shows
    desert = (61, 61, 61)  # Desert's text colour: low battery and the dash stay solid theme colour, never red
    for st in ((5, False), None, (5, True)):
        assert colours(render(st, False, desert, 20)) == {desert}, st
    for mode, media, fn, on in itertools.product(MODES, (False, True), (False, True), (False, True)):
        rows = dict(guide({'command': mode, 'media': media, 'fn': fn, 'globe': 'browser', 'touch': 'lock'}, on))
        assert (rows.get('Globe') == 'Opens your browser') == on and ('F3, F4' in rows) == media, (mode, media, fn, on)
        assert ('Globe+Delete' in rows) == on and ('Right Option+Delete' in rows) == (fn and not on)
        assert MODES[mode][1][-1] in rows.items()  # how to lock

    lum = lambda c: sum(w * (v / 3294.6 if v <= 10 else ((v / 255 + .055) / 1.055) ** 2.4) for v, w in zip(c, (.2126, .7152, .0722)))
    ratio = lambda a, b: (max(lum(a), lum(b)) + .05) / (min(lum(a), lum(b)) + .05)
    for name, (window_, back, text, quiet, key, _, accent, on_accent, link) in LOOKS.items():
        assert min(ratio(text, window_), ratio(quiet, window_), ratio(quiet, back), ratio(link, window_), ratio(link, key),
                   ratio(on_accent, accent), ratio(text, key)) >= 4.5, name  # WCAG AA for small text

    def walk(setup, *steps):
        """Press these buttons, or press those keys, and return every page seen on the way."""
        seen, page = [], setup.page()
        for do in steps:
            seen.append(page['title'])
            if callable(do):
                do()
            else:
                dict(page['buttons'])[do]()
            for _ in range(100):  # change() works on a thread
                if setup.step != 'wait':
                    break
                time.sleep(.01)
            page = setup.page()
        return seen + [page and page['title']], page

    real_kbd, real_cabled, real_settings, real_save = kbd, cabled, dict(settings), globals()['save_settings']
    results, starts = ['done'], []
    fake = dict(globe_keys=lambda: False, change_keys=lambda on: results.pop(0), autostart=starts.append, kbd=(80, False),
                in_taskbar=lambda show=None: None, save_settings=lambda: None)
    try:
        globals().update(fake)
        key = KBDLLHOOKSTRUCT(VK_TOUCH)
        hear('keys')
        hook(0, WM_KEYDOWN, ctypes.addressof(key))
        assert heard == {VK_TOUCH} and decide(VK_TOUCH, True, held, settings) == 0  # still held as Setup moves on: no lock
        hook(0, 0x101, ctypes.addressof(key))
        assert not held
        hear(None)

        def both_keys(setup):
            heard.update((VK_GLOBE, VK_TOUCH))
            assert setup.page()['title'] == 'Both keys work'
            setup.since, setup.pressed = setup.since - 2, (2, setup.pressed[1] - 2)
        setup = Setup(everything=True)  # a new person: turn on, press both keys, copy like on a Mac
        seen, _ = walk(setup, 'Turn On', lambda: heard.add(VK_GLOBE), lambda: both_keys(setup), lambda: heard.add('ctrl'))
        assert seen == ['Turn on two more keys', 'Press the Globe key', 'Now press Touch ID', 'How do you copy?', 'You’re all set'], seen
        assert settings['command'] == 'ctrl' and starts == [True, True] and listening is None  # as the keys go on, and at the end
        results[:] = ['declined', 'failed']
        seen, _ = walk(Setup(everything=True), 'Turn On', 'Try Again', 'Not Now', 'Control+C, like a PC')
        assert seen[1:] == ['Windows needs your OK', 'That didn’t work', 'How do you copy?', 'You’re all set'], seen
        assert settings['command'] == 'alt'
        assert walk(Setup(), 'Not Now')[0] == ['Turn on two more keys', None]  # not a new person: the window just closes
        results[:] = ['done']
        assert walk(Setup(on=False), 'Turn Off')[0] == ['Turn off the two keys?', 'The two keys are off']
        globals().update(globe_keys=lambda: None, kbd=None)  # nothing paired: it waits, then goes on by itself
        setup, settings['hinted'] = Setup(everything=True), False
        assert setup.page()['title'] == home_page()['title'] == 'Connect your Magic Keyboard' and not settings['hinted']
        globals()['globe_keys'] = lambda: True
        assert home_page()['title'] == 'Wake your keyboard'  # paired but asleep: nothing to pair
        globals().update(globe_keys=lambda: None, kbd=(80, True))
        assert setup.page()['title'] == 'How do you copy?' and settings['hinted'] and home_page()['title'] == '80%, charging'
        class Clock:  # so that waiting takes no time
            now, sleep = 1000.0, staticmethod(lambda s: None)
            monotonic, time, strftime = staticmethod(lambda: Clock.now), time.time, time.strftime

        class Now:  # a thread that is done at once
            def __init__(self, target, daemon=None):
                self.start = target
        world, seen_pages, ends, path_state = {}, {}, set(), {}

        def explore(path):
            """Do what path says from the start, in a made-up PC; return the page it ends on, and what can happen next."""
            keys_on, link, everything, on, pinned = path[0]
            hear(None), heard.clear()  # as when a window opens
            world.update(keys=keys_on, pinned=pinned, result=None)

            def change(on):
                if world['result'] == 'crash':
                    raise OSError
                if world['result'] == 'done':
                    world['keys'] = on
                return world['result']
            globals().update(globe_keys=lambda: world['keys'], change_keys=change, kbd=(80, False) if link == 'bluetooth' else None,
                             cabled=link == 'cable', in_taskbar=lambda show=None: world.update(pinned=True) if show else world['pinned'])
            setup = Setup(everything, on)
            page = setup.page()
            for what in path[1:]:
                kind, value = what
                if kind == 'press':
                    dict(page['buttons'])[value]()
                elif kind in ('Turn On', 'Turn Off', 'Try Again'):
                    world['result'] = value
                    dict(page['buttons'])[kind]()
                elif kind == 'link':
                    globals().update(kbd=(80, False) if value == 'bluetooth' else None, cabled=value == 'cable')
                    if value == 'paired':
                        globals().update(kbd=(80, False))
                        world['keys'] = False
                elif kind == 'key':
                    heard.add(value)
                elif kind == 'wait':
                    Clock.now += value
                page = setup.page()
            if page is None or window.page() is None:
                return None, []
            nexts = [('wait', 16)]
            for label, _ in page.get('buttons', ()):
                nexts += [(label, end) for end in ('done', 'declined', 'failed', 'crash')] if label in (
                    'Turn On', 'Turn Off', 'Try Again') else [('press', label)] if label != 'Open Bluetooth Settings' else []
            nexts += [('link', to) for to in ('bluetooth', 'cable', 'none', 'paired') if to != 'paired' or world['keys'] is None]
            nexts += [('key', key) for key in {'keys': (VK_GLOBE, VK_TOUCH), 'copy': ('alt', 'ctrl')}.get(listening, ()) if key not in heard]
            state = (page['title'], setup.step, setup.cable, world['keys'], bool(kbd), cabled, world['pinned'], frozenset(heard), everything, on)
            assert (listening == 'keys') == (setup.step == 'try') and (listening == 'copy') == (setup.step == 'copy'), path
            assert len(page['title']) < 28 and len(page.get('buttons', ())) <= 2 and 'picture' in page, page
            return (state, page), nexts
        real_time, real_thread, real_window = time, threading.Thread, window
        try:
            globals().update(time=Clock, window=types.SimpleNamespace(page=lambda: 1))
            threading.Thread = Now
            starts_at = [(k, l, e, o, p) for k in (None, False, True) for l in ('none', 'cable', 'bluetooth') for e, o in (
                (True, True), (False, True), (False, False)) for p in (None, False) if o or k]
            queue_, leads = [(start,) for start in starts_at], {}
            while queue_:
                path = queue_.pop()
                window.page = lambda: 1
                found, nexts = explore(path)
                state = found and found[0]
                if len(path) > 1:
                    leads.setdefault(state, set()).add(path_state[path[:-1]])
                assert path[-1][0] != 'press' or state != path_state[path[:-1]], ('this button does nothing', path)
                if state is None:
                    ends.add(path[-1])
                    continue
                path_state[path] = state
                if state not in seen_pages:
                    seen_pages[state] = found[1]
                    queue_ += [path + (what,) for what in nexts]
        finally:
            globals().update(time=real_time, window=real_window)
            threading.Thread = real_thread
        titles = {page['title'] for page in seen_pages.values()}
        assert ends and len(titles) >= 14, titles
        reached, more = {None}, True  # backwards from closing: is there a way out of every state?
        while more:
            more = {state for end in list(reached) for state in leads.get(end, ())} - reached
            reached |= more
        assert set(seen_pages) <= reached, set(seen_pages) - reached
        globals().update(globe_keys=lambda: None, kbd=(80, True), cabled=False)
        for look_, scale in itertools.product(LOOKS.values(), (1, 1.5)):
            for kind in (('keyboard', dict(globe='ask', touch='done')), ('copy',), ('taskbar', (80, True)), ('taskbar', None), ('tile',)):
                assert len(picture(kind, 460, 200, look_, scale).getcolors(99999)) > 20, kind
    finally:
        globals().update(real_all, kbd=real_kbd, cabled=real_cabled, save_settings=real_save)
        settings.update(real_settings)
        hear(None)
    contrast()  # the system call itself must not raise
    assert 8 <= tray_px() <= 256, tray_px()  # asked of Windows, never assumed
    assert len(render((92, True), False, n=32).getchannel('A').getcolors()) > 8  # antialiased, not 1-bit
    dev = lambda pid, name='Magic Keyboard', vid=0x004C, page=0xFF00, use=0x14: dict(
        vendor_id=vid, product_id=pid, usage_page=page, usage=use, product_string=name)
    for pid in (0x0267, 0x026C, 0x029C, 0x0322, 0x0999):  # shipped models, and one Apple hasn't made yet
        assert all(find_keyboard([dev(pid, vid=v)]) for v in APPLE), hex(pid)  # over Bluetooth and over USB
    assert not any(find_keyboard([d]) for d in (dev(0x0265, 'Magic Trackpad 2'), dev(0x0267, page=0x0C), dev(0x0267, use=1),
                                                  dev(0x0267, vid=0x046D), dev(0x0267, name=None)))
    usb = dev(0x0321, 'Keyboard / Boot', 0x05AC, 1, 6)
    assert by_cable([usb]) and not find_keyboard([usb])
    assert not by_cable([dev(0x0321, page=1, use=6), dev(0x0274, 'Apple Internal Keyboard / Trackpad', 0x05AC, 1, 6),
                         dev(0x0265, 'Magic Trackpad', 0x05AC, 1, 6), dev(0x0321, None, 0x05AC, 1, 6)])
    for scale in (1, 1.25, 2):  # every submenu on one side: room for the widest, or not even for the narrowest
        for x in range(1000, 1921):
            room = (1920 - menu_right(x, 1920, scale)) / scale
            assert (room > 250 or room < 176) and 0 <= menu_right(x, 1920, scale) - x <= 200 * scale, (x, scale)
    opened, real = [], (pystray.Icon._on_notify, globals()['clicked_icon'])
    try:  # a click on the icon while its menu is open closes the menu; the click after that opens it again

        class Probe(Tray):
            __del__ = update_menu = lambda self: None  # never initialised as a real icon
            open_menu = lambda self: opened.append(0x205)

        pystray.Icon._on_notify = lambda self, w, l: opened.append(l)
        p, globals()['clicked_icon'] = Probe.__new__(Probe), lambda icon: True
        p._on_notify(0, 0x201), p._on_notify(0, 0x202), p._on_notify(0, 0x202)
        globals()['clicked_icon'] = lambda icon: False
        p._on_notify(0, 0x205)
        p.closed_by_click = time.monotonic() - 2  # a stale close never eats a later click
        p._on_notify(0, 0x202)
        assert opened == [0x201, 0x205, 0x205, 0x205], opened  # the second click's button-up alone was swallowed
        p._icon, p._icon_handle = render((42, True), False, n=20), None
        p._assert_icon_handle()  # Windows takes the 20 px PNG as is: a real icon handle, no ICO resize
        assert p._icon_handle, 'CreateIconFromResourceEx failed'
        user32.DestroyIcon(p._icon_handle)
    finally:
        pystray.Icon._on_notify, globals()['clicked_icon'] = real
    print(f'selftest ok: {len(seen_pages)} setup states')


def menu_right(x, edge, scale):
    """Where the menu's right side goes for a click at x. Windows opens each submenu on the right if it fits and on the
    left if not; ours are 176 to 250 wide at 100%, so between those they would open on different sides."""
    return x if edge - x >= 320 * scale else max(x, edge - round(140 * scale))


class Tray(pystray.Icon):
    def __init__(self, *args):
        super().__init__(*args)
        self._message_handlers.update({
            0x8001: lambda w, l: opened_again(),  # WM_APP + 1
            0x11: lambda w, l: 1,  # WM_QUERYENDSESSION: pystray answers 0, which holds up shutting down
            0x16: lambda w, l: quit_app(self) if w else 0})  # WM_ENDSESSION, also from an installer

    closed_by_click = 0.0  # when a click on the icon closed the menu; that click's button-up must not reopen it

    def _on_notify(self, wparam, lparam):  # a left click opens the menu too, like a menu bar extra
        # shortcut: overrides pystray's private win32 handler; recheck on a pystray upgrade
        if lparam not in (0x202, 0x205):  # WM_LBUTTONUP / WM_RBUTTONUP
            return super()._on_notify(wparam, lparam)
        if time.monotonic() - self.closed_by_click < 1:  # clicking the icon again closes the menu, as on a Mac
            self.closed_by_click = 0.0  # (bounded: a hidden icon's rect is the ^ button, whose button-up isn't ours)
            return 0
        self.update_menu()  # built as it opens: always current, and never destroyed while open by the battery thread
        self.open_menu()  # blocks while the menu is open
        if clicked_icon(self):
            self.closed_by_click = time.monotonic()
        return 0

    def open_menu(self):  # as pystray does it, but for where
        point, dpi = W.POINT(), W.UINT(96)
        user32.GetCursorPos(ctypes.byref(point))
        monitor, info = user32.MonitorFromPoint(point, 2), (ctypes.c_long * 10)(40)  # MONITORINFO; the nearest one
        user32.GetMonitorInfoW(monitor, info)
        try:
            shcore.GetDpiForMonitor(monitor, 0, ctypes.byref(dpi), ctypes.byref(W.UINT()))
        except AttributeError:  # before Windows 8.1
            pass
        menu, actions = self._menu_handle
        user32.SetForegroundWindow(self._hwnd)  # or a click elsewhere wouldn't close it
        chosen = user32.TrackPopupMenuEx(menu, 0x128, menu_right(point.x, info[3], dpi.value / 96), point.y,  # right, bottom,
                                         self._menu_hwnd, None)  # and return the choice
        if chosen > 0:
            actions[chosen - 1](self)

    def _assert_icon_handle(self):  # the icon at its own size: pystray's saves a 20 px one as a 16 px ICO
        # shortcut: overrides pystray's private loader, and sizes for the system DPI only (a second monitor at
        # another scale stretches it); recheck on a pystray upgrade, or if someone reports a blurry icon there
        if not self._icon_handle:
            png = io.BytesIO()
            self.icon.save(png, 'PNG')
            self._icon_handle = user32.CreateIconFromResourceEx(png.getvalue(), png.tell(), True, 0x30000,
                                                                *self.icon.size, 0)  # icon resource version 3


def main():
    if '--selftest' in sys.argv:
        return selftest()
    load_settings()
    if '--globe-keys' in sys.argv:  # on / off, asking for administrator first if need be
        on = sys.argv[-1] != 'off'
        return set_globe_keys(on) if shell32.IsUserAnAdmin() else change_keys(on)
    if '--quit' in sys.argv:  # the installer, before it replaces the files
        return close_others()
    if '--uninstall' in sys.argv:  # the uninstaller: leave the PC as it was
        close_others()
        while (globe_keys() or charge_only_left()) and change_keys(False) != 'done' and user32.MessageBoxW(
                None, 'Without permission, a USB cable will still only charge your keyboard.\n\nChoose Retry, then Yes.',
                'Windows Needs Your OK', 0x10035) == 4:  # Retry / Cancel; 4: Retry
            pass
        try:
            return autostart(False)
        except OSError:  # it didn't start with Windows
            return
    try:  # sharp menu, Key Guide and icon at 125% and up; unaware, Windows stretches them like a photo
        user32.SetProcessDpiAwarenessContext(W.HANDLE(-4))  # PER_MONITOR_AWARE_V2, before any window
    except AttributeError:  # before Windows 10 1703: stretched, as before
        pass
    # the names of the mutex, settings folder and Run value are from before 1.3.0: updating keeps the settings and startup
    kernel32.CreateMutexW(None, False, 'Local\\MagicKeyboardBattery')
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        for pid, windows in other_copies().items():
            if same_program(pid):  # opened again: show the battery, and where it is
                user32.AllowSetForegroundWindow(pid)
                return user32.PostMessageW(windows[0], 0x8001, 0, 0) and user32.PostMessageW(windows[-1], 0x8001, 0, 0)
        close_others()  # an older version, or a copy elsewhere: this one takes over
    load_history()
    try:
        if autostart():
            autostart(True)  # point an older entry (the script, or a moved exe) at this copy
    except OSError:
        pass
    # shortcut: "has a battery" stands in for "has a built-in screen", so a desktop's F1 / F2 stay F-keys;
    # ask WmiMonitorBrightness instead once an all-in-one or a DDC/CI monitor owner asks for brightness keys.
    if power().BatteryFlag & 128:  # 128 no system battery, 255 unknown
        del TOP_ROW[VK_F1], TOP_ROW[VK_F2]
    threading.Thread(target=brightness_loop, daemon=True).start()
    # Low-level hooks run on the installing thread's message loop; pystray's loop runs on this thread.
    if not user32.SetWindowsHookExW(13, hook, kernel32.GetModuleHandleW(None), 0):  # WH_KEYBOARD_LL
        raise ctypes.WinError(ctypes.get_last_error())
    user32.SetWinEventHook(0x20, 0x20, None, desktop_switched, 0, 0, 0)  # EVENT_SYSTEM_DESKTOPSWITCH, this thread's loop

    def key_menu(key):  # the Globe and Touch ID keys: the same choices, and the way back
        return pystray.Menu(*(
            pystray.MenuItem(label, toggle(key, value), radio=True,
                             checked=lambda item, value=value: settings[key] == value)
            for value, (label, *_) in ACTIONS.items()), pystray.Menu.SEPARATOR, turn_off())

    def turn_off(**when):
        return pystray.MenuItem('Turn O&ff Globe and Touch ID…', lambda icon, item: open_window(Setup(on=False).page), **when)

    menu = pystray.Menu(
        pystray.MenuItem(lambda item: status, None, default=True),  # a bold header: status, not a command
        pystray.MenuItem(lambda item: eta, None, visible=lambda item: bool(eta)),  # not disabled: that grey is 2.7:1
        pystray.Menu.SEPARATOR,
        pystray.MenuItem('Turn On &Globe and Touch ID…', lambda icon, item: open_window(Setup().page),
                         visible=lambda item: globe_keys() is False),
        turn_off(visible=lambda item: charge_only_left()),  # else the only way back would be pairing it again
        pystray.MenuItem('&Globe Key', key_menu('globe'), visible=lambda item: bool(globe_keys())),
        pystray.MenuItem('Touch &ID Key', key_menu('touch'), visible=lambda item: bool(globe_keys())),
        pystray.MenuItem('Command Key', pystray.Menu(*(  # related choices: a submenu (menus.md › Submenus)
            pystray.MenuItem(label, toggle('command', value), radio=True,
                             checked=lambda item, value=value: settings['command'] == value)
            for value, (label, _) in MODES.items()))),
        pystray.MenuItem('&Key Guide', key_guide),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem('Low Battery Alerts', pystray.Menu(*(
            pystray.MenuItem(label, toggle('alert', value), radio=True,
                             checked=lambda item, value=value: settings['alert'] == value)
            for value, label in ALERTS.items()))),
        pystray.MenuItem('More', pystray.Menu(  # set once, then left alone
            pystray.MenuItem('Media Keys on F1–F12', toggle('media'), checked=lambda item: settings['media']),
            pystray.MenuItem('Right Option as Fn', toggle('fn'), checked=lambda item: settings['fn']),
            pystray.MenuItem('Start with Windows', toggle_autostart, checked=lambda item: autostart()),
            pystray.MenuItem('Bluetooth Settings…', lambda icon, item: threading.Thread(  # off the hook's thread
                target=BLUETOOTH_SETTINGS[1], daemon=True).start()),
            pystray.MenuItem('Set Up Again…', lambda icon, item: open_window(Setup(everything=True).page)),
            pystray.MenuItem('About Sugma Board', lambda icon, item: open_window(about_page)))),
        pystray.MenuItem('Quit Sugma Board', quit_app),
    )
    icon = Tray('MagicKeyboard', render(None, light_taskbar(), contrast(), tray_px()),
                'Magic Keyboard', menu)

    def setup(icon):
        icon.visible = True
        threading.Thread(target=battery_loop, args=(icon,), daemon=True).start()

    icon.run(setup)


if __name__ == '__main__':
    main()

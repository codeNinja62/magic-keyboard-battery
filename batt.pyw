"""Magic Keyboard with Touch ID on Windows: battery and charging in the tray, plus the key fixes it needs.

  dist\\MagicKeyboardBattery.exe run it, no Python needed (tray icon; click it for the menu)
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
import sys
import textwrap
import threading
import time
import uuid
import winreg
from ctypes import wintypes as W

import hid
import pystray
from PIL import Image, ImageDraw, ImageFont

__version__ = '1.1.0'  # the exe's file properties take it from here (build.py)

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
            if h is None:
                d = find_keyboard()
                if not d:
                    show(icon, None, None)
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
    if state is None:
        return 'Keyboard Not Connected', 'Magic Keyboard not connected\nTurn it on or press a key to wake it.'
    level, charging = state
    text = f'{level}%' + (' · Charged' if charging and level == 100 else ' · Charging' if charging else '')
    return f'Battery\t{text}', f'{name}\n{text}' + (f'\n{eta}' if eta else '')  # the tab right-aligns the menu value


kbd = None  # (percent, charging) while connected; the key fixes only run then
shown = status = eta = None
warned, full = set(), set()  # low alerts sent, and the Fully Charged one


def show(icon, state, name):
    global kbd, shown, status, eta
    light, hc, px = light_taskbar(), contrast(), tray_px()
    if (state, name, light, hc, px) == shown:  # px too: the icon is redrawn when the display scale changes
        return
    first, shown = shown is None, (state, name, light, hc, px)
    was, kbd = kbd, state
    if was and not state:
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
    elif first and not settings['hinted']:  # Windows 11 hides new tray icons; never sent over a battery alert
        icon.notify("If it's under Show hidden icons (^), drag it onto the taskbar to keep it in view. "
                    'Click it for settings and the key guide.', 'Battery Level Is in the Taskbar')
        settings['hinted'] = True
        save_settings()


SETTINGS = os.path.join(os.environ.get('APPDATA', '.'), 'MagicKeyboard', 'settings.json')
settings = dict(command='alt', media=True, fn=True, hinted=False, alert=20)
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


def autostart(enable=None):
    """Whether it really starts with Windows (Task Manager or Settings can turn the entry off), or turn it on / off."""
    access = winreg.KEY_READ | winreg.KEY_SET_VALUE
    with (winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN, 0, access) as k,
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
        elif getattr(sys, 'frozen', False):  # the built exe; __file__ would be inside its temp unpack folder
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, f'"{sys.executable}"')
        else:
            exe = os.path.join(os.path.dirname(sys.executable), 'pythonw.exe')
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, f'"{exe}" "{os.path.abspath(__file__)}"')


def toggle_autostart(icon, item):
    autostart(not autostart())


def quit_app(icon):
    global kbd
    kbd = None
    release_all()
    icon.stop()


def guide(s):
    """The Key Guide for settings s: (main instruction, the keys as they're set now, what the other settings do)."""
    fkeys = ('F1 F2: screen brightness.\n' if VK_F1 in TOP_ROW else '') + FKEYS + (
        '\nRight Option+F-key types the plain F-key (F5 refresh).' if s['fn'] else '')
    sections = [(f'Command Key: {label}', text + '\n' + lock + ' locks the PC.', s['command'] == mode)
                for mode, (label, text, lock) in MODES.items()]
    sections += [('Use F1–F12 as Special Keys', fkeys, s['media']), ('Use Right Option as Fn', FN, s['fn'])]
    (title, text, _), = (sec for sec in sections[:3] if sec[2])  # the Command Key in use heads the dialog
    now = [text] + [head + '\n' + textwrap.indent(body, '      ') for head, body, on in sections[3:] if on]
    other = [head + '\n' + textwrap.indent(body, '      ') for head, body, on in sections if not on]
    return title, '\n\n'.join(now), '\n\n'.join(other)


class TASKDIALOGCONFIG(ctypes.Structure):
    _pack_ = 1  # commctrl.h packs it
    _fields_ = [('cbSize', W.UINT), ('hwndParent', W.HWND), ('hInstance', W.HINSTANCE), ('dwFlags', ctypes.c_int),
                ('dwCommonButtons', ctypes.c_int), ('pszWindowTitle', W.LPCWSTR), ('hMainIcon', W.HICON),
                ('pszMainInstruction', W.LPCWSTR), ('pszContent', W.LPCWSTR), ('cButtons', W.UINT),
                ('pButtons', ctypes.c_void_p), ('nDefaultButton', ctypes.c_int), ('cRadioButtons', W.UINT),
                ('pRadioButtons', ctypes.c_void_p), ('nDefaultRadioButton', ctypes.c_int),
                ('pszVerificationText', W.LPCWSTR), ('pszExpandedInformation', W.LPCWSTR),
                ('pszExpandedControlText', W.LPCWSTR), ('pszCollapsedControlText', W.LPCWSTR),
                ('hFooterIcon', W.HICON), ('pszFooter', W.LPCWSTR), ('pfCallback', ctypes.c_void_p),
                ('lpCallbackData', ctypes.c_ssize_t), ('cxWidth', W.UINT)]


def show_guide(title, now, other):
    """A task dialog: your keys up top, the other settings behind a disclosure; Close, Esc and screen readers work."""
    footer = "Windows can't see the fn and Touch ID keys."
    try:
        ctypes.windll.comctl32.TaskDialogIndirect(ctypes.byref(TASKDIALOGCONFIG(
            ctypes.sizeof(TASKDIALOGCONFIG), dwFlags=0x8, dwCommonButtons=0x20,  # Esc closes; a Close button
            pszWindowTitle='Key Guide', pszMainInstruction=title, pszContent=now, pszExpandedInformation=other,
            pszExpandedControlText='Other Settings', pszFooter=footer)), None, None, None)
    except AttributeError:  # no Common Controls 6 (a python.exe without its manifest): a plain message box
        user32.MessageBoxW(None, '\n\n'.join((title, now, other, footer)), 'Key Guide', 0x10000)


def key_guide(icon, item):
    old, pid = user32.FindWindowW('#32770', 'Key Guide'), W.DWORD()
    if old and user32.GetWindowThreadProcessId(old, ctypes.byref(pid)) and pid.value == os.getpid():
        user32.PostMessageW(old, 0x10, 0, 0)  # WM_CLOSE: one at a time, and never out of date with the menu
    # its own thread: menu callbacks run on the hook's thread, and Windows drops a hook that stops answering
    threading.Thread(target=show_guide, args=guide(settings), daemon=True).start()


# --- keys ------------------------------------------------------------------------------------
# shortcut: the real fn key and the Touch ID key are invisible to apps on Windows (keyboard report
# owned by the OS), so Right Option stands in for fn; write a signed filter driver only if fn combos top the requests.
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
# decide() results that aren't keys: lock the PC (Windows ignores Win+L when the Win key is injected), dim, brighten
LOCK, DIM, BRIGHTEN = -1, -2, -3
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
# The Key Guide's text (guide()); MODES also labels the Command Key menu. Each mode: (label, what it does, lock keys)
MODES = {'alt': ('Alt (Windows Layout)', 'Command is Alt, Option is the Windows key.', 'Option+L'),
         'ctrl': ('Ctrl (Mac Shortcuts)', 'Command+C, V, Z, W and the rest work as on a Mac.\n'
                  'Command+Tab switches apps. Command+Q quits.\n'
                  'Command+Left / Right: start / end of the line.\n'
                  'Command+Up / Down: top / bottom.\n'
                  'Option+Left / Right / Delete: a word at a time.\n'
                  'Control is the Windows key. Control+Tab: next tab.', 'Control+L'),
         'win': ('Windows (No Change)', 'Every key does what Windows says it does.', 'Command+L')}
FKEYS = 'F3 Task View, F4 Search, F5 Voice Typing,\nF6 Notifications, F7–F9 media, F10 mute, F11 F12 volume.'
FN = ('Right Option+Delete: forward delete.\nRight Option+arrows: Home, End, Page Up, Page Down.\n'
      'Turn it off if you type with AltGr.')


def tap(keys):
    """Events that press keys in order and let go in reverse: a Windows shortcut, typed once."""
    return tuple((k, True) for k in keys) + tuple((k, False) for k in reversed(keys))


def hand_off(held, key, to):
    """A held modifier sends `to` from now until let go; the mask keeps the Win or Alt it sent from acting alone."""
    was, held[key] = held[key], to
    return (MASK, True), (MASK, False), (was, False), (to, True)


def decide(vk, down, held, s):
    """What to send for a physical key event: vk passes it through, 0 swallows it, another key is sent in
    its place, a tuple of (key, down) events is sent instead, LOCK / DIM / BRIGHTEN act.
    held maps each key that is down to what it sends now (0: nothing), so a release lets go of just that."""
    if vk in held:
        return held[vk] if down else held.pop(vk)
    if not down:
        return vk  # pressed before we started, or already flushed by release_all
    # Command in Mac Shortcuts: sending Ctrl, or 0 while Ctrl is let go for Command+Left / Right
    cmd = next((k for k in (VK_LWIN, VK_RWIN) if held.get(k) in (VK_LCONTROL, VK_RCONTROL, 0)), None)
    if (vk == VK_L and any(out in (VK_LWIN, VK_RWIN) and out != k for k, out in held.items())
            or vk == VK_Q and cmd and held.get(VK_LCONTROL) == VK_LWIN):  # Control+Command+Q, as on a Mac
        return LOCK
    fn = held.get(VK_RMENU) == 0 and vk in FN_LAYER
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
    elif s['media'] and vk in TOP_ROW and not MODS & held.keys():  # fn counts as a modifier: fn+F8 = F8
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
user32.MessageBoxW.argtypes = (W.HWND, W.LPCWSTR, W.LPCWSTR, W.UINT)
user32.FindWindowW.argtypes = (W.LPCWSTR, W.LPCWSTR)
user32.FindWindowW.restype = W.HWND
user32.GetWindowThreadProcessId.argtypes = (W.HWND, ctypes.POINTER(W.DWORD))
user32.PostMessageW.argtypes = (W.HWND, W.UINT, W.WPARAM, W.LPARAM)
user32.CreateIconFromResourceEx.argtypes = (ctypes.c_char_p, W.DWORD, W.BOOL, W.DWORD, ctypes.c_int, ctypes.c_int, W.UINT)
user32.CreateIconFromResourceEx.restype = W.HICON
user32.MonitorFromPoint.argtypes = (W.POINT, W.DWORD)
user32.MonitorFromPoint.restype = W.HANDLE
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


@HOOKPROC
def hook(code, wparam, lparam):
    if code == 0 and kbd:
        k = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
        if not k.flags & LLKHF_INJECTED:  # our own SendInput, and other remappers', pass untouched
            down = wparam in (WM_KEYDOWN, WM_SYSKEYDOWN)
            with lock:
                out = decide(k.vkCode, down, held, settings)
            if out != k.vkCode:
                if out == LOCK:
                    release_all()
                    user32.LockWorkStation()
                elif out in (DIM, BRIGHTEN):
                    if down:  # holding the key keeps going, as on a Mac
                        steps.put(10 if out == BRIGHTEN else -10)
                elif isinstance(out, tuple):
                    for vk, d in out:
                        send(vk, d)
                elif out:
                    send(out, down)
                return 1
    return user32.CallNextHookEx(None, code, wparam, lparam)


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

    s, h = dict(command='alt', media=True, fn=True), {}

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
        winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN).Close()
        assert not autostart()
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
    real_save, real_hist, saved_hist = globals()['save_settings'], globals()['save_history'], list(history)
    globals()['save_settings'] = globals()['save_history'] = lambda: None  # never touch the real files
    try:  # one notification per reading: low battery before the first-run hint, which waits for a quiet reading
        for st in ((15, False), (99, True), (100, True)):
            show(Icon, st, 'K')
        assert Icon.notes == ['Low Battery', 'Fully Charged'] and not settings['hinted']
        globals()['shown'] = None  # a later launch, keyboard off: the hint still shows, once
        show(Icon, None, None)
        show(Icon, (50, False), 'K')
        assert Icon.notes[2:] == ['Battery Level Is in the Taskbar'] and settings['hinted']
    finally:
        assert history[-1][1:] == [50, False] and len(history) == 4  # one entry per changed reading, none for the dash
        globals()['save_settings'], globals()['save_history'] = real_save, real_hist
        history[:] = saved_hist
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
    for mode, media, fn in itertools.product(MODES, (False, True), (False, True)):
        title, now, other = guide({'command': mode, 'media': media, 'fn': fn})
        assert title == f'Command Key: {MODES[mode][0]}' and MODES[mode][1] in now, mode
        assert all(f'Command Key: {label}' in other for m, (label, _, _) in MODES.items() if m != mode)
        assert ('Special Keys' in now) == media and ('Special Keys' in other) != media
        assert ('Right Option as Fn' in now) == fn and ('plain F-key' in now + other) == fn
    assert ctypes.sizeof(TASKDIALOGCONFIG) == (160 if ctypes.sizeof(ctypes.c_void_p) == 8 else 96)
    contrast()  # the system call itself must not raise
    assert 8 <= tray_px() <= 256, tray_px()  # asked of Windows, never assumed
    assert len(render((92, True), False, n=32).getchannel('A').getcolors()) > 8  # antialiased, not 1-bit
    dev = lambda pid, name='Magic Keyboard', vid=0x004C, page=0xFF00, use=0x14: dict(
        vendor_id=vid, product_id=pid, usage_page=page, usage=use, product_string=name)
    for pid in (0x0267, 0x026C, 0x029C, 0x0322, 0x0999):  # shipped models, and one Apple hasn't made yet
        assert all(find_keyboard([dev(pid, vid=v)]) for v in APPLE), hex(pid)  # over Bluetooth and over USB
    assert not any(find_keyboard([d]) for d in (dev(0x0265, 'Magic Trackpad 2'), dev(0x0267, page=0x0C), dev(0x0267, use=1),
                                                  dev(0x0267, vid=0x046D), dev(0x0267, name=None)))
    opened, real = [], (pystray.Icon._on_notify, globals()['clicked_icon'])
    try:  # a click on the icon while its menu is open closes the menu; the click after that opens it again

        class Probe(Tray):
            __del__ = update_menu = lambda self: None  # never initialised as a real icon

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
    print('selftest ok')


class Tray(pystray.Icon):
    closed_by_click = 0.0  # when a click on the icon closed the menu; that click's button-up must not reopen it

    def _on_notify(self, wparam, lparam):  # a left click opens the menu too, like a menu bar extra
        # shortcut: overrides pystray's private win32 handler; recheck on a pystray upgrade
        if lparam not in (0x202, 0x205):  # WM_LBUTTONUP / WM_RBUTTONUP
            return super()._on_notify(wparam, lparam)
        if time.monotonic() - self.closed_by_click < 1:  # clicking the icon again closes the menu, as on a Mac
            self.closed_by_click = 0.0  # (bounded: a hidden icon's rect is the ^ button, whose button-up isn't ours)
            return 0
        self.update_menu()  # built as it opens: always current, and never destroyed while open by the battery thread
        super()._on_notify(wparam, 0x205)  # blocks while the menu is open
        if clicked_icon(self):
            self.closed_by_click = time.monotonic()
        return 0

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
    try:  # sharp menu, Key Guide and icon at 125% and up; unaware, Windows stretches them like a photo
        user32.SetProcessDpiAwarenessContext(W.HANDLE(-4))  # PER_MONITOR_AWARE_V2, before any window
    except AttributeError:  # before Windows 10 1703: stretched, as before
        pass
    kernel32.CreateMutexW(None, False, 'Local\\MagicKeyboardBattery')
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS: say so, or a second double-click seems to do nothing
        user32.MessageBoxW(None, "Its icon is in the taskbar. If you don't see it, look under Show hidden icons (^).",
                           'Magic Keyboard Battery Is Already Running', 0x10040)  # MB_ICONINFORMATION, foreground
        return
    load_settings()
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
    menu = pystray.Menu(
        pystray.MenuItem(lambda item: status, None, default=True),  # a bold header: status, not a command
        pystray.MenuItem(lambda item: eta, None, visible=lambda item: bool(eta)),  # not disabled: that grey is 2.7:1
        pystray.Menu.SEPARATOR,
        pystray.MenuItem('Command Key', pystray.Menu(*(  # three related choices: a submenu (menus.md › Submenus)
            pystray.MenuItem(label, toggle('command', value), radio=True,
                             checked=lambda item, value=value: settings['command'] == value)
            for value, (label, _, _) in MODES.items()))),
        pystray.MenuItem('Use F1–F12 as Special Keys', toggle('media'), checked=lambda item: settings['media']),
        pystray.MenuItem('Use Right &Option as Fn', toggle('fn'),  # &: its own access key, not U again
                         checked=lambda item: settings['fn']),
        pystray.MenuItem('&Key Guide', key_guide),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem('Low Battery Alerts', pystray.Menu(*(
            pystray.MenuItem(label, toggle('alert', value), radio=True,
                             checked=lambda item, value=value: settings['alert'] == value)
            for value, label in ALERTS.items()))),
        pystray.MenuItem('Blue&tooth Settings…', lambda icon, item: threading.Thread(  # off the hook's thread
            target=os.startfile, args=('ms-settings:bluetooth',), daemon=True).start()),
        pystray.MenuItem('Start with Windows', toggle_autostart, checked=lambda item: autostart()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem('Quit Magic Keyboard Battery', quit_app),
    )
    icon = Tray('MagicKeyboard', render(None, light_taskbar(), contrast(), tray_px()),
                'Magic Keyboard', menu)

    def setup(icon):
        icon.visible = True
        threading.Thread(target=battery_loop, args=(icon,), daemon=True).start()

    icon.run(setup)


if __name__ == '__main__':
    main()

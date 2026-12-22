# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

Becomes 1.4.0.

Open it, follow the pictures, done.

### Added
- An installer, `SugmaBoardSetup.exe`: open it and the app is running. It updates an older version by itself, adds the app to
  the Start menu, and uninstalling puts everything back as it was.
- A first run that shows instead of tells: connect the keyboard, turn on the two keys, press them to see them work, and press
  copy the way you're used to, which sets up Command to match.
- **Always Show It** keeps the battery next to the clock instead of behind the ^ arrow.
- Opening the app again shows the battery and where to find it.
- **More > Set Up Again…** goes through the first run again.

### Changed
- One window for everything, in light, dark and contrast themes, that works with the keyboard and screen readers.
- **Key Guide** shows only what your keys do now.
- A shorter menu. Settings people rarely change are under **More**, and Command Key's choices are in plain words.
- Turning the two keys on shows its progress, and says what to do if Windows' question was declined or it didn't work.
- Finishing the first run turns on **Start with Windows**. You can turn it off under **More**.

### Fixed
- On a new Windows account, the menu might not have opened.
- The menu's submenus all open on the same side.
- The app no longer holds up shutting down Windows.

## [1.3.0] - 2026-12-23

New name, same app: Magic Keyboard Battery is now **Sugma Board**. To update, quit the old app, open `SugmaBoard.exe`, and
delete the old file. Your settings, and Start with Windows, carry over.

### Added
- **About** in the menu, with the version and the licenses of the software inside the app.

### Changed
- The app, the exe and the GitHub repository are called Sugma Board. Links to the old repository redirect.

## [1.2.0] - 2026-12-23

The Globe and Touch ID keys work, the battery tells you how long it will last, and keys no longer get stuck.

### Added
- The **Globe** and **Touch ID** keys work, also while charging. The app offers to turn them on when it first opens,
  and does everything after one Windows permission prompt; a USB cable then only charges the keyboard. Globe tapped
  opens the emoji panel and held is a real Fn key; Touch ID locks the PC. Each can be changed to one of seven actions.
- How long the battery should last, or how long until it's full, in the menu and the tooltip.
- **Low Battery Alerts**: 30% and 10%, 20% and 10%, only 10%, or off.
- **Bluetooth Settings…** in the menu.
- Opening the app while it is already running says so, instead of seeming to do nothing.

### Fixed
- The key fixes work while the keyboard is connected by USB cable. Before, the app said it wasn't connected.
- After the lock screen, Ctrl+Alt+Delete or a UAC prompt, a modifier no longer stays stuck, and F1–F12 no longer lose
  their special keys until that modifier is pressed again.
- Locking the PC with Option+L or Control+L, or losing the keyboard while a key is held, no longer risks opening Start
  or an app's menu bar.
- The key fixes are back within about a second of the keyboard waking up, instead of up to five.
- Low-battery alerts come back after a charge the PC didn't see, such as from a wall plug.
- The menu is no longer rebuilt while it is open, when the level or the charger changes.
- **Start with Windows** shows it when Task Manager or Settings turned it off, and turning it on works again.
- Every menu item has its own access key.
- When the keyboard isn't connected, the tooltip says to check Bluetooth.

### Changed
- Running from source needs Python 3.11 or newer; 3.10 no longer gets security fixes.
- Pillow 13, and current versions of the GitHub Actions. Every pull request now builds the exe and tests it.

## [1.1.0] - 2026-12-03

### Changed
- The tray icon is drawn at the tray's own pixel size, read from Windows for the primary monitor, so it is sharp at
  any display scale. It is redrawn when the scale changes, without a restart.
- While charging, the icon keeps the percentage and adds a bolt beside it, with rounded corners. Before, the bolt
  replaced the number. Red now means low on battery and not charging.
- The app is DPI aware, so the menu and the Key Guide are crisp instead of stretched at 125% and up.
- Key Guide is a native task dialog: the current Command Key mode as its heading, the keys in use below it, the
  other settings under **Other Settings**, a Close button, and Esc closes it. Opening it again replaces the old one.
- Without Bahnschrift the digits fall back to Segoe UI Bold instead of failing.

### Added
- A selftest of keyboard recognition across several models, over Bluetooth and USB.
- GitHub Actions: the selftest on every push and pull request, and a release build with a SHA256 and a build
  attestation. Issue forms, contributing and security notes.

## [1.0.0] - 2026-12-03

First release: battery level and charging in the tray, low-battery and fully-charged notifications, the Command
Key modes, F1-F12 special keys, Right Option as Fn, and the Key Guide.

# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions follow [Semantic Versioning](https://semver.org/).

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

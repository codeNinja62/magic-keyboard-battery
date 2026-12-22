# Security

Only the [latest release](https://github.com/codeNinja62/magic-keyboard-battery/releases/latest) gets fixes.

The app makes no network connections. What it does touch: a low-level keyboard hook that swaps keys while the
keyboard is connected (it keeps no record of them), the keyboard's HID battery report, the per-user files
`settings.json` and `history.json` (battery readings with their times) in `%APPDATA%\MagicKeyboard`, and, for Start with
Windows, the per-user `Run` registry value and its on/off entry under `StartupApproved\Run`.

To report a vulnerability, use **Security > Report a vulnerability** on the repository page (private) rather than a
public issue. Expect a reply within a week. This is a one-person project with no bounty.

Releases are built by GitHub Actions from a tagged commit. Each exe's SHA256 is in its release notes and the build
has an attestation: `gh attestation verify MagicKeyboardBattery.exe --repo codeNinja62/magic-keyboard-battery`.

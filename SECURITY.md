# Security

Only the [latest release](https://github.com/codeNinja62/sugma-board/releases/latest) gets fixes.

## What the app touches

It makes no network connections. It runs as you, not as administrator, and uses:

- a low-level keyboard hook, which swaps keys while the keyboard is connected and keeps no record of them
- the keyboard's HID battery report
- `settings.json` and `history.json` (battery readings with their times) in `%APPDATA%\MagicKeyboard`
- for **Start with Windows**, the per-user `Run` registry value and its on/off entry under `StartupApproved\Run`
- for **Always Show It**, the app's `IsPromoted` value under `HKCU\Control Panel\NotifyIconSettings`, only if you choose it
- if you use the installer, `%LOCALAPPDATA%\Programs\Sugma Board`, a Start menu entry and an entry in Installed apps

It runs as administrator only to turn the Globe and Touch ID keys on or off, after you choose to and approve a UAC
prompt. A short-lived second copy then:

1. edits the Bluetooth keyboard's saved description, under
   `HKLM\SYSTEM\CurrentControlSet\Services\BTHPORT\Parameters\Devices`
2. adds that keyboard model to the USB devices Windows doesn't install, under
   `HKLM\SOFTWARE\Policies\Microsoft\Windows\DeviceInstall\Restrictions`
3. removes the keyboard's USB entry and restarts its Bluetooth one with `pnputil`, and exits

Turning the keys off undoes the first two. Uninstalling does that for you, and removes the app's files and settings.

## Report a vulnerability

Use **Security > Report a vulnerability** on the repository page (private) rather than a
public issue. Expect a reply within a week. This is a one-person project with no bounty.

## Check a release

Releases are built by GitHub Actions from a tagged commit. Each exe's SHA256 is in its release notes and the build
has an attestation: `gh attestation verify SugmaBoardSetup.exe --repo codeNinja62/sugma-board`.

# Telegram Ghost Notifier

Telegram Ghost Notifier is a lightweight macOS menu-bar app for privacy-preserving Telegram notifications.

It logs in to your personal Telegram account with Telegram's MTProto client API via Telethon, listens for incoming messages while the official Telegram macOS app is fully quit, and shows native macOS notifications that do not reveal message text.

## Features

- Native macOS menu-bar app.
- Telegram MTProto client login through Telethon, not the Bot API.
- Background Python listener managed by the menu-bar app.
- Native notifications posted by the Swift helper app.
- Notification title is `Telegram`.
- Notification subtitle is the sender, group, or channel name.
- Notification body uses private phrases like:
  - `sent you a message`
  - `sent you a photo`
  - `sent you a video`
  - `sent you a voice message`
  - `sent you a sticker`
  - `sent you a file`
  - `sent you a location`
  - `sent you a poll`
- Click notifications to open Telegram, with best-effort exact chat deep linking.
- Skips duplicate notifications while the official Telegram app is already running.
- Skips notifications for Telegram users, groups, and channels you have muted.
- Removes native-helper notifications from Notification Center after click.
- Menu status:
  - Connected / Disconnected
  - Telegram: Open / Closed
  - Notifications: Enabled / Disabled
  - Last Notification
  - Open at Login
  - Quit

## Privacy

The notifier does not include message text in notifications or logs. The Python listener avoids reading `event.raw_text`.

Your Telethon `.session` file is sensitive. Treat it like a password because it authorizes access to your Telegram account. Do not commit it, share it, or sync it to untrusted storage.

Never commit:

- `.env`
- `*.session`
- `.venv/`
- `logs/*.log`
- `macos/build/`

These are ignored by `.gitignore`.

## Requirements

- macOS
- Python 3
- Swift compiler / Xcode Command Line Tools
- Telegram API credentials from <https://my.telegram.org>

Optional:

- `terminal-notifier` for fallback mode:

```bash
brew install terminal-notifier
```

- ImageMagick for rebuilding the TGS-derived menu-bar icon:

```bash
brew install imagemagick
```

## Install

```bash
git clone https://github.com/launchsites/telegram-ghost-notifier.git
cd telegram-ghost-notifier
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env`:

```bash
TELEGRAM_API_ID=123456
TELEGRAM_API_HASH=your_api_hash_here
TELEGRAM_SESSION=telegram_ghost_session
TELEGRAM_APP_NAME=Telegram Ghost Notifier
TELEGRAM_NOTIFICATION_STYLE=fast
TELEGRAM_NOTIFICATION_ICON=assets/AppIcon.icns
TELEGRAM_NOTIFICATION_BACKEND=native
TELEGRAM_NATIVE_NOTIFIER_PORT=47654
```

You can get `TELEGRAM_API_ID` and `TELEGRAM_API_HASH` from <https://my.telegram.org> under API development tools.

## First Login

Do the first Telegram login from Terminal so Telethon can prompt for your phone number, login code, and 2FA password if needed:

```bash
source .venv/bin/activate
python notifier.py
```

After it says it is connected, stop it with `Ctrl-C`. This creates the local `.session` file.

## Build And Run The App

```bash
./scripts/build-macos-helper.sh
./scripts/run-macos-helper.sh
```

macOS should ask for notification permission for Telegram Ghost Notifier. Allow it.

After first login, the app starts the Python listener in the background automatically. You do not need to keep Terminal open.

## Test

1. Fully quit the official Telegram app with `Cmd-Q`.
2. Open Telegram Ghost Notifier from the menu bar.
3. Confirm the menu shows `Connected`, `Telegram: Closed`, and `Notifications: Enabled`.
4. Send a Telegram message to your account from another account or device.
5. A native notification should appear without message text.
6. Click it. Telegram should open, and supported chats should open directly.

Muted Telegram users, groups, and channels should not produce notifications.

## Open At Login

Use the `Open at Login` checkbox in the menu-bar app.

The app writes a user LaunchAgent that opens the built app bundle. If you move the project folder, rebuild and toggle Open at Login off and on again.

## Scripts

- `scripts/install.sh`: create venv, install Python requirements, create `.env` if missing.
- `scripts/run.sh`: run the Python listener directly.
- `scripts/build-macos-helper.sh`: build and ad-hoc sign the native macOS menu-bar app.
- `scripts/run-macos-helper.sh`: open the built menu-bar app.
- `scripts/tgs-to-svg.py`: convert the one-frame Telegram `.tgs` menu icon into SVG for the build.

## Fallback Mode

The default backend is native:

```bash
TELEGRAM_NOTIFICATION_BACKEND=native
```

Fallback options:

- `auto`: try the native helper first, then `terminal-notifier`.
- `terminal`: use `terminal-notifier` only.

`terminal-notifier` may show its own app identity/icon instead of Telegram Ghost Notifier.

## Known Limitations

- Exact-chat opening is best effort. Public usernames are most reliable; private chats and private groups depend on what the installed Telegram macOS app accepts for `tg://openmessage` links.
- This creates another Telegram session on your account.
- First login must be done from Terminal before relying on the menu-bar app.
- The app is ad-hoc signed locally by the build script, not notarized.

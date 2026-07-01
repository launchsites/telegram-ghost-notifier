#!/usr/bin/env python3
from __future__ import annotations

import asyncio
import json
import logging
import os
import shlex
import shutil
import socket
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from getpass import getpass
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlencode

from dotenv import load_dotenv
from telethon import TelegramClient, events, functions, types
from telethon.utils import get_peer_id
from telethon.errors import PhoneCodeInvalidError, SessionPasswordNeededError
from telethon.tl.custom.message import Message
from telethon.tl.types import (
    Channel,
    Chat,
    DocumentAttributeAnimated,
    DocumentAttributeAudio,
    DocumentAttributeFilename,
    DocumentAttributeSticker,
    DocumentAttributeVideo,
    MessageMediaContact,
    MessageMediaDocument,
    MessageMediaGeo,
    MessageMediaGeoLive,
    MessageMediaPhoto,
    MessageMediaPoll,
    User,
)

PROJECT_DIR = Path(__file__).resolve().parent
ENV_PATH = PROJECT_DIR / ".env"
LOG_DIR = PROJECT_DIR / "logs"
LOG_PATH = LOG_DIR / "notifier.log"
TELEGRAM_BUNDLE_IDS = ("ru.keepcoder.Telegram", "org.telegram.desktop")
TELEGRAM_PROCESS_NAMES = ("Telegram", "Telegram Desktop")
OPEN_TELEGRAM_COMMAND = "/usr/bin/open -a Telegram"
NOTIFICATION_TIMEOUT_SECONDS = 3
DEFAULT_NATIVE_NOTIFIER_PORT = 47654
ICON_EXTENSIONS = {".png", ".jpg", ".jpeg", ".icns"}
ICON_SEARCH_DIRS = (PROJECT_DIR, PROJECT_DIR / "assets", PROJECT_DIR / "macos")


class NotificationCommand(NamedTuple):
    label: str
    args: list[str]


class NotificationContext(NamedTuple):
    sender: str
    open_url: str | None


@dataclass(frozen=True)
class Config:
    api_id: int
    api_hash: str
    session_name: str
    app_name: str
    notification_style: str
    notification_icon: Path | None
    notification_backend: str
    native_notifier_port: int

    @property
    def session_path(self) -> Path:
        raw_path = Path(self.session_name).expanduser()
        if raw_path.is_absolute():
            return raw_path
        return PROJECT_DIR / raw_path


def setup_logging() -> None:
    LOG_DIR.mkdir(exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.FileHandler(LOG_PATH),
            logging.StreamHandler(sys.stdout),
        ],
    )


def load_config() -> Config:
    if not ENV_PATH.exists():
        raise RuntimeError("Missing .env. Copy .env.example to .env and fill in your Telegram API credentials.")

    load_dotenv(ENV_PATH)

    api_id_raw = os.getenv("TELEGRAM_API_ID", "").strip()
    api_hash = os.getenv("TELEGRAM_API_HASH", "").strip()
    session_name = os.getenv("TELEGRAM_SESSION", "telegram_ghost_session").strip()
    app_name = os.getenv("TELEGRAM_APP_NAME", "Telegram Ghost Notifier").strip()
    notification_style = os.getenv("TELEGRAM_NOTIFICATION_STYLE", "fast").strip().lower()
    notification_icon = resolve_notification_icon(os.getenv("TELEGRAM_NOTIFICATION_ICON", "").strip())
    notification_backend = os.getenv("TELEGRAM_NOTIFICATION_BACKEND", "auto").strip().lower()
    native_notifier_port_raw = os.getenv("TELEGRAM_NATIVE_NOTIFIER_PORT", str(DEFAULT_NATIVE_NOTIFIER_PORT)).strip()

    if not api_id_raw or not api_hash:
        raise RuntimeError("Missing TELEGRAM_API_ID or TELEGRAM_API_HASH in .env.")

    try:
        api_id = int(api_id_raw)
    except ValueError as exc:
        raise RuntimeError("TELEGRAM_API_ID must be a number.") from exc

    if not session_name:
        raise RuntimeError("TELEGRAM_SESSION must not be empty.")

    if notification_style not in {"fast", "telegram"}:
        raise RuntimeError("TELEGRAM_NOTIFICATION_STYLE must be either 'fast' or 'telegram'.")

    if notification_backend not in {"auto", "native", "terminal"}:
        raise RuntimeError("TELEGRAM_NOTIFICATION_BACKEND must be 'auto', 'native', or 'terminal'.")

    try:
        native_notifier_port = int(native_notifier_port_raw)
    except ValueError as exc:
        raise RuntimeError("TELEGRAM_NATIVE_NOTIFIER_PORT must be a number.") from exc

    return Config(
        api_id=api_id,
        api_hash=api_hash,
        session_name=session_name,
        app_name=app_name,
        notification_style=notification_style,
        notification_icon=notification_icon,
        notification_backend=notification_backend,
        native_notifier_port=native_notifier_port,
    )


def resolve_config_path(path_value: str) -> Path:
    path = Path(path_value).expanduser()
    if path.is_absolute():
        return path
    return PROJECT_DIR / path


def resolve_notification_icon(path_value: str) -> Path | None:
    if path_value:
        icon_path = resolve_config_path(path_value)
        if not icon_path.exists():
            raise RuntimeError(f"TELEGRAM_NOTIFICATION_ICON does not exist: {icon_path}")
        if icon_path.suffix.lower() not in ICON_EXTENSIONS:
            raise RuntimeError("TELEGRAM_NOTIFICATION_ICON must be a PNG, JPG, JPEG, or ICNS file.")
        return icon_path

    for search_dir in ICON_SEARCH_DIRS:
        if not search_dir.exists():
            continue
        for candidate in sorted(search_dir.iterdir()):
            if candidate.is_file() and candidate.suffix.lower() in ICON_EXTENSIONS:
                return candidate

    return None


def require_terminal_notifier() -> str:
    executable = shutil.which("terminal-notifier")
    if not executable:
        raise RuntimeError(
            "terminal-notifier is not installed. Install it with: brew install terminal-notifier"
        )
    return executable


def is_telegram_running() -> bool:
    for bundle_id in TELEGRAM_BUNDLE_IDS:
        script = f'tell application "System Events" to exists application process id "{bundle_id}"'
        if run_osascript_boolean(script):
            return True

    for process_name in TELEGRAM_PROCESS_NAMES:
        script = f'tell application "System Events" to exists process "{process_name}"'
        if run_osascript_boolean(script):
            return True

    return False


def run_osascript_boolean(script: str) -> bool:
    try:
        completed = subprocess.run(
            ["/usr/bin/osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False

    return completed.returncode == 0 and completed.stdout.strip().lower() == "true"


def is_mute_active(mute_until: object | None) -> bool:
    if not mute_until:
        return False

    if isinstance(mute_until, datetime):
        expiry = mute_until
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        return expiry > datetime.now(timezone.utc)

    if isinstance(mute_until, (int, float)):
        return datetime.fromtimestamp(mute_until, tz=timezone.utc) > datetime.now(timezone.utc)

    return False


async def is_event_peer_muted(event: events.NewMessage.Event) -> bool:
    entity = await event.get_chat()
    if entity is None:
        entity = await event.get_sender()
    if entity is None:
        return False

    try:
        input_peer = await event.client.get_input_entity(entity)
        settings = await event.client(
            functions.account.GetNotifySettingsRequest(
                peer=types.InputNotifyPeer(input_peer),
            )
        )
    except Exception as exc:
        logging.warning("Could not read Telegram mute settings. error_type=%s", type(exc).__name__)
        return False

    return is_mute_active(getattr(settings, "mute_until", None))


def safe_display_name(entity: object | None, fallback: str = "Someone") -> str:
    if isinstance(entity, User):
        parts = [entity.first_name, entity.last_name]
        name = " ".join(part for part in parts if part).strip()
        if name:
            return name
        if entity.username:
            return entity.username
        return fallback

    if isinstance(entity, (Chat, Channel)):
        title = getattr(entity, "title", None)
        if title:
            return str(title)
        return "Telegram"

    return fallback


def message_phrase(message: Message) -> str:
    # Privacy rule: this function never reads raw_text or message text.
    media = message.media

    if isinstance(media, MessageMediaPoll):
        return "sent you a poll"
    if isinstance(media, (MessageMediaGeo, MessageMediaGeoLive)):
        return "sent you a location"
    if isinstance(media, MessageMediaContact):
        return "sent you a contact"
    if isinstance(media, MessageMediaPhoto):
        return "sent you a photo"
    if isinstance(media, MessageMediaDocument):
        return document_phrase(message)

    if message.file:
        return "sent you a file"

    return "sent you a message"


def document_phrase(message: Message) -> str:
    document = getattr(message.media, "document", None)
    attributes = list(getattr(document, "attributes", []) or [])
    mime_type = (getattr(document, "mime_type", "") or "").lower()

    if any(isinstance(attr, DocumentAttributeSticker) for attr in attributes):
        return "sent you a sticker"

    if any(isinstance(attr, DocumentAttributeAnimated) for attr in attributes):
        return "sent you a GIF"

    for attr in attributes:
        if isinstance(attr, DocumentAttributeVideo):
            if getattr(attr, "round_message", False):
                return "sent you a video message"
            return "sent you a video"

        if isinstance(attr, DocumentAttributeAudio):
            if getattr(attr, "voice", False):
                return "sent you a voice message"
            return "sent you an audio file"

    if mime_type.startswith("video/"):
        return "sent you a video"
    if mime_type.startswith("audio/"):
        return "sent you an audio file"
    if mime_type == "image/gif":
        return "sent you a GIF"
    if any(isinstance(attr, DocumentAttributeFilename) for attr in attributes):
        return "sent you a file"

    return "sent you a file"


def telegram_open_url(entity: object | None, message: Message) -> str | None:
    if entity is None:
        return None

    username = getattr(entity, "username", None)
    if username:
        return f"tg://resolve?{urlencode({'domain': username})}"

    message_id = getattr(message, "id", None)
    if isinstance(entity, User):
        params = {"user_id": str(entity.id)}
        if message_id:
            params["message_id"] = str(message_id)
        return f"tg://openmessage?{urlencode(params)}"

    if isinstance(entity, (Chat, Channel)):
        params = {"chat_id": str(get_peer_id(entity))}
        if message_id:
            params["message_id"] = str(message_id)
        return f"tg://openmessage?{urlencode(params)}"

    return None


def open_telegram_command(open_url: str | None) -> str:
    url = open_url
    if not url:
        return OPEN_TELEGRAM_COMMAND

    # The URL contains only Telegram identifiers, never message text.
    return f"/usr/bin/open {shlex.quote(url)} || {OPEN_TELEGRAM_COMMAND}"


async def resolve_notification_context(event: events.NewMessage.Event) -> NotificationContext:
    chat = await event.get_chat()
    sender = await event.get_sender()

    if isinstance(chat, (Chat, Channel)):
        display_name = safe_display_name(chat, fallback="Telegram")
    else:
        display_name = safe_display_name(sender, fallback="Someone")

    click_entity = chat or sender
    return NotificationContext(
        sender=display_name,
        open_url=telegram_open_url(click_entity, event.message),
    )


def notification_commands(
    executable: str,
    sender: str,
    phrase: str,
    notification_style: str,
    open_url: str | None,
    icon_path: Path | None,
) -> list[NotificationCommand]:
    base_without_icon = [
        executable,
        "-title",
        "Telegram",
        "-subtitle",
        sender,
        "-message",
        phrase,
    ]

    base_variants = [(base_without_icon, "")]
    if icon_path:
        base_with_icon = [*base_without_icon, "-appIcon", str(icon_path)]
        base_variants = [(base_with_icon, "+icon"), (base_without_icon, "")]

    commands = [
        NotificationCommand(
            label=f"execute:open-chat{label_suffix}",
            args=[*base_args, "-execute", open_telegram_command(open_url)],
        )
        for base_args, label_suffix in base_variants
    ]

    if notification_style == "fast":
        return commands

    for base_args, label_suffix in base_variants:
        for bundle_id in TELEGRAM_BUNDLE_IDS:
            commands.append(
                NotificationCommand(
                    label=f"sender+activate:{bundle_id}{label_suffix}",
                    args=[*base_args, "-sender", bundle_id, "-activate", bundle_id],
                )
            )

        for bundle_id in TELEGRAM_BUNDLE_IDS:
            commands.append(
                NotificationCommand(
                    label=f"activate:{bundle_id}{label_suffix}",
                    args=[*base_args, "-activate", bundle_id],
                )
            )

    return commands


def send_terminal_notification(
    executable: str,
    sender: str,
    phrase: str,
    notification_style: str,
    open_url: str | None,
    icon_path: Path | None,
) -> bool:
    for command in notification_commands(executable, sender, phrase, notification_style, open_url, icon_path):
        try:
            completed = subprocess.run(
                command.args,
                capture_output=True,
                text=True,
                timeout=NOTIFICATION_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            logging.warning("Notification attempt timed out. attempt=%s", command.label)
            continue
        except (OSError, subprocess.SubprocessError) as exc:
            logging.warning("Notification attempt failed. attempt=%s error_type=%s", command.label, type(exc).__name__)
            continue

        if completed.returncode == 0:
            return True

        error = (completed.stderr or completed.stdout or "").strip()
        logging.warning(
            "Notification attempt returned %s. attempt=%s detail=%s",
            completed.returncode,
            command.label,
            error[:300],
        )

    logging.error("Could not send notification.")
    return False


def send_native_notification(sender: str, phrase: str, open_url: str | None, port: int) -> bool:
    payload = {
        "title": "Telegram",
        "subtitle": sender,
        "body": phrase,
        "open_url": open_url or "tg://",
    }

    try:
        encoded = (json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8")
        with socket.create_connection(("127.0.0.1", port), timeout=1) as sock:
            sock.sendall(encoded)
        return True
    except OSError as exc:
        logging.warning("Native notifier unavailable. error_type=%s", type(exc).__name__)
        return False


def send_notification(
    config: Config,
    terminal_notifier_executable: str | None,
    context: NotificationContext,
    phrase: str,
) -> bool:
    if config.notification_backend in {"auto", "native"}:
        if send_native_notification(context.sender, phrase, context.open_url, config.native_notifier_port):
            return True
        if config.notification_backend == "native":
            return False

    if terminal_notifier_executable:
        return send_terminal_notification(
            terminal_notifier_executable,
            context.sender,
            phrase,
            config.notification_style,
            context.open_url,
            config.notification_icon,
        )

    return False


async def ensure_authorized(client: TelegramClient) -> None:
    if await client.is_user_authorized():
        return

    phone = input("Telegram phone number: ").strip()
    if not phone:
        raise RuntimeError("Phone number is required for first-time login.")

    await client.send_code_request(phone)
    code = getpass("Telegram login code: ").strip()

    try:
        await client.sign_in(phone=phone, code=code)
    except PhoneCodeInvalidError as exc:
        raise RuntimeError("Telegram login failed: invalid code.") from exc
    except SessionPasswordNeededError:
        password = getpass("Telegram 2FA password: ")
        try:
            await client.sign_in(password=password)
        except Exception as exc:
            raise RuntimeError("Telegram login failed during 2FA sign-in.") from exc


async def run_listener(config: Config, terminal_notifier_executable: str | None) -> None:
    client = TelegramClient(
        str(config.session_path),
        config.api_id,
        config.api_hash,
        device_model=config.app_name,
        app_version="1.0",
        auto_reconnect=True,
    )

    @client.on(events.NewMessage(incoming=True))
    async def handle_new_message(event: events.NewMessage.Event) -> None:
        if event.out:
            return

        try:
            if is_telegram_running():
                logging.info("Telegram is running; skipped duplicate notification.")
                return

            if await is_event_peer_muted(event):
                logging.info("Telegram peer is muted; skipped notification.")
                return

            context = await resolve_notification_context(event)
            phrase = message_phrase(event.message)
            if send_notification(
                config,
                terminal_notifier_executable,
                context,
                phrase,
            ):
                logging.info("Notification sent for incoming message type.")
            else:
                logging.error("Notification was not sent for incoming message type.")
        except Exception as exc:
            # Deliberately avoid logging message text or entity payloads.
            logging.error("Failed to handle incoming Telegram event. error_type=%s", type(exc).__name__)

    try:
        await client.connect()
        await ensure_authorized(client)
        logging.info("Telegram Ghost Notifier connected. Waiting for incoming messages.")
        await client.run_until_disconnected()
    finally:
        await client.disconnect()


async def main_async() -> int:
    setup_logging()

    try:
        config = load_config()
        terminal_notifier_executable = None
        if config.notification_backend in {"auto", "terminal"}:
            terminal_notifier_executable = require_terminal_notifier()
        while True:
            try:
                await run_listener(config, terminal_notifier_executable)
            except KeyboardInterrupt:
                logging.info("Telegram Ghost Notifier stopped.")
                return 0
            except RuntimeError:
                raise
            except Exception as exc:
                logging.warning("Listener disconnected or failed without message content: %s", exc)
                await asyncio.sleep(5)
    except RuntimeError as exc:
        print(f"Setup error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Telegram Ghost Notifier stopped.")
        return 0


def main() -> int:
    try:
        return asyncio.run(main_async())
    except KeyboardInterrupt:
        print("Telegram Ghost Notifier stopped.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())

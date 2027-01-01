""" "Send it to me in this chat" (D-202): a file or a list, from a page inside Telegram into the
person's own chat with the bot.

A page inside Telegram cannot save a file or a picture on every phone; in the chat it can be saved,
forwarded and printed. It goes at once and while the person waits, so it is no notification: nothing
is written down and nothing is tried again. It only ever goes to whoever is signed in and asks.
"""

from __future__ import annotations

import json
import logging
import secrets
from datetime import timedelta
from typing import Any

from markx.accounts.models import User
from markx.core import ratelimit
from markx.core.config import get_config
from markx.core.errors import AppError, Conflict, ValidationFailed
from markx.notifications.push import TELEGRAM_API, dev_push_outbox_path
from markx.notifications.sms import Transport, UrllibTransport

logger = logging.getLogger("markx.inside.to_chat")

# PROVISIONAL (P-202-2): so many in an hour. A shop sends its sign, its cards and its lists.
SENDS_PER_HOUR = 30
MOST_BYTES = 5_000_000
# What the pages of MarkX make: pictures of a sign or a card, a list, a bill.
TYPES = {
    "image/png": ".png",
    "image/svg+xml": ".svg",
    "application/pdf": ".pdf",
    "text/csv": ".csv",
    "text/html": ".html",
    "text/plain": ".txt",
}
_transport: Transport | None = None  # the tests' stand-in


def _count(user: User) -> int:
    if user.telegram_id is None:
        raise Conflict("telegram_not_connected", "This account is not connected to Telegram.")
    ratelimit.hit(f"telegram:to-chat:{user.id}", SENDS_PER_HOUR, timedelta(hours=1))
    return user.telegram_id


def send_message(user: User, message: dict[str, Any]) -> None:
    """A message with its text, links and buttons, as the Bot API's `sendMessage` takes it."""
    body = json.dumps({**message, "chat_id": _count(user)}, ensure_ascii=False).encode()
    _call(user, "sendMessage", body, "application/json; charset=utf-8", message)


def send_file(
    user: User, *, name: str, media_type: str, data: bytes, caption: str | None, as_photo: bool
) -> None:
    """`as_photo`: shown as a picture, which can be forwarded into a channel as one; else as a file,
    which keeps every dot of it, for a sign that is printed."""
    if media_type not in TYPES or not data:
        raise ValidationFailed("file_not_for_the_chat", "This file cannot be sent to the chat.")
    if len(data) > MOST_BYTES:
        raise AppError("payload_too_large", "The file is too large.", status_code=413)
    chat_id = _count(user)
    stem = "".join(c for c in name.rsplit(".", 1)[0] if c.isalnum() or c in "-_ ")[:60].strip()
    method, field = ("sendPhoto", "photo") if as_photo else ("sendDocument", "document")
    mark = secrets.token_hex(16)
    parts: list[bytes] = []
    for key, value in (("chat_id", str(chat_id)), ("caption", (caption or "")[:1024])):
        if value:
            parts.append(
                f'--{mark}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
            )
    file_name = f"{stem or 'file'}{TYPES[media_type]}"
    parts.append(
        (
            f'--{mark}\r\nContent-Disposition: form-data; name="{field}"; filename="{file_name}"'
            f"\r\nContent-Type: {media_type}\r\n\r\n"
        ).encode()
    )
    body = b"".join([*parts, data, f"\r\n--{mark}--\r\n".encode()])
    _call(
        user, method, body, f"multipart/form-data; boundary={mark}",
        {"file": file_name, "bytes": len(data), "caption": caption},
    )  # fmt: skip


def _call(user: User, method: str, body: bytes, content_type: str, record: dict[str, Any]) -> None:
    config = get_config()
    if config.push_provider == "fake" and not config.is_real_environment:
        path = dev_push_outbox_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            line = {
                "telegram_id": user.telegram_id,
                "template": "to_chat",
                "to_chat": method,
                **record,
            }
            handle.write(json.dumps(line, ensure_ascii=False) + "\n")
        return
    if config.push_provider != "bot_api" or not config.telegram_bot_token:
        raise AppError(
            "telegram_messages_off", "Messages in Telegram are switched off.", status_code=503
        )
    headers = {"Content-Type": content_type, "Accept": "application/json"}
    url = f"{TELEGRAM_API}/bot{config.telegram_bot_token}/{method}"
    try:
        status, answer = (_transport or UrllibTransport())(
            url, headers, body, config.telegram_push_timeout_seconds * 2
        )
    except Exception:
        # Its words may hold the address, and with it the token.
        logger.info("not sent to the chat", extra={"outcome": "unreachable"})
        raise _unreachable() from None
    if 200 <= status < 300:
        return
    logger.info("not sent to the chat", extra={"outcome": f"http_{status}"})
    if status == 403 or (status == 400 and b"chat not found" in answer.lower()):
        raise Conflict("telegram_may_not_write", "Telegram does not let the bot write to you yet.")
    raise _unreachable()


def _unreachable() -> AppError:
    return AppError("telegram_unreachable", "Telegram could not be reached.", status_code=503)

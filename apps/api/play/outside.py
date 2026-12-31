"""What stands outside MarkX in the play: Telegram, and the mailboxes of the people.

Telegram is played at the place where MarkX would call it over HTTPS, so the words, buttons and
receivers are the ones that would go out. The mail server is the stand-in of the tests. Both can
be told to take nothing for a while.
"""

from __future__ import annotations

import html
import json
import re
import threading
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage
from typing import Any
from urllib.error import URLError

from tests.standins.smtp import SmtpStandIn

LINK = re.compile(r"https?://[^\s\"'<>]+")


@dataclass(frozen=True, slots=True)
class Heard:
    """One message as somebody got it."""

    by: str  # "telegram" or "email"
    to: str  # the number of a Telegram account, or an address
    kind: str  # which news it is, by MarkX's own name for it
    text: str
    links: tuple[str, ...]
    buttons: tuple[str, ...]  # what a press sends to the bot
    at: datetime
    beside: str = ""  # the labels of its buttons; of an email whom it is from, and its page


# Which news is being sent. MarkX renders the words and calls out; the name of the news does not
# go out with them, and the book needs it.
kind_now: ContextVar[str] = ContextVar("kind_now", default="")


class Telegram:
    """Takes the messages of the bot."""

    def __init__(self, now: Callable[[], datetime], bot: str = "") -> None:
        self.bot = bot
        self.heard: list[Heard] = []
        self.away = False
        # People who have blocked the bot.
        self.refuse: set[int] = set()
        self.refused = 0
        self._now = now
        self._lock = threading.Lock()

    def __call__(
        self, url: str, headers: dict[str, str], body: bytes, timeout: float
    ) -> tuple[int, bytes]:
        if self.away:
            # An outage has two faces: nobody takes the call, or the call is turned down.
            self.refused += 1
            why = TimeoutError if self.refused % 2 else ConnectionRefusedError
            raise URLError(why("Telegram is away"))
        message: dict[str, Any] = json.loads(body)
        chat = int(message["chat_id"])
        if chat in self.refuse:
            return 403, b'{"ok":false,"description":"Forbidden: bot was blocked by the user"}'
        words = str(message.get("text") or message.get("caption") or "")
        rows = (message.get("reply_markup") or {}).get("inline_keyboard") or []
        flat = [button for row in rows for button in row]
        with self._lock:
            self.heard.append(
                Heard(
                    by="telegram", to=str(chat), kind=kind_now.get(), text=words,
                    links=tuple([b["url"] for b in flat if "url" in b] + LINK.findall(words)),
                    buttons=tuple(b["callback_data"] for b in flat if "callback_data" in b),
                    at=self._now(), beside="\n".join(str(b.get("text")) for b in flat),
                )
            )  # fmt: skip
            number = len(self.heard)
        return 200, json.dumps({"ok": True, "result": {"message_id": number}}).encode()

    def asked(self, method: str, _: dict[str, Any] | None = None) -> Any:
        """What MarkX asks of its bot by itself (D-202): who it is, and to set the button beside its
        chat. It is not prepared for a page inside Telegram, as the founder's is not today."""
        from markx.ops.telegram_setup import SetupFailed

        if self.away:
            raise SetupFailed("telegram_unreachable")
        return {"username": self.bot, "has_main_web_app": False} if method == "getMe" else True


class Mail:
    """The mailboxes. `kinds` is filled where MarkX writes an email about an order: its subject and
    receiver, and which news it was."""

    def __init__(self, server: SmtpStandIn, now: Callable[[], datetime]) -> None:
        self.server = server
        self.heard: list[Heard] = []
        self.kinds: dict[tuple[str, str], list[str]] = {}
        self.away = False
        self._read = 0
        self._now = now

    def go_away(self) -> None:
        self.away = True
        self.server.answers["CONNECT"] = "421 4.3.2 not now"

    def come_back(self) -> None:
        self.away = False
        self.server.answers.pop("CONNECT", None)

    def writes(self, message: Any, kind: str) -> Any:
        self.kinds.setdefault((message.to.lower(), message.subject), []).append(kind)
        return message

    def fetch(self) -> list[Heard]:
        """What came since the last time, read as a person reads it."""
        new = self.server.taken[self._read :]
        self._read += len(new)
        out = []
        for taken in new:
            letter: EmailMessage = taken.message
            body = taken.part("plain")
            page = taken.part("html")
            known = self.kinds.get((taken.recipient.lower(), str(letter["Subject"])), [])
            out.append(
                Heard(
                    by="email", to=taken.recipient, kind=known.pop(0) if known else "",
                    text=f"{letter['Subject']}\n{body}",
                    links=tuple(html.unescape(link) for link in LINK.findall(page)),
                    buttons=(), at=self._now(), beside=f"{letter['From']}\n{page}",
                )
            )  # fmt: skip
        self.heard.extend(out)
        return out

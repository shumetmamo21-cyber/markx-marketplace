"""MarkX's bot and an order without an account (D-167).

"Start" with the link of the page after the order keeps that order in this Telegram account; no
phone number is asked for and no account is made or looked up. The answer has the order's link and
two more buttons: one that ends the news of this order, and one that shows every order kept here.
Whoever is connected to a MarkX account too sees none of its orders here, and none of these there.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from markx.kept import service as keeping
from markx.orders.models import KeptOrder, Order
from markx.telegram_bot import keyboards
from markx.telegram_bot.texts import say

SHOW = "kept"
_PRESSED = re.compile(r"k([sa]):([0-9a-f]{32})")
# A message has room for so many; the newest first.
SHOWN = 20


def _open(kept: KeptOrder, order: Order, language: str) -> dict[str, str]:
    return {
        "text": say("btn_kept_open", language, code=order.code),
        "url": keeping.link_of(kept, order, language),
    }


def show_button(language: str) -> dict[str, str]:
    return {"text": say("btn_kept_all", language), "callback_data": SHOW}


def buttons(kept: KeptOrder, order: Order) -> dict[str, Any] | None:
    language, on = kept.language, kept.stopped_at is None
    key, letter = ("btn_kept_stop", "s") if on else ("btn_kept_again", "a")
    return keyboards.markup(
        [
            [_open(kept, order, language)],
            [{"text": say(key, language), "callback_data": f"k{letter}:{kept.id.hex}"}],
            [show_button(language)],
        ]
    )


def _message(chat_id: int, text: str, markup: dict[str, Any] | None) -> dict[str, Any]:
    return {
        "method": "sendMessage", "chat_id": chat_id, "text": text,
        **({"reply_markup": markup} if markup is not None else {}),
    }  # fmt: skip


def language_of(sender: Any) -> str:
    """The language of the person's Telegram, for somebody MarkX knows nothing about."""
    code = str(sender.get("language_code") or "") if isinstance(sender, dict) else ""
    return "en" if code.startswith("en") else "am"


def is_mine(payload: str) -> bool:
    return payload == keeping.SHOW_KEPT or keeping.is_token(payload)


def start(
    db: Session, payload: str, telegram_id: int, language: str, *, replay: bool = False
) -> dict[str, Any]:
    """The answer to "Start" with one of this module's links. `replay`: Telegram delivers it once
    more, because it did not get the answer: the same answer, and nothing changes."""
    if payload == keeping.SHOW_KEPT:
        return listing(db, telegram_id, language)
    try:
        done = (
            keeping.kept_already(db, payload, telegram_id)
            if replay
            else keeping.keep_in_telegram(db, payload, telegram_id)
        )
    except keeping.KeptElsewhere:
        return _message(telegram_id, say("kept_elsewhere", language), None)
    if done is None:
        return _message(telegram_id, say("kept_too_old", language), None)
    kept, order = done
    closed = keeping.when_it_answers(db, order, kept.language, datetime.now(UTC))
    text = say("kept_here", kept.language, code=order.code) + (f"\n{closed}" if closed else "")
    return _message(telegram_id, text, buttons(kept, order))


def listing(db: Session, telegram_id: int, language: str) -> dict[str, Any]:
    here: Sequence[tuple[KeptOrder, Order]] = keeping.kept_here(db, telegram_id)[:SHOWN]
    if not here:
        return _message(telegram_id, say("kept_none", language), None)
    language = here[0][1].language
    return _message(
        telegram_id, say("kept_list", language),
        keyboards.markup([[_open(kept, order, language)] for kept, order in here]),
    )  # fmt: skip


def is_button(data: str) -> bool:
    return data == SHOW or _PRESSED.fullmatch(data) is not None


def pressed(
    db: Session, data: str, telegram_id: int, language: str, *, replay: bool
) -> dict[str, Any]:
    """The answer to a button of this module. A press that Telegram delivers again changes nothing:
    it is answered with how it stands."""
    if data == SHOW:
        return listing(db, telegram_id, language)
    found = _PRESSED.fullmatch(data)
    assert found is not None
    kept = keeping.in_this_telegram(db, uuid.UUID(found.group(2)), telegram_id)
    order = db.get(Order, kept.order_id) if kept is not None else None
    if kept is None or order is None:
        return listing(db, telegram_id, language)
    if not replay:
        keeping.hear_in_telegram(db, kept, on=found.group(1) == "a")
    on = kept.stopped_at is None
    return _message(
        telegram_id,
        say("kept_again" if on else "kept_stopped", kept.language, code=order.code),
        buttons(kept, order),
    )

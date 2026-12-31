"""The code that ties a Telegram step to the page it began on (F-25, decided
by the founder; D-130).

A link that opens MarkX's bot begins in somebody's browser and is opened in
Telegram, perhaps by somebody else. So nothing in Telegram is ever enough by
itself: the bot shows six digits, and only the browser in which the step
began can use them. Signing in (`telegram_sign_in`) and connecting Telegram
from the account page (`telegram_link`) both work this way.

* **The code** is derived from the server's secret, the step and the Telegram
  account that opened its link. It is never stored, so the bot can show it
  again when its answer was lost on the way, and a copy of the database does
  not reveal it.
* **It works once,** in the browser that began, until its link ends, and it
  allows `CODE_TRIES` wrong tries; then the person starts again.
* **Copying it takes one tap:** a button under the message copies it
  (`copy_text`, Telegram's Bot API 7.11), and the digits themselves are
  marked as code, which Telegram's apps copy when they are tapped.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from typing import Any

from markx.core.brand import named
from markx.core.errors import ValidationFailed
from markx.core.security import constant_time_equal, derive_numeric_code

CODE_DIGITS = 6
# PROVISIONAL (P-130-1): wrong tries one code allows; then the person starts
# again.
#   Named by the founder as provisional; THE FOUNDER MUST CONFIRM OR CHANGE IT
#   BEFORE MARKX GOES LIVE.
CODE_TRIES = 5
_SIX_DIGITS = re.compile(rf"[0-9]{{{CODE_DIGITS}}}")
_BETWEEN = re.compile(r"[\s\-]+")


def both(*, am: str, en: str) -> str:
    """What the bot says to somebody whose language it does not know: both, Amharic first.
    Written with this, a text is found by whoever reads all the Amharic (D-157)."""
    return f"{am}\n{en}"


def both_on_a_button(*, am: str, en: str) -> str:
    return f"{am} / {en}"


COPY_BUTTON = both_on_a_button(am="📋 ኮዱን ቅዳ", en="Copy the code")

# Said with every code (the founder's words, D-130).
NEVER_GIVE = named(
    {
        "am": (
            "ኮዱን የሚጽፉት እርስዎ ራስዎ በጀመሩበት የ[[brand:am]] ገጽ ላይ ብቻ ነው። ለማንም ፈጽሞ አይስጡት፤ [[brand:am]] ኮዱን ፈጽሞ አይጠይቅዎትም።"
        ),
        "en": "Type it only on the [[brand]] page where you started yourself. Never give it to anyone. "
        "[[brand]] never asks you for it.",
    }
)


def code_for(step: str, row_id: uuid.UUID, telegram_id: int) -> str:
    """The six digits of one step ("sign-in" or "connect") for the Telegram
    account that opened its link."""
    return derive_numeric_code("telegram-code", step, str(row_id), str(telegram_id))


def read_typed(raw: str) -> str:
    """What the person typed or pasted, as six digits 0 to 9: spaces and
    dashes between them are left out, and digits of another script are read
    as what they stand for. Anything else is no try at the code, and is not
    counted as one."""
    plain = "".join(
        str(unicodedata.decimal(c)) if unicodedata.category(c) == "Nd" else c for c in raw
    )
    digits = _BETWEEN.sub("", plain)
    if not _SIX_DIGITS.fullmatch(digits):
        raise ValidationFailed("telegram_code_six_digits", "The code has six digits.")
    return digits


def is_right(typed: str, step: str, row_id: uuid.UUID, telegram_id: int) -> bool:
    return constant_time_equal(typed, code_for(step, row_id, telegram_id))


def message(
    chat_id: int, code: str, text: str, buttons: list[list[dict[str, Any]]] | None = None
) -> dict[str, Any]:
    """The bot's message with a code on a line of its own, above `text`."""
    return {
        "method": "sendMessage",
        "chat_id": chat_id,
        "text": f"{code}\n\n{text}",
        "entities": [{"type": "code", "offset": 0, "length": len(code)}],
        "reply_markup": {
            "inline_keyboard": [
                [{"text": COPY_BUTTON, "copy_text": {"text": code}}],
                *(buttons or []),
            ]
        },
    }

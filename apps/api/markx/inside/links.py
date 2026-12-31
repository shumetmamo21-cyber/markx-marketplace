"""MarkX inside Telegram: whether the bot is prepared for it, and the links that open it (D-202).

A page inside Telegram (a "Mini App") opens in two ways, both of Telegram's own:

* **A button under a message of the bot** (`web_app`), in the private chat with a person.
* **A link** `https://t.me/<bot>?startapp=<where>`, which works in every chat and channel once the
  bot has a main Mini App. The founder makes it at @BotFather (`docs/runbooks/inside-telegram.md`).

**Whether it is there Telegram says itself:** `getMe` has `has_main_web_app`. The worker asks every
ten minutes (`look`) and the launch asks too, so nothing has to be entered in MarkX. Until then, and
while the setting `telegram.open_inside` is off, every link leads to the site as before.

`<where>` is `<language>_p_<product>` (and `_<version>`), `<language>_s_<shop>`, or
`<language>_x_<a path, in base64url>`; Telegram takes A-Z, a-z, 0-9, `_` and `-`, 512 signs at the
most. The website reads it (`apps/web/src/lib/inside.ts`). It names a page and nothing else: no such
link says who somebody is, or holds a key to anything.
"""

from __future__ import annotations

import base64
import logging
import re
import threading
import time
import uuid
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

from sqlalchemy.orm import Session

from markx.accounts import telegram_link
from markx.accounts.models import TelegramAppState
from markx.core import settings_store
from markx.core.brand import BRAND
from markx.core.config import get_config
from markx.core.db import session_scope

logger = logging.getLogger("markx.inside.links")

# How long this process goes by what it read last: a message more or less in the old way does no harm.
KEPT_SECONDS = 20.0
MOST = 512  # signs behind `startapp=`
_MAIN_LINK = re.compile(r"[A-Za-z0-9_-]{1,512}")

_kept: tuple[float, str | None] | None = None
_one = threading.Lock()


def forget() -> None:
    """What was read is read again at the next question."""
    global _kept
    _kept = None


def bot_of(db: Session) -> str | None:
    """The bot whose links open MarkX inside Telegram, or None while they may not."""
    if not (telegram_link.linking_available() and get_config().telegram_bot_token):
        return None
    if not settings_store.get_bool(db, "telegram.open_inside"):
        return None
    state = db.get(TelegramAppState, 1)
    name = telegram_link.bot_username()
    # Another bot than the one that was asked about is not known to be prepared.
    return name if state is not None and state.ready and state.username == name else None


def bot() -> str | None:
    """The same, for whoever makes a message and has no database at hand."""
    global _kept
    now = time.monotonic()
    kept = _kept
    if kept is not None and now - kept[0] < KEPT_SECONDS:
        return kept[1]
    with _one:
        with session_scope() as side:
            found = bot_of(side)
        _kept = (now, found)
    return found


def entry(language: str, path: str) -> str:
    """The address behind a button of the bot: the page that says to MarkX who opened it, and goes
    on to `path` (below the language). Never for a path that is a key by itself."""
    where = f"/{language}/{path}".rstrip("/")
    return f"{get_config().public_origin.rstrip('/')}/{language}/tg?to={quote(where, safe='')}"


def link(bot_name: str, where: str) -> str | None:
    return (
        f"https://t.me/{bot_name}?startapp={where}"
        if len(where) <= MOST and _MAIN_LINK.fullmatch(where)
        else None
    )


def product_link(
    bot_name: str, language: str, slug: str, variant: uuid.UUID | None = None
) -> str | None:
    """To a product, with the version that is meant; None where the address is too long for one."""
    return link(bot_name, f"{language}_p_{slug}" + (f"_{variant.hex}" if variant else ""))


def shop_link(bot_name: str, language: str, slug: str) -> str | None:
    return link(bot_name, f"{language}_s_{slug}")


def page_link(bot_name: str, language: str, path: str) -> str | None:
    """To any other page, by its path below the language."""
    packed = base64.urlsafe_b64encode(path.encode()).decode().rstrip("=")
    return link(bot_name, f"{language}_x_{packed}")


# -- what Telegram says -----------------------------------------------------------------------


def _button(url: str | None) -> dict[str, Any]:
    if url is None:
        return {"menu_button": {"type": "default"}}
    return {"menu_button": {"type": "web_app", "text": BRAND, "web_app": {"url": url}}}


def look(db: Session, now: datetime | None = None) -> int:
    """Asks Telegram whether the bot has its main Mini App, and sets the button beside its chat to
    what holds now. When Telegram cannot be asked, everything stays as it was. Returns 1 when
    something changed."""
    # Imported here: the launch's own program, which loads nothing of the database by itself.
    from markx.ops.telegram_setup import BotApi, SetupFailed, api_base

    config = get_config()
    if not (config.telegram_linking_ready and config.telegram_bot_token) or (
        config.push_provider != "bot_api"
    ):
        return 0
    assert config.telegram_bot_username is not None
    now = now or datetime.now(UTC)
    try:
        api = BotApi(
            config.telegram_bot_token, base=api_base(),
            timeout=config.telegram_push_timeout_seconds,
        )  # fmt: skip
        me = api.call("getMe")
    except SetupFailed as failed:
        logger.info("telegram app not looked at", extra={"outcome": failed.reason[:60]})
        return 0
    if not isinstance(me, dict) or not isinstance(me.get("username"), str):
        return 0
    ready = me.get("has_main_web_app") is True
    state = db.get(TelegramAppState, 1, with_for_update=True)
    before = state is not None and state.ready and state.username == config.telegram_bot_username
    if state is None:
        state = TelegramAppState(id=1, menu_address=None)
        db.add(state)
    state.ready_since = (state.ready_since if before else now) if ready else None
    state.ready = ready
    # As it stands in MarkX's settings: Telegram makes no difference between large and small letters.
    state.username = (
        config.telegram_bot_username
        if me["username"].lower() == config.telegram_bot_username.lower()
        else me["username"]
    )
    state.looked_at = now
    db.flush()
    changed = before != ready
    wanted = f"{config.public_origin.rstrip('/')}/tg" if bot_of(db) else None
    if wanted != state.menu_address and (wanted is None or wanted.startswith("https://")):
        try:
            api.call("setChatMenuButton", _button(wanted))
        except SetupFailed as failed:
            logger.info("telegram menu button not set", extra={"outcome": failed.reason[:60]})
        else:
            state.menu_address = wanted
            db.flush()
            changed = True
    forget()
    if changed:
        logger.info("telegram app", extra={"outcome": "open" if wanted else "closed"})
    return int(changed)

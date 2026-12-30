""" "We are away" in the bot (D-171): one press for the day on which the shop is back, and one to
come back before. The rules are `sellers/opening.py`'s; who may do it, `seller_membership`'s."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from markx.accounts.permissions import SellerCapability
from markx.audit.service import Actor
from markx.core import settings_store
from markx.core.errors import AppError, Conflict
from markx.core.ethiopian import day_in_words
from markx.sellers import opening
from markx.sellers.hours import ADDIS_ABABA
from markx.sellers.models import Seller, Store
from markx.telegram_bot import keyboards as kb
from markx.telegram_bot.texts import error_text, refusal, say

# The next days one by one, then these; any other day on the website.
NEXT_DAYS = 7
LATER = (14, 21, 30)
# So many orders that wait are named with a button each; the rest are in the inbox.
ORDERS_NAMED = 6

Answer = tuple[str, dict[str, Any] | None]


def which_shop(db: Session, stores: Sequence[Seller], language: str, now: datetime) -> Answer:
    """The start: the one shop, or which of several."""
    if not stores:
        return error_text("permission_denied", language), None
    if len(stores) == 1:
        return choose_day(db, stores[0], language, now)
    names = dict(
        db.execute(
            select(Store.seller_id, Store.name).where(
                Store.seller_id.in_([store.id for store in stores])
            )
        ).all()
    )
    return say("away_which", language), kb.markup(
        [[kb.away_shop(store.id, names[store.id])] for store in stores]
    )


def choose_day(db: Session, seller: Seller, language: str, now: datetime) -> Answer:
    name = str(db.scalar(select(Store.name).where(Store.seller_id == seller.id)))
    waiting = opening.waiting_orders(db, seller.id)
    if waiting and seller.away_since is None:
        return _orders_first(waiting, seller.id, language)
    today = now.astimezone(ADDIS_ABABA).date()
    at_most = settings_store.get_int(db, "sellers.away_at_most_days")
    ahead = [*range(1, NEXT_DAYS + 1), *(days for days in LATER if days > NEXT_DAYS)]
    days = [today + timedelta(days=days) for days in ahead if days <= at_most]
    buttons = [kb.away_day(seller.id, day, language) for day in days]
    rows = [buttons[at : at + 2] for at in range(0, len(buttons), 2)]
    if seller.away_since is None:
        text = say("away_until_when", language, shop=name)
    else:
        rows.insert(0, [kb.back_button(language, seller.id)])
        text = is_away(seller, name, language) + "\n" + say("away_other_day", language)
    rows.append([kb.hours_link(language, seller.id)])
    return text, kb.markup(rows)


def is_away(seller: Seller, name: str, language: str) -> str:
    if seller.back_on is None:
        return say("away_by_markx", language, shop=name)
    return say("away_now", language, shop=name, day=day_in_words(seller.back_on, language))


def _orders_first(
    waiting: Sequence[tuple[uuid.UUID, str]], seller_id: uuid.UUID, language: str
) -> Answer:
    rows = [
        [kb.open_order(language, part_id, say("btn_order", language, code=code))]
        for part_id, code in waiting[:ORDERS_NAMED]
    ]
    if len(waiting) > ORDERS_NAMED:
        rows.append([kb.inbox_button(language)])
    rows.append([kb.away_again(language, seller_id)])
    return say("away_orders_first", language, count=len(waiting)), kb.markup(rows)


def pressed(
    db: Session, user_id: uuid.UUID, seller_id: uuid.UUID, when: str | None, language: str,
    *, replay: bool,
) -> Answer:  # fmt: skip
    from markx.accounts.deps import seller_membership

    now = datetime.now(UTC)
    seller: Seller | None = None
    try:
        _, seller = seller_membership(db, user_id, seller_id, SellerCapability.EDIT_STORE)
        if when is None:
            return choose_day(db, seller, language, now)
        actor = Actor(type="user", user_id=user_id)
        name = str(db.scalar(select(Store.name).where(Store.seller_id == seller.id)))
        with db.begin_nested():
            if when == "now":
                seller = seller if replay else opening.come_back(db, actor, seller)
                return say("away_is_back", language, shop=name), kb.markup(
                    [[kb.checkin_button(language)]]
                )
            back_on = date.fromisoformat(f"{when[:4]}-{when[4:6]}-{when[6:]}")
            if not replay:
                seller = opening.go_away(db, actor, seller, back_on)
        return is_away(seller, name, language), kb.markup([[kb.back_button(language, seller.id)]])
    except Conflict as refused:
        if refused.code == "orders_wait_for_answer":
            return _orders_first(opening.waiting_orders(db, seller_id), seller_id, language)
        return refusal(refused.code, language), None
    except AppError as refused:
        if refused.code == "away_day_out_of_range" and seller is not None:
            # Pressed on a later day (D-195): the days as they are now, and not only a no.
            words, buttons = choose_day(db, seller, language, now)
            return refusal(refused.code, language) + "\n\n" + words, buttons
        return refusal(refused.code, language), None
    except ValueError:
        return say("failed", language), None


def open_on(
    db: Session, user_id: uuid.UUID, seller_id: uuid.UUID, day: str, language: str, *, replay: bool
) -> Answer:
    """ "We are open" under the message about a day of rest (D-184). Pressed twice, it stays."""
    from markx.accounts.deps import seller_membership

    try:
        _, seller = seller_membership(db, user_id, seller_id, SellerCapability.EDIT_STORE)
        when = date.fromisoformat(f"{day[:4]}-{day[4:6]}-{day[6:]}")
        if not replay:
            with db.begin_nested():
                opening.say_open_on_rest_day(
                    db, Actor(type="user", user_id=user_id), seller, when, is_open=True
                )
        name = str(db.scalar(select(Store.name).where(Store.seller_id == seller.id)))
        text = say("open_on_rest_day", language, shop=name, day=day_in_words(when, language))
        return text, kb.markup([[kb.hours_link(language, seller.id)]])
    except AppError as refused:
        return refusal(refused.code, language), None
    except ValueError:
        return say("failed", language), None

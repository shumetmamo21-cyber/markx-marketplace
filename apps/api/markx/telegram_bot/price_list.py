"""The price list for a shop's own channel, in the bot (S-10, D-188).

It is a message of its own, with nothing else in it and no button under it, so that the shop
forwards it to its channel as it is; what there is to choose stands under another message. The
list is `offers/price_list.py`'s, the same text as on the website, and the name of each product
opens its page. The names are not written into any markup: Telegram is told where each link begins
and ends, so nothing in a name can break the message.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from markx.accounts.permissions import SellerCapability
from markx.core.errors import AppError
from markx.inside import links
from markx.offers import price_list
from markx.sellers.models import Seller, Store
from markx.telegram_bot import keyboards as kb
from markx.telegram_bot.products import shorten
from markx.telegram_bot.texts import refusal, say

# A person in more shops than these chooses one first, and has its price list there (D-192,
# `service._offers`).
SHOPS_NAMED = 5
# So many categories have a button, and so many products are named that are left out; the rest are
# on the website, one press away.
GROUPS_NAMED = 12
LEFT_OUT_NAMED = 10
# In that message only, which has to fit as well. In the list a name stands as it is.
NAME_LIMIT = 80


def _names(db: Session, ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, str]:
    return dict(
        db.execute(select(Store.seller_id, Store.name).where(Store.seller_id.in_(ids))).all()
    )


def name_of(db: Session, seller_id: uuid.UUID) -> str:
    return _names(db, [seller_id])[seller_id]


def named(db: Session, stores: Sequence[Seller]) -> list[tuple[uuid.UUID, str]]:
    """The shops by their names, as somebody looks for one of many."""
    names = _names(db, [store.id for store in stores])
    return sorted(names.items(), key=lambda one: (one[1].casefold(), one[0]))


def buttons(db: Session, stores: Sequence[Seller], language: str) -> list[list[kb.Button]]:
    names = _names(db, [store.id for store in stores])
    return kb.price_list_rows(language, [(store.id, names[store.id]) for store in stores])


def message(
    db: Session, user_id: uuid.UUID, chat_id: int, seller_id: uuid.UUID, language: str,
    group: str | None, reader: str,
) -> dict[str, Any]:  # fmt: skip
    """The list itself in a new message, or in its place why there is none."""
    from markx.accounts.deps import seller_membership

    def words(text: str, buttons: dict[str, Any] | None = None) -> dict[str, Any]:
        answer: dict[str, Any] = {"method": "sendMessage", "chat_id": chat_id, "text": text}
        return {**answer, "reply_markup": buttons} if buttons is not None else answer

    try:
        # The website asks the same of whoever lists the offers.
        _, seller = seller_membership(db, user_id, seller_id, None)
    except AppError as refused:
        return words(refusal(refused.code, reader))
    slug = None
    if group is not None:
        there = price_list.for_telegram(
            db, seller, language, reader=reader, bot=links.bot_of(db)
        ).groups
        slug = next((one.slug for one in there if one.key == group), "")
    made = price_list.for_telegram(
        db, seller, language, category=slug, reader=reader, bot=links.bot_of(db)
    )
    if made.text is None:
        rows = _none_now(db, user_id, seller, reader)
        return words(
            made.why_words or "", kb.markup([*rows, [kb.price_list_link(reader, seller_id)]])
        )
    return {**words(made.text), **as_message(made)}


def as_message(made: price_list.PriceList) -> dict[str, Any]:
    """What Telegram is told about the text of a list beside its words."""
    return {
        "entities": [
            {"type": "text_link", "offset": one.offset, "length": one.length, "url": one.url}
            for one in made.links
        ],
        # Under the list Telegram shows the shop's page, not that of the first product.
        "link_preview_options": {"url": made.page},
    }


def choose(
    db: Session, user_id: uuid.UUID, seller_id: uuid.UUID, language: str
) -> tuple[str, dict[str, Any] | None]:
    """In which language, and of which category; and what is left out, with the reason."""
    from markx.accounts.deps import seller_membership

    try:
        _, seller = seller_membership(db, user_id, seller_id, None)
    except AppError as refused:
        return refusal(refused.code, language), None
    made = price_list.for_telegram(db, seller, language, bot=links.bot_of(db))
    if made.text is None:
        lines = [made.why_words or ""]
        rows = _none_now(db, user_id, seller, language)
    else:
        lines = [say("list_choose", language, shop=made.shop, count=made.shown + made.more)]
        if made.more:
            key = (
                "list_too_many"
                if len(made.groups) > 1 and made.never < made.more
                else "list_too_many_no_category"
            )
            lines.append(say(key, language, shown=made.shown, more=made.more))
        rows = [kb.price_list_languages(language, seller_id)]
        if len(made.groups) > 1:
            lines.append(say("list_choose_category", language))
            # The same categories by their names in the other language, for a list in that one.
            other = "am" if language == "en" else "en"
            named = {
                one.key: one
                for one in price_list.for_telegram(db, seller, other, bot=links.bot_of(db)).groups
            }
            rows += [
                [
                    kb.price_list_group(said, seller_id, one.key, name.name, one.count)
                    for said, name in ((language, one), (other, named.get(one.key, one)))
                ]
                for one in made.groups[:GROUPS_NAMED]
            ]
        lines += ["", say("list_opens", language)]
    if made.left_out:
        lines += ["", say("list_left_out", language)]
        for one in made.left_out[:LEFT_OUT_NAMED]:
            name = f"{one.name} ({one.details})" if one.details else one.name
            lines.append(f"• {shorten(name, NAME_LIMIT)}: {one.words}")
        if len(made.left_out) > LEFT_OUT_NAMED:
            lines.append(say("inbox_more", language, more=len(made.left_out) - LEFT_OUT_NAMED))
    rows.append([kb.price_list_link(language, seller_id)])
    return "\n".join(lines), kb.markup(rows)


def _none_now(
    db: Session, user_id: uuid.UUID, seller: Seller, language: str
) -> list[list[kb.Button]]:
    """Under the words that there is no list: "We are back", for whoever may press it (D-195)."""
    from markx.accounts.deps import seller_membership

    if seller.away_since is None:
        return []
    try:
        seller_membership(db, user_id, seller.id, SellerCapability.EDIT_STORE)
    except AppError:
        return []
    return [[kb.back_button(language, seller.id)]]

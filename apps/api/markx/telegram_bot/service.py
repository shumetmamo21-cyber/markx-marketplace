"""The seller bot (blueprint S-07, S-24, D.16; D-102).

Telegram calls the webhook (`/telegram/webhook`, authenticated by its secret,
D-093) with a person's command or button press. This module answers it.

**The website's rules, checked again at every press.** Nothing in a button or
a command is trusted. Each time:

1. The sender must be the Telegram account *connected* to an active MarkX
   account now (`users.telegram_id`); a disconnected, remembered one is not
   enough (D-101). Telegram proves the sender; the webhook secret proves
   Telegram.
2. The store must pass `deps.seller_membership`, the same function every
   `/seller/{seller_id}/...` route of the website uses: an active member of a
   store that is not closed, whose role holds the capability
   (`handle_orders` for orders, `manage_offers` for price, stock and the
   check-in, any member to list offers and to make the price list, D-188).
3. The change goes through the same service function as the website's button
   (`orders.seller_respond`, `mark_ready`, `seller_dispatch`,
   `offers.update_offer`, `set_stock`, `confirm_offers`), which locks the row
   and checks the order's state, deadline and the store's status itself.

**Never twice, never lost.** The update id is stored in the same transaction
as the change (`telegram_updates`), so a press Telegram delivers again (after
a restart, a timeout or a lost answer) changes nothing a second time. The
repeated delivery is answered with the *current* state of what was pressed
(`replay=True`), so the person still sees the outcome even if the first
answer never reached Telegram. Messages MarkX starts itself (alerts) go
through the outbox and the delivery records (D-092).

Answers are a single Bot API method returned in the webhook's own response
(`sendMessage`, or `editMessageText` for a button under a message), so MarkX
makes no call to Telegram here. Handover codes are never typed into the bot:
the seller enters them on the website (D-044).
"""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Text, cast, func, select
from sqlalchemy.orm import Session

from markx.accounts.deps import seller_membership
from markx.accounts.models import User, UserStatus
from markx.accounts.permissions import SellerCapability, seller_can
from markx.audit.service import Actor
from markx.catalog import units
from markx.catalog.models import Product, ProductVariant
from markx.core import ratelimit
from markx.core.errors import AppError, Conflict, RateLimited
from markx.core.money import typed_birr
from markx.core.security import keyed_hash
from markx.delivery.models import DeliveryMode, Shipment
from markx.kept import service as keeping
from markx.offers import selectors as offer_selectors
from markx.offers import service as offers
from markx.offers import sizes as product_sizes
from markx.offers.models import Inventory, Offer, OfferStatus
from markx.offers.service import MAX_PRICE_SANTIM, MAX_STOCK
from markx.orders import paying
from markx.orders import service as orders
from markx.orders.amounts import how_much
from markx.orders.models import Order, OrderItem, SellerOrder, SellerOrderStatus
from markx.orders.selectors import NUMBER_MATTERS
from markx.posts import arriving
from markx.sellers.models import Seller, SellerMember, SellerStatus, Store
from markx.telegram_bot import away, kept, price_list, products, questions, rider_link, sizes
from markx.telegram_bot import keyboards as kb
from markx.telegram_bot.texts import DECLINE_REASONS, error_text, lang_of, say

logger = logging.getLogger("markx.telegram_bot")

# PROVISIONAL (P-102-1, D-102): presses and commands one Telegram account may
# send in an hour. A busy shop answers a few dozen orders a day; past this the
# bot stays silent for the rest of the hour, as for link attempts (D-093).
#   The engineer's guess; THE FOUNDER MUST CONFIRM OR CHANGE IT BEFORE MARKX
#   GOES LIVE.
ACTIONS_PER_TELEGRAM_ACCOUNT_PER_HOUR = 120
# PROVISIONAL (P-209-4): presses on ➖ and ➕ under the sizes of a product. A delivery of new shoes is
# a hundred of them, and they take nothing from the presses that answer orders.
PIECES_PER_TELEGRAM_ACCOUNT_PER_HOUR = 900
# PROVISIONAL (P-102-3): orders shown in one inbox message; the rest are on
# the website.
INBOX_LIMIT = 10
# PROVISIONAL (P-102-4): listings shown by /offers.
# So many sizes with a price of their own stand in one line (D-212).
SIZES_NAMED = 12
OFFERS_LIMIT = 20

# The seller orders with a next step the bot can take or explain.
INBOX_STATUSES = (
    SellerOrderStatus.PLACED,
    SellerOrderStatus.CONFIRMED,
    SellerOrderStatus.PAID,
    SellerOrderStatus.READY,
    SellerOrderStatus.DELIVERY_FAILED,
)
_COMMAND = re.compile(r"/([a-z]{2,16})(?:@[A-Za-z0-9_]{5,32})?(?:[ \t]+(.{1,200}))?[ \t]*")
COMMANDS = frozenset({"help", "orders", "offers", "price", "stock", "checkin", "away"})
_REF = r"([0-9A-Fa-f]{6})"
_PRICE_ARGS = re.compile(_REF + r"[ \t]+(.*[0-9].*)")
_STOCK_ARGS = re.compile(_REF + r"[ \t]+([0-9]{1,9})")
# Of a product in sizes: "41=3, 42=0" (D-209).
_SIZES_ARGS = re.compile(_REF + r"[ \t]+(.*=.*)")
_MAX_TELEGRAM_ID = 2**52


@dataclass(frozen=True, slots=True)
class Press:
    """Who is asking, where to answer, and (for a button) which message."""

    user: User | None
    sender_id: int
    chat_id: int
    message_id: int | None = None

    @property
    def language(self) -> str:
        return self.user.language if self.user is not None else "am"


def _now() -> datetime:
    return datetime.now(UTC)


def _int(value: Any, upper: int = _MAX_TELEGRAM_ID) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and 0 < value <= upper:
        return value
    return None


def _reply(press: Press, text: str, markup: dict[str, Any] | None = None) -> dict[str, Any]:
    if press.message_id is not None:
        answer: dict[str, Any] = {
            "method": "editMessageText",
            "chat_id": press.chat_id,
            "message_id": press.message_id,
            "text": text,
        }
    else:
        answer = {"method": "sendMessage", "chat_id": press.chat_id, "text": text}
    if markup is not None:
        answer["reply_markup"] = markup
    return answer


def _person(db: Session, sender_id: int) -> User | None:
    """The active MarkX account this Telegram account is connected to now."""
    user = db.scalar(select(User).where(User.telegram_id == sender_id))
    if user is None or user.status != UserStatus.ACTIVE:
        return None
    return user


def _throttled(sender_id: int, *, one_piece: bool = False) -> bool:
    """`one_piece`: a press that counts one piece more or less (D-209)."""
    ref = keyed_hash("telegram-ref", str(sender_id)).hex()[:32]
    name, limit = (
        (f"telegram:bot:pieces:{ref}", PIECES_PER_TELEGRAM_ACCOUNT_PER_HOUR)
        if one_piece
        else (f"telegram:bot:tg:{ref}", ACTIONS_PER_TELEGRAM_ACCOUNT_PER_HOUR)
    )
    try:
        ratelimit.hit(name, limit, timedelta(hours=1))
    except RateLimited:
        return True
    return False


def _stores(db: Session, user: User, capability: SellerCapability | None) -> list[Seller]:
    """Stores where `seller_membership` would let this person use
    `capability`. Only to choose what to list: every change asks
    `seller_membership` itself again."""
    rows = db.execute(
        select(SellerMember.role, Seller)
        .join(Seller, Seller.id == SellerMember.seller_id)
        .where(
            SellerMember.user_id == user.id,
            SellerMember.is_active,
            Seller.status != SellerStatus.CLOSED,
        )
        .order_by(Seller.id)
    ).all()
    return [seller for role, seller in rows if capability is None or seller_can(role, capability)]


# -- one update ---------------------------------------------------------------------------


def handle(db: Session, update: dict[str, Any], *, replay: bool) -> dict[str, Any] | None:
    """The answer to a bot command or a button press, or None when the
    update is not one (the caller then answers nothing). `replay`: Telegram
    sent this update before and it was handled; answer, change nothing."""
    callback = update.get("callback_query")
    if isinstance(callback, dict):
        return _callback(db, callback, replay=replay)
    message = update.get("message")
    if isinstance(message, dict):
        return _message(db, message, replay=replay)
    return None


def _sender_and_chat(message: Any, sender: Any) -> tuple[int, int] | None:
    if not isinstance(message, dict) or not isinstance(sender, dict):
        return None
    chat = message.get("chat")
    if not isinstance(chat, dict) or chat.get("type") != "private":
        return None
    if sender.get("is_bot") is not False:
        return None
    sender_id, chat_id = _int(sender.get("id")), _int(chat.get("id"))
    if sender_id is None or chat_id is None or sender_id != chat_id:
        return None
    return sender_id, chat_id


def _reply_to_a_question(
    db: Session, message: dict[str, Any], *, replay: bool
) -> dict[str, Any] | None:
    """The answer of a shop to a question (D-172): it replies to the message that brought it."""
    text, about = message.get("text"), message.get("reply_to_message")
    who = _sender_and_chat(message, message.get("from"))
    if not isinstance(about, dict) or who is None or message.get("contact") is not None:
        return None
    message_id = _int(about.get("message_id"), 2**31 - 1)
    if message_id is None or (isinstance(text, str) and text.startswith("/")):
        return None
    sender_id, chat_id = who
    user = _person(db, sender_id)
    found = questions.replied_to(db, user, message_id) if user is not None else None
    if user is None or found is None or (not replay and _throttled(sender_id)):
        return None
    press = Press(user=user, sender_id=sender_id, chat_id=chat_id)
    if not isinstance(text, str) or not text.strip():
        return _reply(press, say("question_in_words", press.language))
    words, buttons = questions.answered(db, user, *found, text, press.language, replay=replay)
    return _reply(press, words, buttons)


def _message(db: Session, message: dict[str, Any], *, replay: bool) -> dict[str, Any] | None:
    answer = _reply_to_a_question(db, message, replay=replay)
    if answer is not None:
        return answer
    if arriving.is_post(message):
        return _posts(db, message, replay=replay)
    text = message.get("text")
    if not isinstance(text, str) or len(text) > 300:
        return None
    match = _COMMAND.fullmatch(text)
    if match is None:
        return None
    command, args = match.group(1), (match.group(2) or "").strip()
    who = _sender_and_chat(message, message.get("from"))
    if who is None:
        return None
    sender_id, chat_id = who
    if command == "start":
        # `/start` with no link (a link is the caller's): the commands, for a
        # connected person.
        if args:
            return None
        command = "help"
    user = _person(db, sender_id)
    if user is None:
        if command not in COMMANDS:
            return None  # an unknown command from a stranger: ignored (D-093)
        from markx.accounts.telegram_link import REPLIES

        # Not connected (or the account is blocked): how to connect, in both
        # languages, naming no account.
        language = kept.language_of(message.get("from"))
        button = kept.show_button(language)
        return {
            "method": "sendMessage", "chat_id": chat_id, "text": REPLIES["help"],
            "reply_markup": {"inline_keyboard": [kb.start_row(language), [button]]},
        }  # fmt: skip
    if not replay and _throttled(sender_id):
        return None
    press = Press(user=user, sender_id=sender_id, chat_id=chat_id)
    if command == "orders":
        return _inbox(db, press)
    if command == "offers":
        # "/offers 2": the next ones (D-195).
        part = int(args) if re.fullmatch(r"[1-9][0-9]?", args) else 1
        return _offers(db, press, part=part)
    if command == "price":
        return _price(db, press, args, replay=replay)
    if command == "stock":
        return _stock(db, press, args, replay=replay)
    if command == "checkin":
        return _checkin(db, press, replay=replay)
    if command == "away":
        return _away(db, press)
    # An order without an account that is kept in the same Telegram is one press away; the two
    # stay apart (D-167).
    apart = [[kept.show_button(press.language)]] if keeping.kept_here(db, sender_id) else []
    # A shop reads its commands, a buyer what a buyer needs (D-200).
    if _stores(db, user, None):
        return _reply(
            press, say("help", press.language), kb.markup([kb.start_row(press.language), *apart])
        )
    return _reply(
        press, say("help_buyer", press.language), kb.markup(kb.buyer_rows(press.language) + apart)
    )


def _posts(db: Session, message: dict[str, Any], *, replay: bool) -> dict[str, Any] | None:
    """A photo, or a post that is passed on (D-210): written down, and answered once for all of them
    by the worker. Only who cannot bring posts gets an answer here, and not with each one."""
    who = _sender_and_chat(message, message.get("from"))
    if who is None or replay:
        return None
    sender_id, chat_id = who
    user = _person(db, sender_id)
    press = Press(user=user, sender_id=sender_id, chat_id=chat_id)
    if user is None:
        from markx.accounts.telegram_link import REPLIES

        if not arriving.say_once(sender_id, "stranger"):
            return None
        language = kept.language_of(message.get("from"))
        return _reply(
            press,
            say("posts_no_shop", language) + "\n\n" + REPLIES["help"],
            kb.markup([[kb.open_shop_link(language)]]),
        )
    shops, any_shop = arriving.may_bring(db, user)
    if not shops:
        if not arriving.say_once(sender_id, "no_shop"):
            return None
        if any_shop:
            return _reply(press, say("posts_not_allowed", press.language))
        return _reply(
            press, say("posts_no_shop", press.language),
            kb.markup([[kb.open_shop_link(press.language)]]),
        )  # fmt: skip
    if arriving.too_many(sender_id):
        if arriving.say_once(sender_id, "too_many"):
            return _reply(press, say("posts_too_many", press.language))
        return None
    arriving.write_down(db, message, sender_id)
    if len(shops) == 1:
        return None
    now = _now()
    seller_id, asked = arriving.chosen(db, user.id, now)
    if asked or seller_id is not None:
        return None
    arriving.choose(db, user.id, None)
    names = arriving.names_of(db, [shop.id for shop in shops])
    return _reply(
        press, say("posts_which_shop", press.language),
        kb.markup([[{"text": name, "callback_data": f"b:{shop_id.hex}"}] for shop_id, name in names]),
    )  # fmt: skip


def _posts_for(db: Session, press: Press, seller_id: uuid.UUID) -> dict[str, Any] | None:
    assert press.user is not None
    try:
        seller_membership(db, press.user.id, seller_id, SellerCapability.MANAGE_OFFERS)
    except AppError as exc:
        return _reply(press, error_text(exc.code, press.language))
    arriving.choose(db, press.user.id, seller_id)
    ((_, name),) = arriving.names_of(db, [seller_id])
    return _reply(press, say("posts_for", press.language, shop=name))


def _callback(db: Session, callback: dict[str, Any], *, replay: bool) -> dict[str, Any] | None:
    message = callback.get("message")
    who = _sender_and_chat(message, callback.get("from"))
    data = callback.get("data")
    if who is None or not isinstance(data, str) or len(data.encode()) > kb.MAX_CALLBACK_BYTES:
        return None
    assert isinstance(message, dict)
    message_id = _int(message.get("message_id"), 2**31 - 1)
    sender_id, chat_id = who
    if kept.is_button(data):
        # An order without an account, kept in this Telegram (D-167): whoever it is.
        if not replay and _throttled(sender_id):
            return None
        return kept.pressed(
            db, data, sender_id, kept.language_of(callback.get("from")), replay=replay
        )
    match = kb.CALLBACK.fullmatch(data)
    if match is None:
        return None
    user = _person(db, sender_id)
    if user is None:
        from markx.accounts.telegram_link import REPLIES

        return {"method": "sendMessage", "chat_id": chat_id, "text": REPLIES["help"]}
    if not replay and _throttled(sender_id, one_piece=match.group("by") is not None):
        return None
    press = Press(user=user, sender_id=sender_id, chat_id=chat_id, message_id=message_id)
    if match.group("posts_for") is not None:
        return _posts_for(db, press, uuid.UUID(match.group("posts_for")))
    if match.group("word") == "inbox":
        return _inbox(db, press)
    if match.group("word") == "checkin":
        return _checkin(db, press, replay=replay)
    if match.group("word") == "away":
        return _away(db, press)
    if match.group("shops_page") is not None:
        return _offers(db, press, page=int(match.group("shops_page")))
    if match.group("offers_of") is not None:
        return _offers(db, press, of=uuid.UUID(match.group("offers_of")))
    if match.group("size") is not None:
        return _one_size(
            db, press, uuid.UUID(match.group("size")), match.group("by"), replay=replay
        )
    if match.group("none_left") is not None:
        return _none_left(db, press, uuid.UUID(match.group("none_left")), replay=replay)
    if match.group("priced") is not None:
        return _low_price(
            db, press, uuid.UUID(match.group("priced")), int(match.group("santim")),
            before=int(match.group("before")), replay=replay,
        )  # fmt: skip
    if match.group("shop") is not None:
        text, buttons = away.pressed(
            db, user.id, uuid.UUID(match.group("shop")), match.group("when"), press.language,
            replay=replay,
        )  # fmt: skip
        return _reply(press, text, buttons)
    if match.group("open_shop") is not None:
        text, buttons = away.open_on(
            db, user.id, uuid.UUID(match.group("open_shop")), match.group("open_day"),
            press.language, replay=replay,
        )  # fmt: skip
        return _reply(press, text, buttons)
    if match.group("list_shop") is not None:
        return price_list.message(
            db, user.id, chat_id, uuid.UUID(match.group("list_shop")),
            match.group("list_language") or press.language, match.group("list_group"),
            press.language,
        )  # fmt: skip
    if match.group("lists_of") is not None:
        text, buttons = price_list.choose(
            db, user.id, uuid.UUID(match.group("lists_of")), press.language
        )
        # The list of the offers stays where it is.
        return _reply(replace(press, message_id=None), text, buttons)
    if match.group("rid") is not None:
        reason = int(match.group("reason"))
        if reason >= len(DECLINE_REASONS):
            return None
        return _order_action(
            db, press, "dr", uuid.UUID(match.group("rid")), reason=reason, replay=replay
        )
    return _order_action(
        db, press, match.group("verb"), uuid.UUID(match.group("id")), replay=replay
    )


# -- orders (S-07) ------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _OrderView:
    seller_order: SellerOrder
    code: str
    # How much of it: pieces, kilos and so on, each by themselves (D-215).
    items: list[tuple[int, str]]
    collection: bool
    products: str  # the product names (F-26, D-104); "" if none
    rider_known: bool  # whether somebody is named for the last time it went out
    far: bool = False  # with whom it goes, the number and the day must be written (D-180)
    digital: bool = False
    says_paid: bool = False  # the buyer's word waits for the shop's answer (D-132)
    call_first: bool = False  # nobody confirmed the number that stands on it (D-208)


def _views(db: Session, seller_orders: list[SellerOrder], language: str | None) -> list[_OrderView]:
    ids = [s.id for s in seller_orders]
    if not ids:
        return []
    codes, unconfirmed = {}, set()
    for part, code, confirmed in db.execute(
        select(SellerOrder.id, Order.code, Order.number_confirmed)
        .join(Order, Order.id == SellerOrder.order_id)
        .where(SellerOrder.id.in_(ids))
    ):
        codes[part] = code
        if confirmed is False:
            unconfirmed.add(part)
    items = how_much(db, ids)
    parcels = {
        parcel.seller_order_id: parcel
        for parcel in db.scalars(select(Shipment).where(Shipment.seller_order_id.in_(ids)))
    }
    names = products.for_seller_orders(db, ids, language)
    said_paid = paying.claims_of(db, ids)
    return [
        _OrderView(
            seller_order=s,
            code=codes[s.id],
            items=items.get(s.id, []),
            collection=parcels[s.id].mode == DeliveryMode.SHOP_COLLECTION,
            products=names.get(s.id, ""),
            rider_known=bool(parcels[s.id].rider_name or parcels[s.id].rider_phone),
            far=orders.says_who_and_when(parcels[s.id]),
            digital=parcels[s.id].mode == DeliveryMode.DIGITAL,
            says_paid=any(one.answered_at is None for one in said_paid.get(s.id, ())[-1:]),
            call_first=s.id in unconfirmed and s.status in NUMBER_MATTERS,
        )
        for s in seller_orders
    ]


def _how_much(each: list[tuple[int, str]], language: str) -> str:
    if all(unit == units.Unit.PIECE for _, unit in each):
        return say("order_items", language, items=sum(many for many, _ in each))
    return units.in_all(each, lang_of(language))


def _state(view: _OrderView, language: str, now: datetime) -> str:
    status = view.seller_order.status
    if status == SellerOrderStatus.READY and view.collection:
        return say("state_ready_collection", language)
    if status == SellerOrderStatus.CONFIRMED and view.digital:
        return say("state_says_paid" if view.says_paid else "state_waits_for_payment", language)
    if status == SellerOrderStatus.PLACED and view.seller_order.response_deadline <= now:
        return say("state_late", language)
    words = say(f"state_{status}", language)
    if status == SellerOrderStatus.PLACED and view.seller_order.response_deadline > now:
        minutes = max(1, int((view.seller_order.response_deadline - now).total_seconds() // 60))
        words += ("፣ " if language == "am" else ", ") + say(
            "minutes_left", language, minutes=minutes
        )
    return words


def _line(view: _OrderView, language: str, now: datetime) -> str:
    line = say(
        "order_line",
        language,
        code=view.code,
        state=_state(view, language, now),
        items=_how_much(view.items, language),
    )
    if view.products:
        line += "\n" + say("order_products", language, products=view.products)
    if view.call_first:  # nobody has confirmed the buyer's number (D-208)
        line += "\n" + say("call_first", language)
    return line


def _next_steps(view: _OrderView, language: str, now: datetime) -> list[list[kb.Button]]:
    """The buttons the order's state allows; the service checks again."""
    seller_order = view.seller_order
    status = seller_order.status
    if status == SellerOrderStatus.PLACED and seller_order.response_deadline > now:
        return [kb.answer_row(language, seller_order.id)]
    if status in (SellerOrderStatus.CONFIRMED, SellerOrderStatus.PAID) and not view.digital:
        return [kb.ready_row(language, seller_order.id)]
    if (
        status in (SellerOrderStatus.READY, SellerOrderStatus.DELIVERY_FAILED)
        and not view.collection
    ):
        if view.far:
            return [kb.sent_on_web_row(language, seller_order.seller_id, seller_order.id)]
        rows = [kb.sent_row(language, seller_order.id)]
        if status == SellerOrderStatus.DELIVERY_FAILED and view.rider_known:
            rows.append(kb.same_rider_row(language, seller_order.id))
        return rows
    return []


def _card(
    db: Session, press: Press, seller_order: SellerOrder, headline: str | None = None
) -> dict[str, Any]:
    language, now = press.language, _now()
    (view,) = _views(db, [seller_order], language)
    lines = [headline] if headline else []
    lines.append(_line(view, language, now))
    status = seller_order.status
    if (status == SellerOrderStatus.READY and view.collection) or (
        status == SellerOrderStatus.OUT_FOR_DELIVERY
    ):
        lines.append(say("handover_on_web", language))
    rows = _next_steps(view, language, now)
    rows.append(
        [
            kb.inbox_button(language),
            kb.seller_order_link(language, seller_order.seller_id, seller_order.id),
        ]
    )
    return _reply(press, "\n".join(lines), kb.markup(rows))


def _my_orders(db: Session, press: Press) -> dict[str, Any]:
    """What a buyer has open, the newest first, each a press away (D-206). The product stands in no
    message of Telegram (F-26): the order's page has it."""
    assert press.user is not None
    language = press.language
    rows = db.execute(
        select(SellerOrder.status, Order.is_digital, Order.id, Order.code, Store.name)
        .join(Order, Order.id == SellerOrder.order_id)
        .join(Store, Store.seller_id == SellerOrder.seller_id)
        .where(Order.buyer_user_id == press.user.id, SellerOrder.status.not_in(keeping.OVER))
        .order_by(Order.id.desc(), SellerOrder.id)
        .limit(INBOX_LIMIT + 1)
    ).all()
    more, rows = len(rows) > INBOX_LIMIT, rows[:INBOX_LIMIT]
    buttons = {row.id: kb.own_order(language, row.id, f"{row.code} ›") for row in rows}
    under = kb.markup([[button] for button in buttons.values()] + kb.buyer_rows(language))
    if not rows:
        return _reply(press, say("my_orders_none", language), under)
    lines = [
        say("my_orders_line", language, code=row.code, shop=" ".join(row.name.split()),
            state=say(
                "mine_confirmed_digital"
                if row.is_digital and row.status == SellerOrderStatus.CONFIRMED
                else f"mine_{row.status}",
                language,
            ))
        for row in rows
    ]  # fmt: skip
    said = [say("my_orders_title", language), *(f"• {x}" for x in lines)]
    return _reply(
        press, "\n".join([*said, *([say("my_orders_more", language)] if more else [])]), under
    )


def _inbox(db: Session, press: Press) -> dict[str, Any]:
    assert press.user is not None
    language, now = press.language, _now()
    stores = _stores(db, press.user, SellerCapability.HANDLE_ORDERS)
    if not stores:
        if _stores(db, press.user, None):
            # In a shop's team, and not for its orders: that is said, and the own ones are one press away.
            return _reply(press, say("not_a_seller", language), kb.markup(kb.buyer_rows(language)))
        return _my_orders(db, press)
    query = select(SellerOrder).where(
        SellerOrder.seller_id.in_([s.id for s in stores]),
        SellerOrder.status.in_(INBOX_STATUSES),
    )
    waiting = list(
        db.scalars(
            query.order_by(SellerOrder.response_deadline, SellerOrder.id).limit(INBOX_LIMIT + 1)
        )
    )
    if not waiting:
        return _reply(press, say("inbox_empty", language), kb.markup([kb.my_orders_row(language)]))
    shown = _views(db, waiting[:INBOX_LIMIT], language)
    lines = [say("inbox_title", language)] + ["• " + _line(v, language, now) for v in shown]
    if len(waiting) > INBOX_LIMIT:
        total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
        lines.append(say("inbox_more", language, more=int(total) - INBOX_LIMIT))
    rows = [[kb.open_order(language, v.seller_order.id, f"{v.code} ›")] for v in shown]
    rows += [[kb.inbox_button(language)], kb.my_orders_row(language)]
    return _reply(press, "\n".join(lines), kb.markup(rows))


_DONE = {
    "a": "done_accepted",
    "dr": "done_declined",
    "r": "done_ready",
    "x": "done_sent",
    "y": "done_sent",
}


def _order_action(
    db: Session,
    press: Press,
    verb: str,
    seller_order_id: uuid.UUID,
    *,
    reason: int | None = None,
    replay: bool,
) -> dict[str, Any]:
    assert press.user is not None
    language = press.language
    back = kb.markup([[kb.inbox_button(language)]])
    seller_order = db.get(SellerOrder, seller_order_id)
    if seller_order is None:
        return _reply(press, error_text("order_not_found", language), back)
    try:
        # Exactly the website's check for `/seller/{seller_id}/orders/...`.
        member, seller = seller_membership(
            db, press.user.id, seller_order.seller_id, SellerCapability.HANDLE_ORDERS
        )
    except AppError as exc:
        logger.info("telegram bot action refused", extra={"outcome": exc.code})
        return _reply(press, error_text(exc.code, language), back)
    code = db.scalar(select(Order.code).where(Order.id == seller_order.order_id)) or ""
    if verb == "d" and not replay:
        # Answered already, or too late: that is said before a reason is asked for (D-200).
        late = _now() >= seller_order.response_deadline
        if seller_order.status != SellerOrderStatus.PLACED or late:
            gone = seller_order.status != SellerOrderStatus.PLACED
            why = "order_not_awaiting_response" if gone else "response_window_closed"
            return _card(db, press, seller_order, error_text(why, language, code))
        return _reply(
            press,
            say("choose_reason", language, code=code),
            kb.markup(kb.reason_rows(language, seller_order.id)),
        )
    headline: str | None = None
    if verb in _DONE and not replay:
        try:
            with db.begin_nested():
                if verb == "a":
                    orders.seller_respond(db, seller, member, seller_order.id, accept=True)
                elif verb == "dr":
                    assert reason is not None
                    orders.seller_respond(
                        db, seller, member, seller_order.id, accept=False,
                        reason=say(DECLINE_REASONS[reason], language),
                    )  # fmt: skip
                elif verb == "r":
                    orders.mark_ready(db, seller, member, seller_order.id)
                else:
                    orders.seller_dispatch(
                        db, seller, member, seller_order.id, same_rider=verb == "y"
                    )
        except AppError as exc:
            logger.info("telegram bot action refused", extra={"outcome": exc.code})
            headline = error_text(exc.code, language, code)
        else:
            logger.info("telegram bot action", extra={"outcome": verb})
            headline = say(_DONE[verb], language, code=code)
            if verb in ("x", "y") and rider_link.queue(db, press.user, member, seller_order.id):
                headline = say("done_sent_with_link", language, code=code)
    db.refresh(seller_order)
    card = _card(db, press, seller_order, headline)
    if verb == "dr" and reason == 0 and seller_order.status == SellerOrderStatus.DECLINED:
        _still_for_sale(db, press, member, seller_order, card)
    return card


def _still_for_sale(
    db: Session, press: Press, member: SellerMember, part: SellerOrder, card: dict[str, Any]
) -> None:
    """ "Out of stock" was the answer to one order, and what is counted stayed for sale (D-212): said
    under it, with a button for each that still has pieces."""
    if not seller_can(member.role, SellerCapability.MANAGE_OFFERS):
        return
    language = press.language
    rows = db.execute(
        select(
            OrderItem.offer_id,
            OrderItem.title_en,
            OrderItem.title_am,
            OrderItem.variant_label_en,
            OrderItem.variant_label_am,
        )
        .join(Inventory, Inventory.offer_id == OrderItem.offer_id)
        .join(Offer, Offer.id == OrderItem.offer_id)
        .where(
            OrderItem.seller_order_id == part.id,
            Inventory.on_hand > Inventory.reserved,
            Offer.status.in_([OfferStatus.ACTIVE, OfferStatus.STALE]),
        )
        .order_by(OrderItem.id)
        .limit(away.ORDERS_NAMED)
    ).all()
    if not rows:
        return
    card["text"] += "\n" + say("still_for_sale", language)
    english = language == "en"
    buttons = [
        [
            {
                "text": say(
                    "btn_none_left",
                    language,
                    name=products.shorten(
                        products.clean(
                            " ".join(
                                filter(
                                    None,
                                    (
                                        (row.title_en or row.title_am)
                                        if english
                                        else (row.title_am or row.title_en),
                                        row.variant_label_en if english else row.variant_label_am,
                                    ),
                                )
                            )
                        ),
                        40,
                    ),
                ),
                "callback_data": f"n:{row.offer_id.hex}",
            }
        ]
        for row in rows
    ]
    card.setdefault("reply_markup", {"inline_keyboard": []})["inline_keyboard"][:0] = buttons


# -- listings (S-24, S-08) ----------------------------------------------------------------


def offer_ref(offer_id: uuid.UUID) -> str:
    """A listing's short reference in the bot: the last six hex digits of
    its id (random in a UUIDv7)."""
    return offer_id.hex[-6:].upper()


def _birr(santim: int) -> str:
    birr, cents = divmod(santim, 100)
    return f"{birr:,}" + (f".{cents:02d}" if cents else "")


def _birr_for(santim: int, unit: str, language: str) -> str:
    """ "ETB 900", and "ETB 900 a kilo" of what is not sold by the piece (D-215)."""
    return units.priced(say("offer_price", language, price=_birr(santim)), unit, language)


def _counted(number: int, unit: str, language: str) -> str:
    """The number alone of pieces, as before; "12 kilos" of anything else."""
    return str(number) if unit == units.Unit.PIECE else units.how_many(number, unit, language)


def _costs(row: dict[str, Any], language: str) -> str:
    """What it costs; "from" where some sizes cost more, as on the website (D-212)."""
    each = [one["price_santim"] for one in row["choices"]] or [row["price_santim"]]
    key = "offer_price" if max(each) == min(each) else "offer_price_from"
    return units.priced(say(key, language, price=_birr(min(each))), row["unit"], language)


def _offers(
    db: Session, press: Press, *, of: uuid.UUID | None = None, page: int = 0, part: int = 1
) -> dict[str, Any]:
    """What the shops of this person sell, `OFFERS_LIMIT` of it at a time. In more of them than `price_list.SHOPS_NAMED` one is
    chosen first (`of`), so that each of them is reached, and its price list (D-192)."""
    assert press.user is not None
    language = press.language
    stores = _stores(db, press.user, None)  # the website lists offers for any member
    if not stores:
        return _reply(press, say("not_a_seller", language), kb.markup(kb.buyer_rows(language)))
    many = len(stores) > price_list.SHOPS_NAMED
    # Of a shop that this person has left, or that has closed, the choice stands there anew.
    chosen = [store for store in stores if store.id == of] if many else stores
    if not chosen:
        return _which_shop(db, press, stores, page)
    stores = chosen
    rows: list[dict[str, Any]] = []
    count = offer_selectors.how_many_offers(db, [store.id for store in stores])
    # Beyond the last ones the list begins anew. Of a shop chosen among many the rest stands in MarkX.
    first = (part - 1) * OFFERS_LIMIT
    if first >= count:
        part, first = 1, 0
    for store in stores:
        left = first + OFFERS_LIMIT - len(rows)
        if left <= 0:
            break
        rows += offer_selectors.seller_offers(
            db, store.id, language, status=None, after=None, limit=left
        )
    rows = rows[first:]
    back = [[kb.all_shops_button(language)]] if many else []
    shop = [price_list.name_of(db, stores[0].id)] if many else []
    if not rows:
        return _reply(press, "\n".join([*shop, say("offers_empty", language)]), kb.markup(back))
    lines = [*shop, say("offers_title", language)]
    for row in rows:
        flag = ""
        if row["status"] == "paused":
            flag = say("flag_paused", language)
        elif row["needs_confirmation"]:
            flag = say("flag_stale", language)
        name = " ".join(filter(None, [row["product_name"], row["variant_label"]]))
        lines.append(
            say(
                # Made to order and digital goods have no count (D-114, D-115).
                "offer_line_uncounted"
                if row["made_to_order_days"] or row["digital_delivery"]
                else "offer_line",
                language,
                ref=offer_ref(row["id"]),
                name=name,
                price=_costs(row, language),
                on_hand=_counted(row["on_hand"], row["unit"], language),
                available=row["available"],
                flag=flag,
            )
            + (f"\n   {sizes.in_a_line(row)}" if row["choices"] else "")
        )
    shown = f"{first + 1}-{first + len(rows)}"
    if count > first + len(rows):
        if many:
            lines.append(say("inbox_more", language, more=count - len(rows)))
        else:
            lines.append(say("offers_more", language, shown=shown, count=count, page=part + 1))
    elif first:
        lines.append(say("offers_page", language, shown=shown, count=count))
    can_check_in = bool(_stores(db, press.user, SellerCapability.MANAGE_OFFERS))
    buttons = [[kb.checkin_button(language)]] if can_check_in else []
    if can_check_in:
        buttons += sizes.buttons(rows, language)
    # Whoever may see the products may make the price list (D-188).
    buttons += price_list.buttons(db, stores, language) + back
    return _reply(press, "\n".join(lines), kb.markup(buttons))


# So many shops stand under one message, by their names; the others are one press further
# (PROVISIONAL P-192-3). Telegram's own limit for the buttons of a message is higher.
SHOPS_ON_A_PAGE = 20


def _which_shop(db: Session, press: Press, stores: list[Seller], page: int) -> dict[str, Any]:
    named = price_list.named(db, stores)
    at = page * SHOPS_ON_A_PAGE if page * SHOPS_ON_A_PAGE < len(named) else 0
    page = at // SHOPS_ON_A_PAGE
    rows = kb.shops_to_choose(
        press.language, named[at : at + SHOPS_ON_A_PAGE], page,
        more=len(named) > at + SHOPS_ON_A_PAGE,
    )  # fmt: skip
    if page:
        rows.append([kb.all_shops_button(press.language)])
    text = say("offers_which", press.language, count=len(named))
    return _reply(press, text, kb.markup(rows))


def _find_offer(
    db: Session, press: Press, ref: str, offer_id: uuid.UUID | None = None
) -> tuple[Offer, Seller, Actor] | str:
    """The listing with this reference, or this very number, in a store where this person may
    manage offers, checked as the website checks it; or the reply's key."""
    assert press.user is not None
    stores = _stores(db, press.user, None)
    found = list(
        db.scalars(
            select(Offer).where(
                Offer.seller_id.in_([s.id for s in stores]),
                func.right(func.replace(cast(Offer.id, Text), "-", ""), 6) == ref.lower()
                if offer_id is None
                else Offer.id == offer_id,
            )
        )
    )
    if len(found) != 1:
        return "offer_unknown"
    offer = found[0]
    try:
        # Exactly the website's check for `PATCH /seller/{seller_id}/offers/...`.
        _, seller = seller_membership(
            db, press.user.id, offer.seller_id, SellerCapability.MANAGE_OFFERS
        )
    except AppError as exc:
        return "err_" + (exc.code if f"err_{exc.code}" in _ERR_KEYS else "permission_denied")
    return offer, seller, Actor(type="user", user_id=press.user.id)


_ERR_KEYS = frozenset({"err_permission_denied", "err_seller_closed"})


def _offer_summary(db: Session, press: Press, offer: Offer) -> dict[str, Any]:
    return offer_selectors.seller_offer_detail(db, offer.seller_id, offer.id, press.language)


def _price(db: Session, press: Press, args: str, *, replay: bool) -> dict[str, Any]:
    language = press.language
    match = _PRICE_ARGS.fullmatch(args)
    if match is None:
        return _reply(press, say("usage_price", language))
    found = _find_offer(db, press, match.group(1))
    if isinstance(found, str):
        return _reply(press, say(found, language))
    offer = found[0]
    price = typed_birr(match.group(2), price=True)
    if price is None:
        # Never a guess: "1.500" may be one birr and a half, or fifteen hundred, and
        # "12,50" was meant to be 12,500 (D-189).
        return _reply(press, say("price_unclear", language))
    if not 0 < price <= MAX_PRICE_SANTIM:
        return _reply(press, error_text("price_invalid", language))
    row = _offer_summary(db, press, offer)
    before, unit = row["price_santim"], row["unit"]
    if not replay and price * 2 < before:
        # A hundred times too little is one lost "00" (D-212): asked first, and nothing has changed yet.
        yes = {
            "text": say("btn_price_low", language, price=_birr_for(price, unit, language)),
            "callback_data": f"q:{offer.id.hex}:{price}:{before}",
        }
        return _reply(
            press,
            say(
                "price_low", language, ref=offer_ref(offer.id),
                before=_birr_for(before, unit, language), price=_birr_for(price, unit, language),
            ),
            kb.markup([[yes]]),
        )  # fmt: skip
    return _priced(db, press, found, price, replay=replay)


def _low_price(
    db: Session, press: Press, offer_id: uuid.UUID, price: int, *, before: int, replay: bool
) -> dict[str, Any]:
    """ "Yes", to a price that is less than half of the one `before` (D-212). An old question does nothing
    once the price is another one."""
    found = _find_offer(db, press, offer_ref(offer_id), offer_id)
    if isinstance(found, str):
        return _reply(press, say(found, press.language))
    row = _offer_summary(db, press, found[0])
    now = row["price_santim"]
    if not replay and now != before:
        said = say(
            "price_moved", press.language, ref=offer_ref(offer_id),
            price=_birr_for(now, row["unit"], press.language),
        )  # fmt: skip
        return _reply(press, said)
    return _priced(db, press, found, price, replay=replay)


def _priced(
    db: Session, press: Press, found: tuple[Offer, Seller, Actor], price: int, *, replay: bool
) -> dict[str, Any]:
    """The website's own service, and what it costs now; with the sizes that keep a price of their own."""
    (offer, seller, actor), language = found, press.language
    if not replay:
        try:
            with db.begin_nested():
                offers.update_offer(db, actor, seller, offer.id, price_santim=price)
        except AppError as exc:
            return _reply(press, error_text(exc.code, language))
    row = _offer_summary(db, press, offer)
    price_now = _birr_for(row["price_santim"], row["unit"], language)
    lines = [say("price_set", language, ref=offer_ref(offer.id), price=price_now)]
    kept = [
        f"{' '.join(one['words'])} {_birr(one['price_santim'])}"
        for one in row["choices"]
        if one["own_price"]
    ]
    if kept:
        shown = kept[:SIZES_NAMED]
        which = ", ".join([*shown, *(["…"] if len(kept) > len(shown) else [])])
        lines.append(say("price_kept", language, which=which))
    return _reply(press, "\n".join(lines))


def _none_left(db: Session, press: Press, offer_id: uuid.UUID, *, replay: bool) -> dict[str, Any]:
    """Pressed after "Out of stock" (D-212): what orders hold stays, and nothing else is for sale."""
    language = press.language
    found = _find_offer(db, press, offer_ref(offer_id), offer_id)
    if isinstance(found, str):
        return _reply(press, say(found, language))
    offer, seller, actor = found
    if not replay:
        try:
            with db.begin_nested():
                offers.set_stock(db, actor, seller, offer.id, on_hand=None)
        except AppError as exc:
            return _reply(press, error_text(exc.code, language))
    row = _offer_summary(db, press, offer)
    one = next((each for each in row["choices"] if each["offer_id"] == offer.id), row)
    words = say(
        "stock_set", language, ref=offer_ref(offer.id),
        on_hand=_counted(one["on_hand"], row["unit"], language),
        kept=one["reserved"], available=one["available"],
    )  # fmt: skip
    name = " ".join(filter(None, [row["product_name"], one.get("label")]))
    # A message of its own: the buttons for the other goods of that order stay where they are.
    return _reply(
        replace(press, message_id=None), f"{products.shorten(products.clean(name))}\n{words}"
    )


def _stock(db: Session, press: Press, args: str, *, replay: bool) -> dict[str, Any]:
    language = press.language
    match = _STOCK_ARGS.fullmatch(args) or _SIZES_ARGS.fullmatch(args)
    if match is None:
        return _reply(press, say("usage_stock", language))
    found = _find_offer(db, press, match.group(1))
    if isinstance(found, str):
        return _reply(press, say(found, language))
    offer, seller, actor = found
    if (several := _offer_summary(db, press, offer))["choices"]:
        return _stock_by_size(db, press, found, several, match.group(2), replay=replay)
    if "=" in match.group(2):
        return _reply(press, say("usage_stock", language))
    count = int(match.group(2))
    if not replay:
        # The website's own limit on the field (`Quantity`), then its service.
        if not 0 <= count <= MAX_STOCK:
            return _reply(press, error_text("stock_invalid", language))
        try:
            with db.begin_nested():
                offers.set_stock(db, actor, seller, offer.id, on_hand=count)
        except Conflict as exc:
            if exc.code != "stock_below_reserved":
                return _reply(press, error_text(exc.code, language))
            return _reply(press, *_kept(exc.details, language))
        except AppError as exc:
            return _reply(press, error_text(exc.code, language))
    row = _offer_summary(db, press, offer)
    return _reply(
        press,
        say(
            "stock_set",
            language,
            ref=offer_ref(offer.id),
            on_hand=_counted(row["on_hand"], row["unit"], language),
            kept=row["reserved"],
            available=row["available"],
        ),
    )


def _stock_by_size(
    db: Session, press: Press, found: tuple[Offer, Seller, Actor], row: dict[str, Any], words: str,
    *, replay: bool,
) -> dict[str, Any]:  # fmt: skip
    """ "41=3, 42=0" of a product in sizes (D-209): all of these numbers, or none."""
    offer, seller, actor = found
    language, ref = press.language, offer_ref(offer.id)
    counts = sizes.named(row, words)
    if counts is None:
        return _reply(
            press,
            *sizes.page(
                row,
                language,
                ref=ref,
                note=say("sizes_unclear", language),
                back=_came_back(db, offer, language),
            ),
        )
    note = say("sizes_set", language)
    if not replay:
        if any(count > MAX_STOCK for count in counts.values()):
            return _reply(press, error_text("stock_invalid", language))
        try:
            with db.begin_nested():
                product_sizes.count(db, actor, seller, offer.id, counts)
        except AppError as exc:
            if exc.code == "stock_below_reserved":
                return _reply(press, *_kept(exc.details or {}, language))
            return _reply(press, error_text(exc.code, language))
        row = _offer_summary(db, press, offer)
    at = next(iter(counts))
    return _reply(
        press,
        *sizes.page(row, language, ref=ref, at=at, note=note, back=_came_back(db, offer, language)),
    )


def _came_back(db: Session, offer: Offer, language: str) -> list[dict[str, Any]]:
    product = db.scalar(
        select(Product)
        .join(ProductVariant, ProductVariant.product_id == Product.id)
        .where(ProductVariant.id == offer.variant_id)
    )
    return product_sizes.came_back(db, product, language) if product is not None else []


def _one_size(
    db: Session, press: Press, offer_id: uuid.UUID, by: str | None, *, replay: bool
) -> dict[str, Any]:
    """The sizes of a product, and with `by` one piece less or more of this one."""
    language = press.language
    found = _find_offer(db, press, offer_ref(offer_id), offer_id)
    if isinstance(found, str):
        return _reply(press, say(found, language))
    offer, seller, actor = found
    note = ""
    if by is not None and not replay:
        try:
            with db.begin_nested():
                product_sizes.count_by_one(db, actor, seller, offer.id, 1 if by == "m" else -1)
        except AppError as exc:
            note = (
                say("sizes_kept", language)
                if exc.code == "stock_below_reserved"
                else error_text(exc.code, language)
            )
    row = _offer_summary(db, press, offer)
    if not row["choices"]:
        return _reply(press, say("offer_unknown", language))
    return _reply(
        press,
        *sizes.page(
            row,
            language,
            ref=offer_ref(offer.id),
            at=offer.id,
            note=note,
            back=_came_back(db, offer, language),
        ),
    )


def _kept(details: dict[str, Any], language: str) -> tuple[str, dict[str, Any] | None]:
    """The number is smaller than what is kept for orders: which they are, a button to each (D-185)."""
    rows = [
        [
            kb.open_order(
                language, uuid.UUID(one["seller_order_id"]),
                say("btn_order", language, code=one["order_code"]),
            )
        ]
        for one in details["orders"][: away.ORDERS_NAMED]
    ]  # fmt: skip
    if len(details["orders"]) > away.ORDERS_NAMED:
        rows.append([kb.inbox_button(language)])
    return say("stock_kept", language, kept=details["reserved"]), kb.markup(rows)


def _away(db: Session, press: Press) -> dict[str, Any]:
    """ "We are away" (D-171): for which shop, and until which day."""
    assert press.user is not None
    stores = [
        store
        for store in _stores(db, press.user, SellerCapability.EDIT_STORE)
        if store.status == SellerStatus.ACTIVE
    ]
    if not stores and _stores(db, press.user, SellerCapability.EDIT_STORE):
        # Their role is not the reason: the shop is suspended, or not approved yet (D-195).
        return _reply(press, error_text("seller_not_active", press.language))
    return _reply(press, *away.which_shop(db, stores, press.language, _now()))


def _checkin(db: Session, press: Press, *, replay: bool) -> dict[str, Any]:
    """The one-tap check-in (S-08) for every store where this person may
    manage offers, each checked as the website checks it."""
    assert press.user is not None
    language = press.language
    stores = _stores(db, press.user, SellerCapability.MANAGE_OFFERS)
    if not stores:
        return _reply(press, error_text("permission_denied", language))
    if replay:
        return _offers(db, press)
    actor = Actor(type="user", user_id=press.user.id)
    confirmed = 0
    for store in stores:
        try:
            _, seller = seller_membership(
                db, press.user.id, store.id, SellerCapability.MANAGE_OFFERS
            )
            with db.begin_nested():
                confirmed += offers.confirm_offers(db, actor, seller, None)
        except AppError as exc:
            if len(stores) == 1:
                return _reply(press, error_text(exc.code, language))
    if not confirmed:
        return _reply(press, say("nothing_to_confirm", language))
    return _reply(press, say("checked_in", language, count=confirmed))

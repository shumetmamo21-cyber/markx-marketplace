"""A buyer without an account keeps the order (the founder's change of C-07, D-167).

Until now a guest got the order's secure link once, on the page after the order. From now on it
reaches them where they choose: in their Telegram, at an email address, or through what their
phone shares with. Whoever chose Telegram or email also hears there what becomes of this order,
until it has ended (`news`).

**What stays as it was (D-108).** No account is made, opened, joined or revealed: a row here
belongs to one order and to nobody. A Telegram account or an address that a MarkX account has as
well says nothing about that account, and nothing of the account is shown here. The number typed
for the delivery stays unconfirmed. The shop sees nothing of it.

* **The order's own link is the key.** Whoever has it may keep the order (`state`,
  `keep_by_email`), as they may already see it and cancel it.
* **The link that is sent again ends when the first one did:** 60 days after the order was placed
  (`link_of`), and not 60 days after it was sent.
* **Telegram:** the page has a link to MarkX's bot with a token (`telegram_token`): which order,
  until when, and a signature. Nothing is stored for it. "Start" brings the Telegram account, as
  Telegram says it is, and the order is kept there (`keep_in_telegram`). One Telegram account for
  one order; the last one that opened such a link.
* **Email:** one address for one order at a time, and `ADDRESSES_PER_ORDER` in all, with every
  correction (D-190); until then it could be corrected once. Anybody can type somebody
  else's address, so there are limits for one address, one browser and one network, and every
  email has a link that ends it (`end_by_email`). Whoever says "This is not mine" gets no email of
  this kind for a while, whoever orders (`NOT_MINE_FOR`).
* **The phone itself** (D-203): where its owner says yes on the page, the news come there, unless a
  Telegram takes them. It is as much the guest's own as their Telegram: kept from the page behind an
  email it ends with that link, and nobody with such a link takes the guest's own away.
* **"I lost my order"** (`lost`) sends the links of the open orders of an address there, and says
  the same whether there are any.
* **A wrong address** (D-174): the link in an email is of a kind of its own. When the address is
  corrected, or somebody presses "This is not mine", every such link of the order ends at once,
  and a Telegram that came from one. The page that is open, a link that was copied or shared, and
  the guest's own Telegram go on. A code for the door that could be seen becomes a new one.
* **Forgotten** 30 days after the order has ended (`forget`, the daily clean-up).
"""

from __future__ import annotations

import base64
import hmac
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, delete, exists, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from markx.accounts import email_links, passwords
from markx.core import ratelimit
from markx.core.botcheck import LOST_ORDER_ACTION, get_bot_check
from markx.core.brand import BRAND
from markx.core.config import get_config
from markx.core.errors import AppError, Conflict, NotFound, PermissionDenied, RateLimited
from markx.core.ids import uuid7
from markx.core.security import constant_time_equal, keyed_hash
from markx.delivery.models import Shipment
from markx.notifications import email
from markx.notifications import service as notifications
from markx.notifications.models import EmailPurpose
from markx.notifications.push import get_push_sender
from markx.notifications.texts import closed_now
from markx.orders.models import (
    KeptChannel,
    KeptOrder,
    KeptOrderNews,
    KeptStop,
    Order,
    OrderEmailRefusal,
    OrderStatusEvent,
    SellerOrder,
    SellerOrderStatus,
)
from markx.phones import service as phones
from markx.sellers import opening

TOPIC_TELEGRAM = "guest.telegram"
TOPIC_PHONE = "guest.phone"
TOPIC_EMAIL = "email.guest"
TOPIC_LOST = "email.guest_lost"
TOPICS = {
    KeptChannel.TELEGRAM: TOPIC_TELEGRAM,
    KeptChannel.PHONE: TOPIC_PHONE,
    KeptChannel.EMAIL: TOPIC_EMAIL,
}
# One of them brings the news (D-166, D-203): the first that can.
WAYS = (KeptChannel.TELEGRAM, KeptChannel.PHONE, KeptChannel.EMAIL)
# The order's own link, as the first message; its words are in `texts`.
LINK = "kept.link"
# Somebody asked with the order's link that what it says of its buyer is deleted (D-204).
LEAVING = "order.deletion_asked"
# To a Telegram only: the page of the order shows the code itself.
NEW_CODE = "order.handover_code_reissued"

# PROVISIONAL (P-167-1): how long the button "In my Telegram" works on the page that shows it.
TELEGRAM_TOKEN_LIVES = timedelta(hours=1)
# PROVISIONAL (P-167-2): addresses that one browser may type for its orders in 24 hours.
ADDRESSES_PER_BROWSER_PER_DAY = 5
# PROVISIONAL (P-190-4, the founder's own number): the different email addresses that one order ever
# goes to, corrections included. The database holds it too (`three_addresses`).
ADDRESSES_PER_ORDER = 3
# PROVISIONAL (P-167-3): emails about orders without an account that one address gets in 24 hours.
EMAILS_PER_ADDRESS_PER_DAY = 15
# PROVISIONAL (P-167-4): how long nothing of this kind goes to an address after "This is not mine".
NOT_MINE_FOR = timedelta(days=30)
# PROVISIONAL (P-167-5, named by the founder): how long the Telegram number and the address are
# kept after the order has ended. An order that never ends counts as over once its link is.
FORGET_AFTER = timedelta(days=30)

OVER = (
    SellerOrderStatus.COMPLETED,
    SellerOrderStatus.DECLINED,
    SellerOrderStatus.EXPIRED,
    SellerOrderStatus.CANCELLED,
    SellerOrderStatus.RETURNED,
    SellerOrderStatus.REFUNDED,
)


def _now() -> datetime:
    return datetime.now(UTC)


# -- the link ------------------------------------------------------------------------------------


def link_ends(order: Order) -> datetime:
    from markx.orders.service import TRACKING_LINK_SECONDS

    return order.created_at + timedelta(seconds=TRACKING_LINK_SECONDS)


def link_of(kept: KeptOrder, order: Order, language: str) -> str:
    """The order's page, for whoever keeps it. It ends when the guest's first link did; one in an
    email, and what came from it, also when the address was wrong (`_end_the_links`)."""
    from markx.orders.service import issue_tracking_link

    by_mail = kept.link_version if kept.channel == KeptChannel.EMAIL else kept.by_mail_version
    link = issue_tracking_link(order, now=order.created_at, mail=by_mail)
    return (
        f"{get_config().public_origin.rstrip('/')}/{language}/{link.path.removeprefix('/api/v1/')}"
    )


def when_it_answers(db: Session, order: Order, language: str, now: datetime) -> str | None:
    """While a shop that has not answered yet is closed: when it opens and answers, in the words of
    the message to a buyer with an account (D-171)."""
    shops = db.scalars(
        select(SellerOrder.seller_id).where(
            SellerOrder.order_id == order.id, SellerOrder.status == SellerOrderStatus.PLACED
        )
    ).all()
    said = opening.openings(db, shops, now).values()
    opens = [one.opens_at for one in said if one is not None and one.opens_at is not None]
    if not opens:
        return None
    return closed_now({"opens_at": max(opens).isoformat(), "one_shop": len(shops) == 1}, language)


def _hold(db: Session, order_id: uuid.UUID) -> tuple[list[SellerOrder], dict[str, KeptOrder]]:
    """The parts of an order and then where it is kept, all of it locked: in the order of whoever
    changes a part and tells of it, and of the button in Telegram (`hear_in_telegram`)."""
    parts = db.scalars(
        select(SellerOrder)
        .where(SellerOrder.order_id == order_id)
        .order_by(SellerOrder.id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    ).all()
    kept = db.scalars(
        select(KeptOrder)
        .where(KeptOrder.order_id == order_id)
        .order_by(KeptOrder.channel.desc())
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    return list(parts), {one.channel: one for one in kept}


def _end_the_links(
    db: Session, order: Order, parts: Sequence[SellerOrder], kept: dict[str, KeptOrder],
    now: datetime,
) -> None:  # fmt: skip
    """Every link in the emails that went out about this order ends at once (D-174): the address
    was wrong. So does a Telegram in which it was kept from the page behind such a link. Every other
    link of the guest goes on. Whoever had the link could see the code for the door, so each part
    that waits for it gets a new one."""
    from markx.orders.service import new_codes_for_a_guest

    kept[KeptChannel.EMAIL].link_version += 1
    elsewhere = [kept[way] for way in (KeptChannel.TELEGRAM, KeptChannel.PHONE) if way in kept]
    for here in elsewhere:
        if here.by_mail_version is not None and here.stopped_at is None:
            here.stopped_at, here.stop_reason = now, KeptStop.STOPPED.value
    db.flush()
    renewed = new_codes_for_a_guest(db, parts)
    told = next((here for here in elsewhere if hears(db, here)), None)
    if told is not None:
        # The page shows it; whoever has the order in Telegram, or on the phone, hears of it too.
        for part in renewed:
            tell(db, told, NEW_CODE, part.id, now)


def _new_codes(db: Session, order: Order) -> int:
    """How often a code for the door that can be seen now has become another one."""
    from markx.orders.status import AWAITING_HANDOVER

    return int(
        db.scalar(
            select(func.coalesce(func.sum(Shipment.code_version - 1), 0))
            .join(SellerOrder, SellerOrder.id == Shipment.seller_order_id)
            .where(
                SellerOrder.order_id == order.id,
                SellerOrder.status.in_([one.value for one in AWAITING_HANDOVER]),
            )
        )
        or 0
    )


def _has_ended(db: Session, kept: KeptOrder) -> bool:
    """A Telegram that came from a link in an email which has ended since."""
    if kept.by_mail_version is None:
        return False
    return _version_now(db, kept.order_id) != kept.by_mail_version


def _version_now(db: Session, order_id: uuid.UUID) -> int | None:
    """Read anew, whatever this session has seen of the row before."""
    return db.scalar(
        select(KeptOrder.link_version).where(
            KeptOrder.order_id == order_id, KeptOrder.channel == KeptChannel.EMAIL.value
        )
    )


def _part_is_open() -> exists:  # type: ignore[valid-type]
    return exists().where(SellerOrder.order_id == Order.id, SellerOrder.status.not_in(OVER))


def is_open(db: Session, order: Order, now: datetime) -> bool:
    """Whether something can still happen with it, and its link still works: also while MarkX asks
    "Did you get this order?" about goods that are back in the shop (D-134)."""
    from markx.orders import received

    if now >= link_ends(order):
        return False
    parts = db.scalars(select(SellerOrder).where(SellerOrder.order_id == order.id)).all()
    if any(part.status not in OVER for part in parts):
        return True
    asked = [(received.latest(db, part.id), part.status) for part in parts]
    return any(one is not None and received.may_answer(one, status, now) for one, status in asked)


# -- what a page shows ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class State:
    open: bool
    telegram_link: str | None
    in_telegram: bool
    email_offered: bool
    email_to: str | None
    email_can_change: bool
    addresses_left: int
    # The link in an email has ended, and the code for the door is another one since (D-174).
    new_codes: int = 0
    # On the guest's own page: a Telegram that came from a link in an email, and ends with it.
    telegram_by_email: bool = False
    # News on a phone (D-203): what a browser needs to say yes, and whether one did.
    phone_key: str | None = None
    on_a_phone: bool = False


def of(db: Session, order: Order, channel: KeptChannel) -> KeptOrder | None:
    return db.scalar(
        select(KeptOrder).where(KeptOrder.order_id == order.id, KeptOrder.channel == channel.value)
    )


def _heard(kept: KeptOrder | None) -> bool:
    return kept is not None and kept.stopped_at is None and kept.forgotten_at is None


def hears(db: Session, kept: KeptOrder | None) -> bool:
    """Whether news can go there now: a phone may have stopped taking them (D-203)."""
    if kept is None or not _heard(kept):
        return False
    return kept.channel != KeptChannel.PHONE or phones.of_order(db, kept) is not None


def masked(address: str) -> str:
    """Enough to see a typing mistake in one's own address, too little to learn somebody's."""
    name, _, domain = address.partition("@")
    return f"{name[:1]}•••{name[-1:] if len(name) > 2 else ''}@{domain}"


def _went_to(there: KeptOrder | None) -> list[bytes]:
    """Every address (its keyed hash) that this order was ever sent to. A row from before D-190
    knows only the one of today, and whether there was another one before it."""
    if there is None:
        return []
    if there.address_refs or there.email_ref is None:
        return list(there.address_refs)
    return [bytes(len(there.email_ref))] * (there.corrected_at is not None) + [there.email_ref]


def telegram_offered() -> bool:
    return get_config().telegram_linking_ready and get_push_sender() is not None


def _bot(payload: str) -> str:
    return f"https://t.me/{get_config().telegram_bot_username}?start={payload}"


def bot_link() -> str | None:
    """The bot, where one press shows the orders kept in this Telegram."""
    return _bot(SHOW_KEPT) if telegram_offered() else None


def state(
    db: Session, order: Order, *, by_mail: int | None = None, now: datetime | None = None
) -> State:
    """`by_mail`: the page was opened with the link in an email of this version."""
    now = now or _now()
    here, there = of(db, order, KeptChannel.TELEGRAM), of(db, order, KeptChannel.EMAIL)
    phone = of(db, order, KeptChannel.PHONE)
    going = is_open(db, order, now)
    by_email = going and email_offered(db)
    in_telegram = here is not None and _heard(here) and not _has_ended(db, here)
    # The guest's own page says so, and offers a Telegram that stays (D-174).
    not_from_here = by_mail is None and here is not None and here.by_mail_version is not None
    left = ADDRESSES_PER_ORDER - len(_went_to(there)) if by_email else 0
    return State(
        open=going,
        telegram_link=_bot(telegram_token(order, now, by_mail))
        if going and telegram_offered()
        else None,
        in_telegram=in_telegram and not not_from_here,
        telegram_by_email=in_telegram and not_from_here,
        email_offered=by_email,
        email_to=masked(there.email)
        if by_email and there is not None and there.email and _heard(there)
        else None,
        # Not from the page behind an email: whoever has that link got it at this very address.
        email_can_change=by_mail is None and there is not None and left > 0,
        addresses_left=left,
        new_codes=_new_codes(db, order) if there is not None and there.link_version > 0 else 0,
        phone_key=phones.public_key(db) if going else None,
        on_a_phone=going and phone is not None and hears(db, phone) and not _has_ended(db, phone),
    )


# -- Telegram ------------------------------------------------------------------------------------

SHOW_KEPT = "kept"
# Which order, until when, and the signature; between them the version of the email whose link led
# to the page, if one did (D-174).
_TOKEN = re.compile(r"ko-([A-Za-z0-9_-]{48}|[A-Za-z0-9_-]{52})")
_MAC = 16


def _signed(raw: bytes) -> bytes:
    return keyed_hash("kept-order-telegram", raw.hex())[:_MAC]


def telegram_token(order: Order, now: datetime, by_mail: int | None = None) -> str:
    raw = order.id.bytes + int((now + TELEGRAM_TOKEN_LIVES).timestamp()).to_bytes(4, "big")
    if by_mail is not None:
        raw += by_mail.to_bytes(3, "big")
    return "ko-" + base64.urlsafe_b64encode(raw + _signed(raw)).decode()


def is_token(payload: str) -> bool:
    return _TOKEN.fullmatch(payload) is not None


def _order_of(db: Session, payload: str, now: datetime) -> tuple[Order, int | None] | None:
    found = _TOKEN.fullmatch(payload)
    if found is None:
        return None
    whole = base64.urlsafe_b64decode(found.group(1))
    raw, mac = whole[:-_MAC], whole[-_MAC:]
    if not hmac.compare_digest(mac, _signed(raw)):
        return None
    if int.from_bytes(raw[16:20], "big") < now.timestamp():
        return None
    order = db.get(Order, uuid.UUID(bytes=raw[:16]))
    if order is None or order.buyer_user_id is not None or now >= link_ends(order):
        return None
    by_mail = int.from_bytes(raw[20:], "big") if len(raw) > 20 else None
    if by_mail is not None and _version_now(db, order.id) != by_mail:
        return None  # the link that led there has ended
    return order, by_mail


class KeptElsewhere(Exception):
    """The order is kept in the guest's own Telegram already, and somebody who came from a link in
    an email pressed "Start" in another one (D-174)."""


def _is_the_guests_own(here: KeptOrder | None, by_mail: int | None) -> bool:
    """A Telegram, or a phone (D-203), on which the order was kept from the guest's own page is moved
    and changed from there alone, also while it hears nothing."""
    if by_mail is None or here is None or (here.telegram_id is None and here.phone_id is None):
        return False
    return here.by_mail_version is None


def keep_in_telegram(
    db: Session, payload: str, telegram_id: int, *, now: datetime | None = None
) -> tuple[KeptOrder, Order] | None:
    """ "Start" with the page's token: the order is kept in the Telegram account that pressed it.
    None: the token is not one, or too old. It looks up no MarkX account."""
    now = now or _now()
    if (found := _order_of(db, payload, now)) is None:
        return None
    order, by_mail = found
    _, rows = _hold(db, order.id)
    if _order_of(db, payload, now) is None:
        return None  # the link that led there ended while this call waited
    here = rows.get(KeptChannel.TELEGRAM)
    if _is_the_guests_own(here, by_mail):
        assert here is not None
        if here.telegram_id != telegram_id:
            raise KeptElsewhere
        by_mail = None  # it is theirs, and stays so
    kept = _keep(
        db, order, KeptChannel.TELEGRAM, order.language, now,
        telegram_id=telegram_id, by_mail_version=by_mail,
    )  # fmt: skip
    return (kept, order) if kept is not None else None


def kept_already(db: Session, payload: str, telegram_id: int) -> tuple[KeptOrder, Order] | None:
    found = _order_of(db, payload, _now())
    if found is None:
        return None
    order, by_mail = found
    kept = of(db, order, KeptChannel.TELEGRAM)
    if kept is None or kept.telegram_id != telegram_id:
        if _is_the_guests_own(kept, by_mail):
            raise KeptElsewhere
        return None
    return kept, order


def _keep(
    db: Session, order: Order, channel: KeptChannel, language: str, now: datetime, **where: object
) -> KeptOrder | None:
    """The one row of this order and channel, with this place, telling again. None once the clean-up
    has been here."""
    db.execute(
        insert(KeptOrder)
        .values(
            id=uuid7(), order_id=order.id, channel=channel.value, language=language,
            created_at=now, **where,
        )
        .on_conflict_do_nothing(index_elements=["order_id", "channel"])
    )  # fmt: skip
    kept = db.scalar(
        select(KeptOrder)
        .where(KeptOrder.order_id == order.id, KeptOrder.channel == channel.value)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if kept is None or kept.forgotten_at is not None:
        return None
    for name, value in where.items():
        setattr(kept, name, value)
    kept.language = language
    kept.stopped_at = kept.stop_reason = None
    db.flush()
    return kept


def kept_here(
    db: Session, telegram_id: int, *, now: datetime | None = None
) -> Sequence[tuple[KeptOrder, Order]]:
    """The orders kept in this Telegram account whose link still works, the newest first. Never an
    order of the MarkX account that may have the same Telegram."""
    now = now or _now()
    rows = db.execute(
        select(KeptOrder, Order)
        .join(Order, Order.id == KeptOrder.order_id)
        .where(KeptOrder.telegram_id == telegram_id)
        .order_by(Order.created_at.desc(), Order.id)
    ).all()
    return [
        (kept, order) for kept, order in rows if now < link_ends(order) and not _has_ended(db, kept)
    ]


def in_this_telegram(db: Session, kept_id: uuid.UUID, telegram_id: int) -> KeptOrder | None:
    kept = db.scalar(
        select(KeptOrder)
        .where(KeptOrder.id == kept_id, KeptOrder.telegram_id == telegram_id)
        .with_for_update()
    )
    return kept if kept is not None and not _has_ended(db, kept) else None


def hear(db: Session, kept: KeptOrder, *, on: bool, now: datetime | None = None) -> None:
    """Whoever keeps it hears of it, or nothing more. The link works on either way."""
    if on:
        kept.stopped_at = kept.stop_reason = None
    elif kept.stopped_at is None:
        kept.stopped_at, kept.stop_reason = now or _now(), KeptStop.STOPPED.value
    db.flush()


def hear_in_telegram(
    db: Session, kept: KeptOrder, *, on: bool, now: datetime | None = None
) -> None:
    """The button under a message in Telegram. "Nothing more" ends the news of this order, also
    those that would come to the phone or by email instead (D-168, D-203); "again" brings back what
    it ended."""
    now = now or _now()
    others = db.scalars(
        select(KeptOrder)
        .where(KeptOrder.order_id == kept.order_id, KeptOrder.id != kept.id)
        .order_by(KeptOrder.channel.desc())
        .with_for_update()
    ).all()
    together = [
        there
        for there in others
        if there.stop_reason != KeptStop.NOT_MINE
        and (there.stopped_at == kept.stopped_at if on else there.stopped_at is None)
    ]
    for one in (kept, *together):
        hear(db, one, on=on, now=now)


# -- on the phone (D-203) --------------------------------------------------------------------------


def keep_on_phone(
    db: Session, order: Order, *, given: phones.Given, language: str, ip: str | None,
    by_mail: int | None, now: datetime | None = None,
) -> None:  # fmt: skip
    """The page's reader said yes to news of this order on this very phone. The one that said yes
    last has it."""
    now = now or _now()
    if not is_open(db, order, now):
        raise Conflict("kept_order_over", "This order has ended: nothing more is told about it.")
    phones.count_network(ip)
    _, rows = _hold(db, order.id)
    here = rows.get(KeptChannel.PHONE)
    if by_mail is not None and _version_now(db, order.id) != by_mail:
        raise NotFound("order_not_found", "That order was not found.")
    phone = phones.yes_for_order(db, given, language)
    if _is_the_guests_own(here, by_mail) and hears(db, here):
        assert here is not None
        if here.phone_id != phone.id:
            raise Conflict("order_on_another_phone", "The news of this order go to another phone.")
        by_mail = None  # it is theirs, and stays so
    _keep(db, order, KeptChannel.PHONE, language, now, phone_id=phone.id, by_mail_version=by_mail)


def on_this_phone(db: Session, order: Order, endpoint: str) -> bool:
    """Whether the news of this order come to the browser that asks. It alone knows its address."""
    here = of(db, order, KeptChannel.PHONE)
    if here is None or not hears(db, here):
        return False
    phone = phones.of_order(db, here)
    return phone is not None and phone.endpoint == endpoint


def not_on_phone(db: Session, order: Order, *, endpoint: str) -> None:
    """No more news of this order on this very phone. Another one keeps them, whatever link the
    page was opened with."""
    _, rows = _hold(db, order.id)
    here = rows.get(KeptChannel.PHONE)
    if here is not None and on_this_phone(db, order, endpoint):
        hear(db, here, on=False)


# -- email ----------------------------------------------------------------------------------------


def email_offered(db: Session) -> bool:
    """Not where staff give the news of orders no emails at all (P-166-1)."""
    return email_links.offered(db).on and email.parts(db).orders > 0


def _refuse_without_email(db: Session) -> None:
    if not email_offered(db):
        raise AppError(
            "email_sending_off",
            f"{BRAND} does not send email yet. Use another way.",
            status_code=403,
        )


def inbox_ref(address: str) -> bytes:
    """Whose inbox it is, for the counts and for "This is not mine": `name+anything@` is `name@`."""
    return email.address_reference(email_links.inbox_of(address))


def refused_lately(db: Session, ref: bytes, now: datetime) -> bool:
    """Whether somebody said "This is not mine" at this address a while ago, of any order."""
    refused_at = db.scalar(
        select(OrderEmailRefusal.refused_at).where(OrderEmailRefusal.email_ref == ref)
    )
    return refused_at is not None and refused_at > now - NOT_MINE_FOR


def keep_by_email(
    db: Session, order: Order, *, raw_email: str, language: str, ip: str | None,
    by_mail: int | None = None, now: datetime | None = None,
) -> None:  # fmt: skip
    """The order's link, and what becomes of it, to this address from now on. Another address
    corrects the one before, and every link that that one got ends (D-174); three different ones
    in all (D-190). The answer never says what is known about an address."""
    now = now or _now()
    _refuse_without_email(db)
    if not is_open(db, order, now):
        raise Conflict("kept_order_over", "This order has ended: nothing more is told about it.")
    address = passwords.parse_email(raw_email)
    parts, rows = _hold(db, order.id)
    there = rows.get(KeptChannel.EMAIL)
    if by_mail is not None and (there is None or there.link_version != by_mail):
        raise NotFound("tracking_link_invalid", "This link is not valid any more.")
    if there is not None and there.email == address and _heard(there):
        return  # it goes there already; a second press sends nothing
    another = there is not None and there.email != address
    went_to, ref = _went_to(there), inbox_ref(address)
    if ref not in went_to:
        if len(went_to) >= ADDRESSES_PER_ORDER:
            raise Conflict(
                "kept_email_corrected",
                "This order has gone to three email addresses already. It can go to no other one.",
            )
        went_to.append(ref)
    if by_mail is not None and another:
        raise Conflict(
            "kept_email_from_an_email",
            "The address is corrected on the page after the order, not from a link in an email.",
        )
    _count_browser(order)
    email_links.count_for_a_guest(db, "keep", address, ip)
    if not another:
        email_links.refuse_while_none_goes_out(db, EmailPurpose.ORDER, now)
    # Else the link that the wrong address got ends now, whenever the next email goes out.
    kept = _keep(
        db, order, KeptChannel.EMAIL, language, now,
        email=address, email_ref=ref, address_refs=went_to,
    )  # fmt: skip
    if kept is None:
        return
    if another:
        # What still waits was for the first address, and is not sent (`news`).
        kept.corrected_at = now
        _end_the_links(db, order, parts, {**rows, KeptChannel.EMAIL: kept}, now)
    # Whether it goes out is decided when it is sent (`refused_lately`), and said to nobody.
    tell(db, kept, LINK, None, now)


def _count_browser(order: Order) -> None:
    assert order.guest_browser_hash is not None
    try:
        ratelimit.hit(
            f"guest-keep:browser:{order.guest_browser_hash.hex()}",
            ADDRESSES_PER_BROWSER_PER_DAY,
            timedelta(days=1),
        )
    except RateLimited as exc:
        raise RateLimited(
            "email_requests_paused",
            "Too many emails were asked for from here. Please wait and try again.",
            details=exc.details,
        ) from exc


def _email_signature(kept: KeptOrder) -> str:
    return keyed_hash("kept-order-email", f"{kept.id}:{kept.email}").hex()


def end_link(kept: KeptOrder, language: str, *, not_mine: bool = False) -> str:
    """The page behind an email where one press on a button ends these emails. What stands after the "#" is never
    sent to a server on the way (D-122)."""
    token = f"{'n' if not_mine else 's'}.{kept.id.hex}.{_email_signature(kept)}"
    return f"{get_config().public_origin.rstrip('/')}/{language}/order-emails#{token}"


_END = re.compile(r"([sn])\.([0-9a-f]{32})\.([0-9a-f]{64})")


def end_by_email(
    db: Session, *, token: str, again: bool, ip: str | None, now: datetime | None = None
) -> tuple[bool, bool]:
    """One press on the page behind an email: nothing more of this order goes to this
    address; `again` takes a "stop" back. "This is not mine" stays. Returns whether emails go there
    now, and whether that can be taken back. A link to an address that was corrected since does nothing any more."""
    now = now or _now()
    found = _END.fullmatch(token)
    order_id = (
        db.scalar(select(KeptOrder.order_id).where(KeptOrder.id == uuid.UUID(found.group(2))))
        if found is not None
        else None
    )
    parts, rows = _hold(db, order_id) if order_id is not None else ([], {})
    kept = rows.get(KeptChannel.EMAIL)
    if kept is not None and kept.email is None:
        kept = None
    if found is None or kept is None or not constant_time_equal(
        found.group(3), _email_signature(kept)
    ):  # fmt: skip
        ratelimit.hit(f"kept-order:end:{ip or 'unknown'}", 60, timedelta(hours=1))
        raise NotFound("kept_link_invalid", "This link does not work any more.")
    if again:
        if kept.stop_reason != KeptStop.NOT_MINE:
            hear(db, kept, on=True, now=now)
    elif found.group(1) == "n":
        already = kept.stop_reason == KeptStop.NOT_MINE
        kept.stopped_at, kept.stop_reason = now, KeptStop.NOT_MINE.value
        db.execute(
            insert(OrderEmailRefusal)
            .values(email_ref=kept.email_ref, refused_at=now)
            .on_conflict_do_update(index_elements=["email_ref"], set_={"refused_at": now})
        )
        if not already:
            order = db.get(Order, kept.order_id)
            assert order is not None
            _end_the_links(db, order, parts, rows, now)
    elif kept.stop_reason != KeptStop.NOT_MINE:
        # Its own word and time, also after a stop in Telegram: "again" there leaves it alone.
        kept.stopped_at, kept.stop_reason = now, KeptStop.STOPPED.value
        db.flush()
    return kept.stopped_at is None, kept.stop_reason != KeptStop.NOT_MINE


# -- "I lost my order" ----------------------------------------------------------------------------


def lost(
    db: Session, *, raw_email: str, language: str, ip: str | None, bot_token: str | None,
    now: datetime | None = None,
) -> None:  # fmt: skip
    """The links of this address's open orders go there once more, in one email. The same nothing
    comes back, after the same work, whether or not there is such an order; the limits are those
    of "Forgot password?"."""
    now = now or _now()
    _refuse_without_email(db)
    if not get_bot_check(LOST_ORDER_ACTION).verify(bot_token, ip):
        raise PermissionDenied("bot_check_failed", "We could not confirm you are a person.")
    try:
        address = passwords.parse_email(raw_email)
    except AppError:
        email_links.count_for_a_guest(db, "lost", None, ip)
        raise
    email_links.count_for_a_guest(db, "lost", address, ip)
    email_links.refuse_while_none_goes_out(db, EmailPurpose.ORDER, now)
    found = [
        str(one)
        for one in db.scalars(
            select(KeptOrder.id)
            .where(KeptOrder.email == address)
            .order_by(KeptOrder.created_at.desc(), KeptOrder.id)
        )
    ]
    notifications.enqueue(
        db, TOPIC_LOST, {"kept_ids": found, "language": language, "deferred": 0,
                         "asked_at": now.isoformat()},
    )  # fmt: skip


# -- what becomes of the order ---------------------------------------------------------------------


def tell(
    db: Session, kept: KeptOrder, template: str, seller_order_id: uuid.UUID | None, now: datetime
) -> None:
    news = KeptOrderNews(
        kept_order_id=kept.id, template=template, seller_order_id=seller_order_id,
        created_at=now, updated_at=now,
    )  # fmt: skip
    db.add(news)
    db.flush()
    notifications.enqueue(
        db, TOPICS[KeptChannel(kept.channel)], {"news_id": str(news.id), "deferred": 0}
    )


def tell_whoever_keeps(
    db: Session,
    order: Order,
    template: str,
    seller_order_id: uuid.UUID | None,
    *,
    now: datetime | None = None,
) -> None:
    """In the transaction of the change: the same news as a buyer with an account gets (D-166), in
    Telegram, on the phone or by email, never in two of them. The next one only where the order is
    not kept in the one before, or when that certainly did not take it (`news`)."""
    from markx.kept.texts import TEMPLATES

    if template not in TEMPLATES and template != LEAVING:
        return
    for channel in WAYS:
        kept = of(db, order, channel)
        if kept is not None and hears(db, kept):
            tell(db, kept, template, seller_order_id, now or _now())
            return


# -- the daily clean-up ------------------------------------------------------------------------------


def forget(db: Session, now: datetime) -> int:
    """Takes the Telegram number and the address off every order that ended `FORGET_AFTER` ago, or
    whose link has been over for as long; and what was said at an address once its time is over."""
    from markx.orders.service import TRACKING_LINK_SECONDS

    last = (
        select(func.max(OrderStatusEvent.occurred_at))
        .join(SellerOrder, SellerOrder.id == OrderStatusEvent.seller_order_id)
        .where(SellerOrder.order_id == Order.id)
        .correlate(Order)
        .scalar_subquery()
    )
    over = select(Order.id).where(
        or_(
            and_(~_part_is_open(), last < now - FORGET_AFTER),  # type: ignore[operator]
            Order.created_at < now - FORGET_AFTER - timedelta(seconds=TRACKING_LINK_SECONDS),
        )
    )
    db.execute(delete(OrderEmailRefusal).where(OrderEmailRefusal.refused_at < now - NOT_MINE_FOR))
    # In the order in which the button in Telegram locks them (`hear_in_telegram`).
    due = db.scalars(
        select(KeptOrder.id)
        .where(KeptOrder.forgotten_at.is_(None), KeptOrder.order_id.in_(over))
        .order_by(KeptOrder.order_id, KeptOrder.channel.desc())
        .with_for_update()
    ).all()
    db.execute(
        update(KeptOrder)
        .where(KeptOrder.id.in_(due))
        .values(
            telegram_id=None,
            phone_id=None,
            email=None,
            email_ref=None,
            address_refs=[],
            forgotten_at=now,
        )
        .execution_options(synchronize_session=False)
    )
    return len(due)

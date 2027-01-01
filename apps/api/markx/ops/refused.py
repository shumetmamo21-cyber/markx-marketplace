"""How many people MarkX sent away, and by which rule (D-208).

A limit that refuses an honest buyer is silent: the buyer leaves and nobody hears of it. So each
refusal is counted here, once for each person, rule and day, and "Today" shows the last 24 hours to
the super administrator.

Two kinds of rules:

* **Of strangers:** a count that a whole network address, a shop or the front door shares. Nobody
  should meet one. The first time on a day MarkX tells the super administrator (`tell`).
* **The person's own:** one open order at a time for a new buyer, and the like. They are shown, and
  are no news.

**Who it was is not kept.** A row holds a keyed hash of the browser, the account or the address,
together with the day: it tells two people of one day apart, and nothing more. Rows go after
`KEPT` (`retention.prune`).
"""

from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any, Final

from fastapi import Request
from sqlalchemy import delete, exists, func, select, text
from sqlalchemy.orm import Session

from markx.accounts.models import StaffMember, StaffRole, User, UserStatus
from markx.core import cookies
from markx.core.db import get_side_engine
from markx.core.errors import AppError
from markx.core.http import client_ip
from markx.core.ids import uuid7
from markx.core.security import keyed_hash
from markx.notifications import service as notifications
from markx.notifications import staff_texts
from markx.ops.models import PersonRefused, StaffNotice, StaffNoticeKind
from markx.orders.deadlines import ADDIS_ABABA

logger = logging.getLogger("markx.ops.refused")

LATELY: Final = timedelta(hours=24)
KEPT: Final = timedelta(days=30)  # PROVISIONAL (P-208-9)
# PROVISIONAL (P-208-8): the message comes at once between these hours, Addis Ababa time. A busy evening
# lasts longer than the usual day for messages to staff (P-146-2). What happened at night comes at eight.
TOLD_FROM, TOLD_UNTIL = time(8), time(22)

# Of strangers: by the code of the refusal.
_OF_STRANGERS: Final = {
    "guest_network_limit": "orders_of_an_address",
    "guest_network_cooldown": "orders_of_an_address",
    "unconfirmed_network_limit": "orders_of_an_address",
    "registrations_paused": "accounts_of_an_address",
    "password_attempts_paused": "passwords_of_an_address",
    "email_requests_paused": "emails_of_an_address",
    "question_limit_shop": "questions_of_a_shop",
    "sign_in_busy": "sign_in_busy",
}
# The person's own.
_OWN: Final = {
    "new_buyer_too_many_open_orders": "open_orders",
    "too_many_open_orders": "open_orders",
    "browser_open_orders": "open_orders",
    "number_open_orders": "open_orders",
    "new_buyer_order_too_large": "order_too_large",
    "order_too_large": "order_too_large",
    "unconfirmed_offer_limit": "waiting_pieces",
    "unconfirmed_store_limit": "waiting_pieces",
    "cancellation_cooldown": "cancellations",
    "question_limit_person": "own_questions",
    "question_limit_product": "own_questions",
}
# A plain `rate_limited`, by what was counted (the beginning of the counter's name).
_COUNTERS: Final = {
    "search:ip:": "looking",
    "suggest:ip:": "looking",
    "product_request:ip:": "wishes_of_an_address",
    "report:ip:": "reports_of_an_address",
    "telegram:sign-in:ip:": "sign_ins_of_an_address",
    "google:sign-in:ip:": "sign_ins_of_an_address",
    "phones:ip:": "phones_of_an_address",
    "number-proof:ip:": "orders_of_an_address",
}
DOOR: Final = "front_door"
STRANGERS: Final = frozenset({*_OF_STRANGERS.values(), *_COUNTERS.values(), DOOR})
RULES: Final = STRANGERS | frozenset(_OWN.values())


def rule_of(why: AppError) -> str | None:
    """The rule behind a refusal; None where it is none that is counted."""
    known = _OF_STRANGERS.get(why.code) or _OWN.get(why.code)
    if known is not None:
        return known
    counter = str(getattr(why, "bucket", ""))
    return next((rule for begins, rule in _COUNTERS.items() if counter.startswith(begins)), None)


def _who(request: Request, day: str) -> bytes:
    """The browser where it has a cookie, else the account, the cart, or the address with the kind of
    browser: as near to one person as can be."""
    for cookie in ("browser", "session", "cart"):
        value = cookies.read(request, cookie)
        if value:
            return keyed_hash("person-refused", day, cookie, value)
    agent = request.headers.get("user-agent", "")[:200]
    return keyed_hash("person-refused", day, client_ip(request) or "unknown", agent)


_AGAIN = text(
    "update people_refused set times = times + 1, last_at = :now"
    " where day = :day and rule = :rule and who = :who"
)
_COUNT = text(
    "insert into people_refused (day, rule, who, times, first_at, last_at)"
    " values (:day, :rule, :who, 1, :now, :now) on conflict (day, rule, who)"
    " do update set times = people_refused.times + 1, last_at = :now"
)
# How many new people one address has brought for one rule in this hour, in the same table.
_ONE_MORE_NEW = text(
    "insert into people_refused (day, rule, who, times, first_at, last_at)"
    " values (:day, :new, :hour, 1, :now, :now) on conflict (day, rule, who)"
    " do update set times = people_refused.times + 1, last_at = :now returning times"
)
NEW: Final = "new:"
# PROVISIONAL (P-208-11): so many different people of one network address are told apart for one rule in
# an hour. A cookie costs nothing to invent: whoever comes after them counts as one more, all together.
NEW_PEOPLE_PER_ADDRESS_PER_HOUR: Final = 300


def note(request: Request, why: AppError) -> None:
    rule = rule_of(why)
    if rule is not None:
        count(request, rule)


def count(request: Request, rule: str) -> None:
    """In a transaction of its own: that of the request is undone. It never stands in the way."""
    now = datetime.now(UTC)
    day = now.astimezone(ADDIS_ABABA).date()
    today = day.isoformat()
    ip = client_ip(request) or "unknown"
    row = {"day": day, "rule": rule, "who": _who(request, today), "now": now}
    try:
        with get_side_engine().begin() as connection:
            if connection.execute(_AGAIN, row).rowcount:
                return
            hour = keyed_hash("new-people-refused", today, str(now.hour), rule, ip)
            new = {"day": day, "new": f"{NEW}{rule}", "hour": hour, "now": now}
            if (
                connection.execute(_ONE_MORE_NEW, new).scalar_one()
                > NEW_PEOPLE_PER_ADDRESS_PER_HOUR
            ):
                row["who"] = keyed_hash("person-refused", today, "address", ip)
            connection.execute(_COUNT, row)
    except Exception:
        logger.exception("somebody who was refused could not be counted", extra={"rule": rule})


@dataclass(frozen=True, slots=True)
class Refused:
    rule: str
    people: int
    of_strangers: bool


@dataclass(frozen=True, slots=True)
class Lately:
    people: int
    # Of them, whom a rule of strangers met.
    because_of_strangers: int
    rules: tuple[Refused, ...]


def lately(db: Session, now: datetime) -> Lately:
    """The last 24 hours, the rules of strangers first. Somebody who came on both sides of midnight is
    two people here: nobody is followed from one day to the next."""
    rows = db.execute(
        select(PersonRefused.rule, PersonRefused.who).where(
            PersonRefused.last_at > now - LATELY, PersonRefused.rule.not_like(f"{NEW}%")
        )
    ).all()
    by_rule: dict[str, set[bytes]] = defaultdict(set)
    for rule, who in rows:
        by_rule[rule].add(who)
    rules = [Refused(rule, len(people), rule in STRANGERS) for rule, people in by_rule.items()]
    rules.sort(key=lambda one: (not one.of_strangers, -one.people, one.rule))
    strangers = {who for rule, who in rows if rule in STRANGERS}
    return Lately(len({who for _, who in rows}), len(strangers), tuple(rules))


# -- the message ------------------------------------------------------------------------------------


def may_tell(now: datetime) -> bool:
    return TOLD_FROM <= now.astimezone(ADDIS_ABABA).time() < TOLD_UNTIL


def tell(db: Session, now: datetime) -> list[tuple[User, uuid.UUID]]:
    """Whom it told, and with which message (`staff_news.tell_of_refused`): the first time on a day that somebody was refused
    because of strangers, each super administrator hears of it. What was told is not told again on the
    next morning."""
    if not may_tell(now):
        return []
    newest = db.scalar(
        select(func.max(PersonRefused.last_at)).where(
            PersonRefused.rule.in_(sorted(STRANGERS)), PersonRefused.last_at > now - LATELY
        )
    )
    if newest is None:
        return []
    today = now.astimezone(ADDIS_ABABA).date()
    told: list[tuple[User, uuid.UUID]] = []
    for user in db.scalars(
        select(User)
        .join(StaffMember, StaffMember.user_id == User.id)
        .where(
            StaffMember.is_active, StaffMember.role == StaffRole.SUPER_ADMIN,
            User.status == UserStatus.ACTIVE, StaffMember.created_at < newest,
            ~exists().where(
                StaffNotice.user_id == User.id,
                StaffNotice.kind == StaffNoticeKind.PEOPLE_REFUSED,
                (StaffNotice.day == today) | (StaffNotice.created_at >= newest),
            ),
        )
        .order_by(User.id)
    ).all():  # fmt: skip
        notice = StaffNotice(
            id=uuid7(), user_id=user.id, kind=StaffNoticeKind.PEOPLE_REFUSED.value, day=today,
            lists=0, created_at=now,
        )  # fmt: skip
        db.add(notice)
        db.flush()
        notifications.notify(
            db, user.id, staff_texts.PEOPLE_REFUSED,
            {"notice_id": str(notice.id), "count": lately(db, now).because_of_strangers},
        )  # fmt: skip
        told.append((user, notice.id))
    return told


def said(db: Session, now: datetime) -> dict[str, Any] | None:
    """What the message says at the moment of sending."""
    found = lately(db, now)
    rules = [
        {"rule": one.rule, "count": one.people} for one in found.rules if one.of_strangers
    ]  # fmt: skip
    return {"people": found.because_of_strangers, "rules": rules} if rules else None


def forget(db: Session, now: datetime) -> int:
    gone = db.execute(delete(PersonRefused).where(PersonRefused.last_at < now - KEPT))
    return int(getattr(gone, "rowcount", 0) or 0)

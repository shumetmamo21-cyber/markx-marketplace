"""Everybody with an account is told once of a new version of the terms for buyers and of the
privacy notice (D-155): in MarkX's own messages, from which day it holds and where it is.

PROVISIONAL (P-155-1): nobody has to accept it, no order waits for it, and nothing goes to
Telegram, by email or by SMS.

The scheduled job `rules.tell_everybody` goes through the accounts in the order they were
made. What it wrote and how far it came are one transaction, so nobody is told twice and
nobody is left out when the worker stops in between. Whoever registers after a version was
published and before its day was shown the version before it, so they are told as well: the
job goes on until that day has begun.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from markx.accounts.models import User, UserStatus
from markx.core.ids import first_uuid7_of, uuid7
from markx.notifications.models import Notification
from markx.rules import service
from markx.rules.models import AcceptedHow, RuleAcceptance, RuleTelling, RuleText

# How many accounts one run goes through, for each text. It runs every minute.
AT_ONCE = 1000
# An account whose registration may still be on its way has to wait: its id is given before
# its row can be seen, and the next run must not begin behind it.
SETTLED = timedelta(minutes=2)

TEMPLATES = {kind.value: f"rules.{kind.value}" for kind in service.FOR_A_PERSON}


def _until(text: RuleText) -> datetime:
    """Accounts made after this moment were shown this version. A little later than its day
    begins or than it was published: whoever registered in that very moment may have been
    shown the one before it, and whoever was shown this one has accepted it."""
    day_begins = datetime.combine(text.holds_from, time.min, service.ADDIS_ABABA)
    return max(text.created_at, day_begins.astimezone(UTC)) + SETTLED


def tell_everybody(db: Session, now: datetime) -> int:
    """Returns how many were told in this run."""
    return sum(_tell(db, kind, now) for kind in TEMPLATES)


def _tell(db: Session, kind: str, now: datetime) -> int:
    # The one that holds and those that wait for their day; not one that is over or that a
    # newer one replaced before its day.
    every = service.versions(db, kind)
    state = service.states(every, service.today())
    told = 0
    for text in reversed(every):
        if state[text.version] not in ("holds", "coming"):
            continue
        row = db.get(RuleTelling, text.id)
        if row is None:
            row = RuleTelling(rule_text_id=text.id, told=0)
            db.add(row)
        if row.finished_at is None:
            told += _go_on(db, text, row, now)
    return told


def _go_on(db: Session, text: RuleText, row: RuleTelling, now: datetime) -> int:
    until, settled = _until(text), now - SETTLED
    query = (
        select(User.id, User.status, RuleAcceptance.id.label("accepted"))
        .where(User.created_at < until, User.id < first_uuid7_of(settled))
        .outerjoin(
            RuleAcceptance,
            (RuleAcceptance.user_id == User.id)
            & (RuleAcceptance.how == AcceptedHow.REGISTERED)
            & (RuleAcceptance.kind == text.kind)
            & (RuleAcceptance.version == text.version),
        )
        .order_by(User.id)
        .limit(AT_ONCE)
    )
    if row.up_to_user_id is not None:
        query = query.where(User.id > row.up_to_user_id)
    people = db.execute(query).all()
    told = [one.id for one in people if one.status == UserStatus.ACTIVE and one.accepted is None]
    if told:
        params = {"version": text.version, "holds_from": text.holds_from.isoformat()}
        # Written by itself, without `notifications.notify`: that would send it on to Telegram.
        db.execute(
            insert(Notification),
            [
                {
                    "id": uuid7(), "user_id": user_id, "channel": "in_app",
                    "template": TEMPLATES[text.kind], "params": params,
                }
                for user_id in told
            ],
        )  # fmt: skip
    if people:
        row.up_to_user_id = people[-1].id
        row.told += len(told)
    if len(people) < AT_ONCE and until < settled - SETTLED:
        row.finished_at = now
    db.flush()
    return len(told)

"""How far MarkX is from its first real customers (the blueprint, Part One, section 7.1; D-162):
the twelve marks of the gate, for the super administrator.

A mark is made of **facts**, which MarkX reads itself at this moment and nobody can tick, and
of **words**, what only the founder can know and says: with a short note, their name and the day,
and it can be taken back. A mark is

* `not_done` when a fact says no,
* `not_known` when no fact says no, but something was not said, or MarkX cannot tell,
* `done` when every fact says yes and everything was said.

Only yes, no, numbers and days are given out: never a setting's value, a chat's number, an
address or a name of anybody but whoever said something here.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Literal
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from markx.accounts.models import StaffMember, StaffRole, User, UserStatus
from markx.admin import goals
from markx.admin.models import LaunchWord
from markx.amharic import service as amharic
from markx.audit.service import Actor, record_by
from markx.backup.models import BackupRun
from markx.core.addresses import own_name
from markx.core.config import get_config
from markx.core.errors import Conflict, ValidationFailed
from markx.core.ids import uuid7
from markx.delivery.models import ADDIS_ABABA_TOWN, DeliveryArea, DeliveryZone
from markx.notifications import genuine
from markx.notifications.models import Outbox
from markx.ops import service as ops
from markx.ops.models import OpsAlert
from markx.orders.deadlines import ADDIS_ABABA
from markx.rules import service as rules
from markx.rules.models import KINDS
from markx.worker.outbox import DIED

State = Literal["done", "not_done", "not_known"]
# What only the founder can say, by its key, and the mark it belongs to.
WORDS: dict[str, int] = {
    "legal": 1,
    "lawyer": 3,
    "secrets": 4,
    "key": 5,
    "monitor": 6,
    "devices": 8,
    "test_data": 10,
    "wanted": 11,
}
NOTE_LENGTH = 300
# Something long without a space, with letters and digits: a key, a token, a password; or a
# long number, as of a phone or a chat, also with spaces or hyphens in it. Nobody needs one
# here. It helps against a slip; it is no guard against somebody who wants to write one.
_GAP = r"[\s.()/-]*"
_LOOKS_SECRET = re.compile(
    r"(?=\S*[0-9])(?=\S*[A-Za-z])\S{20,}|[0-9]{7,}"
    rf"|\+{_GAP}[0-9](?:{_GAP}[0-9]){{7,}}"  # a number with its country
    rf"|(?<![0-9])(?:00{_GAP}251|251|0){_GAP}[79](?:{_GAP}[0-9]){{8}}(?![0-9])"  # one of Ethiopia
    rf"|-\s?100(?:{_GAP}[0-9]){{8,}}"  # a group in Telegram
)
# A day is no number of anybody: it is taken out before the note is looked at.
_DAY = re.compile(r"(?<![0-9])[0-9]{1,2}[./-][0-9]{1,2}[./-][0-9]{4}(?![0-9])")
# What a person does not see: control characters, the ends of lines, letters without a width.
_UNSEEN = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028\u2029\u2060\ufeff]")


@dataclass(frozen=True, slots=True)
class Fact:
    """What MarkX reads itself. `yes`: None when it cannot tell."""

    key: str
    yes: bool | None
    have: int | None = None
    of: int | None = None
    day: date | None = None
    # Which of several are missing: the kinds of the rules by their keys, lines at the domain as
    # they have to be written there.
    missing: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Said:
    key: str
    note: str | None = None
    by: str | None = None
    at: datetime | None = None


@dataclass(frozen=True, slots=True)
class Mark:
    number: int
    state: State
    facts: list[Fact] = field(default_factory=list)
    said: list[Said] = field(default_factory=list)
    # What is missing first: a fact's or a word's key. None when the mark is done.
    next: str | None = None


# -- what MarkX knows --------------------------------------------------------------------------


def _domain(_: Session) -> list[Fact]:
    config = get_config()
    host = urlsplit(config.public_origin).hostname
    # MarkX sends, and from its own name, not from a mailbox somewhere else.
    facts = [Fact("domain", own_name(host)), Fact("own_email", bool(genuine.sender_domain(config)))]
    # D-197: whether everybody can see that these emails are genuine, and which line is missing.
    seen = genuine.now()
    if seen is not None:
        facts.append(Fact("genuine", seen.yes, missing=seen.missing))
    facts.append(Fact("google_sign_in", config.google_on))
    # The last one: the word is said when everything else is ready.
    facts.append(Fact("search_engines", own_name(host) and config.search_engines == "allow"))
    return facts


def _rules(db: Session) -> list[Fact]:
    there = {row.kind for row in rules.published(db)}
    missing = tuple(kind for kind in KINDS if kind not in there)
    return [Fact("rules", not missing, len(there), len(KINDS), missing=missing)]


def _restore(db: Session) -> list[Fact]:
    """The newest test restore that passed on another machine than the server."""
    passed = db.scalar(
        select(BackupRun.finished_at)
        .where(
            BackupRun.kind == "drill",
            BackupRun.status == "succeeded",
            BackupRun.details["offsite_report"].astext == "true",
            BackupRun.finished_at.is_not(None),
        )
        .order_by(BackupRun.finished_at.desc())
        .limit(1)
    )
    return [Fact("restore", passed is not None, day=_day(passed) if passed else None)]


def _day(moment: datetime) -> date:
    return moment.astimezone(ADDIS_ABABA).date()


def _watch(db: Session) -> list[Fact]:
    config = get_config()
    alarms: bool | None = bool(config.telegram_bot_token and config.alert_telegram_chat_id)
    took = db.scalar(select(func.max(OpsAlert.telegram_took_it_at))) if alarms else None
    if alarms:
        # The newest alarm that was tried and did not get through, or not yet.
        stuck = db.scalar(
            select(func.max(Outbox.created_at)).where(
                Outbox.topic == ops.TOPIC_ALERT,
                (Outbox.status == "failed")
                # One that is being sent at this moment says nothing yet: the worker writes
                # `DIED` when it takes a row, and what went wrong afterwards.
                | ((Outbox.status == "pending") & (Outbox.last_error != DIED)),
            )
        )
        if stuck is not None and (took is None or took < stuck):
            alarms = False
        elif took is None:
            # Set up, and MarkX has noted none that arrived: nobody knows whether they do.
            alarms = None
    admins = db.scalar(
        select(func.count())
        .select_from(StaffMember)
        .join(User, User.id == StaffMember.user_id)
        .where(
            StaffMember.role == StaffRole.SUPER_ADMIN.value,
            StaffMember.is_active,
            User.status == UserStatus.ACTIVE.value,
        )
    )
    return [
        Fact("alarms", alarms, day=_day(took) if took else None),
        Fact("person_check", config.bot_check_provider == "turnstile"),
        Fact("second_admin", (admins or 0) >= 2, have=admins or 0),
    ]


def _amharic(db: Session) -> list[Fact]:
    now = amharic.progress(db)
    texts = sum(len(one.texts) for one in now.chapters)
    read = sum(now.read(one) for one in now.chapters)
    waiting = len(amharic.corrections(db, "waiting"))
    taken = len(amharic.corrections(db, "taken"))
    return [
        Fact("read", read >= texts, read, texts),
        Fact("corrections", not waiting, have=waiting),
        Fact("corrections_in", not taken, have=taken),
    ]


def _audit(_: Session) -> list[Fact]:
    # M1, M5 and L4 of the audit of 19 November 2026 are closed in the code itself: D-134.
    return [Fact("audit", True)]


def _addis_ababa(db: Session) -> Fact:
    """Whether a buyer there finds the own neighbourhood: staff enter them (D-180, D-207)."""
    there = db.scalar(
        select(func.count())
        .select_from(DeliveryArea)
        .join(DeliveryZone, DeliveryZone.id == DeliveryArea.zone_id)
        .where(
            DeliveryZone.town_id == ADDIS_ABABA_TOWN, DeliveryZone.is_active, DeliveryArea.is_active
        )
    )
    return Fact("neighbourhoods", bool(there), have=there or 0)


def _goal(db: Session) -> dict[int, list[Fact]]:
    """The marks 11 and 12, which one count through all offers and orders answers (D-193)."""
    goal = goals.first_goal(db)

    orders = goal.orders
    return {
        11: [
            Fact(key, one.have >= one.of, one.have, one.of)
            for key, one in (("shops", goal.shops), ("products", goal.products))
        ]
        + [_addis_ababa(db)],
        12: [Fact("orders", orders.have >= orders.of, orders.have, orders.of)],
    }


_FACTS: dict[int, Callable[[Session], list[Fact]]] = {
    2: _domain, 3: _rules, 5: _restore, 6: _watch, 7: _amharic, 9: _audit,
}  # fmt: skip


# -- the twelve marks --------------------------------------------------------------------------


def _open_words(db: Session) -> dict[str, tuple[LaunchWord, str | None]]:
    rows = db.execute(
        select(LaunchWord, User.name)
        .join(User, User.id == LaunchWord.said_by_user_id)
        .where(LaunchWord.taken_back_at.is_(None))
    )
    return {word.item: (word, name) for word, name in rows}


def marks(db: Session) -> list[Mark]:
    words = _open_words(db)
    goal = _goal(db)
    out = []
    for number in range(1, 13):
        facts = _FACTS[number](db) if number in _FACTS else goal.get(number, [])
        said = [_said(key, words.get(key)) for key, mark in WORDS.items() if mark == number]
        no = next((one.key for one in facts if one.yes is False), None)
        open_ = next(
            (one.key for one in facts if one.yes is None), None
        ) or next((one.key for one in said if one.at is None), None)  # fmt: skip
        state: State = "not_done" if no else "not_known" if open_ else "done"
        out.append(Mark(number, state, facts, said, no or open_))
    return out


def _said(key: str, found: tuple[LaunchWord, str | None] | None) -> Said:
    if found is None:
        return Said(key)
    word, name = found
    return Said(key, word.note, name or "–", word.said_at)


# -- what the founder says ---------------------------------------------------------------------


def _note(note: str) -> str:
    note = " ".join(_UNSEEN.sub(" ", note).split())
    if not note:
        raise ValidationFailed("launch_note_missing", "Write a short note.")
    if _LOOKS_SECRET.search(_DAY.sub("day", note)):
        raise ValidationFailed(
            "launch_note_secret", "This looks like a password, a key or a number of somebody."
        )
    return note


def _lock(db: Session, item: str) -> LaunchWord | None:
    """One at a time for each of them; then what stands there now."""
    db.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"launch:{item}"))))
    return db.scalar(
        select(LaunchWord).where(LaunchWord.item == item, LaunchWord.taken_back_at.is_(None))
    )


def say(db: Session, actor: Actor, item: str, note: str) -> None:
    note = _note(note)
    assert actor.user_id is not None
    there = _lock(db, item)
    if there is not None:
        if there.note == note and there.said_by_user_id == actor.user_id:
            return  # sent once more, because the answer was lost
        raise Conflict("launch_said_already", "This was said already. Take it back first.")
    db.add(
        LaunchWord(
            id=uuid7(),
            item=item,
            note=note,
            said_by_user_id=actor.user_id,
            said_at=datetime.now(UTC),
        )
    )
    db.flush()
    record_by(db, actor, "launch.said", "launch_mark", item, after={"note": note})


def take_back(db: Session, actor: Actor, item: str, at: datetime) -> None:
    """`at`: when what they read was said. Something newer is not taken back unseen."""
    there = _lock(db, item)
    if there is None:
        return  # taken back before
    if there.said_at != at:
        raise Conflict("launch_changed", "Something else was said meanwhile.")
    there.taken_back_at, there.taken_back_by_user_id = datetime.now(UTC), actor.user_id
    db.flush()
    record_by(db, actor, "launch.taken_back", "launch_mark", item, before={"note": there.note})

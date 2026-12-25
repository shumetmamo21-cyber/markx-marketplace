"""Somebody reads all the Amharic, and the founder decides about each correction (D-157).

A reader is a member of staff in the staff area, or somebody without an account who holds a
**link** that the super administrator made. The link opens these texts and nothing else: its
token is exchanged once for a cookie that a browser sends to `/api/v1/reading` only, and no
other route of MarkX looks at it. It works until it is ended, and at most `LINK_WORKS`.

What a reader says is a new row, and changes nothing on MarkX. A correction waits for the
super administrator: "Take it" or "Leave it". What was taken is printed on the server
(`python -m markx.amharic.taken`) and put into the repository with `scripts/take_amharic.py`
(docs/runbooks/amharic-corrections.md); it is on MarkX with a later version.
"""

from __future__ import annotations

import re
import secrets
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import Select, func, select, update
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from markx.accounts.models import User
from markx.amharic import texts
from markx.amharic.models import AmharicReaderLink, AmharicReading
from markx.amharic.texts import AmharicText, Chapter, brackets
from markx.audit.service import Actor, record_by
from markx.core import ratelimit
from markx.core.config import get_config
from markx.core.errors import Conflict, NotAuthenticated, NotFound, ValidationFailed
from markx.core.ids import uuid7
from markx.core.security import keyed_hash

COOKIE = "markx_reading"
COOKIE_PATH = "/api/v1/reading"
PAGE = "reading"
# PROVISIONAL (P-157-1): how long a reader's link works at most.
LINK_WORKS = timedelta(days=60)
# A person reads some hundred texts in an hour.
SAID_IN_AN_HOUR = 1500
LANGUAGES = ("am", "en")

_UNSEEN = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\u2028\u2029\u200e\u200f\u202a-\u202e\ufeff]")

Decision = Literal["taken", "left"]
State = Literal["waiting", "taken", "left"]


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class Reader:
    """Who reads: by a link, or as a member of staff."""

    link: AmharicReaderLink | None = None
    user: User | None = None


# -- links ---------------------------------------------------------------------------------


def _hash(token: str) -> bytes:
    return keyed_hash("amharic-reader-link", token)


def link_ended() -> NotAuthenticated:
    """One answer for every link that opens nothing, whatever the reason."""
    return NotAuthenticated("reading_link_ended", "This link does not work any more.")


def make_link(
    db: Session, actor: Actor, *, name: str, language: str
) -> tuple[AmharicReaderLink, str]:
    assert actor.user_id is not None
    now, token = _now(), secrets.token_hex(32)
    link = AmharicReaderLink(
        id=uuid7(), name=name, token_hash=_hash(token), made_by_user_id=actor.user_id,
        created_at=now, expires_at=now + LINK_WORKS,
    )  # fmt: skip
    db.add(link)
    db.flush()
    record_by(
        db, actor, "amharic.link_made", "amharic_reader_link", link.id,
        after={"expires_at": link.expires_at.isoformat()},
    )  # fmt: skip
    language = language if language in LANGUAGES else "am"
    return link, f"{get_config().public_origin.rstrip('/')}/{language}/{PAGE}#{token}"


def links(db: Session) -> list[AmharicReaderLink]:
    return list(db.scalars(select(AmharicReaderLink).order_by(AmharicReaderLink.created_at.desc())))


def works(link: AmharicReaderLink) -> bool:
    return link.ended_at is None and link.expires_at > _now()


def end_link(db: Session, actor: Actor, link_id: uuid.UUID) -> None:
    link = db.scalar(
        select(AmharicReaderLink).where(AmharicReaderLink.id == link_id).with_for_update()
    )
    if link is None:
        raise NotFound("reading_link_not_found", "This link was not found.")
    if link.ended_at is None:
        link.ended_at = _now()
        record_by(db, actor, "amharic.link_ended", "amharic_reader_link", link.id)


def by_token(db: Session, token: str | None) -> AmharicReaderLink:
    if not token or len(token) > 100:
        raise link_ended()
    link = db.scalar(select(AmharicReaderLink).where(AmharicReaderLink.token_hash == _hash(token)))
    if link is None or not works(link):
        raise link_ended()
    return link


def open_link(db: Session, token: str, ip: str | None) -> AmharicReaderLink:
    ratelimit.hit(f"reading-link:{ip or 'unknown'}", 60, timedelta(minutes=15))
    link = by_token(db, token)
    link.last_opened_at = _now()
    return link


# -- reading -------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Progress:
    chapters: list[Chapter]
    # The newest word about each text that has one.
    said: dict[str, AmharicReading]

    def read(self, chapter: Chapter) -> int:
        return sum(one.hash in self.said for one in chapter.texts)


def progress(db: Session) -> Progress:
    newest = db.scalars(
        select(AmharicReading)
        .ext(distinct_on(AmharicReading.text_hash))
        .order_by(
            AmharicReading.text_hash, AmharicReading.created_at.desc(), AmharicReading.id.desc()
        )
    )
    over = _finished(db)
    said = {one.text_hash: one for one in newest if not _is_over(one, over)}
    return Progress(texts.chapters(texts.every_text(db)), said)


def _finished(db: Session) -> dict[str, datetime]:
    """Since when a taken correction of a text is on MarkX: what was said of that text before
    is over, and counts no more should the older words ever come back."""
    rows = db.execute(
        select(AmharicReading.text_hash, func.max(AmharicReading.live_since))
        .where(AmharicReading.live_since.is_not(None))
        .group_by(AmharicReading.text_hash)
    )
    return {text_hash: since for text_hash, since in rows if since is not None}


def _is_over(one: AmharicReading, finished: dict[str, datetime]) -> bool:
    return one.text_hash in finished and one.created_at <= finished[one.text_hash]


def note_live(db: Session, now: datetime) -> int:
    """The daily job (`ops/retention.py`), and before the list is printed or decided upon: a
    taken correction whose text MarkX has now is finished."""
    current = {one.hash for one in texts.every_text(db)}
    rows = db.scalars(
        select(AmharicReading)
        .where(AmharicReading.decision == "taken", AmharicReading.live_since.is_(None))
        .with_for_update()
    ).all()
    live = [one for one in rows if one.better_hash in current and one.text_hash not in current]
    for one in live:
        one.live_since = now
    db.flush()
    return len(live)


def _text(db: Session, text_hash: str) -> AmharicText:
    """A text that a newer version has changed is not there any more."""
    found = next((one for one in texts.every_text(db) if one.hash == text_hash), None)
    if found is None:
        raise Conflict("reading_text_changed", "This text was changed. Open the chapter again.")
    return found


def _checked(text: AmharicText, better: str) -> str:
    # A sign that nobody sees, such as a tab, is a space.
    better = _UNSEEN.sub(" ", better.replace("\r\n", "\n")).strip()
    if not texts.LETTER.search(better):
        raise ValidationFailed("reading_not_amharic", "Write the better text in Amharic letters.")
    if better == text.am:
        raise ValidationFailed("reading_same", "This is the same text.")
    if brackets(better) != brackets(text.am) or _loose(better) != _loose(text.am):
        raise ValidationFailed(
            "reading_brackets", "What stands in curly brackets must stay as it is.",
            details={"brackets": sorted(brackets(text.am))},
        )  # fmt: skip
    if "\n" in better and "\n" not in text.am:
        better = " ".join(better.split())
    return better


def _loose(text: str) -> int:
    """Curly brackets that belong to nothing that MarkX fills in."""
    for one in brackets(text):
        text = text.replace(one, "")
    return text.count("{") + text.count("}")


def say(
    db: Session, reader: Reader, text_hash: str, *, verdict: Literal["right", "better"],
    better: str | None,
) -> AmharicReading:  # fmt: skip
    who = reader.link.id if reader.link else reader.user.id if reader.user else None
    ratelimit.hit(f"reading-said:{who}", SAID_IN_AN_HOUR, timedelta(hours=1))
    text = _text(db, text_hash)
    words = _checked(text, better or "") if verdict == "better" else None
    if reader.link is not None:
        # Whoever ends the link waits for this, or this for them.
        db.refresh(reader.link, with_for_update={"read": True})
        if not works(reader.link):
            raise link_ended()
    before = db.scalar(_of_reader(reader).where(AmharicReading.text_hash == text_hash).limit(1))
    if (
        before is not None
        and (before.verdict, before.better) == (verdict, words)
        and not _is_over(before, _finished(db))
    ):
        return before  # sent once more, because the answer was lost
    said = AmharicReading(
        id=uuid7(), text_hash=text_hash, verdict=verdict, better=words, created_at=_now(),
        better_hash=texts.text_hash(words, text.en) if words is not None else None,
        link_id=reader.link.id if reader.link else None,
        user_id=reader.user.id if reader.user else None,
    )  # fmt: skip
    db.add(said)
    db.flush()
    return said


def _of_reader(reader: Reader) -> Select[AmharicReading]:
    mine = (
        AmharicReading.link_id == reader.link.id
        if reader.link
        else AmharicReading.user_id == (reader.user.id if reader.user else None)
    )
    return (
        select(AmharicReading)
        .where(mine)
        .order_by(AmharicReading.created_at.desc(), AmharicReading.id.desc())
    )


# -- the founder decides -------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Correction:
    text: AmharicText
    reading: AmharicReading
    who: str


def corrections(db: Session, state: State) -> list[Correction]:
    """Those about a text that MarkX still has. Of one reader's words about a text only the
    newest waits; another reader's correction of it waits beside it."""
    current = {one.hash: (number, one) for number, one in enumerate(texts.every_text(db))}
    query = select(AmharicReading)
    if state == "waiting":
        newest = (
            select(AmharicReading.id)
            .ext(distinct_on(AmharicReading.text_hash, AmharicReading.link_id, AmharicReading.user_id))
            .order_by(
                AmharicReading.text_hash, AmharicReading.link_id, AmharicReading.user_id,
                AmharicReading.created_at.desc(), AmharicReading.id.desc(),
            )
        )  # fmt: skip
        query = query.where(
            AmharicReading.id.in_(newest), AmharicReading.verdict == "better",
            AmharicReading.decision.is_(None),
        )  # fmt: skip
    else:
        query = query.where(AmharicReading.decision == state)
    over = _finished(db)
    rows = [
        one
        for one in db.scalars(query)
        if one.text_hash in current and one.live_since is None and not _is_over(one, over)
    ]
    names = _names(db, rows)
    rows.sort(key=lambda one: (current[one.text_hash][0], one.created_at, one.id))
    return [Correction(current[one.text_hash][1], one, names[one.id]) for one in rows]


def _names(db: Session, rows: Sequence[AmharicReading]) -> dict[uuid.UUID, str]:
    links_ = {one.link_id for one in rows if one.link_id}
    users = {one.user_id for one in rows if one.user_id}
    by_id: dict[uuid.UUID, str | None] = {}
    for link_id, name in db.execute(
        select(AmharicReaderLink.id, AmharicReaderLink.name).where(AmharicReaderLink.id.in_(links_))
    ):
        by_id[link_id] = name
    for user_id, called in db.execute(select(User.id, User.name).where(User.id.in_(users))):
        by_id[user_id] = called
    out = {}
    for one in rows:
        who = one.link_id or one.user_id
        assert who is not None
        out[one.id] = by_id.get(who) or "–"
    return out


def decide(db: Session, actor: Actor, reading_id: uuid.UUID, decision: Decision) -> None:
    """The decision can be changed until a version of MarkX has the text. Of the corrections
    of one text one is taken: whoever takes another leaves that one."""
    reading = db.get(AmharicReading, reading_id)
    if reading is None or reading.verdict != "better":
        raise NotFound("reading_correction_gone", "This correction was not found.")
    # Everybody who decides about this text waits here for the one before.
    db.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"amharic:{reading.text_hash}"))))
    db.refresh(reading)
    over = _is_over(reading, _finished(db))
    text = next((one for one in texts.every_text(db) if one.hash == reading.text_hash), None)
    waiting = {one.reading.id for one in corrections(db, "waiting")}
    if text is None or over or (reading.decision is None and reading.id not in waiting):
        raise Conflict(
            "reading_correction_gone", "Another correction came in, or the text changed."
        )
    if reading.decision == decision:
        return
    now = _now()
    if decision == "taken":
        db.execute(
            update(AmharicReading)
            .where(
                AmharicReading.text_hash == reading.text_hash,
                AmharicReading.decision == "taken",
                AmharicReading.live_since.is_(None),
            )
            .values(decision="left", decided_at=now, decided_by_user_id=actor.user_id)
        )
    before = reading.decision
    reading.decision, reading.decided_at = decision, now
    reading.decided_by_user_id = actor.user_id
    db.flush()
    record_by(
        db, actor, f"amharic.correction_{decision}", "amharic_reading", reading.id,
        before={"decision": before, "am": text.am}, after={"am": reading.better},
    )  # fmt: skip

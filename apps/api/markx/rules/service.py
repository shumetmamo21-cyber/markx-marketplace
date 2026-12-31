"""Writing, publishing, reading and accepting the rules of MarkX (D-153).

**Nothing is published by itself.** Until the super administrator presses
"Publish" there is no page, no link and no question anywhere: `in_force` and
`published` are empty, and every place that asks them does nothing.

**A version** has a number and the day from which it holds (Addis Ababa). The one
that holds is the newest whose day has come. A version is never changed, but a newer one
can take its place before its day has come: then the older one never holds (`states`).

**The first drafts** lie in `drafts/`, one file for each text and language, written
only from what MarkX does. They are shown to staff until somebody saves a draft. Where
a law or a choice of the founder's is missing they have a gap, "[FOR THE LAWYER: …]"
(Amharic "[ለጠበቃው፦ …]"), and a text with a gap in it cannot be published.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from markx.accounts.models import User
from markx.audit.service import Actor, record_by
from markx.core.brand import BRAND, EARLIER, named, renamed
from markx.core.errors import Conflict, NotFound, ValidationFailed
from markx.core.ethiopic import written_in
from markx.core.ids import uuid7
from markx.rules.models import (
    KINDS,
    AcceptedHow,
    RuleAcceptance,
    RuleDraft,
    RuleKind,
    RuleText,
)

ADDIS_ABABA = ZoneInfo("Africa/Addis_Ababa")
FIRST_DRAFTS = Path(__file__).parent / "drafts"
# A gap for the lawyer, in either language, however it is written: whatever speaks of the
# lawyer between brackets, and the words themselves without them. As `lib/rule-text.ts`.
GAP = re.compile(
    r"\[[^\]\n]*(?:[Ll][Aa][Ww][Yy][Ee][Rr]|ጠበቃ)[^\]\n]*\]?"
    r"|\bFOR (?:THE|A) LAWYER\b|ለጠበቃው?\s*[፦:]"
)
# PROVISIONAL (P-153-3): how far ahead the day of a version may be. A slip in the year
# must not publish something for ten years on.
FURTHEST_DAY = timedelta(days=366)
# What a person who registers reads, and what a shop accepts.
FOR_A_PERSON = (RuleKind.BUYERS, RuleKind.PRIVACY)
FOR_A_SHOP = RuleKind.SHOPS

RuleState = Literal["holds", "coming", "held", "replaced"]


def today() -> date:
    return datetime.now(UTC).astimezone(ADDIS_ABABA).date()


def _day(moment: datetime) -> date:
    return moment.astimezone(ADDIS_ABABA).date()


# -- what is published ---------------------------------------------------------------------


def versions(db: Session, kind: str) -> list[RuleText]:
    """Every published version, the newest first."""
    return list(
        db.scalars(select(RuleText).where(RuleText.kind == kind).order_by(RuleText.version.desc()))
    )


def in_force(db: Session, kind: str) -> RuleText | None:
    """The version that holds today; None while none does."""
    return db.scalar(
        select(RuleText)
        .where(RuleText.kind == kind, RuleText.holds_from <= today())
        .order_by(RuleText.version.desc())
        .limit(1)
    )


def states(every: list[RuleText], now: date) -> dict[int, RuleState]:
    """What each version is today, by its number: it holds; its day will come; it held; or it
    never holds, because a newer one took its place before its day came. One that is corrected
    on its first day did hold, for some hours, and somebody may have accepted it."""
    holding = next((row for row in every if row.holds_from <= now), None)
    found: dict[int, RuleState] = {}
    for row in every:
        newer = [other for other in every if other.version > row.version]
        if holding is not None and row.version == holding.version:
            found[row.version] = "holds"
        elif any(
            other.holds_from <= row.holds_from and _day(other.created_at) < row.holds_from
            for other in newer
        ):
            found[row.version] = "replaced"
        else:
            found[row.version] = "coming" if row.holds_from > now else "held"
    return found


def shown(every: list[RuleText], now: date) -> RuleText | None:
    """The version that holds, or, while none does, the one that will hold first."""
    state = states(every, now)
    coming = [row for row in every if state[row.version] == "coming"]
    return next(
        (row for row in every if state[row.version] == "holds"),
        min(coming, key=lambda row: row.holds_from, default=None),
    )


def published(db: Session) -> list[RuleText]:
    """For the links: each published text with the version that is shown."""
    rows = db.scalars(select(RuleText).order_by(RuleText.version.desc())).all()
    now = today()
    found = (shown([row for row in rows if row.kind == kind], now) for kind in KINDS)
    return [row for row in found if row is not None]


@dataclass(frozen=True, slots=True)
class Reading:
    text: RuleText
    all_versions: list[RuleText]


def read(db: Session, kind: str, version: int | None) -> Reading:
    every = versions(db, kind)
    chosen = (
        shown(every, today())
        if version is None
        else next((row for row in every if row.version == version), None)
    )
    if chosen is None:
        raise NotFound("rules_not_found", f"{BRAND} has not published this text.")
    return Reading(chosen, every)


# -- writing -------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Draft:
    kind: str
    body_en: str
    body_am: str
    revision: int  # 0: the first draft, which nobody has saved yet
    updated_at: datetime | None
    updated_by: str | None


def first_draft(kind: str, language: str) -> str:
    return named((FIRST_DRAFTS / f"{kind}.{language}.md").read_text(encoding="utf-8").strip())


def draft(db: Session, kind: str) -> Draft:
    row = db.get(RuleDraft, kind)
    if row is None:
        return Draft(kind, first_draft(kind, "en"), first_draft(kind, "am"), 0, None, None)
    name = db.scalar(select(User.name).where(User.id == row.updated_by_user_id))
    # Written before the name changed (D-196): what goes out next has today's.
    body_en, body_am = (renamed(body, row.written_as) for body in (row.body_en, row.body_am))
    return Draft(kind, body_en, body_am, row.revision, row.updated_at, name)


def gaps(body: str) -> int:
    return len(GAP.findall(body))


def _clean(body: str) -> str:
    """One kind of line end, no blanks at the ends of lines, no more than one empty line."""
    lines = [line.rstrip() for line in body.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _changed_meanwhile() -> Conflict:
    return Conflict(
        "rules_draft_changed",
        "Somebody else saved this text meanwhile. Load the page again; keep a copy of yours.",
    )


def save_draft(
    db: Session, actor: Actor, kind: str, *, body_en: str, body_am: str, revision: int
) -> Draft:
    """`revision`: the one that was being changed. The same press sent again after a lost
    answer changes nothing."""
    assert actor.user_id is not None
    body_en, body_am = _clean(body_en), _clean(body_am)
    row = db.scalar(select(RuleDraft).where(RuleDraft.kind == kind).with_for_update())
    same = row is not None and (row.body_en, row.body_am) == (body_en, body_am)
    if row is not None and same and (row.written_as == BRAND or not EARLIER):
        return draft(db, kind)
    if (row.revision if row is not None else 0) != revision:
        raise _changed_meanwhile()
    if row is None:
        row = RuleDraft(
            kind=kind, body_en=body_en, body_am=body_am, revision=1,
            updated_by_user_id=actor.user_id, updated_at=datetime.now(UTC), written_as=BRAND,
        )  # fmt: skip
        try:
            with db.begin_nested():
                db.add(row)
                db.flush()
        except IntegrityError:
            raise _changed_meanwhile() from None
    else:
        row.body_en, row.body_am, row.written_as = body_en, body_am, BRAND
        row.revision += 1
        row.updated_by_user_id, row.updated_at = actor.user_id, datetime.now(UTC)
        db.flush()
    # The words themselves stand in the draft and, once published, in the version.
    record_by(db, actor, "rules.draft_saved", "rules", kind, after={"revision": row.revision})
    return draft(db, kind)


def publish(db: Session, actor: Actor, kind: str, *, revision: int, holds_from: date) -> RuleText:
    """The saved draft becomes the next version. Needs both languages, each in its own
    letters, no gap for the lawyer, and a day that is not over."""
    assert actor.user_id is not None
    row = db.scalar(
        select(RuleDraft)
        .where(RuleDraft.kind == kind)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise Conflict("rules_not_saved", "Save the text first.")
    # As staff read it (D-196).
    body_en, body_am = (renamed(body, row.written_as) for body in (row.body_en, row.body_am))
    every = versions(db, kind)
    newest = every[0] if every else None
    if row.revision != revision:
        raise _changed_meanwhile()
    if newest is not None and (newest.body_en, newest.body_am, newest.holds_from) == (
        body_en, body_am, holds_from,
    ):  # fmt: skip
        return newest  # the same press again
    if not body_en or not body_am:
        raise ValidationFailed("rules_language_missing", "Both languages are needed.")
    if written_in(body_en) != "en" or written_in(body_am) != "am":
        raise ValidationFailed(
            "rules_language_swapped", "The English and the Amharic text are not in their places."
        )
    if gaps(body_en) or gaps(body_am):
        raise ValidationFailed(
            "rules_gap_left",
            "The text still has a gap for the lawyer.",
            details={"en": gaps(body_en), "am": gaps(body_am)},
        )
    if holds_from < today():
        raise ValidationFailed("rules_day_is_over", "Choose today or a later day.")
    if holds_from > today() + FURTHEST_DAY:
        raise ValidationFailed("rules_day_too_far", "Choose a day within a year.")
    made = RuleText(
        id=uuid7(), kind=kind, version=newest.version + 1 if newest else 1, body_en=body_en,
        body_am=body_am, holds_from=holds_from, published_by_user_id=actor.user_id,
    )  # fmt: skip
    db.add(made)
    db.flush()
    db.refresh(made)
    record_by(
        db, actor, "rules.published", "rules", kind,
        after={"version": made.version, "holds_from": holds_from.isoformat()},
    )  # fmt: skip
    return made


# -- accepting -----------------------------------------------------------------------------


def _changed_while_open() -> Conflict:
    return Conflict(
        "markx_rules_changed",
        "The rules changed while the page was open. Load it again and read them.",
    )


def _accept(
    db: Session, text: RuleText, user_id: uuid.UUID, seller_id: uuid.UUID | None, how: AcceptedHow
) -> None:
    db.add(
        RuleAcceptance(
            id=uuid7(), user_id=user_id, seller_id=seller_id, kind=text.kind,
            version=text.version, how=how.value,
        )
    )  # fmt: skip
    db.flush()


def for_a_person(db: Session) -> dict[str, int]:
    """What a page or the bot shows to somebody who makes an account now."""
    held = {kind.value: in_force(db, kind) for kind in FOR_A_PERSON}
    return {kind: text.version for kind, text in held.items() if text is not None}


def registered(db: Session, user: User, seen: dict[str, int] | None) -> None:
    """A new account was made: which terms and which privacy notice hold for it is written
    down. `seen`: what the page showed, when a page did; another version is refused, so that
    nobody accepts what they could not read. Nothing shown, nothing written."""
    if seen is None:
        return
    for kind in FOR_A_PERSON:
        text = in_force(db, kind)
        if seen.get(kind) != (text.version if text else None):
            raise _changed_while_open()
        if text is not None:
            _accept(db, text, user.id, None, AcceptedHow.REGISTERED)


def applied(db: Session, user_id: uuid.UUID, seller_id: uuid.UUID, version: int | None) -> None:
    """Whoever applies with a shop accepts the terms for shops, once there are any."""
    text = in_force(db, FOR_A_SHOP)
    if text is None:
        return
    if version is None:
        raise ValidationFailed("rules_not_accepted", "Accept the terms for shops first.")
    if version != text.version:
        raise _changed_while_open()
    _accept(db, text, user_id, seller_id, AcceptedHow.APPLIED)


def asked_of_shop(db: Session, seller_id: uuid.UUID) -> RuleText | None:
    """The terms for shops that this shop has not accepted yet. It goes on selling
    meanwhile (PROVISIONAL P-153-1)."""
    text = in_force(db, FOR_A_SHOP)
    if text is None:
        return None
    done = db.scalar(
        select(RuleAcceptance.id).where(
            RuleAcceptance.seller_id == seller_id,
            RuleAcceptance.kind == text.kind,
            RuleAcceptance.version == text.version,
        )
    )
    return None if done is not None else text


def accept_for_shop(
    db: Session, actor: Actor, user_id: uuid.UUID, seller_id: uuid.UUID, version: int
) -> None:
    text = in_force(db, FOR_A_SHOP)
    if text is None or text.version != version:
        raise _changed_while_open()
    if asked_of_shop(db, seller_id) is None:
        return  # the same press again, or the owner did it on another phone
    try:
        with db.begin_nested():
            _accept(db, text, user_id, seller_id, AcceptedHow.SELLER_CENTRE)
    except IntegrityError:
        return
    record_by(
        db, actor, "rules.accepted", "seller", seller_id,
        after={"kind": text.kind, "version": text.version},
    )  # fmt: skip


def last_accepted(db: Session, seller_id: uuid.UUID) -> RuleAcceptance | None:
    """For staff, on the page of a shop."""
    return db.scalar(
        select(RuleAcceptance)
        .where(RuleAcceptance.seller_id == seller_id, RuleAcceptance.kind == FOR_A_SHOP.value)
        .order_by(RuleAcceptance.version.desc())
        .limit(1)
    )

"""Who asks for a product gets an answer (D-140).

A search that finds nothing offers "Can't find it? Ask for it". Each request is one row
of `product_requests`.

* **Staff** read them in groups: the same words, however they were typed, are one thing
  people ask for (`wish_of`), with how many people asked. One answer goes to everybody of
  a group who still waits: "MarkX has it now" and the product, or "not yet", with a short
  note. Whoever was signed in is told in MarkX and in Telegram. After "not yet" the
  better answer may still follow (D-145): it goes to those too, once.
* **Whoever left a number and was not signed in is reached by a call only.** Such a
  request stays under "To call" until somebody marks the call, whatever was answered.
  Whoever was called about "not yet" stands there again after "MarkX has it now", once
  (D-150).
* **No list has a number or an address in it,** also not one that somebody wrote into
  their words (`core/reach.py`). Who may see how to reach a buyer (P-133-5: the roles that
  handle cases) opens a request one by one, and that is written down as for an order
  (D-133).
* **Shops** read "What buyers look for": only what staff released, in the words staff
  chose, and how many asked and still wait for it. Never who, a number, or the details.
* **A number is taken off** its request 90 days after the answer, also out of the words
  (`forget_numbers`, called by `ops/retention.py`).
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Text, and_, cast, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from markx.audit.service import Actor, record_by, record_view
from markx.catalog import visibility
from markx.catalog.models import Product, ProductRequest, ProductWish
from markx.core.errors import Conflict, NotFound, ValidationFailed
from markx.core.ethiopic import normalize_text
from markx.core.ids import uuid7
from markx.core.reach import says_how_to_reach, without_reach
from markx.core.security import keyed_hash
from markx.notifications import service as notifications
from markx.offers.reminders import can_be_ordered
from markx.trust.conflict import refuse_conflict

ADDED, NOT_YET, CALLED = "added", "not_yet", "called"
TOLD = {ADDED: "request.added", NOT_YET: "request.not_yet"}
OPEN, TO_CALL, ANSWERED = "open", "to_call", "answered"
# A list for people: so many wishes, and of each so many requests, the newest.
GROUPS_SHOWN = 100
REQUESTS_SHOWN = 20
WISHES_SHOWN = 100
_NAMED_AT_ONCE = 1000


def _now() -> datetime:
    return datetime.now(UTC)


def wish_of(query: str) -> str:
    """What makes two requests the same: the words as the search compares them, without
    a number somebody wrote among them. "S23+" is not "S23", and "C++" not "C#"."""
    plain = without_reach(query)
    words = normalize_text(plain.replace("+", " plus ").replace("#", " sharp "))
    if not words and plain != query:
        # Nothing but a number: one wish for each, and the wish does not tell which.
        words = "number " + keyed_hash("product-request-wish", query).hex()[:16]
    return (words or " ".join(query.lower().split()) or "?")[:200]


def asker(*, user_id: uuid.UUID | None, phone: str | None, ip: str | None) -> bytes:
    """Who asked, for counting people and for nothing else: a keyed hash of the account,
    else of the number, else of the network the request came from. Many people may share
    a network, so the number of people is never too high."""
    if user_id is not None:
        return keyed_hash("product-request-asker", "user", str(user_id))
    if phone is not None:
        return keyed_hash("product-request-asker", "phone", phone)
    return keyed_hash("product-request-asker", "network", ip or "unknown")


def _people() -> Any:
    """How many people asked; each request of before D-140 counts as one."""
    return func.count(
        func.coalesce(
            func.encode(ProductRequest.asker_hash, "hex"), cast(ProductRequest.id, Text)
        ).distinct()
    )


def _name_wishes(db: Session) -> None:
    """Requests that were written without it (before D-140, or by the version before it):
    they get their wish the first time somebody looks."""
    nameless = select(ProductRequest).where(ProductRequest.wish == "").order_by(ProductRequest.id)
    while rows := db.scalars(nameless.limit(_NAMED_AT_ONCE).with_for_update()).all():
        for row in rows:
            row.wish = wish_of(row.query)
        db.flush()


# -- the staff's list ----------------------------------------------------------------------


def waits_for_a_call() -> Any:
    """Whoever only left a number and was not called yet."""
    return and_(
        ProductRequest.contact_phone.is_not(None),
        ProductRequest.user_id.is_(None),
        ProductRequest.called_at.is_(None),
    )


def _one(row: ProductRequest, slugs: Mapping[uuid.UUID, str] | None = None) -> dict[str, Any]:
    query, note = without_reach(row.query), without_reach(row.note) if row.note else row.note
    return {
        "id": row.id,
        "query": query,
        "note": note,
        "created_at": row.created_at,
        "signed_in": row.user_id is not None,
        # There is something to open: a number that was left, or one among the words.
        "says_how_to_reach": row.contact_phone is not None
        or (query, note) != (row.query, row.note),
        "left_number": row.contact_phone is not None
        or row.called_at is not None
        or row.not_yet_called_at is not None,
        "to_call": row.contact_phone is not None and row.user_id is None and row.called_at is None,
        "called_at": row.called_at,
        "called_before_at": row.not_yet_called_at,
        "answer": row.answer,
        "answer_note": row.answer_note,
        "answered_at": row.answered_at,
        "product_slug": (slugs or {}).get(row.answer_product_id) if row.answer_product_id else None,
    }


def groups(db: Session, *, which: str) -> dict[str, Any]:
    """`open`: what most people ask for first. `to_call`: who waits longest first.
    `answered`: the latest answer first; what was answered at two times is two."""
    _name_wishes(db)
    if which == OPEN:
        mine: Any = ProductRequest.answer.is_(None)
    elif which == TO_CALL:
        mine = waits_for_a_call()
    else:
        mine = ProductRequest.answer.is_not(None)
    people, latest = _people(), func.max(ProductRequest.created_at)
    by = [ProductRequest.wish] + ([ProductRequest.answered_at] if which == ANSWERED else [])
    order = {
        OPEN: [people.desc(), latest.desc()],
        TO_CALL: [func.min(ProductRequest.created_at)],
        ANSWERED: [ProductRequest.answered_at.desc()],
    }[which]
    found = db.execute(
        select(
            ProductRequest.wish,
            (ProductRequest.answered_at if which == ANSWERED else func.max(ProductRequest.answered_at)).label("at"),
            people.label("asked"), func.count().label("requests"),
            func.min(ProductRequest.created_at).label("first_at"), latest.label("last_at"),
        )
        .where(mine)
        .group_by(*by)
        .order_by(*order, ProductRequest.wish)
        .limit(GROUPS_SHOWN + 1)
    ).all()  # fmt: skip
    shown = found[:GROUPS_SHOWN]
    place = func.row_number().over(
        partition_by=by, order_by=[ProductRequest.created_at.desc(), ProductRequest.id.desc()]
    )
    ranked = (
        select(ProductRequest.id, place.label("place"))
        .where(mine, ProductRequest.wish.in_([row.wish for row in shown]))
        .subquery()
    )
    rows: dict[tuple[str, Any], list[ProductRequest]] = {}
    for row in db.scalars(
        select(ProductRequest)
        .join(ranked, ranked.c.id == ProductRequest.id)
        .where(ranked.c.place <= REQUESTS_SHOWN)
        .order_by(ProductRequest.created_at.desc(), ProductRequest.id.desc())
    ):
        rows.setdefault((row.wish, row.answered_at if which == ANSWERED else None), []).append(row)
    slugs = dict(
        db.execute(
            select(Product.id, Product.slug).where(
                Product.id.in_({r.answer_product_id for part in rows.values() for r in part}),
                visibility.shown_to_buyers(),
            )
        ).all()
    )
    out = []
    for group in shown:
        part = rows.get((group.wish, group.at if which == ANSWERED else None))
        if not part:
            continue  # answered this very moment
        out.append(
            {
                "id": part[-1].id,
                "words": _one(part[0])["query"],
                "asked": group.asked,
                "first_at": group.first_at,
                "last_at": group.last_at,
                "more_requests": group.requests - len(part),
                "requests": [_one(row, slugs) for row in part],
            }
        )
    return {"more": len(found) > GROUPS_SHOWN, "groups": out}


def how_many(db: Session) -> dict[str, int]:
    """For the three tabs: open requests, and calls that wait."""
    row = db.execute(
        select(
            func.count().filter(ProductRequest.answer.is_(None)),
            func.count().filter(waits_for_a_call()),
        )
    ).one()
    return {"open": row[0], "to_call": row[1]}


def open_one(db: Session, actor: Actor, request_id: uuid.UUID) -> dict[str, Any]:
    """The number somebody left, and their words as they wrote them, for whoever may see
    how to reach a buyer; that it was opened is written down, once an hour (D-133)."""
    row = _get(db, request_id)
    if not _one(row)["says_how_to_reach"]:
        raise NotFound("request_without_number", "There is no phone number on this request.")
    record_view(db, actor, "product_request", row.id)
    return {"phone": row.contact_phone, "query": row.query, "note": row.note}


def _get(db: Session, request_id: uuid.UUID, *, lock: bool = False) -> ProductRequest:
    query = select(ProductRequest).where(ProductRequest.id == request_id)
    row = db.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise NotFound("request_not_found", "That request was not found.")
    return row


# -- answers -------------------------------------------------------------------------------


def _product(db: Session, address: str) -> Product:
    """The product staff mean: its short name, or the address of its page."""
    slug = address.strip().split("?")[0].split("#")[0].rstrip("/").rsplit("/", 1)[-1].lower()
    product = db.scalar(select(Product).where(Product.slug == slug))
    if product is None or not visibility.is_shown(db, product):
        raise ValidationFailed(
            "request_product_unknown",
            "Buyers see no product with that address. Copy it from the product's page.",
        )
    if not can_be_ordered(db, product.id):
        raise ValidationFailed(
            "request_product_not_on_sale",
            "No shop sells that product now: buyers could not order it.",
        )
    return product


def answer(
    db: Session, actor: Actor, request_id: uuid.UUID, *, seen_until: datetime, kind: str,
    product: str | None, note: str | None,
) -> int:  # fmt: skip
    """One answer for everybody who asked for the same as this request, still waits, and
    had asked when the page was read (`seen_until`). "MarkX has it now" also goes to those
    who were told "not yet" (D-145). Returns how many requests."""
    _name_wishes(db)
    wish = _get(db, request_id).wish
    found = _product(db, product or "") if kind == ADDED else None
    if found is not None:
        # The message leads everybody who asked to it: not for a shop of one's own (D-098).
        refuse_conflict(
            db, actor, action="product_request.answer", target_type="product", target_id=found.id,
            seller_ids=[found.owner_seller_id, found.proposed_by_seller_id],
        )  # fmt: skip
    waits: list[Any] = [ProductRequest.answer.is_(None)]
    if kind == ADDED:
        waits.append(ProductRequest.answer == NOT_YET)
    rows = list(
        db.scalars(
            select(ProductRequest)
            .where(
                ProductRequest.wish == wish, or_(*waits),
                ProductRequest.created_at <= seen_until,
            )
            .order_by(ProductRequest.id)
            .with_for_update()
        )
    )  # fmt: skip
    if not rows:
        raise Conflict("request_already_answered", "Somebody has already answered this.")
    now = _now()
    note = (note or "").strip() or None
    told: set[uuid.UUID] = set()
    for row in rows:
        if row.answer == NOT_YET:
            row.not_yet_at = row.answered_at
            if row.user_id is None and row.contact_phone is not None and row.called_at is not None:
                # Only a call reaches them, and the one they had said "not yet" (D-150).
                row.not_yet_called_at, row.called_at = row.called_at, None
                row.not_yet_called_by_user_id, row.called_by_user_id = row.called_by_user_id, None
        row.answer, row.answer_note = kind, note
        row.answered_at, row.answered_by_user_id = now, actor.user_id
        row.answer_product_id = found.id if found else None
        row.status = "added" if kind == ADDED else "dismissed"
        if row.user_id is not None and row.user_id not in told:
            told.add(row.user_id)
            # Without a number they wrote among them: the message outlives the request's.
            params = {"request_id": str(row.id), "words": without_reach(row.query), "note": note}
            if found is not None:
                params["product_slug"] = found.slug
            notifications.notify(db, row.user_id, TOLD[kind], params)
    if found is not None:
        _withdraw(db, wish, now)  # nobody has to look for it any more
    record_by(
        db, actor, "product_request.answer", "product_request", rows[0].id,
        after={"answer": kind, "requests": len(rows), "product": found.slug if found else None},
    )  # fmt: skip
    return len(rows)


def same_answer(db: Session, request_id: uuid.UUID, seen: str | None) -> None:
    """Refuses a call that was made by a page that is not true any more."""
    row = _get(db, request_id, lock=True)
    if row.called_at is None and row.answer != seen:
        raise Conflict("request_answer_changed", "Another answer has come since.")


def called(db: Session, actor: Actor, request_id: uuid.UUID) -> None:
    """Somebody called the number: that is this request's answer, unless it had one."""
    row = _get(db, request_id, lock=True)
    if row.contact_phone is None:
        raise NotFound("request_without_number", "There is no phone number on this request.")
    if row.called_at is not None:
        return
    now = _now()
    row.called_at, row.called_by_user_id = now, actor.user_id
    if row.answer is None:
        row.answer, row.answered_at, row.answered_by_user_id = CALLED, now, actor.user_id
        row.status = "dismissed"
    record_by(db, actor, "product_request.called", "product_request", row.id)


# -- what shops read -----------------------------------------------------------------------


def release(db: Session, actor: Actor, request_id: uuid.UUID, *, words: str) -> None:
    """Shops may read it, in the words staff chose: what somebody typed may say who
    they are."""
    _name_wishes(db)
    row = _get(db, request_id, lock=True)
    if row.answer == ADDED:
        raise Conflict("request_already_answered", "Somebody has already answered this.")
    words = " ".join(words.split())
    if says_how_to_reach(words) or not normalize_text(words):
        raise ValidationFailed(
            "request_words_personal", "Write only the product: no number, no address."
        )
    now = _now()
    values = {
        "words": words, "released_at": now, "released_by_user_id": actor.user_id,
        "withdrawn_at": None,
    }  # fmt: skip
    db.execute(
        insert(ProductWish)
        .values(id=uuid7(), wish=row.wish, created_at=now, **values)
        .on_conflict_do_update(index_elements=["wish"], set_=values)
    )
    record_by(
        db, actor, "product_request.release", "product_request", row.id, after={"words": words}
    )


def withdraw(db: Session, actor: Actor, wish_id: uuid.UUID) -> None:
    wish = db.get(ProductWish, wish_id)
    if wish is None:
        raise NotFound("request_not_found", "That request was not found.")
    _withdraw(db, wish.wish, _now())
    record_by(
        db, actor, "product_request.withdraw", "product_wish", wish.id, before={"words": wish.words}
    )


def _withdraw(db: Session, wish: str, now: datetime) -> None:
    db.execute(
        update(ProductWish)
        .where(ProductWish.wish == wish, ProductWish.withdrawn_at.is_(None))
        .values(withdrawn_at=now)
    )


def wishes(db: Session, limit: int = WISHES_SHOWN) -> list[dict[str, Any]]:
    """What shops read now: words, and how many people wait for it. Whoever was told that
    MarkX has it waits no more."""
    asked = _people()
    rows = db.execute(
        select(ProductWish.id, ProductWish.wish, ProductWish.words, asked.label("asked"))
        .join(ProductRequest, ProductRequest.wish == ProductWish.wish)
        .where(
            ProductWish.withdrawn_at.is_(None),
            or_(ProductRequest.answer.is_(None), ProductRequest.answer != ADDED),
        )
        .group_by(ProductWish.id)
        .order_by(asked.desc(), ProductWish.released_at.desc(), ProductWish.id)
        .limit(limit)
    ).all()
    return [{"id": r.id, "words": r.words, "asked": r.asked} for r in rows]


# -- after 90 days ----------------------------------------------------------------------------


def forget_numbers(db: Session, answered_before: datetime, now: datetime) -> int:
    """Takes the number off every request that was answered before then, and out of its
    words. The request stays, and so does who counts as one person. Returns how many had
    something to take off."""
    taken = 0
    for row in db.scalars(
        select(ProductRequest).where(
            # From the first answer on, whatever was said later (D-145).
            func.coalesce(ProductRequest.not_yet_at, ProductRequest.answered_at) < answered_before,
            ProductRequest.number_removed_at.is_(None),
        )
    ):
        query, note = without_reach(row.query), without_reach(row.note) if row.note else row.note
        if row.contact_phone is not None or (query, note) != (row.query, row.note):
            taken += 1
        row.contact_phone, row.query, row.note, row.number_removed_at = None, query, note, now
    return taken

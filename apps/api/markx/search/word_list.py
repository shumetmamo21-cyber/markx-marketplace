"""The list of words belongs to MarkX's staff (D-169).

On the page "Search" they see every meaning, those of the program and their own, and add,
correct, or switch one off. A row of `search_words` takes the place of the program's line and
holds until staff take it back; a new version of MarkX never writes over it. Each change is in
the audit log, and the products whose names hold the words are read anew at once.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from sqlalchemy import Text, cast, func, literal, or_, select
from sqlalchemy.dialects.postgresql import ARRAY, TSQUERY, insert
from sqlalchemy.orm import Session

from markx.audit.service import Actor, record_by
from markx.catalog.models import Category
from markx.core.errors import Conflict, NotFound, ValidationFailed
from markx.core.ethiopic import is_ethiopic_char, normalize_text
from markx.search.models import SearchDocument, SearchWords
from markx.search.service import queue_rebuild
from markx.search.vocabulary import lock_the_list, of_staff, together
from markx.search.words import GOODS, LONGEST_TERM, Meaning, root, shipped, split

LONGEST_WORD = 60


def _written(db: Session) -> dict[str, SearchWords]:
    return {row.code: row for row in db.scalars(select(SearchWords))}


def _out(one: Meaning, by_staff: bool) -> dict[str, Any]:
    return {
        "code": one.code, "what": one.what, "category": one.category,
        "broader": list(one.broader), "english": list(one.english),
        "amharic": list(one.amharic), "latin": list(one.latin), "is_active": one.is_active,
        "by_staff": by_staff, "from_markx": one.code in shipped(),
    }  # fmt: skip


def listed(db: Session, *, q: str, only: str, limit: int, offset: int) -> dict[str, Any]:
    """`q`: part of any word of the meaning. `only`: "all", "staff" (what staff wrote) or
    "off" (switched off)."""
    written = _written(db)
    meanings = together([of_staff(row) for row in written.values()])
    looked_for = normalize_text(q)
    found = [
        one
        for one in meanings.values()
        if (only != "staff" or one.code in written)
        and (only != "off" or not one.is_active)
        and (not looked_for or any(looked_for in normalize_text(term) for _, term in one.terms()))
    ]
    # A meaning whose word is exactly this stands first, then goods, then as in the list.
    found.sort(
        key=lambda one: (
            not any(looked_for == normalize_text(term) for _, term in one.terms()),
            one.what != GOODS,
        )
    )
    return {
        "total": len(found),
        "goods": sum(one.what == GOODS and one.is_active for one in meanings.values()),
        "words": [_out(one, one.code in written) for one in found[offset : offset + limit]],
    }


def _checked(words: Sequence[str], *, amharic: bool) -> list[str]:
    out: dict[str, str] = {}
    for word in words:
        plain = " ".join(word.split())
        if not plain:
            continue
        letters = [char for char in plain if char.isalpha()]
        parts = split(plain)
        if not letters or len(plain) > LONGEST_WORD or not 1 <= len(parts) <= LONGEST_TERM:
            raise ValidationFailed(
                "word_too_long", "A word has letters, at most five parts and sixty signs.",
                details={"word": plain[:80]},
            )  # fmt: skip
        if ";" in plain or any(is_ethiopic_char(char) != amharic for char in letters):
            raise ValidationFailed(
                "word_other_letters", "This word is written in other letters than its box asks.",
                details={"word": plain},
            )  # fmt: skip
        out.setdefault(normalize_text(plain), plain)
    return list(out.values())


def _key(term: str) -> tuple[str, ...]:
    """What the search compares: chargers is charger."""
    return tuple(root(word) for word in split(term))


def _slug(words: Sequence[str]) -> str:
    text = "-".join(re.findall(r"[a-z0-9]+", words[0].lower())) if words else ""
    return text[:50].strip("-")


def save(
    db: Session,
    actor: Actor,
    code: str | None,
    *,
    what: str,
    category: str | None,
    broader: Sequence[str],
    english: Sequence[str],
    amharic: Sequence[str],
    latin: Sequence[str],
) -> dict[str, Any]:
    """One meaning as staff want it: a correction of one that is there, or a new one. A new one
    has only new words: one that is there already is corrected where it stands."""
    lock_the_list(db)
    written = _written(db)
    known = together([of_staff(row) for row in written.values()])
    en, am, la = (
        _checked(english, amharic=False),
        _checked(amharic, amharic=True),
        _checked(latin, amharic=False),
    )
    if not (en or am or la):
        raise ValidationFailed("words_empty", "Write at least one word.")
    if code is None:
        code = _slug(en or la)
        if not code:
            raise ValidationFailed(
                "word_needs_latin", "Write at least one word in Latin letters as well."
            )
        taken = {_key(term) for one in known.values() if one.is_active for _, term in one.terms()}
        there = next((one for one in (*en, *am, *la) if _key(one) in taken), None)
        if code in known or there is not None:
            raise Conflict(
                "word_exists", "This word is in the list already: correct it there.",
                details={"word": there or code},
            )  # fmt: skip
    elif code not in known:
        raise NotFound("word_not_found", "This word is not in the list.")
    # A word belongs to one meaning of staff's alone, as it does over MarkX's own.
    others = {normalize_text(term) for other, row in written.items()
              if other != code and row.is_active for _, term in of_staff(row).terms()}  # fmt: skip
    twice = next((one for one in (*en, *am, *la) if normalize_text(one) in others), None)
    if twice is not None:
        raise Conflict(
            "word_exists", "This word is in the list already: correct it there.",
            details={"word": twice},
        )  # fmt: skip
    if category and db.scalar(select(Category.id).where(Category.slug == category)) is None:
        raise NotFound("category_not_found", "That category was not found.")
    before = known.get(code)
    stays = before.broader if before is not None else ()
    wider = [one for one in dict.fromkeys(broader) if one != code]
    if any(one not in known and one not in stays for one in wider):
        raise NotFound("word_not_found", "This word is not in the list.")
    wider = [one for one in wider if one in known]
    values: dict[str, Any] = {
        "what": what, "category": category, "broader": wider, "english": en, "amharic": am,
        "latin": la, "is_active": True if before is None else before.is_active,
        "updated_by_user_id": actor.user_id,
    }  # fmt: skip
    after = _write(db, code, values)
    record_by(
        db, actor, "search.save_words", "search_words", code,
        before=_said(before), after={"code": code, **_said(after)},
    )  # fmt: skip
    _read_anew(db, before, after)
    return _out(after, True)


def _said(one: Meaning | None) -> dict[str, Any]:
    if one is None:
        return {}
    return {
        "english": list(one.english), "amharic": list(one.amharic), "latin": list(one.latin),
        "is_active": one.is_active, "what": one.what, "category": one.category,
        "broader": list(one.broader),
    }  # fmt: skip


def _write(db: Session, code: str, values: dict[str, Any]) -> Meaning:
    db.execute(
        insert(SearchWords)
        .values(code=code, **values, updated_at=func.clock_timestamp())
        .on_conflict_do_update(
            index_elements=[SearchWords.code],
            # The clock and not the start of the transaction: two changes are never one.
            set_={**values, "updated_at": func.clock_timestamp()},
        )
    )
    row = db.get(SearchWords, code, populate_existing=True)
    assert row is not None
    return of_staff(row)


def switch(db: Session, actor: Actor, code: str, *, is_active: bool) -> dict[str, Any]:
    """Switched off, the words of a meaning mean nothing: they are found only where they stand."""
    lock_the_list(db)
    known = together([of_staff(row) for row in _written(db).values()])
    before = known.get(code)
    if before is None:
        raise NotFound("word_not_found", "This word is not in the list.")
    if before.is_active != is_active:
        after = _write(
            db, code,
            {
                "what": before.what, "category": before.category, "broader": list(before.broader),
                "english": list(before.english), "amharic": list(before.amharic),
                "latin": list(before.latin), "is_active": is_active,
                "updated_by_user_id": actor.user_id,
            },
        )  # fmt: skip
        record_by(
            db, actor, "search.switch_words", "search_words", code,
            before={"code": code, "is_active": before.is_active}, after={"is_active": is_active},
        )  # fmt: skip
        _read_anew(db, before, after)
        before = after
    return _out(before, code in _written(db))


def take_back(db: Session, actor: Actor, code: str) -> None:
    """What staff wrote about it goes; the program's own line, where there is one, holds."""
    lock_the_list(db)
    row = db.get(SearchWords, code)
    if row is None:
        raise NotFound("word_not_found", "Staff wrote nothing about this word.")
    before = of_staff(row)
    db.delete(row)
    db.flush()
    record_by(
        db, actor, "search.take_words_back", "search_words", code,
        before={"code": code, **_said(before)},
    )  # fmt: skip
    _read_anew(db, before, shipped().get(code))


def _read_anew(db: Session, *meanings: Meaning | None) -> None:
    """What a product is goes by these words: those that have one of them are read again."""
    terms = {
        " <-> ".join(f"'{root(word)}'" for word in split(term))
        for one in meanings
        if one is not None
        for _, term in one.terms()
    }
    codes = sorted({one.code for one in meanings if one is not None})
    if not terms:
        return
    asked = cast(literal(" | ".join(f"({term})" for term in sorted(terms)), Text), TSQUERY)
    queue_rebuild(
        db,
        db.scalars(
            select(SearchDocument.product_id).where(
                or_(
                    SearchDocument.tsv.bool_op("@@")(asked),
                    SearchDocument.kinds.bool_op("&&")(
                        cast(literal(codes, ARRAY(Text)), ARRAY(Text))
                    ),
                )
            )
        ),
    )

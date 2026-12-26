"""The list of words as it holds now: what the program brings, and over it what staff wrote
(D-169). Each process keeps it until staff change something."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from datetime import datetime
from threading import Lock

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from markx.search.models import SearchSynonym, SearchWords
from markx.search.words import Meaning, Words, root, shipped, split

_Stamp = tuple[int, datetime | None, int, datetime | None]
_lock = Lock()
_kept: tuple[_Stamp, Words] | None = None


def _stamp(db: Session) -> _Stamp:
    row = db.execute(
        select(
            select(func.count()).select_from(SearchWords).scalar_subquery(),
            select(func.max(SearchWords.updated_at)).scalar_subquery(),
            select(func.count()).select_from(SearchSynonym).scalar_subquery(),
            select(func.max(SearchSynonym.created_at)).scalar_subquery(),
        )
    ).one()
    return row[0], row[1], row[2], row[3]


def _key(term: str) -> tuple[str, ...]:
    return tuple(root(word) for word in split(term))


def of_staff(row: SearchWords) -> Meaning:
    return Meaning(
        row.code, row.what, row.category, row.broader, tuple(row.english), tuple(row.amharic),
        tuple(row.latin), row.is_active,
    )  # fmt: skip


def together(written: Iterable[Meaning]) -> dict[str, Meaning]:
    """What staff wrote wins: over the line with the same code, and over every other line
    that has one of their words."""
    by_staff = {one.code: one for one in written}
    theirs = {_key(term) for one in by_staff.values() if one.is_active
              for _, term in one.terms()}  # fmt: skip

    def left(terms: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(term for term in terms if _key(term) not in theirs)

    out = dict(by_staff)
    for code, one in shipped().items():
        if code not in by_staff:
            out[code] = replace(
                one, english=left(one.english), amharic=left(one.amharic), latin=left(one.latin)
            )
    return out


def current(db: Session) -> Words:
    global _kept
    stamp = _stamp(db)
    kept = _kept
    if kept is not None and kept[0] == stamp:
        return kept[1]
    with _lock:
        written = [of_staff(row) for row in db.scalars(select(SearchWords))]
        synonyms = db.execute(
            select(SearchSynonym.term_normalized, SearchSynonym.expansion_normalized)
        ).tuples()
        also = dict(synonyms.all())
        words = Words(together(written) if written else shipped(), also)
        _kept = (stamp, words)
    return words

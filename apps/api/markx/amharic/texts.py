"""The texts themselves, as this version of MarkX has them (D-157).

`texts.json` goes with the program (`scripts/amharic_texts.py` writes it). The names of the
categories stand in the database, where staff may change them, and are read there.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from markx.catalog.models import Category, CategoryTranslation

# PROVISIONAL (P-157-2): a chapter is what takes about 15 minutes: 8 seconds for each text, to
# compare it with the English and to press, and 120 Amharic words a minute.
CHAPTER_SECONDS = 15 * 60
SECONDS_A_TEXT = 8
WORDS_A_MINUTE = 120

LETTER = re.compile(r"[\u1200-\u135a]")
_BRACKETS = re.compile(r"\{\w+\}")


@dataclass(frozen=True, slots=True)
class AmharicText:
    hash: str
    part: int
    am: str
    en: str
    where_am: str
    where_en: str
    # Set for a name that stands in the database: `category:<slug>`.
    in_database: str | None = None


@dataclass(frozen=True, slots=True)
class Chapter:
    number: int
    part: int
    minutes: int
    texts: tuple[AmharicText, ...]


def text_hash(am: str, en: str) -> str:
    return hashlib.sha256(f"{am}\0{en}".encode()).hexdigest()[:32]


def brackets(text: str) -> set[str]:
    """What MarkX fills in, such as `{count}`."""
    return set(_BRACKETS.findall(text))


@lru_cache(maxsize=1)
def _of_the_program() -> tuple[AmharicText, ...]:
    entries = json.loads((Path(__file__).parent / "texts.json").read_text(encoding="utf-8"))
    return tuple(AmharicText(hash=text_hash(one["am"], one["en"]), **one) for one in entries)


def _categories(db: Session, where: tuple[str, str]) -> list[AmharicText]:
    am, en = aliased(CategoryTranslation), aliased(CategoryTranslation)
    rows = db.execute(
        select(Category.slug, am.name, en.name)
        .join(am, (am.category_id == Category.id) & (am.language == "am"))
        .join(en, (en.category_id == Category.id) & (en.language == "en"))
        .where(Category.is_active)
        .order_by(Category.path)
    ).all()
    return [
        AmharicText(text_hash(name_am, name_en), 1, name_am, name_en, *where, f"category:{slug}")
        for slug, name_am, name_en in rows
    ]


def _names_of_categories() -> tuple[str, str]:
    """`reading.at.categories` of the web app's messages, which is one of the texts itself."""
    english = "the names of the categories"
    return next(one.am for one in _of_the_program() if one.en == english), english


def every_text(db: Session) -> list[AmharicText]:
    """In the order in which people meet them; a pair that stands twice is read once."""
    out: dict[str, AmharicText] = {}
    program = _of_the_program()
    first_part_ends = next((i for i, one in enumerate(program) if one.part > 1), len(program))
    for one in (
        *program[:first_part_ends], *_categories(db, _names_of_categories()),
        *program[first_part_ends:],
    ):  # fmt: skip
        if LETTER.search(one.am):
            out.setdefault(one.hash, one)
    return list(out.values())


def _seconds(one: AmharicText) -> float:
    return SECONDS_A_TEXT + len(one.am.split()) * 60 / WORDS_A_MINUTE


def chapters(texts: list[AmharicText]) -> list[Chapter]:
    """Each part in chapters of about the same length, none of them of two parts."""
    out: list[Chapter] = []
    for part in sorted({one.part for one in texts}):
        own = [one for one in texts if one.part == part]
        whole = sum(map(_seconds, own))
        each = whole / max(1, round(whole / CHAPTER_SECONDS))
        filled: list[list[AmharicText]] = [[]]
        used = 0.0
        for one in own:
            if used >= each * len(filled) - _seconds(one) / 2 and filled[-1]:
                filled.append([])
            filled[-1].append(one)
            used += _seconds(one)
        for some in filled:
            minutes = max(1, round(sum(map(_seconds, some)) / 60))
            out.append(Chapter(len(out) + 1, part, minutes, tuple(some)))
    return out

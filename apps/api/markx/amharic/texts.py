"""The texts themselves, as this version of MarkX has them (D-157).

`texts.json` goes with the program (`scripts/amharic_texts.py` writes it). The names
that staff give (categories, places, a product's details) stand in the database and are
read there.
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

from markx.catalog.models import (
    Attribute,
    AttributeOption,
    AttributeOptionTranslation,
    AttributeTranslation,
    Category,
    CategoryTranslation,
)
from markx.core.brand import as_first_named, named
from markx.delivery.models import DeliveryArea, DeliveryZone, Region, Town
from markx.search.models import SearchWords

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
    # The code of a meaning in the words that the search knows (D-169).
    word: str | None = None
    # Set for a name that stands in the database: `category:<slug>`, `zone:<code>`, …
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
    # A text stays the same text, and stays read, when only the name in it changes (D-196).
    return tuple(
        AmharicText(
            hash=text_hash(as_first_named(one["am"]), as_first_named(one["en"])), **named(one)
        )
        for one in entries
    )


def _names_in_the_database(db: Session) -> list[tuple[str, str, str, str]]:
    """What staff named, in both languages, and where such a name is met: categories, the
    regions, towns and neighbourhoods, and the details of a product. Those that are switched off meet nobody."""
    am, en = aliased(CategoryTranslation), aliased(CategoryTranslation)
    out = [
        (f"category:{slug}", name_am, name_en, "the names of the categories")
        for slug, name_am, name_en in db.execute(
            select(Category.slug, am.name, en.name)
            .join(am, (am.category_id == Category.id) & (am.language == "am"))
            .join(en, (en.category_id == Category.id) & (en.language == "en"))
            .where(Category.is_active)
            .order_by(Category.path)
        )
    ]
    details = "the names of a product's details, such as its colour"
    a_am, a_en = aliased(AttributeTranslation), aliased(AttributeTranslation)
    out += [
        (f"attribute:{code}", name_am, name_en, details)
        for code, name_am, name_en in db.execute(
            select(Attribute.code, a_am.name, a_en.name)
            .join(a_am, (a_am.attribute_id == Attribute.id) & (a_am.language == "am"))
            .join(a_en, (a_en.attribute_id == Attribute.id) & (a_en.language == "en"))
            .order_by(Attribute.code)
        )
    ]
    o_am, o_en = aliased(AttributeOptionTranslation), aliased(AttributeOptionTranslation)
    out += [
        (f"option:{attribute}/{code}", label_am, label_en, details)
        for attribute, code, label_am, label_en in db.execute(
            select(Attribute.code, AttributeOption.code, o_am.label, o_en.label)
            .join(Attribute, Attribute.id == AttributeOption.attribute_id)
            .join(o_am, (o_am.option_id == AttributeOption.id) & (o_am.language == "am"))
            .join(o_en, (o_en.option_id == AttributeOption.id) & (o_en.language == "en"))
            .order_by(Attribute.code, AttributeOption.position, AttributeOption.code)
        )
    ]
    zones = "the names of the delivery zones and areas"
    out += [
        (f"zone:{code}", name_am, name_en, zones)
        for code, name_am, name_en in db.execute(
            select(DeliveryZone.code, DeliveryZone.name_am, DeliveryZone.name_en)
            .join(Town, Town.id == DeliveryZone.town_id)
            .where(DeliveryZone.is_active, Town.markx_prices)
            .order_by(DeliveryZone.position, DeliveryZone.code)
        )
    ]
    out += [
        (f"area:{code}/{name_en}", name_am, name_en, zones)
        for code, name_am, name_en in db.execute(
            select(DeliveryZone.code, DeliveryArea.name_am, DeliveryArea.name_en)
            .join(DeliveryZone, DeliveryZone.id == DeliveryArea.zone_id)
            .join(Town, Town.id == DeliveryZone.town_id)
            .where(DeliveryArea.is_active, DeliveryZone.is_active, Town.markx_prices)
            .order_by(DeliveryZone.position, DeliveryZone.code, DeliveryArea.position,
                      DeliveryArea.name_en)
        )
    ]  # fmt: skip
    # The regions and towns of Ethiopia (D-180). "Another place in ..." follows its region.
    places = "the names of the regions and towns"
    out += [
        (f"region:{code}", name_am, name_en, places)
        for code, name_am, name_en in db.execute(
            select(Region.code, Region.name_am, Region.name_en).order_by(Region.position)
        )
    ]
    out += [
        (f"town:{code}", name_am, name_en, places)
        for code, name_am, name_en in db.execute(
            select(Town.code, Town.name_am, Town.name_en)
            .join(Region, Region.id == Town.region_id)
            .where(Town.is_active, ~Town.is_other)
            .order_by(Region.position, Town.name_en)
        )
    ]
    return out


def _of_the_database(db: Session) -> list[AmharicText]:
    program = {one.en: one.am for one in _of_the_program()}
    return [
        # Where they are met is one of the web app's messages, and so one of the texts itself.
        AmharicText(text_hash(am.strip(), en.strip()), 1, am.strip(), en.strip(),
                    program[where], where, in_database=place)
        for place, am, en, where in _names_in_the_database(db)
    ]  # fmt: skip


WORDS_PART = 6


def _words_of_staff(db: Session) -> tuple[set[str], list[AmharicText]]:
    """What staff wrote about words of the search takes the place of the program's (D-169)."""
    rows = db.scalars(select(SearchWords).order_by(SearchWords.code)).all()
    where = next((one for one in _of_the_program() if one.part == WORDS_PART), None)
    texts = []
    for row in rows:
        am, en = "; ".join(row.amharic), "; ".join(row.english or row.latin) or row.code
        if where is not None and row.is_active and am:
            texts.append(
                AmharicText(text_hash(am, en), WORDS_PART, am, en, where.where_am,
                            where.where_en, row.code, f"word:{row.code}")
            )  # fmt: skip
    return {row.code for row in rows}, texts


def every_text(db: Session) -> list[AmharicText]:
    """In the order in which people meet them; a pair that stands twice is read once."""
    out: dict[str, AmharicText] = {}
    written, words = _words_of_staff(db)
    program = tuple(one for one in _of_the_program() if one.word not in written)
    first_part_ends = next((i for i, one in enumerate(program) if one.part > 1), len(program))
    for one in (
        *program[:first_part_ends], *_of_the_database(db),
        *program[first_part_ends:], *words,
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

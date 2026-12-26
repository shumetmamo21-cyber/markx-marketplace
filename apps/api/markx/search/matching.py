"""How what somebody typed meets the goods (D-169; before it D-052 and D-057).

The words are cut into units (`words.py`). **The goods that were asked for** and every word that
the list does not know (a brand, a model) must be there; what stands around them (a colour,
"for women", a number) only decides which stands first. A unit is met, the best first:

6. by the word itself, in the goods' own name; 5. by the same word in the other language, or
another word for it; 4. by a narrower kind ("shoes": sneakers), or by its category where the
name says nothing; 3. by a word that begins like it; 2. by one that sounds alike; 1. by the
names of its category and of those above it.

**A thing is what its name says that it is.** A phone charger holds the word "phone", and is
another kind of goods: such a one stands behind everything that fits, and where nothing fits
the search has no result, and shows it under "goods that are near".
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from sqlalchemy import Integer, Text, and_, case, cast, false, func, literal, or_, select, true
from sqlalchemy.dialects.postgresql import ARRAY, TSQUERY
from sqlalchemy.orm import Session

from markx.catalog.models import Brand, Category
from markx.search.models import SearchDocument, SearchShopWord
from markx.search.vocabulary import current
from markx.search.words import (
    BRAND,
    FILLER,
    GOODS,
    HEAD,
    OPPOSITE,
    UNITS_OF_MEASURE,
    Unit,
    Words,
    distance,
    is_another_word,
    near_keys,
    nearest,
    root,
    skeleton,
)

MAX_WORDS = 8
TYPED, SAME, KIND, BEGINS, ALIKE, OF_CATEGORY = 6, 5, 4, 3, 2, 1
_OWN = "AB"
# So many words of the shops are compared with one that was typed with a mistake.
_COMPARED = 500
_SAME_NAME = 0.6


def _lexeme(word: str) -> str:
    # Normalised words hold letters and digits only: nothing to escape.
    return f"'{word}'"


def _phrase(roots: Sequence[str], where: str) -> str:
    mark = f":{where}" if where else ""
    return "(" + " <-> ".join(f"{_lexeme(word)}{mark}" for word in roots) + ")"


def _any_order(roots: Sequence[str], where: str) -> str:
    mark = f":{where}" if where else ""
    return "(" + " & ".join(f"{_lexeme(word)}{mark}" for word in roots) + ")"


def _meets(parts: Iterable[str]) -> Any:
    text = " | ".join(dict.fromkeys(parts))
    if not text:
        return false()
    return SearchDocument.tsv.bool_op("@@")(cast(literal(text, type_=Text), TSQUERY))


def _one_of(codes: Iterable[str]) -> Any:
    return SearchDocument.kinds.bool_op("&&")(
        cast(literal(sorted(codes), ARRAY(Text)), ARRAY(Text))
    )


@dataclass(slots=True)
class _Wanted:
    """One unit with everything that may meet it."""

    unit: Unit
    same: list[tuple[str, ...]]
    begins: list[str]
    alike: list[str]
    also: list[tuple[str, ...]]
    # Goods whose name says only the wider word: "=charger".
    wider: list[str] = field(default_factory=list)

    @property
    def codes(self) -> tuple[str, ...]:
        return self.unit.codes

    def _typed(self, where: str) -> list[str]:
        roots = self.unit.roots
        if len(roots) == 1:
            return [_phrase(roots, where), _phrase(self.unit.words, where)]
        return [_phrase(roots, where), _any_order(roots, where), _phrase(["".join(roots)], where)]

    def _parts(self, where: str) -> dict[int, list[str]]:
        mark = f"*{where}"
        return {
            TYPED: self._typed(where),
            SAME: [_phrase(one, where) for one in (*self.same, *self.also)],
            BEGINS: [f"{_lexeme(one)}:{mark}" for one in self.begins],
            ALIKE: [_phrase([one], where) for one in self.alike],
        }

    def is_there(self) -> Any:
        anywhere = _meets(part for several in self._parts("").values() for part in several)
        if self.unit.what != GOODS:
            return anywhere
        # The name of its category is read as a whole: "home" of "home and kitchen" is no
        # furniture. A name that nobody can read, or was not read yet, is met wherever it can.
        return or_(
            _meets(part for several in self._parts(_OWN).values() for part in several),
            _one_of([*self.codes, *self.wider, *(f"~{code}" for code in self.codes)]),
            and_(SearchDocument.kinds.is_(None), anywhere),
        )

    def how_well(self) -> Any:
        own = self._parts(_OWN)
        whens = [(_meets(own[TYPED]), TYPED)]
        if own[SAME]:
            whens.append((_meets(own[SAME]), SAME))
        if self.unit.what == GOODS:
            whens.append((_one_of(self.codes), KIND))
        if own[BEGINS]:
            whens.append((_meets(own[BEGINS]), BEGINS))
        if own[ALIKE]:
            whens.append((_meets(own[ALIKE]), ALIKE))
        whens.append((self.is_there(), OF_CATEGORY))
        return case(*whens, else_=0)


@dataclass(slots=True)
class Plan:
    """What a search looks for."""

    words: Words
    must: list[_Wanted]
    may: list[_Wanted]
    head: tuple[str, ...]
    # Words that no goods here have, beside goods that are found without them.
    without: list[str]

    def is_there(self) -> Any:
        return and_(true(), *(one.is_there() for one in self.must))

    def with_less(self) -> Plan | None:
        """No goods have every word: those that were asked for, and what of the rest they have.
        None where the words do not say what is looked for."""
        kept = [one for one in self.must if set(one.codes) & set(self.head)]
        rest = [one for one in self.must if one not in kept]
        if not kept or not rest:
            return None
        lacking = [" ".join(one.unit.words) for one in rest]
        return replace(self, must=kept, may=[*self.may, *rest], without=[*self.without, *lacking])

    def is_exactly(self) -> Any:
        """Of two that fit, a camera before a webcam for who looks for a camera."""
        return case((_one_of([f"={code}" for code in self.head]), 1), else_=0)

    def fits(self) -> Any:
        """2: the goods that were asked for. 1: nobody can tell. 0: goods of another kind."""
        if not self.head:
            return literal(1, Integer)
        return case(
            (_one_of(self.head), 2),
            (or_(SearchDocument.kinds.is_(None), _one_of(self._perhaps())), 1),
            else_=0,
        )

    def _perhaps(self) -> list[str]:
        """What says less than was asked for: "a charger" for who looks for a laptop's, and
        what a name may mean."""
        wider = {code for one in self.head for code in self.words.meanings[one].broader}
        return [*(f"={code}" for code in wider), *(f"?{code}" for code in self.head)]

    def around(self) -> Any:
        """How much of what stands around the goods is there; what says the opposite ("for men")
        counts against it."""
        score: Any = literal(0, Integer)
        for one in self.may:
            score = score + case((one.is_there(), 2), else_=0)
            against = {other for code in one.codes for other in OPPOSITE.get(code, ())}
            if against:
                parts = [_phrase(roots, _OWN) for roots in self.words.same(sorted(against))]
                score = score - case((and_(_meets(parts), ~one.is_there()), 3), else_=0)
        return score

    def how_well(self) -> Any:
        grades = [one.how_well() for one in self.must]
        return func.least(*grades) if len(grades) > 1 else grades[0]

    def near(self, db: Session) -> Any | None:
        """How near other goods are, for when nothing fits; 0 for what is not near at all."""
        whens: list[tuple[Any, int]] = []
        if self.head:
            whens.append((_one_of(self.head), 5))
        some = [one for one in (*self.must, *self.may) if one.unit.what in (None, GOODS)]
        if some:
            whens.append((or_(*(_meets(part for number, several in one._parts(_OWN).items()
                                       if number != BEGINS for part in several)
                                for one in some)), 4))  # fmt: skip
        if self.head:
            above = self.words.above(self.head) - set(self.head)
            if above:
                whens.append((_one_of(above), 3))
            slugs = {self.words.meanings[code].category for code in self.head} - {None, "other"}
            paths = list(db.scalars(select(Category.path).where(Category.slug.in_(slugs))))
            if paths:
                whens.append(
                    (
                        or_(*(or_(SearchDocument.category_path == path,
                                  SearchDocument.category_path.startswith(f"{path}/"))
                              for path in paths)),
                        2,
                    )
                )  # fmt: skip
        return case(*whens, else_=0) if whens else None


def _brands_among(db: Session, words: Sequence[str]) -> frozenset[str]:
    """A word that is a brand here names no fruit: Apple."""
    return frozenset(
        db.scalars(select(func.lower(Brand.name)).where(func.lower(Brand.name).in_(words)))
    )


def _bare(word: str) -> str:
    """Without "of": የትግራይ, yetecno."""
    if word.startswith("ye") and len(word) >= 6:
        return word[2:]
    return root(word) if word[0] == "የ" else word


def _shop_words(db: Session, typed: Sequence[str]) -> dict[str, tuple[bool, list[str]]]:
    """For each word: whether some product has it, and else which of their words were meant."""
    out: dict[str, tuple[bool, list[str]]] = {}
    for word in typed:
        bare = _bare(word)
        shares = SearchShopWord.near.bool_op("&&")(
            cast(literal(near_keys(bare), ARRAY(Text)), ARRAY(Text))
        )
        # Those with the very same consonants first: many words share two of them.
        sounds = SearchShopWord.near.bool_op("@>")(
            cast(literal([skeleton(bare)], ARRAY(Text)), ARRAY(Text))
        )
        found = list(
            db.scalars(
                select(SearchShopWord.word)
                .where(or_(SearchShopWord.word.in_({word, root(word)}), shares))
                .order_by(
                    SearchShopWord.word.in_({word, root(word)}).desc(), sounds.desc(),
                    SearchShopWord.word,
                )
                .limit(_COMPARED)
            )
        )  # fmt: skip
        is_theirs = any(root(one) == root(word) for one in found)
        if is_theirs:
            # The same name in the other letters: ቴክኖ, Tecno.
            found = [one for one in found if one.isascii() != word.isascii()]
            alike = [one for one, far in nearest(bare, found) if far <= _SAME_NAME]
        else:
            alike = [one for one, _ in nearest(bare, found) if not is_another_word(bare, one)]
        out[word] = (is_theirs, alike)
    return out


def _begins_one_of_theirs(db: Session, word: str) -> bool:
    return len(word) >= 3 and bool(
        db.scalar(select(SearchShopWord.word).where(SearchShopWord.word.startswith(word)).limit(1))
    )


def plan(db: Session, normalized: str, *, typing: bool = False) -> Plan | None:
    """`typing`: the last word may be only its beginning."""
    words = current(db)
    typed = normalized.split(" ")[:MAX_WORDS]
    units = words.read(" ".join(typed), near=True, as_they_are=_brands_among(db, typed))
    heads = words.heads(units)
    said = [unit for unit in units if unit.what != FILLER and any(len(w) > 1 for w in unit.words)]
    units = said or units
    if not units:
        return None

    # A word that the list does not know, or knows only by guessing: the shops may have it.
    guessed = [unit for unit in units if len(unit.words) == 1 and (not unit.codes or unit.meant)]
    asked = [
        unit.words[0]
        for unit in guessed
        if not _has_digit(unit.words[0]) and len(unit.words[0]) > 1
    ]
    theirs = _shop_words(db, asked)
    wanted: list[_Wanted] = []
    for unit in units:
        is_theirs, alike = (
            theirs.get(unit.words[0], (False, [])) if unit in guessed else (False, [])
        )
        completes = any(one.startswith(unit.words[0]) for one in unit.meant)
        if unit.meant and (
            is_theirs or (not completes and _begins_one_of_theirs(db, unit.words[0]))
        ):
            # "sams" is the beginning of a name that is here, and no slip for "sim".
            unit.codes, unit.meant, unit.what = (), (), None
        elif unit.meant and alike:
            by_list = min(distance(unit.words[0], one) for one in unit.meant)
            by_shops = min(distance(unit.words[0], one) for one in alike)
            if by_shops + 0.2 < by_list:
                unit.codes, unit.meant, unit.what = (), (), None
        is_last = unit is units[-1]
        begins: list[str] = []
        becomes: list[str] = []
        if len(unit.words) == 1 and (not unit.codes or unit.meant or (typing and is_last)):
            begins = [unit.words[0]] if len(unit.words[0]) > 1 else []
            if typing and not unit.codes and not is_theirs and not alike and is_last:
                # "charg": what it may become. Nobody has said yet what they look for.
                becomes = words.begins(unit.words[0])
        also = [tuple(root(word) for word in one.split(" ")) for one in unit.also]
        for expansion in unit.also:
            more = [found for found in words.read(expansion) if found.codes and found.what == GOODS]
            if len(more) == 1:
                unit.codes, unit.what = (*unit.codes, *more[0].codes), GOODS
        same = words.same([*unit.codes, *becomes])
        same += [("".join(one),) for one in same if len(one) == 2]
        wanted.append(_Wanted(unit, same, begins, [root(one) for one in alike], also))

    head = tuple(dict.fromkeys(code for unit in heads for code in unit.codes))
    without: list[str] = []
    must: list[_Wanted] = []
    behind = False
    for one in wanted:
        unit = one.unit
        if any(unit is other for other in heads):
            behind = True
            if unit is heads[-1]:
                if len(heads) > 1:  # a spoon and a fork: either is an answer
                    one.unit = replace(unit, codes=head)
                    one.same = [*words.same(head), *one.same]
                one.wider = [f"={code}" for own in head for code in words.meanings[own].broader]
                must.append(one)
        elif unit.what == BRAND or (unit.what == GOODS and not heads):
            must.append(one)
        elif unit.what == HEAD and heads and not behind:
            continue  # a filing cabinet: what it is comes after
        elif unit.what in (None, HEAD) and not unit.codes and not _is_number(unit):
            word = unit.words[0]
            is_theirs, alike = theirs.get(word, (True, []))
            of_something = word[0] == "የ" or word.startswith("ye")
            if is_theirs or unit.also or (not heads and not (of_something and len(wanted) > 1)):
                must.append(one)
            elif not alike and _begins_one_of_theirs(db, word):
                must.append(one)  # "sams phone": somebody stopped in the middle of a name
            elif not alike and not of_something:
                # A brand that nobody sells: the goods are shown, and that it is missing.
                without.append(word)
    if not must:
        must = wanted
    may = [one for one in wanted if not any(one is other for other in must)]
    return Plan(words, must, may, head, without)


def _has_digit(word: str) -> bool:
    return any(char.isdigit() for char in word)


def _is_number(unit: Unit) -> bool:
    """13, 42, 128gb, 20w: it says which one, and not what."""
    word = unit.words[0]
    rest = word.lstrip("0123456789")
    return (
        len(unit.words) == 1
        and rest != word
        and (not rest or rest in UNITS_OF_MEASURE or rest in _NTH)
    )


_NTH = frozenset({"th", "st", "nd", "rd", "gna", "ኛ"})

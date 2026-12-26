"""Words of the market: which of them mean the same, and what a name is a name of (D-169).

`words.tsv` goes with the program: everyday shopping words in English, in Amharic letters and
in Amharic as people type it with Latin letters. One line is one meaning. What MarkX's staff
wrote about a meaning (`search_words`) takes the place of its line, and a word that staff
wrote belongs to staff's meanings alone.

Three things are asked of it:

* **`Words.read`** cuts what somebody typed, or the name of a product, into units: the
  longest words that have one meaning ("washing machine", "የእጅ ቦርሳ"), and what is left as it is.
* **`Words.kinds_of`** says what a product is by its name: the last thing that is named, before
  "for" and "with". A phone charger is a charger, in both languages.
* **`nearest`** finds the words that were meant by one with a small mistake, or that sound alike
  in the other letters.

**Roots.** ጫማ, ጫማዎች, የጫማ and ጫማው are one word here, and so are "shoe" and "shoes". The rules are few
and take the same pieces off everywhere: what they make of a word is compared, and never shown.
"""

from __future__ import annotations

import csv
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from itertools import product
from pathlib import Path

from markx.core.ethiopic import detect_script, is_ethiopic_char, normalize_text

GOODS = "goods"
# What stands around the goods: said of them, never sold by itself.
AROUND = ("who", "colour", "material", "size", "condition")
FILLER, HEAD = "filler", "head"
WHAT = (GOODS, *AROUND, FILLER, HEAD)
ENGLISH, AMHARIC, LATIN = "en", "am", "la"

LONGEST_TERM = 5
OPPOSITE = {"women": ("men", "boy"), "men": ("women", "girl"), "girl": ("boy", "men"),
            "boy": ("girl", "women")}  # fmt: skip


# -- roots ---------------------------------------------------------------------------------

_FIRST_ORDER = 0x1200
# The small words that Amharic writes together with the next one: of, for, in, from.
_BEGINNINGS = frozenset("የለበከ")
_IRREGULAR = {
    "women": "woman", "men": "man", "knives": "knife", "shelves": "shelf", "scarves": "scarf",
    "leaves": "leaf", "loaves": "loaf", "teeth": "tooth", "feet": "foot", "buses": "bus",
    "shoes": "shoe", "wives": "wife",
}  # fmt: skip


def _order(char: str) -> int:
    return (ord(char) - _FIRST_ORDER) % 8


def _in_order(char: str, order: int) -> str:
    return chr(ord(char) - _order(char) + order)


def _amharic_end(word: str) -> str:
    """Without one small ending, or the word itself."""
    if len(word) < 3:
        return word
    last, rest = word[-1], word[:-1]
    # What stays must be a word: ቡና is coffee, and so is it in የቡና.
    stays = len(rest) - (rest[0] in _BEGINNINGS)
    if last in "ንና" and stays >= 2:  # the object; "and"
        return rest
    if last == "ቹ":  # the shoes: ጫማዎቹ
        return rest + "ች"
    if last == "ች":
        if rest[-1] in "ዎወ" and len(rest) >= 3:  # ጫማዎች
            return rest[:-1]
        if _order(rest[-1]) == 6:  # ልጆች, from ልጅ
            return rest[:-1] + _in_order(rest[-1], 5)
        return word
    if last == "ው" and _order(rest[-1]) not in (5,):  # ጫማው
        return rest
    if _order(last) == 1 and len(word) >= 3:  # ስልኩ, from ስልክ
        return rest + _in_order(last, 5)
    return word


def _amharic_root(word: str) -> str:
    for _ in range(4):
        shorter = _amharic_end(word)
        if shorter == word:
            break
        word = shorter
    for _ in range(2):
        if len(word) < 3 or word[0] not in _BEGINNINGS:
            break
        word = word[1:]
    return word


def _english_root(word: str) -> str:
    if word in _IRREGULAR:
        return _IRREGULAR[word]
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith("ie"):  # cookie, as cookies
        return word[:-2] + "y"
    if len(word) < 4 or not word.endswith("s") or word.endswith(("ss", "us", "is")):
        return word
    if word.endswith(("sses", "xes", "ches", "shes", "oes")):
        return word[:-2]
    return word[:-1]


@lru_cache(maxsize=50_000)
def root(word: str) -> str:
    """One normalised word without its small beginnings and endings."""
    if any(char.isdigit() for char in word):
        return word
    return _amharic_root(word) if is_ethiopic_char(word[0]) else _english_root(word)


def _latin_forms(word: str) -> list[str]:
    """Amharic in Latin letters has the same beginnings and endings: yesetoch, chamawoch."""
    forms = [word]
    for ending in ("wochi", "woch", "ochi", "och"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            forms.append(word[: -len(ending)])
            break
    for form in tuple(forms):
        if form.startswith(("ye", "le", "be", "ke")) and len(form) >= 5:
            forms.append(form[2:].lstrip("'"))
    return forms


def split(text: str) -> list[str]:
    """Normalised words; the lone "s" of "women's" is none."""
    words = normalize_text(text).split(" ") if text else []
    return [word for word in words if word and word != "s"]


# -- how a word sounds ---------------------------------------------------------------------

_CONSONANTS = (
    "h", "l", "h", "m", "s", "r", "s", "S", "k", "k", "k", "k", "b", "b", "t", "C",
    "h", "h", "n", "n", "", "k", "k", "h", "h", "w", "", "z", "j", "y", "d", "d",
    "j", "g", "g", "g", "t", "C", "p", "s", "s", "f", "p",
)  # fmt: skip
_VOWELS = ("e", "u", "i", "a", "e", "", "o", "a")
_LATIN_SOUNDS: tuple[tuple[str, str], ...] = (
    ("tch", "C"), ("ch", "C"), ("sh", "S"), ("ck", "k"), ("ph", "f"), ("ts", "s"), ("tz", "s"),
    ("ny", "n"), ("gn", "n"), ("zh", "j"), ("th", "t"), ("qu", "kw"), ("q", "k"), ("x", "ks"),
    ("v", "b"), ("ee", "i"), ("oo", "u"),
)  # fmt: skip
_SOFT_C = re.compile(r"c(?=[eiy])")
_VOWEL = frozenset("aeiou")
_ALIKE = {
    frozenset(pair) for pair in ("bp", "dt", "kg", "sz", "sS", "CS", "mn", "jz", "lr", "fp", "jC",
                                 "Ct", "Sj", "wb", "hk", "jg", "fb")
}  # fmt: skip


@lru_cache(maxsize=50_000)
def sound(word: str) -> str:
    """A word of either letters as it sounds, vowels included."""
    out: list[str] = []
    if detect_script(word) == "ethiopic":
        for char in word:
            if not is_ethiopic_char(char):
                out.append(char)
                continue
            row, order = divmod(ord(char) - _FIRST_ORDER, 8)
            consonant = _CONSONANTS[row] if row < len(_CONSONANTS) else ""
            vowel = _VOWELS[order]
            if not consonant and order == 0:
                vowel = "a"  # አ
            out.append(consonant + vowel)
        text = "".join(out)
    else:
        text = word
        for source, target in _LATIN_SOUNDS:
            text = text.replace(source, target)
        text = _SOFT_C.sub("s", text).replace("c", "k")
    once: list[str] = []
    for char in text:
        if not once or once[-1] != char:
            once.append(char)
    return "".join(once)


def skeleton(word: str) -> str:
    return "".join(char for char in sound(word) if char not in _VOWEL and char not in "wy")


def near_keys(word: str) -> list[str]:
    """What two words that sound nearly alike have in common: their consonants, or all but one."""
    bare = skeleton(word)
    if len(bare) < 2:
        return [f"={sound(word)}"]
    keys = {bare}
    if len(bare) >= 3:
        keys.update(bare[:i] + bare[i + 1 :] for i in range(len(bare)))
    return sorted(keys)


def _swap(a: str, b: str) -> float:
    if a == b:
        return 0.0
    if a in _VOWEL and b in _VOWEL:
        return 0.3
    if a in _VOWEL or b in _VOWEL:
        return 0.7 if (a in "wy" or b in "wy") else 1.2
    return 0.5 if frozenset((a, b)) in _ALIKE else 1.0


def _gap(char: str) -> float:
    return 0.3 if char in _VOWEL else 0.45 if char in "wyh" else 0.9


def _weighted(a: str, b: str) -> float:
    before: list[float] = []
    row = [0.0]
    for char in b:
        row.append(row[-1] + _gap(char))
    for i, x in enumerate(a, 1):
        last, before2, before = row, before, row
        row = [last[0] + _gap(x)]
        for j, y in enumerate(b, 1):
            best = min(last[j] + _gap(x), row[j - 1] + _gap(y), last[j - 1] + _swap(x, y))
            if i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y and x != y:
                best = min(best, before2[j - 2] + 0.7)
            row.append(best)
        del before2
    return row[-1]


def _letters(a: str, b: str) -> int:
    before: list[int] = []
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        before2, before = before, row
        row = [i]
        for j, y in enumerate(b, 1):
            best = min(before[j] + 1, row[j - 1] + 1, before[j - 1] + (x != y))
            if i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                best = min(best, before2[j - 2] + 1)
            row.append(best)
    return row[-1]


def distance(typed: str, meant: str) -> float:
    """How far apart two words are: 0 when they sound the same, 1 for one other consonant."""
    a, b = sound(typed), sound(meant)
    far = _weighted(a, b)
    if detect_script(typed) == detect_script(meant):
        # A slip of the finger does not follow the sound.
        far = min(far, _letters(typed, meant) * 0.95)
    return far + (0.25 if a[:1] != b[:1] else 0.0)


def farthest(typed: str) -> float:
    """How far a word may be from what somebody typed and still be meant."""
    return min(0.2 + 0.2 * len(sound(typed)), 2.0)


def nearest(typed: str, words: Iterable[str], most: int = 4) -> list[tuple[str, float]]:
    """The words that were meant, the nearest first: none that is much farther than the best."""
    limit = farthest(typed)
    found = sorted((far, word) for word in words if (far := distance(typed, word)) <= limit)
    if not found:
        return []
    best = found[0][0]
    return [(word, far) for far, word in found if far <= best + 0.25][:most]


# -- the list ------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Meaning:
    code: str
    what: str
    category: str | None
    broader: str | None
    english: tuple[str, ...]
    amharic: tuple[str, ...]
    latin: tuple[str, ...]
    is_active: bool = True

    def terms(self) -> list[tuple[str, str]]:
        return [
            *((ENGLISH, term) for term in self.english),
            *((AMHARIC, term) for term in self.amharic),
            *((LATIN, term) for term in self.latin),
        ]


FILE = Path(__file__).parent / "words.tsv"


def _several(text: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in text.split(";") if part.strip())


@lru_cache(maxsize=1)
def shipped() -> dict[str, Meaning]:
    """The list as this version of MarkX has it."""
    with FILE.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file, delimiter="\t", quoting=csv.QUOTE_NONE))
    return {
        row["code"]: Meaning(
            row["code"], row["what"], row["category"] or None, row["broader"] or None,
            _several(row["english"]), _several(row["amharic"]), _several(row["latin"]),
        )
        for row in rows
    }  # fmt: skip


@dataclass(slots=True)
class Unit:
    """One or more words that belong together."""

    words: tuple[str, ...]
    # The meanings they have; none for a word that the list does not know.
    codes: tuple[str, ...] = ()
    # The words that were meant, when they were typed with a small mistake.
    meant: tuple[str, ...] = ()
    what: str | None = None
    # "for", or a word written together with it: what follows is no longer the goods.
    opens_rest: bool = False
    # What staff added for exactly these words (AD-07).
    also: tuple[str, ...] = ()

    @property
    def roots(self) -> tuple[str, ...]:
        return tuple(root(word) for word in self.words)


_OPENS_REST = frozenset(
    {"for", "with", "without", "in", "from", "ያለው", "ያላቸው", "ያለ", "yale", "yalew"}
)
_JOINS = frozenset({"and", "plus", "or", "እና", "ena", "ina"})


@dataclass(slots=True)
class Words:
    meanings: dict[str, Meaning]
    # term as typed, normalised -> what searching it also searches
    also: Mapping[str, str] = field(default_factory=dict)
    _index: dict[tuple[str, ...], dict[str, set[str]]] = field(init=False)
    _joined: dict[str, tuple[str, ...]] = field(init=False)
    _tokens: dict[str, None] = field(init=False)
    _near: dict[str, list[str]] = field(init=False)
    _above: dict[str, frozenset[str]] = field(init=False)
    _classes: frozenset[str] = field(init=False)

    def __post_init__(self) -> None:
        self._index, self._joined, self._tokens, self._near = {}, {}, {}, defaultdict(list)
        for one in self.meanings.values():
            if not one.is_active:
                continue
            for language, term in one.terms():
                key = tuple(root(word) for word in split(term))
                if not key or len(key) > LONGEST_TERM:
                    continue
                self._index.setdefault(key, {}).setdefault(one.code, set()).add(language)
                if len(key) > 1:
                    self._joined.setdefault("".join(key), key)
                for word in split(term):
                    self._tokens.setdefault(root(word))
        for token in self._tokens:
            for near in near_keys(token):
                self._near[near].append(token)
        self._above = {}
        for code in self.meanings:
            chain, at = [], self.meanings[code].broader
            while at and at in self.meanings and at not in chain and at != code:
                chain.append(at)
                at = self.meanings[at].broader
            self._above[code] = frozenset(chain)
        self._classes = frozenset(code for chain in self._above.values() for code in chain)

    # -- meanings --------------------------------------------------------------------------

    def above(self, codes: Iterable[str]) -> set[str]:
        """These meanings and every broader one."""
        out = set(codes)
        for code in tuple(out):
            out |= self._above.get(code, frozenset())
        return out

    def is_class(self, code: str) -> bool:
        """Something of several kinds: furniture, jewellery."""
        return code in self._classes

    def same(self, codes: Iterable[str]) -> list[tuple[str, ...]]:
        """Every way to say these meanings, as roots. A word that is another English word when
        it is written in a name ("set", which is also ሴት) is left out."""
        out: dict[tuple[str, ...], None] = {}
        for code in codes:
            for language, term in self.meanings[code].terms():
                key = tuple(root(word) for word in split(term))
                if not key or len(key) > LONGEST_TERM:
                    continue
                if language == LATIN and any(
                    other != code and ENGLISH in languages
                    for other, languages in self._index.get(key, {}).items()
                ):
                    continue
                out.setdefault(key)
        return list(out)

    def knows(self, word: str) -> bool:
        return root(word) in self._tokens

    def _forms(self, word: str, near: bool) -> list[tuple[str, bool]]:
        """The roots a word may stand for, and whether each was typed or only meant."""
        plain = [root(word)]
        if word[0].isascii():
            plain += [root(form) for form in _latin_forms(word)]
        known = [form for form in dict.fromkeys(plain) if form in self._tokens]
        if known or not near or any(char.isdigit() for char in word) or len(sound(word)) < 3:
            return [(form, False) for form in known or plain[:1]]
        candidates = {
            token
            for form in dict.fromkeys(plain)
            for key in near_keys(form)
            for token in self._near.get(key, ())
        }
        found: dict[str, float] = {}
        for form in dict.fromkeys(plain):
            for token, far in nearest(form, candidates):
                found[token] = min(far, found.get(token, 9.0))
        if found:
            best = min(found.values())
            meant = [token for token, far in sorted(found.items(), key=lambda one: (one[1], one[0]))
                     if far <= best + 0.25]  # fmt: skip
            return [(plain[0], False), *((token, True) for token in meant[:6])]
        return [(plain[0], False)]

    def begins(self, word: str) -> list[str]:
        """Meanings with a word that begins like this one: somebody is still typing."""
        if len(word) < 3:
            return []
        codes: dict[str, None] = {}
        for key, found in self._index.items():
            if len(key) == 1 and key[0].startswith(word):
                for code in found:
                    if self.meanings[code].what == GOODS:
                        codes.setdefault(code)
        return list(codes)[:12]

    # -- reading ---------------------------------------------------------------------------

    def read(
        self, text: str, *, near: bool = False, as_they_are: frozenset[str] = frozenset()
    ) -> list[Unit]:
        """`near`: also what was typed with a mistake. `as_they_are`: words that name something
        else in this shop, a brand; and words of goods that need no other reading."""
        words = split(text)
        units: list[Unit] = []
        forms = [
            [(root(word), False)] if word in as_they_are else self._forms(word, near)
            for word in words
        ]
        at = 0
        while at < len(words):
            unit = None
            for length in range(min(LONGEST_TERM, len(words) - at), 0, -1):
                if any(word in as_they_are for word in words[at : at + length]):
                    if length == 1:
                        unit = Unit((words[at],), also=self._also((words[at],)))
                    continue
                unit = self._unit(tuple(words[at : at + length]), forms[at : at + length])
                if unit is not None:
                    break
            unit = unit or Unit((words[at],), also=self._also((words[at],)))
            units.append(unit)
            at += len(unit.words)
        self._decide(units)
        return units

    def _also(self, words: tuple[str, ...]) -> tuple[str, ...]:
        found = self.also.get(" ".join(words))
        return (found,) if found else ()

    def _unit(
        self, words: tuple[str, ...], forms: Sequence[Sequence[tuple[str, bool]]]
    ) -> Unit | None:
        codes: dict[str, None] = {}
        meant: tuple[str, ...] = ()
        # What was typed comes before what may have been meant.
        ways = sorted(product(*forms), key=lambda way: sum(is_meant for _, is_meant in way))
        for way in ways:
            guessed = any(is_meant for _, is_meant in way)
            if codes and guessed and not meant:
                break
            key = tuple(form for form, _ in way)
            found = self._index.get(key)
            if found is None and len(words) <= 2:
                together = "".join(key)  # head phone; powerbank
                found = self._index.get(self._joined.get(together, (together,)))
            if found:
                for code in found:
                    codes.setdefault(code)
                if guessed:
                    meant = (*meant, " ".join(key))
        also = self._also(words)
        if not codes:
            return Unit(words, also=also) if also else None
        unit = Unit(words, tuple(codes), meant, also=also)
        return unit

    def _languages(self, unit: Unit, code: str) -> set[str]:
        for key in (unit.roots, *(tuple(one.split(" ")) for one in unit.meant)):
            found = self._index.get(key, {}).get(code)
            if found:
                return found
        if all(word[0].isascii() for word in unit.words):
            return {LATIN}
        return {AMHARIC}

    def _decide(self, units: list[Unit]) -> None:
        """A word of two meanings in two languages ("set") has the one of the words beside it;
        alone it is English. And what each unit is."""
        speaks = {ENGLISH: 0, LATIN: 0}
        for unit in units:
            languages = {tuple(sorted(self._languages(unit, code))) for code in unit.codes}
            if len(languages) == 1:
                (only,) = languages
                if len(only) == 1 and only[0] in speaks:
                    speaks[only[0]] += 1
        for unit in units:
            if len(unit.codes) > 1:
                by = {code: self._languages(unit, code) for code in unit.codes}
                prefer = LATIN if speaks[LATIN] > speaks[ENGLISH] else ENGLISH
                chosen = [code for code in unit.codes if prefer in by[code]]
                if chosen and any(not (by[code] & {prefer}) for code in unit.codes):
                    unit.codes = tuple(chosen)
            whats = {self.meanings[code].what for code in unit.codes}
            if GOODS in whats:
                unit.codes = tuple(c for c in unit.codes if self.meanings[c].what == GOODS)
                unit.what = GOODS
            elif whats:
                unit.what = next(what for what in (*AROUND, FILLER, HEAD) if what in whats)
                unit.codes = tuple(c for c in unit.codes if self.meanings[c].what == unit.what)
            if unit.what in (FILLER, HEAD):
                unit.codes = ()
            first = unit.words[0]
            unit.opens_rest = first in _OPENS_REST or (
                # ቻርጀር ለስልክ: a charger for a phone.
                first[0] == "ለ" and len(unit.words) == 1 and len(first) >= 3 and bool(unit.codes)
                and root(first) == root(first[1:]) and root(first) != first
            )  # fmt: skip

    def _heads(self, units: Sequence[Unit]) -> list[Unit]:
        """The units that say what it is: the last goods of each part that "and" joins, before
        the first "for"."""
        heads: list[Unit] = []
        last: Unit | None = None
        for number, unit in enumerate(units):
            if unit.opens_rest and (last is not None or heads):
                if (
                    unit.what != GOODS
                    or number + 1 == len(units)
                    or not any(
                        one.what == GOODS and not one.opens_rest for one in units[number + 1 :]
                    )
                ):
                    break
                # ለስልክ ቻርጀር: what it is for stands first.
                continue
            if len(unit.words) == 1 and unit.words[0] in _JOINS:
                if last is not None:
                    heads.append(last)
                last = None
            elif unit.what == GOODS and not unit.opens_rest:
                last = unit
            elif unit.what == HEAD and last is not None:
                last = Unit(unit.words)  # another thing, and not in the list
        if last is not None:
            heads.append(last)
        return heads

    def head(self, units: Sequence[Unit]) -> Unit | None:
        """What somebody looks for; None when the list does not say."""
        heads = self._heads(units)
        return heads[-1] if heads and heads[-1].codes else None

    def kinds_of(self, name: str, brand: str | None = None) -> tuple[set[str], bool]:
        """What a thing with this name is, with every broader meaning; and whether the name
        says it. A name that says something the list does not know gives nothing, and True."""
        branded = frozenset(split(brand)) if brand else frozenset()
        heads = self._heads(self.read(name, as_they_are=branded))
        codes = {code for unit in heads for code in unit.codes}
        return self.above(codes), bool(heads)

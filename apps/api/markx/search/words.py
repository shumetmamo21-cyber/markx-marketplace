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
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Container, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import lru_cache
from itertools import pairwise, product
from pathlib import Path

from markx.core.ethiopic import detect_script, is_ethiopic_char, normalize_text

GOODS = "goods"
# What stands around the goods: said of them, never sold by itself.
AROUND = ("who", "colour", "material", "size", "condition")
# A name that must be there, as people write it in both letters.
BRAND = "brand"
FILLER, HEAD = "filler", "head"
WHAT = (GOODS, *AROUND, BRAND, FILLER, HEAD)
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
    "shoes": "shoe", "wives": "wife", "canvas": "canvas", "atlas": "atlas", "christmas": "christmas",
}  # fmt: skip
# Words that begin like "of", "for", "in" or "from" and are whole: በቆሎ is corn, and ቆሎ roasted barley.
_WHOLE = frozenset({"በቆሎ", "በሶ", "ከበሮ", "ለውዝ", "በርበሬ", "ከሰል", "በገና", "ከረሜላ", "ለስላሳ", "በረኪና", "ከረጢት",
                    "በርጩማ", "በረዶ", "ከተማ", "በቅሎ", "ከረባት"})  # fmt: skip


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
    if last == "ና" and stays >= 2:  # "and"
        return rest
    # The object: only behind another ending, for ፍሬን is a brake and ፍሬ a fruit.
    if last == "ን" and (rest[-1] in "ውችዎ" or _order(rest[-1]) == 1) and stays >= 2:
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
        if len(word) < 3 or word[0] not in _BEGINNINGS or word in _WHOLE:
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
    out: list[str] = []
    for word in words:
        if out and out[-1] in _LOOSE and word[:1].isalpha():
            # ye goma, የ ቢሮ: "of" that stands by itself belongs to the next word.
            out[-1] += word
        elif word and (word != "s" or not out):
            out.append(word)
    return out


_LOOSE = frozenset({"ye", "የ"})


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
_Y_AS_A_VOWEL = re.compile(r"(?<=[^aeiou])y(?![aeiou])")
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
        text = _Y_AS_A_VOWEL.sub("i", text)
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
        return [f"={bare}"]
    keys = {bare}
    if len(bare) >= 3:
        keys.update(bare[:i] + bare[i + 1 :] for i in range(len(bare)))
    if word.isascii():
        # Two letters that make one sound may stand apart: cahma, for chama.
        plain = "".join(char for char in word if char not in _VOWEL)
        keys.add(f"#{plain}")
        if len(plain) >= 4:
            keys.update(f"#{plain[:i]}{plain[i + 1 :]}" for i in range(len(plain)))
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


def distance(typed: str, meant: str, *, by_letters: bool = False) -> float:
    """How far apart two words are: 0 when they sound the same, about 1 for one other
    consonant; `FAR` when nobody would mean the one by the other. `by_letters`: both are
    English, where another sound is another word ("learn", "yarn")."""
    a, b = sound(typed), sound(meant)
    alike = _weighted(a, b) + (0.25 if a[:1] != b[:1] else 0.0)
    far = alike if alike <= (0.4 if by_letters else 0.1 + 0.15 * len(a)) else FAR
    if detect_script(typed) == detect_script(meant):
        # A slip of the finger does not follow the sound.
        slips = _letters(typed, meant)
        # One Amharic letter is a whole syllable.
        if slips <= (1 if len(typed) < 8 else 2) and len(typed) >= (3 if typed.isascii() else 2):
            far = min(far, slips * 0.7)
        return far
    return far + 0.2


FAR = 9.0


def is_another_word(typed: str, meant: str) -> bool:
    """In a word of three Amharic letters another one makes another word: ቀለብ is food for an
    animal, and ቀለም a colour. Beside a word that goes with it, it may still be a slip."""
    return (
        not typed.isascii()
        and not meant.isascii()
        and len(typed) < 4
        and len(typed) == len(meant)
        and _weighted(sound(typed), sound(meant)) > 0.5
    )


# Two words that are about as near as each other may both have been meant.
MARGIN = 0.15


def nearest(
    typed: str,
    words: Iterable[str],
    most: int = 4,
    margin: float = MARGIN,
    english: Container[str] = (),
) -> list[tuple[str, float]]:
    """The words that were meant, the nearest first: none that is much farther than the best."""
    latin = typed.isascii()
    found = sorted(
        (far, word)
        for word in words
        if (far := distance(typed, word, by_letters=latin and word in english)) < FAR
    )
    if not found:
        return []
    best = found[0][0]
    return [(word, far) for far, word in found if far <= best + margin][:most]


# -- the list ------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Meaning:
    code: str
    what: str
    category: str | None
    broader: tuple[str, ...]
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
            row["code"], row["what"], row["category"] or None, _several(row["broader"]),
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
    is_brand: bool = False

    @property
    def roots(self) -> tuple[str, ...]:
        return tuple(root(word) for word in self.words)


_OPENS_REST = frozenset({"for", "with", "without", "in", "from", "ባለ", "bale", "ከነ"})
# "having": what stands before it is said of the goods. የሴቶች ሽቶ የአበባ መዓዛ ያለው is a perfume.
_HAVING = frozenset({"ያለው", "ያላቸው", "ያላት", "ያለበት", "ያለባቸው", "ያሉት", "የሚይዝ", "yalew", "yale"})
# How much of the goods, and not what: a pair of shoes, a box of chocolates.
_MEASURES_OF = frozenset({"pair", "set", "box", "pack", "packet", "bag", "bottle", "carton", "piece",
                          "jar", "can", "sack", "roll", "bundle", "cup", "tin", "basket"})  # fmt: skip
# Where a name goes on to something else.
_PARTS_OF_A_NAME = re.compile(r"[,;:()\[\]|/፣፤፡።•]|\s[-–—]\s")
_FORMATS = frozenset({"pdf", "ebook", "epub", "mp3", "audio", "ፒዲኤፍ"})
_INSIDE = frozenset({"ram", "rom", "ssd", "hdd", "storage", "memory", "ራም"})
_HOW_MANY = frozenset({"two", "three", "four", "five", "six", "dual", "ሁለት", "ሶስት", "ሦስት", "አራት",
                       "አምስት", "ስድስት", "hulet", "sost", "arat"})  # fmt: skip
_COVERS = frozenset({"cover", "covers", "case", "cases", "ከቨር", "ሽፋን", "kever", "shifan"})
# What stands behind a number: how much, and not what.
UNITS_OF_MEASURE = frozenset({
    "gb", "tb", "mb", "ml", "l", "kg", "g", "gm", "gram", "grams", "cm", "mm", "m", "w", "watt", "v",
    "volt", "mah", "inch", "inches", "in", "pcs", "pc", "pieces", "piece", "x", "k", "hz", "a", "ah",
    "litre", "litres", "liter", "liters", "kilo", "kilos", "meter", "meters", "metre", "metres", "years", "kifil", "ክፍል", "class",
    "year", "months", "month", "pages", "page", "sheets", "sheet", "pack", "person", "people", "size",
    "hours", "ኪሎ", "ኪ", "ግራም", "ግ", "ሊትር", "ሊ", "ሚሊ", "ሜትር", "ሜ", "ሳ", "ሴሜ", "ሳሜ", "ኢንች", "ፍሬ", "ጂቢ", "ጊባ",
    "ቴራ", "ዋት", "ቮልት", "ገጽ", "ዓመት", "አመት", "ወር", "ሰው", "ሰዎች", "ጥቅል", "ጥንድ", "እሽግ", "ፓኬት", "ቁጥር", "ሳይዝ", "ሰዓት",
})  # fmt: skip
# "ጫማ ቁጥር 41", "shirt size XL": says of the next word that it is a size, and nothing of the goods (D-209).
_SAYS_SIZE = frozenset({"size", "sizes", "number", "ቁጥር", "መጠን", "ሳይዝ"})
_SIZES = frozenset({"xs", "s", "m", "l", "xl", "xxl", "xxxl", "2xl", "3xl"})
_MORE_OF_IT = frozenset({"pro", "plus", "max", "ultra", "mini", "lite", "air", "premium", "series"})
_JOINS = frozenset({"and", "plus", "or", "እና", "ena", "ina"})


@dataclass(slots=True)
class Words:
    meanings: dict[str, Meaning]
    # term as typed, normalised -> what searching it also searches
    also: Mapping[str, str] = field(default_factory=dict)
    _index: dict[tuple[str, ...], dict[str, set[str]]] = field(init=False)
    # The same, for words exactly as they are written: glasses are for the eyes, a glass to drink.
    _exact: dict[tuple[str, ...], set[str]] = field(init=False)
    _joined: dict[str, tuple[str, ...]] = field(init=False)
    _tokens: dict[str, None] = field(init=False)
    # Single words with their place in the list, by the alphabet: for what somebody still types.
    _single: list[tuple[str, int]] = field(init=False)
    # Words of the list as they are written there, and those that are English alone.
    _written: set[str] = field(init=False)
    _english: set[str] = field(init=False)
    _near: dict[str, list[str]] = field(init=False)
    _above: dict[str, frozenset[str]] = field(init=False)
    _classes: frozenset[str] = field(init=False)

    def __post_init__(self) -> None:
        self._index, self._joined, self._tokens, self._near = {}, {}, {}, defaultdict(list)
        self._written, self._english, self._exact = set(), set(), {}
        latin: set[str] = set()
        for one in self.meanings.values():
            if not one.is_active:
                continue
            for language, term in one.terms():
                key = tuple(root(word) for word in split(term))
                if not key or len(key) > LONGEST_TERM:
                    continue
                self._index.setdefault(key, {}).setdefault(one.code, set()).add(language)
                self._exact.setdefault(tuple(split(term)), set()).add(one.code)
                if language == LATIN and len(key) > 1 and key[0].startswith("ye"):
                    # yoga mintaf, as yeyoga mintaf
                    short = (key[0][2:], *key[1:])
                    self._index.setdefault(short, {}).setdefault(one.code, set()).add(language)
                    self._tokens.setdefault(short[0])
                    latin.add(short[0])
                if len(key) > 1:
                    self._joined.setdefault("".join(key), key)
                    if len(key) == 2:
                        self._tokens.setdefault("".join(key))
                for word in split(term):
                    self._tokens.setdefault(root(word))
                    self._written.add(word)
                    if language == ENGLISH:
                        self._english.add(root(word))
                    elif language == LATIN:
                        latin.add(root(word))
        self._single = sorted(
            (key[0], place) for place, key in enumerate(self._index) if len(key) == 1
        )
        self._english -= latin
        # ለስልክ stands in the list within a longer word, and is still "for a phone".
        self._written -= {
            word for word in self._written if word[0] in "ለከበ" and word[1:] in self._written
        }
        for token in self._tokens:
            for near in near_keys(token):
                self._near[near].append(token)
        self._above = {}
        for code in self.meanings:
            chain: dict[str, None] = {}
            waiting = list(self.meanings[code].broader)
            while waiting:
                at = waiting.pop()
                if at in self.meanings and at != code and at not in chain:
                    chain[at] = None
                    waiting += self.meanings[at].broader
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

    def _forms(self, word: str, near: bool) -> list[tuple[str, int]]:
        """The roots a word may stand for: 0 as it was typed, 1 as it may have been meant, and
        more for what counts only within a longer word: another way to read a word that is right
        as it is, or one that is farther away."""
        plain = [root(word)]
        if word[0].isascii():
            plain += [root(form) for form in _latin_forms(word)]
        plain = list(dict.fromkeys(plain))
        known = [form for form in plain if form in self._tokens]
        typed = [(form, 0) for form in known or plain[:1]]
        if not near or any(char.isdigit() for char in word) or len(sound(word)) < 3:
            return typed
        candidates = {
            token for form in plain for key in near_keys(form) for token in self._near.get(key, ())
        }
        found: dict[str, float] = {}
        for form in plain:
            for token, far in nearest(form, candidates, most=12, margin=FAR, english=self._english):
                found[token] = min(far, found.get(token, FAR))
        ranked = sorted(((far, token) for token, far in found.items() if token not in known))
        if not ranked:
            return typed
        best = ranked[0][0]
        # Too short to guess what was meant, but beside another word.
        alone = not known and len(word) >= (4 if word.isascii() else 3)
        return [
            *typed,
            *(
                (
                    token,
                    1
                    if alone
                    and far <= best + MARGIN
                    and place < 6
                    and not is_another_word(plain[0], token)
                    else 3,
                )
                for place, (far, token) in enumerate(ranked[:12])
            ),
        ]

    def begins(self, word: str) -> list[str]:
        """Meanings with a word that begins like this one: somebody is still typing."""
        if len(word) < 3:
            return []
        codes: dict[str, None] = {}
        at = bisect_left(self._single, (word, 0))
        found = []
        while at < len(self._single) and self._single[at][0].startswith(word):
            found.append(self._single[at])
            at += 1
        # In the order of the list, as they are written there.
        for one, _ in sorted(found, key=lambda each: each[1]):
            for code in self._index[(one,)]:
                if self.meanings[code].what == GOODS:
                    codes.setdefault(code)
        return list(codes)[:12]

    def _perhaps(self, name: str, branded: frozenset[str]) -> set[str]:
        """In Amharic more is said behind the thing: ቀሚስ ... ጥልፍ is a dress with embroidery. A
        thing that stands bare and apart from the last one may be what it is."""
        out: set[str] = set()
        units = self.read(name, as_they_are=branded)
        for unit, after in pairwise(units):
            if (
                unit.what == GOODS
                and not unit.words[-1].isascii()
                and unit.words[-1][0] not in "የለከበ"
                and after.what != GOODS
            ):
                out.update(unit.codes)
        return out

    def together_with(self, kinds: set[str], category: Iterable[str]) -> set[str]:
        """What a category says of goods whose name says what they are: a dress among the
        traditional clothes is one of them. A speaker beside the TVs is none."""
        theirs = self.above(code for code in kinds if code[0] not in "=?")
        return {
            code
            for one in category
            if one[0] not in "=?" and self._above.get(one, frozenset()) & theirs
            for code in self.above([one])
        }

    # -- reading ---------------------------------------------------------------------------

    def read(
        self, text: str, *, near: bool = False, as_they_are: frozenset[str] = frozenset()
    ) -> list[Unit]:
        """`near`: also what was typed with a mistake. `as_they_are`: the brands here. One that is
        also the name of goods (Apple) names no goods."""
        words = split(text)
        as_they_are = frozenset(word for word in as_they_are if self._names_goods(word))
        units: list[Unit] = []
        forms = [
            [(root(word), 0)] if word in as_they_are else self._forms(word, near) for word in words
        ]
        # From the end: in both languages the thing itself stands last, so of two ways to cut
        # "a child's toy car" the one with "toy car" is right.
        end = len(words)
        while end > 0:
            last = words[end - 1]
            if end > 1 and last in UNITS_OF_MEASURE and words[end - 2][-1].isdigit():
                units.append(Unit((last,), what=FILLER))
                end -= 1
                continue
            behind = words[end] if end < len(words) else ""
            if end > 1 and last in _SAYS_SIZE and (behind[:1].isdigit() or behind in _SIZES):
                units.append(Unit((last,), what=FILLER))
                end -= 1
                continue
            unit = None
            for length in range(min(LONGEST_TERM, end), 0, -1):
                here = words[end - length : end]
                if any(word in as_they_are for word in here):
                    if length == 1:
                        unit = Unit((last,), also=self._also((last,)), is_brand=True)
                    continue
                unit = self._unit(tuple(here), forms[end - length : end])
                if unit is not None:
                    break
            unit = unit or Unit((last,), also=self._also((last,)))
            units.append(unit)
            end -= len(unit.words)
        units.reverse()
        self._only_how_much(units)
        self._decide(units)
        return units

    def _only_how_much(self, units: list[Unit]) -> None:
        """HP ProBook, 8GB RAM: how much of it is in the thing."""
        for before, unit in pairwise(units[1:]):
            if unit.words[0] in _INSIDE and before.words[-1][:1].isdigit():
                unit.codes, unit.meant, unit.what = (), (), FILLER

    def _is_goods(self, unit: Unit) -> bool:
        return any(self.meanings[code].what == GOODS for code in unit.codes)

    def _names_goods(self, word: str) -> bool:
        return any(self.meanings[code].what == GOODS for code in self._index.get((root(word),), ()))

    def _also(self, words: tuple[str, ...]) -> tuple[str, ...]:
        found = self.also.get(" ".join(words))
        return (found,) if found else ()

    def _unit(
        self, words: tuple[str, ...], forms: Sequence[Sequence[tuple[str, int]]]
    ) -> Unit | None:
        codes: dict[str, None] = {}
        meant: tuple[str, ...] = ()
        # What was typed comes before what may have been meant, and one slip before two.
        most = 13 if len(words) <= 2 else 4
        ways = sorted(
            product(*(form[:most] for form in forms)),
            key=lambda way: sum(slip for _, slip in way),
        )
        for way in ways:
            guessed = any(slip for _, slip in way)
            if (len(way) == 1 and way[0][1] == 3) or sum(slip > 0 for _, slip in way) > 1:
                continue
            if codes and guessed and not meant:
                break
            key = tuple(form for form, _ in way)
            found = self._index.get(key)
            if found is None and len(words) <= 2:
                together = "".join(key)  # head phone; powerbank
                found = self._index.get(self._joined.get(together, (together,)))
            if found:
                exact = self._exact.get(words, set()) if words[0].isascii() else set()
                for code in found:
                    if not exact or code in exact or guessed:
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
                if not any(self._is_goods(one) for one in units if one is not unit):
                    # samsung silk: somebody looks for a thing, and silk is only what one is of.
                    things = [c for c in unit.codes if self.meanings[c].what == GOODS]
                    if things and len(things) < len(unit.codes):
                        unit.codes = tuple(things)
                        by = {code: by[code] for code in things}
                chosen = [code for code in unit.codes if prefer in by[code]]
                if chosen and any(not (by[code] & {prefer}) for code in unit.codes):
                    unit.codes = tuple(chosen)
            whats = {self.meanings[code].what for code in unit.codes}
            if GOODS in whats:
                unit.codes = tuple(c for c in unit.codes if self.meanings[c].what == GOODS)
                unit.what = GOODS
            elif whats:
                unit.what = next(w for w in (BRAND, *AROUND, FILLER, HEAD) if w in whats)
                unit.codes = tuple(c for c in unit.codes if self.meanings[c].what == unit.what)
            if unit.what in (FILLER, HEAD):
                unit.codes = ()
            unit.opens_rest = unit.words[0] in _OPENS_REST or self._leans_on(unit)

    def _leans_on(self, unit: Unit) -> bool:
        """ለስልክ, ከወይራ ዘይት, lemekina: written together with "for", "from" or "with"."""
        first = unit.words[0]
        if first.startswith("ከነ") and len(first) >= 5:  # with its box
            return True
        if first in self._written and unit.what not in AROUND:
            return False
        if first[0] in "ለከበ":
            return len(first) >= 3
        return first.startswith("le") and len(first) >= 6 and root(first[2:]) in self._tokens

    def _heads(self, units: Sequence[Unit]) -> list[Unit]:
        """The units that say what it is: the last goods of each part that "and" joins, before
        the first "for"."""
        units = self._without_having(units)
        heads: list[Unit] = []
        last: Unit | None = None
        for number, unit in enumerate(units):
            words = unit.words
            before = last is not None or bool(heads)
            if words == ("of",) and last is not None and last.words[-1] not in _MEASURES_OF:
                break
            # ከ6 ወንበሮች ጋር: together with six chairs.
            with_it = words[0][:1] == "ከ" and any("ጋር" in one.words for one in units[number:])
            if before and (unit.opens_rest or with_it):
                break
            if before and number + 1 < len(units) and units[number + 1].what == GOODS and (
                words[0].isdigit() or words[0] in _HOW_MANY
            ):  # fmt: skip
                break  # ስልክ ሁለት ሲም: a phone, with two SIM cards
            if words[0] in ("for", "with", "without") and any(
                one.what in (None, HEAD) for one in units[:number]
            ):
                return []  # "shocks for a car": not in the list, and surely no car
            if len(words) == 1 and words[0] in _JOINS:
                if last is not None:
                    heads.append(last)
                last = None
            elif last is not None and words[0] in _MEASURES_OF and units[number - 1].what == FILLER:
                continue  # rice, 5 kg bag
            elif unit.what == GOODS and not (unit.opens_rest and len(words) == 1):
                last = self._of_two(last, unit)
                if words[-1][-1] == "ና" and words[-1] not in self._written:
                    heads.append(last)  # ራኬቶችና ኳሶች: rackets and balls
                    last = None
            elif last is not None and len(last.words) == 1 and last.words[0][0] == "የ" and (
                unit.what is None and not unit.words[0].isascii() and words[0][0] not in "የለከበ"
                and not any(char.isdigit() for char in words[0])
            ):  # fmt: skip
                last = Unit(words)  # የክራር ትምህርት: something of a krar
            elif last is not None and (
                unit.what == HEAD
                or (unit.what is None and words[0].isascii() and words[0].isalpha()
                    and len(words[0]) > 2 and last.words[-1].isascii() and not unit.is_brand
                    and words[0] not in _MORE_OF_IT)
            ):  # fmt: skip
                # Another thing, and not in the list: a TV bracket. In Amharic what stands
                # behind the goods tells how they are: ወንበር ተሽከርካሪ.
                last = Unit(words)
        if last is not None:
            heads.append(last)
        return heads

    def _of_two(self, last: Unit | None, unit: Unit) -> Unit:
        """Two things side by side: the second is what it is, unless it only says once more, and
        in a wider word, what the first said ("a novel book"), or is one of the words that
        make another thing of anything ("a sofa cover")."""
        if last is None or not last.codes:
            return unit
        if set(unit.codes) & self.above(last.codes):
            return last
        if unit.words[-1] in _FORMATS:  # recipes, PDF: both
            return replace(last, codes=(*last.codes, *unit.codes))
        if len(unit.words) == 1 and unit.words[0] in _COVERS:
            return Unit(unit.words)
        return unit

    def _without_having(self, units: Sequence[Unit]) -> list[Unit]:
        out: list[Unit] = []
        for unit in units:
            if len(unit.words) == 1 and unit.words[0] in _HAVING and len(out) > 1:
                said_of = out.pop()
                while len(out) > 1 and out[-1].words[0][0] == "የ" and said_of.what != "who":
                    out.pop()
            else:
                out.append(unit)
        return out

    def heads(self, units: Sequence[Unit]) -> list[Unit]:
        """What somebody looks for, one or several ("cup and saucer"); nothing when the list
        does not say."""
        heads = self._heads(units)
        return heads if all(one.codes for one in heads) else []

    def kinds_of(self, name: str, brand: str | None = None) -> tuple[set[str], bool]:
        """What a thing with this name is ("=shoe") and every broader meaning ("shoe"), what
        else it may be ("?shoe"); and whether the name says it. A name that says something the list does not know gives nothing, and True."""
        branded = frozenset(split(brand)) if brand else frozenset()
        for part in _PARTS_OF_A_NAME.split(name):
            heads = self._heads(self.read(part, as_they_are=branded))
            if heads:
                own = {code for unit in heads for code in unit.codes}
                perhaps = {f"?{code}" for code in self.above(self._perhaps(part, branded)) - own}
                if not own:
                    return set(), True
                return self.above(own) | {f"={code}" for code in own} | perhaps, True
        return set(), False

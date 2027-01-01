"""One product in several sizes and colours (D-209).

A shop's own product (D-114) may come in choices: by size, by colour, by both, or by a word of the
shop's own, such as litres. What they differ in stands on the product (`products.choices`), and each
choice is one version of it (`product_variants.choice`) with its own offer and its own pieces. The
shared catalogue has versions of another kind, by the attributes of its categories (D-006).

Here stand the usual sizes and colours to press, how a word is kept, and how a choice is called in
both languages. A common colour is kept by its code, whichever way the shop wrote it, so that "Black"
and ጥቁር are one colour and every buyer reads it in their own language.
"""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from markx.core.errors import ValidationFailed


class Kind(StrEnum):
    SIZE = "size"
    COLOUR = "colour"
    OWN = "own"


# PROVISIONAL (P-209-1): so many choices one product may have, so many ways it may differ in, and so
# long a word may be.
CHOICES_MAX = 60
WAYS_MAX = 2
WORD_MAX = 24

LETTERS = ("XS", "S", "M", "L", "XL", "XXL", "XXXL")
NUMBERS = tuple(str(n) for n in range(36, 47))

# The words of the search's own list (`search/words.tsv`).
COLOURS = {
    "black": {"en": "Black", "am": "ጥቁር"},
    "white": {"en": "White", "am": "ነጭ"},
    "grey": {"en": "Grey", "am": "ግራጫ"},
    "brown": {"en": "Brown", "am": "ቡናማ"},
    "beige": {"en": "Beige", "am": "ክሬም ቀለም"},
    "red": {"en": "Red", "am": "ቀይ"},
    "pink": {"en": "Pink", "am": "ሮዝ"},
    "orange": {"en": "Orange", "am": "ብርቱካናማ"},
    "yellow": {"en": "Yellow", "am": "ቢጫ"},
    "green": {"en": "Green", "am": "አረንጓዴ"},
    "blue": {"en": "Blue", "am": "ሰማያዊ"},
    "purple": {"en": "Purple", "am": "ሐምራዊ"},
    "gold": {"en": "Gold", "am": "ወርቃማ"},
    "silver": {"en": "Silver", "am": "ብርማ"},
}
# What else a shop may write for one of them, and its code.
_ALSO = (("ቡኒ", "brown"), ("ክሬም", "beige"))
_COLOUR_OF = {
    **{
        word.casefold(): code for code, names in COLOURS.items() for word in (code, *names.values())
    },
    **dict(_ALSO),
    "gray": "grey",
    "cream": "beige",
}

_NAMES = {Kind.SIZE: {"en": "Size", "am": "መጠን"}, Kind.COLOUR: {"en": "Colour", "am": "ቀለም"}}
# 41 is called a number in Amharic, and XL a size.
_NUMBER = {"en": "Size {word}", "am": "ቁጥር {word}"}
_SIZE = {"en": "Size {word}", "am": "መጠን {word}"}


@dataclass(frozen=True, slots=True)
class Differs:
    """What the choices of a product differ in; `name` only for a word of the shop's own."""

    kind: str
    name: str = ""


def cleaned(word: str) -> str:
    """Without what nobody sees: an invisible sign, or one that turns the words round."""
    seen = "".join(" " if unicodedata.category(one) == "Cc" else one for one in word)
    return " ".join("".join(one for one in seen if unicodedata.category(one) != "Cf").split())


def checked_ways(ways: Sequence[Differs]) -> list[Differs]:
    """What the shop said its product differs in, as it is kept."""
    out = [Differs(one.kind, cleaned(one.name) if one.kind == Kind.OWN else "") for one in ways]
    kinds = [one.kind for one in out]
    if not 1 <= len(out) <= WAYS_MAX or len(set(kinds)) != len(kinds) or set(kinds) - set(Kind):
        raise ValidationFailed(
            "choices_invalid", "Say what the choices differ in: size, colour or a word of your own."
        )
    if any(one.kind == Kind.OWN and not 1 <= len(one.name) <= WORD_MAX for one in out):
        raise ValidationFailed(
            "choices_word_missing", "Write the word of your own, for example: Litres."
        )
    return out


def kept(ways: Sequence[Differs], words: Sequence[str]) -> list[str]:
    """One choice as it is kept: a word for each way in which the product differs."""
    kept_words = [cleaned(word) for word in words]
    if len(kept_words) != len(ways) or not all(1 <= len(one) <= WORD_MAX for one in kept_words):
        raise ValidationFailed(
            "choice_word_invalid",
            f"Each size, colour or other choice needs a word of at most {WORD_MAX} characters.",
        )
    return [
        _COLOUR_OF.get(word.casefold(), word) if way.kind == Kind.COLOUR else word
        for way, word in zip(ways, kept_words, strict=True)
    ]


def colour_called(word: str, language: str) -> str:
    return word_of(Differs(Kind.COLOUR), word, language)


def colour_kept(word: str) -> str:
    """A colour as it is kept."""
    return kept([Differs(Kind.COLOUR)], [word])[0]


def key(words: Sequence[str]) -> str:
    """What makes one choice another one than the next, for `product_variants.attribute_key`: "xl"
    and "XL" are the same."""
    return "choice=" + json.dumps([word.casefold() for word in words], ensure_ascii=False)


def stored(ways: Sequence[Differs]) -> list[dict[str, str]]:
    return [
        {"kind": one.kind, **({"name": one.name} if one.kind == Kind.OWN else {})} for one in ways
    ]


def read(stored_ways: list[dict[str, Any]] | None) -> list[Differs]:
    return [Differs(one["kind"], one.get("name", "")) for one in stored_ways or []]


def colour_of(stored_ways: list[dict[str, Any]] | None, words: Sequence[str] | None) -> str | None:
    """The colour of a choice as it is kept, and as its photos name it; None: it has none."""
    for way, word in zip(read(stored_ways), words or [], strict=False):
        if way.kind == Kind.COLOUR:
            return word
    return None


def name_of(way: Differs, language: str) -> str:
    return way.name if way.kind == Kind.OWN else _NAMES[Kind(way.kind)][language]


def word_of(way: Differs, word: str, language: str) -> str:
    """The word of one choice as it stands on its button."""
    return COLOURS[word][language] if way.kind == Kind.COLOUR and word in COLOURS else word


def _said(way: Differs, word: str, language: str) -> str:
    """The same where nothing beside it says what it is: "Size 41", "Black", "Litres: 5"."""
    if way.kind == Kind.COLOUR:
        return word_of(way, word, language)
    if way.kind == Kind.OWN:
        return f"{way.name}{': ' if language == 'en' else '፦ '}{word}"
    return (_NUMBER if word.isdecimal() else _SIZE)[language].format(word=word)


def label(stored_ways: list[dict[str, Any]] | None, words: Sequence[str], language: str) -> str:
    """What a choice is called in the cart, the order, a message and everywhere else."""
    return " · ".join(
        _said(way, word, language) for way, word in zip(read(stored_ways), words, strict=False)
    )


# PROVISIONAL (P-209-2): so many sizes or colours are named in one line.
NAMED_MAX = 12


def comes_in(
    stored_ways: list[dict[str, Any]] | None, each: Sequence[Sequence[str]], language: str
) -> str:
    """Several choices in one line: "38, 39, 41 · Black, White"."""
    parts = []
    for place, way in enumerate(read(stored_ways)):
        words = list(
            dict.fromkeys(word_of(way, one[place], language) for one in each if place < len(one))
        )
        more = " …" if len(words) > NAMED_MAX else ""
        parts.append((", " if language == "en" else "፣ ").join(words[:NAMED_MAX]) + more)
    return " · ".join(part for part in parts if part)


def searched(stored_ways: list[dict[str, Any]] | None, words: Sequence[str]) -> list[str]:
    """The words by which somebody finds it, in both languages (D-169)."""
    found = [
        word_of(way, word, language)
        for way, word in zip(read(stored_ways), words, strict=False)
        for language in ("en", "am")
    ]
    return list(dict.fromkeys(found))

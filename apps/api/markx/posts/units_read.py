"""What a post sells by (D-215): "1 ኪሎ 900 ብር", "በሜትር 450 ብር", "900 birr per kg".

It is taken only where it stands right at the price, one of it, and the post names no other: "5 ኪሎ 4,000 ብር"
is a sack, "1.80 ሜትር" the length of a shelf, and "አራት ኪሎ" a part of the town. Where a thing may be a metre
long or hold a litre, the post has to say elsewhere that it is cloth or oil. In every other case MarkX
reads the price as it did before, and asks where it asked before.
"""

from __future__ import annotations

import re

from markx.catalog.units import Unit
from markx.posts.prices import Price, Why, read_price

_WORDS: dict[Unit, str] = {
    Unit.KILO: r"(?:ኪሎ(?:ግራም|ው|ዋ)?|ኪ\.?\s?ግ|kilo(?:gram)?s?|kgs?)",
    Unit.QUINTAL: r"(?:ኩንታል(?:ሉ)?|quintals?|kuntal)",
    Unit.LITRE: r"(?:ሊትር(?:ሩ)?|lit(?:re|er)s?|ltr)",
    Unit.METRE: r"(?:ሜትር(?:ሩ)?|met(?:re|er)s?)",
    Unit.PAIR: r"(?:ጥንድ(?:ዱ)?|pairs?)",
    Unit.PACK: r"(?:ፓኬት(?:ቱ)?|packs?|packets?)",
}
_ANY_UNIT = "|".join(f"(?P<{unit.value}>{words})" for unit, words in _WORDS.items())
# One of it: "1", "አንድ", "በ", "per", "a", "/".
_ONE = r"(?:(?:ለ|የ|በ)?(?:(?<![\d.,])1(?![\d.,])|(?<!\w)አንድ|(?<!\w)አንዱ)\s?|(?<!\w)በየ?|(?<!\w)ለ|(?<![^\W\d_])(?:per|a|one|each|be)\s|/\s?)"
_OF_ONE = rf"(?P<of>{_ONE}(?:{_ANY_UNIT}))(?![^\W\d_])"
_BIRR = r"(?:birrs?|birre?|bir|brr|br\.?|etb|ብር|ቢር)"
_NUMBER = r"\d{1,7}(?:[,. ]\d{1,3}){0,3}"
# Right before the price, with nothing but a sign, "price" or "birr" between; or right behind it.
_BEFORE = re.compile(
    rf"{_OF_ONE}[\s:=፦፡\-–—➖👉➡→.|(]{{0,8}}(?:(?:ዋጋ(?:ው)?|price)[\s:=፦፡\-]{{0,4}})?(?:{_BIRR}[\s:=፦፡]{{0,4}})?(?P<price>{_NUMBER})",
    re.IGNORECASE,
)
_BEHIND = re.compile(rf"(?P<price>{_NUMBER})\s?(?:{_BIRR})?[\s\-–(]{{0,3}}{_OF_ONE}", re.IGNORECASE)
# A thing is a metre long and a flask holds a litre: these two need another word.
_IS_SOLD_SO = {
    Unit.METRE: re.compile(
        r"በሜትር|ጨርቅ|መጋረጃ|ገመድ|ሽቦ|ኬብል|ምንጣፍ|fabric|cloth|curtain|cable|rope|wire|carpet|per\s+met|lace|ዳንቴል",
        re.IGNORECASE,
    ),
    Unit.LITRE: re.compile(
        r"በሊትር|ዘይት|ወተት|ማር|ቀለም|ነዳጅ|ቤንዚን|ጠጅ|ጠላ|ሳሙና|oil|milk|honey|paint|petrol|benzin|detergent|juice|per\s+lit",
        re.IGNORECASE,
    ),
}


def _unit_of(match: re.Match[str]) -> Unit:
    return next(unit for unit in _WORDS if match[unit.value])


def _at_the_price(text: str, *, sure: bool = False) -> tuple[Unit | None, str]:
    """What stands right at the price, and the text without it; None: nothing, or more than one thing.
    `sure`: the whole post has said that it is sold so, and this is one line of it."""
    found = [*_BEFORE.finditer(text), *_BEHIND.finditer(text)]
    its = {_unit_of(one) for one in found}
    if len(its) != 1:
        return None, text
    (unit,) = its
    hint = _IS_SOLD_SO.get(unit)
    if not sure and hint is not None and hint.search(text) is None:
        return None, text
    bare = text
    for one in found:
        start, end = one.span("of")
        bare = bare[:start] + " " * (end - start) + bare[end:]
    return unit, bare


def without_the_unit(line: str, unit: str) -> str:
    """ "1 ኪሎ 850 ብር" is the price alone, and has no place in the words of something sold by the kilo."""
    found, bare = _at_the_price(line, sure=True)
    return bare if found is not None and found == unit else line


def read_price_and_unit(text: str) -> tuple[Price, Unit]:
    """The one price of a post, and what it is for."""
    as_before = read_price(text)
    unit, bare = _at_the_price(text)
    if unit is None:
        return as_before, Unit.PIECE
    # Without the words for one of it the price stands there as that of a piece.
    price = read_price(bare)
    if price.santim is None:
        return (as_before if as_before.why is not Why.NONE else price), Unit.PIECE
    return price, unit

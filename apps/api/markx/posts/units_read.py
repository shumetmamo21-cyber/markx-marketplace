"""What a post sells by (D-215): "1 ኪሎ 900 ብር", "በሜትር 450 ብር", "900 birr per kg".

It is taken only where it stands right at the price, one of it, and the post names no other: "5 ኪሎ 4,000 ብር"
is a sack, "1.80 ሜትር" the length of a shelf, and "አራት ኪሎ" a part of the town. Where "1 kilo" may be what a
thing weighs, how long it is or what goes into it, the post has to name coffee, cloth or oil, and no machine and
nothing to put it in. In every other case MarkX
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
# "1 kg" beside a price may also be what a thing weighs, a metre how long it is, and a litre how much goes into
# it, and so may "ለ1 ኪሎ", "በ1 ሜትር" and "one litre". Only "በኪሎ", "per kilo" and "/kg" say themselves that it is
# sold so, and "900 birr a kilo" on one line.
_SAYS_SO = re.compile(r"በየ?(?!\s?(?:1|አንድ|አንዱ))|per\b|/", re.IGNORECASE)
_BIRR_A = re.compile(
    rf"{_NUMBER}[ \t]?(?:{_BIRR})?[ \t]{{1,2}}a[ \t](?:{_ANY_UNIT})(?![^\W\d_])", re.IGNORECASE
)
# "1.5/ኪሎ 450 ብር": what stands before the sign is no price.
_SO_MUCH_OF = re.compile(r"\d\s?$")
# Everything else counts only where the post names nothing but that, or where its first words and those nearest to
# the unit end with goods that are sold so: "የተቆላ ቡና" and "olive oil" are what they end with, and so are "የቻርጅ ገመድ",
# "ሻይ ማንቆርቆሪያ" and "curtain rod", which are not. First and nearest: "Habesha Coffee" is a shop, and sells a tamper
# too. The rest is asked about.
_IS_SOLD_SO = {
    Unit.KILO: (
        r"ቡና|ስኳር|ጤፍ|ዱቄት|ቅቤ|ማር|[ስሥ]ጋ|ሽንኩርት|ቲማቲም|ድንች|ካሮት|ጎመን|ሙዝ|ማንጎ|ብርቱካን|አቮካዶ|ፓፓያ|ፖም|ሎሚ|በርበሬ|ሽሮ|ቅመም|ሩዝ|ምስር|"
        r"ባቄላ|ሽምብራ|አተር|ዝንጅብል|አይብ|[ዓአ][ሣሳ]|ዶሮ|ኦቾሎኒ|ለውዝ|ሰሊጥ|ስንዴ|ገብስ|በቆሎ|ሻይ|ጨው|ተምር|ከሰል|ምስማር|መኖ|"
        r"coffee|buna|sugar|teff|flour|butter|honey|meat|beef|onions?|tomato(?:es)?|potato(?:es)?|carrots?|cabbage|"
        r"bananas?|mango(?:es)?|oranges?|avocados?|papaya|apples?|lemons?|pepper|berbere|shiro|spices?|rice|lentils?|"
        r"beans?|chickpeas?|peas|ginger|garlic|cheese|fish|chicken|peanuts?|nuts|almonds?|sesame|wheat|barley|maize|"
        r"corn|tea|salt|dates|charcoal|nails|feed"
    ),
    Unit.QUINTAL: (
        r"ጤፍ|ስንዴ|ገብስ|በቆሎ|ማሽላ|ዱቄት|ስኳር|ሩዝ|ሽንኩርት|ድንች|ባቄላ|ሽምብራ|ምስር|ቡና|በርበሬ|ሲሚንቶ|ማዳበሪያ|ከሰል|መኖ|"
        r"teff|wheat|barley|maize|corn|sorghum|flour|sugar|rice|onions?|potato(?:es)?|beans?|chickpeas?|lentils?|coffee|"
        r"pepper|cement|fertili[sz]er|charcoal|feed"
    ),
    Unit.METRE: r"ጨርቅ|ዳንቴል|fabric|cloth|lace",
    Unit.LITRE: (
        r"ዘይት|ወተት|ማር|ቀለም|ነዳጅ|ቤንዚን|ጠጅ|ጠላ|ሳሙና|እርጎ|oil|milk|yog(?:h)?urt|honey|paint|petrol|benzin|detergent|juice"
    ),
}
_SOLD_SO = {unit: re.compile(words, re.IGNORECASE) for unit, words in _IS_SOLD_SO.items()}
# What works, carries or holds something: then the number says how much, whatever goes into it.
_A_THING = re.compile(
    r"(?<![a-z])(?:grinders?|mills?|machines?|makers?|mixers?|blenders?|frothers?|kettles?|flasks?|thermos|bottles?|"
    r"jugs?|cups?|mugs?|jars?|scales?|dumb\W?bells?|kettle\W?bells?|capacity|max(?:imum)?|up\s+to(?!\s*\d{1,2}:)|weigh(?:t|s)?|holds?|"
    r"containers?|boxes|box|pans?|pots?|ovens?|moulds?|molds?|cookers?|roasters?|dispensers?|tanks?|buckets?|cables?|"
    r"chargers?|hdmi|usb)(?![a-z])|"
    r"መፍጫ|መውቀጫ|ማሽን|ማፍያ|ማፍሊያ|ሚዛን|መጋገሪያ|መቁያ|ድስት|ጠርሙስ|ቴርሞስ|ጆግ|ኩባያ|ክብደት|የሚይዝ|የሚችል|አቅም|ዳምቤል|መያዣ|ማስቀመጫ|ማጠራቀሚያ|"
    r"ምጣድ|መደባለቂያ|መምቻ|እስከ(?!\s*\d{1,2}:)|ኬብል|ቻርጀር|ማብሰያ|ማሞቂያ|ባልዲ|ታንከር",
    re.IGNORECASE,
)
# "Bag for rice", "table cloth": something else again.
_FOR = {"for", "with", "of", "to", "and", "table"}
_A_WORD = re.compile(r"[^\W\d_]{2,}")
_MONEY = re.compile(rf"(?:{_BIRR}|ዋጋ(?:ው)?|price|ብቻ|only)", re.IGNORECASE)


def _unit_of(match: re.Match[str]) -> Unit:
    return next(unit for unit in _WORDS if match[unit.value])


def _names_goods(text: str, unit: Unit, at: int) -> bool:
    """Whether the first words of a post, and those nearest before the unit, end with goods that are sold by it; or
    it has no words at all. `at`: where the unit stood."""
    lines = [_A_WORD.findall(_MONEY.sub(" ", line)) for line in text[:at].split("\n")]
    before = [words for words in lines if words]
    if not before:
        # Nothing but the unit and its price; or its name comes behind: then it is asked.
        return not _A_WORD.search(_MONEY.sub(" ", text[at:]))
    return all(
        _SOLD_SO[unit].fullmatch(words[-1]) is not None
        and not _FOR.intersection(word.casefold() for word in words)
        for words in (before[0], before[-1])
    )


def _at_the_price(text: str, *, sure: bool = False) -> tuple[Unit | None, str]:
    """What stands right at the price, and the text without it; None: nothing, or more than one thing.
    `sure`: the whole post has said that it is sold so, and this is one line of it."""
    found = [*_BEFORE.finditer(text), *_BEHIND.finditer(text)]
    its = {_unit_of(one) for one in found}
    if len(its) != 1:
        return None, text
    (unit,) = its
    bare = text
    for one in found:
        start, end = one.span("of")
        bare = bare[:start] + " " * (end - start) + bare[end:]
    if any(one["of"].startswith("/") and _SO_MUCH_OF.search(text[: one.start("of")]) for one in _BEFORE.finditer(text)):  # fmt: skip
        return None, text
    says_so = any(_SAYS_SO.match(one["of"]) for one in found) or _BIRR_A.search(text) is not None
    if sure or says_so or unit not in _SOLD_SO:
        return unit, bare
    if _A_THING.search(text) or not _names_goods(bare, unit, min(one.start("of") for one in found)):
        return None, text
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

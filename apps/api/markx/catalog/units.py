"""What a shop sells by (D-215): the piece, as everything was, or pair, pack, kilo, quintal, litre, metre.

It stands on the product (`products.unit`), for a shop's own goods alone: what one of a product of the
shared catalogue is, the catalogue says. Buyers order whole ones. Each order line keeps what its product was
sold by, as it keeps the price.

The words stand here for every message, file and list that the API writes, and in `units` of the website's
own words; a test holds the two together.
"""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum
from typing import Literal


class Unit(StrEnum):
    PIECE = "piece"
    PAIR = "pair"
    PACK = "pack"
    KILO = "kilo"
    QUINTAL = "quintal"
    LITRE = "litre"
    METRE = "metre"


# The same for the API's description.
UnitCode = Literal["piece", "pair", "pack", "kilo", "quintal", "litre", "metre"]

# English: one, several, and how the price says it. Amharic has one word, and the price stands behind it.
WORDS: dict[str, dict[str, tuple[str, str, str]]] = {
    "piece": {"en": ("piece", "pieces", "{price}"), "am": ("ፍሬ", "ፍሬ", "{price}")},
    "pair": {"en": ("pair", "pairs", "{price} a pair"), "am": ("ጥንድ", "ጥንድ", "በጥንድ {price}")},
    "pack": {"en": ("pack", "packs", "{price} a pack"), "am": ("ፓኬት", "ፓኬት", "በፓኬት {price}")},
    "kilo": {"en": ("kilo", "kilos", "{price} a kilo"), "am": ("ኪሎ", "ኪሎ", "በኪሎ {price}")},
    "quintal": {
        "en": ("quintal", "quintals", "{price} a quintal"),
        "am": ("ኩንታል", "ኩንታል", "በኩንታል {price}"),
    },
    "litre": {"en": ("litre", "litres", "{price} a litre"), "am": ("ሊትር", "ሊትር", "በሊትር {price}")},
    "metre": {"en": ("metre", "metres", "{price} a metre"), "am": ("ሜትር", "ሜትር", "በሜትር {price}")},
}


def word(number: int, unit: str, language: str) -> str:
    """ "kilo" or "kilos": the word alone."""
    one, several, _ = WORDS[unit]["en" if language == "en" else "am"]
    return one if number == 1 else several


def how_many(number: int, unit: str, language: str) -> str:
    """ "3 kilos", "1 piece"."""
    return f"{number} {word(number, unit, language)}"


def times(number: int, unit: str, language: str) -> str:
    """What stands before the name of the goods: "2 ×", and "3 kilos" of what is not sold by the piece."""
    return f"{number} ×" if unit == Unit.PIECE else how_many(number, unit, language)


def priced(price: str, unit: str, language: str) -> str:
    """ "ETB 900 a kilo"; of a piece the price alone, as everywhere before."""
    return WORDS[unit]["en" if language == "en" else "am"][2].format(price=price)


def in_all(each: Iterable[tuple[int, str]], language: str) -> str:
    """Of several lines together: "5 pieces, 3 kilos". Kilos and pieces are never added up."""
    sums: dict[str, int] = {}
    for number, unit in each:
        sums[unit] = sums.get(unit, 0) + number
    between = ", " if language == "en" else "፣ "
    return between.join(how_many(sums[one], one, language) for one in Unit if one in sums)


def things(each: Iterable[tuple[int, str]]) -> int:
    """How many things are in a cart or an order, for a small number beside a picture: twelve glasses are
    twelve, and twelve kilos of coffee are one."""
    return sum(number if unit in (Unit.PIECE, Unit.PAIR, Unit.PACK) else 1 for number, unit in each)

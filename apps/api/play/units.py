"""What the shops of the play sell by (D-215), in the play's own words: what MarkX says is laid beside them."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

# In the order in which an order names them.
SAID = {
    "piece": (("piece", "pieces"), "ፍሬ"), "pair": (("pair", "pairs"), "ጥንድ"),
    "pack": (("pack", "packs"), "ፓኬት"), "kilo": (("kilo", "kilos"), "ኪሎ"),
    "quintal": (("quintal", "quintals"), "ኩንታል"), "litre": (("litre", "litres"), "ሊትር"),
    "metre": (("metre", "metres"), "ሜትር"),
}  # fmt: skip
# What is sold by the piece is most of it.
SOLD_BY = ("kilo", "metre", "kilo", "pair", "litre", "pack", "quintal")


def how_much(each: Iterable[tuple[int, str]], language: str) -> str:
    """ "2 pieces, 12 kilos": each by itself."""
    sums: Counter[str] = Counter()
    for many, unit in each:
        sums[unit] += many
    said = [
        f"{sums[unit]} {amharic if language == 'am' else one if sums[unit] == 1 else several}"
        for unit, ((one, several), amharic) in SAID.items()
        if sums[unit]
    ]
    return ("፣ " if language == "am" else ", ").join(said)

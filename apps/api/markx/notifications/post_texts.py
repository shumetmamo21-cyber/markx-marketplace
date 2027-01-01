"""What became of the posts that a shop passed on to the bot (D-210): one answer for all of them."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from markx.core.brand import named

BROUGHT = "seller.posts_brought"
COUNTS = ("drafts", "ready", "need", "again", "no_goods", "left")

# A line is said only when its number is not nought.
TEXTS: dict[str, dict[str, str]] = named(
    {
        "drafts": {
            "en": "Your posts are here. Drafts of products: {n}.",
            "am": "ፖስቶችዎ ደርሰዋል። የምርት ረቂቆች፦ {n}።",
        },
        "shop": {"en": "For the shop {shop}.", "am": "ለሱቅ {shop}።"},
        "nothing": {
            "en": "Your posts are here, but no new draft of a product came of them.",
            "am": "ፖስቶችዎ ደርሰዋል፤ ግን አዲስ የምርት ረቂቅ አልወጣባቸውም።",
        },
        "ready": {"en": "• read completely: {n}", "am": "• ሙሉ በሙሉ የተነበቡ፦ {n}"},
        "need": {
            "en": "• need something from you, such as a price: {n}",
            "am": "• ከእርስዎ የሚጠብቁት ነገር ያለ (ለምሳሌ ዋጋ)፦ {n}",
        },
        "again": {
            "en": "• were here already, and are not made twice: {n}",
            "am": "• ከዚህ በፊት የደረሱ፣ ሁለት ጊዜ የማይገቡ፦ {n}",
        },
        "no_goods": {
            "en": "• name no goods, such as greetings: {n}",
            "am": "• ዕቃ የማይጠቅሱ፣ ለምሳሌ የመልካም ምኞት መልዕክቶች፦ {n}",
        },
        "left": {
            "en": "• were too many at once: {n}. Put up some drafts or throw them away, then send these again.",
            "am": "• በአንድ ጊዜ ከሚቻለው በላይ የሆኑ፦ {n}። ከረቂቆቹ የተወሰኑትን ለሽያጭ ያቅርቡ ወይም ይጣሉ፤ ከዚያ እነዚህን እንደገና ይላኩ።",
        },
        "end": {
            "en": "Nothing is on sale yet. Press the button, look at them, and put them up.",
            "am": "እስካሁን ለሽያጭ የቀረበ ነገር የለም። ቁልፉን ይጫኑ፣ ይመልከቷቸው፣ ከዚያ ለሽያጭ ያቅርቡ።",
        },
    }
)


class Missing(Exception):
    """A number is not there or is none."""


def lines(params: Mapping[str, Any], language: str) -> list[str]:
    lang = "en" if language == "en" else "am"
    counts: dict[str, int] = {}
    for name in COUNTS:
        value = params.get(name)
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise Missing(name)
        counts[name] = value
    head = "drafts" if counts["drafts"] else "nothing"
    said = [TEXTS[head][lang].replace("{n}", str(counts["drafts"]))]
    if shop := str(params.get("shop") or "")[:120]:
        said.append(TEXTS["shop"][lang].replace("{shop}", shop))
    said += [
        TEXTS[name][lang].replace("{n}", str(counts[name])) for name in COUNTS[1:] if counts[name]
    ]
    if counts["drafts"]:
        said.append(TEXTS["end"][lang])
    return said

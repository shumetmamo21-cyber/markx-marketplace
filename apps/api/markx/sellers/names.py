"""The name a shop shows to buyers (D-133).

Buyers pay the shop directly, so its name is what they trust. A shop changes
it by itself after staff approved it; so the name may not be MarkX's or
another trading shop's, whatever its capitals, spaces and signs, and it has
nothing in it that cannot be seen or that looks like something else. A new
application's name is checked for the same, except for other shops' names:
staff see those, and the papers.
"""

from __future__ import annotations

import re
import unicodedata
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from markx.core.errors import Conflict, ValidationFailed
from markx.sellers.models import Seller, SellerStatus, Store

# PROVISIONAL (P-133-4, D-133): what no shop may have in its name.
#   The engineer's guess; THE FOUNDER MUST CONFIRM OR CHANGE IT BEFORE MARKX
#   GOES LIVE.
OURS = "markx"
OURS_IN_AMHARIC = ("ማርክኤክስ", "ማርኬክስ")
# Words that end in "mark" and may have an "x" behind them.
HONEST_BEFORE_MARK = "(land|den|bench|book|hall|trade|post|birth|ear|water)"
# Signs that are read as a letter, and an apostrophe that Unicode calls a letter.
_READ_AS = str.maketrans({"\u00d7": "x", "\u2715": "x", "\u2716": "x"})
_APOSTROPHE = "\u02bc"


def _fold(name: str) -> str:
    """A name as the eye compares it: letters and digits only, no capitals, no
    accents."""
    apart = unicodedata.normalize("NFKD", name.translate(_READ_AS)).casefold()
    return "".join(c for c in apart if c.isalnum() and c != _APOSTROPHE)


def _says_ours(name: str) -> bool:
    """Whether somebody reads MarkX's name in this one.

    In Amharic wherever it stands, because small words are joined to it there
    ("MarkX's" is one word). In Latin letters inside one word ("TheMarkX",
    "markxpress"), or spread over several from the beginning of a word to the end
    of one ("M a r k - X"). "Benchmark Xpress", "Mark Xavier" and "LandmarkX" are
    names of their own."""
    if any(_fold(ours) in _fold(name) for ours in OURS_IN_AMHARIC):
        return True
    folded, begins, ends, breaks = "", set[int](), set[int](), set[int]()
    for word in re.split(r"[\W_]+", name.translate(_READ_AS)):
        breaks.add(len(folded))
        before = " "
        for letter in word:
            # A capital after a small letter begins a word too, and so does a
            # letter after a digit.
            if (before.islower() and letter.isupper()) or before.isdigit() != letter.isdigit():
                begins.add(len(folded))
                ends.add(len(folded))
            folded += _fold(letter)
            before = letter
        ends.add(len(folded))
    begins |= breaks
    for found in re.finditer(f"(?={OURS})", folded):
        at, end = found.start(), found.start() + len(OURS)
        if any(at < one < end for one in breaks):
            if at in begins and end in ends:
                return True
        elif not re.search(HONEST_BEFORE_MARK + "$", folded[:at]):
            return True
    return False


def _can_be_seen(character: str) -> bool:
    kind = unicodedata.category(character)
    if kind[0] == "L":
        # Without the letters of phonetic writing, which look like others.
        return character == _APOSTROPHE or (
            unicodedata.name(character, "").startswith(("LATIN ", "ETHIOPIC "))
            and not 0x250 <= ord(character) < 0x2B0
        )
    return character == " " or kind[0] in "NPS" or kind in ("Mn", "Mc")


def check_what_it_says(raw: str) -> str:
    """The name as it is kept, or a refusal: it cannot be read, or is ours."""
    name = re.sub(r"\s+", " ", unicodedata.normalize("NFC", raw)).strip()
    if not _fold(name) or not all(_can_be_seen(c) for c in name):
        raise ValidationFailed(
            "store_name_invalid", "Write the name with Latin or Ethiopic letters and digits."
        )
    if _says_ours(name):
        raise ValidationFailed("store_name_ours", "Only MarkX itself may use its name.")
    return name


def check_new_name(db: Session, seller_id: uuid.UUID, raw: str) -> str:
    """The same for a shop that takes a new name, which may be no other trading
    shop's either."""
    name = check_what_it_says(raw)
    folded = _fold(name)
    others = db.scalars(
        select(Store.name)
        .join(Seller, Seller.id == Store.seller_id)
        .where(Seller.status == SellerStatus.ACTIVE, Seller.id != seller_id)
    )
    if any(_fold(other) == folded for other in others):
        raise Conflict("store_name_taken", "Another shop on MarkX has this name.")
    return name

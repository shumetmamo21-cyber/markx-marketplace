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
OURS = ("markx", "ማርክኤክስ", "ማርኬክስ")
# Signs that are read as a letter, and an apostrophe that Unicode calls a letter.
_READ_AS = str.maketrans({"\u00d7": "x", "\u2715": "x", "\u2716": "x"})
_APOSTROPHE = "\u02bc"


def _fold(name: str) -> str:
    """A name as the eye compares it: letters and digits only, no capitals, no
    accents."""
    apart = unicodedata.normalize("NFKD", name.translate(_READ_AS)).casefold()
    return "".join(c for c in apart if c.isalnum() and c != _APOSTROPHE)


def _says(ours: str, name: str) -> bool:
    """Whether somebody reads `ours` in this name: from the beginning of a word,
    and either inside that one word ("MarkXpress") or up to the end of one
    ("M a r k - X"). So "Benchmark Xpress" and "Mark Xavier" are names of their
    own."""
    # A capital after a small letter begins a word too ("TheMarkX").
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " \0", name.translate(_READ_AS))
    folded, begins, ends, breaks = "", set(), set(), set()
    for word in re.split(r"[^\w\0]+", words):
        glued, part = word.startswith("\0"), _fold(word.replace("\0", ""))
        if not part:
            continue
        begins.add(len(folded))
        if not glued:
            breaks.add(len(folded))
        folded += part
        ends.add(len(folded))
    at = folded.find(ours)
    while at >= 0:
        end = at + len(ours)
        if at in begins and (end in ends or not any(at < b < end for b in breaks)):
            return True
        at = folded.find(ours, at + 1)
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
    if any(_says(_fold(ours), name) for ours in OURS):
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

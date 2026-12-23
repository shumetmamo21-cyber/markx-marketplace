"""The name a shop shows to buyers (D-133).

Buyers pay the shop directly, so its name is what they trust. A shop changes
it by itself after staff approved it; so the name may not be MarkX's or
another trading shop's, whatever its capitals, spaces and signs, and it has
nothing in it that cannot be seen or that looks like something else.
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


def _fold(name: str) -> str:
    """A name as the eye compares it: letters and digits only, no capitals, no
    accents."""
    apart = unicodedata.normalize("NFKD", name).casefold()
    return "".join(c for c in apart if c.isalnum())


def _can_be_seen(character: str) -> bool:
    kind = unicodedata.category(character)
    if kind[0] == "L":
        return unicodedata.name(character, "").startswith(("LATIN ", "ETHIOPIC "))
    return character == " " or kind[0] in "NPS" or kind in ("Mn", "Mc")


def check_new_name(db: Session, seller_id: uuid.UUID, raw: str) -> str:
    """The name as it is kept, or a refusal that says what is wrong with it."""
    name = re.sub(r"\s+", " ", unicodedata.normalize("NFC", raw)).strip()
    folded = _fold(name)
    if not folded or not all(_can_be_seen(c) for c in name):
        raise ValidationFailed(
            "store_name_invalid", "Write the name with Latin or Ethiopic letters and digits."
        )
    if any(_fold(ours) in folded for ours in OURS):
        raise ValidationFailed("store_name_ours", "Only MarkX itself may use its name.")
    others = db.scalars(
        select(Store.name)
        .join(Seller, Seller.id == Store.seller_id)
        .where(Seller.status == SellerStatus.ACTIVE, Seller.id != seller_id)
    )
    if any(_fold(other) == folded for other in others):
        raise Conflict("store_name_taken", "Another shop on MarkX has this name.")
    return name

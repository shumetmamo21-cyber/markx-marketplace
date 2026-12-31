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
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from markx.core.brand import BRAND, EVER, JOINED, Name
from markx.core.errors import Conflict, ValidationFailed
from markx.core.ethiopic import merge_same_sound_letters
from markx.sellers.models import Seller, SellerStatus, Store

# PROVISIONAL (P-133-4, D-133): what no shop may have in its name: the name of this marketplace, and
# each that it had before (D-196).
# Of a name that is given so, how it is also written.
ALSO_WRITTEN = {"ማርክኤክስ": ("ማርኬክስ",)}
# Words that end in "mark" and may have an "x" behind them.
HONEST_BEFORE_MARK = "(land|den|bench|book|hall|trade|post|birth|ear|water)"
# A name of so few letters stands inside many honest words, so it counts only as a word of its own.
SHORT_LATIN, SHORT_AMHARIC = 4, 3
# Signs that are read as a letter, and an apostrophe that Unicode calls a letter.
_READ_AS = str.maketrans({"\u00d7": "x", "\u2715": "x", "\u2716": "x"})
_APOSTROPHE = "\u02bc"


def _fold(name: str) -> str:
    """A name as the eye compares it: letters and digits only, no capitals, no
    accents."""
    apart = unicodedata.normalize("NFKD", name.translate(_READ_AS)).casefold()
    return "".join(c for c in apart if c.isalnum() and c != _APOSTROPHE)


def _heard(name: str) -> str:
    """The same, as the ear compares it: Amharic has several letters for one sound (ሰላም, ሠላም)."""
    return merge_same_sound_letters(_fold(name))


def says_ours(name: str, ever: Sequence[Name] = EVER) -> bool:
    """Whether somebody reads the name of this marketplace in this one, today's or an earlier one.

    In Amharic wherever it stands, because small words are joined to it there
    ("MarkX's" is one word). In Latin letters inside one word ("TheMarkX",
    "markxpress"), or spread over several from the beginning of a word to the end
    of one ("M a r k - X"). "Benchmark Xpress", "Mark Xavier" and "LandmarkX" are
    names of their own. Of a very short name only a whole word counts ("The Zut Shop", not "Mezzut")."""
    return any(_in_amharic(one.amharic, name) or _in_latin(one.latin, name) for one in ever)


def _in_amharic(ours: str, name: str) -> bool:
    folded = _heard(ours)
    if len(folded) > SHORT_AMHARIC:
        return any(_heard(one) in _heard(name) for one in (ours, *ALSO_WRITTEN.get(ours, ())))
    before, behind = ("|".join(map(_heard, some)) for some in JOINED)
    words = [_heard(word) for word in re.split(r"[\W_]+", name)]
    return any(re.fullmatch(f"(?:{before})?{folded}(?:{behind})*", word) for word in words) or (
        folded == "".join(words)
    )


def _in_latin(latin: str, name: str) -> bool:
    ours = _fold(latin)
    # Where a name of two words has its own space: written so, or in one, it is the same name.
    own = {len(_fold(latin[:at])) for at, letter in enumerate(latin) if letter == " "}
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
    for found in re.finditer(f"(?={re.escape(ours)})", folded):
        at, end = found.start(), found.start() + len(ours)
        if len(ours) <= SHORT_LATIN or any(
            at < one < end and one - at not in own for one in breaks
        ):
            if at in begins and end in ends:
                return True
        elif not (ours.startswith("mark") and re.search(HONEST_BEFORE_MARK + "$", folded[:at])):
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
    if says_ours(name):
        raise ValidationFailed("store_name_ours", f"Only {BRAND} itself may use its name.")
    return name


def check_link(slug: str) -> None:
    """A link that a shop types itself says our name as little as its name does (D-196)."""
    if says_ours(slug):
        raise ValidationFailed("store_name_ours", f"Only {BRAND} itself may use its name.")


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
        raise Conflict("store_name_taken", f"Another shop on {BRAND} has this name.")
    return name

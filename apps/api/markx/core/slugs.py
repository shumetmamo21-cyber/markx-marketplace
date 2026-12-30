"""URL slugs: lowercase Latin letters and digits separated by single hyphens."""

from __future__ import annotations

import re
import secrets
import unicodedata

from markx.core.sounds import in_latin_letters

_NOT_SLUG = re.compile(r"[^a-z0-9]+")
MAX_SLUG_LENGTH = 80
# Of an address that MarkX makes: no letter or digit that is taken for another, and no
# vowel, so that it never spells a word.
_MADE_FROM = "bcdfghjkmnpqrstvwxz23456789"
_MADE_LENGTH = 7
# So many Latin letters a shop's own words need before an address is made from them.
FEWEST_LETTERS = 3


def made_slug() -> str:
    """A short address for something whose name has no Latin letters to make one
    from (D-147, D-150)."""
    return "p-" + "".join(secrets.choice(_MADE_FROM) for _ in range(_MADE_LENGTH))


def slugify(text: str) -> str:
    """Best-effort slug from Latin text. Returns "" when nothing usable remains,
    for example when the text is entirely Amharic."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return _NOT_SLUG.sub("-", ascii_text.lower()).strip("-")[:MAX_SLUG_LENGTH].strip("-")


def slug_by_sound(text: str) -> str:
    """The same for a name in Amharic, or in both: each Ethiopic letter by its sound (D-192)."""
    return slugify(in_latin_letters(text))

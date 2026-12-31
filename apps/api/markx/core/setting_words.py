"""A setting by its words, for a message (D-200)."""

from __future__ import annotations

import re

from markx.core.settings_am import DESCRIPTIONS_AM
from markx.core.settings_store import SETTINGS

# Before what a setting is, its description may say that the founder has not confirmed it yet, and which
# decision it comes from. Neither belongs into a message.
_BEFORE_THE_WORDS = re.compile(
    r"^(?:PROVISIONAL|ጊዜያዊ)[^:፦]*(?:: |፦ )|^(?:The founder's|የመሥራቹ) [^:፦]{0,80}(?:: |፦ )"
)
_LONGEST_WORDS = 140


def in_words(key: str, language: str) -> str:
    """What a setting is, in a few words for a message (D-200): the beginning of its description,
    up to its first full stop, and never more than fits into one line or two."""
    said = DESCRIPTIONS_AM[key] if language == "am" else SETTINGS[key].description
    said = _BEFORE_THE_WORDS.sub("", said)
    first = re.split(r"(?<=[^\d.])(?:\. |[;።፤] ?)|\.$|።$", said, maxsplit=1)[0]
    # What stands in brackets are the numbers of decisions.
    first = re.sub(
        r" ?\([^()]*(?:[A-Z]-?\d|[Bb]lueprint|ብሉፕሪንት|section|ክፍል)[^()]*\)", "", first
    ).strip()
    if len(first) > _LONGEST_WORDS:
        first = first[:_LONGEST_WORDS].rsplit(" ", 1)[0].rstrip(",፣:፦ ") + "…"
    return first

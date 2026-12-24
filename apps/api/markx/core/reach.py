"""How to reach somebody, in words that somebody typed (D-140): a phone number, an email
address, a name or a link in a messenger. One rule for hiding it and for refusing it.

It is made for free words about a product, so it looks for what a phone number is, not for
every long row of digits: sizes, years and a phone's memory stay. Somebody who wants to
hide a number from it can: staff read what they release to shops.
"""

from __future__ import annotations

import re
import unicodedata

from markx.core.ethiopic import is_unseen

HIDDEN = "…"
# Digits with what people put between them, at most this much at once.
_ROW = re.compile(r"\+?\d(?:[\W_]{0,6}\d)*")
# 0911 22 33 44, +251 911..., and a telephone at a desk: 011 5...; and without the zero.
_PHONE = re.compile(r"(?:(?:00)?251|0)[1-9]\d{8}")
_BARE = re.compile(r"[79]\d{8}")
# Any other country's, when it is written as one: +44 20...
_ABROAD_DIGITS = 7
_ADDRESS = re.compile(
    r"[^\s@]+@(?:[^\s@]+|\s[\w-]+\s?\.\s?\w+)?"  # me@example.com, me@
    r"|[^\s@]+\s{1,3}@\s{1,3}[^\W\d][^\s@]*"  # me @ example.com, but not 2 pcs @ 500
    r"|@\s?[^\W\d][^\s@]*"  # @name
    r"|\S*\s?[(\[{]\s?at\s?[)\]}]\s?\S+"  # me (at) example.com
    r"|(?:https?://|www\.)\S+"
    r"|\b(?:t|wa|telegram|instagram|facebook|tiktok|m|fb)\s?\.\s?(?:me|com)\b\S*"
    r"|(?:\S+\sat\s)?\bgmail\b\S*"
    r"|(?:\S+\sat\s)?\b(?:yahoo|hotmail|outlook|icloud|proton|protonmail)\s?\.\s?(?:com|me)\b",
    re.IGNORECASE,
)


def _plain(words: str) -> str:
    """The words with nothing unseen in them, wide letters as usual ones, and the
    digits of every script as 0 to 9."""
    out = []
    for char in unicodedata.normalize("NFKC", words):
        if is_unseen(char):
            continue
        # Ethiopic writes one to nine and the tens; both stand for a digit here.
        code = ord(char)
        if 0x1369 <= code <= 0x1371:
            out.append(str(code - 0x1368))
        elif 0x1372 <= code <= 0x137A:
            out.append(str(code - 0x1371))
        elif code in (0x137B, 0x137C):
            continue  # the signs for a hundred and ten thousand: 911 is nine, hundred, ten, one
        else:
            out.append(str(unicodedata.digit(char)) if char.isdigit() else char)
    return "".join(out)


def _is_phone(row: str) -> bool:
    """Whether a phone number begins with one of the row's groups of digits and ends with
    one. So sizes ("36, 37, 38, 39"), years and memory sizes are none."""
    groups = re.findall(r"\d+", row)
    if row.startswith("+") and sum(map(len, groups)) >= _ABROAD_DIGITS:
        return True
    singly = all(len(group) == 1 for group in groups)
    for first in range(len(groups)):
        digits = ""
        for group in groups[first:]:
            digits += group
            if _PHONE.fullmatch(digits) or (
                _BARE.fullmatch(digits) and (len(groups[first]) > 1 or singly)
            ):
                return True
            if len(digits) > 14:
                break
    return False


def _hide_phone(match: re.Match[str]) -> str:
    return HIDDEN if _is_phone(match[0]) else match[0]


def without_reach(words: str) -> str:
    """The words with every such number and address left out; exactly as they were when
    there is none."""
    plain = _plain(words)
    hidden = _ROW.sub(_hide_phone, _ADDRESS.sub(HIDDEN, plain))
    return words if hidden == plain else " ".join(hidden.split())


def says_how_to_reach(words: str) -> bool:
    return without_reach(words) != words

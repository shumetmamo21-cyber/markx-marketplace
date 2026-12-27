"""What is not taken in words that everybody reads (D-172): a phone number, an address, a website,
or somebody's name in a messenger.

`core/reach.py` hides such things in words that staff read first, and rather hides too much. Here
a person is refused, so what people really ask about goods must pass: sizes, prices, models and
years, "1080p@60Hz", "Can I use my Gmail on it?", "Is it from Amazon.com?", "Does Telegram work?".
"""

from __future__ import annotations

import re

from markx.core.reach import _plain

# -- numbers -----------------------------------------------------------------------------------

# Digits as people write a number: with a space, a dot, a dash, a slash or brackets between. A comma
# separates sizes and prices.
_ROW = re.compile(r"\+?\d+(?:[ ()./\-\u2013_]{1,3}\d+)*")
# Every mobile number here begins with 09 or 07, every telephone with the number of its town.
_HERE = re.compile(r"(?:0|(?:00)?251)(?:[79]\d{8}|(?:11|22|25|33|34|46|47|57|58)\d{7})")
_MOBILE = re.compile(r"[79]\d{8}")
# How people part the nine digits when they leave out the zero.
_PARTED = {(9,), (3, 6), (3, 3, 3), (3, 2, 2, 2), (3, 2, 4), (3, 4, 2), (1, 2, 2, 2, 2)}
_ABROAD_DIGITS = 8


def _is_phone(row: str) -> bool:
    groups = re.findall(r"\d+", row)
    if row.startswith("+") and sum(map(len, groups)) >= _ABROAD_DIGITS:
        return True
    for first in range(len(groups)):
        digits = ""
        for last in range(first, len(groups)):
            digits += groups[last]
            if len(digits) > 14:
                break
            some = groups[first : last + 1]
            if _HERE.fullmatch(digits):
                return True
            if (
                _MOBILE.fullmatch(digits)
                and (tuple(map(len, some)) in _PARTED or all(len(one) == 1 for one in some))
                # "700 800 900" are weights or prices.
                and not (len(some) > 1 and all(one.endswith("0") for one in some))
            ):
                return True
    return False


# -- addresses ---------------------------------------------------------------------------------

_ADDRESS = re.compile(
    r"[^\s@]+@[^\s@]+\.\w{2,}"  # me@example.com
    r"|(?<!\w)[\w.+-]{2,}\s{1,3}@\s{1,3}[^\W\d][\w-]*\s?\.\s?\w{2,}"  # me @ example . com
    r"|\w\s?[(\[{]\s?at\s?[)\]}]\s?\w"  # me (at) example
    r"|(?<!\w)@\s?[^\W\d]\w{2,}"  # @name, but not @60Hz
    r"|\bgmail\s?\.\s?com\b"
    r"|https?:|\bwww\s?\."
    r"|\b(?:t|wa|telegram|instagram|facebook|tiktok|m|fb)\s?[. ]\s?me\s?/"
    r"|\b(?:t|wa)\s?\.\s?me\b"
    r"|\b(?:instagram|facebook|tiktok|fb)\s?\.\s?com\s?/",
    re.IGNORECASE,
)
# With one of these at its end a word is an address.
_SITE = re.compile(
    r"(?<![\w@.-])((?:[a-z0-9-]{2,63}\.)+)(?:com|net|org|et|info|biz|shop|store|online|website|xyz|site"
    r"|app)\b(?![\w-])(/\w)?",
    re.IGNORECASE,
)
# With one of these only when something follows it: "real.Us or UK version?" is two sentences.
_SITE_WITH_PATH = re.compile(
    r"(?<![\w@.-])(?:[a-z0-9-]{2,63}\.)+(?:me|co|io|us|uk|ly|gg|tv|ru|cn|ke|ae|eu|ee|link|page)/\w",
    re.IGNORECASE,
)
# Shops of the world whose name is their address; people ask whether something is from there.
_KNOWN = frozenset(
    {
        "aliexpress", "alibaba", "amazon", "apple", "booking", "ebay", "google", "microsoft",
        "netflix", "playstation", "samsung", "shein", "spotify", "steam", "temu", "xbox", "youtube",
    }
)  # fmt: skip


def _is_site(words: str) -> bool:
    if _SITE_WITH_PATH.search(words):
        return True
    return any(
        found[2] or found[1].rstrip(".").lower().removeprefix("www.") not in _KNOWN
        for found in _SITE.finditer(words)
    )


# -- names in a messenger ----------------------------------------------------------------------

_MESSENGER = (
    r"(?:\b(?:telegram|tele\s?gram|tg|whats\s?app|imo|viber|messenger|instagram|insta|ig|facebook|fb"
    r"|tik\s?tok|snap\s?chat)\b"
    r"|ቴሌ\s?ግራ[ምሙሜማ]\w*|ዋ[ትት]ስ\s?አ[ፕፑፔ]\w*|ፌስ\s?ቡ[ክኩኬ]\w*|ኢንስታ\w*|ቲክ\s?ቶ[ክኩኬ]\w*)"
)
_HAS_MESSENGER = re.compile(_MESSENGER, re.IGNORECASE)
# As names in a messenger are written, and hardly anything else: "abebe_shop".
_HANDLE = re.compile(r"(?<![\w@])[a-z][a-z0-9]*(?:_[a-z0-9]+)+", re.IGNORECASE)
# Right after it: "telegram abebe123", "telegram is abebe123".
_JOINED = re.compile(
    _MESSENGER + r"\W{0,3}(?:(?:is|as|at|name|user\s?name|id|account|ላይ|ነው|ስ[ምሙሜማ]\w*)\W{1,3}){0,3}"
    r"[a-z]{4,}\d{2,}\b",
    re.IGNORECASE,
)
# "Telegram: Abebe Shop", said and not asked.
_SAID = re.compile(
    _MESSENGER + r"\W{0,2}(?:(?:is|name|user\s?name|id|account|ስ[ምሙሜማ]\w*|አካውንት\w*)\W{0,2}){0,2}"
    r"[:=፦፡\-\u2013]\s*[^\W_]",
    re.IGNORECASE,
)
_ITS_NUMBER = re.compile(_MESSENGER + r"\W{0,2}[:=፦፡\-\u2013]?\s*\d[\d ]{5,}", re.IGNORECASE)
# "My telegram is abebeshop".
_MINE = re.compile(
    r"\b(?:my|our)\s+" + _MESSENGER + r"\W{1,3}(?:is|name|user\s?name|id|account)\b"
    r"|(?:ቴሌ\s?ግራ(?:ሜ|ማችን)|ዋትስ\s?አ(?:ፔ|ፓችን)|ፌስ\s?ቡ(?:ኬ|ካችን))\s+[a-z]{4,}",
    re.IGNORECASE,
)


def _names_an_account(words: str) -> bool:
    if not _HAS_MESSENGER.search(words):
        return False
    if _HANDLE.search(words) or _JOINED.search(words) or _ITS_NUMBER.search(words):
        return True
    asks = "?" in words or "፧" in words
    return not asks and bool(_SAID.search(words) or _MINE.search(words))


def leads_elsewhere(words: str) -> bool:
    plain = _plain(words)
    return (
        any(_is_phone(row[0]) for row in _ROW.finditer(plain))
        or _ADDRESS.search(plain) is not None
        or _is_site(plain)
        or _names_an_account(plain)
    )

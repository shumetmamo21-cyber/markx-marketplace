"""What is not taken in words that everybody reads (D-172): a phone number, an address, a website,
or somebody's name in a messenger.

`core/reach.py` hides such things in words that staff read first, and rather hides too much. Here
a person is refused, so what people really ask about goods must pass: sizes, prices, models and
years, "1080p@60Hz", "Can I use my Gmail on it?", "Is it from Amazon.com?", "Does Telegram work?".
"""

from __future__ import annotations

import re
from itertools import pairwise

from markx.core.reach import _plain

# -- numbers -----------------------------------------------------------------------------------

# Digits with whatever people put between them.
_ROW = re.compile(r"\+?\d+(?:[^\w+]{1,3}\+?[^\w+]{0,2}\d+|_\d+)*")
# A day with its year is no number: "from 09/11/2026 - 12/11/2026", "on 07.02.2027 at 12".
_DAY = re.compile(r"(?<!\d)\d{1,2}([./-])\d{1,2}\1(?:19|20)\d{2}(?!\d)")
# Every mobile number here begins with 09 or 07, every telephone with the number of its town.
_HERE = re.compile(r"(?:0|(?:00)?251)(?:[79]\d{8}|(?:11|22|25|33|34|46|47|57|58)\d{7})")
_MOBILE = re.compile(r"[79]\d{8}")
# How people part the nine digits when they leave out the zero.
_PARTED = {(9,), (3, 6), (3, 3, 3), (3, 2, 2, 2), (3, 2, 4), (3, 4, 2), (1, 2, 2, 2, 2)}
_ABROAD_DIGITS = 8


def _is_phone(row: str) -> bool:
    groups = re.findall(r"\d+", row)
    between = re.split(r"\d+", row)[1:-1]
    if row.startswith("+") and sum(map(len, groups)) >= _ABROAD_DIGITS:
        return True
    for first in range(len(groups)):
        digits = ""
        for last in range(first, len(groups)):
            digits += groups[last]
            if len(digits) > 14:
                break
            some, signs = groups[first : last + 1], between[first:last]
            # With the zero, or the number of the country, it is one whatever stands between; but
            # "0.9" is a size.
            if _HERE.fullmatch(digits) and not (some[0] == "0" and signs[:1] == ["."]):
                return True
            if _MOBILE.fullmatch(digits) and _is_parted_as_one(some, signs):
                return True
    return False


def _is_parted_as_one(groups: list[str], signs: list[str]) -> bool:
    """Nine digits without the zero. Sizes, weights and prices are parted by commas, end with a
    zero ("700 800 900"), or go up by the same step ("9 10 11 12 13")."""
    if len(groups) == 1:
        return True
    if any("," in sign or "፣" in sign for sign in signs) or all(g.endswith("0") for g in groups):
        return False
    numbers = [int(one) for one in groups]
    if len({later - before for before, later in pairwise(numbers)}) == 1:
        return False
    return tuple(map(len, groups)) in _PARTED or all(len(one) == 1 for one in groups)


# -- addresses ---------------------------------------------------------------------------------

_ADDRESS = re.compile(
    r"[^\s@]+@[^\s@]+\.[^\W\d_]{2,}"  # me@example.com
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
        "aliexpress", "alibaba", "amazon", "apple", "booking", "canva", "disney", "disneyplus", "ebay",
        "google", "hulu", "jumia", "microsoft", "netflix", "office", "play", "playstation", "samsung",
        "shein", "spotify", "steam", "temu", "walmart", "windows", "xbox", "youtube",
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
# "Telegram: Abebe Shop", "my telegram is abebeshop": what follows is a name, unless it is a word of
# a question or an answer ("Telegram: works fine", "ቴሌግራም፦ ይሠራል?"). A dash has spaces around
# it: "Olympus TG-6".
_THEN = re.compile(
    _MESSENGER + r"(?:\W{0,2}(?:is|name|user\s?name|id|account|ስ[ምሙሜማ]\w*|አካውንት\w*)){0,2}"
    r"(?:\s*[:=፦፡]\s*|\s+[\-\u2013\u2014]\s+)([^\W\d_]+)",
    re.IGNORECASE,
)
_MINE = re.compile(
    r"(?:\b(?:my|our)\s+" + _MESSENGER + r"\W{1,3}(?:is|name|user\s?name|id|account)\W{1,3}"
    r"|(?:ቴሌ\s?ግራ(?:ሜ|ማችን)|ዋትስ\s?አ(?:ፔ|ፓችን)|ፌስ\s?ቡ(?:ኬ|ካችን))\s+)([a-z]{4,})",
    re.IGNORECASE,
)
_NO_NAME = re.compile(
    r"yes|no|not|none|ok|okay|sure|works?|working|worked|runs?|running|fine|good|great|bad|poor|slow|fast"
    r"|very|it|is|are|was|does|do|did|can|cannot|could|will|would|has|have|had|and|or|the|a|an|on|in"
    r"|for|with|without|to|of|at|all|both|same|new|latest|official|ready|free|only|already|also|too"
    r"|installed|supported|available|included|possible|there|this|that|which|what|how|when|where|why"
    r"|please|if|but|so|just|open|closed|still|never|always|full|premium|video|calls?|version|app"
    r"|አዎ|አይ|አይደለም|አይቻልም|ይቻላል|ጥሩ|በጣም|ችግር|ገና|ሁሉ\w*|የለ\w*|አለ\w*|ያለ\w*|ይሄ\w*|ይህ\w*"
    r"|አ?ይ?[ሠሰ]ራ\w*|ይ[ሠሰ]ራ\w*|አይ[ሠሰ]ራ\w*|ይከፍ\w*|ይጭ\w*|ተጭ\w*|ነው|ናቸው",
    re.IGNORECASE,
)
_ITS_NUMBER = re.compile(_MESSENGER + r"\W{0,2}[:=፦፡\-\u2013]?\s*\d[\d ]{5,}", re.IGNORECASE)


def _names_an_account(words: str) -> bool:
    if not _HAS_MESSENGER.search(words):
        return False
    if _HANDLE.search(words) or _JOINED.search(words) or _ITS_NUMBER.search(words):
        return True
    return any(
        not _NO_NAME.fullmatch(found[1]) for one in (_THEN, _MINE) for found in one.finditer(words)
    )


def leads_elsewhere(words: str) -> bool:
    plain = _plain(words)
    return (
        any(_is_phone(row[0]) for row in _ROW.finditer(_DAY.sub("day", plain)))
        or _ADDRESS.search(plain) is not None
        or _is_site(plain)
        or _names_an_account(plain)
    )

"""The name of this marketplace, from the one place in which it stands (D-196).

`brand/name.json` at the top of the repository is that place; `name.json` beside this file is its
copy for the program (`brand/make.py` makes it). In a text the name is never written out: a text has
`[[brand]]`, `[[a brand]]`, `[[A brand]]` or `[[brand:am]]`, and `named` fills it in where the text is
made. What somebody else typed (a shop's name, a question) never goes through `named`.

`MARKX_…`, `markx_…` and `markx.…` in the code are not the name but what engineers call the program.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, fields, is_dataclass, replace
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class Name:
    latin: str
    amharic: str
    short: str  # the first two letters of an order's number
    article: str  # "a" or "an", as one says it before the name
    # "latin", "amharic": where the name is an ordinary word of the texts too (`brand/make.py`).
    common: tuple[str, ...] = ()

    def in_place_of(self, mark: str) -> str:
        with_article = f"{self.article} {self.latin}"
        return {
            "[[brand]]": self.latin,
            "[[a brand]]": with_article,
            "[[A brand]]": with_article.capitalize()[: len(self.article)] + f" {self.latin}",
            "[[brand:am]]": self.amharic,
        }[mark]


_FILE: dict[str, Any] = json.loads(
    Path(__file__).with_name("name.json").read_text(encoding="utf-8")
)
_KEYS = ("latin", "amharic", "short", "article")


def _name(one: dict[str, Any]) -> Name:
    latin, amharic, short, article = (str(one[key]) for key in _KEYS)
    return Name(latin, amharic, short, article, tuple(one.get("common", ())))


NOW = _name(_FILE)
# Its names before this one, the last first; also a spelling that was corrected. Their order numbers go
# on working.
EARLIER = tuple(_name(one) for one in _FILE["earlier"])
EVER = (NOW, *EARLIER)
# The very first one, whatever came after it: what a text is known by.
FIRST = _name(_FILE["first"])

MARKS = re.compile(r"\[\[(?:brand|[aA] brand|brand:am)\]\]")

BRAND = NOW.latin
BRAND_AM = NOW.amharic
# "a" or "an" before it, in the middle of a sentence and at its beginning.
A_BRAND = NOW.in_place_of("[[a brand]]")
A_BRAND_FIRST = NOW.in_place_of("[[A brand]]")
# Before the names of files that people download.
FILE: str = _FILE["file"]


def with_name(text: str, name: Name) -> str:
    return MARKS.sub(lambda mark: name.in_place_of(mark.group()), text)


def named[T](text: T) -> T:
    """The text with the name in it; of a dictionary, a list, a tuple or a record, every text."""
    if isinstance(text, str):
        return with_name(text, NOW)  # type: ignore[return-value]
    if isinstance(text, Mapping):
        return {key: named(value) for key, value in text.items()}  # type: ignore[return-value]
    if isinstance(text, list):
        return [named(one) for one in text]  # type: ignore[return-value]
    if isinstance(text, tuple):
        return tuple(named(one) for one in text)  # type: ignore[return-value]
    if is_dataclass(text) and not isinstance(text, type):
        return replace(text, **{one.name: named(getattr(text, one.name)) for one in fields(text)})
    return text


def marked(text: str, like: str) -> str:
    """The other way: a text that somebody corrected, with the marks where the name stands. `like` is
    the text as it was, and says which marks it has. The correction may have been written under an
    earlier name."""
    for mark in ("[[brand:am]]", "[[A brand]]", "[[a brand]]", "[[brand]]"):
        if mark in like:
            for name in EVER:
                text = text.replace(name.in_place_of(mark), mark)
    return text


# What Amharic writes in one word with a name: before it, and behind it.
JOINED = ("የ", "በ", "ለ", "ከ", "ስለ", "እንደ", "ወደ", "እና"), ("ን", "ም", "ና", "ዎ")


def renamed(text: str, written_as: str | None) -> str:
    """What somebody wrote under an earlier name, with today's name in its place: a draft that waits
    to be published, and nothing that was said to anybody already. `written_as`: the name in Latin
    letters on the day it was written, None before D-196. What was written since the name is today's
    stays letter for letter ("Abuvo, formerly MarkX"), and so does an address with the name in it
    ("@MarkXHelpBot", "help@markx.et")."""
    if written_as == NOW.latin:
        return text
    before, behind = ("|".join(some) for some in JOINED)
    words: dict[str, tuple[str, str]] = {}  # each in its group: what is looked for, what it becomes
    for name in EARLIER:
        if written_as is not None and name.latin != written_as:
            continue  # "Abuvo, formerly MarkX" was written as Abuvo: MarkX stays
        for mark in ("[[A brand]]", "[[a brand]]", "[[brand]]", "[[brand:am]]"):
            look = re.escape(name.in_place_of(mark))
            if mark != "[[brand:am]]":
                look = rf"(?<![\w@./-]){look}(?![\w@/-]|\.\w)"
            elif "amharic" in name.common:
                # An ordinary word too: only where it stands alone, with the small words around it.
                look = rf"(?<=(?<!\w)){look}(?=(?:{behind})*(?!\w))|(?<!\w)(?:{before}){{1,2}}{look}(?=(?:{behind})*(?!\w))"
            words[f"w{len(words)}"] = look, NOW.in_place_of(mark)

    def today(found: re.Match[str]) -> str:
        group = str(found.lastgroup)
        old, new = found.group(), words[group][1]
        # The small words before an Amharic name stay before it.
        at = max((old.rfind(one.amharic) for one in EARLIER if one.amharic in old), default=0)
        return old[: max(at, 0)] + new

    # All of them in one pass: what was put in is not looked at again.
    pattern = "|".join(f"(?P<{key}>{look})" for key, (look, _) in words.items())
    return re.sub(pattern, today, text) if words else text


def earlier_words(*, common: bool = True) -> list[str]:
    """How it was called before in both kinds of letters, without what is still its name: a correction
    of one leaves the other. `common`: also what is an ordinary word."""
    now = {NOW.latin, NOW.amharic}
    words = [
        word for one in EARLIER for which, word in (("latin", one.latin), ("amharic", one.amharic))
        if word not in now and (common or which not in one.common)
    ]  # fmt: skip
    return list(dict.fromkeys(words))


def as_first_named(text: str) -> str:
    """With the first name that this marketplace ever had. What people did with a text, such as reading
    it, stays with the text when only the name in it changes."""
    return with_name(text, FIRST)

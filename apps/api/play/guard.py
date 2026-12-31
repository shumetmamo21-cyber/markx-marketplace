"""Nobody gets what is not theirs.

Whoever acts in the play tells the guard each thing that belongs to somebody: a code for the door,
a number, an address, a licence key, a link that opens something. The guard reads everything that
anybody sees on a page or is told, and notes each time one of these reaches somebody else.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from typing import Any
from urllib.parse import unquote

from markx.core.brand import EARLIER

# As words are written, and as they stand in a link or behind a colon.
_WORDS = (re.compile(r"[^\s\"'<>(),;]+"), re.compile(r"[^\s\"'<>(),;:/?&=#፦።፣«»“”]+"))
# The places of the play, wherever in a text they stand (`acts.Acts.knows`).
PLACES = ("The green gate number", "Ring twice, bell")
_PLACES = re.compile(rf"(?:{'|'.join(PLACES)}) \d+")


_OTHER_NAMES = re.compile(
    "|".join(
        [r"\[\[(?:brand|[aA] brand|brand:am)\]\]",
         *(re.escape(word) for one in EARLIER for word in (one.latin, one.amharic))]
    )
)  # fmt: skip


class Guard:
    def __init__(self) -> None:
        # What it is, and the people it may reach.
        self._belongs: dict[str, tuple[str, set[str]]] = {}
        self.leaks: list[tuple[str, str, str]] = []  # who, what of whose, in which words
        self.read = 0

    def belongs(self, secret: str, what: str, to: Iterable[str]) -> None:
        """The same number may belong to two things: whoever may see one of them may see it."""
        assert len(secret) >= 4, secret
        for one in {secret, _digits(secret)} - {""}:
            _, people = self._belongs.setdefault(one, (what, set()))
            people.update(to)
            # Two orders may have the same six digits. Whose it is becomes known after it was read.
            self.leaks = [leak for leak in self.leaks if leak[1] != one or leak[0] not in people]

    def now_also(self, secret: str, to: Iterable[str]) -> None:
        for one in {secret, _digits(secret)} & self._belongs.keys():
            self._belongs[one][1].update(to)

    def reads_the_name(self, who: str, where: str, text: str) -> None:
        """No earlier name of the marketplace reaches anybody, and no mark where the name should
        stand (D-196). While it has had one name only, there is nothing to look for but the marks."""
        for one in _OTHER_NAMES.findall(text):
            self.leaks.append((who, one, f"{who} read {one} in {where}"))

    def saw(self, who: str, where: str, seen: Any) -> None:
        self.read += 1
        for text in _texts(seen):
            self.reads_the_name(who, where, text)
            for one in _parts(text) & self._belongs.keys():
                what, people = self._belongs[one]
                if who not in people:
                    self.leaks.append((who, one, f"{who} got {what} ({one}) in {where}"))


def _parts(text: str) -> set[str]:
    """Everything in a text that could be somebody's."""
    plain = unquote(text)
    found = {text, *_PLACES.findall(plain)}
    for words in _WORDS:
        found.update(word.strip(".:፦።") for word in words.findall(plain))
    return found


def _digits(secret: str) -> str:
    """A phone number as people and links also write it."""
    match = re.fullmatch(r"(?:\+251|0)(9\d{8}|7\d{8})", secret)
    return f"+251{match.group(1)}" if match else ""


def _texts(seen: Any) -> Iterator[str]:
    if isinstance(seen, str):
        yield seen
    elif isinstance(seen, dict):
        for value in seen.values():
            yield from _texts(value)
    elif isinstance(seen, list | tuple):
        for value in seen:
            yield from _texts(value)

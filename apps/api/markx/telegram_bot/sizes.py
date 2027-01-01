"""How many of each size are in the shop, in the bot (D-209).

Under /offers stands a button for each product that comes in sizes or colours. It opens one message with
all of them: [−] [41: 3] [+]. Each press is one piece more or less, at once, and the message shows the
new number. Or everything in one line, as /stock does it: `/stock 4F2A9C 41=3, 42=0`.

Nothing here decides anything: the person and their role are checked as on the site, and the count goes
through `offers.sizes`, which keeps what orders hold.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from typing import Any

from markx.catalog.choices import COLOURS, WORD_MAX, cleaned, colour_kept
from markx.telegram_bot import keyboards as kb
from markx.telegram_bot.texts import say

# PROVISIONAL (P-209-3): Telegram takes a hundred buttons under one message; each size has three.
ON_A_PAGE = 20
# So many products in sizes have a button under one message of /offers, and so long is the line with
# the sizes of a product there.
PRODUCTS_WITH_A_BUTTON = 10
LINE_MAX = 80

_ONE = re.compile(r"\s*([^=,;፣፤\n]{1,60}?)\s*=\s*([0-9]{1,9})\s*(?:[,;፣፤\n]|$|(?<=[0-9])\s)")


def in_a_line(row: dict[str, Any]) -> str:
    """ "40: 2, 41: 1, 42: 0" under the product's own line, and no longer than a line may be: twenty
    products stand in one message."""
    line = ""
    for one in row["choices"]:
        more = f"{', ' if line else ''}{' '.join(one['words'])}: {one['on_hand']}"
        if len(line) + len(more) > LINE_MAX:
            return f"{line} …"
        line += more
    return line


def buttons(rows: Sequence[dict[str, Any]], language: str) -> list[list[kb.Button]]:
    """Under /offers: one for each product that is counted by sizes."""
    counted = [row for row in rows if row["choices"] and not row["made_to_order_days"]]
    return [
        [
            {
                "text": say("btn_sizes", language, name=row["product_name"][:40]),
                "callback_data": f"z:{row['choices'][0]['offer_id'].hex}",
            }
        ]
        for row in counted[:PRODUCTS_WITH_A_BUTTON]
    ]


def page(
    row: dict[str, Any],
    language: str,
    *,
    ref: str,
    at: uuid.UUID | None = None,
    note: str = "",
    back: Sequence[dict[str, Any]] = (),
) -> tuple[str, dict[str, Any] | None]:
    """The message with all sizes of a product; of many the page on which `at` stands. `back`: pieces
    that came back and that no size counts."""
    each = row["choices"]
    place = next((n for n, one in enumerate(each) if one["offer_id"] == at), 0)
    first = place // ON_A_PAGE * ON_A_PAGE
    shown = each[first : first + ON_A_PAGE]
    lines = [note] if note else []
    lines.append(say("sizes_title", language, name=row["product_name"], ref=ref))
    for one in shown:
        key = "sizes_line_kept" if one["reserved"] else "sizes_line"
        lines.append(
            say(
                key, language, which=one["label"], on_hand=one["on_hand"], kept=one["reserved"],
                available=max(one["available"], 0),
            )
        )  # fmt: skip
    if back:
        which = ", ".join(f"{one['label']} ({one['pieces']})" for one in back)
        lines.append(say("sizes_back", language, which=which))
    lines.append(say("sizes_how", language, ref=ref))
    rows: list[list[kb.Button]] = [
        [
            {"text": "➖", "callback_data": f"zl:{one['offer_id'].hex}"},
            {
                "text": f"{' '.join(one['words'])[:28]}: {one['on_hand']}",
                "callback_data": f"z:{one['offer_id'].hex}",
            },
            {"text": "➕", "callback_data": f"zm:{one['offer_id'].hex}"},
        ]
        for one in shown
    ]
    turn = [
        {"text": sign, "callback_data": f"z:{each[there]['offer_id'].hex}"}
        for sign, there in (("‹", first - ON_A_PAGE), ("›", first + ON_A_PAGE))
        if 0 <= there < len(each)
    ]
    return "\n".join(lines), kb.markup([*rows, turn])


def named(row: dict[str, Any], words: str) -> dict[uuid.UUID, int] | None:
    """The counts of `41=3, 42=0`; None: something in it is no size of this product, or cannot be
    read. Nothing is guessed."""
    found: dict[uuid.UUID, int] = {}
    at = 0
    known = {frozenset(_plain(word) for word in one["words"]): one["offer_id"] for one in row["choices"]}  # fmt: skip
    while at < len(words):
        match = _ONE.match(words, at)
        if match is None:
            return None if words[at:].strip() else found or None
        which = _which(known, match.group(1))
        if which is None or which in found:
            return None
        found[which] = int(match.group(2))
        at = match.end()
    return found or None


def _plain(word: str) -> str:
    """A word as it is compared: a common colour in either language is the same colour."""
    word = cleaned(word)
    kept = colour_kept(word) if 0 < len(word) <= WORD_MAX else word
    return kept if kept in COLOURS else word.casefold()


def _which(known: dict[frozenset[str], uuid.UUID], words: str) -> uuid.UUID | None:
    """One size among those of the product: "41", or "41 black" in whichever order."""
    seen = cleaned(words)
    whole = known.get(frozenset({_plain(seen)}))
    if whole is not None:
        return whole
    parts = seen.split(" ")
    for cut in range(1, len(parts)):
        two = frozenset({_plain(" ".join(parts[:cut])), _plain(" ".join(parts[cut:]))})
        if two in known:
            return known[two]
    return None

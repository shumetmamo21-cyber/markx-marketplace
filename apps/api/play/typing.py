"""Amounts as people type them (D-189): with a comma, a space, an Ethiopic comma, half a birr, and the word
for birr before or behind it. In a form the page reads what was typed and sends santim; the bot reads
the text itself. So wherever somebody in the play types an amount, it goes through here."""

from __future__ import annotations

from random import Random

from markx.core.money import typed_birr

_HOW = Random(189)  # noqa: S311 (a play, not a secret)


def typed(santim: int, how: Random = _HOW, *, price: bool = False) -> str:
    """The same amount, in one of the ways in which people write it; of a price without a comma before the
    cents, which MarkX does not take there (P-189-3)."""
    birr, cents = divmod(santim, 100)
    between = how.choice(("", "", ",", " ", "፣", "\u00a0"))
    whole = f"{birr:,}".replace(",", between)
    if cents:
        point = how.choice((".", ".", "," if between in ("", " ", "\u00a0") and not price else "."))
        # "1500.5" for fifty cents.
        whole += point + (
            str(cents // 10) if cents % 10 == 0 and how.random() < 0.5 else f"{cents:02d}"
        )
    return how.choice(("{}", "{}", " {} ", "{} ብር", "{}ብር", "ብር {}", "{} birr", "{} Birr", "ETB {}", "{} br")).format(whole)  # fmt: skip


def in_the_form(santim: int, *, price: bool = False) -> int:
    """Typed into a form of a page, which reads it by the same rules as the bot (one list of examples
    holds `lib/amounts.ts` and `core/money.py` together) and sends this."""
    text = typed(santim, price=price)
    read = typed_birr(text, price=price)
    assert read == santim, (text, read, santim)
    return read

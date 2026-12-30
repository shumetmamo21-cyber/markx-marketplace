"""Money as whole santim (blueprint G.1). One birr is 100 santim.

Never a float and never a rounded decimal: 0.1 + 0.2 != 0.3 in binary floating
point, and the error compounds across cart lines, fees and refunds.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

SUPPORTED_CURRENCIES = ("ETB",)
SANTIM_PER_BIRR = 100
BPS_DENOMINATOR = 10_000  # 100% in basis points; 250 bps is 2.50%

Language = Literal["am", "en"]

# How people type an amount (D-189), as `apps/web/src/lib/amounts.ts` reads it: digits, or groups of
# three with one sign between them (a comma, the Ethiopic comma, or a space of any kind), and at most
# two digits after a point or a comma. `tests/fixtures/typed_amounts.json` holds the two together.
_CURRENCY = r"(?:birr|br\.?|etb|\u1265\u122d)"  # the last one is birr in Amharic letters
_TYPED = re.compile(
    rf"(?:{_CURRENCY}\s*)?"
    r"(?P<birr>[0-9]+|[1-9][0-9]{0,2}(?P<between>[,፣\s])[0-9]{3}(?:(?P=between)[0-9]{3})*)"
    r"(?:(?P<point>[.,፣])(?P<santim>[0-9]{1,2}))?"
    rf"(?:\s*{_CURRENCY})?",
    re.IGNORECASE,
)
# What nobody sees, and what comes along when a number is copied out of a message.
_INVISIBLE = re.compile("[\x1c-\x1f\x85\u200b-\u200f\u2060\ufeff]")
MOST_BIRR_DIGITS = 8

_BIRR_INPUT = re.compile(r"^(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?$")


@dataclass(frozen=True, slots=True, order=False)
class Money:
    amount: int
    currency: str = "ETB"

    def __post_init__(self) -> None:
        # bool is a subclass of int; a True/False amount is always a bug.
        if not isinstance(self.amount, int) or isinstance(self.amount, bool):
            raise TypeError(f"amount must be an integer number of santim, got {self.amount!r}")
        if self.currency not in SUPPORTED_CURRENCIES:
            raise ValueError(f"unsupported currency {self.currency!r}")

    @classmethod
    def zero(cls, currency: str = "ETB") -> Money:
        return cls(0, currency)

    @classmethod
    def from_birr_text(cls, text: str, currency: str = "ETB") -> Money:
        """Parse what a seller types: "12500", "12,500" or "12,500.50"."""
        match = _BIRR_INPUT.fullmatch(text.strip())
        if match is None:
            raise ValueError(f"not a valid birr amount: {text!r}")
        birr = int(match.group(1).replace(",", ""))
        santim_text = match.group(2) or ""
        santim = int(santim_text.ljust(2, "0")) if santim_text else 0
        return cls(birr * SANTIM_PER_BIRR + santim, currency)

    def _require_same_currency(self, other: Money) -> None:
        if self.currency != other.currency:
            raise ValueError(f"currency mismatch: {self.currency} and {other.currency}")

    def __add__(self, other: Money) -> Money:
        self._require_same_currency(other)
        return Money(self.amount + other.amount, self.currency)

    def __sub__(self, other: Money) -> Money:
        self._require_same_currency(other)
        return Money(self.amount - other.amount, self.currency)

    def __mul__(self, quantity: int) -> Money:
        if not isinstance(quantity, int) or isinstance(quantity, bool):
            raise TypeError("money can only be multiplied by a whole quantity")
        return Money(self.amount * quantity, self.currency)

    def __lt__(self, other: Money) -> bool:
        self._require_same_currency(other)
        return self.amount < other.amount

    def __le__(self, other: Money) -> bool:
        self._require_same_currency(other)
        return self.amount <= other.amount

    def portion_bps(self, bps: int) -> Money:
        """A share of this amount in basis points, rounded half up to a santim."""
        if not isinstance(bps, int) or isinstance(bps, bool) or not 0 <= bps <= BPS_DENOMINATOR:
            raise ValueError(f"basis points must be a whole number from 0 to 10000, got {bps!r}")
        if self.amount < 0:
            raise ValueError("a share of a negative amount is not defined")
        return Money((self.amount * bps + BPS_DENOMINATOR // 2) // BPS_DENOMINATOR, self.currency)

    def format(self, language: Language = "en") -> str:
        """ "ETB 12,500" in English and "12,500 ብር" in Amharic (blueprint I.7)."""
        sign = "-" if self.amount < 0 else ""
        birr, santim = divmod(abs(self.amount), SANTIM_PER_BIRR)
        number = f"{birr:,}" if santim == 0 else f"{birr:,}.{santim:02d}"
        if language == "am":
            return f"{sign}{number} ብር"
        return f"{sign}{self.currency} {number}"


def typed_birr(text: str, *, price: bool = False) -> int | None:
    """An amount of birr as somebody typed it, in santim: "1500", "1,500", "1 500 ብር", "1500.5",
    "1፣500 birr". None when it is no amount, or could mean two things: "1.500" may be one birr and a
    half or fifteen hundred, and nobody guesses which.

    "555,50" is 555 birr and 50 cents of money that was paid. PROVISIONAL (P-189-3): in a `price` a
    comma before one or two digits is refused, for a shop that means 12,500 and types "12,50" would
    sell for twelve birr and a half."""
    match = _TYPED.fullmatch(_INVISIBLE.sub("", text).strip())
    if match is None or (price and match["point"] in (",", "፣")):
        return None
    if match["between"] and not match["between"].isspace() and match["point"] in (",", "፣"):
        return None  # "1,500,50": the same sign for two things
    birr = re.sub(r"[^0-9]", "", match["birr"])
    if len(birr) > MOST_BIRR_DIGITS:
        return None
    return int(birr) * SANTIM_PER_BIRR + int((match["santim"] or "").ljust(2, "0"))

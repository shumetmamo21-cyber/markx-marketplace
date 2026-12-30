"""Where the shops and the buyers of the play live, and what each shop asks for its deliveries.

Ten of the thirty shops and a third of the buyers are in other towns than Addis Ababa (D-180). What
a shop asks is written here once: the shop says it on its page "Delivery", and the play's book works
out from it what holds for each buyer. It never asks MarkX for a price or a day.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from play.typing import in_the_form

CAPITAL = "addis_ababa"
# MarkX's prices, in Addis Ababa alone: within a day.
MARKX = {"seller_rider": 15_000, "partner_courier": 22_000}
REGION = {
    CAPITAL: "addis_ababa", "hawassa": "sidama", "bahir_dar": "amhara", "mekelle": "tigray",
    "adama": "oromia", "jimma": "oromia", "dire_dawa": "dire_dawa",
    "other_oromia": "oromia", "other_sidama": "sidama",
}  # fmt: skip


@dataclass(frozen=True, slots=True)
class Home:
    """A town, or a place that is not on the list and whose name was typed. `part`: a part of Addis
    Ababa for which staff have set no price (D-182)."""

    town: str
    typed: str | None = None
    part: str | None = None

    def same_as(self, other: Home) -> bool:
        """Two typed names are two places until staff put them on the list."""
        return self.typed is None and other.typed is None and self.town == other.town


@dataclass(frozen=True, slots=True)
class Price:
    carrier: str
    fee: int  # in cents
    days: int


@dataclass(frozen=True, slots=True)
class Sends:
    """`own`: "markx", a price of the shop's, or None: people fetch it. `others`: one price for all
    other towns. `single`: other ones for a town, or for a region as "region:..."; None: not there."""

    own: Price | str | None = "markx"
    others: Price | None = None
    carrier: str | None = None
    single: dict[str, tuple[int, int] | None] = field(default_factory=dict)

    @property
    def by(self) -> str | None:
        return self.others.carrier if self.others else self.carrier


@dataclass(frozen=True, slots=True)
class Way:
    fee: int
    hours: int | None
    far: bool


# A part of Addis Ababa without a price of MarkX's: a shop that says nothing brings nothing there.
QUIET_PART = "kality"
QUIET = Home(CAPITAL, part=QUIET_PART)
RIDER, BUS = "seller_rider", "transport"
NOWHERE = Sends(own=None)
HOMES = {
    1: Home("hawassa"), 4: Home("bahir_dar"), 7: Home("mekelle"), 10: Home("hawassa"),
    12: Home("other_oromia", "Melka Guba"), 13: Home("bahir_dar"), 16: Home("adama"),
    20: Home("dire_dawa"), 23: Home("hawassa"), 25: Home("bahir_dar"),
}  # fmt: skip
SENDS = {
    # In Addis Ababa: most say nothing. These do, and two more while the month goes by (`SAID_LATER`).
    0: Sends(others=Price(BUS, 22_000, 3),
             single={"region:tigray": (39_000, 6), "hawassa": (17_525, 2)}),
    2: Sends(own=Price(RIDER, 9_900, 1)),
    6: Sends(own=Price(RIDER, 13_075, 2)),
    15: Sends(own=Price(RIDER, 11_000, 1), others=Price(BUS, 28_000, 4)),
    14: Sends(others=Price(RIDER, 41_000, 2)),
    22: Sends(others=Price(BUS, 30_000, 5)),
    # Elsewhere: whoever says nothing hands over at the shop (10).
    1: Sends(Price(RIDER, 7_000, 1), Price(BUS, 26_000, 4)),
    4: Sends(Price(RIDER, 5_000, 1)),
    7: Sends(Price(RIDER, 6_550, 1), carrier=BUS,
             single={"region:amhara": (18_000, 3), CAPITAL: (30_000, 4), "hawassa": (42_000, 6)}),
    12: Sends(Price(RIDER, 4_000, 1), Price(BUS, 33_000, 6)),
    13: Sends(Price(RIDER, 8_000, 1), Price(BUS, 24_000, 3),
              single={"region:tigray": None, CAPITAL: (15_000, 2), "hawassa": (31_075, 5)}),
    16: Sends(Price(RIDER, 4_500, 1), Price(RIDER, 20_000, 3)),
    20: Sends(own=None),
    23: Sends(Price(RIDER, 9_000, 1), Price(BUS, 35_000, 5)),
    25: Sends(own=None, others=Price(BUS, 27_500, 4)),
}  # fmt: skip
# Two shops of Addis Ababa put up their goods for pick-up only, and say on a day of the play where they
# send. Asked "Send them too?", the first sends all of them, the second one that it chooses.
SAID_LATER = {
    21: (Sends(own=Price(RIDER, 8_050, 1)), "all"), 19: (Sends(own=Price(RIDER, 10_025, 2)), "chosen"),
}  # fmt: skip
# A third of the buyers, one after the other.
ELSEWHERE = (
    Home("hawassa"), Home("bahir_dar"), Home("mekelle"), Home("hawassa"), Home("bahir_dar"),
    Home("other_sidama", "Shebedino"), Home("adama"), Home("bahir_dar"), Home("hawassa"),
    Home("jimma"), Home("dire_dawa"),
)  # fmt: skip


def home_of_shop(number: int) -> Home:
    return HOMES.get(number, Home(CAPITAL))


def sends_of_shop(number: int) -> Sends:
    return SENDS.get(number, NOWHERE if number in HOMES else Sends())


def home_of_buyer(number: int) -> Home:
    if number % 3 == 1:
        return ELSEWHERE[number // 3 % len(ELSEWHERE)]
    return QUIET if number % 9 == 0 else Home(CAPITAL)


def ways(
    sends: Sends, stands: Home, goes: Home, *, by_rider: bool, by_courier: bool, counter: bool,
    stays: bool = False,
) -> dict[str, Way]:  # fmt: skip
    """How something of this shop reaches this buyer, for how much and in how many hours."""
    near, sent, out = stands.same_as(goes), by_rider or by_courier, {}
    if near and sends.own == "markx" and not goes.part:
        chosen = {"seller_rider": by_rider, "partner_courier": by_courier}
        out = {how: Way(fee, 24, False) for how, fee in MARKX.items() if chosen[how]}
    elif near and isinstance(sends.own, Price) and sent:
        out[sends.own.carrier] = Way(sends.own.fee, sends.own.days * 24, False)
    elif not near and sent and not stays and sends.by:
        usual = (sends.others.fee, sends.others.days) if sends.others else None
        there = sends.single.get(goes.town, sends.single.get(f"region:{REGION[goes.town]}", usual))
        if there is not None:
            out[sends.by] = Way(there[0], there[1] * 24, True)
    # What is not brought to every part of the shop's town can be fetched there.
    if counter or sends.own is None or sends.own == "markx":
        out["shop_collection"] = Way(0, None, False)
    return out


def as_said(sends: Sends) -> dict[str, object]:
    """What the shop writes on its page "Delivery"."""

    def price(one: Price | str | None) -> dict[str, object] | None:
        if not isinstance(one, Price):
            return None
        return {
            "carrier": one.carrier,
            "fee_santim": in_the_form(one.fee, price=True),
            "days": one.days,
        }

    return {
        "own_town": "none" if sends.own is None else "shop" if price(sends.own) else "markx",
        "own": price(sends.own),
        "other_towns": "all" if sends.others else "some" if sends.by else "none",
        "carrier": sends.by,
        "others": price(sends.others),
        "prices": [
            {
                ("region" if name.startswith("region:") else "town"): name.removeprefix("region:"),
                **(
                    {"fee_santim": in_the_form(there[0], price=True), "days": there[1]}
                    if there
                    else {}
                ),
            }
            for name, there in sends.single.items()
        ],
    }

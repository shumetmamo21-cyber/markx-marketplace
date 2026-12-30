"""Shops that open, close, go away and come back, and a day of rest for everybody (D-171).

The shops have six kinds of weeks, one of them that of a shop from before D-171, which has said
nothing. In the calendar stand a shop that goes away on the website, one in the bot, one that lets
three orders pass on one day and one more on another, and a day of rest that the founder enters.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from functools import partial
from typing import Any

from sqlalchemy import text

from play.book import AS_BEFORE, BEGINS_WITH, DayHours, Shop
from play.clock import at, day_of
from play.market import Market
from play.people import refused
from play.stage import Stage

DAY = timedelta(days=1)
SHUT: DayHours = ()


def _from(*spans: tuple[str, str]) -> DayHours:
    def minutes(clock: str) -> int:
        hour, minute = clock.split(":")
        return int(hour) * 60 + int(minute)

    return tuple((minutes(begins), minutes(ends)) for begins, ends in spans)


OFFICE = _from(("08:30", "12:30"), ("13:30", "18:00"))
LONG = _from(("07:00", "22:00"))
NINE = _from(("09:00", "19:00"))
WHOLE = _from(("08:00", "20:00"))
FRIDAY = _from(("08:00", "11:30"), ("14:00", "20:00"))
WEEKS: tuple[tuple[DayHours, ...], ...] = (
    BEGINS_WITH,
    (*[OFFICE] * 5, _from(("09:00", "13:00")), SHUT),
    (LONG,) * 7,
    AS_BEFORE,  # of a shop from before D-171
    (SHUT, *[NINE] * 6),
    (*[WHOLE] * 4, FRIDAY, WHOLE, SHUT),
)
REST = ("A day of rest of the play", "የጨዋታው የእረፍት ቀን")


def _clock(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def says_its_hours(market: Market, shop: Shop, number: int) -> None:
    shop.week = WEEKS[number % len(WEEKS)]
    if shop.week is BEGINS_WITH:
        return
    if shop.week is AS_BEFORE:
        # As a shop stands there that was selling before: MarkX has no call that makes one.
        shop.says_hours = False
        with market.world.engine.begin() as connection:
            connection.execute(
                text("update stores set week_hours = null where seller_id = :shop"),
                {"shop": shop.id},
            )
        return
    week: list[Any] = []
    for day in shop.week:
        hours: dict[str, str] | None = None
        if day:
            hours = {"open": _clock(day[0][0]), "close": _clock(day[-1][1])}
            if len(day) == 2:
                hours |= {"break_from": _clock(day[0][1]), "break_to": _clock(day[1][0])}
        week.append(hours)
    shop.owner.browser.put(f"/seller/{shop.id}/hours", {"week": week})


class ComeAndGo:
    def __init__(self, stage: Stage) -> None:
        self.stage, self.book = stage, stage.book
        self.world = stage.world
        self.said: list[str] = []

    def write_into_the_calendar(self, first: date, last: date) -> None:
        days = (last - first).days
        rides = [s for s in self.book.shops if s.kind == "rider" and s is not self.book.shops[0]]
        by_web = next(s for s in rides if not s.owner.telegram_works)
        by_bot = next(s for s in rides if s.owner.telegram_works)
        silent = next(s for s in reversed(rides) if s is not by_web and s is not by_bot)
        week = days < 10
        goes = first + DAY * max(1, days * 3 // 10)
        for shop, day, away, back in (
            (by_web, goes, 2 if week else 5, None),
            (by_bot, goes + DAY, 4 if week else 14, 2),
        ):
            # Nobody begins something with it that it could not end.
            self.stage.at_moment(at(day, "06:31"), partial(self.stage.resting.add, shop.name))
            self.stage.at_moment(at(day, "10:03"), partial(self._goes_away, shop, day + DAY * away))
            if back is not None:
                self.stage.at_moment(at(day + DAY * back, "09:42"), partial(self._comes_back, shop))
        rest = first + DAY * max(2, days * 4 // 10)
        self.stage.at_moment(at(rest, "08:43"), partial(self._a_day_of_rest, rest + 2 * DAY))
        quiet = first + DAY * max(1, days * 5 // 10)
        while not self.book.hours_on(silent, quiet) or quiet == rest + 2 * DAY:
            quiet += DAY
        self.stage.at_moment(at(quiet, "06:32"), partial(self.stage.resting.add, silent.name))
        # Three on one day are not enough: MarkX has it as away after the one on another day (D-184).
        again = quiet + DAY
        while not self.book.hours_on(silent, again) or again == rest + 2 * DAY:
            again += DAY
        for day, minute in ((quiet, 3), (quiet, 14), (quiet, 25), (again, 5)):
            self.stage.at_moment(at(day, f"15:{minute:02d}"), partial(self._nobody_answers, silent))
        for number in range(days + 40):
            self.stage.at_moment(at(first + DAY * number, "09:33"), self._back_from_silence)

    # -- away -----------------------------------------------------------------------------------

    def _waits(self, shop: Shop) -> list[str]:
        waiting = [p for p in self.book.parts if p.shop is shop and p.status == "placed"]
        return sorted(part.code for part in waiting)

    def _goes_away(self, shop: Shop, back_on: date) -> None:
        """First what waits for its answer; MarkX names the same orders as the book."""
        browser = shop.owner.browser
        waits = self._waits(shop)
        path = f"/seller/{shop.id}/away"
        if waits:
            body = {"back_on": back_on.isoformat()}
            refused(lambda: browser.put(path, body), "orders_wait_for_answer")
            named = sorted(one["order_code"] for one in browser.get(f"/seller/{shop.id}/hours")["waiting"])  # fmt: skip
            assert named == waits, (named, waits)
            later = self.world.clock.now() + timedelta(minutes=37)
            self.stage.at_moment(later, partial(self._goes_away, shop, back_on))
            return
        if shop.owner.telegram_works and not self.world.telegram.away:
            said = shop.owner.says(text="/away")
            days = [b["callback_data"] for row in said["reply_markup"]["inline_keyboard"] for b in row if "callback_data" in b]  # fmt: skip
            shop.owner.presses(next(one for one in days if one.endswith(f"{back_on:%Y%m%d}")))
        else:
            browser.put(path, {"back_on": back_on.isoformat()})
        self.book.goes_away(shop, back_on)
        self._is_seen_and_not_ordered(shop, back_on)
        self.said.append(f"{shop.name} is away until {back_on}")

    def _is_seen_and_not_ordered(self, shop: Shop, back_on: date | None) -> None:
        good = next(g for g in shop.goods if self.book.is_there(g))
        buyer = self.stage.market.buyers[0]
        offers = buyer.browser.get(f"/catalog/products/{good.slug}/offers")["offers"]
        seen = [one for one in offers if one["variant_id"] == good.variant_id]
        mine = next(one for one in seen if one["id"] == good.offer_id)
        assert mine["takes_orders"] is False
        assert mine["opening"]["back_on"] == (back_on.isoformat() if back_on else None)
        behind = seen[seen.index(mine) + 1 :]
        assert not any(one["in_stock"] and one["takes_orders"] for one in behind), (
            "it stands behind"
        )
        refused(
            lambda: buyer.browser.put(f"/cart/items/{good.offer_id}", {"quantity": 1}),
            "shop_takes_no_orders",
        )

    def _comes_back(self, shop: Shop) -> None:
        if self.book.shops and shop.away_since is None:
            return
        if shop.owner.telegram_works and not self.world.telegram.away:
            shop.owner.presses(f"w:{shop.id.replace('-', '')}:now")
        else:
            shop.owner.browser.post(f"/seller/{shop.id}/back")
        self.book.comes_back(shop)
        self.stage.acts.confirms_prices(shop)
        self.stage.resting.discard(shop.name)
        self.said.append(f"{shop.name} is back")

    def _back_from_silence(self) -> None:
        """Each morning: whom MarkX has as away reads why, and says that it is there. Whoever came
        back by itself confirms its prices."""
        for shop in self.book.open_shops:
            if shop.away_since is not None and shop.back_on is None:
                self._is_seen_and_not_ordered(shop, None)
                self._comes_back(shop)
            elif (
                shop.away_since is None
                and shop.returned_at is not None
                and day_of(shop.returned_at) == self.world.clock.today()
            ):
                self.stage.acts.confirms_prices(shop)
                self.stage.resting.discard(shop.name)

    # -- three in a row -------------------------------------------------------------------------

    def _nobody_answers(self, shop: Shop) -> None:
        good = self.stage.something_of(shop)
        buyer, how = self.stage.somebody_for(good)
        order = self.stage.acts.order(buyer, [(good, 1)], how)
        order.parts[0].way = "three in a row that nobody answers"
        self.stage.busy[buyer.name] = order
        self.stage.taken.discard(buyer.name)
        self.said.append(f"nobody answers {order.code} in {shop.name}")

    # -- a day of rest --------------------------------------------------------------------------

    def _a_day_of_rest(self, day: date) -> None:
        founder = self.stage.market.founder.browser
        names = {"name_en": REST[0], "name_am": REST[1]}
        founder.put(f"/admin/rest-days/{day}", names)
        self.book.rests(day, REST)
        # One more by mistake, taken back at once: it changes nothing.
        wrong = day + 20 * DAY
        founder.put(f"/admin/rest-days/{wrong}", names)
        left = founder.put(f"/admin/rest-days/{wrong}", {**names, "is_active": False})
        assert [one["day"] for one in left] == [day.isoformat()], left
        opens = next(s for s in self.book.shops if s.says_hours and s.week[day.weekday()])
        opens.owner.browser.put(f"/seller/{opens.id}/rest-days/{day}", {"is_open": True})
        opens.works_on.add(day)
        self.said.append(f"{day} is a day of rest; {opens.name} is open")


def closed_when_ordered(stage: Stage, shop: Shop, moment: datetime) -> bool:
    """Whether the buyer hears that it is closed: its hours say so, or a day of rest does."""
    book = stage.book
    if book.is_open(shop, moment):
        return False
    opens = book.opens(shop, moment)
    assert opens is not None
    day, rests = day_of(moment), False
    while day < day_of(opens):
        rests = rests or (day in book.rest and day not in shop.works_on)
        day += DAY
    return shop.says_hours or rests

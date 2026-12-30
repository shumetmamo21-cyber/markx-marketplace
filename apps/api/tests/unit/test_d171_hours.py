"""D-171: when a shop is open. The arithmetic alone, beside a second one that counts minutes."""

from __future__ import annotations

import random
from datetime import UTC, date, datetime, timedelta

import pytest

from markx.sellers.hours import (
    ADDIS_ABABA,
    NOBODY_KNOWS,
    Hours,
    NotHours,
    everyday,
    read_week,
)

WEEKDAY = {"open": "08:30", "close": "18:00", "break_from": "12:30", "break_to": "13:30"}
WEEK = [*([WEEKDAY] * 5), {"open": "09:00", "close": "13:00"}, None]
CHRISTMAS = date(2027, 1, 7)  # a Thursday
GONE, BACK = datetime(2027, 2, 3, 10, 15, tzinfo=ADDIS_ABABA), date(2027, 2, 10)
SHOP = Hours(read_week(WEEK), own=True, rest={CHRISTMAS}, away_since=GONE, back_on=BACK)
THREE_DAYS = timedelta(days=3)
WINDOW = 30
# An order that comes while the shop is closed can be answered until it has been open for so long
# (D-184).
AFTER = 120


def at(day: str, clock: str) -> datetime:
    return datetime.fromisoformat(f"{day}T{clock}:00+03:00")


def _open(moment: datetime) -> bool:
    """The same in another way: one minute, and the rules one after the other."""
    here = moment.astimezone(ADDIS_ABABA)
    minute = here.strftime("%H:%M")
    day = WEEK[here.weekday()]
    if here.date() == CHRISTMAS or (here >= GONE and here.date() < BACK) or day is None:
        return False
    at_break = "break_from" in day and day["break_from"] <= minute < day["break_to"]
    return day["open"] <= minute < day["close"] and not at_break


def test_every_minute_counts_only_while_the_shop_is_open() -> None:
    chance = random.Random(171)  # noqa: S311
    for _ in range(300):
        placed = datetime(2027, 1, 1, tzinfo=UTC) + timedelta(minutes=chance.randrange(50 * 1440))
        window = chance.randint(1, 700)
        assert SHOP.is_open(placed) == _open(placed)
        moment, counted = placed, 0
        while counted < window:
            counted += _open(moment)
            moment += timedelta(minutes=1)
        assert SHOP.answer_by(placed, window) == moment
        assert SHOP.open_minutes(placed, moment) == window


def test_an_order_of_the_night_has_two_hours_after_the_opening() -> None:
    """D-184, beside a sum that goes minute by minute: an order for which the shop is open long enough
    has its minutes; any other is answered until the shop has been open for two hours after that."""
    chance = random.Random(184)  # noqa: S311
    for _ in range(300):
        placed = datetime(2027, 1, 1, tzinfo=UTC) + timedelta(minutes=chance.randrange(50 * 1440))
        stays = all(_open(placed + timedelta(minutes=one)) for one in range(WINDOW))
        moment = placed
        if stays:
            moment += timedelta(minutes=WINDOW)
        else:
            while _open(moment):  # what is left before it closes
                moment += timedelta(minutes=1)
            counted = 0
            while counted < AFTER:
                counted += _open(moment)
                moment += timedelta(minutes=1)
        assert SHOP.stays_open(placed, WINDOW) == stays
        assert SHOP.answer_until(placed, WINDOW, AFTER) == moment, placed
    # Day and night: midnight closes nothing.
    always = Hours(everyday(0, 24))
    assert always.answer_until(at("2027-01-03", "23:50"), 30, AFTER) == at("2027-01-04", "00:20")
    assert always.opened_at(at("2027-01-03", "12:00")) is None


def test_when_it_opened() -> None:
    monday = "2027-01-11"
    assert SHOP.opened_at(at(monday, "08:29")) is None
    assert SHOP.opened_at(at(monday, "08:30")) == at(monday, "08:30")
    assert SHOP.opened_at(at(monday, "12:45")) is None  # its break
    assert SHOP.opened_at(at(monday, "14:00")) == at(monday, "13:30")
    late = Hours(read_week([{"open": "18:00", "close": "24:00"}, {"open": "00:00", "close": "02:00"}, *[None] * 5]))  # fmt: skip
    assert late.opened_at(at("2027-01-12", "01:00")) == at(monday, "18:00")


def test_a_shop_that_said_nothing_is_open_as_before() -> None:
    usual = Hours(everyday(8, 20))
    assert usual.answer_by(at("2027-01-03", "07:00"), 30) == at("2027-01-03", "08:30")  # a Sunday
    assert usual.answer_by(at("2027-01-03", "19:50"), 30) == at("2027-01-04", "08:20")
    # Hours that are none are day and night (`orders.business_open_hour`).
    for hours in (everyday(20, 8), everyday(0, 24)):
        assert Hours(hours).answer_by(at("2027-01-03", "23:50"), 30) == at("2027-01-04", "00:20")
    # What counts against it is the clock, as before.
    assert usual.counted_minutes(at("2027-01-03", "19:00"), at("2027-01-04", "09:00")) == 14 * 60


def test_when_it_opens_and_from_when_an_order_can_be_placed() -> None:
    sunday = at("2027-01-10", "10:00")
    assert SHOP.opens_at(sunday) == at("2027-01-11", "08:30")
    assert SHOP.takes_orders_from(sunday, THREE_DAYS, WINDOW, AFTER) is None
    # At noon it has a break.
    assert SHOP.opens_at(at("2027-01-11", "12:45")) == at("2027-01-11", "13:30")
    assert SHOP.closes_at(at("2027-01-11", "09:00")) == at("2027-01-11", "12:30")
    # Away: from the day on which it is back, and not before.
    away = at("2027-02-05", "09:00")
    assert SHOP.is_away(away)
    assert SHOP.opens_at(away) == at("2027-02-10", "08:30")
    assert SHOP.takes_orders_from(away, THREE_DAYS, WINDOW, AFTER) == at("2027-02-10", "00:00")
    assert not SHOP.is_away(at("2027-02-10", "00:00"))
    assert SHOP.is_open(at("2027-02-03", "10:14"))
    assert not SHOP.is_open(at("2027-02-03", "10:15"))
    # Without a day nobody knows.
    unknown = Hours(read_week(WEEK), away_since=GONE)
    assert unknown.opens_at(away) is None
    assert unknown.takes_orders_from(away, THREE_DAYS, WINDOW, AFTER) == NOBODY_KNOWS
    # A shop that is open on Saturday alone takes orders three days before.
    saturday = Hours(read_week([None] * 5 + [{"open": "09:00", "close": "13:00"}, None]), own=True)
    assert saturday.takes_orders_from(at("2027-01-11", "09:00"), THREE_DAYS, WINDOW, AFTER) == at("2027-01-13", "09:00")  # fmt: skip
    assert saturday.takes_orders_from(at("2027-01-13", "09:00"), THREE_DAYS, WINDOW, AFTER) is None


def test_a_day_of_rest_closes_it_unless_it_says_that_it_is_open() -> None:
    eve = at("2027-01-06", "17:45")
    assert SHOP.answer_by(eve, 30) == at("2027-01-08", "08:45")
    assert SHOP.answer_until(eve, 30, AFTER) == at("2027-01-08", "10:30")
    works = Hours(SHOP.week, own=True, rest={CHRISTMAS}, works={CHRISTMAS})
    assert works.answer_by(eve, 30) == at("2027-01-07", "08:45")
    assert works.answer_until(eve, 30, AFTER) == at("2027-01-07", "10:30")


def test_a_day_ago_without_the_days_on_which_it_was_closed() -> None:
    monday = at("2027-01-11", "10:00")
    assert SHOP.ago(monday, 24) == at("2027-01-09", "10:00")  # Saturday: Sunday does not count
    assert Hours(everyday(8, 20)).ago(monday, 24) == at("2027-01-10", "10:00")
    assert SHOP.ago(at("2027-01-08", "10:00"), 24) == at("2027-01-06", "10:00")  # over Christmas


@pytest.mark.parametrize(
    ("day", "code"),
    [
        ({"open": "8:30", "close": "18:00"}, "hours_not_a_time"),
        ({"open": "18:00", "close": "08:00"}, "hours_end_before_begin"),
        ({"open": "08:00", "close": "18:00", "break_from": "12:00"}, "hours_break_half"),
        ({"open": "08:00", "close": "18:00", "break_from": "07:00", "break_to": "09:00"}, "hours_break_outside"),
        ({"open": "08:00", "close": "18:00", "break_from": "13:00", "break_to": "12:00"}, "hours_break_outside"),
    ],
)  # fmt: skip
def test_hours_that_cannot_be_are_refused_and_named(day: dict[str, str], code: str) -> None:
    with pytest.raises(NotHours) as refused:
        read_week([None, None, day, None, None, None, None])
    assert (refused.value.code, refused.value.day) == (code, 2)


def test_a_week_has_seven_days() -> None:
    with pytest.raises(NotHours):
        read_week([WEEKDAY])


def test_no_order_waits_longer_also_when_the_shop_closes_before_it_could_answer() -> None:
    """A Friday evening, a weekend at home and a day of rest: fifteen minutes are left today, and
    the next ones come after more than three days."""
    rest = Hours(read_week([{"open": "08:00", "close": "20:00"}] * 5 + [None] * 2), own=True, rest={date(2027, 1, 11)})  # fmt: skip
    friday = at("2027-01-08", "19:45")
    assert rest.answer_by(friday, WINDOW) == at("2027-01-12", "08:15")
    assert rest.takes_orders_from(friday, THREE_DAYS, WINDOW, AFTER) == at("2027-01-09", "08:00")
    assert rest.takes_orders_from(at("2027-01-08", "19:30"), THREE_DAYS, WINDOW, AFTER) is None
    # The same by minutes: of every order that is taken no wait is longer.
    chance = random.Random(1711)  # noqa: S311
    for shop in (rest, SHOP):
        for _ in range(300):
            placed = datetime(2027, 1, 1, tzinfo=UTC) + timedelta(minutes=chance.randrange(30 * 1440))  # fmt: skip
            waits, longest, moment = 0, 0, placed
            until = shop.answer_until(placed, WINDOW, AFTER)
            while moment < until:
                waits = 0 if shop.is_open(moment) else waits + 1
                longest, moment = max(longest, waits), moment + timedelta(minutes=1)
            free = shop.takes_orders_from(placed, THREE_DAYS, WINDOW, AFTER)
            assert (free is None) == (longest <= 3 * 1440), placed
            assert free is None or shop.takes_orders_from(free, THREE_DAYS, WINDOW, AFTER) is None


def test_a_shop_that_is_open_for_a_moment_in_the_week_still_sells() -> None:
    short = Hours(read_week([{"open": "09:00", "close": "09:10"}, *[None] * 6]), own=True)
    assert short.takes_orders_from(at("2027-01-11", "09:05"), THREE_DAYS, WINDOW, AFTER) is None
    assert short.takes_orders_from(at("2027-01-12", "09:00"), THREE_DAYS, WINDOW, AFTER) == at("2027-01-15", "09:00")  # fmt: skip


def test_the_moment_until_which_a_parcel_was_promised() -> None:
    """D-173: `after`, beside a sum that goes minute by minute and leaves out the closed days."""
    chance = random.Random(173)  # noqa: S311
    shop = Hours(read_week(WEEK), own=True, rest={CHRISTMAS})
    for _ in range(300):
        start = datetime(2027, 1, 1, tzinfo=UTC) + timedelta(minutes=chance.randrange(20 * 1440))
        hours = chance.randint(1, 60)
        moment, counted = start, 0
        while counted < hours * 60:
            here = moment.astimezone(ADDIS_ABABA)
            counted += WEEK[here.weekday()] is not None and here.date() != CHRISTMAS
            moment += timedelta(minutes=1)
        assert shop.after(start, hours) == moment
        assert not shop.ago(moment - timedelta(minutes=1), hours) > start

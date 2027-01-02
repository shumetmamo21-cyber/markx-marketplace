"""When a shop is open (D-171). Pure, no database.

A shop says for each day of the week from when to when it is open, with a break if it has one, or
that it is closed. A shop that has said nothing is open as "Settings" says, on all seven days, as
every shop was before. A day of rest for everybody closes it, unless it says that it is open. While
it is away it is not open at all.

**The time to answer runs only while the shop is open.** An order that comes while the shop is closed,
or so late that it closes before that time is over, can be answered until the shop has been open for
a while after that (`answer_until`, D-184). So does what MarkX counts against a shop run: `open_minutes` between two moments, and `day_ago`, which is 24 hours ago without
the days on which the shop was closed all day.

Ethiopia keeps UTC+3 all year, so a fixed offset is exact.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta, timezone
from typing import Any

ADDIS_ABABA = timezone(timedelta(hours=3), "EAT")
DAY = timedelta(days=1)
# So far ahead somebody looks for the next day on which a shop opens.
LOOK_AHEAD = 400

# From when to when, in minutes since midnight: one span, or two around a break.
Spans = tuple[tuple[int, int], ...]
_CLOCK = re.compile(r"([01]\d|2[0-3]):([0-5]\d)|24:00")


class NotHours(ValueError):
    """These are no hours of a day. `code` says why."""

    def __init__(self, code: str, day: int, field: str = "close") -> None:
        super().__init__(code)
        self.code, self.day, self.field = code, day, field


def _minutes(clock: Any, day: int) -> int:
    if not isinstance(clock, str) or not _CLOCK.fullmatch(clock):
        raise NotHours("hours_not_a_time", day)
    hours, minutes = clock.split(":")
    return int(hours) * 60 + int(minutes)


def read_week(week: Sequence[Mapping[str, Any] | None]) -> tuple[Spans, ...]:
    """The seven days, Monday first, as they are stored and as the pages send them."""
    if len(week) != 7:
        raise NotHours("hours_seven_days", 0)
    days: list[Spans] = []
    for number, day in enumerate(week):
        if day is None:
            days.append(())
            continue
        opens, closes = _minutes(day.get("open"), number), _minutes(day.get("close"), number)
        if opens >= closes:
            raise NotHours("hours_end_before_begin", number)
        begins, ends = day.get("break_from"), day.get("break_to")
        if begins is None and ends is None:
            days.append(((opens, closes),))
            continue
        if begins is None or ends is None:
            raise NotHours("hours_break_half", number, "break_to" if ends is None else "break_from")
        first, second = _minutes(begins, number), _minutes(ends, number)
        if not opens < first < second < closes:
            raise NotHours(
                "hours_break_outside", number, "break_from" if first <= opens else "break_to"
            )
        days.append(((opens, first), (second, closes)))
    return tuple(days)


def everyday(open_hour: int, close_hour: int) -> tuple[Spans, ...]:
    """The hours of "Settings", on all seven days. When they are no real span, day and night."""
    if not 0 <= open_hour < close_hour <= 24:
        open_hour, close_hour = 0, 24
    return (((open_hour * 60, close_hour * 60),),) * 7


@dataclass(frozen=True, slots=True)
class Hours:
    week: tuple[Spans, ...]
    # Whether the shop has said it itself; until then nothing about it is shown.
    own: bool = False
    rest: Collection[date] = field(default_factory=frozenset)
    # Days of rest on which this shop is open all the same.
    works: Collection[date] = field(default_factory=frozenset)
    # Away: closed from this moment until that day begins; without a day until somebody says so.
    away_since: datetime | None = None
    back_on: date | None = None

    # -- a day ----------------------------------------------------------------------------------

    def _said(self, day: date) -> Spans:
        """What the week says of this day, without looking whether the shop is away."""
        if day in self.rest and day not in self.works:
            return ()
        return self.week[day.weekday()]

    def spans(self, day: date) -> list[tuple[datetime, datetime]]:
        """From when to when it is open on this day."""
        midnight = datetime.combine(day, time(0), ADDIS_ABABA)
        found = []
        for begins, ends in self._said(day):
            start, end = midnight + timedelta(minutes=begins), midnight + timedelta(minutes=ends)
            if self.away_since is not None and end > self.away_since:
                back = self._back()
                if back is None or start < back:
                    end = min(end, self.away_since)
            if start < end:
                found.append((start, end))
        return found

    def _back(self) -> datetime | None:
        return (
            None if self.back_on is None else datetime.combine(self.back_on, time(0), ADDIS_ABABA)
        )

    def _closed_all_day(self, day: date) -> bool:
        return not self.spans(day)

    # -- a moment -------------------------------------------------------------------------------

    def is_away(self, now: datetime) -> bool:
        back = self._back()
        return (
            self.away_since is not None and now >= self.away_since and (back is None or now < back)
        )

    def closes_at(self, now: datetime) -> datetime | None:
        """When the span ends in which the shop is open now, or None."""
        for begins, ends in self.spans(_day(now)):
            if begins <= now < ends:
                return ends
        return None

    def is_open(self, now: datetime) -> bool:
        return self.closes_at(now) is not None

    def opens_at(self, now: datetime) -> datetime | None:
        """When it opens next; now, when it is open. None: nobody knows."""
        if self.is_open(now):
            return now
        first = _day(now)
        for ahead in range(LOOK_AHEAD):
            for begins, _ends in self.spans(first + ahead * DAY):
                if begins > now:
                    return begins
        return None

    def stays_open(self, moment: datetime, minutes: float) -> bool:
        """Whether it does not close within so many minutes. A shop that is open until midnight
        and from midnight on does not close in between."""
        end, at = moment + timedelta(minutes=minutes), moment
        while (closes := self.closes_at(at)) is not None:
            if closes >= end:
                return True
            at = closes
        return False

    def opened_at(self, now: datetime) -> datetime | None:
        """When it opened, if it is open now: the end of the last time that it was closed. None
        while it is closed, and when it has not been closed for days."""
        since: datetime | None = None
        for back in range(8):
            for begins, ends in reversed(self.spans(_day(now) - back * DAY)):
                if since is None:
                    if begins <= now < ends:
                        since = begins
                elif ends == since:
                    since = begins
                else:
                    return since
            if since is None:
                return None
        return None

    # -- the time that counts -------------------------------------------------------------------

    def answer_until(
        self, placed_at: datetime, minutes: float, after_opening: float, longest_wait: timedelta
    ) -> datetime:
        """Until when an order can be answered: for so many `minutes`, when the shop is open for as
        long; else until it has been open for `after_opening` minutes after it opens next (D-184).
        When it closes for longer than `longest_wait` before that, the time ends with that closing:
        no order waits longer for a shop to open. Never less than the plain `minutes`, by which
        `takes_orders_from` lets it come. Returns UTC."""
        plain = self.answer_by(placed_at, minutes)
        if self.stays_open(placed_at, minutes):
            return plain
        closed = placed_at
        while (closes := self.closes_at(closed)) is not None:
            closed = closes
        moment = self.opens_at(closed)
        remaining = timedelta(minutes=after_opening)
        while moment is not None:
            ends = self.closes_at(moment)
            assert ends is not None
            if moment + remaining <= ends:
                return max(plain, (moment + remaining).astimezone(UTC))
            remaining -= ends - moment
            opens = self.opens_at(ends)
            if opens is None or opens - ends > longest_wait:
                return max(plain, ends.astimezone(UTC))
            moment = opens
        return plain

    def answer_by(self, placed_at: datetime, minutes: float) -> datetime:
        """After so many minutes in which the shop is open. Returns UTC."""
        if placed_at.tzinfo is None:
            raise ValueError("placed_at must carry a time zone")
        if minutes <= 0:
            raise ValueError("the response window must be longer than zero")
        remaining = timedelta(minutes=minutes)
        moment = placed_at
        for ahead in range(LOOK_AHEAD):
            for begins, ends in self.spans(_day(placed_at) + ahead * DAY):
                start = max(begins, moment)
                if start >= ends:
                    continue
                if start + remaining <= ends:
                    return (start + remaining).astimezone(UTC)
                remaining -= ends - start
        # A shop that never opens: the check before an order lets nobody come here.
        return (placed_at + LOOK_AHEAD * DAY).astimezone(UTC)

    def open_minutes(self, start: datetime, end: datetime) -> float:
        """How long the shop was open between two moments."""
        total, day = timedelta(0), _day(start)
        while day <= _day(end):
            for begins, ends in self.spans(day):
                total += max(min(ends, end) - max(begins, start), timedelta(0))
            day += DAY
        return total.total_seconds() / 60

    def counted_minutes(self, start: datetime, end: datetime) -> float:
        """How long a shop needed for an answer: the time in which it was open, once it has said
        its hours. For any other the clock, as before, without the days it was closed all day."""
        if self.own:
            return self.open_minutes(start, end)
        total, day = end - start, _day(start)
        while day <= _day(end):
            if self._closed_all_day(day):
                midnight = datetime.combine(day, time(0), ADDIS_ABABA)
                total -= min(end, midnight + DAY) - max(start, midnight)
            day += DAY
        return total.total_seconds() / 60

    def ago(self, now: datetime, hours: int) -> datetime:
        """The moment from which `hours` have passed by now, without the days on which the shop
        was closed all day: who accepts an order on Saturday has not let it lie on Sunday."""
        remaining, moment = timedelta(hours=hours), now
        for back in range(LOOK_AHEAD):
            day = _day(now) - back * DAY
            midnight = datetime.combine(day, time(0), ADDIS_ABABA)
            if not self._closed_all_day(day):
                if moment - midnight >= remaining:
                    return moment - remaining
                remaining -= moment - midnight
            moment = midnight
        return moment

    def after(self, start: datetime, hours: int) -> datetime:
        """The first moment by which `hours` have passed since `start`, counted in the same way."""
        remaining, moment = timedelta(hours=hours), start
        for ahead in range(LOOK_AHEAD):
            day = _day(start) + ahead * DAY
            midnight = datetime.combine(day + DAY, time(0), ADDIS_ABABA)
            if not self._closed_all_day(day):
                if midnight - moment >= remaining:
                    return moment + remaining
                remaining -= midnight - moment
            moment = midnight
        return moment

    def takes_orders_from(
        self, now: datetime, longest_wait: timedelta, minutes: int
    ) -> datetime | None:
        """None: an order can be placed now. Else from when: no order waits longer than
        `longest_wait` for the shop to open, also not when it closes before the `minutes` to
        answer are over; and while it is away none is taken. A moment far ahead when nobody
        knows it."""
        if self.is_away(now):
            back = self._back()
            if back is None:
                return NOBODY_KNOWS
            return self.takes_orders_from(back, longest_wait, minutes) or back
        opens = self.opens_at(now)
        if opens is None:
            return NOBODY_KNOWS
        first = None if opens - now <= longest_wait else opens - longest_wait
        moment = first or now
        for _ in range(LOOK_AHEAD):
            after = self._too_long_closed(moment, longest_wait, minutes)
            if after is None:
                return None if moment == now else moment
            moment = after - longest_wait
        # Open for so little in a week that no answer fits between two such times.
        return first

    def _too_long_closed(
        self, placed: datetime, longest_wait: timedelta, minutes: int
    ) -> datetime | None:
        """When it opens after the first time closed for longer than `longest_wait` that comes
        before the end of the time to answer."""
        remaining, since = timedelta(minutes=minutes), placed
        for ahead in range(LOOK_AHEAD):
            for begins, ends in self.spans(_day(placed) + ahead * DAY):
                if ends <= placed:
                    continue
                if begins - since > longest_wait:
                    return begins
                remaining -= ends - max(begins, placed)
                if remaining <= timedelta(0):
                    return None
                since = ends
        return None


NOBODY_KNOWS = datetime(9999, 1, 1, tzinfo=UTC)


# Between eight in the morning and eight in the evening MarkX writes to people of its own accord
# (P-139-2, P-146-2).
WRITES_FROM, WRITES_UNTIL = 8, 20


def next_morning(now: datetime) -> datetime | None:
    """When the day begins on which something may be written; None by day, when it may be now."""
    here = now.astimezone(ADDIS_ABABA)
    if WRITES_FROM <= here.hour < WRITES_UNTIL:
        return None
    day = here.date() + (DAY if here.hour >= WRITES_UNTIL else timedelta(0))
    return datetime.combine(day, time(WRITES_FROM), ADDIS_ABABA).astimezone(UTC)


def _day(moment: datetime) -> date:
    return moment.astimezone(ADDIS_ABABA).date()

"""The clock of the play, which can be moved: for the program and for its database alike.

Python reads the time through `time_machine`. PostgreSQL has functions of its own named `now` and
`clock_timestamp` in the schema `public`, which add to the real time how far ahead the play is; the
play's database looks for a function there first. So a time that a table fills in by itself, and one
that the program writes, are of one clock. Between two moves both run on as real clocks do.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta, timezone

import time_machine
from sqlalchemy import Engine, text

ADDIS = timezone(timedelta(hours=3))

IN_THE_DATABASE = """
create table public.play_clock (ahead interval not null);
insert into public.play_clock values (interval '0');
grant select on public.play_clock to public;
create function public.now() returns timestamptz language sql stable parallel safe as
$$ select pg_catalog.now() + ahead from public.play_clock $$;
create function public.clock_timestamp() returns timestamptz language sql volatile parallel safe as
$$ select pg_catalog.clock_timestamp() + ahead from public.play_clock $$;
"""


def at(day: date, clock: str) -> datetime:
    """That day at that time in Addis Ababa: `at(day, "14:30")`."""
    return datetime.combine(day, time.fromisoformat(clock), ADDIS)


def day_of(moment: datetime) -> date:
    return moment.astimezone(ADDIS).date()


class Clock:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine
        self._travel: time_machine.travel | None = None

    def now(self) -> datetime:
        return datetime.now(UTC)

    def today(self) -> date:
        return day_of(self.now())

    def move_to(self, moment: datetime) -> None:
        """Forward only: nothing that people do can be undone by a clock."""
        if self._travel is not None:
            # People take real time for what they do, so a moment may be a little over already.
            assert moment >= self.now() - timedelta(minutes=10), (moment, self.now())
            if moment <= self.now():
                return
            self._travel.stop()
        self._travel = time_machine.travel(moment, tick=True)
        self._travel.start()
        # How far the program is ahead by now, so that its database is not ahead of the program: a
        # message that the database had written some thousandths of a second later than the program's
        # own moment was not due yet, and went out with the next pass, minutes later, or never (D-189).
        played = datetime.now(UTC)
        ahead = played - time_machine.escape_hatch.datetime.datetime.now(UTC)
        with self._engine.begin() as connection:
            connection.execute(
                text("update public.play_clock set ahead = :ahead"), {"ahead": ahead}
            )

    def stop(self) -> None:
        if self._travel is not None:
            self._travel.stop()
            self._travel = None

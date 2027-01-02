"""The days of the play: when each story begins, and what comes from outside.

The whole month is April 2027, the first month after the founding period, so all kinds of shops are
in it: whose free months are over, whose end while it runs, whose go on, and who never had any. The
week is the last one of the same month, with the same ends.

On GitHub the month is played in six pieces at the same time (D-196, D-214): much of the time goes to
the days themselves, however few orders they have, so the stories are shared out and not the days. Each
piece is a whole market for the whole month, with every shop, all goods and the same three troubles,
and a sixth of the orders; together they play each way at least six times. Orders, money, news and
everything that staff see are laid beside the book every day in each; each product of each shop on
every third day, so that two of the six do it on each day. Three of them go on for five weeks, until the bills
are paid and the next ones are made; the other three have more orders, and end with the last of them.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from random import Random

from play.clock import at, day_of
from play.stage import Stage
from play.ways import WAYS, Way

# What most orders are like: these fill the days.
ORDINARY = {
    "brought, the buyer says it is right": 6, "brought, the buyer says nothing": 6,
    "brought by a rider with the link": 3, "collected, the code at the counter": 4,
    "a guest, brought": 2, "a file, paid and opened": 1, "a licence key, paid and shown": 1,
    "brought, and paid a day and more after it was done": 2, "from two shops, both bring it": 1,
    "the shop says no": 1, "nobody in the shop answers": 1, "the buyer cancels before the answer": 1,
    "it did not work, and another rider brings it": 1, "a guest keeps it by email": 1,
    "a guest keeps it in Telegram": 1, "staff send it with a rider of theirs": 1,
}  # fmt: skip


@dataclass(frozen=True, slots=True)
class Plan:
    first_day: date
    last_day: date
    each_way: int  # how often every way is played, at the least
    a_day: int  # how many orders are begun on a day, about
    buyers: int
    products: int
    seed: int
    # On which days every single product is laid beside the book: every one, or every third, of
    # which this piece has the first, the second or the last (0, 1, 2).
    goods_on: int | None = None
    # Whether it goes on until the bills of the month are paid and those of the next one are made.
    until_the_bills: bool = True


MONTH = Plan(
    date(2027, 4, 1), date(2027, 4, 30), each_way=3, a_day=16, buyers=200, products=500, seed=170
)
PIECES = {
    f"{number}/6": replace(
        MONTH,
        each_way=1,
        a_day=3 if number % 2 else 5,
        seed=MONTH.seed + number - 1,
        goods_on=number % 3,
        until_the_bills=bool(number % 2),
    )  # fmt: skip
    for number in range(1, 7)
}
WEEK = Plan(
    date(2027, 4, 24), date(2027, 4, 30), each_way=1, a_day=14, buyers=80, products=160, seed=170
)


def _when(day: date, chance: Random) -> datetime:
    """Mostly by day; one in twelve orders comes at night, when no shop is open."""
    hour = chance.choice((22, 23, 1, 5, 7)) if chance.randrange(12) == 0 else chance.randint(8, 20)
    return at(day, "00:00") + timedelta(
        hours=hour, minutes=5 * chance.randrange(12), seconds=chance.randint(60, 230)
    )


def begin_all(stage: Stage, plan: Plan) -> int:
    """Writes every story into the calendar."""
    chance = stage.chance
    days = (plan.last_day - plan.first_day).days + 1
    begun = 0
    per_day = [0] * days

    def begin(way: Way, day: int) -> None:
        nonlocal begun
        when = _when(plan.first_day + timedelta(days=day), chance)
        # The first day begins when the last shops have opened.
        stage.begin(
            way, max(when, at(plan.first_day, "09:30") + (when - at(day_of(when), "00:00")) / 3)
        )
        per_day[day] += 1
        begun += 1

    for way in WAYS:
        # A long one begins early enough to end with the month, if it can.
        room = max(1, days - way.days)
        for _ in range(plan.each_way):
            begin(way, chance.randrange(room))
    by_name = {way.name: way for way in WAYS}
    ordinary = [by_name[name] for name, weight in ORDINARY.items() for _ in range(weight)]
    for day in range(days):
        while per_day[day] < plan.a_day:
            begin(chance.choice(ordinary), day)
    return begun

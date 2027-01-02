"""Who meets whom, and when: the stories of `ways.py` are played here, side by side, by the clock.

A story says until when it waits. Messages go out after everything that somebody does; the worker's
jobs run every ten minutes by day and every half hour at night, and with them the book does what time
does by itself.
"""

from __future__ import annotations

import heapq
import itertools
import secrets
import threading
from collections import Counter
from collections.abc import Callable, Collection, Sequence
from datetime import date, datetime, timedelta
from random import Random
from typing import Any

from play.acts import Acts, Rider
from play.book import OVER, REPORT_WITHIN, SEND_WITHIN, Book, Good, Order, Part, Shop
from play.clock import ADDIS, at
from play.market import Market
from play.people import Person, Refused
from play.towns import CAPITAL, ELSEWHERE, QUIET, Home
from play.ways import Way

BRINGS = ("seller_rider", "partner_courier", "transport")
# A new account, and one without a number that is confirmed, orders for so much at most (D-108).
AT_MOST = 5_000_000
# Once the own number is confirmed (D-215): a little less, for the delivery.
CONFIRMED = 19_000_000
NEW_FOR = timedelta(days=30)


class Stage:
    def __init__(self, market: Market, chance: Random) -> None:
        self.market, self.chance = market, chance
        self.world, self.book = market.world, market.book
        self.acts = Acts(market)
        self._waiting: list[tuple[datetime, int, str, Any]] = []
        self._count = itertools.count()
        self._last_pass = self.world.clock.now()
        self.busy: dict[str, Order] = {}
        self.taken: set[str] = set()
        # Shops with which nobody begins anything now (`hours.ComeAndGo`).
        self.resting: set[str] = set()
        self.now_playing = ""
        # What each day of the calendar brings by itself: `at_moment(when, what)`.
        self.after_pass: list[Callable[[], None]] = []
        # After the month, when few people come, the worker is looked at less often.
        self.calm = False

    # -- the clock ------------------------------------------------------------------------------

    def begin(self, way: Way, when: datetime) -> None:
        heapq.heappush(self._waiting, (when, next(self._count), way.name, way.play(self)))

    def at_moment(self, when: datetime, what: Callable[[], None]) -> None:
        heapq.heappush(self._waiting, (when, next(self._count), "", what))

    def _next_pass(self) -> datetime:
        local = self._last_pass.astimezone(ADDIS)
        by_day = 7 <= local.hour < 22
        step = 60 if self.calm else 10 if by_day else 30
        whole = local.replace(second=0, microsecond=0)
        return whole + timedelta(minutes=step - whole.minute % step)

    def run_to(self, moment: datetime) -> None:
        """The clock moves on, and the worker with it."""
        while (due := self._next_pass()) <= moment:
            self.world.clock.move_to(due)
            self._last_pass = due
            self.pass_()
        self.world.clock.move_to(moment)

    def pass_(self) -> None:
        began = self.world.work()
        if began is not None:
            self.book.time_passes(began)
        for one in self.after_pass:
            one()

    def play_to(self, end: datetime) -> None:
        while self._waiting and self._waiting[0][0] <= end:
            when, _, name, story = heapq.heappop(self._waiting)
            self.run_to(when)
            if callable(story):
                story()
                continue
            self.now_playing = name
            before = len(self.book.parts)
            try:
                until = next(story)
            except StopIteration:
                self.book.ways[name] += 1
            except Exception as trouble:
                trouble.add_note(f"in the way: {name}, at {when.astimezone(ADDIS)}")
                raise
            else:
                # Of an order from two shops the second part may have waited long enough already.
                until = max(until, self.world.clock.now() + timedelta(seconds=5))
                heapq.heappush(self._waiting, (until, next(self._count), name, story))
            self.world.deliver()
            for part in self.book.parts[before:]:
                part.way = name
                if part.order.buyer is not None:
                    self.busy[part.order.buyer.name] = part.order
                    self.taken.discard(part.order.buyer.name)
        self.run_to(end)

    @property
    def unfinished(self) -> list[str]:
        return [name for _, _, name, story in self._waiting if not callable(story)]

    # -- waiting --------------------------------------------------------------------------------

    def _off_the_marks(self, moment: datetime) -> datetime:
        """Never in the same breath as a pass of the worker."""
        local = moment.astimezone(ADDIS).replace(microsecond=0)
        local = local.replace(second=0) - timedelta(minutes=local.minute % 10)
        return local + timedelta(seconds=self.chance.randint(60, 530))

    def _awake(self, moment: datetime) -> datetime:
        """People act between eight in the morning and nine in the evening."""
        local = moment.astimezone(ADDIS)
        if local.hour < 8:
            return at(local.date(), "08:10") + timedelta(minutes=self.chance.randint(0, 100))
        if local.hour >= 21:
            return at(local.date() + timedelta(days=1), "08:10") + timedelta(
                minutes=self.chance.randint(0, 100)
            )
        return local

    def later(
        self, *, minutes: tuple[int, int] | None = None, hours: tuple[int, int] | None = None
    ) -> datetime:
        now = self.world.clock.now()
        low, high = minutes or tuple(60 * one for one in hours or (1, 2))
        moment = now + timedelta(minutes=self.chance.randint(low, high))
        if minutes is not None and high < 10:
            return moment + timedelta(seconds=7)  # at once, whatever the worker does
        return max(self._off_the_marks(self._awake(moment)), now + timedelta(seconds=5))

    def next_day(self, clock: str) -> datetime:
        tomorrow = self.world.clock.today() + timedelta(days=1)
        hour, minute = clock.split(":")
        return self._off_the_marks(
            at(tomorrow, f"{int(hour):02d}:{minute}")
            + timedelta(minutes=self.chance.randint(0, 240))
        )

    def before_the_answer_is_due(self, part: Part) -> datetime:
        now = self.world.clock.now()
        # Of an order from two shops each has a time of its own (D-171): before the first ends.
        waits = [one.answer_until for one in part.order.parts if one.status == "placed"]
        latest = min(waits, default=part.answer_until) - timedelta(minutes=2)
        moment = latest - timedelta(minutes=self.chance.randint(0, 24))
        return max(now + timedelta(seconds=30), min(moment, latest))

    def when_the_answer_was_due(self, part: Part) -> datetime:
        return part.answer_until + timedelta(minutes=self.chance.randint(16, 40))

    def after_the_window(self, part: Part) -> datetime:
        assert part.delivered_at is not None
        return self._off_the_marks(part.delivered_at + REPORT_WITHIN + timedelta(minutes=80))

    def after_fourteen_days(self, part: Part) -> datetime:
        if part.ready_by is not None:
            return at(part.ready_by + SEND_WITHIN + timedelta(days=1), "09:12")
        assert part.confirmed_at is not None
        return self._off_the_marks(
            self._awake(part.confirmed_at + SEND_WITHIN + timedelta(minutes=80))
        )

    def on_the_ready_day(self, part: Part) -> datetime:
        assert part.ready_by is not None
        return self._off_the_marks(at(part.ready_by, "09:30"))

    # -- chance ---------------------------------------------------------------------------------

    def sometimes(self, one_in: int) -> bool:
        return self.chance.randrange(one_in) == 0

    def stars(self) -> int:
        return self.chance.choice((3, 4, 4, 5, 5, 5))

    def a_method(self) -> str:
        return self.chance.choice(("cash", "cash", "telebirr", "bank_transfer", "ethqr"))

    def a_key(self) -> str:
        return secrets.token_urlsafe(18)

    def rider(self) -> Rider:
        return self.chance.choice(self.acts.riders)

    def fee_of(self, good: Good, buyer: Person, method: str) -> int:
        return self.acts.way_to(self.market.homes[buyer.name], [good], method).fee

    def the_day(self, part: Part) -> date:
        """On which goods arrive in another town, as the shop writes when it sends them."""
        assert part.hours is not None
        return self.world.clock.today() + timedelta(days=self.chance.randint(1, part.hours // 24))

    def when_it_arrives(self, part: Part) -> datetime:
        assert part.arrives is not None
        moment = at(part.arrives, "09:20") + timedelta(minutes=self.chance.randint(0, 500))
        return max(self._off_the_marks(moment), self.world.clock.now() + timedelta(minutes=9))

    def when_it_is_late(self, part: Part) -> datetime:
        """Some hours after a whole day has gone by since the one on which it should arrive."""
        assert part.arrives is not None
        assert part.sent_at is not None
        moment = at(part.arrives + timedelta(days=2), "09:20")
        moment = max(moment, part.sent_at + timedelta(hours=50))
        return self._off_the_marks(moment + timedelta(minutes=self.chance.randint(30, 400)))

    # -- who and what ---------------------------------------------------------------------------

    def is_free(self, buyer: Person) -> bool:
        last = self.busy.get(buyer.name)
        # Also somebody whose last order was handed over an hour ago: it takes no place any more, for
        # a new account and for one without a confirmed number as well (D-183).
        return last is None or not last.awaited

    def _free(self) -> list[Person]:
        return [
            one for one in self.market.buyers if self.is_free(one) and one.name not in self.taken
        ]

    def buyer(self, value: int, homes: Collection[Home], *, signed_in: bool = True) -> Person:  # fmt: skip
        """Somebody without an open order, so that none of MarkX's limits for new buyers is
        reached; those have tests of their own. `homes`: one who lives there."""
        assert value <= CONFIRMED, value
        free = [one for one in self._free() if self.market.homes[one.name] in homes]
        assert free, "nobody is free to order"
        one = self.chance.choice(free)
        self.taken.add(one.name)
        if signed_in:
            one.browser.get("/me")  # else they fill the cart first, and sign in at the checkout
        return one

    def something_of(self, shop: Shop) -> Good:
        """One thing that can be ordered from this shop; it counts its shelf when all is sold."""
        fits = [one for one in shop.goods if one.counted and one.price < 4_000_000]
        for one in fits:
            if self.book.can_be_ordered(one):
                return one
        self.book.follow_the_pieces()
        self.acts.counts(fits[0], fits[0].shelf + 5)
        return fits[0]

    def somebody_for(self, good: Good) -> tuple[Person, str]:
        """Whoever can have it, and how: brought, fetched, or sent from another town."""
        for what, far in (("brought", False), ("collected", False), ("brought", True)):
            homes = self.homes_for(good, what, far=far)
            if homes:
                one = self.buyer(good.price, homes)
                how = "shop_collection" if what == "collected" else None
                return one, self.method_of(good, self.market.homes[one.name], how)
        raise AssertionError(f"nobody can have {good.name}")

    def _goods(self, what: str, *, shop_has: str | None, pays_fee: bool, free: int | None) -> list[Good]:  # fmt: skip
        now = self.world.clock.now()
        shut = self.resting | {s.name for s in self.book.shops if not self.book.takes_orders(s)}

        def fits(good: Good) -> bool:
            shop = good.shop
            if shop.name in shut or not self.book.on_sale(good) or good.price > AT_MOST - 100_000:
                return False
            if shop_has == "telegram" and not shop.owner.telegram_works:
                return False
            if pays_fee and shop.is_free_at(now + timedelta(days=8)):
                return False
            if free is not None:
                return good.counted and good.free == free
            if what in ("file", "key", "link"):
                return good.kind == what
            if what == "digital":
                return good.digital
            if what == "made":
                return good.kind == "made"
            return good.counted and good.free > 0

        return [good for good in self.book.goods.values() if fits(good)]

    def method_of(self, good: Good, home: Home, method: str | None = None) -> str:
        if method is not None:
            return method
        ways = good.ways_to(home)
        brings = [one for one in BRINGS if one in ways]
        return brings[0] if brings else next(iter(ways))

    def _reaches(self, good: Good, home: Home, what: str, method: str | None, far: bool) -> bool:
        """Whether it can be had there: brought within the town, sent to another one, or fetched
        by somebody who lives in the shop's town."""
        if good.digital:
            return True
        ways = good.ways_to(home)
        near = good.shop.home.same_as(home)
        if what == "collected" or method == "shop_collection":
            return near and "shop_collection" in ways
        wanted = [ways[one] for one in ((method,) if method else BRINGS) if one in ways]
        return any(way.far is far for way in wanted) and near is not far

    def homes_for(self, good: Good, what: str = "brought", method: str | None = None, *, far: bool = False, people: int = 1) -> set[Home]:  # fmt: skip
        """Where somebody lives who is free now, and whom it reaches."""
        there = Counter(self.market.homes[one.name] for one in self._free())
        return {
            home
            for home, how_many in there.items()
            if how_many >= people and self._reaches(good, home, what, method, far)
        }

    def good(
        self, what: str, *, method: str | None = None, shop_has: str | None = None,
        pays_fee: bool = False, free: int | None = None, far: bool = False, people: int = 1,
        home: Home | None = None, only: Callable[[Good], bool] = lambda _: True,
    ) -> Good:  # fmt: skip
        """`far`: for another town than the shop's; `home`: for somebody who lives there; `only`:
        what else has to be so."""
        fits = self._goods(what, shop_has=shop_has, pays_fee=pays_fee, free=free)
        there = Counter(self.market.homes[one.name] for one in self._free())
        homes = [one for one, many in there.items() if many >= people] if home is None else [home]
        fits = [
            one for one in fits
            if any(self._reaches(one, to, what, method, far) for to in homes) and only(one)
        ]  # fmt: skip
        assert fits, (what, method, shop_has, pays_fee, free, far)
        # First a shop, then one of its goods: so that small shops sell too.
        shops = sorted({one.shop.name for one in fits})
        shop = self.chance.choice(shops)
        return self.chance.choice([one for one in fits if one.shop.name == shop])

    def order(
        self, what: str, *, method: str | None = None, shop_has: str | None = None,
        pays_fee: bool = False, far: bool = False,
    ) -> Order:  # fmt: skip
        """Somebody orders something of this kind; `far`: from a shop in another town."""
        kind = {"any": "brought", "made and shelf": "made", "near and far": "brought"}.get(what, what)  # fmt: skip
        if what == "collected":
            method = "shop_collection"
        second = {"two shops": False, "made and shelf": far, "near and far": True}.get(what)
        shelf = [
            one
            for one in self._goods("brought", shop_has=None, pays_fee=False, free=None)
            if one.price < AT_MOST // 3
        ]

        def beside(one: Good, home: Home) -> list[Good]:
            """What can come there with it, for an order of two things."""
            return [
                other for other in shelf
                if (other.shop is one.shop) == (what == "made and shelf")
                and self._reaches(other, home, "brought", None, second is True)
            ]  # fmt: skip

        def cheaper(one: Good, home: Home) -> list[Good]:
            """Of the same shop: two dear things are more than a new buyer may order."""
            return [
                other for other in one.shop.goods
                if other.price <= AT_MOST // 3 and other.kind == one.kind
                and self.book.can_be_ordered(other)
                and self._reaches(other, home, kind, method, far)
            ]  # fmt: skip

        def homes_of(one: Good) -> list[Home]:
            """In a small town there may be no second shop, or nothing cheaper."""
            return [
                home for home in sorted(self.homes_for(one, kind, method, far=far), key=str)
                if second is None
                or (beside(one, home) and (one.price <= AT_MOST // 3 or cheaper(one, home)))
            ]  # fmt: skip

        good = self.good(
            kind, method=method, shop_has=shop_has, pays_fee=pays_fee, far=far,
            only=lambda one: bool(homes_of(one)),
        )  # fmt: skip
        home = self.chance.choice(homes_of(good))
        wishes = [(good, self._pieces(good))]
        how = {good.shop.slug: self.method_of(good, home, method)}
        if second is not None:
            other = self.chance.choice(beside(good, home))
            wishes.append((other, 1))
            how.setdefault(other.shop.slug, self.method_of(other, home))
            if good.price > AT_MOST // 3:
                wishes[0] = (self.chance.choice(cheaper(good, home)), 1)
        elif self.sometimes(4) and good.counted:
            # Two different things from one shop.
            more = [
                one for one in good.shop.goods
                if one is not good and one.counted and one.free > 0 and self.book.on_sale(one)
                and how[good.shop.slug] in one.ways_to(home)
                and one.price * 1 + good.price * wishes[0][1] < AT_MOST - 100_000
            ]  # fmt: skip
            if more:
                wishes.append((self.chance.choice(more), 1))
        value = sum(one.price * pieces for one, pieces in wishes)
        buyer = self.buyer(value, [home], signed_in=self.sometimes(2))
        return self.acts.order(buyer, wishes, how, pays=self.a_method())

    def _pieces(self, good: Good) -> int:
        if not good.counted:
            return 1
        # Some buy six chairs, twelve glasses or forty kilos at once (D-215).
        plenty = min(good.free, 40, CONFIRMED // good.price)
        if plenty >= 6 and not self.world.telegram.away and self.sometimes(3):
            return self.chance.randint(6, plenty)
        most = min(good.free, 3, max(1, (AT_MOST - 100_000) // good.price))
        return self.chance.randint(1, max(1, most))

    def guest_order(self, *, far: bool = False, collected: bool = False) -> Order:
        guest = self.acts.guest()
        home = self.market.homes[guest.name]
        if far and home.town == CAPITAL:
            home = self.market.homes[guest.name] = self.chance.choice(ELSEWHERE)
        elif not far and (collected or not self._somebody_brings_to(home)):
            # Whoever picks it up lives in any town in which a shop has something to fetch (D-182).
            towns = (
                [one for one in (*ELSEWHERE, QUIET) if self._can_fetch(one)] if collected else []
            )
            home = self.chance.choice(towns) if towns else Home(CAPITAL)
            self.market.homes[guest.name] = home
        if collected:
            good = self.good("collected", home=home)
            pieces = [(good, self._pieces(good))]
            return self.acts.guest_orders(guest, pieces, "shop_collection")
        good = self.good("brought", far=far, home=home)
        how = self.method_of(good, home)
        return self.acts.guest_orders(guest, [(good, self._pieces(good))], how)

    def _can_fetch(self, home: Home) -> bool:
        goods = self._goods("collected", shop_has=None, pays_fee=False, free=None)
        return any(self._reaches(good, home, "collected", None, False) for good in goods)

    def _somebody_brings_to(self, home: Home) -> bool:
        """In some towns no shop of the play stands, or none that has something now."""
        goods = self._goods("brought", shop_has=None, pays_fee=False, free=None)
        return any(self._reaches(one, home, "brought", None, False) for one in goods)

    def at_once(self, *acts: Callable[[], Any]) -> list[Any]:
        """At the same moment, each from a phone of its own. A refusal is an answer too."""
        ready = threading.Barrier(len(acts))
        out: list[Any] = [None] * len(acts)

        def go(number: int, act: Callable[[], Any]) -> None:
            ready.wait()
            try:
                out[number] = act()
            except Refused as no:
                out[number] = no
            except BaseException as trouble:
                out[number] = trouble

        threads = [
            threading.Thread(target=go, args=(number, act)) for number, act in enumerate(acts)
        ]
        for one in threads:
            one.start()
        for one in threads:
            one.join()
        for one in out:
            if isinstance(one, BaseException) and not isinstance(one, Refused):
                raise one
        return out


def open_parts(book: Book, shop: Shop | None = None) -> Sequence[Part]:
    return [
        one for one in book.parts if one.status not in OVER and (shop is None or one.shop is shop)
    ]

"""The play's own book. It never asks MarkX for a sum, and never uses one of MarkX's.

What is written here comes from what people did: who ordered what at which price, who said yes, who
handed over what. The rules are written down again in their simplest form: the 3%, at most 1,500
birr for a shop's part of an order, nothing in a shop's free months, and what is held, sold and back
on the shelf.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any

from play import towns
from play.clock import ADDIS, at, day_of
from play.towns import Home, Sends, Way

if TYPE_CHECKING:
    from play.bills import Bill
    from play.people import Person

# The founder's rules, once more in words of the play's own.
FEE_PER_CENT = 3
FEE_AT_MOST = 150_000  # 1,500 birr in cents
ANSWER_WITHIN = timedelta(minutes=30)
# For an order that comes while the shop is closed, or so late that it closes before that (D-184).
AFTER_OPENING = timedelta(hours=2)
REMIND_BEFORE = timedelta(minutes=10)
OPENS, CLOSES = 8, 20
NOT_YET = datetime(2000, 1, 1, tzinfo=ADDIS)
REPORT_WITHIN = timedelta(hours=72)
SEND_WITHIN = timedelta(days=14)
STALE_AFTER = timedelta(days=14)

OVER = {
    "declined", "expired", "cancelled", "returned", "completed", "refunded",
}  # fmt: skip


# No order waits longer for a shop to open (D-171); so many in a row without an answer, and MarkX
# has the shop as away.
LONGEST_WAIT = timedelta(days=3)
TOO_MANY_UNANSWERED = 3
MINUTE, A_DAY = timedelta(minutes=1), timedelta(days=1)
# When a shop is open on a day: from which minute of the day to which, one after the other.
DayHours = tuple[tuple[int, int], ...]
AS_BEFORE: tuple[DayHours, ...] = (((OPENS * 60, CLOSES * 60),),) * 7
BEGINS_WITH: tuple[DayHours, ...] = (*AS_BEFORE[:6], ())


def three_per_cent(cents: int) -> int:
    """Of one line, to the nearest cent; half a cent goes up."""
    whole, rest = divmod(cents * FEE_PER_CENT, 100)
    return whole + (1 if rest >= 50 else 0)


@dataclass
class Good:
    """One product as one shop sells it."""

    offer_id: str
    product_id: str
    variant_id: str
    slug: str
    name: str
    shop: Shop
    price: int
    on_hand: int
    kind: str = "stock"  # or "made", "file", "key", "link"
    held: int = 0
    # What lies in the shop, piece by piece (D-185): the book follows each on its way, and never works
    # it out from the two numbers above.
    shelf: int = 0
    active: bool = True

    def __post_init__(self) -> None:
        self.shelf = self.on_hand

    confirmed_at: datetime | None = None
    methods: tuple[str, ...] = ()
    days: int = 0  # made to order: how many the shop needs
    stays: bool = False  # only in the shop's own town (D-180)
    size: str = ""  # one of several sizes of the product (D-209), each with its own pieces
    own_price: bool = False  # it keeps its price when the price of all changes
    unit: str = "piece"  # what one of it is (D-215)

    @property
    def line(self) -> str:
        """What the shop's lists, the price list and the first goal count as one."""
        return self.product_id if self.size else self.offer_id

    def ways_to(self, home: Home) -> dict[str, Way]:
        """How it reaches a buyer who lives there, for how much and in how many hours."""
        if self.digital:
            return {"digital": Way(0, None, False)}
        return towns.ways(
            self.shop.sends, self.shop.home, home,
            by_rider="seller_rider" in self.methods, by_courier="partner_courier" in self.methods,
            counter="shop_collection" in self.methods, stays=self.stays,
        )  # fmt: skip

    @property
    def free(self) -> int:
        return self.on_hand - self.held

    @property
    def counted(self) -> bool:
        return self.kind == "stock"

    @property
    def digital(self) -> bool:
        return self.kind in ("file", "key", "link")


@dataclass
class Shop:
    name: str
    slug: str
    id: str
    owner: Person
    people: list[Person]  # who hears of its orders
    approved_at: datetime
    free_until: datetime | None
    legal_name: str
    tin: str
    phone: str
    kind: str = ""
    goods: list[Good] = field(default_factory=list)
    paused: bool = False
    # Its owner has closed it for good, with a bill that is still to be paid (D-189).
    closed_on: date | None = None
    # Its hours, Monday first; `says_hours`: buyers read them (not of a shop from before D-171).
    week: tuple[DayHours, ...] = BEGINS_WITH
    says_hours: bool = True
    # The days of rest on which it is open all the same.
    works_on: set[date] = field(default_factory=set)
    away_since: datetime | None = None
    back_on: date | None = None  # None while MarkX has it as away
    returned_at: datetime | None = None
    forgets_prices: bool = False
    home: Home = field(default_factory=lambda: Home(towns.CAPITAL))
    sends: Sends = field(default_factory=Sends)

    @property
    def closed(self) -> bool:
        return self.closed_on is not None

    def is_free_at(self, moment: datetime) -> bool:
        return self.free_until is not None and moment < self.free_until


@dataclass
class Line:
    good: Good
    pieces: int
    price: int
    note: str | None = None
    item_id: str = ""

    @property
    def total(self) -> int:
        return self.price * self.pieces


# D-184: a shop hears of a day of rest a week before; goods that wait at the shop are spoken of two days
# after they were packed and two days before their end; after three days they need somebody.
REST_IS_TOLD, PICK_UP_WAITS, PICK_UP_ENDS = 7 * A_DAY, 2 * A_DAY, 2 * A_DAY
NEEDS_SOMEBODY_AT_THE_SHOP = 3 * A_DAY
# The shares of a day (`email.daily_order_news`, and what of it is left for new orders alone).
ORDER_EMAILS, OTHER_ORDER_EMAILS, WEEK_EMAILS = 120, 72, 24
# What of the emails counts as news of an order.
NEWS_BY_EMAIL = (
    "order.", "dispute.", "kept.", "bill.", "seller.away", "seller.back", "question.",
    "seller.weekly", "seller.orders_", "seller.rest_day",
    "seller.application_", "seller.documents_requested",  # D-207
)  # fmt: skip

# How long somebody has while a problem is settled (D-176).
SHOP_ANSWERS_WITHIN, SHOP_IS_REMINDED = timedelta(hours=48), timedelta(hours=24)
SHOP_DOES_WITHIN = timedelta(days=5)
BUYER_IS_ASKED_AGAIN, BUYER_IS_SILENT = timedelta(days=2), timedelta(days=3)
# What is counted from one pass of the worker to another is over in the pass that comes exactly so long
# after it. MarkX and this book each read the clock for themselves in both passes, some thousandths of a
# second apart; without this the book said "not yet" in the breath in which MarkX was right to say yes.
ONE_BREATH = timedelta(seconds=30)


@dataclass
class Problem:
    """What a buyer reported, and how it is settled (D-176)."""

    stage: str  # "shop", "buyer", "doing", "check", "staff" or "done"
    since: datetime
    # Which goods are wrong, and how many of each.
    wrong: dict[str, int]
    way: str | None = None
    amount: int = 0
    goods_back: bool = False
    number: int = 0
    settled_by: str | None = None
    asked_again: datetime | None = None
    reminded: bool = False
    why: str = ""
    # Goods that came back and that the shop has yet to look at.
    to_look_at: bool = False
    # Another size in the place of a line (D-209).
    instead: dict[str, Good] = field(default_factory=dict)

    def other(self, line: Line) -> Good:
        """What the other piece is taken from."""
        return self.instead.get(line.item_id, line.good)

    @property
    def other_is_sent(self) -> bool:
        """Another piece has left the shop (D-185): it said so, and nobody has said since that it has
        to send one."""
        return self.stage in ("check", "done") or (
            self.stage == "staff" and self.why == "buyer_says_not"
        )


@dataclass
class Part:
    """What one shop has of an order."""

    id: str
    order: Order
    shop: Shop
    lines: list[Line]
    method: str
    delivery: int
    status: str = "placed"
    placed_at: datetime = NOT_YET
    confirmed_at: datetime | None = None
    ready_by: date | None = None
    ready_at: datetime | None = None
    sent_at: datetime | None = None
    delivered_at: datetime | None = None
    completed_at: datetime | None = None
    ended_by: str = ""
    paid_at: datetime | None = None
    paid_method: str | None = None
    fee: int | None = None
    fee_at: datetime | None = None
    fee_free: bool = False
    fee_back_at: datetime | None = None
    history: list[tuple[datetime, str, str]] = field(default_factory=list)
    # "Did you get it?": what the buyer said, and what staff decided.
    asked: str | None = None
    asked_at: datetime | None = None
    says: str | None = None
    decided: str | None = None
    problem: Problem | None = None
    # What the shop gave back when a problem ended.
    back: int = 0
    reminded: bool = False
    # Whether its goods have left the shop, and another piece in place of a wrong one (D-185).
    left: bool = False
    other_left: dict[str, int] = field(default_factory=dict)
    # What was said of its last days, once each (D-184).
    said: set[str] = field(default_factory=set)
    # What its buyer was told, or longer after a day of rest was entered.
    answer_until: datetime = NOT_YET
    # How long the shop was open between the order and its yes, in whole minutes.
    answered_in: int | None = None
    # "I have paid" for something digital that the shop has not written down yet.
    says_paid: bool = False
    report_waits: bool = False
    way: str = ""
    # The story of this part does with it what the jobs would do; the book leaves it alone.
    failed_reason: str | None = None
    # In how many hours it was promised, whether it goes to another town, with whom it went and
    # on which day it should arrive there (D-180).
    hours: int | None = None
    far: bool = False
    carrier: tuple[str, str] | None = None
    arrives: date | None = None

    @property
    def travels(self) -> timedelta:
        """How long goods are on their way between the two towns."""
        return timedelta(hours=self.hours or 0) if self.far else timedelta(0)

    @property
    def says_the_day(self) -> bool:
        """To another town, or by bus, the shop writes with whom it goes and when it arrives."""
        return self.far or self.method == "transport"

    @property
    def code(self) -> str:
        return self.order.code

    @property
    def items(self) -> int:
        return sum(line.total for line in self.lines)

    @property
    def total(self) -> int:
        return self.items + self.delivery

    @property
    def digital(self) -> bool:
        return self.method == "digital"

    @property
    def buyer(self) -> Person | None:
        return self.order.buyer

    def since(self) -> datetime:
        return self.history[-1][0]

    def times(self, status: str) -> int:
        return sum(1 for _, one, _ in self.history if one == status)


@dataclass
class Order:
    id: str
    code: str
    buyer: Person | None
    placed_at: datetime
    parts: list[Part] = field(default_factory=list)
    guest: Person | None = None
    track: str = ""
    # Where a guest keeps the order: "telegram" or "email", and since when.
    kept: dict[str, datetime] = field(default_factory=dict)
    # Whose mailbox the guest typed by mistake, and whether the news go there now (D-174).
    stranger: Person | None = None
    astray: bool = False

    @property
    def total(self) -> int:
        return sum(part.total for part in self.parts)

    @property
    def open(self) -> bool:
        return any(part.status not in OVER for part in self.parts)

    @property
    def awaited(self) -> bool:
        """Its buyer still waits for something of it: so long it takes one of their places (D-183)."""
        there = ("delivered", "disputed", *OVER)
        return any(part.status not in there for part in self.parts)


@dataclass
class News:
    """One thing that one person is to be told, once."""

    to: Person
    kind: str
    code: str
    at: datetime
    part: Part | None
    # Of use only while the part stands like this; empty: it stays true.
    only_while: frozenset[str] = frozenset()
    until: datetime | None = None
    # Of use while one of these orders still waits for an answer (D-184).
    waiting: tuple[Part, ...] = ()
    got: list[str] = field(default_factory=list)

    def was_true_until(self) -> datetime | None:
        """When it stopped being true, if it did."""
        ends = [self.until] if self.until is not None else []
        if self.only_while and self.part is not None:
            standing = self.part.history[0][1]
            for when, status, _ in self.part.history:
                if when > self.at and standing in self.only_while and status not in self.only_while:
                    ends.append(when)
                    break
                standing = status
        if self.waiting:
            answered = [
                next((when for when, status, _ in part.history if status != "placed"), None)
                for part in self.waiting
            ]
            if None not in answered:
                ends.append(max(when for when in answered if when is not None))
        return min(ends) if ends else None


class Book:
    def __init__(self, now: Callable[[], datetime]) -> None:
        self._now = now
        # While the book does what the worker did: when that pass began.
        self._then: datetime | None = None
        self.shops: list[Shop] = []
        self.goods: dict[str, Good] = {}
        self.orders: list[Order] = []
        self.parts: list[Part] = []
        self.news: list[News] = []
        self.reviews: list[dict[str, Any]] = []
        self.ways: Counter[str] = Counter()
        self.bills: list[Bill] = []
        # Whoever is told of an order: the story waits for it.
        self.goal_told: list[tuple[datetime, str, str]] = []
        # Days of rest for everybody, with their two names.
        self.rest: dict[date, tuple[str, str]] = {}
        self.told_of_rest: set[tuple[str, date]] = set()

    def now(self) -> datetime:
        return self._then or self._now()

    # -- when a shop is open (D-171) --------------------------------------------------------------

    @property
    def open_shops(self) -> list[Shop]:
        return [shop for shop in self.shops if not shop.closed]

    def hours_on(self, shop: Shop, day: date) -> DayHours:
        """What its week says of a day, without looking whether it is away."""
        return () if day in self.rest and day not in shop.works_on else shop.week[day.weekday()]

    def is_away(self, shop: Shop, moment: datetime) -> bool:
        if shop.away_since is None or moment < shop.away_since:
            return False
        return shop.back_on is None or moment.astimezone(ADDIS).date() < shop.back_on

    def is_open(self, shop: Shop, moment: datetime) -> bool:
        here = moment.astimezone(ADDIS)
        minute = here.hour * 60 + here.minute
        return not self.is_away(shop, moment) and any(
            begins <= minute < ends for begins, ends in self.hours_on(shop, here.date())
        )

    def opens(self, shop: Shop, moment: datetime) -> datetime | None:
        """The first minute from now on in which it is open; None when nobody knows."""
        if self.is_open(shop, moment):
            return moment
        if self.is_away(shop, moment) and shop.back_on is None:
            return None
        minute = moment.astimezone(ADDIS).replace(second=0, microsecond=0) + MINUTE
        while not self.is_open(shop, minute):
            minute += MINUTE
        return minute

    def takes_orders(self, shop: Shop, moment: datetime | None = None) -> bool:
        moment = moment or self.now()
        if shop.closed or self.is_away(shop, moment):
            return False
        # No order waits longer than three days for its shop to open, also not between two of the
        # minutes in which it can be answered.
        left = ANSWER_WITHIN
        while left > timedelta(0):
            opens = self.opens(shop, moment)
            if opens is None or opens - moment > LONGEST_WAIT:
                return False
            left -= MINUTE
            moment = opens + MINUTE
        return True

    def answer_by(self, shop: Shop, placed: datetime) -> datetime:
        """Thirty minutes when the shop is open in each of them; else two hours of its own hours
        from the moment on when it opens next, and no longer than until it closes for more than
        three days. Counted one by one."""
        stays, moment = True, placed
        while stays and moment < placed + ANSWER_WITHIN:
            stays = self.is_open(shop, moment)
            moment = moment.replace(second=0, microsecond=0) + MINUTE
        if stays:
            return placed + ANSWER_WITHIN
        moment, left = placed, AFTER_OPENING
        while self.is_open(shop, moment):
            moment = moment.replace(second=0, microsecond=0) + MINUTE
        first = True
        while left > timedelta(0):
            opened = self.opens(shop, moment)
            assert opened is not None
            if not first and opened - moment > LONGEST_WAIT:
                return moment
            first = False
            # To the end of this minute, or of the time that is left.
            whole = opened.replace(second=0, microsecond=0) + MINUTE
            step = min(whole - opened, left)
            moment, left = opened + step, left - step
        return moment

    def was_open_for(self, shop: Shop, start: datetime, end: datetime) -> float:
        """Minutes, counted one by one."""
        total, moment = timedelta(0), start
        while moment < end:
            whole = min(moment.replace(second=0, microsecond=0) + MINUTE, end)
            total += whole - moment if self.is_open(shop, moment) else timedelta(0)
            moment = whole
        return total.total_seconds() / 60

    def waited(self, shop: Shop, start: datetime, end: datetime) -> timedelta:
        """By the clock, without the days on which the shop was closed all day."""
        total, day = end - start, start.astimezone(ADDIS).date()
        while day <= end.astimezone(ADDIS).date():
            if not self.hours_on(shop, day):
                begins = datetime.combine(day, time(0), ADDIS)
                total -= max(min(end, begins + A_DAY) - max(start, begins), timedelta(0))
            day += A_DAY
        return total

    def rests(self, day: date, names: tuple[str, str]) -> None:
        """A day of rest is entered: whoever waits over it has longer."""
        self.rest[day] = names
        for part in self.parts:
            if part.status == "placed":
                part.answer_until = max(
                    part.answer_until, self.answer_by(part.shop, part.placed_at)
                )

    def goes_away(self, shop: Shop, back_on: date | None) -> None:
        shop.away_since, shop.back_on = self.now(), back_on

    def comes_back(self, shop: Shop) -> None:
        shop.away_since = shop.back_on = None
        shop.returned_at = self.now()

    def _too_many_unanswered(self, shop: Shop) -> bool:
        ended = [
            part
            for part in self.parts
            if part.shop is shop
            and (part.confirmed_at is not None or part.status in ("declined", "expired"))
            and (shop.returned_at is None or part.placed_at > shop.returned_at)
        ]
        missed: list[Part] = []
        for part in sorted(ended, key=lambda part: (part.placed_at, part.id), reverse=True):
            if part.status != "expired":
                break
            missed.append(part)
        # One day is not enough (D-184).
        return (
            len(missed) >= TOO_MANY_UNANSWERED
            and len({day_of(one.answer_until) for one in missed}) > 1
        )

    def _opened(self, shop: Shop, now: datetime) -> datetime:
        """When it opened, if it is open now: minute by minute back."""
        moment = now.replace(second=0, microsecond=0)
        while self.is_open(shop, moment - MINUTE) and moment > now - 8 * A_DAY:
            moment -= MINUTE
        return moment

    def _what_waited(self, now: datetime) -> None:
        """A shop is open, and orders wait that came before it opened: one message for all."""
        for shop in self.shops:
            new = [
                part for part in self.parts
                if part.shop is shop and part.status == "placed" and part.answer_until > now
                and "opened" not in part.said
            ]  # fmt: skip
            if not new or not self.is_open(shop, now):
                continue
            since = self._opened(shop, now)
            new = [part for part in new if part.placed_at < since]
            if not new:
                continue
            for part in new:
                part.said.add("opened")
            self.tell(
                shop.people, "seller.orders_waited", None, code=str(day_of(now)),
                until=min(part.answer_until for part in new), waiting=tuple(new),
            )  # fmt: skip

    def _rest_is_told(self, now: datetime) -> None:
        today = day_of(now)
        for day in self.rest:
            if not today <= day <= today + REST_IS_TOLD:
                continue
            for shop in self.open_shops:
                if (shop.id, day) in self.told_of_rest or day in shop.works_on:
                    continue
                noon = datetime.combine(day, time(12), ADDIS)
                if not shop.week[day.weekday()] or self.is_away(shop, noon):
                    continue  # nothing changes for it
                self.told_of_rest.add((shop.id, day))
                self.tell(shop.people, "seller.rest_day", None, code=str(day_of(now)))

    def last_day(self, part: Part) -> date:
        """The last whole day on which an accepted order is kept."""
        assert part.confirmed_at is not None
        if part.ready_by is not None:
            return part.ready_by + SEND_WITHIN
        return day_of(part.confirmed_at + SEND_WITHIN) - A_DAY

    def is_late(self, part: Part, now: datetime) -> bool:
        """Accepted, not sent, and the time that was promised is over."""
        if part.status not in ("confirmed", "ready") or part.method == "shop_collection":
            return False
        if part.digital or part.confirmed_at is None or not part.hours:
            return False
        if part.ready_by is not None:
            its_day_ends = at(part.ready_by + A_DAY, "00:00")
            if part.status == "confirmed":
                return now >= its_day_ends
            return now > its_day_ends and self.waited(part.shop, its_day_ends, now) >= timedelta(
                hours=part.hours
            )
        return self.waited(part.shop, part.confirmed_at, now) >= timedelta(hours=part.hours)

    def _last_days(self, part: Part, now: datetime) -> None:
        if part.paid_at is not None or part.says_paid:
            return
        if self.is_late(part, now) and "late" not in part.said:
            part.said.add("late")
            self.tell_buyer(part, "order.not_sent_in_time", "confirmed", "ready")
            self.tell_shop(part, "order.not_sent_in_time_for_seller", "confirmed", "ready")
        if part.status != "ready" or part.method != "shop_collection":
            return
        assert part.ready_at is not None
        if day_of(now) >= self.last_day(part) - PICK_UP_ENDS:
            if "ends" not in part.said:
                part.said |= {"ends", "waits"}
                self.tell_buyer(part, "order.pick_up_last_days", "ready")
                self.tell_shop(part, "order.pick_up_last_days_for_seller", "ready")
        elif part.ready_at + PICK_UP_WAITS <= now and "waits" not in part.said:
            part.said.add("waits")
            self.tell_buyer(part, "order.pick_up_waits", "ready")

    def _shops_come_and_go(self, now: datetime) -> None:
        """What the worker does of it: away after too many orders without an answer, and the
        welcome on the day of coming back, from eight in the morning on."""
        for shop in self.open_shops:
            if shop.away_since is None and self._too_many_unanswered(shop):
                self.goes_away(shop, None)
                self.tell(shop.people, "seller.away_unanswered", None, code=str(day_of(now)))
            here = now.astimezone(ADDIS)
            if shop.back_on is not None and shop.back_on <= here.date() and here.hour >= OPENS:
                self.comes_back(shop)
                self.tell(shop.people, "seller.back_open", None, code=str(day_of(now)))

    # -- telling --------------------------------------------------------------------------------

    def tell(
        self, people: Iterable[Person], kind: str, part: Part | None, *, code: str = "",
        only_while: Iterable[str] = (), until: datetime | None = None,
        waiting: tuple[Part, ...] = (),
    ) -> None:  # fmt: skip
        for one in people:
            self.news.append(
                News(
                    one, kind, code or (part.code if part else ""), self.now(), part,
                    frozenset(only_while), until, waiting,
                )
            )  # fmt: skip

    def over(self, part: Part, *kinds: str) -> None:
        """Somebody did what this news asked for: whoever has not heard it needs it no more."""
        for one in self.news:
            if one.part is part and one.kind in kinds and one.until is None:
                one.until = self.now()

    def tell_buyer(self, part: Part, kind: str, *only_while: str) -> None:
        if part.order.buyer is not None:
            self.tell([part.order.buyer], kind, part, only_while=only_while)
        elif part.order.kept and part.order.guest is not None and kind in GUESTS_HEAR:
            hears = part.order.stranger if part.order.astray else part.order.guest
            assert hears is not None
            self.tell([hears], kind, part, only_while=only_while)

    def address_was_wrong(self, order: Order) -> None:
        """What still waits for the wrong address does not go there any more."""
        order.astray = False
        order.kept.pop("email", None)
        for one in self.news:
            if one.to is order.stranger and not one.got and one.until is None:
                one.until = self.now()

    def tell_shop(self, part: Part, kind: str, *only_while: str, until: datetime | None = None) -> None:  # fmt: skip
        self.tell(part.shop.people, kind, part, only_while=only_while, until=until)

    # -- orders ---------------------------------------------------------------------------------

    def placed(self, order: Order) -> None:
        self.orders.append(order)
        for part in order.parts:
            part.placed_at = order.placed_at
            part.answer_until = self.answer_by(part.shop, order.placed_at)
            part.history.append((order.placed_at, "placed", "buyer"))
            self.parts.append(part)
            for line in part.lines:
                if line.good.counted:
                    line.good.held += line.pieces
                    assert line.good.held <= line.good.on_hand, line.good.name
            self.tell_shop(part, "order.placed_for_seller", "placed", until=part.answer_until)
        if order.buyer is not None:
            # Of use while at least one shop has not answered; with one shop that is its part.
            self.tell([order.buyer], "order.placed", order.parts[0], only_while=["placed"])

    # -- what lies in the shop (D-185) ----------------------------------------------------------------

    def follow_the_pieces(self) -> None:
        """Every parcel that left since the last look, and every one that came back."""
        away = (
            "out_for_delivery",
            "delivery_failed",
            "delivered",
            "disputed",
            "completed",
            "refunded",
        )
        for part in self.parts:
            gone = part.status in away
            if gone != part.left:
                part.left = gone
                for line in part.lines:
                    if line.good.counted:
                        line.good.shelf += line.pieces * (-1 if gone else 1)
            problem = part.problem
            if problem is None:
                continue
            sent = problem.way == "another_piece" and problem.other_is_sent
            now = dict(problem.wrong) if sent else {}
            for line in part.lines:
                if line.good.counted:
                    change = now.get(line.item_id, 0) - part.other_left.get(line.item_id, 0)
                    problem.other(line).shelf -= change
            part.other_left = now

    def kept_in_the_shop(self, good: Good) -> dict[str, int]:
        """The code of each order for which pieces lie there, and how many."""
        kept: dict[str, int] = {}
        for part in self.parts:
            for line in part.lines:
                waits = line.good is good and part.status in ("placed", "confirmed", "ready")
                pieces = line.pieces if waits else 0
                problem = part.problem
                if problem and problem.way == "another_piece" and not problem.other_is_sent:
                    pieces += problem.wrong.get(line.item_id, 0) * (problem.other(line) is good)
                if pieces:
                    kept[part.code] = kept.get(part.code, 0) + pieces
        return kept

    def on_the_way(self, good: Good) -> int:
        return sum(
            line.pieces for part in self.parts for line in part.lines
            if line.good is good and part.status in ("out_for_delivery", "delivery_failed")
        )  # fmt: skip

    def _back_on_the_shelf(self, part: Part) -> None:
        for line in part.lines:
            if line.good.counted:
                line.good.held -= line.pieces

    def _gone(self, part: Part) -> None:
        for line in part.lines:
            if line.good.counted:
                line.good.held -= line.pieces
                line.good.on_hand -= line.pieces

    def moved(self, part: Part, status: str, by: str) -> None:
        now = self.now()
        part.status = status
        part.history.append((now, status, by))
        if status == "confirmed":
            part.confirmed_at = now
            took = (
                self.was_open_for(part.shop, part.placed_at, now)
                if part.shop.says_hours
                else self.waited(part.shop, part.placed_at, now).total_seconds() / 60
            )
            part.answered_in = max(round(took), 0)
        elif status == "ready":
            part.ready_at = now
        elif status == "out_for_delivery":
            part.sent_at = now
        elif status == "delivered":
            part.delivered_at = now
        elif status == "completed":
            part.completed_at = now
            if part.problem is not None and part.problem.way == "part_back":
                part.back = part.problem.amount
            self._gone(part)
            self._charge(part, now)
        elif status in OVER:
            part.ended_by = by
            if status == "refunded":
                # The goods are not the shop's any more; that they are good again it says itself.
                part.back = part.total
                self._gone(part)
            else:
                self._back_on_the_shelf(part)

    def _charge(self, part: Part, now: datetime) -> None:
        part.fee_free = part.shop.is_free_at(now)
        together = sum(three_per_cent(kept) for kept in self._kept(part))
        part.fee = 0 if part.fee_free else min(together, FEE_AT_MOST)
        part.fee_at = now

    @staticmethod
    def _kept(part: Part) -> list[int]:
        """What the shop keeps of each line: what it gave back comes off what was wrong first."""
        left = part.back
        wrong = part.problem.wrong if part.problem is not None else {}
        kept = []
        for line in sorted(part.lines, key=lambda one: (one.item_id not in wrong, one.item_id)):
            off = min(left, line.total)
            left -= off
            kept.append(line.total - off)
        assert left == 0 or part.status == "refunded"
        return kept

    # -- a problem with goods that came (D-176) --------------------------------------------------

    def reported(self, part: Part, wrong: dict[str, int], *, staff_decide: bool) -> None:
        self.moved(part, "disputed", "buyer")
        part.problem = Problem("staff" if staff_decide else "shop", self.now(), wrong)
        self.tell_buyer(part, "order.problem_reported", "disputed")
        self.tell_shop(part, "order.problem_reported_for_seller", "disputed")

    def _step(self, part: Part, stage: str) -> Problem:
        """It stands elsewhere now: what was told of the step before is of no use any more."""
        assert part.problem is not None
        self.over(part, *STEPS)
        part.problem.stage, part.problem.since = stage, self.now()
        part.problem.asked_again = None
        return part.problem

    def _hold(self, part: Part, way: str | None, instead: dict[str, Good] | None = None) -> None:
        """Another piece is held from the offer on, or the other size in its place (D-209), and free
        again with any other end."""
        problem = part.problem
        assert problem is not None

        def held(by: int) -> None:
            assert problem is not None
            for line in part.lines:
                if line.good.counted and line.item_id in problem.wrong:
                    problem.other(line).held += by * problem.wrong[line.item_id]

        held(-(problem.way == "another_piece"))
        if instead is not None:
            problem.instead = instead
        held(way == "another_piece")
        problem.way = way

    def offered(
        self, part: Part, way: str, amount: int, goods_back: bool,
        instead: dict[str, Good] | None = None,
    ) -> None:  # fmt: skip
        self._hold(part, way, instead)
        problem = self._step(part, "buyer" if way != "none" else "staff")
        problem.amount, problem.goods_back = amount, goods_back
        problem.number += 1
        if way == "none":
            problem.why = "disagrees"
        self.tell_buyer(
            part, "order.problem_not_agreed" if way == "none" else "order.problem_offer"
        )

    def says_yes(self, part: Part) -> None:
        self._step(part, "doing").settled_by = "both"
        self.tell_shop(part, "order.problem_agreed_for_seller")

    def says_no(self, part: Part) -> None:
        self._step(part, "staff").why = "buyer_no"
        self.tell_shop(part, "order.problem_with_staff_for_seller")

    def says_done(self, part: Part) -> None:
        self._step(part, "check")
        self.tell_buyer(part, "order.problem_is_it_there")

    def not_there(self, part: Part) -> None:
        self._step(part, "staff").why = "buyer_says_not"
        self.tell_shop(part, "order.problem_not_there_for_seller")

    def staff_decided(self, part: Part, way: str, amount: int, goods_back: bool) -> None:
        """The shop has to do it now."""
        self._hold(part, way)
        problem = self._step(part, "doing")
        problem.amount, problem.goods_back, problem.settled_by = amount, goods_back, "staff"
        self.tell_buyer(part, "order.problem_decided")
        self.tell_shop(part, "order.problem_decided_for_seller")

    def problem_ends(self, part: Part, by: str, *, news: bool = True) -> None:
        problem = self._step(part, "done")
        if problem.way == "another_piece":
            for line in part.lines:
                if line.good.counted and line.item_id in problem.wrong:
                    problem.other(line).held -= problem.wrong[line.item_id]
                    problem.other(line).on_hand -= problem.wrong[line.item_id]
        counted = any(line.good.counted for line in part.lines if line.item_id in problem.wrong)
        problem.to_look_at = problem.goods_back or (problem.way == "another_piece" and counted)
        self.moved(part, "refunded" if problem.way == "all_back" else "completed", by)
        if news:
            self.tell_buyer(part, "order.problem_settled")
            self.tell_shop(part, "order.problem_settled_for_seller")

    def _problem_goes_on(self, part: Part, now: datetime) -> None:
        problem = part.problem
        assert problem is not None
        waited = now - problem.since
        if problem.stage == "shop":
            if waited >= SHOP_ANSWERS_WITHIN:
                self._with_staff(part, "no_answer")
            elif waited >= SHOP_IS_REMINDED and not problem.reminded:
                problem.reminded = True
                self.tell_shop(part, "order.problem_reminder_for_seller")
        elif problem.stage == "doing" and waited >= SHOP_DOES_WITHIN + part.travels:
            self._with_staff(part, "not_done")
        elif problem.stage in ("buyer", "check"):
            if problem.asked_again is None:
                # The other piece is on its way for as long as the first was.
                comes = problem.stage == "check" and problem.way == "another_piece"
                if waited >= BUYER_IS_ASKED_AGAIN + (part.travels if comes else timedelta(0)):
                    problem.asked_again = now
                    which = "offer" if problem.stage == "buyer" else "is_it_there"
                    self.tell_buyer(part, f"order.problem_{which}_again")
            elif now - problem.asked_again >= BUYER_IS_SILENT - BUYER_IS_ASKED_AGAIN - ONE_BREATH:
                if problem.stage == "buyer":
                    self._with_staff(part, "buyer_silent")
                else:
                    self.problem_ends(part, "system")

    def _with_staff(self, part: Part, why: str) -> None:
        self._step(part, "staff").why = why
        self.tell_buyer(part, "order.problem_with_staff")
        self.tell_shop(part, "order.problem_with_staff_for_seller")

    def goods_are_good(self, part: Part) -> None:
        assert part.problem is not None
        part.problem.to_look_at = False
        # Of another piece only what was wrong comes back (D-185).
        other = part.problem.way == "another_piece"
        self.follow_the_pieces()
        for line in part.lines:
            if line.good.counted:
                back = part.problem.wrong.get(line.item_id, 0) if other else line.pieces
                line.good.on_hand += back
                line.good.shelf += back

    # What people and time did, each with who is told of it.

    def confirmed(self, part: Part, *, ready_by: date | None = None) -> None:
        self.moved(part, "confirmed", "seller")
        part.ready_by = ready_by
        if part.digital:
            self.tell_buyer(part, "order.digital_confirmed", "confirmed")
        else:
            self.tell_buyer(part, "order.seller_confirmed", "confirmed", "ready")

    def declined(self, part: Part) -> None:
        self.moved(part, "declined", "seller")
        self.tell_buyer(part, "order.seller_declined", "declined")
        self._others_have_it(part)

    def expired(self, part: Part) -> None:
        self.moved(part, "expired", "system")
        self.tell_buyer(part, "order.seller_did_not_answer", "expired")
        self._others_have_it(part)
        self.tell_shop(part, "order.expired_unanswered")

    def _others_have_it(self, part: Part) -> None:
        """The same thing in another shop, for each line."""
        if part.order.buyer is None:
            return
        for line in part.lines:
            others = [
                good
                for good in self.goods.values()
                if good.variant_id == line.good.variant_id
                and good.shop is not part.shop
                and self.can_be_ordered(good)
            ]
            if others:
                self.tell_buyer(part, "order.next_best_offer", "declined", "expired")

    def cancelled(self, part: Part) -> None:
        self.moved(part, "cancelled", "buyer")
        self.tell_shop(part, "order.cancelled_by_buyer", "cancelled")

    def packed(self, part: Part) -> None:
        self.moved(part, "ready", "seller")
        if part.method == "shop_collection":
            self.tell_buyer(part, "order.ready_for_collection", "ready")
        else:
            self.tell_buyer(part, "order.ready", "ready")

    def sent(self, part: Part, by: str = "seller") -> None:
        self.moved(part, "out_for_delivery", by)
        if part.says != "yes" or part.decided:
            part.asked = None
        kind = "order.out_for_delivery"
        if part.says_the_day:
            by_bus = part.method == "transport"
            kind = "order.sent_by_transport" if by_bus else "order.sent_to_another_town"
        self.tell_buyer(part, kind, "out_for_delivery")

    def handed_over(self, part: Part, by: str = "seller") -> None:
        self.moved(part, "delivered", by)
        self.tell_buyer(part, "order.delivered")
        if by == "rider":
            self.tell_shop(part, "order.rider_handed_over_for_seller", "delivered")

    def confirmed_by_phone(self, part: Part) -> None:
        """In place of the code: from now on everything is as if it had been typed."""
        if part.status == "delivery_failed":
            self.moved(part, "out_for_delivery", "staff")
        self.moved(part, "delivered", "staff")
        self.tell_buyer(part, "order.confirmed_by_phone")
        self.tell_shop(part, "order.confirmed_by_phone_for_seller")

    def failed(self, part: Part, by: str = "seller") -> None:
        self.moved(part, "delivery_failed", by)
        self._ask(part, "failed")
        kind = "order.delivery_failed_by_rider" if by == "rider" else "order.delivery_failed"
        self.tell_buyer(part, kind, "delivery_failed")
        if by == "rider":
            self.tell_shop(part, "order.rider_did_not_deliver_for_seller", "delivery_failed")

    def _ask(self, part: Part, why: str) -> None:
        if part.says == "yes" and part.decided is None:
            return  # staff look at it already
        if part.asked is None or why == "on_the_road":
            part.says = part.decided = None
        part.asked, part.asked_at = why, self.now()

    def returned(self, part: Part) -> None:
        self.moved(part, "returned", "seller")
        self._ask(part, "returned")
        self.tell_buyer(part, "order.returned", "returned")

    def completed(self, part: Part, by: str) -> None:
        self.moved(part, "completed", by)
        self.tell_buyer(part, "order.completed")
        self.tell_shop(part, "order.completed_for_seller")

    def never_sent(self, part: Part) -> None:
        self.moved(part, "cancelled", "system")
        if part.digital:  # nobody said that it was paid, and nobody is asked (D-206)
            self.tell_buyer(part, "order.digital_ended_nobody_paid", "cancelled")
        else:
            self._ask(part, "not_marked")
            self.tell_buyer(part, "order.cancelled_not_fulfilled", "cancelled")
        self.tell_shop(part, "order.cancelled_not_fulfilled_for_seller")

    def asked_on_the_road(self, part: Part) -> None:
        self._ask(part, "on_the_road")
        self.tell_buyer(part, "order.did_you_get_it", "out_for_delivery")

    def paid(self, part: Part, method: str) -> None:
        part.paid_at, part.paid_method = self.now(), method
        if part.digital:
            self.tell_buyer(part, "order.digital_released")
        else:
            self.tell_buyer(part, "order.payment_recorded")

    # -- what time does by itself ---------------------------------------------------------------

    def time_passes(self, now: datetime) -> None:
        """What the worker had to do in the pass that began then."""
        self._then = now
        for part in self.parts:
            if part.status == "placed" and part.answer_until <= now:
                self.expired(part)
            elif part.status == "placed" and part.answer_until - REMIND_BEFORE <= now:
                if not part.reminded and self.is_open(part.shop, now):
                    part.reminded = True
                    self.tell_shop(
                        part, "order.approaching_response_deadline", "placed",
                        until=part.answer_until,
                    )  # fmt: skip
            elif part.status == "delivered" and part.delivered_at + REPORT_WITHIN <= now:  # type: ignore[operator]
                self.completed(part, "system")
            elif part.status == "disputed":
                self._problem_goes_on(part, now)
            elif part.status in ("confirmed", "ready") and self._too_late(part, now):
                self.never_sent(part)
            elif (
                part.status == "out_for_delivery"
                and part.asked is None
                and self.too_long_on_the_road(part, now)
            ):
                self.asked_on_the_road(part)
        self._shops_come_and_go(now)
        self._what_waited(now)
        # What MarkX says of its own accord it says by day.
        if 8 <= now.astimezone(ADDIS).hour < 20:
            self._rest_is_told(now)
            for part in self.parts:
                if part.status in ("confirmed", "ready"):
                    self._last_days(part, now)
        self._then = None

    def _too_late(self, part: Part, now: datetime) -> bool:
        assert part.confirmed_at is not None
        if part.paid_at is not None or part.says_paid:
            return False
        if part.ready_by is not None:
            return day_of(now) > part.ready_by + SEND_WITHIN
        return part.confirmed_at + SEND_WITHIN <= now

    @staticmethod
    def too_long_on_the_road(part: Part, now: datetime) -> bool:
        """Forty-eight hours, which is longer than any promise within a town of the play; and to
        another town a whole day after the one on which it should have arrived."""
        assert part.sent_at is not None
        until = part.sent_at + timedelta(hours=48)
        if part.arrives is not None:
            until = max(until, at(part.arrives + 2 * A_DAY, "00:00"))
        return until <= now

    # -- what buyers can order ------------------------------------------------------------------

    def can_be_ordered(self, good: Good) -> bool:
        return self.is_there(good) and self.takes_orders(good.shop)

    def is_there(self, good: Good) -> bool:
        """It can be seen with its price, also while its shop is away."""
        return self.on_sale(good) and (not good.counted or good.free > 0)

    def on_sale(self, good: Good) -> bool:
        shut = good.shop.paused or good.shop.closed
        return good.active and not shut and not self.is_stale(good)

    def is_stale(self, good: Good) -> bool:
        assert good.confirmed_at is not None
        return good.confirmed_at + STALE_AFTER <= self.now()


# What a guest hears of an order that is kept: what happens on its way to the door.
GUESTS_HEAR = {
    "order.seller_confirmed", "order.seller_declined", "order.seller_did_not_answer",
    "order.ready_for_collection", "order.out_for_delivery", "order.sent_by_transport",
    "order.sent_to_another_town", "order.delivery_failed", "order.delivery_failed_by_rider", "order.returned", "order.did_you_get_it",
    "order.cancelled_not_fulfilled", "order.talk", "order.decided_delivered",
    "order.decided_not_delivered", "order.problem_seller_replied", "order.problem_offer",
    "order.pick_up_waits", "order.pick_up_last_days", "order.not_sent_in_time",
    "order.problem_offer_again", "order.problem_not_agreed", "order.problem_with_staff",
    "order.problem_decided", "order.problem_is_it_there", "order.problem_is_it_there_again",
    "order.problem_settled", "order.refunded", "dispute.decided",
}  # fmt: skip
# The news of a step by which a problem is settled: of use while it stands there.
STEPS = (
    "order.problem_reminder_for_seller", "order.problem_offer", "order.problem_offer_again",
    "order.problem_agreed_for_seller", "order.problem_decided", "order.problem_decided_for_seller",
    "order.problem_is_it_there", "order.problem_is_it_there_again", "order.problem_not_agreed",
    "order.problem_with_staff", "order.problem_with_staff_for_seller",
    "order.problem_not_there_for_seller",
)  # fmt: skip

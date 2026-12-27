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

from play.clock import ADDIS, day_of

if TYPE_CHECKING:
    from play.people import Person

# The founder's rules, once more in words of the play's own.
FEE_PER_CENT = 3
FEE_AT_MOST = 150_000  # 1,500 birr in cents
ANSWER_WITHIN = timedelta(minutes=30)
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
    active: bool = True
    confirmed_at: datetime | None = None
    methods: tuple[str, ...] = ()
    days: int = 0  # made to order: how many the shop needs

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
    # Its hours, Monday first; `says_hours`: buyers read them (not of a shop from before D-171).
    week: tuple[DayHours, ...] = BEGINS_WITH
    says_hours: bool = True
    # The days of rest on which it is open all the same.
    works_on: set[date] = field(default_factory=set)
    away_since: datetime | None = None
    back_on: date | None = None  # None while MarkX has it as away
    returned_at: datetime | None = None
    pays: str = "on time"
    forgets_prices: bool = False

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
    problem: bool = False
    reminded: bool = False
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
        self.bills: dict[tuple[str, date], dict[str, Any]] = {}
        # Whoever is told of an order: the story waits for it.
        self.goal_told: list[tuple[datetime, str, str]] = []
        # Days of rest for everybody, with their two names.
        self.rest: dict[date, tuple[str, str]] = {}

    def now(self) -> datetime:
        return self._then or self._now()

    # -- when a shop is open (D-171) --------------------------------------------------------------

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
        if self.is_away(shop, moment):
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
        """Thirty minutes of the shop's own hours after the order, counted one by one."""
        moment, left = placed, ANSWER_WITHIN
        while left > timedelta(0):
            opened = self.opens(shop, moment)
            assert opened is not None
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
        last = sorted(ended, key=lambda part: (part.placed_at, part.id))[-TOO_MANY_UNANSWERED:]
        if len(last) < TOO_MANY_UNANSWERED or any(one.status != "expired" for one in last):
            return False
        # Of a shop that has never said its hours one day is not enough (D-173).
        return shop.says_hours or len({day_of(one.answer_until) for one in last}) > 1

    def _shops_come_and_go(self, now: datetime) -> None:
        """What the worker does of it: away after too many orders without an answer, and the
        welcome on the day of coming back, from eight in the morning on."""
        for shop in self.shops:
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
    ) -> None:  # fmt: skip
        for one in people:
            self.news.append(
                News(
                    one, kind, code or (part.code if part else ""), self.now(), part,
                    frozenset(only_while), until,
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
            self._gone(part)
            self._charge(part, now)
        elif status in OVER:
            part.ended_by = by
            if status != "refunded":
                self._back_on_the_shelf(part)

    def _charge(self, part: Part, now: datetime) -> None:
        part.fee_free = part.shop.is_free_at(now)
        together = sum(three_per_cent(line.total) for line in part.lines)
        part.fee = 0 if part.fee_free else min(together, FEE_AT_MOST)
        part.fee_at = now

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
        self.tell_buyer(part, "order.out_for_delivery", "out_for_delivery")

    def handed_over(self, part: Part, by: str = "seller") -> None:
        self.moved(part, "delivered", by)
        self.tell_buyer(part, "order.delivered")
        if by == "rider":
            self.tell_shop(part, "order.rider_handed_over_for_seller", "delivered")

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
            elif part.status in ("confirmed", "ready") and self._too_late(part, now):
                self.never_sent(part)
            elif part.status == "out_for_delivery" and self._too_long_on_the_road(part, now):
                self.asked_on_the_road(part)
        self._shops_come_and_go(now)
        self._then = None

    def _too_late(self, part: Part, now: datetime) -> bool:
        assert part.confirmed_at is not None
        if part.paid_at is not None or part.says_paid:
            return False
        if part.ready_by is not None:
            return day_of(now) > part.ready_by + SEND_WITHIN
        return part.confirmed_at + SEND_WITHIN <= now

    def _too_long_on_the_road(self, part: Part, now: datetime) -> bool:
        """Forty-eight hours, which is longer than any promise of the play."""
        assert part.sent_at is not None
        return part.asked is None and part.sent_at + timedelta(hours=48) <= now

    # -- what buyers can order ------------------------------------------------------------------

    def can_be_ordered(self, good: Good) -> bool:
        return self.is_there(good) and self.takes_orders(good.shop)

    def is_there(self, good: Good) -> bool:
        """It can be seen with its price, also while its shop is away."""
        return self.on_sale(good) and (not good.counted or good.free > 0)

    def on_sale(self, good: Good) -> bool:
        return good.active and not good.shop.paused and not self.is_stale(good)

    def is_stale(self, good: Good) -> bool:
        assert good.confirmed_at is not None
        return good.confirmed_at + STALE_AFTER <= self.now()


# What a guest hears of an order that is kept: what happens on its way to the door.
GUESTS_HEAR = {
    "order.seller_confirmed", "order.seller_declined", "order.seller_did_not_answer",
    "order.ready_for_collection", "order.out_for_delivery", "order.delivery_failed",
    "order.delivery_failed_by_rider", "order.returned", "order.did_you_get_it",
    "order.cancelled_not_fulfilled", "order.talk", "order.decided_delivered",
    "order.decided_not_delivered",
}  # fmt: skip

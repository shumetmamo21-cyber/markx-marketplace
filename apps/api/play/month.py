"""The play from its first day to its last: the market opens, a month (or its last week) goes by,
the bills are sent and paid, and a shop that did not pay is paused and comes back."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from functools import partial
from random import Random
from typing import Any

from play.book import Shop
from play.calendar import Plan, begin_all
from play.clock import at, day_of
from play.compare import Compare, lines_of
from play.hours import ComeAndGo, says_its_hours
from play.market import bring_goods, comes_new, open_market, opens_today
from play.news import Told
from play.people import refused
from play.questions import Questions
from play.stage import Stage
from play.world import World

DAY = timedelta(days=1)
# How long after its bill was sent a shop pays, and which one waits until its orders are paused.
DUE, PAUSED_AFTER = 14 * DAY, 7 * DAY


class Play:
    def __init__(self, plan: Plan, say: Callable[[str], None]) -> None:
        self.plan, self.say = plan, say
        self.began = time.perf_counter()
        # Which prices the shops know to have ended.
        self.said_gone: set[tuple[str, datetime]] = set()
        self.told_gone: set[tuple[str, date]] = set()
        self.world = World()
        self.market = open_market(self.world, plan.first_day, plan.last_day, plan.seed, plan.buyers)
        self._say(f"the market is there: {len(self.market.book.shops)} shops")
        clock = self.world.clock
        clock.move_to(at(plan.first_day, "07:01"))
        self._staff_come()
        for number in [n for n in range(30) if n % 4 == 3]:
            opens_today(self.market, number)
        shops = self.market.book.shops
        for shop in shops:
            says_its_hours(self.market, shop, int(shop.name.split()[1]) - 1)
        bring_goods(self.market, shops, shops, plan.products)
        # A photo is made ready by the worker, and a product with one is shown.
        self.world.work()
        self.world.work()
        self.stage = Stage(self.market, Random(plan.seed))  # noqa: S311 (a play, not a secret)
        self.book, self.acts = self.stage.book, self.stage.acts
        self.stage.after_pass.append(self._a_piece_comes_back)
        for number in range(plan.buyers):
            if number % 4 == 0:
                self._newcomer(number)
        self._say(f"{len(self.book.goods)} products, {len(self.market.buyers)} buyers")
        self.compare = Compare(self.stage)
        self.told = Told(self.compare)
        self.shown = 0

    def _say(self, what: str) -> None:
        self.say(f"[{(time.perf_counter() - self.began) / 60:5.1f} min] {what}")

    def _newcomer(self, number: int) -> None:
        comes_new(self.market, number)
        self.acts.knows(self.market.buyers[-1])

    def _staff_come(self) -> None:
        self.market.helper.comes_to_work()
        self.market.founder.comes_to_work()

    # -- each day -------------------------------------------------------------------------------

    def _duties(self, day: date, number: int) -> None:
        stage = self.stage
        stage.at_moment(at(day, "08:21"), self._staff_come)
        stage.at_moment(at(day, "16:03"), self._reviews_that_wait)
        for at_, shop in enumerate(self.book.shops):
            # Everybody looks at the prices every five days, but for two who forget.
            forgets = at_ in (4, 10)
            if (number + at_) % 5 == 0 and (not forgets or number > 17):
                moment = at(day, "09:00") + timedelta(minutes=at_ * 7, seconds=80)
                stage.at_moment(moment, partial(self._looks_at_the_prices, shop))
        stage.at_moment(at(day, "20:01"), self._prices_that_end)
        if day.weekday() == 0:
            stage.at_moment(at(day, "20:02"), self._weekly_reports)

    def _looks_at_the_prices(self, shop: Shop) -> None:
        if shop.away_since is None:
            self.acts.confirms_prices(shop)

    def _reviews_that_wait(self) -> None:
        for one in self.book.reviews:
            if not one["shown"]:
                self.market.helper.browser.post(
                    f"/admin/reviews/{one['id']}/moderate",
                    {"action": "publish", "reason": "It is about what was bought."},
                )
                one["shown"] = True

    def _prices_that_end(self) -> None:
        """Three days before, one day before, and when it has happened, the shop is told."""
        today = self.world.clock.today()
        for shop in self.book.shops:
            goods = [g for g in shop.goods if not g.counted or g.free > 0]
            ends = {day_of(g.confirmed_at + 14 * DAY) for g in goods if g.confirmed_at}
            for end in ends:
                kind = {end - 3 * DAY: "ending", end - DAY: "ending", end: "hidden"}.get(today)
                if kind and not shop.paused and shop.away_since is None:
                    self._tell_today(shop, f"seller.prices_{kind}")

    def _a_piece_comes_back(self) -> None:
        """After each pass by day. A piece that comes back on the shelf after the price of its
        product has ended is news of its own: now a buyer could have ordered it. A shop is told
        once a day of its prices, from eight in the morning until eight in the evening."""
        now = self.world.clock.now()
        today = day_of(now)
        if not at(today, "08:00") <= now < at(today, "20:00"):
            return
        for shop in self.book.shops:
            if shop.paused or shop.away_since is not None or (shop.id, today) in self.told_gone:
                continue
            gone = {
                (g.offer_id, g.confirmed_at): day_of(g.confirmed_at + 14 * DAY)
                for g in shop.goods
                if g.confirmed_at and self.book.is_stale(g) and (not g.counted or g.free > 0)
            }
            if not gone.keys() - self.said_gone:
                continue
            self.said_gone |= gone.keys()
            self.told_gone.add((shop.id, today))
            # Of those that end today the shop hears as of every price that ends.
            if today not in gone.values():
                self._tell_today(shop, "seller.prices_hidden")

    def _weekly_reports(self) -> None:
        monday = self.world.clock.today()
        for shop in self.book.shops:
            # A shop that was there before that week was over.
            if day_of(shop.approved_at) < monday:
                self._tell_today(shop, "seller.weekly_report")

    def _tell_today(self, shop: Shop, kind: str) -> None:
        self.book.tell([shop.owner], kind, None, code=str(self.world.clock.today()))
        self.book.news[-1].at = at(self.world.clock.today(), "00:00")

    def _trouble(self) -> None:
        """What goes wrong outside: each once, in this order."""
        days = (self.plan.last_day - self.plan.first_day).days
        first = self.plan.first_day
        stage, world = self.stage, self.world
        still, away, mail = (first + timedelta(days=max(1, days * n // 10)) for n in (2, 5, 7))
        stage.at_moment(
            at(still, "11:02"), lambda: world.stand_still(timedelta(hours=1))
        )  # the worker, for an hour

        def telegram(gone: bool) -> None:
            world.telegram.away = gone

        stage.at_moment(at(away, "08:32"), lambda: telegram(True))
        stage.at_moment(at(away, "20:32"), lambda: telegram(False))
        stage.at_moment(at(mail, "09:02"), world.mail.go_away)
        stage.at_moment(at(mail, "21:02"), world.mail.come_back)
        self._say(f"the worker rests on {still}, Telegram on {away}, the mail server on {mail}")
        stage.at_moment(at(first + 2 * DAY, "12:12"), self._somebody_blocks_the_bot)

    def _somebody_blocks_the_bot(self) -> None:
        """From now on their news comes by email."""
        both = [one for one in self.market.buyers if one.telegram_works and one.email_works]
        for person in both[:5]:
            assert person.telegram is not None
            self.world.telegram.refuse.add(person.telegram)
            person.telegram_works = False

    # -- the month, and after it ------------------------------------------------------------------

    def play(self) -> None:
        begun = begin_all(self.stage, self.plan)
        self._trouble()
        self.come_and_go = ComeAndGo(self.stage)
        self.come_and_go.write_into_the_calendar(self.plan.first_day, self.plan.last_day)
        self.questions = Questions(self.stage)
        self.questions.write_into_the_calendar(self.plan.first_day, self.plan.last_day)
        self.compare.questions = self.questions
        self._say(f"{begun} stories are written into the calendar")
        day, number = self.plan.first_day, 0
        while day <= self.plan.last_day:
            if number:
                self._duties(day, number)
            self._a_day(day)
            day, number = day + DAY, number + 1
        self._bills(day)
        self.stage.calm = True
        while self.stage.unfinished or day <= self.last_bill:
            self._duties(day, number)
            self._a_day(day)
            day, number = day + DAY, number + 1
            assert number < 90, self.stage.unfinished
        self.compare.day(everything=True)
        self.told.founder()
        self.told.ends()
        self._ends()

    def _a_day(self, day: date) -> None:
        self.stage.play_to(at(day, "23:41"))
        self._staff_come()
        # After the month little happens: then the book is laid beside MarkX once a week.
        if not self.stage.calm or day.weekday() == 6:
            self.compare.day()
        self.told.day()
        if self.world.trouble:
            self.compare.differs += [f"{day} worker: {one}" for one in self.world.trouble]
            self.world.trouble.clear()
        self._say(f"{day}: {len(self.book.orders)} orders")
        for one in self.compare.differs[self.shown : self.shown + 20]:
            self.say(f"    {one[:600]}")
        self.shown = len(self.compare.differs)

    # -- the bills --------------------------------------------------------------------------------

    def _bills(self, first: date) -> None:
        """The bills of the month that is over: made by the worker in the night, looked at and
        sent by the founder on the next day, and paid, each shop in its own time."""
        self.month = self.plan.last_day.replace(day=1)
        self.stage.at_moment(at(first, "01:32"), lambda: self._bills_are_made(first))
        self.stage.at_moment(at(first + DAY, "10:12"), self._bills_are_sent)
        self.last_bill = first + DAY + 24 * DAY

    def _bills_are_made(self, first: date) -> None:
        end = at(first, "00:00")
        for shop in self.book.shops:
            mine = [part for part in self.book.parts if part.shop is shop]
            sales = [p for p in mine if p.fee_at and p.fee_at < end and (p.fee or p.fee_free)]
            back = [p for p in mine if p.fee and p.fee_back_at and p.fee_back_at < end]
            if sales or back:
                self.book.bills[shop.name, self.month] = {
                    "status": "draft", "sales": sum(p.items for p in sales),
                    "fees": sum(p.fee or 0 for p in sales),
                    "back": sum(p.fee or 0 for p in back),
                    "total": sum(p.fee or 0 for p in sales) - sum(p.fee or 0 for p in back),
                    "free": sum(p.fee_free for p in sales),
                    "lines": sorted(
                        [("fee", p.code, p.items, p.fee, p.fee_free) for p in sales]
                        + [("reversal", p.code, p.items, -(p.fee or 0), False) for p in back]
                    ),
                    "shop": shop,
                }  # fmt: skip
        self._say(f"{len(self.book.bills)} bills are made")

    def _look_at_bill(self, bill: dict[str, Any], seen: dict[str, Any], who: str) -> None:
        shop: Shop = bill["shop"]
        self.compare._same(
            f"bills: {shop.name}, read by {who}",
            {
                "status": seen["status"], "sales": seen["sales_santim"],
                "fees": seen["fees_santim"], "back": seen["reversals_santim"],
                "total": seen["total_santim"], "free": seen["free_sales"],
                "lines": sorted(
                    (x["kind"], x["order_code"], x["item_value_santim"], x["amount_santim"], x["free"])
                    for x in seen["lines"]
                ),
            },
            {key: bill[key] for key in ("status", "sales", "fees", "back", "total", "free", "lines")},
        )  # fmt: skip

    def _bills_are_sent(self) -> None:
        founder = self.market.founder.browser
        page = founder.get("/admin/bills", month=self.month.isoformat())
        self.compare._same(
            "bills: which shops have one", sorted(one["shop_name"] for one in page["bills"]),
            sorted(name for name, _ in self.book.bills),
        )  # fmt: skip
        to_pay = []
        for one in page["bills"]:
            bill = self.book.bills.get((one["shop_name"], self.month))
            if bill is None:
                continue
            bill["id"] = one["id"]
            self._look_at_bill(
                bill, founder.get(f"/admin/bills/{one['id']}")["bill"], "the founder"
            )
            founder.post(f"/admin/bills/{one['id']}/send")
            bill["status"] = "sent"
            shop: Shop = bill["shop"]
            self._tell_of_bill(shop, "bill.sent")
            seen = shop.owner.browser.get(f"/seller/{shop.id}/bills/{one['id']}")["bill"]
            self._look_at_bill(bill, seen, "the shop")
            if bill["total"] > 0:
                to_pay.append(bill)
        assert len(to_pay) >= 4, "too few shops have something to pay"
        sent = self.world.clock.now()
        never, late, *others = to_pay
        for at_, bill in enumerate(others):
            moment = at(day_of(sent) + timedelta(days=2 + at_ % 9), "11:17") + timedelta(
                minutes=at_
            )
            self.stage.at_moment(moment, partial(self._is_paid, bill))
        due = day_of(sent + DUE)
        for bill in (never, late):
            self.stage.at_moment(at(due, "12:42"), partial(self._tell_of_bill, bill["shop"], "bill.overdue"))  # fmt: skip
        self.stage.at_moment(at(due + DAY, "11:02"), lambda: self._is_paid(late))
        self.stage.at_moment(at(due + PAUSED_AFTER, "12:42"), lambda: self._is_paused(never))
        self.stage.at_moment(at(due + PAUSED_AFTER + 2 * DAY, "10:32"), lambda: self._comes_back(never))  # fmt: skip

    def _tell_of_bill(self, shop: Shop, kind: str) -> None:
        self.book.tell([shop.owner], kind, None, code=str(self.world.clock.today()))
        self.book.news[-1].at = self.world.clock.now() - timedelta(hours=3)

    def _is_paid(self, bill: dict[str, Any]) -> None:
        self.market.founder.browser.post(
            f"/admin/bills/{bill['id']}/paid", {"method": "telebirr", "reference": "PLAY1234"}
        )
        bill["status"], bill["paid_at"] = "paid", self.world.clock.now()
        self._tell_of_bill(bill["shop"], "bill.paid")

    def _is_paused(self, bill: dict[str, Any]) -> None:
        shop: Shop = bill["shop"]
        shop.paused = True
        self._tell_of_bill(shop, "bill.paused")
        self._say(f"{shop.name} did not pay, and takes no orders now")
        good = next(g for g in shop.goods if not g.counted or g.free > 0)
        buyer = self.stage.buyer(0)
        refused(
            lambda: buyer.browser.put(f"/cart/items/{good.offer_id}", {"quantity": 1}),
            "offer_not_found",
        )
        self.stage.taken.discard(buyer.name)

    def _comes_back(self, bill: dict[str, Any]) -> None:
        shop: Shop = bill["shop"]
        self._is_paid(bill)
        shop.paused = False
        self.acts.confirms_prices(shop)
        good = next(
            g for g in shop.goods if g.kind == "stock" and g.free > 0 and g.price < 4_000_000
        )
        buyer = self.stage.buyer(good.price)
        order = self.acts.order(buyer, [(good, 1)], self.stage.method_of(good))
        self.stage.busy[buyer.name] = order
        self.stage.taken.discard(buyer.name)
        self.acts.accepts(order.parts[0])
        self.acts.cancels(order.parts[0])
        self._say(f"{shop.name} has paid, and is there again: {order.code}")

    def _ends(self) -> None:
        for (name, _), bill in self.book.bills.items():
            wants = "paid" if bill["total"] > 0 else "sent"
            self.compare._same(f"bills: {name} at the end", bill["status"], wants)
        least = min((self.book.ways[way], way) for way in self.book.ways)
        self._say(f"{len(self.book.ways)} ways; the rarest {least[0]} times: {least[1]}")

    # -- what came out ----------------------------------------------------------------------------

    def says(self) -> str:
        checked = ", ".join(f"{n} {what}" for what, n in sorted(self.compare.checked.items()))
        lines = [
            f"Played: {len(self.book.shops)} shops, {len(self.book.goods)} products, "
            f"{len(self.market.buyers)} buyers with an account and "
            f"{sum(order.guest is not None for order in self.book.orders)} without, "
            f"{len(self.book.orders)} orders, {self.world.passes} passes of the worker.",
            f"Compared: {checked}.",
            "Told by Telegram "
            f"{len(self.world.telegram.heard)} times and by email {len(self.world.mail.heard)} times;"
            f" on the page only: {dict(self.told.excused)}.",
            f"Hours: {'; '.join(self.come_and_go.said)}.",
            f"Questions: {self.questions.told()}.",
            "Ways: " + "; ".join(f"{way} {n}" for way, n in sorted(self.book.ways.items())),
        ]
        if self.compare.differs:
            lines += [f"{len(self.compare.differs)} DIFFERENCES:", *lines_of(self.compare.differs)]
        else:
            lines.append("The book and MarkX say the same.")
        return "\n".join(lines)


def finished(play: Play) -> bool:
    return not play.compare.differs

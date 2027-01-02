"""The play from its first day to its last: the market opens, a month (or its last week) goes by,
its bills are sent and paid, each shop in its own way (`bills.py`), and those of the next month too."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from functools import partial
from random import Random

from markx.core.brand import BRAND
from play.bills import Bills
from play.book import Shop
from play.calendar import Plan, begin_all
from play.clock import at, day_of
from play.compare import Compare, lines_of
from play.hours import ComeAndGo, says_its_hours
from play.market import bring_goods, comes_new, open_market, opens_today
from play.news import Told
from play.questions import Questions
from play.stage import Stage
from play.towns import SAID_LATER
from play.world import World

DAY = timedelta(days=1)


class Play:
    def __init__(self, plan: Plan, say: Callable[[str], None]) -> None:
        self.plan, self.say = plan, say
        self.began = time.perf_counter()
        # Which prices the shops know to have ended.
        self.said_gone: set[tuple[str, datetime]] = set()
        self.told_gone: set[tuple[str, date]] = set()
        # Of which prices the shops know that they will end, how many days before and since when.
        self.said_soon: dict[tuple[str, datetime], tuple[int, datetime]] = {}
        self.told_soon: set[tuple[str, date]] = set()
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
        self.stage.after_pass.append(self._prices_that_will_end)
        for number in range(plan.buyers):
            if number % 4 == 0:
                self._newcomer(number)
        self._say(f"{len(self.book.goods)} products, {len(self.market.buyers)} buyers")
        self.compare = Compare(self.stage, plan.goods_on)
        self.told = Told(self.compare)
        self.bills: Bills | None = None
        self.shown = 0
        self.counter = Random(185)  # noqa: S311
        self.counted = 0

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
        for at_, shop in enumerate(self.book.open_shops):
            # Everybody looks at the prices every five days, but for two who forget.
            forgets = at_ in (4, 10)
            if (number + at_) % 5 == 0 and (not forgets or number > 17):
                moment = at(day, "09:00") + timedelta(minutes=at_ * 7, seconds=80)
                stage.at_moment(moment, partial(self._looks_at_the_prices, shop))
        stage.at_moment(at(day, "20:01"), self._prices_that_end)
        for at_, shop in enumerate(self.book.open_shops):
            if at_ % 5 == 1:
                stage.at_moment(at(day, "21:17") + timedelta(minutes=at_), partial(self._over_the_counter, shop))  # fmt: skip
        if day.weekday() == 0:
            stage.at_moment(at(day, "20:02"), self._weekly_reports)

    def _over_the_counter(self, shop: Shop) -> None:
        """Some shops sell to whoever walks in too, and count their shelf every evening (D-185): some
        pieces are gone that MarkX knows nothing of, and now and then new ones came."""
        if shop.closed_on is not None:
            return  # it was open this morning, when its evening was planned (D-193)
        self.book.follow_the_pieces()
        for good in shop.goods:
            if not good.counted:
                continue
            kept = sum(self.book.kept_in_the_shop(good).values())
            there = self.counter.randint(kept, good.shelf)
            if there - kept < 2 and self.counter.random() < 0.6:
                there += self.counter.randint(2, 6)
            if kept and self.counter.random() < 0.2:
                self.acts.counts(good, kept - 1)  # the packed ones forgotten: MarkX names them
            in_the_bot = (
                shop.owner.telegram_works and not self.world.telegram.away
                and self.counter.random() < 0.3
            )  # fmt: skip
            self.acts.counts(good, there, in_the_bot=in_the_bot)
        self.counted += 1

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
        """When it has happened, the shop is told; before that, `_prices_that_will_end`."""
        today = self.world.clock.today()
        for shop in [s for s in self.book.shops if s.closed_on in (None, today)]:
            goods = [g for g in shop.goods if not g.counted or g.free > 0]
            ends = {day_of(g.confirmed_at + 14 * DAY) for g in goods if g.confirmed_at}
            for end in ends:
                if end == today and not shop.paused and shop.away_since is None:
                    self._tell_today(shop, "seller.prices_hidden")

    def _prices_that_will_end(self) -> None:
        """After each pass by day. Three days before and one day before, the shop is told; and in between when
        a product that had nothing to sell then gets a piece back, or the shop is back from being away: only
        now somebody could order it (D-139, D-214). Once a day, as of all its prices."""
        now = self.world.clock.now()
        today = day_of(now)
        if not at(today, "08:00") <= now < at(today, "20:00"):
            return
        for shop in self.book.open_shops:
            if shop.paused or shop.away_since is not None or (shop.id, today) in self.told_soon:
                continue
            soon = {}
            for good in shop.goods:
                if not good.confirmed_at or (good.counted and good.free <= 0):
                    continue
                left = (day_of(good.confirmed_at + 14 * DAY) - today).days
                if 0 < left <= 3:
                    soon[good.offer_id, good.confirmed_at] = 1 if left == 1 else 3
            back = shop.returned_at
            known = {
                key: days for key, (days, since) in self.said_soon.items()
                if back is None or since > back
            }  # fmt: skip
            if all(known.get(key, 99) <= days for key, days in soon.items()):
                continue
            self.said_soon |= {key: (days, now) for key, days in soon.items()}
            self.told_soon.add((shop.id, today))
            self._tell_today(shop, "seller.prices_ending")

    def _a_piece_comes_back(self) -> None:
        """After each pass by day. A piece that comes back on the shelf after the price of its
        product has ended is news of its own: now a buyer could have ordered it. A shop is told
        once a day of its prices, from eight in the morning until eight in the evening."""
        now = self.world.clock.now()
        today = day_of(now)
        if not at(today, "08:00") <= now < at(today, "20:00"):
            return
        for shop in self.book.open_shops:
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
        for shop in self.book.open_shops:
            # A shop that was there before that week was over.
            if day_of(shop.approved_at) < monday:
                # On Monday morning, never in the night before it (D-187).
                self._tell_today(shop, "seller.weekly_report", "08:00")

    def _tell_today(self, shop: Shop, kind: str, clock: str = "00:00") -> None:
        self.book.tell([shop.owner], kind, None, code=str(self.world.clock.today()))
        self.book.news[-1].at = at(self.world.clock.today(), clock)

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
        for number, (sends, which) in SAID_LATER.items():
            shop = next(one for one in self.book.shops if one.name == f"Shop {number + 1:02d}")
            stage.at_moment(
                at(first + 2 * DAY, "10:11"),
                partial(self.acts.says_where_it_sends, shop, sends, which),
            )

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
        self.bills = Bills(self)
        last = self.bills.write_into_the_calendar(day)
        if not self.plan.until_the_bills:
            last = day
        self.stage.calm = True
        while self.stage.unfinished or day <= last:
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

    def _ends(self) -> None:
        assert self.bills is not None
        if self.plan.until_the_bills:
            self.bills.ends()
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
            f"Bills: {self.bills.told(self.plan.until_the_bills) if self.bills is not None else 'none yet'}.",
            "Ways: " + "; ".join(f"{way} {n}" for way, n in sorted(self.book.ways.items())),
        ]
        if self.compare.differs:
            lines += [f"{len(self.compare.differs)} DIFFERENCES:", *lines_of(self.compare.differs)]
        else:
            lines.append(f"The book and {BRAND} say the same.")
        return "\n".join(lines)


def finished(play: Play) -> bool:
    return not play.compare.differs

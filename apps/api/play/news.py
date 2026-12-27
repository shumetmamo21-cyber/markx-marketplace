"""Everybody is told each piece of news once: by Telegram or by email, not by both, and in their
own language.

The book knows what each person is to hear (`Book.news`). Here it is laid beside what really came
to their Telegram account and their mailbox. Something that never came is right only when nothing
could bring it: the person has no way that this news takes, it was over before the first way was
open again, or the day's share of emails was used up. Then it stands on their page in MarkX.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from play.book import News
from play.clock import ADDIS, at, day_of
from play.compare import Compare
from play.outside import Heard
from play.people import Person

CODE = re.compile(r"MX-[0-9A-Z]{6}")
AMHARIC = re.compile(r"[\u1200-\u137f]")
# After an outage MarkX tries again at growing distances, at most an hour apart.
PATIENCE = timedelta(minutes=75)
SIX_TRIES = timedelta(minutes=30)
# The shares of a day (`email.daily_order_news`, and what of it is left for new orders alone).
ORDER_EMAILS, OTHER_ORDER_EMAILS = 120, 72
FOR_ONE_PERSON, FOR_ONE_ORDER = 15, 5
COUNTED = ("order.", "dispute.", "kept.", "bill.", "seller.weekly", "seller.prices")
# What the founder hears of each order until the first goal is reached, and what goes on after it.
STAFF_LINES = {
    "came": ("አዲስ ትዕዛዝ፦", "A new order:"),
    "unanswered": ("ገና አልመለሰም", "has not answered"),
    "declined": ("አልተቀበለም", "said no to"),
    "expired": ("በጊዜው አልመለሰም", "let the time for"),
    "failed": ("ማድረስ አልተሳካም", "did not work"),
    "done": ("ተከፍሏልም", "is delivered and paid"),
}
WEEK = re.compile(
    r"(\d+) orders received, (\d+) accepted, (\d+) completed"
    r"|(\d+) ትዕዛዞች ደርሰዋል፣ (\d+) ተቀብለዋል፣ (\d+) ተጠናቀዋል"
)
MORE = re.compile(r"And (\d+) more|ሌሎች (\d+)ም አሉ")
NUMBER = re.compile(r"ከ50 (\d+)ኛው|: (\d+) of 50")


class Told:
    def __init__(self, compare: Compare) -> None:
        self.compare = compare
        self.stage = compare.stage
        self.world = self.stage.world
        self.book = compare.book
        self._telegram = len(self.world.telegram.heard)
        self._mail = len(self.world.mail.heard)
        self.began = self.world.clock.now()
        self.open: list[News] = []
        self._news = 0
        self.order_emails: list[tuple[datetime, bool]] = []
        self.by_page_only = 0
        self.excused: dict[str, int] = defaultdict(int)
        self.founder_more = 0
        self.founder_heard: list[tuple[datetime, str, str, int | None]] = []

    # -- reading -------------------------------------------------------------------------------

    def _new(self) -> list[Heard]:
        telegram, mail = self.world.telegram.heard, self.world.mail.heard
        new = telegram[self._telegram :] + mail[self._mail :]
        self._telegram, self._mail = len(telegram), len(mail)
        return sorted(new, key=lambda one: one.at)

    def people(self) -> dict[str, Person]:
        out: dict[str, Person] = {}
        market = self.compare.market
        guests = [order.guest for order in self.book.orders if order.guest is not None]
        for one in [
            *market.buyers, *guests, market.founder, market.helper,
            *(person for shop in self.book.shops for person in shop.people),
        ]:  # fmt: skip
            if one.telegram is not None:
                out[str(one.telegram)] = one
            if one.email is not None:
                out[one.email] = one
        return out

    def day(self) -> None:
        people = self.people()
        self.open += self.book.news[self._news :]
        self._news = len(self.book.news)
        waiting: dict[tuple[str, str, str], list[News]] = defaultdict(list)
        for one in self.open:
            waiting[one.to.name, one.kind, one.code].append(one)
        new = self._new()
        for heard in new:
            self.compare.checked["news"] += 1
            person = people.get(heard.to)
            if person is None:
                self._wrong(f"a message went to {heard.to}, who is nobody of the play")
                continue
            self.compare.market.guard.saw(person.name, f"a message: {heard.kind}", heard.text)
            for link in heard.links:
                self.compare.market.guard.saw(person.name, f"a link in {heard.kind}", link)
            self._language(person, heard)
            if heard.kind.startswith("staff."):
                if person is self.compare.market.founder:
                    self._founder(heard)
                continue
            if not heard.kind.startswith(COUNTED):
                continue
            code = _code(heard)
            if heard.by == "email" and heard.kind.startswith(("order.", "dispute.", "kept.")):
                self.order_emails.append((heard.at, heard.kind == "order.placed_for_seller"))
            fits = [n for n in waiting[person.name, heard.kind, code] if not n.got and n.at <= heard.at]  # fmt: skip
            if heard.kind == "seller.weekly_report":
                self._weekly(person, heard)
            if not fits:
                self._wrong(
                    f"{person.name} was told {heard.kind} of {code} by {heard.by} once too often"
                )
                continue
            fits[0].got.append(heard.by)
        self.open = [one for one in self.open if not one.got and not self._settled(one)]

    def _wrong(self, what: str) -> None:
        self.compare.differs.append(f"{day_of(self.compare.now)} news: {what}")

    def _language(self, person: Person, heard: Heard) -> None:
        if heard.kind.startswith(("order.", "dispute.", "staff.", "seller.", "bill.", "kept.")):
            # Some emails are in both languages: the person's own comes first.
            first = heard.text.split("\n")[0].split(" / ")[0]
            amharic = bool(AMHARIC.search(first.split("“")[0].split("«")[0]))
            if amharic != (person.language == "am"):
                self._wrong(f"{person.name} reads {person.language}, and got: {first[:80]}")

    # -- what never came -------------------------------------------------------------------------

    def _settled(self, news: News) -> bool:
        """Whether nothing more is to come of it; what should have come and did not is written
        down as wrong."""
        why = self._why_not(news)
        if why == "wait":
            return False
        if why is None:
            self._wrong(
                f"{news.to.name} never heard {news.kind} of {news.code or 'the day'}"
                f" (from {news.at.astimezone(ADDIS):%d %b %H:%M},"
                f" {news.part.way if news.part else ''})"
            )
        else:
            self.excused[why] += 1
            if news.to.user_id:
                self._on_the_page(news)
        return True

    def _on_the_page(self, news: News) -> None:
        """What nothing outside could bring is read in MarkX itself."""
        page = news.to.browser.get("/me/notifications")
        here = any(
            one["template"] == news.kind and one["params"].get("order_code", news.code) == news.code
            for one in page
        )
        self.compare._same(f"the page of news: {news.to.name}, {news.kind} {news.code}", here, True)

    def _weekly(self, person: Person, heard: Heard) -> None:
        """The three numbers of the week in a shop's report."""
        said = WEEK.search(heard.text)
        assert said, heard.text
        numbers = [int(one) for one in said.groups() if one is not None]
        monday = at(day_of(heard.at) - timedelta(days=day_of(heard.at).weekday()), "00:00")
        begins = monday - timedelta(days=7)
        mine = [p for p in self.book.parts if person in p.shop.people]
        week = [p for p in mine if begins <= p.placed_at < monday]
        done = [p for p in mine for when, status, _ in p.history
                if status == "completed" and begins <= when < monday]  # fmt: skip
        self.compare._same(
            f"weekly report: {person.name}", numbers,
            [len(week), sum(p.confirmed_at is not None and p.confirmed_at < monday for p in week),
             len(done)],
        )  # fmt: skip

    def _ways(self, news: News) -> tuple[bool, bool]:
        from markx.notifications.order_email_texts import TEMPLATES

        person = news.to
        telegram = person.telegram_works
        email = person.email_works and (
            news.kind in TEMPLATES or news.kind.startswith(("kept.", "bill.", "seller.prices"))
        )
        return telegram, email

    def _why_not(self, news: News) -> str | None:
        telegram, email = self._ways(news)
        if not telegram and not email:
            return "it stands on the page: this news takes no way that the person has"
        open_at = next(
            (
                when
                for when, there, letters in self.world.passed
                if when > news.at and ((telegram and there) or (email and letters))
            ),
            None,
        )
        if open_at is None:
            return "wait"
        if telegram and email and not next(there for when, there, _ in self.world.passed if when > news.at):  # fmt: skip
            # Whoever has both hears by email once six tries with Telegram have come to nothing.
            open_at = max(open_at, news.at + SIX_TRIES)
        over = news.was_true_until()
        first_pass = next(when for when, _, _ in self.world.passed if when > news.at)
        late = open_at - first_pass > timedelta(minutes=1)
        if over is not None and over <= open_at + (PATIENCE if late else timedelta()):
            return "it was over before it could be told"
        if self.compare.now < open_at + PATIENCE:
            return "wait"
        if not telegram or late:
            before = [first for when, first in self.order_emails if when > open_at - timedelta(days=1)]  # fmt: skip
            limit = ORDER_EMAILS if news.kind == "order.placed_for_seller" else OTHER_ORDER_EMAILS
            if len(before) >= limit:
                return "the day's share of emails was used up"
        return None

    # -- the founder, who follows every order ------------------------------------------------------

    def _founder(self, heard: Heard) -> None:
        if heard.kind not in ("staff.order", "staff.orders_at_night"):
            return
        for line in heard.text.split("\n")[1:]:
            code = CODE.search(line)
            if more := MORE.search(line):
                self.founder_more += int(next(filter(None, more.groups())))
            for what, words in STAFF_LINES.items():
                if code and any(word in line for word in words):
                    number = NUMBER.search(line)
                    count = int(next(filter(None, number.groups()))) if number else None
                    self.founder_heard.append((heard.at, what, code.group(), count))

    def founder(self) -> None:
        """At the end: of every order until the fiftieth was delivered and paid, and after it of
        each that needs somebody. What happened in a night, or while Telegram was away, comes at
        eight in one message, which says how many more there are than it has room for."""
        done = [one for one in self.founder_heard if one[1] == "done"]
        numbers = [one[3] or 0 for one in done]
        same = self.compare._same
        same("founder: the numbers go up, and none comes twice", numbers, sorted(set(numbers)))
        heard = Counter((what, code) for _, what, code, _ in self.founder_heard)
        happened: Counter[tuple[str, str]] = Counter()
        reached = done[-1][0] if numbers and numbers[-1] == 50 else self.compare.now
        for order in self.book.orders:
            if order.placed_at < reached:
                happened["came", order.code] += 1
        for part in self.book.parts:
            for when, status, _by in part.history:
                if status == "delivery_failed":
                    happened["failed", part.code] += 1
                elif status in ("declined", "expired") and when < reached:
                    happened[status, part.code] += 1
        missing = sum((happened - heard).values()) + 50 - len(numbers)
        for (what, code), times in heard.items():
            if what in ("came", "declined", "expired", "failed"):
                same(f"founder: how often {what} of {code} was told at most", times <= happened[what, code], True)  # fmt: skip
        # Something that was put right before eight is not told: so there may be fewer.
        put_right = sum(part.times("delivery_failed") for part in self.book.parts)
        fits = missing - put_right <= self.founder_more
        same("founder: what was not told one by one is counted", fits or (missing, self.founder_more), True)  # fmt: skip


def _code(heard: Heard) -> str:
    code = CODE.search(heard.text)
    if code and heard.kind.startswith(("order.", "dispute.", "kept.")):
        return code.group()
    return str(day_of(heard.at))

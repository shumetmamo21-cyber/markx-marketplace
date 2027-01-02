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

from play.book import NEWS_BY_EMAIL, ORDER_EMAILS, OTHER_ORDER_EMAILS, STEPS, WEEK_EMAILS, News
from play.clock import ADDIS, at, day_of
from play.compare import Compare
from play.hours import closed_when_ordered
from play.outside import Heard
from play.people import Person
from play.units import how_much

CODE = re.compile(r"[A-Z]{2}-[0-9A-Z]{6}")
AMHARIC = re.compile(r"[\u1200-\u137f]")
# After an outage MarkX tries again at growing distances, at most an hour apart.
PATIENCE = timedelta(minutes=75)
SIX_TRIES = timedelta(minutes=30)
# Once so many have gone out, none about a question does (D-172).
QUESTION_EMAILS = 36
QUESTION = re.compile(r"Q\d+(?=:)")
# The news of an order that goes by email where Telegram does not reach somebody (D-166). The rest
# stands on the page of the order.
ALSO_BY_EMAIL = frozenset(
    {
        "order.placed_for_seller", "order.approaching_response_deadline",
        "order.cancelled_by_buyer", "order.problem_reported_for_seller",
        "order.digital_problem_for_seller", "order.digital_paid_for_seller",
        "order.problem_buyer_added", "order.talk_for_seller", "order.rider_handed_over_for_seller",
        "order.rider_did_not_deliver_for_seller", "order.placed", "order.seller_confirmed",
        "order.digital_confirmed", "order.digital_released", "order.seller_declined",
        "order.seller_did_not_answer", "order.ready_for_collection", "order.out_for_delivery",
        "order.sent_by_transport", "order.sent_to_another_town", "order.delivery_failed", "order.delivery_failed_by_rider", "order.returned",
        "order.did_you_get_it", "order.cancelled_not_fulfilled", "order.digital_not_received",
        "order.digital_ended_unpaid", "order.digital_ended_nobody_paid", "order.problem_seller_replied", "order.talk",
        "dispute.decided", "order.refunded", "order.decided_delivered",
        "order.decided_not_delivered", "order.ended_by_staff", "order.confirmed_by_phone",
        "order.confirmed_by_phone_for_seller", "order.expired_unanswered",
        "order.cancelled_not_fulfilled_for_seller", "order.not_sent_in_time",
        "order.not_sent_in_time_for_seller", "order.pick_up_waits", "order.pick_up_last_days",
        "order.pick_up_last_days_for_seller", *STEPS, "order.problem_settled",
        "dispute.decided_for_seller", "order.refunded_for_seller",
        "order.problem_settled_for_seller",
    }
)  # fmt: skip
COUNTED = ("order.", "dispute.", "kept.", "bill.", "seller.weekly", "seller.prices",
           "seller.away", "seller.back", "seller.orders_waited", "seller.rest_day", "question.")  # fmt: skip
# The one kind of news that takes every way that a shop has (D-203).
NEW_ORDER = "order.placed_for_seller"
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
        # By which ways each has heard of a new order of the shop, by its code.
        self.rang: dict[tuple[str, str], set[str]] = defaultdict(set)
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
        guests += [order.stranger for order in self.book.orders if order.stranger is not None]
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
            self.compare.market.guard.reads_the_name(
                person.name, f"what stands beside {heard.kind}", heard.beside
            )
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
            if heard.by == "email" and heard.kind.startswith(NEWS_BY_EMAIL):
                self.order_emails.append((heard.at, heard.kind == "order.placed_for_seller"))
            fits = [n for n in waiting[person.name, heard.kind, code] if not n.got and n.at <= heard.at]  # fmt: skip
            if heard.kind == "order.placed":
                self._says_when_it_answers(person, heard, code)
            monday = day_of(self.began) + timedelta(days=7 - day_of(self.began).weekday())
            if heard.kind == "seller.weekly_report" and day_of(heard.at) < monday:
                continue  # of a week before the play, which waited for room among the emails
            if heard.kind == "seller.weekly_report":
                self._weekly(person, heard)
            if heard.kind == NEW_ORDER:
                # A shop hears of a new order by every way that it has, and once by each (D-203).
                ways = self.rang[person.name, code]
                again, known = heard.by in ways, bool(ways)
                ways.add(heard.by)
                if known and not again and not fits:
                    continue
            if heard.kind == NEW_ORDER:
                self._says_how_much(person, heard, code)
            if not fits:
                self._wrong(
                    f"{person.name} was told {heard.kind} of {code} by {heard.by} once too often"
                )
                continue
            # The last one that it can be: of two pieces of the same news the first may have found no
            # room in the day's share of emails, and the second went out hours later.
            fits[-1].got.append(heard.by)
        self.open = [one for one in self.open if not one.got and not self._settled(one)]

    def _says_how_much(self, person: Person, heard: Heard, code: str) -> None:
        """The message of a new order says how many pieces, or how many kilos and pieces (D-215)."""
        if "በጠቅላላ፦" not in heard.text and "n all: " not in heard.text:
            return  # an email names it in its own way
        part = next(p for p in self.book.parts if p.code == code and person in p.shop.people)
        each = [(line.pieces, line.good.unit) for line in part.lines]
        if all(unit == "piece" for _, unit in each):
            many = sum(pieces for pieces, _ in each)
            words = f"በጠቅላላ፦ {many} ፍሬ" if person.language == "am" else f"Pieces in all: {many}"
        else:
            words = f"በጠቅላላ፦ {how_much(each, 'am')}" if person.language == "am" else f"In all: {how_much(each, 'en')}"  # fmt: skip
        self.compare._same(
            f"news: how much {person.name} reads of {code}", words in heard.text, True
        )

    def _says_when_it_answers(self, person: Person, heard: Heard, code: str) -> None:
        """Whoever ordered while the shop was closed reads that it is, and when it opens (D-171)."""
        order = next(one for one in self.book.orders if one.code == code)
        closed = any(closed_when_ordered(self.stage, p.shop, order.placed_at) for p in order.parts)
        said = any(
            words in heard.text for words in ("closed now", "is open now", "ዝግ ነው", "ዝግ ናቸው")
        )
        self.compare._same(f"news: {person.name} reads whether {code} waits", said, closed)

    def ends(self) -> None:
        """At the very end nothing waits any more, but what happened in the last hour or two."""
        long_ago = self.compare.now - 2 * PATIENCE
        waits = [f"{one.kind} of {one.code} to {one.to.name}" for one in self.open if one.at < long_ago]  # fmt: skip
        self.compare._same("news: what still waits at the end", waits, [])

    def _wrong(self, what: str) -> None:
        self.compare.differs.append(f"{day_of(self.compare.now)} news: {what}")

    def _language(self, person: Person, heard: Heard) -> None:
        if heard.kind.startswith(
            ("order.", "dispute.", "staff.", "seller.", "bill.", "kept.", "question.")
        ):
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
            one["template"] == news.kind
            and one["params"].get("order_code", news.code) == news.code
            and datetime.fromisoformat(one["created_at"]) >= news.at - timedelta(minutes=1)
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
        person = news.to
        telegram = person.telegram_works
        email = person.email_works and (
            news.kind in ALSO_BY_EMAIL
            or news.kind.startswith(
                (
                    "kept.",
                    "bill.",
                    "seller.prices",
                    "seller.away",
                    "seller.back",
                    "question.",
                    "seller.weekly",
                    "seller.orders_waited",
                    "seller.rest_day",
                )
            )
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
        # Whom the bot cannot reach because they blocked it: MarkX hears that only from Telegram.
        tries = telegram or news.to.telegram in self.world.telegram.refuse
        if tries and email and not next(there for when, there, _ in self.world.passed if when > news.at):  # fmt: skip
            # Whoever has both hears by email once six tries with Telegram have come to nothing.
            open_at = max(open_at, news.at + SIX_TRIES)
        over = news.was_true_until()
        first_pass = next(when for when, _, _ in self.world.passed if when > news.at)
        late = open_at - first_pass > timedelta(minutes=1)
        if over is not None and over <= open_at + (PATIENCE if late else timedelta()):
            return "it was over before it could be told"
        if self.compare.now < open_at + PATIENCE:
            return "wait"
        # The figures of a week wait for a quiet hour, for three days at most (D-184).
        quiet_until = news.at + timedelta(days=3, hours=4)
        if news.kind == "seller.weekly_report" and not telegram and self.compare.now < quiet_until:
            return "wait"
        if email and (not telegram or late) and self._no_email_left(news, open_at, first_pass):
            return "the day's share of emails was used up"
        return None

    def _no_email_left(self, news: News, tried: datetime, first: datetime) -> bool:
        """Whether the 24 hours before one of the moments when it was to go out had their share."""
        new_orders = ("order.placed_for_seller", "seller.orders_waited")
        limit = ORDER_EMAILS if news.kind in new_orders else OTHER_ORDER_EMAILS
        if news.kind.startswith("question."):
            limit = QUESTION_EMAILS
        went = sorted(when for when, _ in self.order_emails)
        if news.kind == "seller.weekly_report":
            return self._never_room_for_the_week(news, went)
        moments = [tried, *(when for when in went if tried <= when <= tried + PATIENCE)]
        if not news.to.telegram_works:
            # Tried for the first time while the mail server rested: MarkX asks for room before it
            # calls the server, and what finds none then is not tried again.
            moments.append(first)
        return any(
            sum(moment - timedelta(days=1) < when <= moment for when in went) >= limit
            for moment in moments
        )

    def _never_room_for_the_week(self, news: News, went: list[datetime]) -> bool:
        """The figures of a week are tried for three days (D-184): at the first pass by day, and again
        three hours after each time that there was no room, or once the mail server is back. There
        never was any when each of these moments found a fifth of the day's emails used up."""

        def full(moment: datetime) -> bool:
            nearly = [moment, *(when for when in went if moment <= when <= moment + PATIENCE)]
            return any(
                sum(one - timedelta(days=1) < when <= one for when in went) >= WEEK_EMAILS
                for one in nearly
            )

        when = news.at
        while when < news.at + timedelta(days=3):
            passed = next(
                (
                    moment
                    for moment, _there, letters in self.world.passed
                    if moment >= when and letters and 8 <= moment.astimezone(ADDIS).hour < 20
                ),
                None,
            )
            if passed is None or passed >= news.at + timedelta(days=3):
                return True
            if not full(passed):
                return False
            when = passed + timedelta(hours=3)
        return True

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
        # Until the fiftieth happened: its message may come hours later, at eight or once Telegram is
        # back, and what comes between is not told.
        reached = self._was_done(done[-1][2]) if numbers and numbers[-1] == 50 else self.compare.now
        for order in self.book.orders:
            if order.placed_at < reached:
                happened["came", order.code] += 1
        for part in self.book.parts:
            for when, status, _by in part.history:
                if status == "delivery_failed":
                    happened["failed", part.code] += 1
                elif status in ("declined", "expired") and when < reached:
                    happened[status, part.code] += 1
        # In a short play fewer than fifty may be delivered and paid.
        done_and_paid = {
            part.order.id for part in self.book.parts
            if part.status in ("delivered", "completed") and part.paid_at is not None
        }  # fmt: skip
        goal = min(50, len(done_and_paid))
        missing = sum((happened - heard).values()) + max(goal - len(numbers), 0)
        for (what, code), times in heard.items():
            if what in ("came", "declined", "expired", "failed"):
                same(f"founder: how often {what} of {code} was told at most", times <= happened[what, code], True)  # fmt: skip
        # Something that was put right before eight is not told: so there may be fewer.
        put_right = sum(part.times("delivery_failed") for part in self.book.parts)
        fits = missing - put_right <= self.founder_more
        untold = sorted(" ".join(one) for one in (happened - heard).elements())
        same("founder: what was not told one by one is counted", fits or (missing, self.founder_more, len(numbers), goal, put_right, untold), True)  # fmt: skip

    def _was_done(self, code: str) -> datetime:
        """When this order was delivered and paid; while a problem is open it is not."""
        moments = []
        for part in self.book.parts:
            if part.order.code != code or part.paid_at is None or part.delivered_at is None:
                continue
            when = max(part.paid_at, part.delivered_at)
            before = [status for at_, status, _ in part.history if at_ <= when]
            if before[-1] == "disputed":
                assert part.completed_at is not None
                when = part.completed_at
            moments.append(when)
        return min(moments)


def _code(heard: Heard) -> str:
    if heard.kind.startswith("question."):
        asked = QUESTION.search(heard.text)
        return asked.group() if asked else ""
    code = CODE.search(heard.text)
    if code and heard.kind.startswith(("order.", "dispute.", "kept.")):
        return code.group()
    day = day_of(heard.at)
    if heard.kind == "seller.weekly_report":
        # The figures of a week wait for room among the emails, up to Thursday morning (D-184).
        day -= timedelta(days=day.weekday())
    return str(day)

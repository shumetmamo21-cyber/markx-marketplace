"""Buyers ask shops before they order (D-172), with a page of the book of its own.

Every question has its number among its words, so that each message about it can be told apart. A
shop with Telegram answers by replying to the message, any other on the website. Some questions
are only for whoever asked, some name a phone number first and are asked again without it, some
wait for days, and staff take some down.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import partial
from typing import Any

from play.book import Good, News, Shop
from play.clock import ADDIS, at, day_of
from play.compare import Compare
from play.people import PASSWORD, Person, refused
from play.stage import Stage

DAY = timedelta(days=1)
# The founder shortens it in "Settings", so that the play lives to see it.
KEPT_DAYS = 30
ASKED, ANSWERED, WAITS = "question.asked_for_seller", "question.answered", "question.waits"
WAYS = (
    "answered", "only for the buyer", "a number first", "a number in the answer", "waits for days",
    "taken down", "corrected",
)  # fmt: skip


@dataclass
class Question:
    number: int
    way: str
    buyer: Person
    good: Good
    asked_at: datetime
    id: str = ""
    only_for_me: bool = False
    answer: str | None = None
    answered_at: datetime | None = None
    wait_told: bool = False
    down: bool = False
    news: list[News] = field(default_factory=list)

    @property
    def shop(self) -> Shop:
        return self.good.shop

    @property
    def words(self) -> str:
        return f"Q{self.number}: ሳጥኑ ተዘግቷል? Is the box closed?"


class Questions:
    def __init__(self, stage: Stage) -> None:
        self.stage, self.book, self.world = stage, stage.book, stage.world
        self.market = stage.market
        self.all: list[Question] = []
        stage.after_pass.append(self._time_passes)

    def write_into_the_calendar(self, first: date, last: date) -> None:
        # A setting is an important step: the staff password once more (D-190).
        self.market.founder.browser.post("/admin/prove", {"password": PASSWORD})
        self.market.founder.browser.put(
            "/admin/settings/questions.asker_kept_days", {"value": KEPT_DAYS}
        )
        days = max((last - first).days - 1, 1)
        for number in range(len(WAYS) * (2 if days < 10 else 7)):
            minutes = self.stage.chance.randint(0, 600)
            when = at(first + DAY * (number % days), "09:11") + timedelta(minutes=minutes)
            self.stage.at_moment(when, partial(self._asks, number))

    # -- the buyer ------------------------------------------------------------------------------

    def _good(self, number: int, buyer: Person) -> Good | None:
        """Something that a shop sells which nobody asks at the same time about the same thing."""
        waits = {(q.buyer.name, q.good.product_id) for q in self.all if q.answer is None}
        shops = [s for s in self.book.shops if s.name not in self.stage.resting]
        for turn in range(len(shops)):
            shop = shops[(number * 7 + turn) % len(shops)]
            if shop.away_since is not None or shop.paused or shop.closed:
                continue
            for good in shop.goods:
                if self.book.on_sale(good) and (buyer.name, good.product_id) not in waits:
                    return good
        return None

    def _asks(self, number: int) -> None:
        buyer = self.market.buyers[(number * 13) % len(self.market.buyers)]
        good = self._good(number, buyer)
        if good is None or buyer.user_id is None:
            return
        way = WAYS[number % len(WAYS)]
        question = Question(number, way, buyer, good, self.world.clock.now())
        question.only_for_me = way == "only for the buyer"
        path = f"/catalog/products/{good.slug}/questions"

        def body(words: str) -> dict[str, Any]:
            return {
                "store_slug": question.shop.slug, "question": words,
                "only_for_me": question.only_for_me, "idempotency_key": f"question-{number:06}",
            }  # fmt: skip

        if way == "a number first":
            told = body(f"{question.words} {buyer.phone}")
            refused(lambda: buyer.browser.post(path, told), "question_leads_elsewhere")
        for _ in range(2):  # pressed twice, it is one
            mine = buyer.browser.post(path, body(question.words))
        question.id = next(one["id"] for one in mine if one["question"] == question.words)
        question.asked_at = self.world.clock.now()
        self.all.append(question)
        if question.only_for_me:
            names = [buyer.name, *(p.name for p in question.shop.people), *self.stage.acts.staff()]
            self.market.guard.belongs(question.words, f"question {number} of {buyer.name}", names)
        self._tell(question, question.shop.people, ASKED)
        wait = DAY * 4 if way == "waits for days" else timedelta(minutes=95)
        answers = self.book.opens(question.shop, self.world.clock.now() + wait)
        when = (answers or self.world.clock.now() + wait) + timedelta(minutes=7, seconds=20)
        self.stage.at_moment(when, partial(self._answers, question))

    def _tell(self, question: Question, people: list[Person], kind: str) -> None:
        before = len(self.book.news)
        self.book.tell(people, kind, None, code=f"Q{question.number}")
        question.news += self.book.news[before:]

    def _over(self, question: Question, *kinds: str) -> None:
        for one in question.news:
            if one.kind in kinds and one.until is None:
                one.until = self.world.clock.now()

    # -- the shop -------------------------------------------------------------------------------

    def _answers(self, question: Question) -> None:
        shop, owner = question.shop, question.shop.owner
        words = f"አዎ፣ ተዘግቷል። Yes, number {question.number}."
        path = f"/seller/{shop.id}/questions/{question.id}/answer"
        waits = owner.browser.get(f"/seller/{shop.id}/questions")["waiting"]
        assert question.id in [one["id"] for one in waits], question
        if question.way == "a number in the answer":
            told = {"answer": f"{words} {shop.phone}"}
            refused(lambda: owner.browser.post(path, told), "question_leads_elsewhere")
        message = self._message(question)
        if message is not None and not self.world.telegram.away:
            said = owner.says(text=words, reply_to_message={"message_id": message})
            assert "✅" in said["text"], said
        else:
            owner.browser.post(path, {"answer": words})
        question.answer, question.answered_at = words, self.world.clock.now()
        self._over(question, ASKED, WAITS)
        if not self._forgotten(question):
            self._tell(question, [question.buyer], ANSWERED)
        later = self.world.clock.now() + timedelta(minutes=42)
        if question.way == "corrected":
            self.stage.at_moment(later, partial(self._corrects, question))
        if question.way == "taken down":
            self.stage.at_moment(later, partial(self._takes_down, question))

    def _message(self, question: Question) -> int | None:
        """The number of the message in the owner's Telegram that brought this question."""
        owner = question.shop.owner
        for number, heard in enumerate(self.world.telegram.heard, start=1):
            if (
                heard.kind == ASKED
                and heard.to == str(owner.telegram)
                and f"Q{question.number}:" in heard.text
            ):
                return number
        return None

    def _corrects(self, question: Question) -> None:
        question.answer = f"አዎ። And number {question.number} has a charger."
        path = f"/seller/{question.shop.id}/questions/{question.id}/answer"
        question.shop.owner.browser.post(path, {"answer": question.answer})

    def _takes_down(self, question: Question) -> None:
        path = f"/admin/questions/{question.id}/take-down"
        self.market.helper.browser.post(path, {"reason": "An advertisement."})
        question.down = True
        self._over(question, ANSWERED)

    # -- what time does -------------------------------------------------------------------------

    def _forgotten(self, question: Question) -> bool:
        return question.asked_at < self.world.clock.now() - DAY * KEPT_DAYS

    def waits_too_long(self, question: Question) -> bool:
        """More than a day without an answer. Neither the days on which the shop is closed count,
        nor those before it came back; and nothing while it is away for days that it said."""
        shop, now = question.shop, self.world.clock.now()
        if question.answer is not None or question.down:
            return False
        if shop.away_since is not None and shop.back_on is not None:
            return False
        since = max(question.asked_at, shop.returned_at or question.asked_at)
        return self.book.waited(shop, since, now) > DAY

    def _time_passes(self) -> None:
        now = self.world.clock.now().astimezone(ADDIS)
        if not 8 <= now.hour < 20:
            return
        for question in self.all:
            if not question.wait_told and self.waits_too_long(question):
                question.wait_told = True
                self._tell(question, [question.buyer], WAITS)
                # The pass that found it out has told it already.
                question.news[-1].at = self.world.passed[-1][0] - timedelta(seconds=30)

    # -- the pages, beside the book -------------------------------------------------------------

    def look(self, compare: Compare) -> None:
        """At the end of a day: the page of every product and every shop somebody asked about."""
        same = compare._same
        today = day_of(self.world.clock.now())
        for good in {q.good.product_id: q.good for q in self.all}.values():
            if good.shop.closed:
                continue  # its products are gone with it
            about = [q for q in self.all if q.good.product_id == good.product_id]
            page = self.market.founder.browser.get(f"/catalog/products/{good.slug}/questions", limit=50)  # fmt: skip
            stands = {
                q.id: q.answer for q in about if q.answer and not q.only_for_me and not q.down
            }
            same(f"questions: {good.name}", {one["id"]: one["answer"] for one in page}, stands)
            for buyer in {q.buyer.name: q.buyer for q in about}.values():
                mine = buyer.browser.get("/me/questions", product=good.slug)
                known = {
                    q.id: (None if q.down else q.answer, q.down) for q in about if q.buyer is buyer and
                    # The clean-up comes once a day.
                    day_of(q.asked_at + DAY * KEPT_DAYS) > today
                }  # fmt: skip
                seen = {one["id"]: (one["answer"], one["taken_down"]) for one in mine}
                late = {q.id for q in about if day_of(q.asked_at + DAY * KEPT_DAYS) == today}
                same(f"questions: what {buyer.name} asked about {good.name}",
                     {key: one for key, one in seen.items() if key not in late}, known)  # fmt: skip
        for shop in {q.shop.name: q.shop for q in self.all if not q.shop.closed}.values():
            page = shop.owner.browser.get(f"/seller/{shop.id}/questions")
            waits = [q.id for q in self.all if q.shop is shop and q.answer is None and not q.down]
            same(f"questions: what waits in {shop.name}", [one["id"] for one in page["waiting"]], waits)  # fmt: skip

    def told(self) -> str:
        count = {way: sum(q.way == way for q in self.all) for way in WAYS}
        waited = sum(q.wait_told for q in self.all)
        return ", ".join(f"{way} {n}" for way, n in count.items()) + f"; {waited} waited too long"

    def shops_that_wait(self) -> set[str]:
        return {q.shop.name for q in self.all if self.waits_too_long(q)}

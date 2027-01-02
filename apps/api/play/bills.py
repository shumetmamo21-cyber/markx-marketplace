"""The bills of the play and how they are paid (D-175), with a book of their own.

The worker makes the bills in the first night of a month; the founder looks at them and sends them on
the next day. Then each shop has a way of its own: one pays and says so, one forgets to say it, one
pays a part, one too much, one twice, and one says it without paying. A month later the next bills
come, off which comes what was too much. The sums are worked out here once more, and never asked of
MarkX: `compare.py` and the pages of the bills are laid beside them.

Three of the six pieces of the month go on so far (`until_the_bills`, D-214); in the others the bills are
made in the first night, and the play ends there.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING, Any

from markx.core.brand import BRAND
from play.book import OVER, Part, Shop
from play.clock import at, day_of
from play.people import PASSWORD, refused
from play.typing import in_the_form

if TYPE_CHECKING:
    from play.month import Play

DAY = timedelta(days=1)
# How long after its bill was sent a shop pays, and which one waits until its orders are paused.
DUE, PAUSED_AFTER = 14 * DAY, 7 * DAY
REST = 3 * DAY  # for what is left once a part came
WHERE_TO_PAY = f"telebirr 0911 000 100, {BRAND}"


@dataclass
class Paid:
    """Money that came to MarkX's account."""

    bill: Bill
    amount: int
    at: datetime
    method: str
    reference: str
    for_bill: int = 0
    # Off which later bills came what was too much.
    went_on: list[tuple[Bill, int]] = field(default_factory=list)

    @property
    def over(self) -> int:
        return self.amount - self.for_bill

    @property
    def waits(self) -> int:
        return self.over - sum(amount for _, amount in self.went_on)


@dataclass
class Bill:
    shop: Shop
    month: date
    sales: int
    fees: int
    back: int
    credit: int
    free: int
    lines: list[tuple[str, str | None, int, int, bool]]
    parts: list[tuple[str, str]]  # the sales on it, and the fees taken back
    status: str = "draft"
    id: str = ""
    number: str = ""
    due: datetime | None = None
    paid: list[Paid] = field(default_factory=list)
    carried: list[tuple[Bill, int]] = field(default_factory=list)
    claim: dict[str, Any] | None = None
    # How often staff have looked and found nothing, since money came last (D-189).
    nothing: int = 0
    # The time that staff gave, with a word: until which day.
    more_time: list[tuple[date, str]] = field(default_factory=list)
    # The shop's bills of before that came to less than nothing are taken off this one.
    credited: Bill | None = None

    @property
    def total(self) -> int:
        return self.fees - self.back - self.credit

    @property
    def came(self) -> int:
        return sum(one.for_bill for one in self.paid) + sum(amount for _, amount in self.carried)

    @property
    def left(self) -> int:
        return max(self.total, 0) - self.came


class Bills:
    def __init__(self, play: Play) -> None:
        self.play = play
        self.book, self.world, self.market = play.book, play.world, play.market
        self.stage, self.compare, self.acts = play.stage, play.compare, play.acts
        self.founder = self.market.founder.browser
        self.guard, self.staff = self.market.guard, self.acts.staff()
        self.all: list[Bill] = self.book.bills
        self.references = 0
        # Who paid how, for the last words of the play.
        self.ways: dict[str, str] = {}

    def write_into_the_calendar(self, first: date) -> date:
        """`first`: the day after the month. Returns the last day of the play."""
        second = (first.replace(day=28) + 4 * DAY).replace(day=1)
        moment = self.stage.at_moment
        moment(at(first, "09:32"), self._where_shops_pay)
        moment(at(first, "01:32"), lambda: self._are_made(first))
        moment(at(first + DAY, "10:12"), lambda: self._are_sent(first, self._first_ways))
        moment(at(second, "01:32"), lambda: self._are_made(second))
        moment(at(second + DAY, "10:12"), lambda: self._are_sent(second, self._second_ways))
        return second + 4 * DAY

    @property
    def now(self) -> datetime:
        return self.world.clock.now()

    def _same(self, what: str, markx: Any, book: Any) -> None:
        self.compare._same(what, markx, book)

    def _tell(self, shop: Shop, kind: str) -> None:
        self.book.tell([shop.owner], kind, None, code=str(self.world.clock.today()))
        self.book.news[-1].at = self.now - timedelta(hours=3)

    # -- made, and sent -----------------------------------------------------------------------------

    def _are_made(self, first: date) -> None:
        end = at(first, "00:00")
        month = (first - DAY).replace(day=1)
        done = {one for bill in self.all for one in bill.parts}
        made = 0
        for shop in self.book.shops:
            mine = [part for part in self.book.parts if part.shop is shop]
            sales = [
                p for p in mine
                if p.fee_at and p.fee_at < end and (p.fee or p.fee_free) and ("fee", p.id) not in done
            ]  # fmt: skip
            back = [
                p for p in mine
                if p.fee and p.fee_back_at and p.fee_back_at < end and ("back", p.id) not in done
            ]  # fmt: skip
            if not sales and not back:
                continue
            before = next(
                (b for b in self.all if b.shop is shop and b.status == "sent" and b.total < 0
                 and all(one.credited is not b for one in self.all)), None,
            )  # fmt: skip
            credit = -before.total if before else 0
            lines = [("fee", p.code, p.items - p.back, p.fee or 0, p.fee_free) for p in sales]
            lines += [("reversal", p.code, p.items - p.back, -(p.fee or 0), False) for p in back]
            self.all.append(
                Bill(
                    shop, month, sum(p.items - p.back for p in sales), sum(p.fee or 0 for p in sales),
                    sum(p.fee or 0 for p in back), credit, sum(p.fee_free for p in sales),
                    [*lines, *([("credit", None, 0, -credit, False)] if before else [])],
                    [("fee", p.id) for p in sales] + [("back", p.id) for p in back],
                    credited=before,
                )
            )  # fmt: skip
            made += 1
        self.play._say(f"{made} bills are made for {month:%B}")

    def _where_shops_pay(self) -> None:
        # A setting is an important step: the staff password once more (D-190).
        self.founder.do("POST", "/admin/prove", json={"password": PASSWORD})
        self.founder.do(
            "PUT", "/admin/settings/billing.markx_payment_details", json={"value": WHERE_TO_PAY}
        )

    def _are_sent(self, first: date, ways: Callable[[list[Bill]], None]) -> None:
        month = (first - DAY).replace(day=1)
        bills = {bill.shop.name: bill for bill in self.all if bill.month == month}
        page = self.founder.get("/admin/bills", month=month.isoformat())
        self._same(
            f"bills: which shops have one for {month:%B}",
            sorted(one["shop_name"] for one in page["bills"]), sorted(bills),
        )  # fmt: skip
        numbers = [one["number"] for one in page["bills"]]
        right = [one for one in numbers if re.fullmatch(r"[1-9]\d{5}", one) and _adds_up(one)]
        self._same("bills: each number is right, and nobody else's", sorted(set(right)), sorted(numbers))  # fmt: skip
        to_pay = []
        for one in page["bills"]:
            bill = bills.get(one["shop_name"])
            if bill is None:
                continue
            bill.id, bill.number = one["id"], one["number"]
            self._whose(bill)
            seen = self.founder.get(f"/admin/bills/{bill.id}")["bill"]
            self._look(bill, seen, "the founder")
            too_much = sum(paid.waits for paid in self._paid_by(bill.shop))
            self._same(
                f"bills: {bill.shop.name}, what comes off the draft", seen["comes_off_santim"],
                min(too_much, max(bill.total, 0)),
            )  # fmt: skip
            self.founder.post(f"/admin/bills/{bill.id}/send")
            bill.status, bill.due = "sent", self.now + DUE
            self._carry_over(bill.shop)
            self._tell(bill.shop, "bill.covered" if bill.status == "paid" else "bill.sent")
            self.looks(bill)
            if bill.status == "sent" and bill.total > 0:
                to_pay.append(bill)
        ways(to_pay)

    def _whose(self, bill: Bill) -> None:
        """A bill's number is for its shop and for staff. It has six digits, as the code for a door
        has: once in a while the two are the same, and that is nobody's secret (D-177)."""
        self.guard.belongs(
            bill.number, f"the number of a bill of {bill.shop.name}",
            [*(one.name for one in bill.shop.people), *self.staff],
        )  # fmt: skip

    # -- what both sides read -------------------------------------------------------------------------

    def looks(self, bill: Bill) -> None:
        self._look(bill, self.founder.get(f"/admin/bills/{bill.id}")["bill"], "the founder")
        page = self._page(bill)
        if page is None:
            return
        self._same(f"bills: {bill.shop.name} reads where to pay", page["payment_details"], WHERE_TO_PAY)  # fmt: skip
        self._look(bill, page["bill"], "the shop")

    def _page(self, bill: Bill) -> dict[str, Any] | None:
        """The bill as its shop reads it. The pages of a closed shop are gone, and its owner reads
        what is still to be paid on a page of its own (D-131)."""
        owner, shop = bill.shop.owner.browser, bill.shop
        if not shop.closed:
            return dict(owner.get(f"/seller/{shop.id}/bills/{bill.id}"))
        refused(
            lambda: owner.get(f"/seller/{shop.id}/bills/{bill.id}"),
            "seller_closed", "permission_denied", "not_a_member", "seller_not_found",
        )  # fmt: skip
        owed = owner.get("/seller/owed")
        mine = [one for one in owed["bills"] if one["id"] == bill.id]
        waits = bill.status == "sent" and bill.total > 0
        self._same(f"bills: {shop.name} is closed, and owes", len(mine), int(waits))
        return {**owed, "bill": mine[0]} if mine else None

    def _look(self, bill: Bill, seen: dict[str, Any], who: str) -> None:
        self._same(
            f"bills: {bill.shop.name} for {bill.month:%B}, read by {who}",
            {
                "status": seen["status"], "sales": seen["sales_santim"],
                "fees": seen["fees_santim"], "back": seen["reversals_santim"],
                "credit": seen["credit_santim"], "total": seen["total_santim"],
                "free": seen["free_sales"], "number": seen["number"],
                "came": seen["came_santim"], "left": seen["left_santim"],
                "waits": seen["over_waits_santim"],
                "more time": [(one["until"], one["words"]) for one in seen["more_time"]],
                "said again it holds": seen["saying_holds_pause"],
                "claim": seen["claim"] and (seen["claim"]["amount_santim"], seen["claim"]["reference"]),
                "payments": sorted(
                    (one["amount_santim"], one["for_bill_santim"], one["reference"] or "",
                     one["from_number"] or "")
                    for one in seen["payments"]
                ),
                "went on": sorted((one["number"], one["amount_santim"]) for one in seen["went_on"]),
                "lines": sorted(
                    (x["kind"], x["order_code"] or "", x["item_value_santim"], x["amount_santim"], x["free"])
                    for x in seen["lines"]
                ),
            },
            {
                "status": bill.status, "sales": bill.sales, "fees": bill.fees, "back": bill.back,
                "credit": bill.credit, "total": bill.total, "free": bill.free,
                "number": bill.number, "came": bill.came, "left": bill.left,
                "waits": sum(one.waits for one in bill.paid),
                "more time": [(day.isoformat(), words) for day, words in bill.more_time[::-1]],
                "said again it holds": bill.nothing < 2,
                "claim": bill.claim and (bill.claim["amount_santim"], bill.claim["reference"]),
                "payments": sorted(
                    [(one.amount, one.for_bill, one.reference, "") for one in bill.paid]
                    + [(amount, amount, "", other.number) for other, amount in bill.carried]
                ),
                "went on": sorted(
                    (other.number, amount) for one in bill.paid for other, amount in one.went_on
                ),
                # What a closed shop still owes stands on a page of its own, without the single sales.
                "lines": [] if who == "the shop" and bill.shop.closed else sorted(
                    ((k, c or "", v, a, f) for k, c, v, a, f in bill.lines)
                ),
            },
        )  # fmt: skip

    # -- what they do ---------------------------------------------------------------------------------

    def _paid_by(self, shop: Shop) -> list[Paid]:
        return [paid for bill in self.all if bill.shop is shop for paid in bill.paid]

    def says(self, bill: Bill, amount: int | None = None) -> None:
        """ "I have paid", on the page of the bill."""
        self.references += 1
        amount = bill.left if amount is None else amount
        claim = {
            "paid_on": self.world.clock.today().isoformat(),
            "method": "telebirr" if self.references % 3 else "bank_transfer",
            "amount_santim": in_the_form(amount),
            "reference": f"PLAY{self.references:06d}",
        }
        shop = bill.shop
        page = self._page(bill)
        assert page is not None, shop.name
        where = f"/seller/owed/{bill.id}" if shop.closed else f"/seller/{shop.id}/bills/{bill.id}"
        shop.owner.browser.post(f"{where}/claim", claim | {"stands": page["bill"]["stands"]})
        bill.claim = claim
        # First in the founder's list, with the shop, the number, the amount and the reference.
        first = self.founder.get("/admin/bills", status="told")["bills"]
        waits = [one for one in self.all if one.claim is not None]
        self._same("bills: whose shop says that it paid", sorted(one["number"] for one in first), sorted(one.number for one in waits))  # fmt: skip
        self.looks(bill)

    def finds(self, bill: Bill, found: str, amount: int | None = None) -> None:
        """The founder looks in the account, and answers."""
        assert bill.claim is not None
        claim = self.founder.get(f"/admin/bills/{bill.id}")["bill"]["claim"]
        body: dict[str, Any] = {"claim_id": claim["id"], "found": found}
        if found == "nothing":
            body["words"] = f"No {claim['reference']} came on that day."
        if found == "part":
            assert amount is not None
            body["amount_santim"] = in_the_form(amount)
        self.founder.post(f"/admin/bills/{bill.id}/answer", body)
        said, bill.claim = bill.claim, None
        if found == "nothing":
            bill.nothing += 1
            self._tell(bill.shop, "bill.nothing")
        else:
            self._came(bill, amount or said["amount_santim"], said["method"], said["reference"])
        self.looks(bill)

    def writes_down(self, bill: Bill, amount: int | None = None) -> None:
        """A payment that the shop forgot to announce: all that is left, or a part."""
        self.references += 1
        reference = f"BANK{self.references:06d}"
        body: dict[str, Any] = {"method": "bank_transfer", "reference": reference}
        if amount is not None:
            seen = self.founder.get(f"/admin/bills/{bill.id}")["bill"]["received_santim"]
            body |= {"amount_santim": in_the_form(amount), "seen_santim": seen}
        self.founder.post(f"/admin/bills/{bill.id}/paid", body)
        self._came(bill, bill.left if amount is None else amount, "bank_transfer", reference)
        self.looks(bill)

    def gives_time(self, bill: Bill, days: int) -> None:
        """The founder gives the shop more time for this bill (D-189)."""
        until = self.world.clock.today() + timedelta(days=days)
        words = f"Pay when you can, by the {until.day}th."
        self.founder.post(
            f"/admin/bills/{bill.id}/more-time", {"until": until.isoformat(), "words": words}
        )
        bill.more_time.append((until, words))
        again = "_open_again" if bill.shop.paused else ""
        self._tell(bill.shop, f"bill.more_time{again}")
        if bill.shop.paused:
            self._goes_on(bill.shop, said=True)
        self.looks(bill)

    def _came(self, bill: Bill, amount: int, method: str, reference: str) -> None:
        first = bill.came == 0
        paid = Paid(bill, amount, self.now, method, reference, min(amount, bill.left))
        bill.paid.append(paid)
        bill.nothing = 0  # money came: the count begins again (D-189)
        if bill.left == 0:
            bill.status = "paid"
        # Only the first part of a bill, and all of it, start new orders again (D-189).
        starts = first or bill.status == "paid"
        # The payment, and that the shop is open again, are one message (D-187).
        again = "" if not bill.shop.paused else "_open_again" if starts else "_still_stopped"
        self._tell(bill.shop, ("bill.paid" if bill.status == "paid" else "bill.part") + again)
        for other in self._carry_over(bill.shop):
            self._tell(other.shop, "bill.paid" if other.status == "paid" else "bill.part")
        if bill.shop.paused and starts:
            self._goes_on(bill.shop, said=True)

    def _carry_over(self, shop: Shop) -> list[Bill]:
        """What was too much comes off the oldest bill that is sent and not paid."""
        reached: list[Bill] = []
        for paid in self._paid_by(shop):
            for bill in [
                b for b in self.all if b.shop is shop and b.status == "sent" and b.left > 0
            ]:
                amount = min(paid.waits, bill.left)
                if amount == 0:
                    continue
                paid.went_on.append((bill, amount))
                bill.carried.append((paid.bill, amount))
                bill.nothing = 0
                if bill.left == 0:
                    bill.status = "paid"
                if bill not in reached:
                    reached.append(bill)
        return reached

    def _is_paused(self, bill: Bill) -> None:
        shop = bill.shop
        shop.paused = True
        self._tell(shop, "bill.paused" if bill.nothing < 2 else "bill.paused_nothing_came")
        self.play._say(f"{shop.name} takes no orders now ({self.ways[shop.name]})")
        self._takes_none(shop)

    def _takes_none(self, shop: Shop) -> None:
        good = next((g for g in shop.goods if not g.counted or g.free > 0), None)
        if good is None:
            # It has sold everything: new pieces come first, or nothing could be refused.
            good = shop.goods[0]
            self.play.book.follow_the_pieces()
            self.acts.counts(good, good.shelf + 2)
        buyer = self.stage.buyer(0, list(self.stage.market.homes.values()))
        refused(
            lambda: buyer.browser.put(f"/cart/items/{good.offer_id}", {"quantity": 1}),
            "offer_not_found",
        )
        self.stage.taken.discard(buyer.name)

    def _goes_on(self, shop: Shop, *, said: bool = False) -> None:
        """The pause is over: somebody can order there again. `said`: with the payment."""
        shop.paused = False
        if not said:
            self._tell(shop, "bill.resumed")
        self.acts.confirms_prices(shop)
        part = self._somebody_orders(shop)
        if part is None:
            return
        self.acts.cancels(part)
        self.play._say(f"{shop.name} is there again: {part.code}")

    def _somebody_orders(self, shop: Shop) -> Part | None:
        good = next(
            (g for g in shop.goods if g.kind == "stock" and g.free > 0 and g.price < 4_000_000
             and self.book.can_be_ordered(g)), None,
        )  # fmt: skip
        if good is None:
            return None
        buyer, how = self.stage.somebody_for(good)
        order = self.acts.order(buyer, [(good, 1)], how)
        self.stage.busy[buyer.name] = order
        self.stage.taken.discard(buyer.name)
        self.acts.accepts(order.parts[0])
        return order.parts[0]

    def _sells(self, shop: Shop) -> None:
        """One sale in the next month, so that it has a bill off which something can come."""
        for good in shop.goods:
            # What it sells over the counter may have left it with nothing (D-185): new pieces came.
            if good.kind == "stock" and good.free == 0:
                self.play.book.follow_the_pieces()
                self.acts.counts(good, good.shelf + 2)
        part = self._somebody_orders(shop)
        assert part is not None, shop.name
        self.acts.packs(part)
        if part.method == "partner_courier":
            self.acts.staff_send(part, self.stage.rider())
        elif part.says_the_day:
            self.acts.sends_away(part, self.stage.the_day(part), self.stage.rider())
        elif part.method != "shop_collection":
            self.acts.sends(part)
        self.acts.types_code(part)
        self.acts.writes_payment(part)
        self.acts.is_happy(part)

    # -- each shop in its own way -----------------------------------------------------------------------

    def _first_ways(self, to_pay: list[Bill]) -> None:
        sent = day_of(self.now)
        due = sent + DUE

        def then(day: date, clock: str, act: Callable[[], None]) -> None:
            self.stage.at_moment(at(day, clock), act)

        def tell(bill: Bill, day: date) -> None:
            then(day, "12:42", partial(self._tell, bill.shop, "bill.overdue"))

        shelf = [b for b in to_pay if any(g.kind == "stock" and g.free > 1 for g in b.shop.goods)]
        assert len(shelf) >= 2, "too few shops can pay too much"
        much, twice = shelf[:2]
        others = [bill for bill in to_pay if bill not in (much, twice)]
        assert len(others) >= 6, f"too few shops have something to pay: {len(to_pay)}"
        forgets, late, says, part, liar, wakes, *others = others
        # One closes, and its bill is followed to the end (D-189); one pays in three parts, if there
        # are so many who have something to pay.
        assert others, "no shop with a bill is left that could close"
        closes, *others = others
        thirds = others.pop(0) if len(others) > 1 else None
        for bill, how in (
            (much, "too much"), (twice, "twice"), (forgets, "forgets to say it"), (late, "late"),
            (says, "pays and says it"), (part, "a part first"), (liar, "says it without paying"),
            (wakes, "says it once its orders are paused"), (closes, "closes, and gets more time"),
        ):  # fmt: skip
            self.ways[bill.shop.name] = how
        # Said, and all of it is there.
        then(sent + 2 * DAY, "11:17", lambda: self.says(says))
        then(sent + 2 * DAY, "15:18", lambda: self.finds(says, "all"))
        # Said to be all, and only a part is there; the rest two days later.
        then(sent + 3 * DAY, "11:27", lambda: self.says(part))
        then(sent + 4 * DAY, "10:28", lambda: self.finds(part, "part", max(1, part.total // 3)))
        then(sent + 6 * DAY, "11:37", lambda: self.says(part))
        then(sent + 6 * DAY, "16:28", lambda: self.finds(part, "all"))
        # More than the bill, and twice: it waits for the next bill.
        then(sent + 2 * DAY, "12:07", lambda: self.says(much, much.total + 12_345))
        then(sent + 3 * DAY, "10:38", lambda: self.finds(much, "all"))
        then(sent + 2 * DAY, "13:07", lambda: self.says(twice))
        then(sent + 3 * DAY, "10:48", lambda: self.finds(twice, "all"))
        then(sent + 5 * DAY, "13:17", lambda: self.says(twice, twice.total))
        then(sent + 5 * DAY, "16:48", lambda: self.finds(twice, "all"))
        for number, bill in enumerate((much, twice)):
            then(sent + 10 * DAY, f"11:{number * 20 + 7:02d}", partial(self._sells, bill.shop))
        # Reminded, and then it pays and says it.
        tell(late, due)
        then(due + DAY, "11:02", lambda: self.says(late))
        then(due + DAY, "14:03", lambda: self.finds(late, "all"))
        # Reminded, paused; staff find its payment by the number.
        tell(forgets, due)
        then(due + PAUSED_AFTER, "12:42", lambda: self._is_paused(forgets))
        then(due + PAUSED_AFTER + 2 * DAY, "10:32", lambda: self.writes_down(forgets))
        # Reminded, paused; it says that it paid, and sells again before anybody has looked.
        tell(wakes, due)
        then(due + PAUSED_AFTER, "12:44", lambda: self._is_paused(wakes))
        then(due + PAUSED_AFTER, "14:12", lambda: self._says_while_paused(wakes))
        then(due + PAUSED_AFTER + DAY, "10:12", lambda: self.finds(wakes, "all"))
        # Says it without paying: no reminder meanwhile, and no pause; twice nothing is found, and
        # then its orders are paused whatever it says.
        then(due - DAY, "11:47", lambda: self.says(liar))
        then(due + DAY, "10:18", lambda: self.finds(liar, "nothing"))
        then(due + DAY, "17:48", lambda: self.says(liar))
        then(due + PAUSED_AFTER + DAY, "10:22", lambda: self.finds(liar, "nothing"))
        then(due + PAUSED_AFTER + DAY, "12:46", lambda: self._is_paused(liar))
        then(due + PAUSED_AFTER + DAY, "13:32", lambda: self._says_in_vain(liar))
        then(due + PAUSED_AFTER + 3 * DAY, "10:42", lambda: self.finds(liar, "all"))
        # Closed with its bill unpaid: nothing of it can be paused. It hears on the same days that the
        # bill is due and that it is unpaid; it gets more time, is reminded on the last day, and pays.
        then(sent + 6 * DAY, "10:52", lambda: self._closes(closes.shop))
        end = due + PAUSED_AFTER
        then(due, "12:48", lambda: self._tell(closes.shop, "bill.overdue_closed"))
        then(end, "12:48", lambda: self._tell(closes.shop, "bill.unpaid_closed"))
        then(end + DAY, "11:32", lambda: self.gives_time(closes, 4))
        then(end + 5 * DAY, "10:42", lambda: self._tell(closes.shop, "bill.overdue_closed"))
        then(end + 5 * DAY, "14:22", lambda: self.says(closes))
        then(end + 5 * DAY, "16:12", lambda: self.finds(closes, "all"))
        if thirds is not None:
            # Three parts: the first starts new orders again for three days, the second does not, and
            # with the third the bill is paid.
            self.ways[thirds.shop.name] = "three parts"
            third = max(1, thirds.total // 3)
            tell(thirds, due)
            then(due + PAUSED_AFTER, "12:50", lambda: self._is_paused(thirds))
            then(due + PAUSED_AFTER + DAY, "10:58", lambda: self.writes_down(thirds, third))
            stops = due + PAUSED_AFTER + DAY + REST
            then(stops, "12:52", lambda: self._is_paused(thirds))
            then(stops + DAY, "11:08", lambda: self.writes_down(thirds, third))
            then(stops + 2 * DAY, "11:12", lambda: self.writes_down(thirds))
        self._pay_somehow(others, sent + 2 * DAY)

    def _closes(self, shop: Shop) -> None:
        """Its owner closes it for good, once nothing of it is open any more."""
        shop.owner.proves()
        if any(part.shop is shop and part.status not in OVER for part in self.book.parts):
            refused(
                lambda: shop.owner.browser.post(f"/seller/{shop.id}/close"), "open_orders_remain"
            )
            self.stage.at_moment(self.now + DAY, partial(self._closes, shop))
            return
        shop.owner.browser.post(f"/seller/{shop.id}/close")
        shop.closed_on, shop.paused = self.world.clock.today(), False
        self.play._say(f"{shop.name} is closed, with a bill to pay")

    def _second_ways(self, to_pay: list[Bill]) -> None:
        much = [name for name, how in self.ways.items() if how in ("too much", "twice")]
        came_off = [bill.shop.name for bill in self.all if bill.carried]
        self._same("bills: off whose next bill something came", sorted(came_off), sorted(much))
        self._pay_somehow(to_pay, day_of(self.now) + DAY)

    def _pay_somehow(self, bills: list[Bill], first: date) -> None:
        for number, bill in enumerate(bills):
            moment = at(first + timedelta(days=number % 2), "11:18") + timedelta(minutes=number)
            if number % 2:
                self.stage.at_moment(moment, partial(self.writes_down, bill))
            else:
                self.stage.at_moment(moment, partial(self.says, bill))
                self.stage.at_moment(moment + timedelta(hours=4), partial(self.finds, bill, "all"))

    def _says_while_paused(self, bill: Bill) -> None:
        self.says(bill)
        self._goes_on(bill.shop)

    def _says_in_vain(self, bill: Bill) -> None:
        self.says(bill)
        self._takes_none(bill.shop)

    def ends(self) -> None:
        for bill in self.all:
            wants = "paid" if bill.total > 0 else "sent"
            self._same(
                f"bills: {bill.shop.name} for {bill.month:%B} at the end", bill.status, wants
            )
            self.looks(bill)

    def told(self, to_the_end: bool) -> str:
        if not to_the_end:
            return f"{len(self.all)} bills, which this piece does not follow until they are paid"
        paid = [one for bill in self.all for one in bill.paid]
        return (
            f"{len(self.all)} bills, {len(paid)} payments of {sum(p.amount for p in paid) / 100:.2f} "
            "birr; " + "; ".join(f"{name} {how}" for name, how in self.ways.items())
        )


def _adds_up(number: str) -> bool:
    """The last digit, worked out from the others."""
    digits = [int(one) for one in reversed(number)]
    return sum(digits[::2] + [sum(divmod(2 * one, 10)) for one in digits[1::2]]) % 10 == 0

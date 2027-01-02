"""The book and MarkX side by side, at the end of each day and at the very end.

Each function reads what a person reads on a page, or a file they download, and says every number
in which the two differ. Nothing here repairs either of them.
"""

from __future__ import annotations

import csv
import io
import re
import statistics
from collections import Counter
from collections.abc import Iterable, Iterator
from datetime import date, datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING, Any

from markx.core.brand import BRAND
from play.book import NEEDS_SOMEBODY_AT_THE_SHOP, OVER, Good, Part, Shop
from play.clock import ADDIS, at, day_of
from play.people import Browser, refused
from play.stage import Stage
from play.towns import CAPITAL, ELSEWHERE, QUIET, Home, Way
from play.units import how_much

if TYPE_CHECKING:
    from play.questions import Questions

HOUR, DAY = timedelta(hours=1), timedelta(days=1)
LINK_LASTS = 60 * DAY  # a guest's
ORDER_CODE = re.compile(r"[A-Z]{2}-[0-9A-Z]{6}")
SINKS_AFTER = 3 * DAY  # a price that nobody confirmed for longer is not fresh
GOAL = {"shops": 30, "products": 500, "orders": 50}


class Compare:
    def __init__(self, stage: Stage, goods_on: int | None = None) -> None:
        self.goods_on = goods_on
        self.stage, self.book, self.market = stage, stage.book, stage.market
        self.acts = stage.acts
        self.differs: list[str] = []
        self.questions: Questions | None = None
        self.checked: Counter[str] = Counter()
        # Up to which day the two were laid side by side.
        self.compared = day_of(stage.world.clock.now())

    def _same(self, what: str, markx: Any, book: Any) -> None:
        self.checked[what.split(":")[0]] += 1
        if isinstance(markx, dict) and isinstance(book, dict):
            keys = [key for key in markx.keys() | book.keys() if markx.get(key) != book.get(key)]
            markx, book = ({key: one.get(key) for key in keys} for one in (markx, book))
        if markx != book:
            self.differs.append(f"{day_of(self.now)} {what}: {BRAND} says {markx}, the book {book}")

    @property
    def now(self) -> datetime:
        return self.stage.world.clock.now()

    def day(self, *, everything: bool = False) -> None:
        """At the end of a day. `everything`: also what did not change today."""
        since = datetime.min.replace(tzinfo=ADDIS) if everything else at(self.compared, "00:00")
        goods = everything or self.goods_on in (None, day_of(self.now).toordinal() % 3)
        if goods:
            self.pieces()
        self.orders(since)
        self.desk(since)
        self.today()
        for days in (7, 30, 90) if everything else (7,):
            self.dashboard(days)
        for shop in self.book.open_shops:
            self.shop(shop, (7, 30) if everything else (7,))
            if goods:
                self.price_list(shop)
        if goods:
            self.doors(everything)
        self.exports(day_of(since) if not everything else self.first_day(), day_of(self.now))
        self.ratings(since)
        if self.questions is not None:
            self.questions.look(self)
        self.leaks()
        self.compared = day_of(self.now)

    def first_day(self) -> date:
        return day_of(min(one.placed_at for one in self.book.orders))

    # -- the shelves ----------------------------------------------------------------------------

    def pieces(self) -> None:
        for shop in self.book.open_shops:
            seen: dict[str, Any] = {}
            lines = 0
            after: str | None = None
            while True:
                more: dict[str, Any] = {"after": after} if after else {}
                page = shop.owner.browser.get(f"/seller/{shop.id}/offers", limit=50, **more)
                seen |= {one["id"]: one for one in page}
                lines += len(page)
                if len(page) < 50:
                    break
                after = page[-1]["id"]
            # A product in several sizes is one line, with the pieces of each (D-209).
            self._same(
                f"goods: how many {shop.name} has", lines, len({one.line for one in shop.goods})
            )
            for row in [one for one in seen.values() if one["choices"]]:
                each = {one["offer_id"]: row | one for one in row["choices"]}
                self._same(
                    f"pieces: all sizes of {row['product_name']} in {shop.name}",
                    (row["on_hand"], row["available"]),
                    (sum(one["on_hand"] for one in each.values()),
                     sum(one["available"] for one in each.values())),
                )  # fmt: skip
                seen |= each
            self.book.follow_the_pieces()
            for good in shop.goods:
                one = seen[good.offer_id]
                # In the shop, kept for orders, free to sell, and on the way (D-185).
                self._same(
                    f"pieces: {good.name} in {shop.name}",
                    (one["on_hand"], one["reserved"], one["available"], one["on_the_way"]),
                    (good.shelf, sum(self.book.kept_in_the_shop(good).values()), good.free,
                     self.book.on_the_way(good)) if good.counted else (0, 0, 0, 0),
                )  # fmt: skip
                self._same(f"prices: {good.name} in {shop.name}", one["price_santim"], good.price)
                self._same(
                    f"on sale: {good.name} in {shop.name}", one["status"],
                    "stale" if self.book.is_stale(good) else "active",
                )  # fmt: skip

    def price_list(self, shop: Shop) -> None:
        """The list for the shop's own channel (D-188): what the book says can be ordered, at its
        price, and nothing else; whatever is not in it is named beside it."""
        made = shop.owner.browser.get(f"/seller/{shop.id}/price-list", list_lang="en")
        lines = [one for one in (made["text"] or "").split("\n") if one.startswith("• ")]
        found = sorted(
            one.rsplit("ETB\u00a0", 1)[1].replace(",", "").replace("\u00a0", " ") for one in lines
        )
        # Of several sizes one line, at the lowest price of what is there (D-209).
        there = self._lines([good for good in shop.goods if self.book.can_be_ordered(good)])
        # "900 a kilo" (D-215).
        prices = sorted(
            _birr(good.price).removesuffix(".00")
            + ("" if good.unit == "piece" else f" a {good.unit}")
            for good in there
        )
        self._same(f"price list: how many of {shop.name}", made["shown"] + made["more"], len(there))
        if not made["more"]:
            self._same(f"price list: the prices of {shop.name}", found, prices)
        if there:
            sold = {good.line for good in there}
            missing = {self._leads(shop)[good.line] for good in shop.goods if good.line not in sold}
            self._same(
                f"price list: what {shop.name} reads is left out",
                {one["offer_id"] for one in made["left_out"]}, missing,
            )  # fmt: skip

    # -- what each delivery costs, and how long it takes (D-180) ----------------------------------------

    def doors(self, everything: bool) -> None:
        """Of every product of every shop, for a buyer in one town today and in all of them at the
        end: how it comes there, for how much and in how many days. A shop's page, a product's own
        page and the cards of the search have to say what the book works out."""
        places = [
            Home(CAPITAL),
            QUIET,
            *dict.fromkeys(ELSEWHERE),
            *{s.home for s in self.book.shops},
        ]
        places = list(dict.fromkeys(places))
        today = day_of(self.now).toordinal()
        for home in places if everything else [places[today % len(places)]]:
            zone = self._zone(home)
            visitor = self.market.founder.browser
            for shop in self.book.open_shops:
                rows = {
                    one["id"]: one
                    for one in visitor.get(f"/catalog/stores/{shop.slug}/offers", zone=zone)
                }
                for good in self._lines([g for g in shop.goods if self._listed(g)]):
                    row = rows.get(self._leads(shop)[good.line])
                    if row is not None and self._listed(good):
                        self._door(f"doors: {good.name} of {shop.name} to {home}", row, good, home)
            self._cards(zone, home)
            for good in [g for g in self.book.goods.values() if self._listed(g)][today % 9 :: 9]:
                offers = visitor.get(f"/catalog/products/{good.slug}/offers", zone=zone)["offers"]
                row = next(one for one in offers if one["id"] == good.offer_id)
                self._door(f"doors: the page of {good.name} for {home}", row, good, home)

    @staticmethod
    def _lines(goods: list[Good]) -> list[Good]:
        """One for each product: of several sizes the cheapest (D-209)."""
        out: dict[str, Good] = {}
        for good in sorted(goods, key=lambda one: one.price):
            out.setdefault(good.line, good)
        return list(out.values())

    @staticmethod
    def _leads(shop: Shop) -> dict[str, str]:
        """The offer by which each product stands in the shop's lists: that of its first size."""
        out: dict[str, str] = {}
        for good in shop.goods:
            out.setdefault(good.line, good.offer_id)
        return out

    def _listed(self, good: Good) -> bool:
        return self.book.is_there(good) and not good.digital

    def _zone(self, home: Home) -> str:
        if home.part or home.town != CAPITAL:
            return home.part or home.town
        areas = ("bole", "piassa", "sarbet")
        return areas[day_of(self.now).toordinal() % 3]

    @staticmethod
    def _best(good: Good, home: Home) -> Way | None:
        """The cheapest way to the door, and of two that cost the same the quicker one."""
        doors = [way for how, way in good.ways_to(home).items() if how != "shop_collection"]
        return min(doors, key=lambda way: (way.fee, way.hours), default=None)

    def _door(self, what: str, row: dict[str, Any], good: Good, home: Home) -> None:
        way = self._best(good, home)
        self._same(
            what,
            (row["delivery_fee_santim"], row["delivery_promised_hours"],
                row.get("total_santim", row["price_santim"] + (row["delivery_fee_santim"] or 0)),
             row["offers_shop_collection"], row["in_the_same_town"]),
            (way and way.fee, way and way.hours, good.price + (way.fee if way else 0),
             "shop_collection" in good.ways_to(home), good.shop.home.same_as(home)),
        )  # fmt: skip

    def _cards(self, zone: str, home: Home) -> None:
        """What comes there stands first, then what is fetched in the same town, then the rest."""
        by_product = {good.product_id: good for good in self.book.goods.values()}
        by_product |= {
            good.product_id: good
            for good in self._lines([g for g in self.book.goods.values() if self._listed(g)])
        }
        seen: list[int] = []
        for page in range(10):
            found = self.market.founder.browser.get(
                "/search", zone=zone, limit=50, offset=50 * page, lang="en"
            )
            for card in found["on_cards"]:
                good = by_product[card["product_id"]]
                if not self._listed(good) or not self.book.takes_orders(good.shop):
                    continue
                way, near = self._best(good, home), good.shop.home.same_as(home)
                fetched = near and "shop_collection" in good.ways_to(home)
                self._same(
                    f"doors: the card of {good.name} for {home}",
                    (card["door_fee_santim"], card["door_hours"], card["fetch_there"],
                     card["not_sent_there"]),
                    (way and way.fee, way and way.hours, way is None and fetched,
                     way is None and not fetched),
                )  # fmt: skip
                seen.append(0 if way else 1 if fetched else 2)
            if not found["on_cards"]:
                break
        self._same(f"doors: what comes to {home} stands first", seen, sorted(seen))

    # -- what each buyer pays and each shop gets --------------------------------------------------

    def _changed(self, since: datetime) -> list[Part]:
        return [part for part in self.book.parts if part.history[-1][0] >= since]

    def orders(self, since: datetime) -> None:
        for part in self._changed(since):
            seen = None
            if part.order.guest is not None and part.placed_at + LINK_LASTS < self.now:
                # Its link has ended, and it is all that a guest has (D-108).
                refused(partial(self.acts.page, part), "tracking_link_invalid")
            else:
                seen = self.acts.page(part)
            if part.shop.closed:
                continue  # its pages are gone; what it did stands in the files and on the dashboard
            theirs = part.shop.owner.browser.get(f"/seller/{part.shop.id}/orders/{part.id}")
            for who, page in (("the buyer", seen), ("the shop", theirs)):
                if page is None:
                    continue
                self._same(
                    f"orders: {part.code} for {who} ({part.way})",
                    (page["status"], page["items_total_santim"], page["delivery_fee_santim"],
                     page["total_santim"], page["paid_method"], page["given_back_santim"],
                     page["problem"] and self._how_it_stands(page["problem"])),
                    (part.status, part.items, part.delivery, part.total, part.paid_method, part.back,
                     part.problem and self._as_the_book_has_it(part)),
                )  # fmt: skip
                self._same(
                    f"orders: {part.code} for {who}, until when it is kept and whether it is late",
                    (page["last_day"], page["is_late"]), self._how_long(part),
                )  # fmt: skip
            due = datetime.fromisoformat(theirs["response_deadline"])
            wrong = abs((due - part.answer_until).total_seconds()) > 1
            self._same(f"orders: {part.code}, when the answer is due", wrong and due, False)
            if part.status == "placed" and seen is not None:
                open_now = seen["opening"] and seen["opening"]["state"] == "open"
                expected = self.book.is_open(part.shop, self.now) if part.shop.says_hours else None
                if expected is None:
                    # It has not said its hours: at most that a day of rest closes it.
                    open_now = open_now or None
                self._same(f"orders: {part.code}, whether its shop is open", open_now, expected)
            self._same(
                f"fees: {part.code} for the shop ({part.way})",
                (theirs["fee_santim"], theirs["fee_status"]), self._fee_words(part),
            )  # fmt: skip

    def _how_long(self, part: Part) -> tuple[str | None, bool]:
        kept = part.status in ("confirmed", "ready") and not part.says_paid and part.paid_at is None
        day = self.book.last_day(part).isoformat() if kept else None
        return day, self.book.is_late(part, self.now)

    @staticmethod
    def _how_it_stands(problem: dict[str, Any]) -> tuple[Any, ...]:
        offer = problem["offer"] or {}
        goods = {one["order_item_id"]: one["quantity"] for one in problem["goods"]}
        # What the shop had offered stands there still, and counts for nothing once staff said no.
        way = None if problem["decision"] == "no_action" else offer.get("way")
        return (
            problem["stage"], goods, way,
            offer.get("amount_santim") if way == "part_back" else 0,
        )  # fmt: skip

    @staticmethod
    def _as_the_book_has_it(part: Part) -> tuple[Any, ...]:
        problem = part.problem
        assert problem is not None
        stands = part.status == "completed" and part.back == 0 and problem.way != "another_piece"
        way = None if stands else problem.way
        return problem.stage, problem.wrong, way, problem.amount if way == "part_back" else 0

    def _fee_words(self, part: Part) -> tuple[int | None, str]:
        if part.fee is None:
            return None, "none" if part.status in OVER else "estimate"
        return part.fee, "reversed" if part.fee_back_at else "charged"

    # -- the desk of MarkX's staff ----------------------------------------------------------------

    def reason(self, part: Part) -> str | None:
        """Why somebody has to look at it, the most urgent first."""
        now = self.now
        if part.status == "placed" and part.answer_until - timedelta(minutes=10) <= now:
            return "unanswered"
        if part.status == "delivery_failed":
            return "failed"
        if part.status == "out_for_delivery" and self.book.too_long_on_the_road(part, now):
            return "on_the_road"
        waits = part.status == "confirmed" or (
            part.status == "ready" and part.method != "shop_collection"
        )
        # A day without those on which the shop is closed (D-171).
        waited = (
            part.confirmed_at is not None
            and self.book.waited(part.shop, part.confirmed_at, now) >= DAY
        )
        its_day_is_over = part.ready_by is None or part.ready_by < day_of(now)
        if waits and not part.digital and waited and its_day_is_over:
            return "not_sent"
        if part.status == "ready" and part.method == "shop_collection":
            assert part.ready_at is not None
            if self.book.waited(part.shop, part.ready_at, now) >= NEEDS_SOMEBODY_AT_THE_SHOP:
                return "not_picked_up"
        if part.status in ("delivered", "completed") and part.paid_at is None:
            assert part.delivered_at is not None
            if self.book.waited(part.shop, part.delivered_at, now) >= DAY:
                return "not_paid"
        return None

    def desk(self, since: datetime) -> None:
        staff = self.market.helper.browser
        needs = staff.get("/admin/orders", show="needs")
        mine = {(part.code, part.shop.name): why for part in self.book.parts if (why := self.reason(part))}  # fmt: skip
        theirs = {(one["order_code"], one["store_name"]): one["reason"] for one in needs["orders"]}
        self._same("orders desk: how many need somebody", needs["need_somebody"], len(mine))
        if not needs["more"]:
            for key in sorted(mine.keys() | theirs.keys()):
                self._same(f"orders desk: {key}", theirs.get(key), mine.get(key))
        road = staff.get("/admin/orders", show="on_the_way", limit=100)
        self._same(
            "orders desk: on the way", {one["order_code"] for one in road["orders"]},
            {part.code for part in self.book.parts if part.status == "out_for_delivery"},
        )  # fmt: skip
        # Whose delivery costs more than the goods (D-180).
        dear = staff.get("/admin/orders", show="dear_delivery", limit=100)
        self._same(
            "orders desk: a dear delivery", {one["order_code"] for one in dear["orders"]},
            {part.code for part in self.book.parts if part.delivery > part.items},
        )  # fmt: skip
        seen: dict[str, Any] = {}
        before: str | None = None
        while True:
            more: dict[str, Any] = {"before": before} if before else {}
            page = staff.get("/admin/orders", show="all", limit=100, **more)
            seen |= {one["seller_order_id"]: one for one in page["orders"]}
            if not page["more"] or page["orders"][-1]["placed_at"] < since.isoformat():
                break
            before = page["orders"][-1]["seller_order_id"]
        for part in self.book.parts:
            if part.placed_at < since:
                continue
            one = seen.get(part.id)
            self._same(
                f"orders desk: the line of {part.code}",
                one and (one["status"], one["total_santim"], one["pieces"], one["delivery_method"]),
                (part.status, part.total, sum(line.pieces for line in part.lines), part.method),
            )  # fmt: skip

    def today(self) -> None:
        """The first page of the staff area, and the three numbers of the first goal."""
        page = self.market.founder.browser.get("/admin/today")
        waiting = {one["key"]: one["count"] for one in page["waiting"]}
        parts = self.book.parts
        now = self.now
        mine = {
            "problems": sum(map(self._waits_for_staff, parts)),
            "orders": sum(self.reason(part) is not None for part in parts),
            "dispatch": sum(self._staff_send(part, now) for part in parts),
            "shops_to_call": sum(self._to_call(shop) for shop in self.book.open_shops),
            "bills": sum(bill.status == "draft" for bill in self.book.bills),
            "bill_claims": sum(bill.claim is not None for bill in self.book.bills),
            "reviews": sum(not one["shown"] for one in self.book.reviews),
        }  # fmt: skip
        for key, count in mine.items():
            self._same(f"today: {key}", waiting.get(key, 0), count)
        others = {key: n for key, n in waiting.items() if key not in mine and key != "alerts"}
        self._same("today: nothing else waits", others, {})
        for alert in self.market.founder.browser.get("/admin/ops/status")["open_alerts"]:
            right = alert["key"] == "orders.stalled_on_the_road" and all(
                self._long_on_the_road(code) for code in ORDER_CODE.findall(alert["summary"])
            )
            # Looked at now and then: it may have been so until an hour ago.
            right |= alert["key"] == "email.order_news" and self.acts.day_share_is_used(25 * HOUR)
            self._same(f"alerts: {alert['key']} ({alert['summary']})", right, True)
        goal = page["goal"]
        done = {
            part.order.id
            for part in parts
            if part.status in ("delivered", "completed") and part.paid_at is not None
        }
        for key, have in (
            ("shops", len(self.book.open_shops)),
            ("products", len({g.line for g in self.book.goods.values() if self.book.is_there(g)})),
            ("orders", len(done)),
        ):
            self._same(f"first goal: {key}", (goal[key]["have"], goal[key]["of"]), (have, GOAL[key]))  # fmt: skip

    def dashboard(self, days: int) -> None:
        """ "How the marketplace is doing" (AD-14): every number of it that the play can know (D-189).
        It has shops that are closed in it too: what they sold was sold."""
        page = self.market.founder.browser.get("/admin/dashboard", days=days)
        start = self.now - timedelta(days=days)
        parts = self.book.parts
        placed = [part for part in parts if part.placed_at >= start]
        orders = sum(order.placed_at >= start for order in self.book.orders)
        ended = Counter(part.status for part in placed)
        # Nobody answered, or the buyer took it back: no answer of the shop.
        answered = len(placed) - ended["placed"] - ended["expired"] - ended["cancelled"]
        arrived = sum(part.delivered_at is not None for part in placed)
        did_not = ended["delivery_failed"] + ended["returned"]
        live = self._lines([g for g in self.book.goods.values() if self.book.on_sale(g)])
        products = {good.product_id for good in live}
        fresh = sum(
            good.confirmed_at is not None and good.confirmed_at >= self.now - SINKS_AFTER
            for good in live
        )
        searches = [
            found for browser in Browser.all for when, found in browser.searches if when >= start
        ]
        # A cart that was ordered was filled, and so is one in which something still lies.
        carts = sum(
            any(since >= start for since in browser.cart.values()) for browser in Browser.all
        )
        self._same(
            f"dashboard: the last {days} days",
            {
                key: page[key]
                for key in (
                    "orders", "seller_orders", "seller_orders_by_status", "completed_value_santim",
                    "fees_santim", "answered_share", "delivery_success_share", "problems_opened",
                    "problems_open", "data_requests_open", "live_offers", "products_with_offers",
                    "offers_per_product", "fresh_price_share", "funnel",
                )
            },
            {
                "orders": orders,
                "seller_orders": len(placed),
                "seller_orders_by_status": dict(ended),
                "completed_value_santim": sum(
                    part.items - part.back for part in parts
                    if part.status == "completed" and part.completed_at and part.completed_at >= start
                ),
                "fees_santim": sum(
                    part.fee or 0 for part in parts
                    if part.fee_at and part.fee_at >= start and not part.fee_back_at
                ),
                "answered_share": _share(answered, len(placed)),
                "delivery_success_share": _share(arrived, arrived + did_not),
                "problems_opened": sum(
                    status == "disputed" and when >= start
                    for part in parts for when, status, _ in part.history
                ),
                "problems_open": sum(map(self._waits_for_staff, parts)),
                "data_requests_open": 0,  # nobody in the play asks about their data
                "live_offers": len(live),
                "products_with_offers": len(products),
                "offers_per_product": round(len(live) / len(products), 2) if products else None,
                "fresh_price_share": _share(fresh, len(live)),
                "funnel": {
                    "searches": len(searches), "zero_result_searches": searches.count(0),
                    "carts_filled": orders + carts, "orders": orders,
                },
            },
        )  # fmt: skip
        minutes = [part.answered_in for part in placed if part.answered_in is not None]
        middle = statistics.median(minutes) if minutes else None
        got = page["median_minutes_to_confirm"]
        close = (got is None) == (middle is None) and (
            middle is None or abs(float(got) - middle) <= 0.51
        )
        self._same(f"dashboard: minutes to answer, {days} days", got if not close else 0, middle if not close else 0)  # fmt: skip

    @staticmethod
    def _waits_for_staff(part: Part) -> bool:
        """A problem that staff decide: what shop and buyer do not settle, a digital product that was
        paid and did not come, and goods that the buyer has although the shop says otherwise."""
        return bool(
            (part.status == "disputed" and part.problem is not None and part.problem.stage == "staff")
            or part.report_waits
            or (part.says == "yes" and part.decided is None
                and part.status in ("delivery_failed", "returned", "cancelled", "out_for_delivery"))
        )  # fmt: skip

    def _long_on_the_road(self, code: str) -> bool:
        """The one thing that "Operations" may warn of in the play: a parcel is out for more than
        a day. Nothing else in MarkX stands still, also while Telegram is away."""
        return any(
            status == "out_for_delivery"
            and self.now - when > DAY
            and (part.arrives is None or day_of(self.now) > part.arrives)
            for part in self.book.parts
            if part.code == code
            for when, status, _ in part.history
        )

    def _staff_send(self, part: Part, now: datetime) -> bool:
        """What a partner's rider takes is sent by staff; what a shop brings or sends itself, only
        when it is late: once the time that was promised has gone by since it was packed, or
        accepted. What is made to order is not late before the day that the shop has named."""
        if part.status not in ("confirmed", "ready"):
            return False
        if part.method == "partner_courier":
            return True
        if part.method not in ("seller_rider", "transport"):
            return False
        since = part.ready_at or part.confirmed_at
        assert since is not None
        if part.ready_at is None and part.ready_by is not None:
            return day_of(now) > part.ready_by
        return self.book.waited(part.shop, since, now) > (part.hours or 0) * HOUR

    def often_wrong(self, shop: Shop) -> bool:
        """Of the orders that it handed over in the last thirty days at least three, and more than one
        in five, ended with money back or with another piece (D-189)."""
        lately = [
            part for part in self.book.parts
            if part.shop is shop and part.delivered_at and part.delivered_at > self.now - 30 * DAY
        ]  # fmt: skip
        bad = sum(
            part.problem is not None and part.problem.stage == "done"
            and (part.back > 0 or part.problem.way == "another_piece")
            for part in lately
        )  # fmt: skip
        return bad >= 3 and bad * 5 > len(lately)

    def _to_call(self, shop: Shop) -> bool:
        """Something of it is hidden for its old price, or will be within three days."""
        if self.often_wrong(shop):
            return True
        if self.questions is not None and shop.name in self.questions.shops_that_wait():
            return True  # a question waits for too long (D-172)
        if shop.away_since is not None:
            return shop.back_on is None  # it let orders pass; one that is away is left alone
        if shop.paused:
            return False
        return any(
            good.confirmed_at is not None
            and day_of(good.confirmed_at + 14 * DAY) <= day_of(self.now) + 3 * DAY
            and (not good.counted or good.free > 0)
            for good in shop.goods
        )

    # -- each shop --------------------------------------------------------------------------------

    def shop(self, shop: Shop, periods: tuple[int, ...]) -> None:
        now = self.now
        mine = [part for part in self.book.parts if part.shop is shop]
        for days in periods:
            self.performance(shop, mine, now - timedelta(days=days), days)
        page = shop.owner.browser.get(f"/seller/{shop.id}/summary")
        month = now.astimezone(ADDIS).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        sold = [part for part in mine if part.completed_at and part.completed_at >= month]
        fees = [part for part in mine if part.fee_at and part.fee_at >= month and not part.fee_back_at]  # fmt: skip
        to_pay = [
            bill for bill in self.book.bills
            if bill.shop is shop and bill.status == "sent" and bill.total > 0
        ]  # fmt: skip
        self._same(
            f"seller centre: {shop.name}",
            {
                "sales": page["sales"], "month": page["fees"]["month_santim"],
                "new": page["orders"]["new"], "to_prepare": page["orders"]["to_prepare"],
                "bills": (page["fees"]["bills_to_pay"], page["fees"]["to_pay_santim"]),
                "said": page["fees"]["said_paid"],
                "paused": page["orders_paused_since"] is not None,
            },
            {
                "sales": {"completed": len(sold), "value_santim": sum(part.items - part.back for part in sold)},
                "month": sum(part.fee or 0 for part in fees),
                "new": sum(part.status == "placed" for part in mine),
                "to_prepare": sum(part.status == "confirmed" for part in mine),
                "bills": (len(to_pay), sum(bill.left for bill in to_pay)),
                "said": sum(bill.claim is not None for bill in to_pay),
                "paused": shop.paused,
            },
        )  # fmt: skip

    def performance(self, shop: Shop, mine: list[Part], start: datetime, days: int) -> None:
        seen = shop.owner.browser.get(f"/seller/{shop.id}/performance", days=days)
        placed = [part for part in mine if part.placed_at >= start]
        moves = Counter(
            status for part in mine for when, status, _ in part.history if when >= start
        )
        ended = Counter((part.status, part.ended_by) for part in placed)
        minutes = [part.answered_in for part in placed if part.answered_in is not None]
        done = [
            part for part in mine
            if part.status == "completed" and part.completed_at and part.completed_at >= start
        ]  # fmt: skip
        shown = [one for one in self.book.reviews if one["shop"] is shop and one["shown"]]
        lately = [one["seller"] for one in shown if one["at"] >= start]
        # One buyer counts once in a shop's rating, with the newest (P-134-2).
        rated = list({one["by"]: one["seller"] for one in shown}.values())
        stale = self._lines([good for good in shop.goods if self.book.is_stale(good)])
        live = self._lines([good for good in shop.goods if not self.book.is_stale(good)])
        free: Counter[str] = Counter()
        for good in shop.goods:
            free[good.line] += good.free
        tries = moves["delivered"] + moves["delivery_failed"]
        book = {
            "orders_received": len(placed),
            "orders_confirmed": len(minutes),
            "orders_declined": ended["declined", "seller"],
            "orders_unanswered": ended["expired", "system"],
            "orders_cancelled_by_buyer": ended["cancelled", "buyer"],
            "orders_cancelled_unfulfilled": ended["cancelled", "system"],
            "confirmation_share": _share(len(minutes), len(placed)),
            "delivered": moves["delivered"],
            "delivery_failed": moves["delivery_failed"],
            "delivery_success_share": _share(moves["delivered"], tries),
            "completed": moves["completed"],
            "completed_value_santim": sum(part.items - part.back for part in done),
            "problems_reported": moves["disputed"],
            "refunded": moves["refunded"],
            "problems_settled": sum(
                part.problem is not None and part.problem.stage == "done"
                and part.problem.settled_by == "both" and part.problem.since >= start
                for part in mine
            ),
            "new_reviews": len(lately),
            "new_reviews_average": _mean(lately),
            "rating_count": len(rated),
            "rating_average": _mean(rated),
            "active_offers": len(live),
            "prices_to_confirm": len(stale) + sum(
                good.confirmed_at is not None and good.confirmed_at < self.now - 3 * DAY
                for good in live
            ),
            "low_stock_offers": sum(good.counted and free[good.line] <= 2 for good in live),
        }  # fmt: skip
        self._same(f"performance: {shop.name}, {days} days", {key: seen[key] for key in book}, book)
        middle = statistics.median(minutes) if minutes else None
        got = seen["median_minutes_to_confirm"]
        close = (got is None) == (middle is None) and (
            middle is None or abs(float(got) - middle) <= 0.51
        )
        self._same(f"performance: {shop.name}, minutes to answer", got if not close else 0, middle if not close else 0)  # fmt: skip

    def ratings(self, since: datetime) -> None:
        """What everybody reads below a product: its stars, of all that are shown; of several sizes
        together (D-209)."""
        for good in {
            r["good"].product_id: r["good"]
            for r in self.book.reviews
            if r["at"] >= since and not r["shop"].closed
        }.values():
            page = self.market.founder.browser.get(f"/catalog/products/{good.slug}/reviews")
            stars = [
                r["product"] for r in self.book.reviews
                if r["good"].product_id == good.product_id and r["shown"]
            ]  # fmt: skip
            self._same(
                f"ratings: {good.name}", (page["summary"]["count"], page["summary"]["average"]),
                (len(stars), _mean(stars)),
            )  # fmt: skip

    # -- the files for the accountant -------------------------------------------------------------

    def _file(self, kind: str, first: date, last: date) -> list[dict[str, str]]:
        answer = self.market.founder.browser.do(
            "GET", f"/admin/exports/{kind}", params={"first_day": first, "last_day": last}
        )
        return list(csv.DictReader(io.StringIO(answer.content.decode("utf-8-sig"))))

    def exports(self, first: date, last: date) -> None:
        start, end = at(first, "00:00"), at(last + DAY, "00:00")

        def inside(moment: datetime | None) -> bool:
            return moment is not None and start <= moment < end

        parts = self.book.parts
        rows = self._file("seller-orders", first, last)
        self._same_lines(
            "exports: seller-orders",
            [
                (r["order_code"], r["store"], r["status"], r["items_total_etb"], r["delivery_fee_etb"],
                 r["total_etb"], r["fee_etb"], r["paid_method"], r["fee_owed_etb"], r["given_back_etb"],
                 r["ordered"])
                for r in rows
            ],
            [
                (p.code, p.shop.slug, p.status, _birr(p.items), _birr(p.delivery), _birr(p.total),
                 "" if p.fee is None else _birr(p.fee), p.paid_method or "",
                 "" if p.fee is None else _birr(0 if p.fee_back_at else p.fee), _birr(p.back),
                 how_much([(line.pieces, line.good.unit) for line in p.lines], "en"))
                for p in parts if inside(p.placed_at)
            ],
        )  # fmt: skip
        charged = [p for p in parts if p.fee is not None and inside(p.fee_at)]
        self._same_lines(
            "exports: fees",
            [
                (r["order_code"], r["store"], r["seller_legal_name"], r["item_value_etb"],
                 r["fee_santim"], r["cap_applied"], r["fee_owed_santim"])
                for r in self._file("fees", first, last)
            ],
            [
                (p.code, p.shop.slug, p.shop.legal_name, _birr(p.items - p.back), str(p.fee),
                 "yes" if self._capped(p) else "no", str(0 if p.fee_back_at else p.fee))
                for p in charged
            ],
        )  # fmt: skip
        # What each shop owes MarkX: fees, less those taken back, less what it paid.
        owes: Counter[str] = Counter()
        new: Counter[str] = Counter()
        known: set[str] = set()
        for p in parts:
            if p.fee and p.fee_at and p.fee_at < end:
                known.add(p.shop.slug)
                owes[p.shop.slug] += p.fee
                new[p.shop.slug] += p.fee if inside(p.fee_at) else 0
                if p.fee_back_at and p.fee_back_at < end:
                    owes[p.shop.slug] -= p.fee
        payments = [paid for bill in self.book.bills for paid in bill.paid]
        for paid in payments:
            if paid.at < end:
                owes[paid.bill.shop.slug] -= paid.amount
        self._same_lines(
            "exports: seller-balances",
            [
                (r["store"], r["charged_in_period_etb"], r["balance_at_end_santim"])
                for r in self._file("seller-balances", first, last)
            ],
            [(slug, _birr(new[slug]), str(owes[slug])) for slug in known],
        )  # fmt: skip
        # Each payment for a bill, to be found in the account by its number and reference (D-175).
        self._same_lines(
            "exports: bill-payments",
            [
                (r["bill_number"], r["bill_month"], r["store"], r["method"], r["reference"],
                 r["amount_santim"], r["for_this_bill_etb"], r["too_much_etb"], r["bill_total_etb"])
                for r in self._file("bill-payments", first, last)
            ],
            [
                (p.bill.number, f"{p.bill.month:%Y-%m}", p.bill.shop.slug, p.method, p.reference,
                 str(p.amount), _birr(p.for_bill), _birr(p.over), _birr(p.bill.total))
                for p in payments if inside(p.at)
            ],
        )  # fmt: skip
        both: Counter[str] = Counter()
        fees = 0
        for r in self._file("ledger", first, last):
            both[r["direction"]] += int(r["amount_santim"])
            if r["kind"] == "commission_charge" and r["direction"] == "debit":
                fees += int(r["amount_santim"])
        self._same("exports: ledger, both sides", both["debit"], both["credit"])
        came = sum(paid.amount for paid in payments if inside(paid.at))
        back = sum(p.fee or 0 for p in parts if inside(p.fee_back_at))
        self._same(
            "exports: ledger, all of it",
            both["debit"],
            sum(p.fee or 0 for p in charged) + back + came,
        )

    def _capped(self, part: Part) -> bool:
        return not part.fee_free and (part.items - part.back) * 3 // 100 > 150_000

    def _same_lines(self, what: str, markx: Iterable[Any], book: Iterable[Any]) -> None:
        self.checked[what.split(":")[0]] += 1
        theirs, mine = Counter(markx), Counter(book)
        for line in (theirs - mine).elements():
            self.differs.append(f"{day_of(self.now)} {what}: only {BRAND} has {line}")
        for line in (mine - theirs).elements():
            self.differs.append(f"{day_of(self.now)} {what}: only the book has {line}")

    def leaks(self) -> None:
        self.checked["guard"] = self.market.guard.read
        for _, _, one in self.market.guard.leaks:
            self.differs.append(f"{day_of(self.now)} guard: {one}")
        self.market.guard.leaks.clear()


def _share(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def _mean(stars: list[int]) -> float | None:
    return round(sum(stars) / len(stars), 2) if stars else None


def _birr(cents: int) -> str:
    return f"{cents // 100}.{cents % 100:02d}"


def lines_of(differs: list[str], at_most: int = 60) -> Iterator[str]:
    yield from differs[:at_most]
    if len(differs) > at_most:
        yield f"... and {len(differs) - at_most} more"

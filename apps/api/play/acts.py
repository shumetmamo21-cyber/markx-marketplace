"""What people do with an order: each act over MarkX's own calls, and at once in the book.

After each act the page that comes back must say what the book says.
"""

from __future__ import annotations

import itertools
import re
import secrets
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import parse_qsl, urlsplit
from uuid import uuid4

from play.book import NEWS_BY_EMAIL, OTHER_ORDER_EMAILS, Book, Good, Line, Order, Part, Shop
from play.clock import day_of
from play.guard import PLACES
from play.market import Market, place_of
from play.outside import Heard
from play.people import PASSWORD, Browser, Person, Refused, refused
from play.towns import Home, Sends, Way, as_said, home_of_buyer
from play.typing import in_the_form, typed

# What is only fetched at the shop.
COUNTER = ("shop_collection",)
# With whom goods go to another town (D-180): anybody may read these.
BUSES = (
    ("Selam Bus", "0115 54 88 00"),
    ("Zemen Express", "9022"),
    ("Sky Bus", "+251 911 20 30 40"),
)
_HANDOVER = re.compile(r"^\d{4,8}$")


@dataclass
class Rider:
    """Somebody who brings parcels and has no account: a phone and the link."""

    name: str
    phone: str
    browser: Browser


def says_no_place(person: Person, ways: dict[str, str]) -> bool:
    """Every second one of those who pick everything up says so at the checkout, and then no place is
    asked for (D-187). The others have given one, as everybody had to before."""
    return set(ways.values()) == {"shop_collection"} and int(person.phone[-1]) % 2 == 1


class Acts:
    def __init__(self, market: Market) -> None:
        self.market = market
        self.book: Book = market.book
        self.world = market.world
        self.guard = market.guard
        self.numbers = itertools.count(1)
        self.looked = 0
        self.new_prices = 0
        self.riders = [self._rider(n) for n in range(12)]
        self.staff_names = (market.founder.name, market.helper.name)
        for person in market.buyers:
            self.knows(person)
        for shop in self.book.shops:
            self.knows_shop(shop)

    # -- who owns what -------------------------------------------------------------------------

    def knows(self, person: Person) -> None:
        self.guard.belongs(person.phone, f"the number of {person.name}", [person.name, *self.staff()])  # fmt: skip
        for word in PLACES:
            self.guard.belongs(
                f"{word} {person.phone[-5:]}", f"the place of {person.name}",
                [person.name, *self.staff()],
            )  # fmt: skip
        if person.email:
            self.guard.belongs(person.email, f"the address of {person.name}", [person.name])

    def staff(self) -> tuple[str, str]:
        return (self.market.founder.name, self.market.helper.name)

    def knows_shop(self, shop: Shop) -> None:
        people = [one.name for one in shop.people]
        self.guard.belongs(shop.phone, f"the number of {shop.name}", [*people, *self.staff()])
        if shop.owner.email:
            self.guard.belongs(shop.owner.email, f"the address of {shop.owner.name}", people)

    def _rider(self, number: int) -> Rider:
        name = f"Rider {number + 1:02d}"
        phone = self.market.a_phone()
        self.guard.belongs(phone, f"the number of {name}", [name, *self.staff_names_()])
        return Rider(name, phone, Browser(name, f"198.18.9.{number + 1}", self.guard))

    def staff_names_(self) -> tuple[str, str]:
        return (self.market.founder.name, self.market.helper.name)

    def _may_know_each_other(self, part: Part) -> None:
        """Once a shop has accepted, the two have each other's number, and the shop the place."""
        buyer = part.order.buyer or part.order.guest
        assert buyer is not None
        shop = [one.name for one in part.shop.people]
        self._place_also(buyer, shop)
        self.guard.now_also(part.shop.phone, [buyer.name])

    def _place_also(self, buyer: Person, names: Sequence[str]) -> None:
        self.guard.now_also(buyer.phone, names)
        for word in ("The green gate number", "Ring twice, bell"):
            self.guard.now_also(f"{word} {buyer.phone[-5:]}", names)

    # -- ordering ------------------------------------------------------------------------------

    def way_to(self, home: Home, goods: Sequence[Good], method: str) -> Way:
        """What the book says of these goods of one shop, to this buyer, by this way."""
        (one,) = {good.ways_to(home)[method] for good in goods}
        return one

    def ways_of(self, home: Home, wishes: Sequence[tuple[Good, int]], ways: dict[str, str]) -> dict[str, Way]:  # fmt: skip
        return {
            slug: self.way_to(home, [good for good, _ in wishes if good.shop.slug == slug], method)
            for slug, method in ways.items()
        }

    def _checks_the_quote(self, quote: Any, home: Home, wishes: Sequence[tuple[Good, int]], ways: dict[str, str]) -> int:  # fmt: skip
        """The sums, and of each shop the price of its delivery and the days."""
        goods = sum(good.price * pieces for good, pieces in wishes)
        mine = self.ways_of(home, wishes, ways)
        read = {
            one["store_slug"]: Way(
                one["delivery_fee_santim"], one["promised_hours"], one["to_other_town"]
            )
            for one in quote["groups"]
        }
        assert read == mine, (read, mine)
        bringing = sum(way.fee for way in mine.values())
        assert quote["items_total_santim"] == goods, (quote, goods)
        assert quote["delivery_total_santim"] == bringing, (quote, bringing)
        assert quote["grand_total_santim"] == goods + bringing
        cash = not {"transport", "digital"} & set(ways.values())
        assert quote["cash_possible"] is cash, quote
        return goods + bringing

    @staticmethod
    def as_read(quote: Any) -> list[dict[str, Any]]:
        """What the page sends back, so that nobody orders at another price or for other days."""
        return [
            {"store_slug": one["store_slug"], "fee_santim": one["delivery_fee_santim"],
             "promised_hours": one["promised_hours"]}
            for one in quote["groups"]
        ]  # fmt: skip

    def fills_cart(self, buyer: Person, wishes: Sequence[tuple[Good, int]]) -> None:
        for good, pieces in wishes:
            body: dict[str, Any] = {"quantity": pieces}
            if good.kind == "made":
                body["note"] = f"Please for {buyer.name}"
            buyer.browser.put(f"/cart/items/{good.offer_id}", body)

    def reads_what_it_may_order(self, buyer: Person, wishes: Sequence[tuple[Good, int]]) -> None:
        """Whoever wants more than five of something: the cart says whether that is too much, and the own
        number is confirmed in Telegram, before anything is typed (D-215)."""
        if all(pieces <= 5 for _, pieces in wishes) and sum(pieces for _, pieces in wishes) <= 10:
            return
        if buyer.browser.comes_back is not None:
            buyer.browser.get("/me")  # an account that has a confirmed number says so itself
        room = buyer.browser.get("/checkout/room", lang="en")
        if buyer.number_confirmed:
            assert (room["words"], room["pieces_of_product"]) == ([], None), (buyer.name, room)
            return
        if room["pieces_of_product"] is None:
            # An account that MarkX knows by an order that it took (D-183).
            assert any(one.buyer is buyer for one in self.book.orders), (buyer.name, room)
            assert room["words"] == [], (buyer.name, room)
            return
        assert room["pieces_of_product"] == 5, (buyer.name, room)
        assert room["confirm"], (buyer.name, room)
        link = buyer.browser.post("/checkout/number", {})["link"]
        mine = buyer.telegram
        buyer.telegram = mine or 7_000_000 + int(buyer.phone[-5:])
        buyer.says(text=f"/start {link.partition('start=')[2]}")
        buyer.says(
            contact={
                "phone_number": buyer.phone,
                "first_name": "Someone",
                "user_id": buyer.telegram,
            }
        )
        buyer.telegram = mine
        stands = buyer.browser.post("/checkout/number/standing", {})
        assert stands == {"state": "confirmed", "ending": buyer.phone[-4:]}, stands
        room = buyer.browser.get("/checkout/room", lang="en")
        assert (room["words"], room["pieces_of_product"]) == ([], None), (buyer.name, room)

    def _choices(self, ways: dict[str, str]) -> list[dict[str, str]]:
        return [{"store_slug": slug, "method": method} for slug, method in sorted(ways.items())]

    def order(
        self, buyer: Person, wishes: Sequence[tuple[Good, int]], methods: dict[str, str] | str, *,
        pays: str = "cash", key: str | None = None, quoted: int | None = None, cart: bool = True,
        book: bool = True, read: Any = None,
    ) -> Order:  # fmt: skip
        """Cart, "Check out", "Place order". Raises `Refused` when MarkX takes none."""
        slugs = {good.shop.slug for good, _ in wishes}
        ways = dict.fromkeys(slugs, methods) if isinstance(methods, str) else methods
        if cart:
            self.fills_cart(buyer, wishes)
            self.reads_what_it_may_order(buyer, wishes)
        digital = "digital" in ways.values()
        place: dict[str, Any] = {} if digital else {"address_id": self.market.addresses[buyer.name]}
        if says_no_place(buyer, ways):
            place = {"pick_up": {"recipient_name": buyer.name, "phone": buyer.phone}}
        body = {**place, "deliveries": self._choices(ways)}
        home = self.market.homes[buyer.name]
        if quoted is None:
            read = read or buyer.browser.post("/checkout/quote", body)
            quoted = self._checks_the_quote(read, home, wishes, ways)
        by_bus = "transport" in ways.values()
        made = buyer.browser.post(
            "/checkout",
            {
                **body, "payment_method": "telebirr" if digital or by_bus else pays,
                "expected_total_santim": quoted, **({"read": self.as_read(read)} if read else {}),
                "idempotency_key": key or secrets.token_urlsafe(18),
            },
        )  # fmt: skip
        order = self._order_of(made, home, wishes, ways, buyer=buyer)
        if book:
            self.book.placed(order)
        return order

    def _order_of(
        self, page: Any, home: Home, wishes: Sequence[tuple[Good, int]], ways: dict[str, str], *,
        buyer: Person | None = None, guest: Person | None = None, track: str = "",
    ) -> Order:  # fmt: skip
        order = Order(
            page["id"],
            page["code"],
            buyer,
            datetime.fromisoformat(page["created_at"]),
            guest=guest,
            track=track,
        )
        by_offer = {good.offer_id: (good, pieces) for good, pieces in wishes}
        goes = self.ways_of(home, wishes, ways)
        for seen in page["seller_orders"]:
            lines = []
            for item in seen["items"]:
                good, pieces = by_offer.pop(item["offer_id"])
                assert (item["quantity"], item["unit"]) == (pieces, good.unit), item
                lines.append(Line(good, pieces, good.price, item.get("buyer_note"), item["id"]))
            shop = lines[0].good.shop
            assert seen["store_slug"] == shop.slug
            way = goes[shop.slug]
            part = Part(
                seen["id"], order, shop, lines, ways[shop.slug], way.fee, hours=way.hours,
                far=way.far,
            )  # fmt: skip
            order.parts.append(part)
            self._same(part, seen, "placed")
        assert not by_offer, "something that was ordered is missing"
        assert page["grand_total_santim"] == order.total, (page["grand_total_santim"], order.total)
        return order

    def _same(self, part: Part, seen: Any, status: str | None = None) -> None:
        assert seen["status"] == (status or part.status), (part.code, seen["status"], part.status, part.way)  # fmt: skip
        assert seen["total_santim"] == part.total, (part.code, seen["total_santim"], part.total)
        assert seen["delivery_fee_santim"] == part.delivery, part.code
        if "promised_hours" in seen:  # the buyer's page
            assert seen["promised_hours"] == part.hours, (
                part.code,
                seen["promised_hours"],
                part.hours,
            )
        way = seen["shipment"]
        assert way["to_other_town"] is part.far, part.code
        if part.carrier is not None:
            named = ("courier_name", "courier_phone") if part.method == "transport" else ("rider_name", "rider_phone")  # fmt: skip
            arrives = part.arrives.isoformat() if part.arrives else None
            assert (way[named[0]], way["arrives_on"]) == (part.carrier[0], arrives), (
                part.code,
                way,
            )

    def guest(self) -> Person:
        number = next(self.numbers)
        name = f"Guest {number:03d}"
        one = Person(
            name, "am" if number % 3 else "en", self.world,
            Browser(name, f"198.19.{100 + number // 250}.{number % 250 + 1}", self.guard),
            phone=self.market.a_phone(),
        )  # fmt: skip
        one.browser.comes_back = None
        self.market.homes[name] = home_of_buyer(number)
        self.knows(one)
        return one

    def guest_orders(
        self, guest: Person, wishes: Sequence[tuple[Good, int]], method: str,
        key: str | None = None,
    ) -> Order:  # fmt: skip
        """Without an account: the place is typed, and the order's link is all there is."""
        self.fills_cart(guest, wishes)
        self.reads_what_it_may_order(guest, wishes)
        ways = {good.shop.slug: method for good, _ in wishes}
        details = place_of(self.market, guest)
        if says_no_place(guest, ways):
            details = {one: details[one] for one in ("recipient_name", "phone")}
        body = {"guest": details, "deliveries": self._choices(ways)}
        home = self.market.homes[guest.name]
        read = guest.browser.post("/checkout/guest/quote", body)
        quoted = self._checks_the_quote(read, home, wishes, ways)
        made = guest.browser.post(
            "/checkout/guest",
            {
                **body, "payment_method": "telebirr" if method == "transport" else "cash",
                "expected_total_santim": quoted, "read": self.as_read(read),
                "idempotency_key": key or secrets.token_urlsafe(18), "bot_token": "person",
            },
            params={"lang": guest.language},
        )  # fmt: skip
        track = made["tracking_path"]
        self.guard.belongs(dict(parse_qsl(urlsplit(track).query))["signature"], f"the link of {made['order_code']}", [guest.name])  # fmt: skip
        page = guest.browser.do("GET", track)
        order = self._order_of(page, home, wishes, ways, guest=guest, track=track)
        self.book.placed(order)
        return order

    def where_to_fetch(self, part: Part) -> dict[str, Any]:
        """A guest's own page says where the shop is and when it is open, once it has accepted."""
        page = self.on_the_link(part.order)
        (one,) = [each for each in page["seller_orders"] if each["id"] == part.id]
        found: dict[str, Any] = one["pick_up"]
        return found

    def says_where_it_sends(self, shop: Shop, sends: Sends, which: str) -> None:
        """The shop has put up its goods for pick-up only, and says now where it sends. It is asked
        once whether they go too; until it has answered none of them does (D-182)."""
        browser, stay = shop.owner.browser, [one for one in shop.goods if one.methods == COUNTER]
        assert stay, shop.name
        said = browser.put(f"/seller/{shop.id}/delivery", as_said(sends))
        shop.sends = sends
        assert said["pick_up_only"] == len(stay), said["pick_up_only"]
        listed = browser.get(f"/seller/{shop.id}/delivery/pick-up-only")
        assert {one["offer_id"] for one in listed} == {one.offer_id for one in stay}
        chosen = stay if which == "all" else stay[:1]
        answer = {"which": which, "offer_ids": [one.offer_id for one in chosen if which != "all"]}
        done = browser.post(f"/seller/{shop.id}/delivery/pick-up-only", answer)
        assert done["sent"] == len(chosen)
        for one in chosen:
            one.methods = ("seller_rider", *COUNTER)
        assert browser.get(f"/seller/{shop.id}/delivery")["pick_up_only"] == 0

    def on_the_link(self, order: Order, act: str = "", body: Any = None) -> Any:
        """What a guest reads and does by the order's own link."""
        assert order.guest is not None
        path, _, query = order.track.partition("?")
        return order.guest.browser.do(
            "POST" if act else "GET", path + act, params=dict(parse_qsl(query)),
            **({"json": body or {}} if act else {}),
        )  # fmt: skip

    def _address_is_taken(self, order: Order, address: str, language: str) -> bool:
        """Not while the mail server is away and MarkX knows it, and not once the day's share is
        used: the page says so, and the guest has the link."""
        try:
            self.on_the_link(order, "/keep/email", {"email": address, "language": language})
        except Refused as no:
            lately = self.world.clock.now() - timedelta(hours=3)
            letters = [there for when, _, there in self.world.passed if when > lately]
            if no.code == "email_unavailable_now" and (
                self.world.mail.away or not all(letters) or self.day_share_is_used()
            ):
                return False
            raise
        return True

    def day_share_is_used(self, of: timedelta = timedelta(days=1)) -> bool:
        """Whether so many emails with news of orders went out that others than new orders wait."""
        since = self.world.clock.now() - of
        went = [one for one in self.world.mail.heard if one.at > since]
        return sum(one.kind.startswith(NEWS_BY_EMAIL) for one in went) >= OTHER_ORDER_EMAILS

    def keeps_by_email(self, order: Order) -> None:
        guest = order.guest
        assert guest is not None
        guest.email = f"guest{guest.phone[-5:]}@people.example"
        self.guard.belongs(guest.email, f"the address of {guest.name}", [guest.name])
        if not self._address_is_taken(order, guest.email, guest.language):
            return
        guest.email_works = True
        self.book.tell([guest], "kept.link", order.parts[0])
        order.kept["email"] = self.world.clock.now()

    def types_a_wrong_address(self, order: Order) -> bool:
        """Somebody else has this mailbox, and gets the link and the news of the order (D-174)."""
        guest = order.guest
        assert guest is not None
        stranger = self.guest()
        stranger.language, stranger.email = (
            guest.language,
            f"wrong{guest.phone[-5:]}@people.example",
        )
        self.guard.belongs(
            stranger.email, f"the address of {stranger.name}", [stranger.name, guest.name]
        )
        if not self._address_is_taken(order, stranger.email, guest.language):
            return False
        order.stranger = stranger
        stranger.email_works = order.astray = True
        self.book.tell([stranger], "kept.link", order.parts[0])
        order.kept["email"] = self.world.clock.now()
        return True

    def opens_the_letter(self, order: Order) -> tuple[Callable[[], Any], Callable[[], Any]] | None:
        """What the wrong mailbox's owner can do with the last letter: open the order, and say "This
        is not mine". They see the order now, with the code for the door. None: no letter came yet."""
        stranger, part = order.stranger, order.parts[0]
        assert stranger is not None
        letters = [one for one in self.world.mail.heard if one.to == stranger.email]
        if not letters:
            return None
        link = urlsplit(next(one for one in letters[-1].links if "/track/" in one))
        token = next(one.split("#")[1] for one in letters[-1].links if "#n." in one)
        path = f"/track/{link.path.rsplit('/', 1)[1]}"

        def opens() -> Any:
            return stranger.browser.do("GET", path, params=dict(parse_qsl(link.query)))

        def not_mine() -> Any:
            return stranger.browser.post("/guest-orders/emails", {"token": token})

        old = self.code_of(part)
        for shown in (old, part.shop.phone):  # until the link ends, and nothing of the place
            self.guard.now_also(shown, [stranger.name])
        assert opens()["seller_orders"][0]["handover_code"] == old
        return opens, not_mine

    def link_has_ended(self, order: Order, opens: Callable[[], Any], old: str) -> None:
        """The letter opens nothing any more; the guest's own link does, with a new code."""
        refused(opens, "tracking_link_invalid")
        assert self.code_of(order.parts[0]) != old, "the code is still the old one"

    def corrects_address(self, order: Order) -> None:
        """Also while no email goes out: the first link ends now, and the email comes later."""
        self.book.address_was_wrong(order)
        self.keeps_by_email(order)
        assert "email" in order.kept, "the address was not corrected"

    def keeps_in_telegram(self, order: Order) -> None:
        guest = order.guest
        assert guest is not None
        if self.world.telegram.away:
            self.keeps_by_email(order)
            return
        guest.telegram = 5_000_000 + int(guest.phone[-5:])
        link = self.on_the_link(order, "")
        kept = self._keep_state(order)
        payload = dict(parse_qsl(urlsplit(kept["telegram_link"]).query))["start"]
        said = guest.says(text=f"/start {payload}")
        assert order.code in str(said.get("text")), said
        guest.telegram_works = True
        order.kept["telegram"] = self.world.clock.now()
        assert link["code"] == order.code

    def _keep_state(self, order: Order) -> Any:
        assert order.guest is not None
        path, _, query = order.track.partition("?")
        return order.guest.browser.do("GET", f"{path}/keep", params=dict(parse_qsl(query)))

    # -- the shop ------------------------------------------------------------------------------

    def _shop(self, part: Part, step: str, body: Any = None, *, person: Person | None = None) -> Any:  # fmt: skip
        who = person or part.shop.owner
        return who.browser.post(f"/seller/{part.shop.id}/orders/{part.id}/{step}", body)

    def _bot(self, part: Part, verb: str, *, again: bool = False) -> dict[str, Any]:
        """The same by a button in Telegram. `again`: Telegram delivers the press twice."""
        update = secrets.randbelow(10**9) + 10**9
        button = next(b for b in self._buttons(part, verb))
        said = part.shop.owner.presses(button, update_id=update)
        if again:
            twice = part.shop.owner.presses(button, update_id=update)
            assert twice.get("text"), "a press that came twice is answered with how it stands"
        return said

    def _buttons(self, part: Part, verb: str) -> list[str]:
        """The buttons that the bot showed this shop, or shows it on "/orders"."""
        found = [
            button
            for heard in self.world.telegram.heard
            if heard.to == str(part.shop.owner.telegram)
            for button in heard.buttons
            if button.startswith(f"{verb}:") and part.id.replace("-", "") in button.replace("-", "")
        ]
        if not found:
            opened = part.shop.owner.presses(f"o:{part.id.replace(chr(45), '')}")
            rows = (opened.get("reply_markup") or {}).get("inline_keyboard") or []
            found = [
                b["callback_data"]
                for row in rows
                for b in row
                if b.get("callback_data", "").startswith(f"{verb}:")
            ]
        assert found, (verb, part.code, part.status)
        return found

    def by_bot(self, part: Part) -> bool:
        """Whoever has Telegram answers there, most of the time."""
        return (
            part.shop.owner.telegram_works
            and not self.world.telegram.away
            and int(part.id[-1], 16) % 4 != 0
        )

    def accepts(self, part: Part, *, ready_by: date | None = None, again: bool = False) -> None:
        self._may_know_each_other(part)
        if (ready_by is None and not part.digital and self.by_bot(part)) or (
            again and not self.world.telegram.away
        ):
            self._bot(part, "a", again=again)
        else:
            body = {"ready_by": ready_by.isoformat()} if ready_by else None
            self._same(part, self._shop(part, "confirm", body), "confirmed")
        self.book.confirmed(part, ready_by=ready_by)
        self.looks(part)

    def declines(self, part: Part) -> None:
        if self.by_bot(part):
            asked = self._bot(part, "d")
            rows = asked["reply_markup"]["inline_keyboard"]
            part.shop.owner.presses(rows[0][0]["callback_data"])
        else:
            self._shop(part, "decline", {"reason": "It is sold out"})
        self.book.declined(part)
        self.looks(part)

    def packs(self, part: Part) -> None:
        if self.by_bot(part):
            self._bot(part, "r")
        else:
            self._shop(part, "ready")
        self.book.packed(part)
        self.looks(part)
        self.code_of(part)

    def code_of(self, part: Part) -> str:
        """The code for the door, which only the buyer sees."""
        buyer = part.order.buyer or part.order.guest
        assert buyer is not None
        code = str(self.page(part)["handover_code"])
        assert _HANDOVER.match(code), code
        self.guard.belongs(code, f"the code of {part.code}", [buyer.name])
        return code

    def _named(self, part: Part, rider: Rider | None) -> dict[str, str]:
        if rider is None:
            return {}
        buyer = part.order.buyer or part.order.guest
        assert buyer is not None
        self.guard.now_also(rider.phone, [buyer.name, *(p.name for p in part.shop.people)])
        self._place_also(buyer, [rider.name])
        self.guard.now_also(part.shop.phone, [rider.name])
        return {"rider_name": rider.name, "rider_phone": rider.phone}

    def sends_away(self, part: Part, arrives: date, rider: Rider | None = None) -> None:
        """To another town, or by bus: with whom, a number to call, and the day (D-180)."""
        assert part.says_the_day, part.code
        refused(lambda: self._shop(part, "dispatch"), "way_details_missing")
        if part.method == "transport":
            part.carrier = BUSES[len(self.book.parts) % len(BUSES)]
            named = {"courier_name": part.carrier[0], "courier_phone": part.carrier[1]}
        else:
            assert rider is not None
            named = self._named(part, rider)
            part.carrier = (rider.name, rider.phone)
        self._shop(part, "dispatch", {**named, "arrives_on": arrives.isoformat()})
        part.arrives = arrives
        self.book.sent(part)
        self.looks(part)
        seen = self.page(part)
        if part.method == "transport":
            # Nobody gets a link for a bus; the buyer reads now where to pay once it is there.
            refused(lambda: self._shop(part, "rider-link"), "order_not_on_its_way")
            assert seen["pay_to"] is not None, part.code
        else:
            assert seen["pay_to"] is None, part.code

    def sends(self, part: Part, rider: Rider | None = None) -> None:
        if rider is None and self.by_bot(part):
            self._bot(part, "x")
        else:
            self._shop(part, "dispatch", self._named(part, rider))
        self.book.sent(part)
        self.looks(part)

    def sends_same_rider(self, part: Part, rider: Rider) -> None:
        if self.world.telegram.away:
            self._shop(part, "dispatch", self._named(part, rider))
        else:
            self._bot(part, "y")
        self.book.sent(part)
        self.looks(part)

    def staff_send(self, part: Part, rider: Rider) -> None:
        self.market.helper.browser.post(
            f"/admin/orders/seller-orders/{part.id}/dispatch", self._named(part, rider)
        )
        self.book.sent(part, "staff")
        self.looks(part)

    def types_code(self, part: Part) -> None:
        """The shop, at its counter or at the door."""
        self._shop(part, "handover", {"code": self.code_of(part)})
        self.book.handed_over(part)
        self.looks(part)

    def types_wrong_code(self, part: Part) -> str:
        right = self.code_of(part)
        wrong = f"{(int(right) + 1) % 10 ** len(right):0{len(right)}d}"
        try:
            self._shop(part, "handover", {"code": wrong})
        except Refused as no:
            return no.code
        raise AssertionError("a wrong code was taken")

    def could_not_deliver(self, part: Part) -> None:
        self._shop(part, "delivery-failed", {"reason": "Nobody opened"})
        self.book.failed(part)
        self.looks(part)

    def takes_back(self, part: Part) -> None:
        self._shop(part, "return", {"reason": "Back on the shelf"})
        self.book.returned(part)
        self.looks(part)

    def writes_payment(self, part: Part, method: str = "cash", keys: bool = True) -> None:
        body: dict[str, Any] = {"method": method}
        if part.digital:
            body["digital_keys"] = {
                line.item_id: self._a_key(part) for line in part.lines if line.good.kind == "key"
            }
        self._shop(part, "payment", body)
        if part.digital:
            # Its payment is what hands it over.
            now = self.world.clock.now()
            part.history.append((now, "ready", "seller"))
            part.ready_at = now
            part.status = "delivered"
            part.delivered_at = now
            part.history.append((now, "delivered", "seller"))
            part.says_paid = part.report_waits = False
        self.book.paid(part, method)
        self.book.over(part, "order.rider_handed_over_for_seller", "order.digital_paid_for_seller")
        self.looks(part)

    def _a_key(self, part: Part) -> str:
        key = "KEY-" + secrets.token_hex(6).upper()
        assert part.order.buyer is not None
        self.guard.belongs(
            key, f"the licence of {part.code}",
            [part.order.buyer.name, *(p.name for p in part.shop.people)],
        )  # fmt: skip
        return key

    # -- the rider -----------------------------------------------------------------------------

    def link_for_rider(self, part: Part, rider: Rider, *, by_staff: bool = False) -> str:
        """The link that the shop, or staff, pass on to whoever carries it."""
        made = (
            self.market.helper.browser.post(f"/admin/orders/seller-orders/{part.id}/rider-link")
            if by_staff
            else part.shop.owner.browser.get(f"/seller/{part.shop.id}/orders/{part.id}/rider-link")
        )
        token = made["url"].split("#")[1]
        self.guard.belongs(
            token, f"the rider's link of {part.code}",
            [rider.name, *self.staff(), *(p.name for p in part.shop.people)],
        )  # fmt: skip
        return str(token)

    def rider_looks(self, part: Part, rider: Rider, token: str) -> Any:
        seen = rider.browser.post("/rider/look", {"token": token})
        delivery = seen["delivery"]
        assert seen["order_code"] == part.code
        # What the rider takes at the door is what the book says, to the cent.
        due = 0 if part.paid_at else part.total
        assert delivery["to_pay_santim"] == due, (delivery["to_pay_santim"], due)
        assert sum(i["quantity"] for i in delivery["items"]) == sum(x.pieces for x in part.lines)
        return seen

    def rider_hands_over(self, part: Part, rider: Rider, token: str) -> None:
        self.rider_looks(part, rider, token)
        rider.browser.post(
            "/rider/handed-over",
            {"token": token, "code": self.code_of(part), "press": str(uuid4())},
        )
        self.book.handed_over(part, "rider")
        self.looks(part)

    def rider_could_not(self, part: Part, rider: Rider, token: str) -> None:
        self.rider_looks(part, rider, token)
        rider.browser.post("/rider/did-not-work", {"token": token, "reason": "rider_nobody_there"})
        self.book.failed(part, "rider")
        self.looks(part)

    # -- the buyer -----------------------------------------------------------------------------

    def page(self, part: Part) -> Any:
        """The buyer's own page of this part."""
        order = part.order
        if order.buyer is not None:
            seen = order.buyer.browser.get(f"/me/orders/{order.id}")
        else:
            seen = self.on_the_link(order)
        return next(one for one in seen["seller_orders"] if one["id"] == part.id)

    def looks(self, part: Part) -> None:
        """The buyer's page or the shop's page says what the book says: now the one and now the
        other. At the end of the day both are read."""
        self.looked += 1
        if self.looked % 2:
            self._same(part, self.page(part))
        else:
            shop = part.shop.owner.browser.get(f"/seller/{part.shop.id}/orders/{part.id}")
            self._same(part, shop)

    def _buyer(self, part: Part, step: str, body: Any = None) -> Any:
        buyer = part.order.buyer
        assert buyer is not None
        return buyer.browser.post(f"/me/orders/{part.order.id}/seller-orders/{part.id}/{step}", body)  # fmt: skip

    def cancels(self, part: Part) -> None:
        if part.order.buyer is not None:
            self._buyer(part, "cancel")
        else:
            self.on_the_link(part.order, f"/seller-orders/{part.id}/cancel")
        self.book.cancelled(part)
        self.looks(part)

    def may_not_cancel(self, part: Part) -> None:
        """What is packed and still in time stays (D-184)."""
        refused(lambda: self._buyer(part, "cancel"), "order_cannot_be_cancelled")

    def is_happy(self, part: Part) -> None:
        """ "I have it, and it is right"."""
        self._buyer(part, "confirm-received")
        self.book.completed(part, "buyer")
        self.looks(part)

    def says_whether_it_came(self, part: Part, came: bool) -> None:
        if part.order.buyer is not None:
            self._buyer(part, "received", {"got_it": came})
        else:
            self.on_the_link(part.order, f"/seller-orders/{part.id}/received", {"got_it": came})
        self.book.over(part, "order.did_you_get_it")
        first = came and part.says != "yes"
        part.says = "yes" if came else "no"
        if first:
            self.book.tell_shop(part, "order.received_after_all_for_seller")

    def _of_problem(self, part: Part, step: str, body: Any) -> None:
        """What a buyer does with a problem, on their page or by the order's link."""
        if part.order.buyer is not None:
            self._buyer(part, f"problem{step}", body)
        else:
            self.on_the_link(part.order, f"/seller-orders/{part.id}/problem{step}", body)

    def reports_problem(self, part: Part, kind: str = "damaged", *, wish: str = "unknown", pieces: int | None = None) -> None:  # fmt: skip
        """`pieces`: so many of the first thing are wrong; left out: everything."""
        wrong = {line.item_id: line.pieces for line in part.lines}
        if pieces is not None:
            wrong = {part.lines[0].item_id: min(pieces, part.lines[0].pieces)}
        self._of_problem(
            part, "",
            {"problem_type": kind, "description": "It is not as it should be.", "wish": wish,
             **({"goods": wrong} if pieces is not None else {})},
        )  # fmt: skip
        self.book.reported(part, wrong, staff_decide=kind in ("suspected_fake", "not_received"))
        self.looks(part)

    def shop_offers(self, part: Part, way: str, *, amount: int = 0, goods_back: bool = False) -> None:  # fmt: skip
        """Another piece, a part of the money, all of it, or "I do not agree"."""
        instead = self.another_size(part) if way == "another_piece" else {}
        sizes = {line.item_id: instead.get(line.item_id, line.good).offer_id for line in part.lines if line.good.size}  # fmt: skip
        assert part.problem is not None
        sizes = {one: offer for one, offer in sizes.items() if one in part.problem.wrong}
        self._shop(
            part, "problem/answer",
            {"way": way, "amount_santim": in_the_form(amount) if amount else None,
             "goods_back": goods_back,
             "reason": "It was whole when we gave it." if way == "none" else None,
             **({"sizes": sizes} if way == "another_piece" and sizes else {})},
        )  # fmt: skip
        self.book.offered(part, way, amount, goods_back, instead)
        self.looks(part)

    def another_size(self, part: Part) -> dict[str, Good]:
        """What does not fit is changed for another size where one is there (D-209): the one of which
        most are left."""
        assert part.problem is not None
        out: dict[str, Good] = {}
        for line in part.lines:
            pieces = part.problem.wrong.get(line.item_id, 0)
            others = [
                good for good in part.shop.goods
                if line.good.size and good.line == line.good.line and good is not line.good
                and good.free >= pieces > 0
            ]  # fmt: skip
            if others:
                out[line.item_id] = max(others, key=lambda good: (good.free, good.size))
        return out

    def another_piece_is_there(self, part: Part) -> bool:
        assert part.problem is not None
        others = self.another_size(part)
        return all(
            line.item_id in others or line.good.free >= part.problem.wrong[line.item_id]
            for line in part.lines
            if line.good.counted and line.item_id in part.problem.wrong
        )

    def answers_offer(self, part: Part, yes: bool) -> None:
        assert part.problem is not None
        self._of_problem(part, "/answer", {"yes": yes, "offer_number": part.problem.number})
        (self.book.says_yes if yes else self.book.says_no)(part)
        self.looks(part)

    def shop_did_it(self, part: Part) -> None:
        """ "I have paid it back", or "the other piece is there"."""
        assert part.problem is not None
        keys = {}
        if part.problem.way == "another_piece":
            keys = {x.item_id: self._a_key(part) for x in part.lines if x.good.kind == "key"}
        self._shop(part, "problem/done", {"digital_keys": keys})
        self.book.says_done(part)
        self.looks(part)
        if keys:
            bought = self.page(part)["items"]
            got = {one["id"]: one["digital_key"] for one in bought if one["id"] in keys}
            assert got == keys, "the buyer does not have the new key"

    def says_it_is_there(self, part: Part, yes: bool) -> None:
        self._of_problem(part, "/done", {"yes": yes})
        if yes:
            self.book.problem_ends(part, "buyer")
        else:
            self.book.not_there(part)
        self.looks(part)

    def goods_are_good(self, part: Part) -> None:
        """The goods came back, and the shop puts them on its shelf again; of another piece the first
        one alone (D-185)."""
        assert part.problem is not None
        other = part.problem.way == "another_piece"
        ids = [
            line.item_id for line in part.lines if not other or line.item_id in part.problem.wrong
        ]
        self._shop(part, "problem/goods-good", {"order_item_ids": ids})
        self.book.goods_are_good(part)

    def shop_answers_problem(self, part: Part) -> None:
        self._shop(part, "problem/reply", {"body": "We are sorry. We look at it."})
        self.book.tell_buyer(part, "order.problem_seller_replied", "disputed")

    def buyer_adds_to_problem(self, part: Part) -> None:
        self._of_problem(part, "/messages", {"body": "Here is one thing more."})
        self.book.tell_shop(part, "order.problem_buyer_added", "disputed")

    def says_paid(self, part: Part, reference: str | None = None) -> None:
        self._buyer(
            part, "paid",
            {"method": "telebirr", "reference": reference or secrets.token_hex(5).upper()},
        )  # fmt: skip
        part.says_paid = True
        self.book.over(part, "order.digital_confirmed", "order.digital_not_received")
        self.book.tell_shop(part, "order.digital_paid_for_seller", "confirmed")

    def did_not_get_money(self, part: Part) -> None:
        seen = part.shop.owner.browser.get(f"/seller/{part.shop.id}/orders/{part.id}")
        claim = seen["digital_payment"]["claims"][-1]["id"]
        self._shop(part, "payment-not-received", {"claim_id": claim})
        self.book.over(part, "order.digital_paid_for_seller")
        self.book.tell_buyer(part, "order.digital_not_received", "confirmed")

    def asks_for_help(self, part: Part) -> None:
        self._buyer(part, "payment-problem", {"description": "I paid and hear nothing."})
        part.report_waits = True
        self.book.tell_buyer(part, "order.problem_reported", "confirmed")
        self.book.tell_shop(part, "order.digital_problem_for_seller", "confirmed")

    def shop_ends_unpaid(self, part: Part) -> None:
        self._shop(part, "end-unpaid")
        self.book.moved(part, "cancelled", "seller")
        part.says_paid = False
        self.book.tell_buyer(part, "order.digital_ended_unpaid")
        self.looks(part)

    def opens_what_was_bought(self, part: Part) -> None:
        """The file, the link or the key is there, for its buyer alone."""
        seen = self.page(part)
        for item, line in zip(seen["items"], part.lines, strict=True):
            if line.good.kind == "key":
                assert item["digital_key"].startswith("KEY-"), item
            else:
                buyer = part.order.buyer
                assert buyer is not None
                link = buyer.browser.post(f"/me/orders/{part.order.id}/items/{item['id']}/download-link")  # fmt: skip
                assert link["url"], item

    def rates(self, part: Part, product: int, shop: int) -> None:
        buyer = part.order.buyer
        assert buyer is not None
        now = self.world.clock.now()
        for line in part.lines:
            # The fourth of one buyer about one shop in thirty days waits for staff.
            before = [
                one for one in self.book.reviews
                if one["by"] == buyer.name and one["shop"] is part.shop
                and one["at"] > now - timedelta(days=30)
            ]  # fmt: skip
            seen = buyer.browser.post(
                f"/me/orders/{part.order.id}/items/{line.item_id}/review",
                {"product_rating": product, "seller_rating": shop, "body": ""},
            )
            assert (seen["status"] == "published") == (len(before) < 3), (seen, len(before))
            self.book.reviews.append(
                {
                    "id": seen["id"], "good": line.good, "shop": part.shop, "product": product,
                    "seller": shop, "shown": seen["status"] == "published",
                    "at": self.world.clock.now(), "by": buyer.name,
                }
            )  # fmt: skip

    def writes(self, part: Part, who: str) -> None:
        """The conversation about an order (D-134)."""
        body = {"body": "Where shall we meet?", "idempotency_key": secrets.token_urlsafe(12)}
        if who == "staff":
            self.market.helper.browser.post(f"/admin/orders/seller-orders/{part.id}/conversation", body)  # fmt: skip
            self.book.tell_buyer(part, "order.talk")
            self.book.tell_shop(part, "order.talk_for_seller")
        elif who == "shop":
            self._shop(part, "conversation", body)
            self.book.tell_buyer(part, "order.talk")
        else:
            if part.order.buyer is not None:
                self._buyer(part, "conversation", body)
            else:
                self.on_the_link(part.order, f"/seller-orders/{part.id}/conversation", body)
            self.book.tell_shop(part, "order.talk_for_seller")

    # -- MarkX's staff -------------------------------------------------------------------------

    def _staff(self, part: Part, step: str, body: Any = None) -> Any:
        return self.market.helper.browser.post(f"/admin/orders/seller-orders/{part.id}/{step}", body)  # fmt: skip

    def confirms_by_phone(self, part: Part) -> None:
        """The buyer cannot show the code. Staff call, and write down whom they reached (D-183)."""
        buyer = part.order.buyer or part.order.guest
        assert buyer is not None
        self.market.helper.browser.post(
            f"/admin/orders/seller-orders/{part.id}/confirm-by-phone",
            {"reached": buyer.name, "phone": buyer.phone, "password": PASSWORD},
        )
        self.book.confirmed_by_phone(part)
        self.looks(part)

    def decides_delivered(self, part: Part, delivered: bool) -> None:
        self._staff(part, "decide-received", {"delivered": delivered, "reason": "We asked both."})
        part.decided = "delivered" if delivered else "not_delivered"
        if delivered and part.status in ("delivery_failed", "out_for_delivery"):
            now = self.world.clock.now()
            if part.status == "delivery_failed":
                part.history.append((now, "out_for_delivery", "staff"))
            part.status = "delivered"
            part.delivered_at = now
            part.history.append((now, "delivered", "staff"))
        elif delivered:
            # It stays as the shop called it, and is charged like any other sale.
            self.book._charge(part, self.world.clock.now())
        which = "delivered" if delivered else "not_delivered"
        self.book.tell_buyer(part, f"order.decided_{which}")
        self.book.tell_shop(part, f"order.decided_{which}_for_seller")
        self.looks(part)

    def decides_problem(
        self, part: Part, *, money_back: bool, goods_back: bool = False, a_part: int = 0,
        another: bool = False, happened: bool = True,
    ) -> None:  # fmt: skip
        way = "another_piece" if another else "part_back" if a_part else "all_back"
        named = {"all_back": "seller_refunded"}.get(way, way)
        self._staff(
            part, "resolve-problem",
            {
                "decision": named if money_back or a_part or another else "no_action",
                "goods_returned": goods_back, "reason": "We looked at what both of you wrote.",
                "amount_santim": in_the_form(a_part) if a_part else None, "happened": happened,
            },
        )  # fmt: skip
        if not (money_back or a_part or another):
            self.book._hold(part, None)
            # What had been agreed before does not hold any more.
            self.book._step(part, "done").settled_by = None
            self.book.completed(part, "staff")
            told = "dispute.decided"
        elif happened:
            assert part.problem is not None
            self.book._hold(part, way)
            part.problem.amount, part.problem.goods_back = a_part, goods_back
            # Also where the two had agreed, and it did not happen.
            part.problem.settled_by = "staff"
            self.book.problem_ends(part, "staff", news=False)
            told = "order.refunded" if way == "all_back" else "dispute.decided"
        else:
            self.book.staff_decided(part, way, a_part, goods_back)
            self.looks(part)
            return
        self.book.tell_buyer(part, told)
        self.book.tell_shop(part, f"{told}_for_seller")
        self.looks(part)

    def new_code(self, part: Part) -> None:
        self._staff(part, "reissue-code", {"reason": "Too many wrong codes"})
        self.book.tell_buyer(
            part, "order.handover_code_reissued", "ready", "out_for_delivery", "delivery_failed"
        )

    def looks_at_report(self, part: Part) -> None:
        self._staff(part, "look-at-report")
        part.report_waits = False

    def ends_reported(self, part: Part) -> None:
        self._staff(part, "end-reported", {"reason": "Nothing was paid."})
        self.book.moved(part, "cancelled", "staff")
        part.says_paid = part.report_waits = False
        self.book.tell_buyer(part, "order.ended_by_staff")
        self.book.tell_shop(part, "order.ended_by_staff_for_seller")
        self.looks(part)

    def takes_fee_back(self, part: Part) -> None:
        self.market.founder.browser.post(
            f"/admin/seller-orders/{part.id}/fee-reversal",
            {"reason": "refunded", "note": "The shop gave the money back later."},
        )
        part.fee_back_at = self.world.clock.now()

    # -- prices and pieces ---------------------------------------------------------------------

    @contextmanager
    def asks_more(self, shop: Shop, *, by: int, days: int) -> Iterator[None]:
        """For a while the shop asks more for the way to other towns, and needs longer (D-180)."""
        before, usual = shop.sends, shop.sends.others
        single = {
            name: there and (there[0] + by, there[1] + days)
            for name, there in before.single.items()
        }
        more = usual and replace(usual, fee=usual.fee + by, days=usual.days + days)
        for now in (replace(before, others=more, single=single), before):
            shop.owner.browser.put(f"/seller/{shop.id}/delivery", as_said(now))
            shop.sends = now
            if now is not before:
                yield

    def new_price(self, good: Good, price: int) -> None:
        owner = good.shop.owner
        self.new_prices += 1
        several = [one for one in good.shop.goods if good.size and one.line == good.line]
        if good.own_price:
            # One size has a price of its own (D-209): the page of the product keeps all of them.
            owner.browser.put(
                f"/seller/{good.shop.id}/listings/{good.product_id}/choices",
                {
                    "differs_in": [{"kind": "size"}],
                    "choices": [
                        {"words": [one.size],
                         "price_santim": in_the_form(price if one is good else one.price, price=True)
                         if one.own_price else None}
                        for one in several
                    ],
                },
            )  # fmt: skip
        elif owner.telegram_works and not self.world.telegram.away and self.new_prices % 2:
            # In the bot, as people write an amount (D-189).
            ref = good.offer_id.replace("-", "")[-6:]
            said = owner.says(text=f"/price {ref} {typed(price, price=True)}")
            assert said["text"].startswith("✅"), said
        else:
            owner.browser.patch(
                f"/seller/{good.shop.id}/offers/{good.offer_id}",
                {"price_santim": in_the_form(price, price=True)},
            )
        for one in several or [good]:
            # The price of all: a size with one of its own keeps it, and is confirmed with them.
            if one is good or not (one.own_price or good.own_price):
                one.price = price
            one.confirmed_at = self.world.clock.now()

    def counts(self, good: Good, there: int, *, in_the_bot: bool = False) -> None:
        """The shop counts what lies there and writes the number down (D-185)."""
        self.book.follow_the_pieces()
        path, body = f"/seller/{good.shop.id}/offers/{good.offer_id}/stock", {"on_hand": there}
        if good.size:  # all sizes stand on one page (D-209)
            path = f"/seller/{good.shop.id}/listings/{good.product_id}/counts"
            body = {"counts": [{"offer_id": good.offer_id, "on_hand": there}]}  # type: ignore[dict-item]
        kept = self.book.kept_in_the_shop(good)
        if there < sum(kept.values()):
            named = refused(
                lambda: good.shop.owner.browser.put(path, body),
                "stock_below_reserved",
            ).details["orders"]
            assert {one["order_code"]: one["pieces"] for one in named} == kept, (named, kept)
            return
        if in_the_bot and good.size and abs(there - good.shelf) in (1, 2):
            press = f"z{'m' if there > good.shelf else 'l'}:{good.offer_id.replace('-', '')}"
            for _ in range(abs(there - good.shelf)):
                said = good.shop.owner.presses(press)
            assert any(f"{good.size}{sign} {there}" in said["text"] for sign in (":", "፦")), said
        elif in_the_bot and good.size:
            ref = good.offer_id.replace("-", "")[-6:]
            said = good.shop.owner.says(text=f"/stock {ref} {good.size}={there}")
            assert said["text"].startswith("✅"), said
        elif in_the_bot:
            ref = good.offer_id.replace("-", "")[-6:]
            said = good.shop.owner.says(text=f"/stock {ref} {there}")
            assert str(there) in said["text"], said
        else:
            good.shop.owner.browser.put(path, body)
        good.on_hand += there - good.shelf
        good.shelf = there

    def confirms_prices(self, shop: Shop) -> None:
        if shop.owner.telegram_works and not self.world.telegram.away and int(shop.tin) % 2:
            shop.owner.says(text="/checkin")
        else:
            shop.owner.browser.post(f"/seller/{shop.id}/offers/check-in")
        now = self.world.clock.now()
        for good in shop.goods:
            good.confirmed_at = now

    def ready_day(self, part: Part) -> date:
        days = max(line.good.days for line in part.lines)
        return day_of(self.world.clock.now()) + timedelta(days=days)

    def heard_by(self, person: Person) -> list[Heard]:
        return [
            one
            for one in [*self.world.telegram.heard, *self.world.mail.heard]
            if one.to in (str(person.telegram), person.email)
        ]

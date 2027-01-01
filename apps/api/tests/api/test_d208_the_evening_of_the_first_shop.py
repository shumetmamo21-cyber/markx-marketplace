"""The evening on which the first real shop shows its goods to its customers (D-208), played.

Within one hour 1,000 people come from ten addresses of one phone company, 300 of them from one. 150
sign in or make an account, 100 order at the same shop, most of them without an account, and 40 want
the same product, of which there are 60. Nobody of the shop answers in that hour, so every order
stays open. Nobody may be refused because of the others.

On the code before D-208 this test names every wall that an honest person met.
"""

from __future__ import annotations

from collections import Counter
from random import Random
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import User
from markx.core import security
from markx.notifications.models import Outbox
from markx.orders.models import Order, SellerOrder
from tests import telegram_play as telegram
from tests.api.test_d108_guest_checkout import _split
from tests.api.test_d190_signing_in_stays_quick import PASSWORD, _account
from tests.api.test_d203_news_on_every_phone import Browser
from tests.bazaar import Bazaar, assert_stock_is_consistent, stock
from tests.conftest import ApiClient
from tests.factories import address_body, new_idempotency_key

PEOPLE, AT_ONE_ADDRESS, ADDRESSES = 1_000, 300, 10
WANTED, PIECES = 40, 60
RIDER = [{"store_slug": "alpha", "method": "seller_rider"}]


class Evening:
    """What each of them does, and who was refused, by what they did and the rule that refused."""

    def __init__(self, db: DbSession, bazaar: Bazaar) -> None:
        self.db, self.bazaar = db, bazaar
        self.walls: Counter[str] = Counter()
        self.orders: list[tuple[str, int]] = []
        self.kept_password = security.hash_password(PASSWORD)

    def asked(self, what: str, answer: Any, *fine: int) -> Any | None:
        """The answer, where it was not refused. `fine`: refusals that are the person's own."""
        if answer.status_code < 400 or answer.status_code in fine:
            return answer
        error = answer.json()["error"]
        kind = (error.get("details") or {}).get("limit_kind")
        self.walls[f"{what}: {error['code']}{f' ({kind})' if kind else ''}"] += 1
        return None

    # -- the ways in ---------------------------------------------------------------------------

    def new_account(self, browser: ApiClient, n: int) -> bool:
        body = {
            "name": f"Person {n}", "email": f"new{n}@example.com", "password": PASSWORD,
            "language": "am",
        }  # fmt: skip
        return bool(self.asked("a new account", browser.post("/auth/email/register", json=body)))

    def old_account(self, browser: ApiClient, n: int) -> bool:
        _account(self.db, f"old{n}@example.com", self.kept_password)
        mail = f"old{n}@example.com"
        if n % 2:  # every second one mistypes the password first
            wrong = {"email": mail, "password": f"{PASSWORD} no"}
            self.asked("a wrong password", browser.post("/auth/email/sign-in", json=wrong), 401)
        if n % 4 == 1:  # and asks for a link to a new one
            forgot = {"email": mail, "language": "am"}
            self.asked("forgot password", browser.post("/auth/email/forgot", json=forgot))
        right = {"email": mail, "password": PASSWORD}
        return bool(self.asked("signing in", browser.post("/auth/email/sign-in", json=right)))

    def with_telegram(self, browser: ApiClient, n: int) -> bool:
        begun = self.asked(
            "signing in with Telegram",
            browser.post("/auth/telegram/sign-in", json={"language": "am"}),
        )
        if begun is None:
            return False
        telegram.open_link(begun.json()["link"].split("start=")[1], 600_000_000 + n)
        shown = telegram.share_phone(600_000_000 + n, f"+2519330{n:05d}")
        telegram.type_code(browser, shown)
        return bool(self.asked("a new account", browser.post("/auth/telegram/sign-in/create")))

    # -- what they do there ----------------------------------------------------------------------

    def look_around(self, browser: ApiClient) -> None:
        for path in ("/search?q=tecno", "/search/suggest?q=te", "/search/suggest?q=tec"):
            self.asked("looking", browser.get(path))

    def order(self, browser: ApiClient, n: int, offer: str, pieces: int, guest: bool) -> None:
        put = browser.put(f"/cart/items/{offer}", json={"quantity": pieces})
        if self.asked("the cart", put) is None:
            return
        place = address_body(self.bazaar.area_id, phone=f"09440{n:05d}", recipient_name=f"P {n}")
        where: dict[str, Any]
        if guest:
            where, at = {"guest": place}, "/checkout/guest"
        else:
            made = browser.post("/me/addresses", json=place)
            where, at = {"address_id": made.json()["id"]}, "/checkout"
        body = {**where, "deliveries": RIDER}
        quote = self.asked("the review", browser.post(f"{at}/quote", json=body))
        if quote is None:
            return
        body |= {
            "payment_method": "cash", "expected_total_santim": quote.json()["grand_total_santim"],
            "idempotency_key": new_idempotency_key(), **({"bot_token": "solved"} if guest else {}),
        }  # fmt: skip
        placed = self.asked(
            f"an order {'without' if guest else 'with'} an account", browser.post(at, json=body)
        )
        if placed is None:
            return
        self.orders.append((offer, pieces))
        if guest:
            self._afterwards(browser, n, placed.json()["tracking_path"], offer, pieces)

    def _afterwards(
        self, browser: ApiClient, n: int, path: str, offer: str, pieces: int
    ) -> None:  # fmt: skip
        """Two in three keep it by email, one in three on the phone, and one in seven changes their
        mind: that one cancels, and orders again what they really want."""
        route, link = _split(path)
        if n % 3:
            mail = {"email": f"guest{n}@example.com", "language": "am"}
            kept = browser.post(f"{route}/keep/email", params=link, json=mail)
            self.asked("keeping the order by email", kept)
        else:
            kept = browser.post(f"{route}/keep/phone", params=link, json=Browser(n % 250).yes("am"))
            self.asked("keeping the order on the phone", kept)
        if n % 7 == 0:
            part = browser.get(route, params=link).json()["seller_orders"][0]["id"]
            gone = browser.post(f"{route}/seller-orders/{part}/cancel", params=link)
            if self.asked("cancelling", gone) is not None:
                self.orders.remove((offer, pieces))
                self.order(browser, n + 5_000, offer, pieces, guest=True)

    def ask(self, browser: ApiClient, n: int) -> None:
        body = {
            "store_slug": "alpha", "question": f"Is number {n} here today?",
            "idempotency_key": new_idempotency_key(),
        }  # fmt: skip
        slug = self.bazaar.product["slug"]
        self.asked("a question", browser.post(f"/catalog/products/{slug}/questions", json=body))

    def miss_something(self, browser: ApiClient, n: int) -> None:
        body = {"query": f"something else {n}", "contact_phone": f"09440{n:05d}"}
        self.asked("asking for a product", browser.post("/product-requests", json=body))

    def report(self, browser: ApiClient, n: int) -> None:
        body = {
            "target_type": "product", "target_id": self.bazaar.product["id"],
            "reason": "wrong_information", "note": f"number {n}",
        }  # fmt: skip
        self.asked("a report", browser.post("/reports", json=body))


def play(db: DbSession, bazaar: Bazaar) -> Evening:
    evening = Evening(db, bazaar)
    behind = [0] * AT_ONE_ADDRESS + [
        1 + n % (ADDRESSES - 1) for n in range(PEOPLE - AT_ONE_ADDRESS)
    ]
    chance = Random(208)  # noqa: S311 (a play, not a secret)
    chance.shuffle(behind)
    wants = [bazaar.a128["id"]] * WANTED + [bazaar.a256["id"]] * (100 - WANTED)
    chance.shuffle(wants)
    for n, address in enumerate(behind):
        browser = ApiClient(ip=f"198.51.100.{10 + address}")
        evening.look_around(browser)
        came_in = None
        if n < 150:  # 70 new accounts, 40 with their password, 40 with Telegram
            way = (
                evening.new_account
                if n < 70
                else evening.old_account
                if n < 110
                else evening.with_telegram
            )
            came_in = way(browser, n)
            if came_in and n % 3 != 1:
                evening.ask(browser, n)
        # 30 of those with an account order, and 70 without one.
        buyers = [*range(0, 60, 3), *range(112, 142, 3)]
        if n in buyers and came_in:
            evening.order(browser, n, wants[buyers.index(n)], 1 + (n % 5 == 0), guest=False)
        elif 150 <= n < 220:
            evening.order(browser, n, wants[n - 120], 1 + (n % 5 == 0), guest=True)
        elif 220 <= n < 260:
            evening.miss_something(browser, n)
        elif 260 <= n < 280:
            evening.report(browser, n)
    return evening


@pytest.mark.founders_new_account_days
@pytest.mark.founders_telegram_choice
@pytest.mark.usefixtures("telegram_linking", "email_on")
def test_nobody_is_refused_because_of_strangers_at_the_same_address(db: DbSession) -> None:
    bazaar = Bazaar(db, stock=PIECES)
    many = bazaar.a.put(
        f"/seller/{bazaar.a_id}/offers/{bazaar.a256['id']}/stock", json={"on_hand": 1_000}
    )
    assert many.status_code == 200, many.text
    evening = play(db, bazaar)
    print("\n".join(f"{n:5} {what}" for what, n in evening.walls.most_common()))  # noqa: T201
    assert evening.walls == {}
    # And what was sold is right: a hundred orders, and not a piece too many.
    db.rollback()
    open_ = db.scalar(select(func.count(SellerOrder.id)).where(SellerOrder.status == "placed"))
    assert open_ == len(evening.orders) == 100
    held = Counter[str]()
    for offer, pieces in evening.orders:
        held[offer] += pieces
    assert stock(db, bazaar.a128["id"]) == (PIECES, held[bazaar.a128["id"]])
    assert_stock_is_consistent(db)
    assert db.scalar(select(func.count(Order.id)).where(Order.buyer_user_id.is_not(None))) == 30
    assert db.scalar(select(func.count(User.id))) >= 150
    # Everybody who made an account is sent a link to confirm the address, and whoever forgot the
    # password one to a new one.
    asked = Counter(
        str(row.payload["purpose"])
        for row in db.scalars(select(Outbox).where(Outbox.topic == "email.link"))
    )
    assert asked == {"confirm": 70, "reset": 10}

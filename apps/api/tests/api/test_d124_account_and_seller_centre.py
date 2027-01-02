"""What the redesigned account page and seller centre read (D-124, the
founder's request of 11 December 2026, part 4).

- "To receive" on the account page: how many of the buyer's orders have a part
  that has not ended (`GET /me/orders/count`), and the list of them
  (`GET /me/orders?show=to_receive`). "To review" is the length of the list
  that existed before (`GET /me/reviews/pending`), whose rows now carry the
  product's first photo.
- The seller centre's first lines (`GET /seller/{id}/summary`): buyers'
  problems that wait for the shop's answer, new orders and the nearest
  deadline, orders to prepare, this month's sales, MarkX's fees and the bills
  to pay. Each member gets only the parts their role may see on their own
  pages; that MarkX paused the shop's orders is told to them all.
- What MarkX said when it refused an application stands in `GET /me`: that shop
  is closed, and none of its own pages says it any more.
- A shop's own offers (`GET /seller/{id}/offers`) carry their product's first
  photo, by which the shop finds one of them in a long list, and come the
  newest first when the page asks for them so, on to the oldest.
- A shop's list of its customers (`GET /seller/{id}/customers`) says how each of
  their orders is handed over, so what was collected is not called delivered.
- A link to follow an order (`GET /track/{id}`) tells nobody why a part of a
  signed-in buyer's order ended, or what the buyer wrote to the shop.
- The list of messages (`GET /me/notifications`): the newest first, also when
  two were written at the same moment.
- The review of an order (`POST /checkout/quote` and a guest's) names the goods
  its total is for, each with what is asked of the shop that makes it.

Every test here fails on the code before D-124: neither route existed,
`show` was no choice of the list of orders, `GET /me` had no `review_note`, the
shop's own offers had no photo and came only the oldest first, its customers'
orders did not say how they were handed over, the link gave away the reasons
and the buyer's words, messages of one moment stood in whatever order the
database found them, and the review named no goods.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from markx.accounts.models import StaffRole
from markx.billing import founding
from markx.billing import service as billing
from markx.core.ids import uuid7
from markx.notifications.models import Notification
from markx.orders import selectors
from markx.orders import service as orders
from markx.orders.models import ActorType, OrderItem, SellerOrder, SellerOrderStatus
from markx.orders.status import ALLOWED_MOVES
from markx.payments.models import CommissionRule
from markx.performance import service as performance
from markx.sellers.models import Seller
from tests.api.test_d107_release1_features import _member
from tests.api.test_d108_guest_checkout import _guest_order, _track
from tests.api.test_d114_made_to_order import NOTE, _wallet
from tests.api.test_d116_fees_and_bills import (
    A128,
    A256,
    _after_this_month,
    _bill,
    _complete,
    _deliver,
    _migration,
    _order,
)
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import (
    add_to_cart,
    application_body,
    make_offer,
    make_product,
    new_idempotency_key,
    staff_client,
    submit_application,
)
from tests.money import say_where_shops_pay


@pytest.fixture
def bazaar(db: Session) -> Bazaar:
    return Bazaar(db)


@pytest.fixture
def rule(db: Session, bazaar: Bazaar) -> CommissionRule:
    """The founder's 3% rule, added exactly as its migration adds it."""
    assert _migration().add_founders_rule(db.connection()) is True
    say_where_shops_pay(db)
    found = db.scalar(select(CommissionRule))
    assert found is not None
    return found


def _to_receive(buyer: ApiClient) -> list[str]:
    """The orders still to receive; the number beside them always agrees."""
    listed = buyer.get("/me/orders", params={"show": "to_receive", "limit": 50})
    assert listed.status_code == 200, listed.text
    codes = [order["code"] for order in listed.json()]
    counted = buyer.get("/me/orders/count")
    assert counted.status_code == 200, counted.text
    assert counted.json() == {"to_receive": len(codes)}
    return codes


def _from_both_shops(bazaar: Bazaar, buyer: ApiClient, address: str) -> dict[str, Any]:
    """One order with a part of Alpha's (its rider) and one of Beta's (collected)."""
    add_to_cart(buyer, bazaar.a128["id"])
    add_to_cart(buyer, bazaar.b128["id"])
    choices = [
        {"store_slug": "alpha", "method": "seller_rider"},
        {"store_slug": "beta", "method": "shop_collection"},
    ]
    quote = buyer.post("/checkout/quote", json={"address_id": address, "deliveries": choices})
    assert quote.status_code == 200, quote.text
    placed = buyer.post(
        "/checkout",
        json={
            "address_id": address, "deliveries": choices, "payment_method": "cash",
            "expected_total_santim": quote.json()["grand_total_santim"],
            "idempotency_key": new_idempotency_key(),
        },
    )  # fmt: skip
    assert placed.status_code == 201, placed.text
    return dict(placed.json())


NOTHING_WAITS = {
    "problems": 0, "problem_first": None, "new": 0, "answer_first": None, "to_prepare": 0,
}  # fmt: skip


def _summary(client: ApiClient, seller_id: str) -> dict[str, Any]:
    response = client.get(f"/seller/{seller_id}/summary")
    assert response.status_code == 200, response.text
    return dict(response.json())


def _set(db: Session, part: str, **values: Any) -> None:
    db.rollback()
    db.execute(update(SellerOrder).where(SellerOrder.id == uuid.UUID(part)).values(**values))
    db.commit()


# -- the account page: orders to receive ------------------------------------------------


def test_an_order_is_to_receive_until_the_buyer_has_it_and_says_so(bazaar: Bazaar) -> None:
    buyer, order, part = _order(bazaar, {bazaar.a128["id"]: 1})
    assert _to_receive(buyer) == [order["code"]]
    base = f"/seller/{bazaar.a_id}/orders/{part}"
    away = {"reason": "Nobody at the door"}
    for step, said in (
        ("confirm", {}), ("ready", {}), ("dispatch", {}),
        # The rider came back with it: it is sent again.
        ("delivery-failed", away), ("dispatch", {}),
    ):  # fmt: skip
        moved = bazaar.a.post(f"{base}/{step}", json=said)
        assert moved.status_code == 200, moved.text
        assert _to_receive(buyer) == [order["code"]], step
    mine = buyer.get(f"/me/orders/{order['id']}").json()["seller_orders"][0]
    handed = bazaar.a.post(f"{base}/handover", json={"code": mine["handover_code"]})
    assert handed.status_code == 200, handed.text
    # Handed over, and the buyer has not said yet that the goods are right.
    assert _to_receive(buyer) == [order["code"]]
    done = buyer.post(f"/me/orders/{order['id']}/seller-orders/{part}/confirm-received")
    assert done.status_code == 200, done.text
    assert _to_receive(buyer) == []
    # It is still among all the orders, and now waits for a review.
    assert [row["code"] for row in buyer.get("/me/orders").json()] == [order["code"]]
    assert len(buyer.get("/me/reviews/pending").json()) == 1


def test_every_state_of_an_order_counts_as_the_page_says(bazaar: Bazaar, db: Session) -> None:
    """All fourteen (blueprint G.6), also those that no step of today's code
    leads to: which ones the buyer still has to receive, which ones are new
    for the shop, and which ones it has to prepare."""
    buyer, _, part = _order(bazaar, {bazaar.a128["id"]: 1})
    reader = uuid.UUID(buyer.get("/me").json()["id"])
    db.rollback()
    row, shop = db.get(SellerOrder, uuid.UUID(part)), db.get(Seller, uuid.UUID(bazaar.a_id))
    assert row is not None
    assert shop is not None
    now = datetime.now(UTC)
    counted: dict[SellerOrderStatus, tuple[int, int, int]] = {}

    def look(state: SellerOrderStatus) -> None:
        """Here, then along every arrow that leads on, each taken back after."""
        waiting = performance.summary(db, shop, "owner", now)["orders"]
        counted[state] = (
            selectors.orders_to_receive(db, reader), waiting["new"], waiting["to_prepare"],
        )  # fmt: skip
        for following in ALLOWED_MOVES[state] - set(counted):
            step = db.begin_nested()
            orders._move(
                db, row, following, actor_type=ActorType.SYSTEM, actor_user_id=None,
                reason="a test", now=now,
            )  # fmt: skip
            look(following)
            step.rollback()

    look(SellerOrderStatus.PLACED)
    assert {state.value: count for state, count in counted.items()} == {
        "placed": (1, 1, 0),
        "confirmed": (1, 0, 1),
        "paid": (1, 0, 1),
        "ready": (1, 0, 0),
        "out_for_delivery": (1, 0, 0),
        "delivery_failed": (1, 0, 0),
        "delivered": (1, 0, 0),
        "disputed": (1, 0, 0),
        "completed": (0, 0, 0),
        "declined": (0, 0, 0),
        "expired": (0, 0, 0),
        "cancelled": (0, 0, 0),
        "returned": (0, 0, 0),
        "refunded": (0, 0, 0),
    }


def test_what_waits_for_a_rating_shows_the_products_first_photo(
    bazaar: Bazaar, db: Session
) -> None:
    other = make_product(
        bazaar.staff,
        bazaar.catalog,
        model="Tecno Spark 20",
        name_en="Tecno Spark 20",
        brand_id=None,
    )
    others = make_offer(bazaar.a, bazaar.a_id, other["variants"][0]["id"], price_santim=1_200_000)
    visitor = ApiClient()
    photo, second = (
        visitor.get(f"/catalog/products/{product['slug']}/images").json()["catalogue"][0]
        for product in (bazaar.product, other)
    )
    buyer, order, part = _order(
        bazaar, {bazaar.a128["id"]: 1, bazaar.a256["id"]: 1, others["id"]: 1}
    )
    _complete(bazaar, buyer, order, part)

    def waiting() -> dict[str, list[str | None]]:
        shown: dict[str, list[str | None]] = {}
        for row in buyer.get("/me/reviews/pending").json():
            shown.setdefault(row["product_id"], []).append(row["thumb_url"])
        return shown

    assert photo["thumb_url"]
    assert second["thumb_url"] not in (None, photo["thumb_url"])
    # Two versions of the one, and the other one: each with its own product's.
    assert waiting() == {
        bazaar.product["id"]: [photo["thumb_url"]] * 2, other["id"]: [second["thumb_url"]],
    }  # fmt: skip

    # A product whose photo staff take down is still there to rate, without one.
    staff = staff_client(db, "0911000774", StaffRole.SUPER_ADMIN)
    gone = staff.post(f"/admin/catalog/images/{photo['id']}/remove", json={"reason": "Wrong phone"})
    assert gone.status_code == 200, gone.text
    assert waiting() == {
        bazaar.product["id"]: [None, None], other["id"]: [second["thumb_url"]],
    }  # fmt: skip


def test_a_shop_sees_its_own_offers_with_the_products_photo(bazaar: Bazaar, db: Session) -> None:
    other = make_product(
        bazaar.staff,
        bazaar.catalog,
        model="Tecno Spark 20",
        name_en="Tecno Spark 20",
        brand_id=None,
    )
    make_offer(bazaar.a, bazaar.a_id, other["variants"][0]["id"], price_santim=1_200_000)
    path = f"/seller/{bazaar.a_id}/offers"

    def shown() -> dict[str, list[str | None]]:
        photos: dict[str, list[str | None]] = {}
        for row in bazaar.a.get(path).json():
            photos.setdefault(row["product_id"], []).append(row["thumb_url"])
        return photos

    visitor = ApiClient()
    photo, second = (
        visitor.get(f"/catalog/products/{product['slug']}/images").json()["catalogue"][0]
        for product in (bazaar.product, other)
    )
    # Two versions of the one, and the other one: each with its own product's.
    assert photo["thumb_url"]
    assert second["thumb_url"] not in (None, photo["thumb_url"])
    assert shown() == {
        bazaar.product["id"]: [photo["thumb_url"]] * 2, other["id"]: [second["thumb_url"]],
    }  # fmt: skip
    one = bazaar.a.get(f"{path}/{bazaar.a128['id']}").json()
    assert one["thumb_url"] == photo["thumb_url"]

    # Once staff take the photo down, the offer is there without one.
    staff = staff_client(db, "0911000775", StaffRole.SUPER_ADMIN)
    gone = staff.post(f"/admin/catalog/images/{photo['id']}/remove", json={"reason": "Wrong phone"})
    assert gone.status_code == 200, gone.text
    assert shown()[bazaar.product["id"]] == [None, None]


def test_a_shops_offers_come_page_by_page_the_newest_first(bazaar: Bazaar) -> None:
    used = make_offer(bazaar.a, bazaar.a_id, bazaar.v128, condition="used", price_santim=1_200_000)
    made = [bazaar.a128["id"], bazaar.a256["id"], used["id"]]

    def page(**query: Any) -> list[str]:
        answer = bazaar.a.get(f"/seller/{bazaar.a_id}/offers", params=query)
        assert answer.status_code == 200, answer.text
        return [row["id"] for row in answer.json()]

    assert page(newest_first=True) == made[::-1]
    # Page by page, down to the oldest, each offer once.
    assert page(newest_first=True, limit=2) == [made[2], made[1]]
    assert page(newest_first=True, limit=2, before=made[1]) == [made[0]]
    assert page(newest_first=True, before=made[0]) == []
    # Never another shop's, though Beta's offer lies between them in time.
    assert bazaar.b128["id"] not in page(newest_first=True, before=used["id"])
    # Whoever does not ask for it gets them as before.
    assert page() == made
    assert page(after=made[0]) == made[1:]


@pytest.mark.parametrize("guest", [False, True], ids=["signed in", "a guest"])
@pytest.mark.parametrize("language", ["en", "am"])
def test_the_review_names_the_goods_its_total_is_for(
    bazaar: Bazaar, guest: bool, language: str
) -> None:
    buyer, address = (ApiClient(), "") if guest else bazaar.buyer()
    wallet = _wallet(bazaar)["offer_id"]
    add_to_cart(buyer, bazaar.a128["id"], 2)
    noted = buyer.put(f"/cart/items/{wallet}", json={"quantity": 1, "note": NOTE})
    assert noted.status_code == 200, noted.text
    ways = {"alpha": "seller_rider"}
    where: dict[str, Any] = {"address_id": address}
    if not guest:  # Beta's goods are collected at the shop: no way for a guest.
        add_to_cart(buyer, bazaar.b128["id"])
        ways["beta"] = "shop_collection"
    else:
        area = buyer.get("/delivery/zones").json()[0]["areas"][0]["id"]
        where = {"guest": {
            "recipient_name": "Hana", "phone": "0911223344", "delivery_area_id": area,
            "landmark": "Blue gate",
        }}  # fmt: skip
    answer = buyer.post(
        "/checkout/guest/quote" if guest else "/checkout/quote",
        params={"lang": language},
        json={
            **where,
            "deliveries": [{"store_slug": shop, "method": way} for shop, way in ways.items()],
        },
    )
    assert answer.status_code == 200, answer.text
    cart = buyer.get("/cart", params={"lang": language}).json()
    named = (
        "offer_id",
        "product_name",
        "variant_label",
        "quantity",
        "unit",
        "made_to_order_days",
        "note",
    )
    expected = {
        group["store_slug"]: [{key: line[key] for key in named} for line in group["items"]]
        for group in cart["groups"]
    }
    assert {group["store_slug"]: group["items"] for group in answer.json()["groups"]} == expected
    assert set(expected) == set(ways)
    # What is asked for, and how many: not only that the two answers agree.
    phone, made = expected["alpha"]
    assert (phone["offer_id"], phone["quantity"], phone["note"]) == (bazaar.a128["id"], 2, None)
    assert (made["offer_id"], made["made_to_order_days"], made["note"]) == (wallet, 7, NOTE)


def test_a_shops_list_of_customers_says_how_each_order_is_handed_over(bazaar: Bazaar) -> None:
    buyer, address = bazaar.buyer()
    order = _from_both_shops(bazaar, buyer, address)
    for client, seller_id, store, method in (
        (bazaar.a, bazaar.a_id, "alpha", "seller_rider"),
        (bazaar.b, bazaar.b_id, "beta", "shop_collection"),
    ):
        part = next(p["id"] for p in order["seller_orders"] if p["store_slug"] == store)
        confirmed = client.post(f"/seller/{seller_id}/orders/{part}/confirm")
        assert confirmed.status_code == 200, confirmed.text
        (customer,) = client.get(f"/seller/{seller_id}/customers").json()
        (row,) = customer["recent_orders"]
        assert (row["seller_order_id"], row["delivery_method"]) == (part, method)


def test_what_has_ended_another_way_is_not_to_receive_a_problem_still_is(
    bazaar: Bazaar, db: Session
) -> None:
    buyer, address = bazaar.buyer()
    _, declined, declined_part = _order(
        bazaar, {bazaar.a128["id"]: 1}, buyer=buyer, address=address
    )
    refusal = {"reason": "Sold in the shop"}
    shop = f"/seller/{bazaar.a_id}/orders"
    assert bazaar.a.post(f"{shop}/{declined_part}/decline", json=refusal).status_code == 200
    _, cancelled, cancelled_part = _order(
        bazaar, {bazaar.a128["id"]: 1}, buyer=buyer, address=address
    )
    away = buyer.post(
        f"/me/orders/{cancelled['id']}/seller-orders/{cancelled_part}/cancel", json={}
    )
    assert away.status_code == 200, away.text
    assert _to_receive(buyer) == []

    _, disputed, disputed_part = _order(
        bazaar, {bazaar.a256["id"]: 1}, buyer=buyer, address=address
    )
    _deliver(bazaar, buyer, disputed, disputed_part)
    problem = buyer.post(
        f"/me/orders/{disputed['id']}/seller-orders/{disputed_part}/problem",
        json={"problem_type": "damaged", "description": "The screen is broken in one corner."},
    )
    assert problem.status_code in (200, 201), problem.text
    assert _to_receive(buyer) == [disputed["code"]]
    support = staff_client(db, "0911000771", StaffRole.SUPPORT)
    decided = support.post(
        f"/admin/orders/seller-orders/{disputed_part}/resolve-problem",
        json={"decision": "no_action", "reason": "The photos show a phone in order."},
    )
    assert decided.status_code == 200, decided.text
    assert _to_receive(buyer) == []
    everything = [row["code"] for row in buyer.get("/me/orders").json()]
    assert everything == [disputed["code"], cancelled["code"], declined["code"]]


def test_an_order_from_two_shops_is_to_receive_until_both_parts_have_ended(bazaar: Bazaar) -> None:
    buyer, address = bazaar.buyer()
    order = _from_both_shops(bazaar, buyer, address)
    parts = {part["store_slug"]: part["id"] for part in order["seller_orders"]}
    assert _to_receive(buyer) == [order["code"]]
    declined = bazaar.b.post(
        f"/seller/{bazaar.b_id}/orders/{parts['beta']}/decline", json={"reason": "None left"}
    )
    assert declined.status_code == 200, declined.text
    assert _to_receive(buyer) == [order["code"]]  # once, though one part has ended
    cancelled = buyer.post(
        f"/me/orders/{order['id']}/seller-orders/{parts['alpha']}/cancel", json={}
    )
    assert cancelled.status_code == 200, cancelled.text
    assert _to_receive(buyer) == []


def test_the_orders_to_receive_come_page_by_page_and_are_the_buyers_own(
    bazaar: Bazaar, db: Session
) -> None:
    buyer, address = bazaar.buyer()
    orders = [
        _order(bazaar, {bazaar.a128["id"]: 1}, buyer=buyer, address=address) for _ in range(3)
    ]
    # The middle one has ended: neither page shows it.
    _, middle, part = orders[1]
    gone = buyer.post(f"/me/orders/{middle['id']}/seller-orders/{part}/cancel", json={})
    assert gone.status_code == 200, gone.text
    first = buyer.get("/me/orders", params={"show": "to_receive", "limit": 1}).json()
    assert [row["code"] for row in first] == [orders[2][1]["code"]]
    following = buyer.get(
        "/me/orders", params={"show": "to_receive", "limit": 1, "before": first[0]["id"]}
    ).json()
    assert [row["code"] for row in following] == [orders[0][1]["code"]]

    other, _ = bazaar.buyer()
    assert _to_receive(other) == []
    assert error_code(buyer.get("/me/orders", params={"show": "lost"})) == "validation_failed"
    nobody = ApiClient()
    staff = staff_client(db, "0911000771", StaffRole.SUPPORT)
    for client, status, code in (
        (nobody, 401, "not_authenticated"), (staff, 403, "customer_session_required"),
    ):  # fmt: skip
        refused = client.get("/me/orders/count")
        assert (refused.status_code, error_code(refused)) == (status, code)


# -- the seller centre's first lines ----------------------------------------------------


def test_the_summary_says_which_orders_wait_for_the_shop(bazaar: Bazaar, db: Session) -> None:
    assert _summary(bazaar.a, bazaar.a_id)["orders"] == NOTHING_WAITS
    buyer, address = bazaar.buyer()
    placed = [_order(bazaar, {bazaar.a128["id"]: 1}, buyer=buyer, address=address) for _ in "123"]
    parts = [part for _, _, part in placed]
    now = datetime.now(UTC).replace(microsecond=0)
    for part, hours in zip(parts, (5, 3, 9), strict=True):
        _set(db, part, response_deadline=now + timedelta(hours=hours))
    waiting = _summary(bazaar.a, bazaar.a_id)["orders"]
    assert (waiting["new"], waiting["to_prepare"]) == (3, 0)
    # The one of the three whose time runs out first, not the newest and not
    # the oldest.
    first = waiting["answer_first"]
    assert (first["seller_order_id"], first["order_code"]) == (parts[1], placed[1][1]["code"])
    assert datetime.fromisoformat(first["answer_by"]) == now + timedelta(hours=3)

    shop = f"/seller/{bazaar.a_id}/orders"
    assert bazaar.a.post(f"{shop}/{parts[1]}/confirm", json={}).status_code == 200
    assert bazaar.a.post(f"{shop}/{parts[0]}/confirm", json={}).status_code == 200
    waiting = _summary(bazaar.a, bazaar.a_id)["orders"]
    assert (waiting["new"], waiting["to_prepare"]) == (1, 2)
    assert waiting["answer_first"]["seller_order_id"] == parts[2]
    assert datetime.fromisoformat(waiting["answer_first"]["answer_by"]) == now + timedelta(hours=9)
    # Packed: nothing left to prepare for it. Declined: it waits for nobody.
    assert bazaar.a.post(f"{shop}/{parts[0]}/ready", json={}).status_code == 200
    refusal = {"reason": "Sold in the shop"}
    assert bazaar.a.post(f"{shop}/{parts[2]}/decline", json=refusal).status_code == 200
    assert _summary(bazaar.a, bazaar.a_id)["orders"] == NOTHING_WAITS | {"to_prepare": 1}
    # Beta has none of this.
    assert _summary(bazaar.b, bazaar.b_id)["orders"]["to_prepare"] == 0


def test_a_problem_waits_for_the_shop_until_it_has_the_last_word(
    bazaar: Bazaar, db: Session
) -> None:
    """What a buyer reports stands in the list of finished orders; the summary
    names it until the shop has said what it does about it (D-176: a message
    alone settles nothing), and again when the buyer writes
    again, until MarkX has decided."""
    placed = [_order(bazaar, {bazaar.a128["id"]: 1}) for _ in "12"]
    for buyer, order, part in placed:
        _deliver(bazaar, buyer, order, part)

    def reports(number: int) -> None:
        buyer, order, part = placed[number]
        said = {"problem_type": "damaged", "description": "The screen is cracked."}
        reported = buyer.post(f"/me/orders/{order['id']}/seller-orders/{part}/problem", json=said)
        assert reported.status_code == 200, reported.text

    def waits() -> tuple[int, str | None]:
        orders = _summary(bazaar.a, bazaar.a_id)["orders"]
        assert (orders["new"], orders["to_prepare"]) == (0, 0)
        first = orders["problem_first"]
        if first is None:
            return orders["problems"], None
        code = {part: order["code"] for _, order, part in placed}[first["seller_order_id"]]
        assert first["order_code"] == code
        return orders["problems"], first["seller_order_id"]

    def shop_answers(part: str) -> None:
        before = waits()
        written = bazaar.a.post(
            f"/seller/{bazaar.a_id}/orders/{part}/problem/reply",
            json={"body": "We bring you another one."},
        )
        assert written.status_code == 200, written.text
        assert waits() == before
        answered = bazaar.a.post(
            f"/seller/{bazaar.a_id}/orders/{part}/problem/answer", json={"way": "another_piece"}
        )
        assert answered.status_code == 200, answered.text

    first, second = placed[0][2], placed[1][2]
    assert waits() == (0, None)
    # The second order's problem is reported first, and stays the first.
    reports(1)
    assert waits() == (1, second)
    reports(0)
    assert waits() == (2, second)
    shop_answers(second)
    assert waits() == (1, first)
    shop_answers(first)
    assert waits() == (0, None)

    buyer, order, part = placed[1]
    again = buyer.post(
        f"/me/orders/{order['id']}/seller-orders/{part}/problem/messages",
        json={"body": "Nobody came."},
    )
    assert again.status_code == 200, again.text
    assert waits() == (1, second)
    # "I do not agree" is an answer too: what comes next is not the shop's.
    no = {"way": "none", "reason": "It was whole."}
    answered = bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{second}/problem/answer", json=no)
    assert answered.status_code == 200, answered.text
    assert waits() == (0, None)
    # Nobody else's problem, and none for a member who sees no orders.
    assert _summary(bazaar.b, bazaar.b_id)["orders"] == NOTHING_WAITS
    support = staff_client(db, "0911000771", StaffRole.SUPPORT)
    decided = support.post(
        f"/admin/orders/seller-orders/{second}/resolve-problem",
        json={"decision": "no_action", "reason": "The shop has replaced it."},
    )
    assert decided.status_code == 200, decided.text
    assert waits() == (0, None)


def test_the_summary_adds_up_this_months_sales_and_what_markx_charges_for_them(
    bazaar: Bazaar, db: Session, rule: CommissionRule
) -> None:
    buyer, address = bazaar.buyer()

    def sell(offer: dict[str, Any], quantity: int = 1) -> str:
        _, order, part = _order(bazaar, {offer["id"]: quantity}, buyer=buyer, address=address)
        _complete(bazaar, buyer, order, part)
        return part

    first, second, third, fourth = (
        sell(bazaar.a128), sell(bazaar.a256), sell(bazaar.a128), sell(bazaar.a128),
    )  # fmt: skip
    start, end = billing.month_bounds(billing.month_of(datetime.now(UTC)))
    # Midnight in Addis Ababa, 21:00 UTC the day before: the last moment of
    # the month before does not count, the first of this month does.
    _set(db, first, completed_at=start - timedelta(seconds=1))
    _set(db, second, completed_at=start)
    summary = _summary(bazaar.a, bazaar.a_id)
    assert summary["month"] == billing.month_of(datetime.now(UTC)).isoformat()
    # The items' value: what the buyers paid for delivery is no sale.
    assert summary["sales"] == {"completed": 3, "value_santim": A256 + 2 * A128}
    assert summary["fees"]["month_santim"] == 63_000 + 2 * 55_500
    _set(db, third, completed_at=end)  # next month
    summary = _summary(bazaar.a, bazaar.a_id)
    assert summary["sales"] == {"completed": 2, "value_santim": A256 + A128}
    assert summary["fees"]["month_santim"] == 63_000 + 55_500

    # A fee taken back is not charged; the sale itself stays a sale.
    finance = staff_client(db, "0911000770", StaffRole.FINANCE)
    back = finance.post(
        f"/admin/seller-orders/{fourth}/fee-reversal",
        json={"reason": "refunded", "note": "The shop gave the money back."},
    )
    assert back.status_code == 200, back.text
    summary = _summary(bazaar.a, bazaar.a_id)
    assert summary["sales"]["completed"] == 2
    assert summary["fees"]["month_santim"] == 63_000
    # One that was delivered and not confirmed yet is no completed sale.
    _, order, part = _order(bazaar, {bazaar.a256["id"]: 1}, buyer=buyer, address=address)
    _deliver(bazaar, buyer, order, part)
    assert _summary(bazaar.a, bazaar.a_id)["sales"]["completed"] == 2
    assert _summary(bazaar.b, bazaar.b_id)["sales"] == {"completed": 0, "value_santim": 0}


def test_the_month_of_the_summary_begins_at_midnight_in_addis_ababa(
    bazaar: Bazaar, db: Session, rule: CommissionRule
) -> None:
    buyer, order, part = _order(bazaar, {bazaar.a128["id"]: 1})
    _complete(bazaar, buyer, order, part)
    # 1 March, 00:30 in Addis Ababa: in UTC it is still February.
    midnight = datetime(2027, 2, 28, 21, tzinfo=UTC)
    _set(db, part, completed_at=midnight)
    shop = db.get(Seller, uuid.UUID(bazaar.a_id))
    assert shop is not None

    def month_at(now: datetime) -> tuple[date, dict[str, int], int]:
        found = performance.summary(db, shop, "owner", now)
        return found["month"], found["sales"], found["fees"]["month_santim"]

    february, march = date(2027, 2, 1), date(2027, 3, 1)
    none, one = {"completed": 0, "value_santim": 0}, {"completed": 1, "value_santim": A128}
    assert month_at(midnight - timedelta(minutes=30)) == (february, none, 0)
    assert month_at(midnight + timedelta(minutes=30)) == (march, one, 55_500)


def test_the_summary_says_what_the_shop_has_to_pay_and_by_when(
    bazaar: Bazaar, db: Session, rule: CommissionRule
) -> None:
    finance = staff_client(db, "0911000770", StaffRole.FINANCE)
    buyer, address = bazaar.buyer()
    orders_person, _ = _member(db, bazaar.a_id, "0911777040", "orders")
    nothing = {"bills_to_pay": 0, "to_pay_santim": 0, "due_at": None, "orders_paused_since": None}

    def bills() -> dict[str, Any]:
        summary = _summary(bazaar.a, bazaar.a_id)
        # Whoever answers the orders reads that they are paused, though not why.
        others = _summary(orders_person, bazaar.a_id)
        assert others["fees"] is None
        assert others["orders_paused_since"] == summary["orders_paused_since"]
        assert _summary(bazaar.b, bazaar.b_id)["orders_paused_since"] is None
        return {key: (summary["fees"] | summary)[key] for key in nothing}

    def month_ends(after: datetime) -> str:
        """A sale, and the bill for its month, still a draft."""
        _, order, part = _order(bazaar, {bazaar.a128["id"]: 1}, buyer=buyer, address=address)
        _complete(bazaar, buyer, order, part)
        db.rollback()
        assert billing.prepare_monthly_bills(db, after) == 1
        db.commit()
        return str(_bill(db, bazaar.a_id).id)

    month, after = _after_this_month()
    first = month_ends(after)
    assert bills() == nothing  # a draft is for staff only
    assert finance.post(f"/admin/bills/{first}/send").status_code == 200
    due = _bill(db, bazaar.a_id).due_at
    assert due is not None
    assert (bills()["bills_to_pay"], bills()["to_pay_santim"]) == (1, 55_500)
    assert datetime.fromisoformat(bills()["due_at"]) == due

    # A second month: both bills together, and the day the first is due.
    second = month_ends(billing.month_bounds(billing.next_month(month))[1] + timedelta(hours=1))
    assert finance.post(f"/admin/bills/{second}/send").status_code == 200
    assert (bills()["bills_to_pay"], bills()["to_pay_santim"]) == (2, 111_000)
    assert datetime.fromisoformat(bills()["due_at"]) == due
    # Unpaid a week after that day: new orders are paused, and the page says so.
    db.rollback()
    billing.remind_and_pause(db, due + timedelta(days=7))
    db.commit()
    assert datetime.fromisoformat(bills()["orders_paused_since"]) == due + timedelta(days=7)
    for bill in (first, second):
        paid = finance.post(f"/admin/bills/{bill}/paid", json={"method": "telebirr"})
        assert paid.status_code == 200, paid.text
    assert bills() == nothing


def test_a_shop_reads_nothing_of_another_shops_orders_fees_or_bills(
    bazaar: Bazaar, db: Session, rule: CommissionRule
) -> None:
    buyer, address = bazaar.buyer()
    _, order, part = _order(bazaar, {bazaar.a128["id"]: 1}, buyer=buyer, address=address)
    _complete(bazaar, buyer, order, part)
    db.rollback()
    assert billing.prepare_monthly_bills(db, _after_this_month()[1]) == 1
    db.commit()
    finance = staff_client(db, "0911000770", StaffRole.FINANCE)
    assert finance.post(f"/admin/bills/{_bill(db, bazaar.a_id).id}/send").status_code == 200
    _order(bazaar, {bazaar.a128["id"]: 1}, buyer=buyer, address=address)
    alpha, beta = _summary(bazaar.a, bazaar.a_id), _summary(bazaar.b, bazaar.b_id)
    assert (alpha["orders"]["new"], alpha["orders"]["answer_first"] is None) == (1, False)
    assert (alpha["fees"]["month_santim"], alpha["fees"]["bills_to_pay"]) == (55_500, 1)
    assert beta["orders"] == NOTHING_WAITS
    assert beta["sales"] == {"completed": 0, "value_santim": 0}
    assert beta["fees"] == {
        "month_santim": 0, "bills_to_pay": 0, "to_pay_santim": 0, "due_at": None,
        "time_given_until": None, "said_paid": 0, "founding_free_until": None,
    }  # fmt: skip


def test_a_bill_that_comes_to_nothing_is_none_to_pay(
    bazaar: Bazaar, db: Session, rule: CommissionRule
) -> None:
    """The month's only fee was taken back before its bill was made."""
    finance = staff_client(db, "0911000770", StaffRole.FINANCE)
    buyer, order, part = _order(bazaar, {bazaar.a128["id"]: 1})
    _complete(bazaar, buyer, order, part)
    back = finance.post(
        f"/admin/seller-orders/{part}/fee-reversal",
        json={"reason": "refunded", "note": "The shop gave the money back."},
    )
    assert back.status_code == 200, back.text
    db.rollback()
    assert billing.prepare_monthly_bills(db, _after_this_month()[1]) == 1
    db.commit()
    bill = _bill(db, bazaar.a_id)
    assert bill.total_santim == 0
    assert finance.post(f"/admin/bills/{bill.id}/send").status_code == 200
    fees = _summary(bazaar.a, bazaar.a_id)["fees"]
    assert (fees["bills_to_pay"], fees["to_pay_santim"], fees["due_at"]) == (0, 0, None)


def test_a_founding_shop_reads_when_its_free_months_end_or_ended(
    bazaar: Bazaar, db: Session
) -> None:
    assert _summary(bazaar.a, bazaar.a_id)["fees"]["founding_free_until"] is None
    admin = staff_client(db, "0911000772", StaffRole.SUPER_ADMIN)
    three = admin.put("/admin/settings/billing.founding_free_months", json={"value": 3})
    assert three.status_code == 200, three.text
    now = datetime.now(UTC)
    for shop, seller_id, began, over in (
        (bazaar.a, bazaar.a_id, now - timedelta(days=5), False),
        (bazaar.b, bazaar.b_id, now - timedelta(days=200), True),
    ):
        db.rollback()
        seller = db.get(Seller, uuid.UUID(seller_id))
        assert seller is not None
        started = founding.start_free_months(db, seller, began, by_user_id=None)
        db.commit()
        assert started is not None
        assert started.valid_to is not None
        assert (started.valid_to < now) is over
        until = _summary(shop, seller_id)["fees"]["founding_free_until"]
        assert datetime.fromisoformat(until) == started.valid_to


def test_each_member_sees_only_what_their_role_may_see(bazaar: Bazaar, db: Session) -> None:
    """The matrix of blueprint C.3, as on the pages themselves: the catalogue
    person sees no order, only the owner and the finance person see fees."""
    seen = {}
    for number, role in enumerate(("manager", "catalogue", "orders", "finance")):
        member, _ = _member(db, bazaar.a_id, f"091177703{number}", role)
        summary = _summary(member, bazaar.a_id)
        seen[role] = {part for part in ("orders", "sales", "fees") if summary[part] is not None}
        # What is left out here is refused on its own page too.
        for part, path in (("orders", "orders"), ("fees", "bills"), ("sales", "performance")):
            allowed = member.get(f"/seller/{bazaar.a_id}/{path}").status_code == 200
            assert allowed is (part in seen[role]), f"{role}: {path}"
    assert seen == {
        "manager": {"orders", "sales"},
        "catalogue": {"sales"},
        "orders": {"orders", "sales"},
        "finance": {"sales", "fees"},
    }
    owner = _summary(bazaar.a, bazaar.a_id)
    assert all(owner[part] is not None for part in ("orders", "sales", "fees"))

    buyer, _ = bazaar.buyer()
    for stranger in (buyer, bazaar.b):
        refused = stranger.get(f"/seller/{bazaar.a_id}/summary")
        assert refused.status_code == bazaar.b.get(f"/seller/{bazaar.a_id}/orders").status_code
        assert refused.status_code in (403, 404)
    assert ApiClient().get(f"/seller/{bazaar.a_id}/summary").status_code == 401


def test_what_markx_said_of_a_refused_application_stands_in_me(bazaar: Bazaar) -> None:
    """The refused shop is closed: every page of its own answers `seller_closed`."""

    def applies(person: ApiClient) -> str:
        invited = bazaar.staff.post("/admin/sellers/invitations", json={"phone": "0911777041"})
        assert invited.status_code == 201, invited.text
        applied = person.post("/seller/applications", json=application_body())
        assert applied.status_code == 201, applied.text
        return str(applied.json()["id"])

    def shops(person: ApiClient) -> list[tuple[str, str, str | None]]:
        mine = person.get("/me").json()["sellers"]
        return [(shop["status"], shop["review_state"], shop["review_note"]) for shop in mine]

    person = ApiClient()
    person.sign_in("0911777041")
    first = applies(person)
    submit_application(person, first)
    # Asked for more, the note stands on the shop's own page, which is open.
    more = {"reason": "Please send page two."}
    asked = bazaar.staff.post(f"/admin/sellers/{first}/request-documents", json=more)
    assert asked.status_code == 200, asked.text
    assert person.get(f"/seller/{first}").json()["review_note"] == more["reason"]
    assert shops(person) == [("applied", "needs_documents", None)]

    submit_application(person, first)
    reason = "The licence cannot be read."
    refused = bazaar.staff.post(f"/admin/sellers/{first}/reject", json={"reason": reason})
    assert refused.status_code == 200, refused.text
    assert error_code(person.get(f"/seller/{first}")) == "seller_closed"
    assert shops(person) == [("closed", "rejected", reason)]
    # The next application says nothing of the one before.
    applies(person)
    assert shops(person) == [("closed", "rejected", reason), ("applied", "draft", None)]
    # Nobody else reads it.
    assert reason not in bazaar.a.get("/me").text


# -- the link to follow an order ----------------------------------------------------------------


def test_a_link_to_follow_an_order_tells_nobody_why_a_part_of_it_ended(
    bazaar: Bazaar, db: Session
) -> None:
    """What the buyer and the shop write to each other is theirs; the link may
    be with anybody (D-048). A guest has no other page than the link (D-108),
    so a guest's still says it."""
    buyer, address = bazaar.buyer()
    order = _from_both_shops(bazaar, buyer, address)
    parts = {part["store_slug"]: part["id"] for part in order["seller_orders"]}
    none_left, nobody_there = "Sold over the counter", "Nobody at the door"
    asked = "Write 'For Sara' on it"

    def asks(*sold: str) -> None:
        """As the buyer of something made to order does (D-114)."""
        db.rollback()
        db.execute(
            update(OrderItem)
            .where(OrderItem.seller_order_id.in_([uuid.UUID(part) for part in sold]))
            .values(made_to_order_days=3, buyer_note=asked)
        )
        db.commit()

    def ends(alpha: str, beta: str) -> None:
        """Beta declines; Alpha's rider comes back with the goods."""
        base = f"/seller/{bazaar.b_id}/orders/{beta}"
        assert bazaar.b.post(f"{base}/decline", json={"reason": none_left}).status_code == 200
        delivers(alpha)

    def delivers(part: str) -> None:
        base = f"/seller/{bazaar.a_id}/orders/{part}"
        for step, said in (
            ("confirm", {}), ("ready", {}), ("dispatch", {}),
            ("delivery-failed", {"reason": nobody_there}),
        ):  # fmt: skip
            moved = bazaar.a.post(f"{base}/{step}", json=said)
            assert moved.status_code == 200, moved.text

    ends(parts["alpha"], parts["beta"])
    asks(*parts.values())
    own = buyer.get(f"/me/orders/{order['id']}")
    for words in (none_left, nobody_there, asked):
        assert words in str(own.json())
    followed = _track(order["tracking_path"])
    shown = {part["store_slug"]: part for part in followed["seller_orders"]}
    # What happened, and when, is still there.
    assert {slug: part["status"] for slug, part in shown.items()} == {
        "alpha": "delivery_failed", "beta": "declined",
    }  # fmt: skip
    mine = {part["store_slug"]: part for part in own.json()["seller_orders"]}
    for slug, part in shown.items():
        for kept in ("to_status", "occurred_at"):
            assert [e[kept] for e in part["events"]] == [e[kept] for e in mine[slug]["events"]]
        assert part["closed_reason"] is None
        assert {event["reason"] for event in part["events"]} == {None}
        assert part["shipment"]["failure_reason"] is None
        assert {event["note"] for event in part["shipment"]["events"]} <= {None}
        assert {item["made_to_order_days"] for item in part["items"]} == {3}
        assert {item["buyer_note"] for item in part["items"]} == {None}
    for words in (none_left, nobody_there, asked):
        assert words not in str(followed)

    _, placed = _guest_order(bazaar)
    guests = _track(placed["tracking_path"])["seller_orders"][0]
    delivers(guests["id"])
    asks(guests["id"])
    [guests] = _track(placed["tracking_path"])["seller_orders"]
    assert {item["buyer_note"] for item in guests["items"]} == {asked}
    assert guests["shipment"]["failure_reason"] == nobody_there
    assert guests["events"][-1]["reason"] == nobody_there


# -- the messages ------------------------------------------------------------------------------


def test_messages_of_the_same_moment_stand_newest_first_too(bazaar: Bazaar, db: Session) -> None:
    """A shop declines and MarkX finds the phone in another shop, in one step:
    both messages carry one time, and the later one still stands first."""
    buyer, _ = bazaar.buyer()
    reader = uuid.UUID(buyer.get("/me").json()["id"])
    db.rollback()
    made = sorted(uuid7() for _ in range(4))  # as if a moment apart
    for number in (1, 3, 0, 2):  # as the database may find them: in no order
        db.add(
            Notification(
                id=made[number], user_id=reader, channel="in_app",
                template=f"message.{number}", params={},
            )
        )  # fmt: skip
        db.flush()
    db.commit()
    listed = buyer.get("/me/notifications").json()[:4]
    assert len({message["created_at"] for message in listed}) == 1
    assert [message["template"] for message in listed] == [f"message.{n}" for n in (3, 2, 1, 0)]


# -- the cart ----------------------------------------------------------------------------------


def test_a_line_of_the_cart_says_which_version_it_is(bazaar: Bazaar) -> None:
    """Two versions of one phone stand in the cart as two lines with one
    product page: each line leads to its own version there."""
    buyer, _ = bazaar.buyer()
    add_to_cart(buyer, bazaar.a128["id"])
    cart = add_to_cart(buyer, bazaar.a256["id"])
    assert buyer.get("/cart").json() == cart
    lines = [item for group in cart["groups"] for item in group["items"]]
    assert {(i["offer_id"], i["variant_id"]) for i in lines} == {
        (bazaar.a128["id"], str(bazaar.v128)),
        (bazaar.a256["id"], str(bazaar.v256)),
    }
    assert len({i["product_slug"] for i in lines}) == 1

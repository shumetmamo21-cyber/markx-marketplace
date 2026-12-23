"""What is sent again after a lost connection arrives only once (D-128): a
message about a problem, from the buyer or from the shop, a photo of it, and a
product a shop suggests. An order has had a key against that since D.10; now
these have one too.

The page sends the same key again with the same thing. Without a key, from a
page that was open before this change, everything is as it was.

Each test fails on the code before D-128, where the second one arrived too.
"""

from __future__ import annotations

import json
from collections import Counter
from typing import Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffRole
from markx.catalog.models import Product, ProductImage
from markx.core import settings_store
from markx.notifications.models import Notification
from markx.trust.models import DisputeMessage, ProblemPhoto
from tests.api.test_disputes import Delivered
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import image_bytes, make_catalog, make_seller, phone_body, staff_client

KEY = "test-only-the-first-one"
OTHER_KEY = "test-only-another-one"


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


@pytest.fixture
def reported(bazaar: Bazaar) -> Delivered:
    delivered = Delivered(bazaar)
    assert delivered.report().status_code == 200
    return delivered


def _lasting(answer: Any) -> dict[str, Any]:
    """The answer without the order's tracking link, which is signed anew each
    time and names its second."""
    return {name: value for name, value in answer.json().items() if name != "tracking_path"}


def _told(db: DbSession) -> Counter[str]:
    db.rollback()
    return Counter(db.scalars(select(Notification.template)))


def _decide(db: DbSession, d: Delivered) -> None:
    support = staff_client(db, "0911000300", StaffRole.SUPPORT)
    decided = support.post(
        f"{d.admin}/resolve-problem",
        json={"decision": "no_action", "reason": "Photos show the 128 GB model."},
    )
    assert decided.status_code == 200, decided.text


# == messages about a problem ====================================================================


def test_a_buyers_message_sent_again_is_there_once_and_told_once(
    reported: Delivered, db: DbSession
) -> None:
    path = f"{reported.mine}/problem/messages"
    message = {"body": "Settings shows 64 GB.", "idempotency_key": KEY}
    first = reported.buyer.post(path, json=message)
    assert first.status_code == 200, first.text
    again = reported.buyer.post(path, json=message)
    assert again.status_code == 200, again.text
    assert _lasting(again) == _lasting(first)
    assert [m["body"] for m in again.json()["seller_orders"][0]["problem"]["messages"]] == [
        "Settings shows 64 GB."
    ]
    assert _told(db)["order.problem_buyer_added"] == 1
    # The next message is another one, also with the same words.
    more = reported.buyer.post(path, json={**message, "idempotency_key": OTHER_KEY})
    assert len(more.json()["seller_orders"][0]["problem"]["messages"]) == 2
    assert _told(db)["order.problem_buyer_added"] == 2


def test_a_shops_answer_sent_again_is_there_once_and_told_once(
    bazaar: Bazaar, reported: Delivered, db: DbSession
) -> None:
    path = f"{reported.seller}/problem/reply"
    answer = {"body": "It was sealed, 128 GB.", "idempotency_key": KEY}
    first = bazaar.a.post(path, json=answer)
    assert first.status_code == 200, first.text
    again = bazaar.a.post(path, json=answer)
    assert (again.status_code, again.json()) == (200, first.json())
    assert again.json()["problem"]["status"] == "seller_responded"
    assert [m["body"] for m in again.json()["problem"]["messages"]] == ["It was sealed, 128 GB."]
    assert _told(db)["order.problem_seller_replied"] == 1
    # A key is one person's on one problem: the buyer's own message with the
    # same key is another message.
    added = reported.buyer.post(
        f"{reported.mine}/problem/messages", json={"body": "It is not.", "idempotency_key": KEY}
    )
    assert len(added.json()["seller_orders"][0]["problem"]["messages"]) == 2


def test_a_message_that_had_arrived_says_so_also_after_the_decision(
    bazaar: Bazaar, reported: Delivered, db: DbSession
) -> None:
    """The answer was lost, MarkX decided, and then the page sent it again: it
    did arrive, and the page reads the decision. One that had not is refused."""
    path = f"{reported.seller}/problem/reply"
    answer = {"body": "It was sealed, 128 GB.", "idempotency_key": KEY}
    assert bazaar.a.post(path, json=answer).status_code == 200
    _decide(db, reported)
    again = bazaar.a.post(path, json=answer)
    assert again.status_code == 200, again.text
    assert again.json()["problem"]["decision"] == "no_action"
    assert len(again.json()["problem"]["messages"]) == 1
    late = bazaar.a.post(path, json={**answer, "idempotency_key": OTHER_KEY})
    assert (late.status_code, error_code(late)) == (409, "problem_already_resolved")
    assert db.scalar(select(func.count()).select_from(DisputeMessage)) == 1


def test_messages_without_a_key_are_as_before_and_a_key_has_the_form_of_an_orders(
    reported: Delivered, db: DbSession
) -> None:
    path = f"{reported.mine}/problem/messages"
    for _ in range(2):
        assert reported.buyer.post(path, json={"body": "Any news?"}).status_code == 200
    assert db.scalar(select(func.count()).select_from(DisputeMessage)) == 2
    for key in ("too-short", "x" * 65, "with a space in it"):
        refused = reported.buyer.post(path, json={"body": "Any news?", "idempotency_key": key})
        assert refused.status_code == 422, key
    assert db.scalar(select(func.count()).select_from(DisputeMessage)) == 2
    for key in ("k" * 16, "K-9_" * 16):
        taken = reported.buyer.post(path, json={"body": "Any news?", "idempotency_key": key})
        assert taken.status_code == 200, key
    assert db.scalar(select(func.count()).select_from(DisputeMessage)) == 4


# == photos of a problem ==========================================================================


def test_a_photo_sent_again_is_there_once_and_takes_one_place(
    bazaar: Bazaar, reported: Delivered, db: DbSession
) -> None:
    settings_store.set_setting(db, "images.max_problem_photos_per_side", 1)
    db.commit()
    for client, path in (
        (reported.buyer, f"{reported.mine}/problem/photos"),
        (bazaar.a, f"{reported.seller}/problem/photos"),
    ):

        def send(key: str, client: ApiClient = client, path: str = path) -> Any:
            return client.post(
                path,
                data={"idempotency_key": key},
                files={"file": ("photo.png", image_bytes(), "image/png")},
            )

        first, again = send(KEY), send(KEY)
        assert (first.status_code, again.status_code) == (201, 201), again.text
        assert first.json()["id"] == again.json()["id"]
        # Another photo is another one: that side has no place left.
        assert error_code(send(OTHER_KEY)) == "too_many_photos"
    assert db.scalar(select(func.count()).select_from(ProblemPhoto)) == 2
    _decide(db, reported)
    late = bazaar.a.post(
        f"{reported.seller}/problem/photos",
        data={"idempotency_key": KEY},
        files={"file": ("photo.png", image_bytes(), "image/png")},
    )
    assert late.status_code == 201, late.text


# == a product a shop suggests ====================================================================


def _suggest(client: ApiClient, seller_id: str, body: dict[str, Any], key: str | None) -> Any:
    data = {"product": json.dumps(body)}
    if key is not None:
        data["idempotency_key"] = key
    return client.post(
        f"/seller/{seller_id}/product-proposals",
        data=data,
        files=[("photos", ("photo.png", image_bytes(), "image/png"))],
    )


def test_a_suggested_product_sent_again_is_there_once(db: DbSession) -> None:
    staff = staff_client(db, "0911000201", StaffRole.SUPER_ADMIN)
    catalog = make_catalog(staff)
    shop, shop_id = make_seller(staff, "0911000011", tin="0000000301", trade_name="Gamma")
    other, other_id = make_seller(staff, "0911000012", tin="0000000302", trade_name="Delta")
    body = phone_body(catalog, model="KJ5", name_am="ቴክኖ ስፓርክ 20", name_en="Tecno Spark 20")
    first = _suggest(shop, shop_id, body, KEY)
    assert first.status_code == 201, first.text
    again = _suggest(shop, shop_id, body, KEY)
    assert (again.status_code, again.json()) == (200, first.json())
    assert db.scalar(select(func.count()).select_from(Product)) == 1
    assert db.scalar(select(func.count()).select_from(ProductImage)) == 1
    # Another shop's key is its own; so is the shop's next suggestion.
    assert _suggest(other, other_id, body, KEY).status_code == 201
    assert _suggest(shop, shop_id, body, OTHER_KEY).status_code == 201
    # From a page without a key: as before.
    assert _suggest(shop, shop_id, body, None).status_code == 201
    assert _suggest(shop, shop_id, body, None).status_code == 201
    assert db.scalar(select(func.count()).select_from(Product)) == 5
    assert _suggest(shop, shop_id, body, "short").status_code == 422


def test_a_suggestion_that_had_arrived_says_so_whatever_happened_since(db: DbSession) -> None:
    """MarkX has approved it, or the shop may suggest nothing at the moment:
    it did arrive, and the page says so instead of sending the shop looking
    for what went wrong."""
    staff = staff_client(db, "0911000201", StaffRole.SUPER_ADMIN)
    catalog = make_catalog(staff)
    shop, shop_id = make_seller(staff, "0911000011", tin="0000000301", trade_name="Gamma")
    body = phone_body(catalog, model="KJ5", name_am="ቴክኖ ስፓርክ 20", name_en="Tecno Spark 20")
    product_id = _suggest(shop, shop_id, body, KEY).json()["id"]
    assert staff.post(f"/admin/catalog/products/{product_id}/approve").status_code == 200
    assert (
        staff.post(f"/admin/sellers/{shop_id}/suspend", json={"reason": "A check (test)."})
    ).status_code == 200
    again = _suggest(shop, shop_id, body, KEY)
    assert (again.status_code, again.json()["id"], again.json()["status"]) == (
        200, product_id, "approved",
    )  # fmt: skip
    assert error_code(_suggest(shop, shop_id, body, OTHER_KEY)) == "seller_not_active"


# == the database is the referee ===================================================================


def test_the_database_keeps_one_of_each_and_a_key_only_on_a_suggestion(
    bazaar: Bazaar, reported: Delivered, db: DbSession
) -> None:
    path = f"{reported.mine}/problem/messages"
    for key in (KEY, OTHER_KEY):
        reported.buyer.post(path, json={"body": "The same words.", "idempotency_key": key})
    with pytest.raises(IntegrityError, match="uq_dispute_messages_case_author_key"):
        db.execute(text(f"update dispute_messages set idempotency_key = '{KEY}'"))
    db.rollback()
    with pytest.raises(IntegrityError, match="ck_products_proposal_key_of_a_proposal"):
        db.execute(text(f"update products set proposal_key = '{KEY}'"))
    db.rollback()

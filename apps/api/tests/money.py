"""One completed sale of 18,500 birr with a fee of 3%, for tests about money."""

from __future__ import annotations

from sqlalchemy.orm import Session as DbSession

from markx.core import settings_store
from markx.core.brand import BRAND
from markx.payments.models import CommissionRule
from tests.bazaar import Bazaar
from tests.factories import add_to_cart, new_idempotency_key

WHERE_TO_PAY = f"telebirr 0911 000 000 ({BRAND})"


def say_where_shops_pay(db: DbSession) -> None:
    """The founder has written where shops pay MarkX: before that no bill that asks for money is
    sent (D-175)."""
    settings_store.set_setting(db, "billing.markx_payment_details", WHERE_TO_PAY)
    db.commit()


def complete_sale(bazaar: Bazaar, db: DbSession) -> str:
    """Alpha's part, delivered by its rider and confirmed by the buyer."""
    db.add(CommissionRule(scope="default", payment_kind="direct", rate_bps=300, cap_santim=150_000))
    db.commit()
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, bazaar.a128["id"], 1)
    choices = [{"store_slug": "alpha", "method": "seller_rider"}]
    quote = buyer.post("/checkout/quote", json={"address_id": address, "deliveries": choices})
    order = buyer.post(
        "/checkout",
        json={"address_id": address, "deliveries": choices, "payment_method": "cash",
              "expected_total_santim": quote.json()["grand_total_santim"],
              "idempotency_key": new_idempotency_key()},
    ).json()  # fmt: skip
    part = str(order["seller_orders"][0]["id"])
    base = f"/seller/{bazaar.a_id}/orders/{part}"
    for step in ("confirm", "ready", "dispatch"):
        assert bazaar.a.post(f"{base}/{step}", json={}).status_code == 200
    mine = buyer.get(f"/me/orders/{order['id']}").json()["seller_orders"][0]
    handed = bazaar.a.post(f"{base}/handover", json={"code": mine["handover_code"]})
    assert handed.status_code == 200, handed.text
    done = buyer.post(f"/me/orders/{order['id']}/seller-orders/{part}/confirm-received")
    assert done.status_code == 200, done.text
    return part

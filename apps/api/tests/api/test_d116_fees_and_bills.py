"""MarkX's 3% fee, billed monthly (D-116; the founder's request of 3 December
2026, part 4).

The founder's rule is 3% of every completed sale, in every category, digital
items included, at most ETB 1,500 per shop's part of an order (the cap is
PROVISIONAL). Before a shop accepts, it sees the fee in birr. A sale that did
not stand costs nothing, and a fee already counted is taken back. Once a
month each shop gets one bill, built from its completed sales only; staff
send it, the shop pays MarkX, staff record it. An unpaid bill is reminded,
then pauses the shop's new orders until it is paid.

Every test starts from an empty database (tests/conftest.py), so the rule
the migration adds is added here with the migration's own function.
"""

from __future__ import annotations

import importlib.util
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import Engine, func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from markx.accounts.models import StaffRole
from markx.audit.models import AuditLog
from markx.billing import service as billing
from markx.billing.models import SellerBill, SellerBillLine
from markx.core.brand import BRAND
from markx.notifications.models import Notification
from markx.ops import checks
from markx.orders.models import OrderItem
from markx.payments.models import CommissionRule, FeeCharge, LedgerAccount, LedgerEntry
from markx.sellers.models import Seller
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import add_to_cart, make_listing, new_idempotency_key, staff_client
from tests.money import say_where_shops_pay

MIGRATION_0028 = (
    Path(__file__).resolve().parents[2]
    / "migrations/versions/20261203_1800_commission_and_monthly_bills.py"
)
A128, A256 = 1_850_000, 2_100_000  # Alpha's two phones, in santim
CAP = 150_000  # ETB 1,500


def _migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("migration_0028", MIGRATION_0028)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def bazaar(db: Session) -> Bazaar:
    return Bazaar(db)


@pytest.fixture
def rule(db: Session, bazaar: Bazaar) -> CommissionRule:
    """The founder's rule, added exactly as the migration adds it."""
    assert _migration().add_founders_rule(db.connection()) is True
    say_where_shops_pay(db)
    found = db.scalar(select(CommissionRule))
    assert found is not None
    return found


def _order(bazaar: Bazaar, lines: dict[str, int], *, buyer: ApiClient | None = None,
           address: str | None = None) -> tuple[ApiClient, dict[str, Any], str]:  # fmt: skip
    """One part from Alpha, delivered by its rider."""
    if buyer is None or address is None:
        buyer, address = bazaar.buyer()
    for offer_id, quantity in lines.items():
        add_to_cart(buyer, offer_id, quantity)
    choices = [{"store_slug": "alpha", "method": "seller_rider"}]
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
    order = placed.json()
    return buyer, order, str(order["seller_orders"][0]["id"])


def _deliver(bazaar: Bazaar, buyer: ApiClient, order: dict[str, Any], part: str) -> None:
    base = f"/seller/{bazaar.a_id}/orders/{part}"
    for step in ("confirm", "ready", "dispatch"):
        assert bazaar.a.post(f"{base}/{step}", json={}).status_code == 200
    mine = buyer.get(f"/me/orders/{order['id']}").json()["seller_orders"][0]
    handed = bazaar.a.post(f"{base}/handover", json={"code": mine["handover_code"]})
    assert handed.status_code == 200, handed.text


def _complete(bazaar: Bazaar, buyer: ApiClient, order: dict[str, Any], part: str) -> None:
    _deliver(bazaar, buyer, order, part)
    done = buyer.post(f"/me/orders/{order['id']}/seller-orders/{part}/confirm-received")
    assert done.status_code == 200, done.text


def _shop_view(bazaar: Bazaar, part: str) -> dict[str, Any]:
    response = bazaar.a.get(f"/seller/{bazaar.a_id}/orders/{part}")
    assert response.status_code == 200, response.text
    return dict(response.json())


def _receivable(db: Session, seller_id: str) -> int:
    """What the shop owes MarkX according to the ledger: debits less credits."""
    db.rollback()
    rows = db.execute(
        select(LedgerEntry.direction, func.sum(LedgerEntry.amount_santim))
        .join(LedgerAccount, LedgerAccount.id == LedgerEntry.account_id)
        .where(LedgerAccount.code == f"seller_receivable:{seller_id}")
        .group_by(LedgerEntry.direction)
    ).all()
    sums = dict(rows)
    return int(sums.get("debit", 0)) - int(sums.get("credit", 0))


def _after_this_month() -> tuple[Any, datetime]:
    """This month (Addis Ababa time) and a moment an hour after it ends."""
    month = billing.month_of(datetime.now(UTC))
    return month, billing.month_bounds(month)[1] + timedelta(hours=1)


def _bill(db: Session, seller_id: str) -> SellerBill:
    db.rollback()
    found = db.scalar(
        select(SellerBill)
        .where(SellerBill.seller_id == uuid.UUID(seller_id))
        .order_by(SellerBill.month.desc())
    )
    assert found is not None
    return found


def _templates(db: Session) -> list[str]:
    db.rollback()
    return list(db.scalars(select(Notification.template).order_by(Notification.created_at)))


def test_the_founders_rule_is_3_percent_capped_in_every_category_digital_included(
    bazaar: Bazaar, db: Session, rule: CommissionRule
) -> None:
    assert (rule.scope, rule.payment_kind, rule.rate_bps, rule.cap_santim, rule.valid_to) == (
        "default", "direct", 300, CAP, None,
    )  # fmt: skip
    # Added once: the function finds it and adds nothing more.
    assert _migration().add_founders_rule(db.connection()) is False
    db.rollback()

    # A phone: the rule, its rate and its cap are copied onto the line.
    _order(bazaar, {bazaar.a128["id"]: 1})
    db.rollback()
    assert db.execute(
        select(OrderItem.commission_bps, OrderItem.commission_rule_id, OrderItem.commission_cap_santim)
    ).all() == [(300, rule.id, CAP)]  # fmt: skip

    # A digital item in another category: the same rule (D-115 items included).
    listing = make_listing(
        bazaar.a, bazaar.a_id, bazaar.catalog["electronics"],
        title_en="Entoto at sunrise, a licence for one print",
        description_en="A licence key for one print of the photo.",
        digital_delivery="key", quantity=0, handmade=False, price_santim=15_000,
        delivers_by_seller_rider=False, offers_shop_collection=False,
    )  # fmt: skip
    buyer, _ = bazaar.buyer()
    add_to_cart(buyer, listing["offer_id"])
    quote = buyer.post("/checkout/quote", json={"deliveries": []})
    assert quote.status_code == 200, quote.text
    placed = buyer.post(
        "/checkout",
        json={
            "deliveries": [], "payment_method": "telebirr",
            "expected_total_santim": quote.json()["grand_total_santim"],
            "idempotency_key": new_idempotency_key(),
        },
    )  # fmt: skip
    assert placed.status_code == 201, placed.text
    part = placed.json()["seller_orders"][0]["id"]
    view = _shop_view(bazaar, part)
    assert (view["fee_rate_bps"], view["estimated_fee_santim"]) == (300, 450)  # 3% of 150 birr


def test_the_shop_sees_the_fee_in_birr_before_it_accepts(
    bazaar: Bazaar, db: Session, rule: CommissionRule
) -> None:
    # 18,500 birr: 3% is 555 birr. The delivery fee is never charged (J.8).
    buyer, order, part = _order(bazaar, {bazaar.a128["id"]: 1})
    view = _shop_view(bazaar, part)
    assert view["status"] == "placed"
    assert (
        view["estimated_fee_santim"], view["fee_rate_bps"], view["fee_cap_santim"],
        view["fee_status"], view["fee_santim"],
    ) == (55_500, 300, CAP, "estimate", None)  # fmt: skip
    listed = bazaar.a.get(f"/seller/{bazaar.a_id}/orders").json()
    assert [o["estimated_fee_santim"] for o in listed if o["id"] == part] == [55_500]

    # Three phones of 21,000 birr: 3% would be 1,890 birr; the cap makes it 1,500.
    big_buyer, big_order, big_part = _order(bazaar, {bazaar.a256["id"]: 3})
    assert _shop_view(bazaar, big_part)["estimated_fee_santim"] == CAP

    # What the shop was shown is what is charged when the sale completes.
    _complete(bazaar, buyer, order, part)
    _complete(bazaar, big_buyer, big_order, big_part)
    assert (_shop_view(bazaar, part)["fee_santim"], _shop_view(bazaar, part)["fee_status"]) == (
        55_500, "charged",
    )  # fmt: skip
    db.rollback()
    charges = {
        str(c.seller_order_id): (c.amount_santim, c.cap_applied)
        for c in db.scalars(select(FeeCharge))
    }
    assert charges == {part: (55_500, False), big_part: (CAP, True)}


def test_staff_change_the_rate_with_a_new_version_that_never_changes_past_orders(
    bazaar: Bazaar, db: Session, rule: CommissionRule
) -> None:
    finance = staff_client(db, "0911000770", StaffRole.FINANCE)
    support = staff_client(db, "0911000771", StaffRole.SUPPORT)
    _, _, before = _order(bazaar, {bazaar.a128["id"]: 1})

    assert support.post("/admin/fees/rules", json={"rate_bps": 400}).status_code == 403
    assert support.get("/admin/fees/rules").status_code == 403
    yesterday = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    backdated = finance.post("/admin/fees/rules", json={"rate_bps": 400, "valid_from": yesterday})
    assert (backdated.status_code, error_code(backdated)) == (422, "fee_rule_backdated")
    typo = finance.post("/admin/fees/rules", json={"rate_bps": 3_000})  # 30%, not 3%
    assert typo.status_code == 422

    made = finance.post("/admin/fees/rules", json={"rate_bps": 400, "cap_santim": 200_000})
    assert made.status_code == 201, made.text
    assert (made.json()["rate_bps"], made.json()["in_force"]) == (400, True)
    rules = finance.get("/admin/fees/rules").json()["rules"]
    assert [(r["rate_bps"], r["cap_santim"], r["in_force"]) for r in rules] == [
        (400, 200_000, True), (300, CAP, False),
    ]  # fmt: skip

    # The order placed before keeps its 3%; one placed now is charged 4%.
    assert _shop_view(bazaar, before)["estimated_fee_santim"] == 55_500
    _, _, after = _order(bazaar, {bazaar.a128["id"]: 1})
    assert _shop_view(bazaar, after)["estimated_fee_santim"] == 74_000

    # A rule is never changed or deleted, not even by hand.
    db.rollback()
    for statement in ("update commission_rules set rate_bps = 0", "delete from commission_rules"):
        with pytest.raises(DBAPIError):
            db.execute(text(statement))
        db.rollback()
    assert db.scalar(select(func.count()).select_from(CommissionRule)) == 2
    assert (
        db.scalar(
            select(func.count()).select_from(AuditLog).where(AuditLog.action == "fee_rule.created")
        )
        == 1
    )


def test_a_sale_that_did_not_stand_costs_nothing_and_a_counted_fee_is_reversed(
    bazaar: Bazaar, db: Session, rule: CommissionRule
) -> None:
    finance = staff_client(db, "0911000770", StaffRole.FINANCE)
    support = staff_client(db, "0911000771", StaffRole.SUPPORT)
    # Declined, and cancelled by the buyer: never completed, never charged.
    _, _, declined = _order(bazaar, {bazaar.a128["id"]: 1})
    assert (
        bazaar.a.post(
            f"/seller/{bazaar.a_id}/orders/{declined}/decline", json={"reason": "Sold in the shop"}
        ).status_code
        == 200
    )
    canceller, cancelled_order, cancelled = _order(bazaar, {bazaar.a128["id"]: 1})
    assert (
        canceller.post(
            f"/me/orders/{cancelled_order['id']}/seller-orders/{cancelled}/cancel", json={}
        ).status_code
        == 200
    )
    for part in (declined, cancelled):
        assert _shop_view(bazaar, part)["fee_status"] == "none"
        refused = finance.post(
            f"/admin/seller-orders/{part}/fee-reversal",
            json={"reason": "refunded", "note": "Nothing was ever charged."},
        )
        assert (refused.status_code, error_code(refused)) == (409, "fee_not_reversible")

    # A completed sale the shop later refunded: its fee is taken back once.
    buyer, order, sold = _order(bazaar, {bazaar.a128["id"]: 1})
    _complete(bazaar, buyer, order, sold)
    assert _receivable(db, bazaar.a_id) == 55_500
    body = {"reason": "returned", "note": "The buyer brought the phone back on 3 December."}
    assert support.post(f"/admin/seller-orders/{sold}/fee-reversal", json=body).status_code == 403
    reversed_ = finance.post(f"/admin/seller-orders/{sold}/fee-reversal", json=body)
    assert reversed_.status_code == 200, reversed_.text
    assert (reversed_.json()["amount_santim"], reversed_.json()["reason"]) == (55_500, "returned")
    again = finance.post(f"/admin/seller-orders/{sold}/fee-reversal", json=body)
    assert (again.status_code, error_code(again)) == (409, "fee_already_reversed")

    assert _receivable(db, bazaar.a_id) == 0
    assert _shop_view(bazaar, sold)["fee_status"] == "reversed"
    charge = db.scalar(select(FeeCharge))
    assert charge is not None
    assert (charge.reversal_reason, charge.reversal_ledger_transaction_id is not None) == (
        "returned", True,
    )  # fmt: skip
    assert (
        db.scalar(
            select(func.count()).select_from(AuditLog).where(AuditLog.action == "fee.reversed")
        )
        == 1
    )


def test_a_monthly_bill_is_built_from_completed_sales_only(
    bazaar: Bazaar, db: Session, rule: CommissionRule
) -> None:
    finance = staff_client(db, "0911000770", StaffRole.FINANCE)
    # Alpha: two completed sales; one delivered, still in its problem window;
    # one declined; one cancelled by the buyer.
    buyer1, order1, sold1 = _order(bazaar, {bazaar.a128["id"]: 1})
    _complete(bazaar, buyer1, order1, sold1)
    buyer2, order2, sold2 = _order(bazaar, {bazaar.a256["id"]: 1})
    _complete(bazaar, buyer2, order2, sold2)
    buyer3, order3, delivered = _order(bazaar, {bazaar.a128["id"]: 1})
    _deliver(bazaar, buyer3, order3, delivered)
    _, _, declined = _order(bazaar, {bazaar.a128["id"]: 1})
    bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{declined}/decline", json={"reason": "No stock"})
    canceller, cancelled_order, cancelled = _order(bazaar, {bazaar.a256["id"]: 1})
    canceller.post(f"/me/orders/{cancelled_order['id']}/seller-orders/{cancelled}/cancel", json={})

    month, after = _after_this_month()
    db.rollback()
    assert billing.prepare_monthly_bills(db, after) == 1
    db.commit()
    assert billing.prepare_monthly_bills(db, after) == 0  # once per shop and month
    db.commit()

    bill = _bill(db, bazaar.a_id)
    assert (
        bill.status, bill.month, bill.sales_santim, bill.fees_santim, bill.reversals_santim,
        bill.credit_santim, bill.total_santim,
    ) == ("draft", month, A128 + A256, 55_500 + 63_000, 0, 0, 118_500)  # fmt: skip
    lines = db.execute(
        select(SellerBillLine.kind, SellerBillLine.seller_order_id, SellerBillLine.amount_santim)
        .where(SellerBillLine.bill_id == bill.id)
        .order_by(SellerBillLine.happened_at)
    ).all()
    assert lines == [
        ("fee", uuid.UUID(sold1), 55_500), ("fee", uuid.UUID(sold2), 63_000),
    ]  # fmt: skip
    # Beta sold nothing: no bill.
    assert db.scalar(select(func.count()).select_from(SellerBill)) == 1

    # A draft is for staff only.
    assert bazaar.a.get(f"/seller/{bazaar.a_id}/bills").json()["bills"] == []
    hidden = bazaar.a.get(f"/seller/{bazaar.a_id}/bills/{bill.id}")
    assert (hidden.status_code, error_code(hidden)) == (404, "bill_not_found")
    drafts = finance.get("/admin/bills", params={"status": "draft"}).json()["bills"]
    assert [(b["id"], b["shop_name"], b["total_santim"]) for b in drafts] == [
        (str(bill.id), "Alpha", 118_500)
    ]
    detail = finance.get(f"/admin/bills/{bill.id}").json()["bill"]
    assert [(line["kind"], line["order_code"]) for line in detail["lines"]] == [
        ("fee", order1["code"]), ("fee", order2["code"]),
    ]  # fmt: skip

    # The sale still in its problem window completes now: it is not lost,
    # it is on next month's bill, and this month's bill never changes.
    done = buyer3.post(f"/me/orders/{order3['id']}/seller-orders/{delivered}/confirm-received")
    assert done.status_code == 200, done.text
    db.rollback()
    later = billing.month_bounds(billing.next_month(month))[1] + timedelta(hours=1)
    assert billing.prepare_monthly_bills(db, later) == 1
    db.commit()
    following = _bill(db, bazaar.a_id)
    assert (following.month, following.fees_santim) == (billing.next_month(month), 55_500)
    db.refresh(bill)
    assert bill.total_santim == 118_500


def test_paying_a_bill(bazaar: Bazaar, db: Session, rule: CommissionRule) -> None:
    finance = staff_client(db, "0911000770", StaffRole.FINANCE)
    buyer, order, sold = _order(bazaar, {bazaar.a128["id"]: 1})
    _complete(bazaar, buyer, order, sold)
    _, after = _after_this_month()
    db.rollback()
    billing.prepare_monthly_bills(db, after)
    db.commit()
    bill = _bill(db, bazaar.a_id)

    not_sent = finance.post(f"/admin/bills/{bill.id}/paid", json={"method": "telebirr"})
    assert (not_sent.status_code, error_code(not_sent)) == (409, "bill_not_sent")
    # Not before the founder has written where shops pay MarkX (D-175): it says so, and stays a
    # draft that nobody is told of.
    admin = staff_client(db, "0911000772", StaffRole.SUPER_ADMIN)
    details = "/admin/settings/billing.markx_payment_details"
    assert admin.put(details, json={"value": ""}).status_code == 200
    nowhere = finance.post(f"/admin/bills/{bill.id}/send")
    assert (nowhere.status_code, error_code(nowhere)) == (409, "bill_nowhere_to_pay")
    assert (_bill(db, bazaar.a_id).status, "bill.sent" in _templates(db)) == ("draft", False)
    too_long = admin.put(details, json={"value": "9" * 301})
    assert (too_long.status_code, error_code(too_long)) == (422, "setting_invalid")
    filled = admin.put(details, json={"value": f"telebirr 0911 000 000 ({BRAND})"})
    assert filled.status_code == 200, filled.text
    sent = finance.post(f"/admin/bills/{bill.id}/send")
    assert sent.status_code == 200, sent.text
    assert sent.json()["bill"]["status"] == "sent"
    assert "bill.sent" in _templates(db)

    # The shop sees it, with where to pay MarkX.
    mine = bazaar.a.get(f"/seller/{bazaar.a_id}/bills").json()
    assert ([b["total_santim"] for b in mine["bills"]], mine["payment_details"]) == (
        [55_500],
        f"telebirr 0911 000 000 ({BRAND})",
    )
    # The overdue rule is shown with the bills (PROVISIONAL P-116-4).
    assert (mine["due_days"], mine["pause_after_days"], mine["orders_paused_since"]) == (
        14,
        7,
        None,
    )
    detail = bazaar.a.get(f"/seller/{bazaar.a_id}/bills/{bill.id}").json()
    assert detail["payment_details"] == f"telebirr 0911 000 000 ({BRAND})"
    assert [line["amount_santim"] for line in detail["bill"]["lines"]] == [55_500]
    # Another shop never sees it.
    other = bazaar.b.get(f"/seller/{bazaar.a_id}/bills/{bill.id}")
    assert other.status_code in (403, 404)

    cash = finance.post(f"/admin/bills/{bill.id}/paid", json={"method": "cash"})
    assert cash.status_code == 422
    paid = finance.post(
        f"/admin/bills/{bill.id}/paid", json={"method": "telebirr", "reference": "TB-88231"}
    )
    assert paid.status_code == 200, paid.text
    assert (paid.json()["bill"]["status"], paid.json()["bill"]["paid_method"]) == (
        "paid", "telebirr",
    )  # fmt: skip
    again = finance.post(f"/admin/bills/{bill.id}/paid", json={"method": "telebirr"})
    assert (again.status_code, error_code(again)) == (409, "bill_already_paid")

    # The ledger agrees: the shop owes nothing more.
    assert _receivable(db, bazaar.a_id) == 0
    assert bazaar.a.get(f"/seller/{bazaar.a_id}/bills").json()["bills"][0]["status"] == "paid"
    assert "bill.paid" in _templates(db)
    assert (
        db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == "bill.paid"))
        == 1
    )


def test_an_unpaid_bill_is_reminded_then_pauses_new_orders_until_it_is_paid(
    bazaar: Bazaar, db: Session, rule: CommissionRule
) -> None:
    finance = staff_client(db, "0911000770", StaffRole.FINANCE)
    buyer, order, sold = _order(bazaar, {bazaar.a128["id"]: 1})
    _complete(bazaar, buyer, order, sold)
    _, after = _after_this_month()
    db.rollback()
    billing.prepare_monthly_bills(db, after)
    db.commit()
    bill = _bill(db, bazaar.a_id)
    assert finance.post(f"/admin/bills/{bill.id}/send").status_code == 200
    bill = _bill(db, bazaar.a_id)
    assert bill.due_at is not None
    assert bill.sent_at is not None
    assert bill.due_at - bill.sent_at == timedelta(days=14)

    # Not yet due: nothing.
    assert billing.remind_and_pause(db, bill.due_at - timedelta(minutes=1)) == 0
    # On the due day: one reminder, once.
    assert billing.remind_and_pause(db, bill.due_at) == 1
    db.commit()
    assert billing.remind_and_pause(db, bill.due_at + timedelta(days=1)) == 0
    db.commit()
    assert _templates(db).count("bill.overdue") == 1

    # A buyer who had Alpha's phone in the cart before the pause.
    waiting, waiting_address = bazaar.buyer()
    add_to_cart(waiting, bazaar.a128["id"])

    # Seven days after the due day, still unpaid: new orders pause.
    db.rollback()
    assert billing.remind_and_pause(db, bill.due_at + timedelta(days=7)) == 1
    db.commit()
    paused_seller = db.get(Seller, uuid.UUID(bazaar.a_id))
    assert paused_seller is not None
    assert paused_seller.bill_paused_at is not None
    assert "bill.paused" in _templates(db)
    shop_page = bazaar.a.get(f"/seller/{bazaar.a_id}/bills").json()
    assert shop_page["orders_paused_since"] is not None

    offers = bazaar.staff.get(f"/catalog/products/{bazaar.product['slug']}/offers")
    assert {o["id"] for o in offers.json()["offers"]} == {bazaar.b128["id"]}
    newcomer, _ = bazaar.buyer()
    refused = newcomer.put(f"/cart/items/{bazaar.a128['id']}", json={"quantity": 1})
    assert (refused.status_code, error_code(refused)) == (404, "offer_not_found")
    choices = [{"store_slug": "alpha", "method": "seller_rider"}]
    blocked = waiting.post(
        "/checkout",
        json={
            "address_id": waiting_address, "deliveries": choices, "payment_method": "cash",
            "expected_total_santim": A128 + 15_000, "idempotency_key": new_idempotency_key(),
        },
    )  # fmt: skip
    assert (blocked.status_code, error_code(blocked)) == (409, "cart_item_unavailable")
    assert blocked.json()["error"]["details"]["items"][0]["reason"] == "seller_not_available"

    # Paid: the pause is lifted at once.
    paid = finance.post(f"/admin/bills/{bill.id}/paid", json={"method": "bank_transfer"})
    assert paid.status_code == 200, paid.text
    db.rollback()
    resumed = db.get(Seller, uuid.UUID(bazaar.a_id))
    assert resumed is not None
    assert resumed.bill_paused_at is None
    assert newcomer.put(f"/cart/items/{bazaar.a128['id']}", json={"quantity": 1}).status_code == 200
    _order(bazaar, {}, buyer=waiting, address=waiting_address)


def test_a_bill_never_changes_once_made(bazaar: Bazaar, db: Session, rule: CommissionRule) -> None:
    buyer, order, sold = _order(bazaar, {bazaar.a128["id"]: 1})
    _complete(bazaar, buyer, order, sold)
    _, after = _after_this_month()
    db.rollback()
    billing.prepare_monthly_bills(db, after)
    db.commit()
    bill = _bill(db, bazaar.a_id)
    for statement in (
        f"update seller_bills set total_santim = 0, fees_santim = 0 where id = '{bill.id}'",
        # A draft is never marked paid without being sent first.
        "update seller_bills set status = 'paid', sent_at = now(), due_at = now(), "
        f"paid_at = now(), paid_method = 'telebirr' where id = '{bill.id}'",
        f"delete from seller_bills where id = '{bill.id}'",
        "update seller_bill_lines set amount_santim = 1",
        "delete from seller_bill_lines",
    ):
        with pytest.raises(DBAPIError):
            db.execute(text(statement))
        db.rollback()
    assert _bill(db, bazaar.a_id).total_santim == 55_500


def test_a_fee_reversed_after_its_bill_was_sent_is_credited_on_the_next_bill(
    bazaar: Bazaar, db: Session, rule: CommissionRule
) -> None:
    finance = staff_client(db, "0911000770", StaffRole.FINANCE)
    buyer, order, sold = _order(bazaar, {bazaar.a128["id"]: 1})
    _complete(bazaar, buyer, order, sold)
    month, after = _after_this_month()
    db.rollback()
    billing.prepare_monthly_bills(db, after)
    db.commit()
    first = _bill(db, bazaar.a_id)
    assert finance.post(f"/admin/bills/{first.id}/send").status_code == 200

    # The buyer returns the phone after the bill went out.
    assert (
        finance.post(
            f"/admin/seller-orders/{sold}/fee-reversal",
            json={"reason": "refunded", "note": "The shop refunded the buyer in full."},
        ).status_code
        == 200
    )
    # Next month the shop sells another phone.
    buyer2, order2, sold2 = _order(bazaar, {bazaar.a256["id"]: 1})
    _complete(bazaar, buyer2, order2, sold2)
    db.rollback()
    later = billing.month_bounds(billing.next_month(month))[1] + timedelta(hours=1)
    assert billing.prepare_monthly_bills(db, later) == 1
    db.commit()
    second = _bill(db, bazaar.a_id)
    assert (second.fees_santim, second.reversals_santim, second.total_santim) == (
        63_000, 55_500, 7_500,
    )  # fmt: skip
    db.refresh(first)
    assert (first.status, first.total_santim) == ("sent", 55_500)  # never changed


def test_the_daily_reconciliation_covers_fees_taken_back_and_paid_bills(
    bazaar: Bazaar, db: Session, rule: CommissionRule, migrator_engine: Engine
) -> None:
    finance = staff_client(db, "0911000770", StaffRole.FINANCE)
    buyer, order, sold = _order(bazaar, {bazaar.a128["id"]: 1})
    _complete(bazaar, buyer, order, sold)
    buyer2, order2, sold2 = _order(bazaar, {bazaar.a256["id"]: 1})
    _complete(bazaar, buyer2, order2, sold2)
    _, after = _after_this_month()
    db.rollback()
    billing.prepare_monthly_bills(db, after)
    db.commit()
    bill = _bill(db, bazaar.a_id)
    assert finance.post(f"/admin/bills/{bill.id}/send").status_code == 200
    assert (
        finance.post(f"/admin/bills/{bill.id}/paid", json={"method": "telebirr"}).status_code == 200
    )
    assert (
        finance.post(
            f"/admin/seller-orders/{sold}/fee-reversal",
            json={"reason": "returned", "note": "Returned after the bill was paid."},
        ).status_code
        == 200
    )
    db.rollback()
    assert checks.fees_and_ledger(db, datetime.now(UTC)) == []
    # The shop paid 1,185 birr, then 555 of it was taken back: MarkX owes it
    # 555 birr, which its next bill credits.
    assert _receivable(db, bazaar.a_id) == -55_500

    # Something writes around the service layer (a hand edit, a bad script).
    with migrator_engine.begin() as connection:
        connection.execute(
            text("update fee_charges set reversal_ledger_transaction_id = "
                 "(select payment_ledger_transaction_id from seller_bills where id = :bill) "
                 "where seller_order_id = :part"),
            {"bill": bill.id, "part": sold},
        )  # fmt: skip
        connection.execute(
            text("update seller_bills set payment_ledger_transaction_id = null where id = :bill"),
            {"bill": bill.id},
        )
    db.rollback()
    (finding,) = checks.fees_and_ledger(db, datetime.now(UTC))
    assert finding.severity == "critical"
    assert "1 fee(s) taken back are missing from the ledger" in finding.summary
    assert "1 paid bill(s) are missing from the ledger" in finding.summary

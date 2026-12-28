"""Founding shops get 3 months free (F-34; D-117; the founder's decision of 8
December 2026).

Every shop approved during MarkX's founding period pays no fee on sales
completed in its first 3 months after approval, then the normal 3% (D-116).
The founding period ends on a day staff change in Settings (31 March 2027,
PROVISIONAL); the free months (3) are a setting too. The free months are a
version of the fee rules, one founding rule per shop that is never changed,
so no past order or bill ever changes. Before it accepts an order, a shop in
its free months sees a fee of 0 birr and the day they end; its monthly bills
show each free sale and never charge one. Shops approved before D-117,
Samson Mobile among them, count from their approval day.

Every test here fails on the code before D-117: there every shop paid 3% of
every completed sale from its approval on, and none of these settings,
fields or rules existed.
"""

from __future__ import annotations

import importlib.util
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import ModuleType

import pytest
from sqlalchemy import Engine, func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from markx.accounts.models import StaffRole
from markx.billing import founding
from markx.billing import service as billing
from markx.billing.models import SellerBill, SellerBillLine
from markx.core import settings_store
from markx.core.settings_am import DESCRIPTIONS_AM
from markx.ops import checks
from markx.orders import service as orders
from markx.orders.deadlines import ADDIS_ABABA
from markx.orders.models import OrderItem, SellerOrder
from markx.payments.models import CommissionRule, FeeCharge
from markx.sellers.models import Seller
from tests.api.test_d116_fees_and_bills import (
    A128,
    A256,
    _bill,
    _complete,
    _deliver,
    _migration,
    _order,
    _receivable,
    _shop_view,
)
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import make_seller, staff_client
from tests.money import say_where_shops_pay

# These tests run with what MarkX ships: 3 free months (F-34).
pytestmark = pytest.mark.founders_free_months

MIGRATION_0029 = (
    Path(__file__).resolve().parents[2]
    / "migrations/versions/20261209_1200_founding_free_months.py"
)


def _migration_0029() -> ModuleType:
    spec = importlib.util.spec_from_file_location("migration_0029", MIGRATION_0029)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _addis_today() -> date:
    return datetime.now(UTC).astimezone(ADDIS_ABABA).date()


def _set(founder: ApiClient, key: str, value: object) -> None:
    """A setting as the founder changes it in the admin screen."""
    changed = founder.put(f"/admin/settings/{key}", json={"value": value})
    assert changed.status_code == 200, changed.text


@pytest.fixture
def founder(db: Session) -> ApiClient:
    """A super admin of the tests' own, besides the bazaar's."""
    return staff_client(db, "0911000790", StaffRole.SUPER_ADMIN)


@pytest.fixture
def bazaar(db: Session, founder: ApiClient) -> Bazaar:
    """Alpha and Beta approved today, inside a founding period. The shipped
    period ends on 31 March 2027; it is set a year ahead here so that these
    tests keep testing the free months after that day (the shipped day is
    checked by the first test)."""
    ends = _addis_today() + timedelta(days=365)
    _set(founder, "billing.founding_period_ends", ends.isoformat())
    return Bazaar(db)


@pytest.fixture
def rule(db: Session, bazaar: Bazaar) -> CommissionRule:
    """The founder's 3% rule, added exactly as migration 0028 adds it."""
    assert _migration().add_founders_rule(db.connection()) is True
    say_where_shops_pay(db)
    found = db.scalar(select(CommissionRule).where(CommissionRule.scope == "default"))
    assert found is not None
    return found


def _founding_rule(db: Session, seller_id: str) -> CommissionRule:
    db.rollback()
    found = founding.founding_rule(db, uuid.UUID(seller_id))
    assert found is not None
    return found


def _charge(db: Session, part: str) -> FeeCharge:
    db.rollback()
    found = db.scalar(select(FeeCharge).where(FeeCharge.seller_order_id == uuid.UUID(part)))
    assert found is not None
    return found


def _same_moment(api_value: str | None, moment: datetime | None) -> bool:
    if api_value is None or moment is None:
        return api_value is None and moment is None
    return datetime.fromisoformat(api_value.replace("Z", "+00:00")) == moment


def _complete_at(db: Session, moment: datetime) -> int:
    """The scheduled job completes every delivered sale whose problem window
    has passed, at this moment (a time-travelling stand-in for the worker)."""
    db.rollback()
    done = orders.complete_after_problem_window(db, now=moment)
    db.commit()
    return done


def test_the_founder_decided_3_free_months_and_the_founding_period_is_a_setting(
    db: Session,
) -> None:
    months = settings_store.SETTINGS["billing.founding_free_months"]
    assert (months.default, months.kind, months.minimum, months.maximum) == (3, "int", 0, 12)
    assert settings_store.get_int(db, "billing.founding_free_months") == 3
    ends = settings_store.SETTINGS["billing.founding_period_ends"]
    assert (ends.default, ends.kind) == ("2027-03-31", "date")
    assert settings_store.get_date(db, "billing.founding_period_ends") == date(2027, 3, 31)
    for key in ("billing.founding_free_months", "billing.founding_period_ends"):
        assert "D-117" in settings_store.SETTINGS[key].description
        assert "D-117" in DESCRIPTIONS_AM[key]
        assert "ሱቅ" in DESCRIPTIONS_AM[key]

    # Three calendar months from the approval day, to the end of that day in
    # Addis Ababa; a day a month lacks becomes its last day (P-117-2).
    approved = datetime(2026, 12, 9, 10, 30, tzinfo=ADDIS_ABABA)
    assert founding.free_until(approved, 3) == datetime(2027, 3, 10, tzinfo=ADDIS_ABABA)
    late_november = datetime(2026, 11, 30, 23, 0, tzinfo=ADDIS_ABABA)
    assert founding.free_until(late_november, 3) == datetime(2027, 3, 1, tzinfo=ADDIS_ABABA)
    # 22:30 UTC on 31 December is already 1 January in Addis Ababa.
    new_year = datetime(2026, 12, 31, 22, 30, tzinfo=UTC)
    assert founding.free_until(new_year, 3) == datetime(2027, 4, 2, tzinfo=ADDIS_ABABA)
    # The migration counts exactly the same way.
    assert _migration_0029().free_until(late_november, 3) == founding.free_until(late_november, 3)


def test_a_sale_completed_in_the_free_months_costs_nothing(
    bazaar: Bazaar, db: Session, rule: CommissionRule
) -> None:
    # Approval made Alpha a founding shop: one rule of its own, 0%, no cap,
    # from its approval to the end of its third month.
    alpha = db.get(Seller, uuid.UUID(bazaar.a_id))
    assert alpha is not None
    assert alpha.is_founding is True
    assert alpha.verified_at is not None
    free = _founding_rule(db, bazaar.a_id)
    assert (free.scope, free.payment_kind, free.rate_bps, free.cap_santim) == (
        "founding", "direct", 0, None,
    )  # fmt: skip
    assert (free.valid_from, free.valid_to) == (
        alpha.verified_at, founding.free_until(alpha.verified_at, 3),
    )  # fmt: skip

    # Before it accepts, Alpha sees a fee of 0 birr and when its free months
    # end, and what a sale completed after that pays: 3% of 18,500 birr.
    buyer, order, part = _order(bazaar, {bazaar.a128["id"]: 1})
    view = _shop_view(bazaar, part)
    assert (view["status"], view["fee_status"], view["estimated_fee_santim"]) == (
        "placed", "estimate", 0,
    )  # fmt: skip
    assert _same_moment(view["fee_free_until"], free.valid_to)
    assert (view["fee_after_free_santim"], view["fee_rate_bps"]) == (55_500, 300)
    listed = bazaar.a.get(f"/seller/{bazaar.a_id}/orders").json()
    assert [(o["estimated_fee_santim"], o["fee_after_free_santim"]) for o in listed] == [
        (0, 55_500)
    ]
    # The order is placed with the marketplace's rule, as every order is: the
    # free months change nothing copied onto it.
    db.rollback()
    assert db.execute(
        select(OrderItem.commission_bps, OrderItem.commission_rule_id)
    ).all() == [(300, rule.id)]  # fmt: skip

    # Completed now, inside the free months: no fee, none in the ledger.
    _complete(bazaar, buyer, order, part)
    charge = _charge(db, part)
    assert (charge.amount_santim, charge.cap_applied, charge.free_rule_id) == (0, False, free.id)
    assert charge.ledger_transaction_id is None
    seller_order = db.get(SellerOrder, uuid.UUID(part))
    assert seller_order is not None
    assert seller_order.commission_santim == 0
    assert _receivable(db, bazaar.a_id) == 0
    view = _shop_view(bazaar, part)
    assert (view["fee_status"], view["fee_santim"]) == ("charged", 0)
    assert _same_moment(view["fee_free_until"], free.valid_to)
    assert view["fee_after_free_santim"] is None
    # The daily reconciliation agrees: a free sale is complete and correct.
    db.rollback()
    assert checks.fees_and_ledger(db, datetime.now(UTC)) == []


def test_a_sale_completed_after_the_free_months_pays_3_percent(
    bazaar: Bazaar, db: Session, rule: CommissionRule
) -> None:
    free = _founding_rule(db, bazaar.a_id)
    assert free.valid_to is not None
    # Placed and delivered inside the free months: shown at 0 for now...
    buyer, order, part = _order(bazaar, {bazaar.a128["id"]: 1})
    assert _shop_view(bazaar, part)["estimated_fee_santim"] == 0
    _deliver(bazaar, buyer, order, part)
    # ...but nobody confirmed it, and it completes a minute after they end.
    assert _complete_at(db, free.valid_to + timedelta(minutes=1)) == 1
    charge = _charge(db, part)
    assert (charge.amount_santim, charge.free_rule_id) == (55_500, None)
    assert charge.ledger_transaction_id is not None
    assert _receivable(db, bazaar.a_id) == 55_500
    view = _shop_view(bazaar, part)
    assert (view["fee_status"], view["fee_santim"], view["fee_free_until"]) == (
        "charged", 55_500, None,
    )  # fmt: skip
    db.rollback()
    assert checks.fees_and_ledger(db, datetime.now(UTC)) == []


def test_a_shop_approved_after_the_founding_period_pays_from_day_one(
    db: Session, founder: ApiClient
) -> None:
    # The founder moves the founding period's last day; a day that is not a
    # real day, or not written as one, is refused.
    for wrong in ("2027-02-30", "31/03/2027", "2027-3-31", 20270331, "1999-12-31", ""):
        refused = founder.put("/admin/settings/billing.founding_period_ends", json={"value": wrong})
        assert (refused.status_code, error_code(refused)) == (422, "setting_invalid"), wrong
    finance = staff_client(db, "0911000791", StaffRole.FINANCE)
    not_theirs = finance.put(
        "/admin/settings/billing.founding_period_ends", json={"value": "2027-06-30"}
    )
    assert not_theirs.status_code == 403
    yesterday = (_addis_today() - timedelta(days=1)).isoformat()
    _set(founder, "billing.founding_period_ends", yesterday)
    listed = {s["key"]: s for s in founder.get("/admin/settings").json()}
    assert (listed["billing.founding_period_ends"]["kind"],
            listed["billing.founding_period_ends"]["value"]) == ("date", yesterday)  # fmt: skip

    # Approved today, after the founding period: no free months at all.
    bazaar = Bazaar(db)
    assert _migration().add_founders_rule(db.connection()) is True
    db.commit()
    alpha = db.get(Seller, uuid.UUID(bazaar.a_id))
    assert alpha is not None
    assert alpha.is_founding is False
    assert founding.founding_rule(db, alpha.id) is None
    assert db.scalar(
        select(func.count()).select_from(CommissionRule).where(CommissionRule.scope == "founding")
    ) == 0  # fmt: skip

    buyer, order, part = _order(bazaar, {bazaar.a128["id"]: 1})
    view = _shop_view(bazaar, part)
    assert (view["estimated_fee_santim"], view["fee_free_until"], view["fee_after_free_santim"]) == (
        55_500, None, None,
    )  # fmt: skip
    _complete(bazaar, buyer, order, part)
    charge = _charge(db, part)
    assert (charge.amount_santim, charge.free_rule_id) == (55_500, None)
    assert _receivable(db, bazaar.a_id) == 55_500
    mine = bazaar.a.get(f"/seller/{bazaar.a_id}/bills").json()
    assert mine["founding_free_until"] is None


def test_a_bill_mixing_free_and_charged_sales_is_correct(
    bazaar: Bazaar, db: Session, rule: CommissionRule
) -> None:
    finance = staff_client(db, "0911000770", StaffRole.FINANCE)
    free = _founding_rule(db, bazaar.a_id)
    ends = free.valid_to
    assert ends is not None
    # A phone completed an hour before the free months end: free.
    buyer1, order1, inside = _order(bazaar, {bazaar.a128["id"]: 1})
    _deliver(bazaar, buyer1, order1, inside)
    assert _complete_at(db, ends - timedelta(hours=1)) == 1
    # Another completed an hour after they end: 3% of 21,000 birr.
    buyer2, order2, after = _order(bazaar, {bazaar.a256["id"]: 1})
    _deliver(bazaar, buyer2, order2, after)
    assert _complete_at(db, ends + timedelta(hours=1)) == 1

    # The month of the second sale is billed (the first is on no bill yet,
    # so the same bill takes it, D-116): both sales, one of them free.
    month = billing.month_of(ends + timedelta(hours=1))
    db.rollback()
    assert (
        billing.prepare_monthly_bills(db, billing.month_bounds(month)[1] + timedelta(hours=1)) == 1
    )
    db.commit()
    bill = _bill(db, bazaar.a_id)
    assert (
        bill.month, bill.sales_santim, bill.fees_santim, bill.reversals_santim,
        bill.credit_santim, bill.total_santim,
    ) == (month, A128 + A256, 63_000, 0, 0, 63_000)  # fmt: skip
    lines = db.execute(
        select(SellerBillLine.kind, SellerBillLine.seller_order_id, SellerBillLine.amount_santim)
        .where(SellerBillLine.bill_id == bill.id)
        .order_by(SellerBillLine.happened_at)
    ).all()
    assert lines == [
        ("fee", uuid.UUID(inside), 0), ("fee", uuid.UUID(after), 63_000),
    ]  # fmt: skip

    # Staff and the shop see which sale was free, and until when.
    detail = finance.get(f"/admin/bills/{bill.id}").json()["bill"]
    assert (detail["free_sales"], detail["total_santim"]) == (1, 63_000)
    assert _same_moment(detail["free_until"], ends)
    assert [(line["order_code"], line["free"], line["amount_santim"]) for line in detail["lines"]] == [
        (order1["code"], True, 0), (order2["code"], False, 63_000),
    ]  # fmt: skip
    assert finance.post(f"/admin/bills/{bill.id}/send").status_code == 200
    mine = bazaar.a.get(f"/seller/{bazaar.a_id}/bills").json()
    assert _same_moment(mine["founding_free_until"], ends)
    assert [(b["free_sales"], b["total_santim"]) for b in mine["bills"]] == [(1, 63_000)]
    shop_detail = bazaar.a.get(f"/seller/{bazaar.a_id}/bills/{bill.id}").json()["bill"]
    assert [line["free"] for line in shop_detail["lines"]] == [True, False]

    # The ledger agrees, and the shop pays for the charged sale only.
    assert _receivable(db, bazaar.a_id) == 63_000
    db.rollback()
    assert checks.fees_and_ledger(db, datetime.now(UTC)) == []
    paid = finance.post(f"/admin/bills/{bill.id}/paid", json={"method": "telebirr"})
    assert paid.status_code == 200, paid.text
    assert _receivable(db, bazaar.a_id) == 0


def test_a_month_of_free_sales_alone_gets_a_bill_with_nothing_to_pay(
    bazaar: Bazaar, db: Session, rule: CommissionRule
) -> None:
    finance = staff_client(db, "0911000770", StaffRole.FINANCE)
    buyer, order, part = _order(bazaar, {bazaar.a128["id"]: 1})
    _complete(bazaar, buyer, order, part)
    month = billing.month_of(datetime.now(UTC))
    db.rollback()
    # Alpha's free sale is billed, at 0; Beta sold nothing and gets no bill.
    assert (
        billing.prepare_monthly_bills(db, billing.month_bounds(month)[1] + timedelta(hours=1)) == 1
    )
    db.commit()
    bill = _bill(db, bazaar.a_id)
    assert (bill.sales_santim, bill.fees_santim, bill.total_santim) == (A128, 0, 0)
    assert db.scalar(select(func.count()).select_from(SellerBill)) == 1
    assert finance.post(f"/admin/bills/{bill.id}/send").status_code == 200
    shown = bazaar.a.get(f"/seller/{bazaar.a_id}/bills/{bill.id}").json()["bill"]
    assert (shown["free_sales"], shown["total_santim"], shown["status"]) == (1, 0, "sent")
    # Nothing to pay: never marked paid, never reminded, never pausing.
    refused = finance.post(f"/admin/bills/{bill.id}/paid", json={"method": "telebirr"})
    assert (refused.status_code, error_code(refused)) == (409, "bill_nothing_to_pay")
    db.rollback()
    assert billing.remind_and_pause(db, datetime.now(UTC) + timedelta(days=60)) == 0
    db.commit()
    alpha = db.get(Seller, uuid.UUID(bazaar.a_id))
    assert alpha is not None
    assert alpha.bill_paused_at is None


def test_shops_already_approved_count_as_founding_shops_from_their_approval_day(
    db: Session, founder: ApiClient, migrator_engine: Engine
) -> None:
    # Four shops approved before D-117 existed, so with no free months.
    _set(founder, "billing.founding_free_months", 0)
    bazaar = Bazaar(db)
    assert _migration().add_founders_rule(db.connection()) is True
    db.commit()
    staff = bazaar.staff
    _, gamma = make_seller(staff, "0911000003", tin="0000000003", trade_name="Gamma")
    _, delta = make_seller(staff, "0911000004", tin="0000000004", trade_name="Delta")
    assert db.scalar(
        select(func.count()).select_from(CommissionRule).where(CommissionRule.scope == "founding")
    ) == 0  # fmt: skip

    # Alpha sold a phone before D-117: 3%, billed. That never changes.
    buyer, order, sold = _order(bazaar, {bazaar.a128["id"]: 1})
    _complete(bazaar, buyer, order, sold)
    month = billing.month_of(datetime.now(UTC))
    db.rollback()
    assert (
        billing.prepare_monthly_bills(db, billing.month_bounds(month)[1] + timedelta(hours=1)) == 1
    )
    db.commit()
    billed = _bill(db, bazaar.a_id)

    # Their approval days, as the live database might hold them (the
    # migration runs on the day the founder installs it; this one on 15 April
    # 2027, so that the test means the same whenever it runs).
    approved = {
        bazaar.a_id: datetime(2027, 2, 10, 11, 0, tzinfo=ADDIS_ABABA),  # inside its 3 months
        bazaar.b_id: datetime(2026, 10, 1, 9, 0, tzinfo=ADDIS_ABABA),  # its 3 months are over
        gamma: datetime(2027, 3, 31, 23, 0, tzinfo=ADDIS_ABABA),  # the founding period's last day
        delta: datetime(2027, 4, 1, 0, 30, tzinfo=ADDIS_ABABA),  # after the founding period
    }
    with migrator_engine.begin() as connection:
        for seller_id, moment in approved.items():
            connection.execute(
                text("update sellers set verified_at = :at where id = :id"),
                {"at": moment, "id": seller_id},
            )
    db.rollback()
    installed = datetime(2027, 4, 15, 12, 0, tzinfo=ADDIS_ABABA)
    migration = _migration_0029()
    assert migration.add_founding_months(db.connection(), installed) == 2
    db.commit()
    assert migration.add_founding_months(db.connection(), installed) == 0  # once only
    db.commit()

    founding_shops = {
        str(s.id): s.is_founding for s in db.scalars(select(Seller)) if s.verified_at is not None
    }
    assert founding_shops == {bazaar.a_id: True, bazaar.b_id: True, gamma: True, delta: False}
    rules = {
        str(r.seller_id): (r.rate_bps, r.valid_from, r.valid_to)
        for r in db.scalars(select(CommissionRule).where(CommissionRule.scope == "founding"))
    }
    assert rules == {
        bazaar.a_id: (0, installed, datetime(2027, 5, 11, tzinfo=ADDIS_ABABA)),
        gamma: (0, installed, datetime(2027, 7, 1, tzinfo=ADDIS_ABABA)),
    }

    # Alpha's sale and bill from before are untouched...
    assert (_charge(db, sold).amount_santim, _charge(db, sold).free_rule_id) == (55_500, None)
    db.refresh(billed)
    assert (billed.fees_santim, billed.total_santim) == (55_500, 55_500)
    # ...and its next sale, completed inside its free months, is free.
    buyer2, order2, next_sale = _order(bazaar, {bazaar.a256["id"]: 1})
    _deliver(bazaar, buyer2, order2, next_sale)
    assert _complete_at(db, installed + timedelta(days=5)) == 1
    assert _charge(db, next_sale).amount_santim == 0
    assert _receivable(db, bazaar.a_id) == 55_500


def test_a_shops_free_months_never_move_and_cannot_be_edited(
    bazaar: Bazaar, db: Session, founder: ApiClient, rule: CommissionRule
) -> None:
    alpha_free = _founding_rule(db, bazaar.a_id)
    before = (alpha_free.valid_from, alpha_free.valid_to)
    # The founder gives later founding shops one free month: Alpha keeps its
    # three; a shop approved now gets one.
    _set(founder, "billing.founding_free_months", 1)
    _, gamma = make_seller(bazaar.staff, "0911000003", tin="0000000003", trade_name="Gamma")
    alpha_after = _founding_rule(db, bazaar.a_id)
    assert (alpha_after.valid_from, alpha_after.valid_to) == before
    gamma_free = _founding_rule(db, gamma)
    assert gamma_free.valid_to == founding.free_until(gamma_free.valid_from, 1)
    # With no free months, a shop approved now pays from day one.
    _set(founder, "billing.founding_free_months", 0)
    _, delta = make_seller(bazaar.staff, "0911000004", tin="0000000004", trade_name="Delta")
    db.rollback()
    assert founding.founding_rule(db, uuid.UUID(delta)) is None

    # Staff who see the fee rules see each founding shop's free months.
    finance = staff_client(db, "0911000770", StaffRole.FINANCE)
    listed = finance.get("/admin/fees/rules").json()["rules"]
    shops = sorted(
        (r["shop_name"], r["rate_bps"], r["in_force"]) for r in listed if r["scope"] == "founding"
    )
    assert shops == [("Alpha", 0, True), ("Beta", 0, True), ("Gamma", 0, True)]
    marketplace = [(r["rate_bps"], r["in_force"]) for r in listed if r["scope"] == "default"]
    assert marketplace == [(300, True)]

    # Nobody changes free months by hand, adds a second set, makes them cost
    # something or last forever, or charges for a free sale.
    db.rollback()
    for statement in (
        f"update commission_rules set valid_to = valid_to + interval '1 year' "
        f"where id = '{alpha_free.id}'",
        f"delete from commission_rules where id = '{alpha_free.id}'",
        "insert into commission_rules (id, scope, payment_kind, seller_id, rate_bps, valid_from, "
        f"valid_to) values (gen_random_uuid(), 'founding', 'direct', '{bazaar.a_id}', 0, now(), "
        "now() + interval '1 day')",
        "insert into commission_rules (id, scope, payment_kind, seller_id, rate_bps, valid_from, "
        f"valid_to) values (gen_random_uuid(), 'founding', 'direct', '{delta}', 300, now(), "
        "now() + interval '1 day')",
        "insert into commission_rules (id, scope, payment_kind, seller_id, rate_bps, valid_from) "
        f"values (gen_random_uuid(), 'founding', 'direct', '{delta}', 0, now())",
    ):
        with pytest.raises(DBAPIError):
            db.execute(text(statement))
        db.rollback()
    buyer, order, part = _order(bazaar, {bazaar.a128["id"]: 1})
    _complete(bazaar, buyer, order, part)
    db.rollback()
    with pytest.raises(DBAPIError):
        db.execute(
            text("update fee_charges set amount_santim = 100 where seller_order_id = :part"),
            {"part": part},
        )
    db.rollback()
    assert _charge(db, part).amount_santim == 0

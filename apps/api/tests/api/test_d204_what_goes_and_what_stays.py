"""D-204: each thing that stands in the way, each that goes and each that stays, one by one. Every
rule of `leaving/service.py` and of `markx_forget` has a test here that fails without it."""

from __future__ import annotations

import io
import json
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import (
    AccountDeletion,
    Session,
    StaffMember,
    TelegramRemoval,
    User,
    UserStatus,
)
from markx.audit.models import AuditLog
from markx.billing.models import SellerBill
from markx.catalog.models import ProductRequest
from markx.core.db import session_scope
from markx.core.storage import StoredFileMissing, get_private_storage
from markx.leaving import __main__ as program
from markx.notifications.models import Notification, Phone
from markx.orders import service as orders
from markx.orders.models import (
    DigitalPayment,
    KeptOrder,
    KeptOrderNews,
    OrderMessage,
    OrderStatusEvent,
    PhoneConfirmation,
    SellerOrder,
)
from markx.questions.models import ProductQuestion
from markx.sellers.models import BuyerPaymentAccount, Seller, SellerPayoutAccount, Store
from markx.trust.models import DisputeCase, DisputeMessage, ProblemPhoto, Report
from markx.worker.outbox import drain
from tests.api.test_d108_guest_checkout import _alpha_part, _guest_order, _split, _stored
from tests.api.test_d115_digital import _digital
from tests.api.test_d116_fees_and_bills import _complete, _migration
from tests.api.test_d119_email_sign_in import _buyer_with_an_order
from tests.api.test_d132_paying_for_a_digital_item import (
    Bought,
    _ask_for_help,
    _not_received,
    _say_paid,
)
from tests.api.test_d204_deleting_the_own_account import (
    A_DAY,
    EMAIL,
    RIDER,
    _ask,
    _bought,
    _due,
    _found,
    _run,
)
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import checkout, image_bytes, say_where_buyers_pay
from tests.money import say_where_shops_pay

OWN = "the words that only Selam wrote"
THEIRS = "the words that only the shop wrote"


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _me(client: ApiClient) -> uuid.UUID:
    return uuid.UUID(client.get("/me").json()["id"])


def _gone(client: ApiClient, db: DbSession) -> None:
    asked = _ask(client)
    assert asked.status_code == 200, asked.text
    _due(db)
    assert _run() == 1
    db.rollback()
    db.expire_all()


# -- what stands in the way -----------------------------------------------------------------------------


def test_a_finished_order_that_is_not_paid_holds_for_thirty_days(
    bazaar: Bazaar, db: DbSession
) -> None:
    buyer, order = _buyer_with_an_order(bazaar, EMAIL)
    part = str(order["seller_orders"][0]["id"])
    _complete(bazaar, buyer, order, part)
    assert [one["code"] for one in buyer.get("/me/deletion").json()["orders"]] == [order["code"]]
    assert error_code(_ask(buyer)) == "something_is_open"
    # A shop that never writes it down keeps nobody for ever.
    for days, left in ((29, 1), (31, 0)):
        db.execute(
            update(SellerOrder)
            .where(SellerOrder.id == part)
            .values(completed_at=datetime.now(UTC) - timedelta(days=days))
        )
        db.commit()
        assert len(buyer.get("/me/deletion").json()["orders"]) == left, days
    assert _ask(buyer).status_code == 200


def _closed(bazaar: Bazaar) -> ApiClient:
    assert bazaar.b.post(f"/seller/{bazaar.b_id}/close").status_code == 200
    assert bazaar.b.get("/me/deletion").json()["bills"] == []
    return bazaar.b


@pytest.mark.parametrize("status", ["sent", "draft"])
def test_a_bill_of_a_closed_shop_is_paid_first(bazaar: Bazaar, db: DbSession, status: str) -> None:
    owner, now = _closed(bazaar), datetime.now(UTC)
    bill = SellerBill(
        seller_id=uuid.UUID(bazaar.b_id), month=date(2026, 11, 1), status=status,
        sales_santim=300_000, fees_santim=9_000, reversals_santim=0, credit_santim=0,
        total_santim=9_000, sent_at=now if status == "sent" else None,
        due_at=now + timedelta(days=14) if status == "sent" else None,
    )  # fmt: skip
    db.add(bill)
    db.commit()
    said = owner.get("/me/deletion").json()["bills"]
    assert [one["seller_id"] for one in said] == [bazaar.b_id]
    assert error_code(_ask(owner, None)) == "something_is_open"


def test_fees_on_no_bill_yet_and_a_problem_of_a_closed_shop_hold_too(
    bazaar: Bazaar, db: DbSession
) -> None:
    assert _migration().add_founders_rule(db.connection()) is True  # 3%
    say_where_shops_pay(db)
    buyer, order = _buyer_with_an_order(bazaar, EMAIL)
    part = str(order["seller_orders"][0]["id"])
    _complete(bazaar, buyer, order, part)
    db.execute(
        update(SellerOrder)
        .where(SellerOrder.id == part)
        .values(completed_at=datetime.now(UTC) - timedelta(hours=1))
    )
    db.execute(update(Seller).where(Seller.id == bazaar.a_id).values(status="closed"))
    db.commit()
    said = bazaar.a.get("/me/deletion").json()
    assert (said["shops"], [one["seller_id"] for one in said["bills"]]) == ([], [bazaar.a_id])
    assert error_code(_ask(bazaar.a, None)) == "something_is_open"
    db.add(
        DisputeCase(
            seller_order_id=uuid.UUID(part), opened_by_user_id=_me(buyer), problem_type="damaged",
            description="Broken at one corner.", decision_due_at=datetime.now(UTC),
        )
    )  # fmt: skip
    db.commit()
    said = bazaar.a.get("/me/deletion").json()["problems"]
    assert [(one["code"], one["seller_id"]) for one in said] == [(order["code"], bazaar.a_id)]


def test_a_staff_session_asks_for_nothing(bazaar: Bazaar, db: DbSession) -> None:
    """Staff powers and one's own account never mix in one session, also of who is staff no more."""
    db.execute(update(StaffMember).values(is_active=True))
    db.commit()
    who = _me(bazaar.staff)
    refused = bazaar.staff.post("/me/deletion")
    assert (refused.status_code, error_code(refused)) == (403, "customer_session_required")
    db.rollback()
    assert db.scalar(select(AccountDeletion.id).where(AccountDeletion.user_id == who)) is None


def test_whoever_is_shut_out_does_not_come_back_as_somebody_new(
    bazaar: Bazaar, db: DbSession
) -> None:
    buyer, _, _ = _bought(bazaar)
    me = _me(buyer)
    assert _ask(buyer).status_code == 200
    db.execute(update(User).where(User.id == me).values(status=UserStatus.BLOCKED.value))
    db.commit()
    _due(db)
    assert _run() == 0
    db.expire_all()
    assert db.get_one(User, me).email == EMAIL
    db.execute(update(User).where(User.id == me).values(status=UserStatus.ACTIVE.value))
    db.commit()
    assert _run() == 1


# -- what goes, and what somebody else wrote ----------------------------------------------------------------


def test_every_word_of_the_buyer_goes_and_every_word_of_the_others_stays(
    bazaar: Bazaar, db: DbSession
) -> None:
    buyer, _order, part_id = _bought(bazaar)
    me, part, now = _me(buyer), uuid.UUID(part_id), datetime.now(UTC)
    owner = _me(bazaar.a)
    store = get_private_storage()
    for key in ("problem-photos/hers.webp", "problem-photos/theirs.webp"):
        store.put(key, image_bytes("WEBP"), "image/webp")
    case = DisputeCase(
        seller_order_id=part, opened_by_user_id=me, problem_type="damaged", description=OWN,
        status="resolved", stage="done", resolved_at=now, decision="no_action",
        decision_reason=THEIRS, decision_due_at=now,
    )  # fmt: skip
    db.add(case)
    db.flush()
    for who, said, user, key in (
        ("buyer", OWN, me, "problem-photos/hers.webp"), ("seller", THEIRS, owner, "problem-photos/theirs.webp"),
    ):  # fmt: skip
        db.add_all(
            [
                OrderMessage(
                    seller_order_id=part, author_type=who, author_user_id=user, body=said,
                    created_at=now,
                ),
                DisputeMessage(case_id=case.id, author_type=who, author_user_id=user, body=said),
                ProblemPhoto(
                    case_id=case.id, author_type=who, uploaded_by_user_id=user, file_key=key, width=1,
                    height=1, size_bytes=9,
                ),
            ]
        )  # fmt: skip
    db.add_all(
        [
            PhoneConfirmation(
                seller_order_id=part, reached="Selam herself", phone="0911555001",
                status_before="ready", confirmed_by_user_id=_me(bazaar.staff), confirmed_at=now,
            ),
            ProductQuestion(
                product_id=uuid.UUID(bazaar.product["id"]), seller_id=uuid.UUID(bazaar.a_id),
                asker_user_id=me, body="Has it two SIM cards?", idempotency_key=str(uuid.uuid4()),
            ),
            Report(
                target_type="product", target_id=uuid.UUID(bazaar.product["id"]),
                reporter_user_id=me, reason="counterfeit",
            ),
            ProductRequest(query="a red kettle", note=OWN, contact_phone="+251911555001", user_id=me),
            Phone(
                endpoint="https://push.example.com/selam", point=b"\x04" + b"p" * 64,
                secret=b"s" * 16, language="en", origin="http://localhost:3000", key_ref="k" * 16,
                user_id=me, created_at=now, said_yes_at=now, session_id=db.scalar(
                    select(Session.id).where(Session.user_id == me).limit(1)
                ),
            ),
            TelegramRemoval(
                user_id=me, telegram_id=777_000_111, was_connected=True, route="staff",
                status="waiting_for_staff", asked_at=now,
            ),
        ]
    )  # fmt: skip
    db.commit()
    _gone(buyer, db)
    drain(limit=None)
    assert (
        _found(
            db, OWN, "Selam herself", "911555001", "push.example.com/selam", "777000111", but=A_DAY
        )
        == []
    )
    # Nobody else lost a word, a photo or an answer.
    for model in (OrderMessage, DisputeMessage):
        assert sorted(db.scalars(select(model.body))) == sorted(["—", THEIRS]), model
    assert db.scalars(select(ProblemPhoto.file_key)).all() == ["problem-photos/theirs.webp"]
    assert store.get("problem-photos/theirs.webp")
    with pytest.raises(StoredFileMissing):
        store.get("problem-photos/hers.webp")
    assert db.scalars(select(ProductQuestion.body)).all() == ["Has it two SIM cards?"]
    for column in (
        ProductQuestion.asker_user_id, Report.reporter_user_id, ProductRequest.user_id,
    ):  # fmt: skip
        assert db.scalars(select(column)).all() == [None], column
    # Nobody can take that Telegram account off any more, or call it back.
    assert db.scalars(select(TelegramRemoval.status)).all() == ["refused"]


def test_what_was_written_about_a_digital_payment_goes(bazaar: Bazaar, db: DbSession) -> None:
    say_where_buyers_pay(bazaar.a, bazaar.a_id, "0911222333")
    bought = Bought(bazaar, _digital(bazaar, "key")["offer_id"])
    assert _say_paid(bought).status_code == 200
    assert _not_received(bought).status_code == 200
    asked = _ask_for_help(bought, OWN)
    assert asked.status_code == 200, asked.text
    assert bought.pay(digital_keys={bought.item_id: "ABCD-EFGH"}).status_code == 200
    with session_scope() as session:
        orders.complete_after_problem_window(session, now=datetime.now(UTC) + timedelta(days=9))
    asked = bought.buyer.post("/me/deletion")
    assert asked.status_code == 200, asked.text
    _due(db)
    assert _run() == 1
    assert _found(db, OWN) == []
    # What the buyer was told, and what the shop answered, stays with the books.
    db.rollback()
    assert db.scalar(select(DigitalPayment.problem_reported_at)) is not None


def test_whoever_bought_there_keeps_their_order_when_the_shops_owner_goes(
    bazaar: Bazaar, db: DbSession
) -> None:
    """Somebody else paid for a key: the page with it stays theirs, without where it was paid."""
    say_where_buyers_pay(bazaar.a, bazaar.a_id, "0911222333")
    bought = Bought(bazaar, _digital(bazaar, "key")["offer_id"])
    assert bought.pay(digital_keys={bought.item_id: "ABCD-EFGH"}).status_code == 200
    with session_scope() as session:
        orders.complete_after_problem_window(session, now=datetime.now(UTC) + timedelta(days=9))
    assert bazaar.a.post(f"/seller/{bazaar.a_id}/close").status_code == 200
    _gone_without(bazaar.a, db)
    page = bought.buyer.get(f"/me/orders/{bought.order['id']}")
    assert page.status_code == 200, page.text
    assert "ABCD-EFGH" in page.text
    (part,) = page.json()["seller_orders"]
    assert part["digital_payment"] is None or part["digital_payment"]["pay_to"] is None
    assert bazaar.staff.get(f"/admin/orders/{bought.order['code']}").status_code == 200


def test_why_a_buyer_cancelled_goes_and_why_a_shop_declined_stays(
    bazaar: Bazaar, db: DbSession
) -> None:
    buyer, order = _buyer_with_an_order(bazaar, EMAIL)
    part = str(order["seller_orders"][0]["id"])
    ended = buyer.post(
        f"/me/orders/{order['id']}/seller-orders/{part}/cancel", json={"reason": OWN}
    )
    assert ended.status_code == 200, ended.text
    _gone(buyer, db)
    assert _found(db, OWN) == []
    said = db.execute(select(OrderStatusEvent.to_status, OrderStatusEvent.reason)).all()
    assert ("cancelled", "—") in [tuple(one) for one in said]
    assert db.scalar(select(SellerOrder.closed_reason)) == "cancelled_by_buyer"
    # And no move of an order can be changed in another way.
    for statement in (
        "update order_status_events set reason = 'x'", "delete from order_status_events",
    ):  # fmt: skip
        with pytest.raises(DBAPIError):
            db.execute(text(statement))
        db.rollback()


def test_a_closed_shop_says_nowhere_how_to_reach_or_to_pay_its_owner(
    bazaar: Bazaar, db: DbSession
) -> None:
    owner, shop = bazaar.b, uuid.UUID(bazaar.b_id)
    name, number = "Kebede Worku Alemu", "0911444555"
    say_where_buyers_pay(owner, bazaar.b_id, number)
    db.execute(update(BuyerPaymentAccount).values(account_name=name))
    db.add(
        SellerPayoutAccount(
            seller_id=shop, kind="bank", provider_name="CBE", account_name=name,
            account_number_encrypted=b"1000123456789", account_last4="6789",
            effective_from=datetime.now(UTC), created_by_user_id=_me(owner),
        )
    )  # fmt: skip
    db.commit()
    said = owner.patch(
        f"/seller/{bazaar.b_id}/store",
        json={"description": f"Ask for {name}, {number}", "telegram_channel": "@kebede_worku"},
    )
    assert said.status_code == 200, said.text
    # The record of actions is never changed: so the words themselves do not stand in it.
    db.rollback()
    assert db.scalar(select(AuditLog.id).where(AuditLog.action == "store.update")) is not None
    assert _found(db, name, "kebede_worku", but=("stores", "seller_buyer_payment_accounts", "seller_payout_accounts")) == []  # fmt: skip
    assert owner.post(f"/seller/{bazaar.b_id}/close").status_code == 200
    _gone(owner, db) if owner.get("/me").json()["has_password"] else _gone_without(owner, db)
    assert _found(db, name, number.lstrip("0"), "kebede_worku", but=A_DAY) == []
    for table in (BuyerPaymentAccount, SellerPayoutAccount):
        rows = db.execute(
            select(table.account_number_encrypted, table.account_last4).where(
                table.seller_id == shop
            )
        ).all()
        assert {tuple(row) for row in rows} == {(b"", "")}, table
    # Its books stay, and so does the page of it for staff.
    kept = db.get_one(Seller, shop)
    assert kept.tin == "0000000002"
    assert db.scalar(select(Store.name).where(Store.seller_id == shop))
    assert bazaar.staff.get(f"/admin/sellers/{bazaar.b_id}").status_code == 200


def _gone_without(client: ApiClient, db: DbSession) -> None:
    asked = client.post("/me/deletion")
    assert asked.status_code == 200, asked.text
    _due(db)
    assert _run() == 1
    db.rollback()
    db.expire_all()


# -- a guest hears of it -------------------------------------------------------------------------------------


def _finished_guest(bazaar: Bazaar, db: DbSession) -> tuple[str, dict[str, str], str]:
    _, placed = _guest_order(bazaar)
    path, params = _split(placed["tracking_path"])
    order = _stored(db, placed["order_code"])
    base = f"/seller/{bazaar.a_id}/orders/{_alpha_part(db, order).id}"
    for step in ("confirm", "ready", "dispatch"):
        assert bazaar.a.post(f"{base}/{step}", json={}).status_code == 200
    code = ApiClient().get(path, params=params).json()["seller_orders"][0]["handover_code"]
    assert bazaar.a.post(f"{base}/handover", json={"code": code}).status_code == 200
    with session_scope() as session:
        orders.complete_after_problem_window(session, now=datetime.now(UTC) + timedelta(days=4))
    assert bazaar.a.post(f"{base}/payment", json={"method": "cash"}).status_code == 200
    db.add(
        KeptOrder(
            order_id=order.id, channel="telegram", telegram_id=555_123, language="am",
            created_at=datetime.now(UTC),
        )
    )  # fmt: skip
    db.commit()
    return path, params, placed["order_code"]


def test_a_guest_is_told_where_they_wanted_the_news(bazaar: Bazaar, db: DbSession) -> None:
    """Whoever has the link can ask: a rider, or somebody it was passed on to."""
    path, params, code = _finished_guest(bazaar, db)
    assert ApiClient().post(f"{path}/deletion", params=params).status_code == 200
    db.rollback()
    told = db.scalars(select(KeptOrderNews)).all()
    assert [(one.template, one.status) for one in told] == [("order.deletion_asked", "pending")]
    drain(limit=None)
    db.expire_all()
    news = db.scalars(select(KeptOrderNews)).one()
    assert news.status in {"accepted", "failed"}, news.reason
    from markx.notifications import order_email_texts

    for language, press in (("en", "Do not delete"), ("am", "አይሰረዝ")):
        said = " ".join(
            order_email_texts.lines("order.deletion_asked", {"order_code": code}, language)
        )
        assert press in said
        assert code in said
        assert code in order_email_texts.subject("order.deletion_asked", code, language)


def test_a_guest_who_called_it_back_hears_nothing_late(bazaar: Bazaar, db: DbSession) -> None:
    path, params, _ = _finished_guest(bazaar, db)
    page = ApiClient()
    assert page.post(f"{path}/deletion", params=params).status_code == 200
    assert page.delete(f"{path}/deletion", params=params).status_code == 200
    drain(limit=None)
    db.rollback()
    assert [(one.status, one.reason) for one in db.scalars(select(KeptOrderNews))] == [
        ("skipped", "no_longer_true")
    ]


# -- after an older backup -----------------------------------------------------------------------------------


def _again(client_id: uuid.UUID, monkeypatch: pytest.MonkeyPatch) -> None:
    line = {"user_id": str(client_id), "done_at": "2026-12-01T09:00:00+00:00"}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(line)))
    monkeypatch.setattr("sys.argv", ["leaving", "again"])
    assert program.main() == 0


def test_a_shop_that_was_open_in_the_backup_does_not_sell_without_an_owner(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    _again(_me(bazaar.b), monkeypatch)
    db.rollback()
    shop = db.get_one(Seller, uuid.UUID(bazaar.b_id))
    assert (shop.status, shop.contact_phone) == ("closed", "")


def test_one_with_open_orders_there_is_stopped(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    buyer, _ = _buyer_with_an_order(bazaar, EMAIL)
    _again(_me(bazaar.a), monkeypatch)
    db.rollback()
    shop = db.get_one(Seller, uuid.UUID(bazaar.a_id))
    assert (shop.status, shop.contact_phone != "") == ("suspended", True)
    assert db.scalar(select(Store.description).where(Store.seller_id == shop.id)) == ""
    address = str(buyer.get("/me/addresses").json()[0]["id"])
    refused = buyer.put(f"/cart/items/{bazaar.a128['id']}", json={"quantity": 1})
    assert refused.is_error or checkout(buyer, address, RIDER).is_error
    # Once staff have closed it, how to reach its owner goes too, with the next look.
    db.execute(update(Seller).where(Seller.id == shop.id).values(status="closed"))
    db.commit()
    _run()
    db.expire_all()
    assert db.get_one(Seller, uuid.UUID(bazaar.a_id)).contact_phone == ""


def test_the_owner_of_an_account_is_told_what_was_asked(bazaar: Bazaar, db: DbSession) -> None:
    buyer, _, _ = _bought(bazaar)
    assert _ask(buyer).status_code == 200
    db.rollback()
    told = db.scalars(select(Notification.template).where(Notification.user_id == _me(buyer)))
    assert "auth.deletion_asked" in told.all()

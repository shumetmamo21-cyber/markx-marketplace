"""D-204: a person deletes the own account, or what an order without an account says of them.

Every test here fails on the code before D-204, where nobody could. The strongest of them reads the
whole database afterwards, every table and every column, and finds the person nowhere.
"""

from __future__ import annotations

import io
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import (
    AccountDeletion,
    GatePhoto,
    Session,
    StaffMember,
    StaffRole,
    User,
    UserStatus,
)
from markx.audit.models import AuditLog
from markx.core.db import session_scope
from markx.core.storage import StoredFileMissing, get_private_storage
from markx.leaving import __main__ as program
from markx.leaving import service
from markx.notifications.models import Notification, Outbox
from markx.orders import service as orders
from markx.orders.models import Order, SellerOrder
from markx.sellers.models import Seller, SellerMember
from markx.worker.outbox import drain
from tests.api.test_d107_release1_features import _upload
from tests.api.test_d108_guest_checkout import (
    GUEST_PHONE,
    _alpha_part,
    _guest_order,
    _split,
    _stored,
)
from tests.api.test_d116_fees_and_bills import _complete
from tests.api.test_d119_email_sign_in import PASSWORD, _buyer_with_an_order, _sign_in
from tests.api.test_d183_nobody_gets_stuck import handed_over
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import add_to_cart, checkout, join_team

EMAIL = "selam@example.com"
RIDER = {"alpha": "seller_rider"}
# How often somebody tried: gone a day later by itself (`ops.retention`), long before the seven.
A_DAY = ("rate_limit_counters",)
# Everything that says who it was: the account's name, number, address and way to the door.
SAYS_WHO = ("Abebe Kebede", EMAIL, "911555001", "Sara Bekele", "Edna Mall", "Call when you reach")


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _bought(bazaar: Bazaar) -> tuple[ApiClient, dict[str, Any], str]:
    """An account that bought a phone, and nothing of it is open any more."""
    buyer, order = _buyer_with_an_order(bazaar, EMAIL)
    part = str(order["seller_orders"][0]["id"])
    _complete(bazaar, buyer, order, part)
    paid = bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{part}/payment", json={"method": "cash"})
    assert paid.status_code == 200, paid.text
    return buyer, order, part


def _ask(client: ApiClient, password: str | None = PASSWORD) -> Any:
    if password is not None:
        proved = client.post("/me/prove", json={"password": password})
        if proved.status_code != 200:
            return proved
    return client.post("/me/deletion")


def _due(db: DbSession) -> None:
    """Seven days later."""
    db.execute(
        update(AccountDeletion).values(
            asked_at=AccountDeletion.asked_at - timedelta(days=8),
            goes_at=AccountDeletion.goes_at - timedelta(days=8),
        )
    )
    db.commit()


def _run() -> int:
    with session_scope() as db:
        return service.do_due(db, datetime.now(UTC))


def _found(db: DbSession, *words: str, but: tuple[str, ...] = ()) -> list[str]:
    """Every table in which one of these words still stands."""
    db.rollback()
    tables = db.scalars(
        text("select tablename from pg_tables where schemaname = 'public' order by tablename")
    ).all()
    found = []
    for table in tables:
        for word in words:
            row = db.scalar(
                text(f'select t::text from "{table}" t where t::text ilike :word limit 1'),
                {"word": f"%{word}%"},
            )
            if row is not None and table not in but:
                found.append(f"{table}: {word}: {row[:300]}")
    return found


# -- asking, and calling it back -------------------------------------------------------------------


def test_the_password_or_a_fresh_sign_in_and_then_seven_days(bazaar: Bazaar, db: DbSession) -> None:
    buyer, _, _ = _bought(bazaar)
    me = uuid.UUID(buyer.get("/me").json()["id"])
    db.execute(update(Session).values(created_at=Session.created_at - timedelta(hours=2)))
    db.commit()
    assert buyer.get("/me/deletion").json()["goes_at"] is None
    assert error_code(_ask(buyer, None)) == "account_password_required"
    assert _ask(buyer, "not the password at all").status_code == 400
    assert db.scalar(select(AccountDeletion.id)) is None
    asked = _ask(buyer)
    assert asked.status_code == 200, asked.text
    goes = datetime.fromisoformat(asked.json()["goes_at"])
    assert timedelta(days=6, hours=23) < goes - datetime.now(UTC) <= timedelta(days=7)
    assert asked.json()["wait_days"] == 7
    # The owner is told, wherever they hear from MarkX.
    db.rollback()
    told = db.scalars(select(Notification.template).where(Notification.user_id == me)).all()
    assert told.count("auth.deletion_asked") == 1
    # Asked twice is asked once, and nothing goes before its time.
    assert _ask(buyer).json()["goes_at"] == asked.json()["goes_at"]
    assert _run() == 0
    assert buyer.get("/me").json()["name"] == "Abebe Kebede"
    # Until then nothing new can be ordered; one press keeps the account, and everything is as before.
    address = str(buyer.get("/me/addresses").json()[0]["id"])
    add_to_cart(buyer, bazaar.a128["id"], 1)
    refused = checkout(buyer, address, RIDER)
    assert (refused.status_code, error_code(refused)) == (409, "account_going")
    kept = buyer.delete("/me/deletion")
    assert kept.status_code == 200
    assert kept.json()["goes_at"] is None
    _due(db)
    assert _run() == 0
    assert checkout(buyer, address, RIDER).status_code == 201
    db.rollback()
    assert db.scalars(
        select(AuditLog.action)
        .where(AuditLog.action.like("account.deletion%"))
        .order_by(AuditLog.occurred_at)
    ).all() == ["account.deletion_asked", "account.deletion_called_back"]


def test_not_while_an_order_or_a_problem_is_open(bazaar: Bazaar, db: DbSession) -> None:
    buyer, order = _buyer_with_an_order(bazaar, EMAIL)
    part = str(order["seller_orders"][0]["id"])
    said = buyer.get("/me/deletion").json()
    assert [one["code"] for one in said["orders"]] == [order["code"]]
    refused = _ask(buyer)
    assert (refused.status_code, error_code(refused)) == (409, "something_is_open")
    handed_over(bazaar, buyer, order)
    # Delivered is not finished: something may still be wrong with it.
    assert len(buyer.get("/me/deletion").json()["orders"]) == 1
    problem = buyer.post(
        f"/me/orders/{order['id']}/seller-orders/{part}/problem",
        json={"problem_type": "damaged", "description": "The glass is broken at one corner."},
    )
    assert problem.status_code in (200, 201), problem.text
    said = buyer.get("/me/deletion").json()
    assert [one["code"] for one in said["problems"]] == [order["code"]]
    assert _ask(buyer).status_code == 409


def test_what_is_opened_in_the_seven_days_is_finished_first(bazaar: Bazaar, db: DbSession) -> None:
    buyer, _, _ = _bought(bazaar)
    assert _ask(buyer).status_code == 200
    _due(db)
    # Somebody of MarkX has made them a member of staff since.
    who = uuid.UUID(buyer.get("/me").json()["id"])
    db.add(StaffMember(user_id=who, role=StaffRole.OPERATIONS.value, password_hash="x"))
    db.commit()
    assert _run() == 0
    assert buyer.get("/me").json()["name"] == "Abebe Kebede"
    db.execute(update(StaffMember).where(StaffMember.user_id == who).values(is_active=False))
    db.commit()
    assert _run() == 1
    assert buyer.get("/me").status_code == 401


def test_not_the_only_owner_of_a_shop_and_not_staff(bazaar: Bazaar, db: DbSession) -> None:
    said = bazaar.a.get("/me/deletion").json()
    assert [one["name"] for one in said["shops"]] == ["Alpha"]
    assert error_code(_ask(bazaar.a, None)) == "something_is_open"
    assert bazaar.staff.get("/me/deletion").json()["staff"] is True
    refused = _ask(bazaar.staff, None)
    assert refused.status_code == 403
    db.rollback()
    assert db.scalar(select(AccountDeletion.id)) is None


# -- what goes, and what stays ---------------------------------------------------------------------


def test_afterwards_the_database_says_nowhere_who_it_was(bazaar: Bazaar, db: DbSession) -> None:
    buyer, order, part = _bought(bazaar)
    me = uuid.UUID(buyer.get("/me").json()["id"])
    address = str(buyer.get("/me/addresses").json()[0]["id"])
    assert _upload(buyer, address).status_code == 200
    buyer.get("/search", params={"q": "samsung galaxy of abebe"})
    review = buyer.post(
        f"/me/orders/{order['id']}/items/{order['seller_orders'][0]['items'][0]['id']}/review",
        json={"product_rating": 4, "seller_rating": 5, "body": "A good phone for the price."},
    )
    db.rollback()
    before = db.execute(
        select(SellerOrder.total_santim, SellerOrder.commission_santim, SellerOrder.status).where(
            SellerOrder.id == part
        )
    ).one()
    photo = db.scalar(select(GatePhoto.file_key))
    assert photo is not None
    assert get_private_storage().get(photo)
    assert _found(db, *SAYS_WHO)  # the search below finds what is there
    link = db.get_one(Order, uuid.UUID(order["id"]))
    tracked = order.get("tracking_path") or ""
    assert link.address_snapshot["recipient_name"] == "Sara Bekele"

    assert _ask(buyer).status_code == 200
    _due(db)
    assert _run() == 1
    drain(limit=None)

    assert _found(db, *SAYS_WHO, but=A_DAY) == []
    with pytest.raises(StoredFileMissing):
        get_private_storage().get(photo)
    assert buyer.get("/me").status_code == 401
    assert _sign_in(ApiClient(), EMAIL).status_code == 401
    db.expire_all()
    gone = db.get_one(User, me)
    assert gone.status == UserStatus.DELETED
    assert (gone.name, gone.phone, gone.email, gone.password_hash) == (None,) * 4
    # The order, its money and the record of it are as they were; so is where it went, by town.
    stays = db.get_one(Order, uuid.UUID(order["id"]))
    assert stays.forgotten_at is not None
    assert stays.address_snapshot["zone_code"] == "bole"
    assert (
        db.execute(
            select(
                SellerOrder.total_santim, SellerOrder.commission_santim, SellerOrder.status
            ).where(SellerOrder.id == part)
        ).one()
        == before
    )
    seen = bazaar.a.get(f"/seller/{bazaar.a_id}/orders/{part}")
    assert seen.status_code == 200, seen.text
    assert seen.json()["order_code"] == order["code"]
    assert bazaar.staff.get(f"/admin/orders/{order['code']}").status_code == 200
    assert bazaar.a.get(f"/seller/{bazaar.a_id}/customers").status_code == 200
    assert review.status_code == 201, review.text
    if review.is_success:
        assert (
            "A good phone for the price."
            in ApiClient().get(f"/catalog/products/{bazaar.product['slug']}/reviews").text
        )
    if tracked:
        path, params = _split(tracked)
        assert ApiClient().get(path, params=params).status_code == 404
    # A second pass finds nothing left to do, and the address is free for a new account.
    assert _run() == 0
    again = ApiClient(ip="203.0.113.77").post(
        "/auth/email/register",
        json={"name": "Somebody", "email": EMAIL, "password": PASSWORD, "language": "en"},
    )
    assert again.status_code == 201, again.text


def test_a_member_of_a_shop_leaves_it_and_the_owner_hears_no_name(
    bazaar: Bazaar, db: DbSession
) -> None:
    member = ApiClient()
    member.sign_in("0911777001")
    join_team(bazaar.a, bazaar.a_id, member)
    renamed = member.patch("/me", json={"name": "Hanna Girma"})
    assert renamed.status_code == 200, renamed.text
    me = uuid.UUID(member.get("/me").json()["id"])
    assert _ask(member, None).status_code == 200
    _due(db)
    assert _run() == 1
    assert _found(db, "Hanna Girma", but=("audit_log", *A_DAY)) == []
    assert _found(db, "911777001", but=("audit_log", *A_DAY)) == []
    db.rollback()
    row = db.scalar(select(SellerMember).where(SellerMember.user_id == me))
    assert row is not None
    assert row.is_active is False
    owner = db.scalar(
        select(SellerMember.user_id).where(
            SellerMember.seller_id == bazaar.a_id, SellerMember.role == "owner"
        )
    )
    told = db.scalars(select(Notification.template).where(Notification.user_id == owner)).all()
    assert "seller.team_left" in told


def test_a_closed_shop_keeps_its_books_and_no_number(bazaar: Bazaar, db: DbSession) -> None:
    owner = bazaar.b
    assert owner.post(f"/seller/{bazaar.b_id}/close").status_code == 200
    assert _ask(owner, None).status_code == 200, _ask(owner, None).text
    _due(db)
    assert _run() == 1
    db.rollback()
    shop = db.get_one(Seller, uuid.UUID(bazaar.b_id))
    assert (shop.contact_phone, shop.shop_address) == ("", "—")
    assert shop.tin == "0000000002"
    assert bazaar.staff.get(f"/admin/sellers/{bazaar.b_id}").status_code == 200


# -- an order without an account -------------------------------------------------------------------


def test_a_guest_asks_the_same_for_an_order(bazaar: Bazaar, db: DbSession) -> None:
    _, placed = _guest_order(bazaar)
    path, params = _split(placed["tracking_path"])
    page = ApiClient()
    assert error_code(page.post(f"{path}/deletion", params=params)) == "something_is_open"
    part = _alpha_part(db, _stored(db, placed["order_code"]))
    base = f"/seller/{bazaar.a_id}/orders/{part.id}"
    for step in ("confirm", "ready", "dispatch"):
        assert bazaar.a.post(f"{base}/{step}", json={}).status_code == 200
    code = page.get(path, params=params).json()["seller_orders"][0]["handover_code"]
    assert bazaar.a.post(f"{base}/handover", json={"code": code}).status_code == 200
    with session_scope() as session:
        orders.complete_after_problem_window(session, now=datetime.now(UTC) + timedelta(days=4))
    assert bazaar.a.post(f"{base}/payment", json={"method": "cash"}).status_code == 200
    # Nobody without the order's own link.
    wrong = {**params, "signature": "x" * 43}
    assert page.post(f"{path}/deletion", params=wrong).status_code == 404
    asked = page.post(f"{path}/deletion", params=params)
    assert asked.status_code == 200, asked.text
    assert page.delete(f"{path}/deletion", params=params).json()["goes_at"] is None
    assert page.post(f"{path}/deletion", params=params).json()["goes_at"] is not None
    _due(db)
    assert _run() == 1
    number = GUEST_PHONE.lstrip("0")
    assert (
        _found(db, "Guest Buyer", number, "Bole post office", "Call when you are", but=A_DAY) == []
    )
    assert page.get(path, params=params).status_code == 404
    order = _stored(db, placed["order_code"])
    assert (order.guest_phone, order.guest_network_hash, order.guest_browser_hash) == (None,) * 3
    assert bazaar.a.get(base).status_code == 200


def test_of_an_order_with_an_account_only_the_account_decides(
    bazaar: Bazaar, db: DbSession
) -> None:
    buyer, order, _ = _bought(bazaar)
    path, params = _split(buyer.get(f"/me/orders/{order['id']}").json()["tracking_path"])
    assert ApiClient().post(f"{path}/deletion", params=params).status_code == 404


# -- the database itself, two at once, and after a backup ------------------------------------------


def test_nothing_protected_goes_before_its_time(bazaar: Bazaar, db: DbSession) -> None:
    buyer, _, _ = _bought(bazaar)
    address = str(buyer.get("/me/addresses").json()[0]["id"])
    assert _upload(buyer, address).status_code == 200
    assert _ask(buyer).status_code == 200
    db.rollback()
    deletion = db.scalar(select(AccountDeletion.id))
    for statement in (
        f"select markx_forget('{deletion}')",
        "delete from gate_photos",
        "update gate_photos set width = 1",
        f"delete from account_deletions where id = '{deletion}'",
        "update order_messages set body = 'x'",
    ):
        with pytest.raises(DBAPIError):
            db.execute(text(statement))
        db.rollback()
    assert db.scalar(select(GatePhoto.id)) is not None


def test_an_order_in_the_same_moment_is_seen_or_refused(bazaar: Bazaar, db: DbSession) -> None:
    buyer, _, _ = _bought(bazaar)
    address = str(buyer.get("/me/addresses").json()[0]["id"])
    for _ in range(3):
        add_to_cart(buyer, bazaar.a128["id"], 1)
        other = ApiClient(ip="203.0.113.10")
        assert _sign_in(other, EMAIL).status_code == 200
        with ThreadPoolExecutor(2) as both:
            ordered = both.submit(checkout, buyer, address, RIDER)
            asked = both.submit(_ask, other)
        answers = {"order": ordered.result(), "gone": asked.result()}
        came = (answers["order"].status_code, answers["gone"].status_code)
        assert came in {(201, 409), (409, 200)}, came
        if came[0] == 201:
            order = answers["order"].json()
            part = str(order["seller_orders"][0]["id"])
            _complete(bazaar, buyer, order, part)
            bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{part}/payment", json={"method": "cash"})
        else:
            assert buyer.delete("/me/deletion").status_code == 200


def test_after_an_older_backup_whoever_was_deleted_is_deleted_again(
    bazaar: Bazaar,
    db: DbSession,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """As the backup knows it: the account is there with everything, and nobody asked for anything;
    since then an order of it is even open again."""
    buyer, order = _buyer_with_an_order(bazaar, EMAIL)
    me = buyer.get("/me").json()["id"]
    gone = "2026-12-01T09:00:00+00:00"
    lines = [
        {"user_id": me, "done_at": gone},
        {"user_id": str(uuid.uuid4()), "done_at": gone},  # came after the backup
        {"order_id": str(uuid.uuid4()), "done_at": gone},
    ]
    for said in ("deleted again: 1 of 3", "deleted again: 0 of 3"):
        monkeypatch.setattr("sys.stdin", io.StringIO("\n".join(map(json.dumps, lines))))
        monkeypatch.setattr("sys.argv", ["leaving", "again"])
        assert program.main() == 0
        assert said in capsys.readouterr().out
    assert _found(db, *SAYS_WHO, but=A_DAY) == []
    assert buyer.get("/me").status_code == 401
    db.rollback()
    assert db.scalar(select(Order.forgotten_at).where(Order.id == order["id"])) is not None


def test_one_that_goes_wrong_keeps_nobody_else_waiting(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    clients = []
    for number in ("0911777011", "0911777012"):
        client = ApiClient()
        client.sign_in(number)
        assert _ask(client, None).status_code == 200
        clients.append(client)
    _due(db)
    broken = uuid.UUID(clients[0].get("/me").json()["id"])
    forget = service._forget_person

    def sometimes(session: DbSession, user: User, now: datetime) -> None:
        if user.id == broken:
            raise RuntimeError("a table nobody thought of")
        forget(session, user, now)

    monkeypatch.setattr(service, "_forget_person", sometimes)
    assert _run() == 1
    with pytest.raises(RuntimeError):  # and once it is alone, the job says so
        _run()
    monkeypatch.undo()
    assert _run() == 1
    db.rollback()
    assert db.scalar(select(Outbox.id).where(Outbox.topic == "files.gone")) is None

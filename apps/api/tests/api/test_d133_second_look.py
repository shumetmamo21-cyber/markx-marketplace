"""The second look before real customers (D-133): what was repaired.

* Where buyers pay, and the payout account, change only with the account's
  password or a sign-in of the last ten minutes.
* A listing that staff took down, or whose shop does not trade, is not shown:
  not its page, its words, its photos, nor in search.
* A fee that was taken back is not owed in the exports, and is no income on
  the dashboard.
* Staff decide nothing about their own shop's listing; what they open with
  people's names and numbers in it is written down.
* A shop's name is not MarkX's, nor another trading shop's.
* Photos are decoded one at a time.

Every test here fails on the code before D-133.
"""

from __future__ import annotations

import csv
import io
import threading
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import Session, StaffRole
from markx.audit.models import AuditLog
from markx.core import images
from markx.sellers.models import BuyerPaymentAccount, SellerPayoutAccount
from markx.trust.conflict import REFUSED_ACTION
from markx.worker.runner import run_once
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import (
    add_to_cart,
    image_bytes,
    join_team,
    make_listing,
    payout_body,
    staff_client,
    start_application,
)
from tests.money import complete_sale

EMAIL, PASSWORD = "almaz@example.com", "a long enough password"
PAY_HERE = {"kind": "telebirr", "account_name": "Abebe Electronics", "account_number": "0911000999"}


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _signed_in_ago(db: DbSession, client: ApiClient, minutes: float) -> None:
    me = client.get("/me").json()["id"]
    db.execute(
        update(Session)
        .where(Session.user_id == me)
        .values(created_at=datetime.now(UTC) - timedelta(minutes=minutes))
    )
    db.commit()


# == where money goes needs proof =================================================================


@pytest.mark.parametrize("what", ["buyer-payment-account", "payout-account"])
def test_where_money_goes_needs_the_password_or_a_recent_sign_in(
    bazaar: Bazaar, db: DbSession, what: str
) -> None:
    owner, path = bazaar.a, f"/seller/{bazaar.a_id}/{what}"
    table: Any = BuyerPaymentAccount if what == "buyer-payment-account" else SellerPayoutAccount
    body = PAY_HERE if what == "buyer-payment-account" else payout_body(account_number="1000999")

    def rows() -> int:
        db.rollback()
        return int(
            db.scalar(select(func.count()).select_from(table).where(table.seller_id == bazaar.a_id))
            or 0
        )

    before = rows()
    # An account without a password signs in again.
    _signed_in_ago(db, owner, 10.5)
    refused = owner.put(path, json=body)
    assert (refused.status_code, error_code(refused)) == (403, "recent_sign_in_required")
    assert rows() == before
    _signed_in_ago(db, owner, 9.5)
    assert owner.put(path, json=body).status_code == 200
    assert rows() == before + 1

    # One with a password types it.
    added = owner.post("/me/email", json={"email": EMAIL, "password": PASSWORD})
    assert added.status_code == 200, added.text
    _signed_in_ago(db, owner, 60)
    other = {**body, "account_name": "Somebody Else"}
    for password in (None, ""):
        sent = other if password is None else {**other, "password": password}
        refused = owner.put(path, json=sent)
        assert refused.status_code == 422
    assert error_code(owner.put(path, json=other)) == "account_password_required"
    wrong = owner.put(path, json={**other, "password": "not the right one"})
    assert (wrong.status_code, error_code(wrong)) == (400, "current_password_wrong")
    assert rows() == before + 1
    right = owner.put(path, json={**other, "password": PASSWORD})
    assert right.status_code == 200, right.text
    assert rows() == before + 2
    # Guessing is limited, as everywhere the password is asked for.
    for i in range(12):
        last = owner.put(path, json={**body, "password": f"wrong {i}"})
    assert last.status_code == 429
    assert owner.put(path, json={**body, "password": PASSWORD}).status_code == 429
    assert rows() == before + 2


def test_only_the_first_payout_account_of_an_application_needs_no_proof(
    bazaar: Bazaar, db: DbSession
) -> None:
    applicant, seller_id = start_application(bazaar.staff, "0911000051", tin="0000000009")
    path = f"/seller/{seller_id}/payout-account"
    _signed_in_ago(db, applicant, 45)
    assert applicant.put(path, json=payout_body()).status_code == 200
    # From then on it is a change.
    refused = applicant.put(path, json=payout_body(account_number="1000777"))
    assert (refused.status_code, error_code(refused)) == (403, "recent_sign_in_required")
    # Where buyers pay is asked for the first time too: they pay to it at once.
    refused = applicant.put(f"/seller/{seller_id}/buyer-payment-account", json=PAY_HERE)
    assert (refused.status_code, error_code(refused)) == (403, "recent_sign_in_required")
    applicant.sign_in("0911000051")
    assert applicant.put(path, json=payout_body(account_number="1000777")).status_code == 200


# == a listing stands and falls with its shop =====================================================


def _seen(client: ApiClient, listing: dict[str, Any]) -> dict[str, bool]:
    """Where a visitor finds the listing."""
    slug = listing["slug"]
    category = client.get("/search", params={"q": "", "lang": "en", "limit": 50}).json()["results"]
    found = client.get("/search", params={"q": listing["title"], "lang": "en"}).json()["results"]
    return {
        "page": client.get(f"/catalog/products/{slug}").status_code == 200,
        "offers": client.get(f"/catalog/products/{slug}/offers").status_code == 200,
        "photos": client.get(f"/catalog/products/{slug}/images").status_code == 200,
        "reviews": client.get(f"/catalog/products/{slug}/reviews").status_code == 200,
        "prices": client.get(f"/catalog/products/{slug}/price-history").status_code == 200,
        "browsing": slug in {card["slug"] for card in category},
        "search": slug in {card["slug"] for card in found},
    }


def _worker() -> None:
    run_once(datetime.now(UTC) + timedelta(seconds=1), jobs=())


def _staff_say_shown(bazaar: Bazaar, product_id: str) -> tuple[bool, bool]:
    one = bazaar.staff.get(f"/admin/catalog/products/{product_id}").json()["shown_to_buyers"]
    rows = bazaar.staff.get("/admin/catalog/products", params={"limit": 100}).json()
    return one, next(row["shown_to_buyers"] for row in rows if row["id"] == product_id)


def test_a_listing_that_staff_took_down_is_shown_to_nobody(bazaar: Bazaar) -> None:
    listing = make_listing(
        bazaar.a, bazaar.a_id, bazaar.catalog["phones"], title_en="Hand made olive bowl"
    )
    _worker()
    visitor = ApiClient()
    assert set(_seen(visitor, listing).values()) == {True}
    assert _staff_say_shown(bazaar, listing["product_id"]) == (True, True)

    offer = f"/admin/offers/{listing['offer_id']}"
    assert bazaar.staff.post(f"{offer}/remove", json={"reason": "Counterfeit"}).status_code == 200
    assert set(_seen(visitor, listing).values()) == {False}, "at once, before the worker's pass"
    _worker()
    assert set(_seen(visitor, listing).values()) == {False}
    assert _staff_say_shown(bazaar, listing["product_id"]) == (False, False)
    # Nor does its shop bring new photos to it meanwhile.
    photos = f"/seller/{bazaar.a_id}/listings/{listing['product_id']}/photos"
    added = bazaar.a.post(photos, files={"file": ("p.png", image_bytes(), "image/png")})
    assert (added.status_code, error_code(added)) == (409, "offer_removed_by_staff")
    # The other products, and what the shop itself sees, stay as they were.
    assert visitor.get(f"/catalog/products/{bazaar.product['slug']}").status_code == 200
    mine = bazaar.a.get(f"/seller/{bazaar.a_id}/listings/{listing['product_id']}")
    assert (mine.status_code, mine.json()["removed_by_staff"]) == (200, True)

    assert bazaar.staff.post(f"{offer}/restore", json={"reason": "It is real"}).status_code == 200
    assert _seen(visitor, listing)["page"]
    added = bazaar.a.post(photos, files={"file": ("p.png", image_bytes(), "image/png")})
    assert added.status_code in (201, 202), added.text


def test_the_listings_of_a_suspended_shop_are_not_shown_until_it_trades_again(
    bazaar: Bazaar,
) -> None:
    listing = make_listing(
        bazaar.a, bazaar.a_id, bazaar.catalog["phones"], title_en="Hand made olive bowl"
    )
    _worker()
    visitor = ApiClient()
    assert set(_seen(visitor, listing).values()) == {True}
    seller = f"/admin/sellers/{bazaar.a_id}"
    assert bazaar.staff.post(f"{seller}/suspend", json={"reason": "Fraud"}).status_code == 200
    assert set(_seen(visitor, listing).values()) == {False}
    # The product both shops sell stays.
    assert visitor.get(f"/catalog/products/{bazaar.product['slug']}").status_code == 200
    assert bazaar.staff.post(f"{seller}/reinstate", json={"reason": "Cleared"}).status_code == 200
    _worker()
    assert set(_seen(visitor, listing).values()) == {True}


# == fees that were taken back =====================================================================


def _csv(client: ApiClient, kind: str) -> list[dict[str, str]]:
    today = datetime.now(UTC).date()
    response = client.get(
        f"/admin/exports/{kind}",
        params={
            "first_day": str(today - timedelta(days=2)),
            "last_day": str(today + timedelta(days=1)),
        },
    )
    assert response.status_code == 200, response.text
    return list(csv.DictReader(io.StringIO(response.text.lstrip("﻿"))))


def test_a_fee_that_was_taken_back_is_not_owed_and_no_income(bazaar: Bazaar, db: DbSession) -> None:
    part = complete_sale(bazaar, db)
    finance = staff_client(db, "0911000770", StaffRole.FINANCE)

    def figures() -> tuple[Any, ...]:
        (fee,), (order,) = _csv(finance, "fees"), _csv(finance, "seller-orders")
        shown = bazaar.staff.get("/admin/dashboard", params={"days": 7}).json()["fees_santim"]
        back = fee["taken_back_at_addis"] != ""
        return fee["fee_santim"], fee["fee_owed_santim"], back, order["fee_owed_etb"], shown

    assert figures() == ("55500", "55500", False, "555.00", 55_500)
    taken = finance.post(
        f"/admin/seller-orders/{part}/fee-reversal",
        json={"reason": "returned", "note": "The buyer brought the phone back."},
    )
    assert taken.status_code == 200, taken.text
    assert figures() == ("55500", "0", True, "0.00", 0)


# == staff: their own shop, and what they opened ==================================================


def test_staff_close_no_report_and_remove_no_photo_of_their_own_shops_listing(
    bazaar: Bazaar, db: DbSession
) -> None:
    insider, outsider = (staff_client(db, f"091100030{i}") for i in (1, 2))
    themselves = ApiClient()
    themselves.sign_in("0911000301")
    join_team(bazaar.a, bazaar.a_id, themselves)
    listing = make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["phones"])
    product = listing["product_id"]
    told = ApiClient().post(
        "/reports", json={"target_type": "product", "target_id": product, "reason": "prohibited"}
    )
    assert told.status_code == 201, told.text
    report = bazaar.staff.get("/admin/reports").json()[0]["id"]
    photo = bazaar.staff.get(f"/admin/catalog/products/{product}/images").json()[0]["id"]
    closing = (f"/admin/reports/{report}/resolve", {"outcome": "dismissed", "note": "Looks fine"})
    removing = (f"/admin/catalog/images/{photo}/remove", {"reason": "Not a photo of the item"})
    for path, body in (closing, removing):
        refused = insider.post(path, json=body)
        assert (refused.status_code, error_code(refused)) == (403, "conflict_of_interest"), path
    db.rollback()
    assert (
        db.scalar(
            select(func.count()).select_from(AuditLog).where(AuditLog.action == REFUSED_ACTION)
        )
        == 2
    )
    for path, body in (closing, removing):
        assert outsider.post(path, json=body).status_code == 200, path


def test_what_staff_open_is_written_down_and_finance_sees_no_way_to_reach_the_buyer(
    bazaar: Bazaar, db: DbSession
) -> None:
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, bazaar.a128["id"], 1)
    choices = [{"store_slug": "alpha", "method": "seller_rider"}]
    quote = buyer.post("/checkout/quote", json={"address_id": address, "deliveries": choices})
    placed = buyer.post(
        "/checkout",
        json={"address_id": address, "deliveries": choices, "payment_method": "cash",
              "expected_total_santim": quote.json()["grand_total_santim"],
              "idempotency_key": "second-look-0001"},
    ).json()  # fmt: skip
    support = staff_client(db, "0911000303", StaffRole.SUPPORT)
    finance = staff_client(db, "0911000304", StaffRole.FINANCE)
    for _ in range(3):
        seen = support.get(f"/admin/orders/{placed['code']}")
        assert seen.status_code == 200
    whole = seen.json()["address"]
    assert whole["phone"]
    assert whole["recipient_name"]
    less = finance.get(f"/admin/orders/{placed['code']}").json()
    hidden = {
        key for key, value in whole.items() if value is not None and less["address"][key] is None
    }
    assert {"phone", "landmark"} <= hidden
    assert not {"recipient_name", "area_name_en", "zone_code"} & hidden
    assert less["grand_total_santim"] == placed["grand_total_santim"]
    for _ in range(2):
        assert bazaar.staff.get(f"/admin/sellers/{bazaar.a_id}").status_code == 200
    db.rollback()
    lines = db.execute(
        select(AuditLog.action, AuditLog.target_id, func.count())
        .where(AuditLog.action.in_(("order.viewed", "seller.viewed")))
        .group_by(AuditLog.action, AuditLog.target_id, AuditLog.actor_user_id)
    ).all()
    # Once an hour for each person and thing; approving Alpha opened it too.
    assert sorted(map(tuple, lines)) == sorted(
        [("order.viewed", placed["id"], 1)] * 2
        + [("seller.viewed", bazaar.a_id, 1), ("seller.viewed", bazaar.b_id, 1)]
    )


# == a shop's name ================================================================================


def test_a_shop_takes_no_name_that_buyers_would_take_for_somebody_else(bazaar: Bazaar) -> None:
    path = f"/seller/{bazaar.a_id}/store"
    before = bazaar.a.get(path).json()["name"]
    for name, code in (
        ("MarkX Official", "store_name_ours"),
        ("M a r k - X", "store_name_ours"),
        ("Märkx shop", "store_name_ours"),
        ("ማርክኤክስ", "store_name_ours"),
        ("beta", "store_name_taken"),
        ("  BETA. ", "store_name_taken"),
        ("Bet\u200ba", "store_name_invalid"),
        ("B\u0435ta", "store_name_invalid"),  # a Cyrillic letter
        ("...", "store_name_invalid"),
    ):
        refused = bazaar.a.patch(path, json={"name": name})
        assert (refused.status_code in (409, 422), error_code(refused)) == (True, code), name
        assert bazaar.a.get(path).json()["name"] == before
    for name in ("Alpha & Sons (Bole) №1", "አልፋ ኤሌክትሮኒክስ", "Beta Two"):
        done = bazaar.a.patch(path, json={"name": name})
        assert (done.status_code, done.json()["name"]) == (200, name)
    # What else is saved with an unchanged name is saved as before.
    saved = bazaar.b.patch(
        f"/seller/{bazaar.b_id}/store", json={"name": "Beta", "working_hours": "9 to 5"}
    )
    assert (saved.status_code, saved.json()["working_hours"]) == (200, "9 to 5")


# == photos, one at a time ========================================================================


def test_photos_are_decoded_one_at_a_time_and_too_many_are_asked_to_wait(
    bazaar: Bazaar, monkeypatch: pytest.MonkeyPatch
) -> None:
    buyers = [bazaar.buyer() for _ in range(3)]
    at_once, most, guard = 0, 0, threading.Lock()
    begun, go = threading.Event(), threading.Event()
    real = images._decode

    def slow(data: bytes) -> Any:
        nonlocal at_once, most
        with guard:
            at_once += 1
            most = max(most, at_once)
        begun.set()
        go.wait(10)
        with guard:
            at_once -= 1
        return real(data)

    monkeypatch.setattr(images, "_decode", slow)
    monkeypatch.setattr(images, "WAIT_SECONDS", 0.3)
    answers: list[Any] = []

    def send(buyer: ApiClient, address: str) -> Any:
        photo = {"file": ("gate.png", image_bytes(), "image/png")}
        answers.append(buyer.post(f"/me/addresses/{address}/gate-photo", files=photo))
        return answers[-1]

    senders = [threading.Thread(target=send, args=one) for one in buyers]
    for sender in senders:
        sender.start()
    assert begun.wait(10)
    for _ in range(100):
        if len(answers) == 2:
            break
        threading.Event().wait(0.05)
    # The two that waited too long are told so, and nothing of theirs is kept.
    assert [(a.status_code, error_code(a)) for a in answers] == [(503, "pictures_busy")] * 2
    go.set()
    for sender in senders:
        sender.join(20)
    assert (most, answers[-1].status_code) == (1, 200)
    # Nobody's turn was lost.
    assert [send(*one).status_code for one in buyers] == [200, 200, 200]

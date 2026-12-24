"""Who asks for a product gets an answer (D-140): staff read what people asked for,
answer it, and shops read what staff released, and nothing about anybody.

Every test here fails on the code before D-140.
"""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffMember, StaffRole, User
from markx.audit.models import AuditLog
from markx.catalog.models import Product, ProductRequest, ProductWish
from markx.core import settings_store
from markx.notifications import texts
from markx.notifications.models import Notification
from markx.notifications.push import read_dev_push_outbox
from markx.ops import retention
from markx.search import requests
from markx.sellers.models import SellerMember
from markx.telegram_bot import keyboards
from markx.worker.outbox import drain
from tests.bazaar import A_PHONE, Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import staff_client

LEFT = "0911445566"
STORED = "+251911445566"


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _ask(who: ApiClient, query: str, *, note: str | None = None, phone: str | None = None) -> str:
    asked = who.post(
        "/product-requests", json={"query": query, "note": note, "contact_phone": phone}
    )
    assert asked.status_code == 201, asked.text
    return str(asked.json()["id"])


def _list(staff: ApiClient, status: str = "open") -> dict[str, Any]:
    answer = staff.get("/admin/product-requests", params={"status": status})
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def _groups(staff: ApiClient, status: str = "open") -> list[dict[str, Any]]:
    return list(_list(staff, status)["groups"])


def _answer(staff: ApiClient, request_id: str, *, until: str = "2100-01-01T00:00:00Z",
            **more: Any) -> Any:  # fmt: skip
    body = {"request_id": request_id, "seen_until": until, **more}
    return staff.post("/admin/product-requests/answer", json=body)


def _slug(db: DbSession) -> str:
    db.rollback()
    return str(db.scalars(select(Product.slug).where(Product.status == "approved").limit(1)).one())


def _told(db: DbSession, prefix: str = "request.") -> list[Notification]:
    db.rollback()
    return list(
        db.scalars(
            select(Notification)
            .where(Notification.template.startswith(prefix), Notification.channel == "in_app")
            .order_by(Notification.id)
        )
    )


# == the staff's list ========================================================================


def test_the_same_words_are_one_wish_and_what_most_people_ask_for_comes_first(
    bazaar: Bazaar, db: DbSession
) -> None:
    guest = ApiClient(ip="198.51.100.21")
    _ask(guest, "Blender Kenwood")
    for number, words in enumerate(("Sewing machine", "sewing  MACHINE!", " sewing-machine ")):
        _ask(ApiClient(ip=f"198.51.100.3{number}"), words)
    # Letters that sound the same are the same word.
    _ask(guest, "ሠዓት", phone=LEFT)
    _ask(guest, "ሰዓት", phone=LEFT)
    listed = [(g["words"].strip().lower()[:6], g["asked"], len(g["requests"])) for g in
              _groups(bazaar.staff)]  # fmt: skip
    assert listed == [("sewing", 3, 3), ("ሰዓት", 1, 2), ("blende", 1, 1)]
    # A plus or a sharp makes another product.
    for words in ("Galaxy S23", "Galaxy S23+", "C++ book", "C# book", "S23 galaxy"):
        assert requests.wish_of(words) != requests.wish_of("Galaxy S23") or words == "Galaxy S23"
    assert requests.wish_of("C++ book") != requests.wish_of("C# book")
    assert requests.wish_of("???") == "???"


def test_people_are_counted_not_presses_and_a_number_that_goes_changes_nothing(
    bazaar: Bazaar, db: DbSession
) -> None:
    buyer, _ = bazaar.buyer()
    for _ in range(4):
        _ask(ApiClient(ip="198.51.100.40"), "Kettle")
        _ask(ApiClient(ip="198.51.100.41"), "Kettle", phone=LEFT)
    _ask(ApiClient(ip="198.51.100.42"), "Kettle", phone=LEFT)
    asked = [_ask(buyer, "Kettle"), _ask(buyer, "kettle")][0]
    (group,) = _groups(bazaar.staff)
    assert (group["asked"], len(group["requests"]), group["more_requests"]) == (3, 11, 0)
    bazaar.staff.post(f"/admin/product-requests/{asked}/release", json={"words": "Kettle"})
    path = f"/seller/{bazaar.a_id}/wishes"
    assert bazaar.a.get(path).json() == [{"words": "Kettle", "asked": 3}]
    assert _answer(bazaar.staff, asked, answer="not_yet").json() == {"answered": 11}
    retention.prune(db, datetime.now(UTC) + timedelta(days=91))
    db.commit()
    assert bazaar.a.get(path).json() == [{"words": "Kettle", "asked": 3}]
    # That day ended the staff's session too, so the list itself is asked.
    assert requests.groups(db, which="answered")["groups"][0]["asked"] == 3


def test_a_request_from_before_gets_its_wish_and_counts_as_one(
    bazaar: Bazaar, db: DbSession
) -> None:
    """Also one that the version before this one writes after a rollback."""
    _ask(ApiClient(), "sewing machine")
    for words in ("Sewing-machine", "Car", "Shoes"):
        db.add(ProductRequest(query=words))
    db.commit()
    listed = [(g["words"].lower().replace("-", " "), g["asked"]) for g in _groups(bazaar.staff)]
    assert listed[0] == ("sewing machine", 2)
    assert sorted(listed[1:]) == [("car", 1), ("shoes", 1)]


def test_very_many_requests_from_before_never_stand_as_one(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Named a few at a time, but all of them before anybody sees or answers one."""
    monkeypatch.setattr(requests, "_NAMED_AT_ONCE", 2)
    rows = [ProductRequest(query=f"thing {number}") for number in range(5)]
    db.add_all(rows)
    db.commit()
    first = str(rows[0].id)
    assert _answer(bazaar.staff, first, answer="not_yet").json() == {"answered": 1}
    assert [g["asked"] for g in _groups(bazaar.staff)] == [1, 1, 1, 1]
    db.add_all([ProductRequest(query="Car"), ProductRequest(query="Shoes")])
    db.commit()
    shoes = db.scalars(select(ProductRequest.id).where(ProductRequest.query == "Shoes")).one()
    db.commit()
    done = bazaar.staff.post(f"/admin/product-requests/{shoes}/release", json={"words": "Shoes"})
    assert done.status_code == 200
    db.rollback()
    assert db.scalars(select(ProductWish.wish)).all() == ["shoes"]


def test_a_wish_that_is_only_a_number_does_not_keep_it() -> None:
    for words in ("0911 44 55 66", "@abebe_k", "t.me/abebe"):
        wish = requests.wish_of(words)
        assert wish.startswith("number ")
        assert not any(part in wish for part in ("0911", "44 55", "abebe"))
    assert requests.wish_of("0911 44 55 66") != requests.wish_of("0911 44 55 67")


def test_no_list_has_a_number_and_opening_one_is_written_down(
    bazaar: Bazaar, db: DbSession
) -> None:
    asked = _ask(ApiClient(), "Baby cot call 0911/44/55/66", note="white, or @abebe_k", phone=LEFT)
    plain = _ask(ApiClient(), "Baby bath")
    support = staff_client(db, "0911990080", StaffRole.SUPPORT)
    for staff in (bazaar.staff, support):
        listed = staff.get("/admin/product-requests")
        for hidden in (STORED, LEFT, "445566", "44/55/66", "abebe"):
            assert hidden not in listed.text
        body = listed.json()
        assert body["sees_numbers"] is True
        one = next(g for g in body["groups"] if g["words"].startswith("Baby cot"))["requests"][0]
        assert (one["query"], one["note"], one["says_how_to_reach"], one["to_call"]) == (
            "Baby cot call …", "white, or …", True, True,
        )  # fmt: skip
    opened = support.post(f"/admin/product-requests/{asked}/open")
    assert opened.json() == {
        "phone": STORED, "query": "Baby cot call 0911/44/55/66", "note": "white, or @abebe_k",
    }  # fmt: skip
    support.post(f"/admin/product-requests/{asked}/open")
    db.rollback()
    lines = db.scalars(select(AuditLog).where(AuditLog.action == "product_request.viewed")).all()
    assert [(line.target_id, line.after) for line in lines] == [(asked, None)]  # once an hour
    nothing = bazaar.staff.post(f"/admin/product-requests/{plain}/open")
    assert error_code(nothing) == "request_without_number"
    # A number only among the words is opened in the same way.
    inside = _ask(ApiClient(), "Baby chair 0911445566")
    assert bazaar.staff.post(f"/admin/product-requests/{inside}/open").json()["phone"] is None

    catalogue = staff_client(db, "0911990081", StaffRole.CATALOGUE)
    listed = catalogue.get("/admin/product-requests")
    assert listed.json()["sees_numbers"] is False
    assert "445566" not in listed.text


def test_every_route_is_closed_to_whoever_has_nothing_to_do_with_it(
    bazaar: Bazaar, db: DbSession
) -> None:
    asked = _ask(ApiClient(), "Kettle", phone=LEFT)
    bazaar.staff.post(f"/admin/product-requests/{asked}/release", json={"words": "Kettle"})
    wish = _list(bazaar.staff)["released"][0]["id"]
    base = "/admin/product-requests"
    calls: list[tuple[str, str, Any]] = [
        ("get", base, None),
        ("post", f"{base}/answer", {"request_id": asked, "seen_until": "2100-01-01T00:00:00Z",
                                    "answer": "not_yet"}),
        ("post", f"{base}/{asked}/release", {"words": "Kettle"}),
        ("post", f"{base}/wishes/{wish}/withdraw", None),
        ("post", f"{base}/{asked}/open", None),
        ("post", f"{base}/{asked}/called", None),
    ]  # fmt: skip
    buyer, _ = bazaar.buyer()
    people = {
        "guest": (ApiClient(), 401), "buyer": (buyer, 403), "shop": (bazaar.a, 403),
        "finance": (staff_client(db, "0911990082", StaffRole.FINANCE), 403),
    }  # fmt: skip
    for who, (client, refused) in people.items():
        for method, path, body in calls:
            answer = client.get(path) if method == "get" else client.post(path, json=body or {})
            assert answer.status_code == refused, (who, path)
    catalogue = staff_client(db, "0911990083", StaffRole.CATALOGUE)
    for method, path, body in calls[4:]:
        assert catalogue.post(path, json=body or {}).status_code == 403, (method, path)
    db.rollback()
    row = db.scalars(select(ProductRequest)).one()
    assert (row.answer, row.called_at) == (None, None)
    for _, path, body in calls[1:4]:
        assert catalogue.post(path, json=body or {}).status_code == 200, path


def test_very_many_requests_hide_nobody_without_a_word(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(requests, "GROUPS_SHOWN", 2)
    monkeypatch.setattr(requests, "REQUESTS_SHOWN", 3)
    for number in range(5):
        _ask(ApiClient(ip=f"198.51.100.{50 + number}"), "Bed")
    for words in ("Chair", "Table"):
        _ask(ApiClient(), words)
    body = _list(bazaar.staff)
    assert (body["more"], body["open"], len(body["groups"])) == (True, 7, 2)
    bed = body["groups"][0]
    assert (bed["asked"], len(bed["requests"]), bed["more_requests"]) == (5, 3, 2)
    # The answer reaches all five, also those that are not on the page.
    assert _answer(bazaar.staff, bed["id"], answer="not_yet").json() == {"answered": 5}
    assert _list(bazaar.staff)["more"] is False


# == answers =================================================================================


def test_everybody_who_was_signed_in_is_told_once_in_markx_and_in_telegram(
    bazaar: Bazaar, db: DbSession
) -> None:
    buyer, _ = bazaar.buyer()
    me = uuid.UUID(buyer.get("/me").json()["id"])
    db.execute(update(User).where(User.id == me).values(
        telegram_id=8801, bound_telegram_id=8801, telegram_linked_at=datetime.now(UTC),
        language="en"))  # fmt: skip
    db.commit()
    drain(limit=None)
    ids = [_ask(buyer, "Galaxy A15"), _ask(buyer, "galaxy a15"), _ask(ApiClient(), "GALAXY A15")]
    slug = _slug(db)
    # The address as staff copy it, from either language.
    answered = _answer(bazaar.staff, ids[2], answer="added", note="Two shops have it.",
                       product=f"https://markx.example/en/p/{slug}?from=x")  # fmt: skip
    assert answered.json() == {"answered": 3}
    (told,) = _told(db)
    assert (told.user_id, told.template) == (me, "request.added")
    assert told.params["words"] in ("Galaxy A15", "galaxy a15")
    assert (told.params["product_slug"], told.params["note"]) == (slug, "Two shops have it.")
    drain(limit=None)
    (sent,) = [m for m in read_dev_push_outbox() if m["template"] == "request.added"
               and m["telegram_id"] == 8801]  # fmt: skip
    ((button,),) = sent["reply_markup"]["inline_keyboard"]
    assert button["url"].endswith(f"/en/p/{slug}")
    assert _groups(bazaar.staff) == []
    (group,) = _groups(bazaar.staff, "answered")
    newest = group["requests"][0]
    assert (newest["product_slug"], newest["answer"]) == (slug, "added")
    db.rollback()
    row = db.scalars(select(ProductRequest).where(ProductRequest.id == uuid.UUID(ids[0]))).one()
    assert (row.status, row.answered_by_user_id is not None) == ("added", True)
    # Not twice: neither by a second press nor by a colleague.
    again = _answer(bazaar.staff, ids[0], answer="not_yet")
    assert (again.status_code, error_code(again)) == (409, "request_already_answered")
    assert len(_told(db)) == 1
    # Whoever asks after that gets an answer of their own, and stands as an answer apart.
    _ask(buyer, "Galaxy A15")
    assert _answer(bazaar.staff, ids[0], answer="not_yet").json() == {"answered": 1}
    assert [n.template for n in _told(db)] == ["request.added", "request.not_yet"]
    assert [len(g["requests"]) for g in _groups(bazaar.staff, "answered")] == [1, 3]
    # The product is hidden later: the list does not lead to it any more.
    db.execute(update(Product).where(Product.slug == slug).values(status="archived"))
    db.commit()
    answered = _groups(bazaar.staff, "answered")
    assert {one["product_slug"] for g in answered for one in g["requests"]} == {None}
    lines = db.scalars(select(AuditLog.after).where(
        AuditLog.action == "product_request.answer").order_by(AuditLog.id)).all()  # fmt: skip
    assert lines == [{"answer": "added", "requests": 3, "product": slug},
                     {"answer": "not_yet", "requests": 1, "product": None}]  # fmt: skip


def test_whoever_asks_while_staff_read_the_page_waits_for_an_answer_of_their_own(
    bazaar: Bazaar, db: DbSession
) -> None:
    first = _ask(ApiClient(), "Kettle")
    seen = _groups(bazaar.staff)[0]["last_at"]
    _ask(ApiClient(), "Kettle")
    assert _answer(bazaar.staff, first, until=seen, answer="not_yet").json() == {"answered": 1}
    assert len(_groups(bazaar.staff)[0]["requests"]) == 1


def test_two_members_of_staff_at_once_tell_nobody_twice(bazaar: Bazaar, db: DbSession) -> None:
    buyer, _ = bazaar.buyer()
    asked = _ask(buyer, "Kettle")
    with ThreadPoolExecutor(4) as pool:
        codes = list(pool.map(
            lambda _: _answer(bazaar.staff, asked, answer="not_yet").status_code, range(4)))  # fmt: skip
    assert sorted(codes) == [200, 409, 409, 409]
    assert len(_told(db)) == 1


def test_an_answer_names_a_product_that_buyers_see(bazaar: Bazaar, db: DbSession) -> None:
    asked = _ask(ApiClient(), "Kettle")
    slug = _slug(db)
    for product in (None, "", "no-such-product", "https://evil.example/", "/en/p/"):
        refused = _answer(bazaar.staff, asked, answer="added", product=product)
        assert (refused.status_code, error_code(refused)) == (422, "request_product_unknown")
    db.execute(update(Product).where(Product.slug == slug).values(status="archived"))
    db.commit()
    refused = _answer(bazaar.staff, asked, answer="added", product=slug)
    assert error_code(refused) == "request_product_unknown"
    assert _answer(bazaar.staff, asked, answer="called").status_code == 422
    assert len(_groups(bazaar.staff)) == 1


def test_staff_do_not_send_everybody_to_a_shop_of_their_own(bazaar: Bazaar, db: DbSession) -> None:
    """The rule of D-098: the message leads everybody who asked to the product."""
    asked = _ask(ApiClient(), "Kettle")
    slug = _slug(db)
    me = db.scalars(select(StaffMember.user_id).limit(1)).one()
    mine = uuid.UUID(bazaar.a_id)
    db.add(SellerMember(seller_id=mine, user_id=me, role="manager"))
    for its in ({"proposed_by_seller_id": mine}, {"owner_seller_id": mine}):
        none: dict[str, Any] = {"proposed_by_seller_id": None, "owner_seller_id": None}
        db.execute(update(Product).where(Product.slug == slug).values(**{**none, **its}))
        db.commit()
        refused = _answer(bazaar.staff, asked, answer="added", product=slug)
        assert (refused.status_code, error_code(refused)) == (403, "conflict_of_interest"), its
    assert _answer(bazaar.staff, asked, answer="not_yet").status_code == 200


# == who only left a number ===================================================================


def test_whoever_only_left_a_number_stays_until_somebody_has_called(
    bazaar: Bazaar, db: DbSession
) -> None:
    asked, other = _ask(ApiClient(), "Kettle", phone=LEFT), _ask(ApiClient(), "Kettle")
    buyer, _ = bazaar.buyer()
    signed_in = _ask(buyer, "Kettle", phone=LEFT)
    catalogue = staff_client(db, "0911990084", StaffRole.CATALOGUE)
    assert _answer(catalogue, asked, answer="added", product=_slug(db)).json() == {"answered": 3}
    support = staff_client(db, "0911990085", StaffRole.SUPPORT)
    body = _list(support, "to_call")
    assert (body["open"], body["to_call"]) == (0, 1)
    ((one,),) = [group["requests"] for group in body["groups"]]
    assert (one["id"], one["answer"]) == (asked, "added")
    refused = support.post(f"/admin/product-requests/{other}/called")
    assert error_code(refused) == "request_without_number"
    assert support.post(f"/admin/product-requests/{asked}/called").status_code == 200
    first = _groups(support, "answered")[0]
    called_at = next(r for r in first["requests"] if r["id"] == asked)["called_at"]
    assert support.post(f"/admin/product-requests/{asked}/called").status_code == 200
    again = next(r for r in _groups(support, "answered")[0]["requests"] if r["id"] == asked)
    assert (again["called_at"], again["answer"]) == (called_at, "added")  # its answer stays
    assert _list(support, "to_call")["groups"] == []
    assert signed_in  # they were told in MarkX


def test_a_call_is_an_answer(bazaar: Bazaar, db: DbSession) -> None:
    asked, other = _ask(ApiClient(), "Kettle", phone=LEFT), _ask(ApiClient(), "Kettle")
    support = staff_client(db, "0911990086", StaffRole.SUPPORT)
    assert support.post(f"/admin/product-requests/{asked}/called").status_code == 200
    (still,) = _groups(support)
    assert [one["id"] for one in still["requests"]] == [other]
    (done,) = _groups(support, "answered")
    assert (done["requests"][0]["answer"], done["requests"][0]["to_call"]) == ("called", False)
    assert _told(db) == []
    db.rollback()
    assert db.scalars(select(AuditLog.target_id).where(
        AuditLog.action == "product_request.called")).all() == [asked]  # fmt: skip


# == what shops read ===========================================================================


def test_shops_read_only_what_staff_released_as_words_and_a_number(
    bazaar: Bazaar, db: DbSession
) -> None:
    buyer, _ = bazaar.buyer()
    path = f"/seller/{bazaar.a_id}/wishes"
    first = _ask(buyer, "generator for Abebe 0911223344", note="to my house", phone=LEFT)
    _ask(ApiClient(), "Generator for Abebe 0911223344")
    _ask(ApiClient(), "Bed")
    assert bazaar.a.get(path).json() == []
    for words in ("generator 0911/22/33/44", "generator, ask me @ example.com", "tv t.me/abebe",
                  "\u200b\u200b\u200b"):  # fmt: skip
        refused = bazaar.staff.post(f"/admin/product-requests/{first}/release",
                                    json={"words": words})  # fmt: skip
        assert error_code(refused) == "request_words_personal", words
    released = bazaar.staff.post(f"/admin/product-requests/{first}/release",
                                 json={"words": "Generator,  2.5 kW"})  # fmt: skip
    assert released.status_code == 200, released.text
    assert bazaar.a.get(path).json() == [{"words": "Generator, 2.5 kW", "asked": 2}]
    ((wish, words, asked),) = [
        (one["id"], one["words"], one["asked"]) for one in _list(bazaar.staff)["released"]
    ]
    assert (words, asked) == ("Generator, 2.5 kW", 2)
    # A shop's own page only, and only for who may add products.
    assert ApiClient().get(path).status_code == 401
    assert error_code(bazaar.b.get(path)) == "seller_not_found"
    owner = db.scalars(select(User.id).where(User.phone == "+251" + A_PHONE[1:])).one()
    db.execute(update(SellerMember).where(SellerMember.user_id == owner).values(role="orders"))
    db.commit()
    assert bazaar.a.get(path).status_code == 403
    path = f"/seller/{bazaar.b_id}/wishes"
    # After "not yet" shops may still bring it, and staff can still take it back.
    assert _answer(bazaar.staff, first, answer="not_yet").status_code == 200
    assert len(bazaar.b.get(path).json()) == 1
    assert _list(bazaar.staff)["released"][0]["id"] == wish
    assert bazaar.staff.post(f"/admin/product-requests/wishes/{wish}/withdraw").status_code == 200
    assert bazaar.b.get(path).json() == []
    # Released again; what most people wait for stands first.
    bed = next(g for g in _groups(bazaar.staff) if g["words"] == "Bed")["id"]
    bazaar.staff.post(f"/admin/product-requests/{bed}/release", json={"words": "Bed"})
    bazaar.staff.post(f"/admin/product-requests/{first}/release", json={"words": "Generator"})
    assert [w["words"] for w in bazaar.b.get(path).json()] == ["Generator", "Bed"]
    # MarkX has the bed: shops do not read it any more, and a page that was open since
    # before cannot show it again.
    assert _answer(bazaar.staff, bed, answer="added", product=_slug(db)).status_code == 200
    assert [w["words"] for w in bazaar.b.get(path).json()] == ["Generator"]
    # Somebody asks for it later: shops read of that one, not of who was told already.
    again = _ask(ApiClient(ip="198.51.100.77"), "Bed")
    bazaar.staff.post(f"/admin/product-requests/{again}/release", json={"words": "Bed"})
    assert {"words": "Bed", "asked": 1} in bazaar.b.get(path).json()
    late = bazaar.staff.post(f"/admin/product-requests/{bed}/release", json={"words": "Bed"})
    assert error_code(late) == "request_already_answered"
    db.rollback()
    assert len(db.scalars(select(ProductWish)).all()) == 2
    done = db.scalars(select(AuditLog.action).where(
        AuditLog.action.in_(("product_request.release", "product_request.withdraw")))).all()  # fmt: skip
    assert len(done) == 5


# == the number goes =============================================================================


def test_the_number_is_taken_off_ninety_days_after_the_answer(
    bazaar: Bazaar, db: DbSession
) -> None:
    answered, called, waiting = (
        uuid.UUID(_ask(ApiClient(), f"{words} 0911445566", note="ring me@example.com", phone=LEFT))
        for words in ("Kettle", "Bed", "Chair")
    )
    _answer(bazaar.staff, str(answered), answer="not_yet")
    bazaar.staff.post(f"/admin/product-requests/{called}/called")

    def rows() -> list[tuple[str | None, str, str | None]]:
        db.expire_all()
        found = {row.id: row for row in db.scalars(select(ProductRequest))}
        return [(r.contact_phone, r.query, r.note)
                for r in (found[one] for one in (answered, called, waiting))]  # fmt: skip

    whole = [(STORED, f"{words} 0911445566", "ring me@example.com") for words in
             ("Kettle", "Bed", "Chair")]  # fmt: skip
    now = datetime.now(UTC)
    retention.prune(db, now + timedelta(days=89))
    assert rows() == whole
    retention.prune(db, now + timedelta(days=91))
    db.commit()
    # Also out of the words; nobody has answered the third yet.
    assert rows() == [(None, "Kettle …", "ring …"), (None, "Bed …", "ring …"), whole[2]]
    row = db.scalars(select(ProductRequest).where(ProductRequest.id == answered)).one()
    assert (row.wish, row.number_removed_at) == ("kettle", now + timedelta(days=91))
    line = db.scalars(
        select(AuditLog).where(AuditLog.action == "retention.prune").order_by(AuditLog.id.desc())
    ).first()
    assert line is not None
    assert line.after["request_numbers_taken_off"] == 2
    assert settings_store.get_int(db, "retention.request_numbers_days") == 90
    # The wish never had it, so nobody who may read only that finds one.
    assert db.scalar(select(func.count()).where(ProductRequest.wish.contains("0911"))) == 0


# == words =====================================================================================


def test_telegram_says_it_in_both_languages_without_the_persons_words() -> None:
    params = {"request_id": "r", "words": "my secret wish", "note": "n", "product_slug": "a-b"}
    for template in ("request.added", "request.not_yet"):
        for language in ("en", "am"):
            said = texts.render_telegram(template, params, language)
            assert said not in texts.GENERIC_TEXT.values()
            assert "secret" not in said
            markup = keyboards.for_notification(template, params, language)
            assert markup is not None
    odd = keyboards.for_notification("request.added", {"product_slug": "../admin"}, "en")
    assert odd is None

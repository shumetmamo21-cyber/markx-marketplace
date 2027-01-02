"""D-216: a shop takes no more orders from a buyer, or only orders with a confirmed number. Every test here
fails on the code before."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import User
from markx.audit.models import AuditLog
from markx.core import settings_store
from markx.questions import service as questions
from markx.saying_no import refusals
from markx.saying_no import service as saying_no
from markx.saying_no.models import BuyerRefusal, HiddenShop
from tests.api.test_d108_guest_checkout import RIDER, _choices, _guest, _place
from tests.api.test_d215_before_anything_is_typed import _confirm, _room
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import add_to_cart, checkout, join_team, make_seller

HERE = "198.51.100.92"
NO = "Alpha takes no orders from you."


@pytest.fixture
def bazaar(db: DbSession, telegram_linking: Any) -> Bazaar:
    return Bazaar(db, stock=60)


def _path(bazaar: Bazaar, seller_id: str | None = None) -> str:
    return f"/seller/{seller_id or bazaar.a_id}/buyers-refused"


def _ordered(
    bazaar: Bazaar, who: tuple[ApiClient, str], offer: str | None = None
) -> dict[str, Any]:
    client, address = who
    add_to_cart(client, offer or bazaar.a128["id"])
    made = checkout(client, address, {"alpha": "seller_rider"})
    assert made.status_code == 201, made.text
    return dict(made.json())


def _refuse(bazaar: Bazaar, order: dict[str, Any], by: ApiClient | None = None) -> Any:
    part = order["seller_orders"][0]["id"]
    return (by or bazaar.a).post(_path(bazaar), json={"seller_order_id": part})


def _quote(guest: ApiClient, bazaar: Bazaar, *, lang: str = "am", **typed: Any) -> Any:
    body = {"guest": _guest(bazaar, **typed), "deliveries": _choices(RIDER)}
    return guest.post("/checkout/guest/quote", json=body, params={"lang": lang})


def _words(answer: Any) -> list[str]:
    return list(answer.json()["error"]["details"]["words"])


def test_from_now_on_this_shop_takes_nothing_from_them_and_the_others_do(
    bazaar: Bazaar, db: DbSession
) -> None:
    who, neighbour = bazaar.buyer(), bazaar.buyer()
    order = _ordered(bazaar, who)
    said = _refuse(bazaar, order)
    assert said.status_code == 200, said.text
    (listed,) = said.json()["buyers"]
    # The name only once the shop has accepted, as everywhere (blueprint C.5).
    assert (listed["order_code"], listed["name"]) == (order["code"], None)
    assert _refuse(bazaar, order).json()["buyers"] == [listed]  # twice is once

    # What is open goes on.
    part = order["seller_orders"][0]["id"]
    assert bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{part}/confirm").status_code == 200
    whom = bazaar.a.get(f"{_path(bazaar)}/whom", params={"seller_order_id": part}).json()
    assert whom == {
        "order_code": order["code"], "name": "Sara Bekele", "question": None, "known": True,
        "refused": True,
    }  # fmt: skip

    # The page of the product and the cart say it before anything is typed, and never why.
    room = _room(who[0], offer_id=bazaar.a128["id"])
    assert (room["words"], room["confirm"]) == ([NO], None)
    add_to_cart(who[0], bazaar.a128["id"])
    add_to_cart(who[0], bazaar.b128["id"])
    assert _room(who[0])["words"] == [NO, "Take its goods out of your cart to order the rest."]
    groups = who[0].get("/cart").json()["groups"]
    problems = {one["store_slug"]: one["items"][0]["problem"] for one in groups}
    assert problems == {"alpha": "shop_takes_none_from_you", "beta": None}
    both = {"alpha": "seller_rider", "beta": "shop_collection"}
    refused = checkout(who[0], who[1], both, expected_total=1)
    assert (refused.status_code, error_code(refused)) == (409, "shop_takes_none_from_you")
    who[0].delete(f"/cart/items/{bazaar.a128['id']}")
    assert checkout(who[0], who[1], {"beta": "shop_collection"}).status_code == 201

    # An honest buyer next door notices nothing, and may even send something to the one who was refused:
    # the address that every buyer here has names the first one's number.
    assert _room(neighbour[0], offer_id=bazaar.a128["id"])["words"] == []
    _ordered(bazaar, neighbour)

    # And it is taken back.
    again = bazaar.a.delete(f"{_path(bazaar)}/{listed['id']}")
    assert (again.status_code, again.json()["buyers"]) == (200, [])
    assert _room(who[0], offer_id=bazaar.a128["id"])["words"] == []
    actions = db.scalars(
        select(AuditLog.action).where(AuditLog.action.like("seller.buyer%")).order_by(AuditLog.id)
    ).all()
    assert list(actions) == ["seller.buyer_refused", "seller.buyer_taken_again"]


def test_a_number_without_an_account_is_refused_wherever_it_is_typed(bazaar: Bazaar) -> None:
    guest = ApiClient(ip=HERE)
    add_to_cart(guest, bazaar.a128["id"])
    placed = _place(guest, bazaar, phone="0911777001")
    assert placed.status_code == 201, placed.text
    orders = bazaar.a.get(f"/seller/{bazaar.a_id}/orders").json()
    part = next(one for one in orders if one["order_code"] == placed.json()["order_code"])
    assert bazaar.a.post(_path(bazaar), json={"seller_order_id": part["id"]}).status_code == 200

    elsewhere = ApiClient(ip="198.51.100.93")
    add_to_cart(elsewhere, bazaar.a128["id"])
    assert _room(elsewhere)["words"] == []  # MarkX does not know yet who it is
    refused = _quote(elsewhere, bazaar, phone="+251 911 777 001", lang="en")
    assert (refused.status_code, error_code(refused)) == (409, "shop_takes_none_from_you")
    assert _words(refused) == [NO]
    assert _quote(elsewhere, bazaar, phone="0911777002").status_code == 200
    # Confirmed in this browser, it is said before anything is typed.
    _confirm(elsewhere, "251911777001")
    told = _room(elsewhere, offer_id=bazaar.a128["id"])
    # And no word that the number would help, or has to stand in the order.
    assert (told["words"], told["confirm"], told["confirmed"]) == (
        [
            "Alpha takes no orders from the number that ends in 7001, which was confirmed in this browser.",
            "Somebody else who sits here can order with their own number.",
        ],
        None, None,
    )  # fmt: skip


def test_whoever_asked_there_asks_nothing_more_and_orders_nothing(bazaar: Bazaar) -> None:
    who = bazaar.buyer()
    path = f"/catalog/products/{bazaar.product['slug']}/questions"

    def ask(words: str, store: str = "alpha") -> Any:
        return who[0].post(
            path, json={"store_slug": store, "question": words, "idempotency_key": uuid.uuid4().hex}
        )

    question = ask("Is it real?").json()[0]["id"]
    bazaar.a.post(f"/seller/{bazaar.a_id}/questions/{question}/answer", json={"answer": "Yes."})
    said = bazaar.a.post(_path(bazaar), json={"question_id": question})
    (listed,) = said.json()["buyers"]
    assert (listed["question"], listed["name"], listed["order_code"]) == ("Is it real?", None, None)
    refused = ask("Is it really real?")
    assert (refused.status_code, error_code(refused)) == (403, "shop_takes_no_questions_from_you")
    assert ask("And yours?", "beta").status_code == 201
    assert _room(who[0], offer_id=bazaar.a128["id"])["words"] == [NO]


def test_only_owner_and_managers_and_only_their_own_orders(bazaar: Bazaar, db: DbSession) -> None:
    order = _ordered(bazaar, bazaar.buyer())
    part = order["seller_orders"][0]["id"]
    stranger = bazaar.b.post(_path(bazaar, bazaar.b_id), json={"seller_order_id": part})
    assert (stranger.status_code, error_code(stranger)) == (404, "order_not_found")
    assert _refuse(bazaar, order, by=bazaar.b).status_code in (403, 404)
    assert _refuse(bazaar, order, by=ApiClient()).status_code == 401
    manager = bazaar.buyer()[0]
    join_team(bazaar.a, bazaar.a_id, manager)
    assert _refuse(bazaar, order, by=manager).status_code == 200
    assert bazaar.a.post(_path(bazaar), json={}).status_code == 422


@pytest.mark.parametrize("least", [0, 2_000_000])
def test_only_with_a_confirmed_number_for_every_order_or_from_a_sum_on(
    bazaar: Bazaar, db: DbSession, least: int
) -> None:
    visitor = ApiClient(ip=HERE)
    assert _room(visitor, offer_id=bazaar.a256["id"])["words"] == []  # off at first
    said = bazaar.a.put(f"{_path(bazaar)}/confirmed-numbers", json={"from_santim": least})
    assert said.json()["confirmed_number_from_santim"] == least
    first = (
        "From ETB 20,000 on, Alpha takes only orders with a confirmed phone number."
        if least
        else "Alpha takes only orders with a confirmed phone number."
    )
    room = _room(visitor, offer_id=bazaar.a256["id"])  # 21,000 birr
    assert room["words"][0] == first
    assert room["confirm"]["button"] == "Confirm my number in Telegram"
    # 18,500 birr, and the other shop.
    assert bool(_room(visitor, offer_id=bazaar.a128["id"])["words"]) is (least == 0)
    assert _room(visitor, offer_id=bazaar.b128["id"])["words"] == []

    add_to_cart(visitor, bazaar.a256["id"])
    refused = _quote(visitor, bazaar, phone="0911777003", lang="en")
    assert (refused.status_code, error_code(refused)) == (409, "shop_wants_confirmed_number")
    assert _words(refused)[0] == first
    assert refused.json()["error"]["details"]["confirm"]["phone"] == "+251911777003"
    _confirm(visitor, "251911777003")
    assert _room(visitor)["words"] == []
    assert _place(visitor, bazaar, phone="0911777003").status_code == 201

    # An account whose number Telegram gave orders as before; one with an email address alone does not.
    _ordered(bazaar, bazaar.buyer(), bazaar.a256["id"])
    nobody = bazaar.unproved_buyer(db)
    add_to_cart(nobody[0], bazaar.a256["id"])
    no = checkout(nobody[0], nobody[1], {"alpha": "seller_rider"}, expected_total=1)
    assert error_code(no) == "shop_wants_confirmed_number"

    off = bazaar.a.put(f"{_path(bazaar)}/confirmed-numbers", json={"from_santim": None})
    assert off.json()["confirmed_number_from_santim"] is None
    assert _room(ApiClient(), offer_id=bazaar.a256["id"])["words"] == []


def test_while_telegram_is_off_no_shop_can_ask_for_it_and_none_loses_orders(
    bazaar: Bazaar, monkeypatch: pytest.MonkeyPatch
) -> None:
    from markx.orders import number

    path = f"{_path(bazaar)}/confirmed-numbers"
    bazaar.a.put(path, json={"from_santim": 0})
    monkeypatch.setattr(number, "available", lambda: False)
    assert _room(ApiClient(ip=HERE), offer_id=bazaar.a256["id"])["words"] == []
    guest = ApiClient(ip=HERE)
    add_to_cart(guest, bazaar.a256["id"])
    assert _quote(guest, bazaar, phone="0911777004").status_code == 200
    refused = bazaar.a.put(path, json={"from_santim": 100})
    assert error_code(refused) == "numbers_not_confirmed_now"
    assert bazaar.a.put(path, json={"from_santim": None}).status_code == 200


def test_three_shops_make_staff_look_and_nobody_is_shut_out_by_it(
    bazaar: Bazaar, db: DbSession
) -> None:
    who = bazaar.buyer()
    first = _ordered(bazaar, who)
    _refuse(bazaar, first)
    user_id = uuid.UUID(who[0].get("/me").json()["id"])
    path = "/admin/buyers-refused"
    assert bazaar.staff.get(path).json()["buyers"] == []
    _, c_id = make_seller(bazaar.staff, "0911000003", tin="0000000003", trade_name="Gamma", contact_phone="0911000003")  # fmt: skip
    for seller_id in (bazaar.b_id, c_id):
        db.add(
            BuyerRefusal(
                seller_id=uuid.UUID(seller_id), user_id=user_id,
                seller_order_id=uuid.UUID(first["seller_orders"][0]["id"]),
            )
        )  # fmt: skip
    db.commit()
    (buyer,) = bazaar.staff.get(path).json()["buyers"]
    assert {one["store_slug"] for one in buyer["shops"]} == {"alpha", "beta", "gamma"}
    assert buyer["orders"] == [first["code"]] * 3
    assert buyer["phone"].startswith("+251")
    assert "0911" not in buyer["phone"] or "•" in buyer["phone"] or "*" in buyer["phone"]
    assert bazaar.a.get(path).status_code == 403
    # Others still sell to them.
    other, _ = make_seller(bazaar.staff, "0911000004", tin="0000000004", trade_name="Delta", contact_phone="0911000004")  # fmt: skip
    assert other is not None
    assert who[0].get("/me").status_code == 200

    # A shop that shuts out many stands there too.
    settings_store.set_setting(db, "risk.buyers_refused_to_look_at", 2)
    db.commit()
    assert bazaar.staff.get(path).json()["shops"] == []
    _refuse(bazaar, _ordered(bazaar, bazaar.buyer()))
    (shop,) = bazaar.staff.get(path).json()["shops"]
    assert (shop["store_slug"], shop["buyers"]) == ("alpha", 2)
    found = saying_no.for_staff(db, datetime.now(UTC))
    assert (len(found["buyers"]), len(found["shops"])) == (1, 1)


def test_a_shop_reports_a_buyer_and_a_buyer_whoever_wrote(bazaar: Bazaar) -> None:
    who = bazaar.buyer()
    order = _ordered(bazaar, who)
    part = order["seller_orders"][0]["id"]
    body = {"seller_order_id": part, "reason": "fraud", "note": "Never took the goods."}
    made = bazaar.a.post(f"/seller/{bazaar.a_id}/reports", json=body)
    assert made.status_code == 201, made.text
    again = bazaar.a.post(f"/seller/{bazaar.a_id}/reports", json=body)
    assert error_code(again) == "already_reported"
    assert bazaar.b.post(f"/seller/{bazaar.b_id}/reports", json=body).status_code == 404
    # Not through the public form: it would say that an order exists.
    public = who[0].post(
        "/reports", json={"target_type": "buyer", "target_id": part, "reason": "fraud"}
    )
    assert public.status_code == 404
    (row,) = bazaar.staff.get("/admin/reports", params={"target_type": "buyer"}).json()
    assert (row["order_code"], row["store_slug"], row["note"]) == (
        order["code"], "alpha", "Never took the goods.",
    )  # fmt: skip

    path = f"/catalog/products/{bazaar.product['slug']}/questions"
    asked = who[0].post(
        path, json={"store_slug": "alpha", "question": "Fool?", "idempotency_key": uuid.uuid4().hex}
    )
    question = asked.json()[0]["id"]
    for client, where in (
        (bazaar.buyer()[0], None), (bazaar.a, f"/seller/{bazaar.a_id}/reports"),
    ):  # fmt: skip
        told = (
            client.post(where, json={"question_id": question, "reason": "offensive"})
            if where
            else client.post(
                "/reports",
                json={
                    "target_type": "question_writer",
                    "target_id": question,
                    "reason": "offensive",
                },
            )
        )
        assert told.status_code == 201, told.text
    rows = bazaar.staff.get("/admin/reports", params={"target_type": "question_writer"}).json()
    assert [row["excerpt"] for row in rows] == ["Fool?", "Fool?"]
    assert who[0].get("/me").json()["id"] not in str(rows)  # nobody learns who asked (D-172)
    closed = bazaar.staff.post(
        f"/admin/reports/{rows[0]['id']}/resolve", json={"outcome": "actioned", "note": "Warned."}
    )
    assert closed.status_code == 200, closed.text
    assert len(closed.json()) == 2


def test_it_goes_with_the_account(bazaar: Bazaar, db: DbSession) -> None:
    from markx.leaving import service as leaving

    who = bazaar.buyer()
    _refuse(bazaar, _ordered(bazaar, who))
    who[0].post("/hidden/shops", json={"store_slug": "beta"})
    tables = (BuyerRefusal, HiddenShop)
    assert [db.scalar(select(func.count()).select_from(one)) for one in tables] == [1, 1]
    user = db.get_one(User, uuid.UUID(who[0].get("/me").json()["id"]))
    leaving._forget_person(db, user, datetime.now(UTC))
    db.commit()
    assert [db.scalar(select(func.count()).select_from(one)) for one in tables] == [0, 0]


# -- what the review found -----------------------------------------------------------------------------


def _asks(bazaar: Bazaar, client: ApiClient, words: str) -> str:
    asked = client.post(
        f"/catalog/products/{bazaar.product['slug']}/questions",
        json={"store_slug": "alpha", "question": words, "idempotency_key": uuid.uuid4().hex},
    )
    assert asked.status_code == 201, asked.text
    return str(asked.json()[0]["id"])


def _whom(bazaar: Bazaar, **which: str) -> dict[str, Any]:
    return dict(bazaar.a.get(f"{_path(bazaar)}/whom", params=which).json())


def _guest_part(bazaar: Bazaar, phone: str, ip: str) -> dict[str, Any]:
    """An order without an account, as the shop has it."""
    guest = ApiClient(ip=ip)
    add_to_cart(guest, bazaar.b128["id"] if phone.startswith("09119") else bazaar.a128["id"])
    placed = _place(guest, bazaar, phone=phone)
    assert placed.status_code == 201, placed.text
    orders = bazaar.a.get(f"/seller/{bazaar.a_id}/orders").json()
    return next(one for one in orders if one["order_code"] == placed.json()["order_code"])


def test_a_shop_never_learns_from_it_who_asked(bazaar: Bazaar) -> None:
    """An order and a question answer each for themselves, whichever is refused first (D-172)."""
    who, other = bazaar.buyer(), bazaar.buyer()
    question = _asks(bazaar, who[0], "Is it stolen?")
    _asks(bazaar, other[0], "Is it new?")
    order = _ordered(bazaar, who)
    part = order["seller_orders"][0]["id"]
    _refuse(bazaar, order)
    assert _whom(bazaar, question_id=question)["refused"] is False
    said = bazaar.a.post(_path(bazaar), json={"question_id": question}).json()["buyers"]
    # A row of its own, which names nothing of the order.
    assert [(one["order_code"], one["question"]) for one in said] == [
        (None, "Is it stolen?"), (order["code"], None),
    ]  # fmt: skip
    # The other way round, and by the number of somebody that the shop typed itself.
    second = bazaar.buyer()
    asked = _asks(bazaar, second[0], "And this?")
    bazaar.a.post(_path(bazaar), json={"question_id": asked})
    assert _whom(bazaar, seller_order_id=part)["refused"] is True
    third = bazaar.buyer()
    phone = "0" + str(third[0].get("/me").json()["phone"]).removeprefix("+251")
    unknown = _asks(bazaar, third[0], "Whose is it?")
    own = _guest_part(bazaar, phone, "198.51.100.94")
    bazaar.a.post(_path(bazaar), json={"seller_order_id": own["id"]})
    assert _whom(bazaar, question_id=unknown)["refused"] is False
    # Nor by typing the numbers that it knows into the form of somebody without an account.
    asks_only = bazaar.buyer()
    its = "0" + str(asks_only[0].get("/me").json()["phone"]).removeprefix("+251")
    bazaar.a.post(_path(bazaar), json={"question_id": _asks(bazaar, asks_only[0], "Real?")})
    tries = ApiClient(ip="198.51.100.96")
    add_to_cart(tries, bazaar.a128["id"])
    assert _quote(tries, bazaar, phone=its).status_code == 200
    assert _room(asks_only[0], offer_id=bazaar.a128["id"])["words"] == [NO]
    # Each is taken back by itself: until both are, the shop takes nothing.
    by_question = next(one for one in said if one["question"])
    bazaar.a.delete(f"{_path(bazaar)}/{by_question['id']}")
    assert _room(who[0], offer_id=bazaar.a128["id"])["words"] == [NO]


def test_after_ninety_days_nothing_says_which_question_it_was(
    bazaar: Bazaar, db: DbSession
) -> None:
    who = bazaar.buyer()
    question = _asks(bazaar, who[0], "Is it real?")
    bazaar.a.post(_path(bazaar), json={"question_id": question})
    questions.forget_askers(db, datetime.now(UTC) + timedelta(days=91))
    db.commit()
    (row,) = db.scalars(select(BuyerRefusal)).all()
    assert (row.question_id, row.seller_order_id) == (None, None)
    # It still holds, and the shop can take it back.
    assert _room(who[0], offer_id=bazaar.a128["id"])["words"] == [NO]
    (listed,) = bazaar.a.get(_path(bazaar)).json()["buyers"]
    assert (listed["question"], listed["order_code"], listed["name"]) == (None, None, None)
    assert bazaar.a.delete(f"{_path(bazaar)}/{listed['id']}").json()["buyers"] == []


def test_a_family_that_shares_a_browser_orders_with_the_own_number(bazaar: Bazaar) -> None:
    his = _guest_part(bazaar, "0911777011", HERE)
    bazaar.a.post(_path(bazaar), json={"seller_order_id": his["id"]})
    shared = ApiClient(ip=HERE)
    _confirm(shared, "251911777011")
    add_to_cart(shared, bazaar.a128["id"])
    # Said of the number, and nothing stands in the way of the cart.
    (line,) = shared.get("/cart").json()["groups"][0]["items"]
    assert line["problem"] is None
    assert "the number that ends in 7011" in _room(shared)["words"][0]
    assert _quote(shared, bazaar, phone="0911777012").status_code == 200
    refused = _quote(shared, bazaar, phone="0911777011")
    assert error_code(refused) == "shop_takes_none_from_you"


def test_a_number_that_belongs_to_somebody_else_by_now_is_taken(
    bazaar: Bazaar, db: DbSession
) -> None:
    """The phone company gives a number to somebody else one day."""
    guest = _guest_part(bazaar, "0911777021", HERE)
    bazaar.a.post(_path(bazaar), json={"seller_order_id": guest["id"]})
    (listed,) = bazaar.a.get(_path(bazaar)).json()["buyers"]
    assert listed["until"] is not None
    new = ApiClient(ip="198.51.100.95")
    add_to_cart(new, bazaar.a128["id"])
    assert error_code(_quote(new, bazaar, phone="0911777021")) == "shop_takes_none_from_you"
    long_ago = datetime.now(UTC) - refusals.A_NUMBER_COUNTS - timedelta(hours=1)
    db.execute(update(BuyerRefusal).values(created_at=long_ago))
    db.commit()
    assert _quote(new, bazaar, phone="0911777021").status_code == 200
    assert bazaar.a.get(_path(bazaar)).json()["buyers"] == []
    # The same order can be refused again, from today on.
    assert _whom(bazaar, seller_order_id=guest["id"])["refused"] is False
    anew = bazaar.a.post(_path(bazaar), json={"seller_order_id": guest["id"]}).json()["buyers"]
    assert [one["seller_order_id"] for one in anew] == [guest["id"]]
    assert _whom(bazaar, seller_order_id=guest["id"])["refused"] is True
    assert error_code(_quote(new, bazaar, phone="0911777021")) == "shop_takes_none_from_you"
    bazaar.a.delete(f"{_path(bazaar)}/{anew[0]['id']}")

    # An account is refused for as long as the shop says so, and its number only while it has it.
    who = bazaar.buyer()
    phone = str(who[0].get("/me").json()["phone"])
    _refuse(bazaar, _ordered(bazaar, who))
    (listed,) = bazaar.a.get(_path(bazaar)).json()["buyers"]
    assert listed["until"] is None
    typed = "0" + phone.removeprefix("+251")
    assert error_code(_quote(new, bazaar, phone=typed)) == "shop_takes_none_from_you"
    db.execute(update(User).where(User.phone == phone).values(phone="+251911777029"))
    db.commit()
    assert _quote(new, bazaar, phone=typed).status_code == 200
    assert _room(who[0], offer_id=bazaar.a128["id"])["words"] == [NO]


def test_another_shop_is_named_as_the_buyer_sees_it(bazaar: Bazaar, db: DbSession) -> None:
    """The message after "Decline" is written while somebody of the shop looks."""

    def told(buyer: tuple[ApiClient, str]) -> int:
        order = _ordered(bazaar, buyer)
        part = order["seller_orders"][0]["id"]
        declined = bazaar.a.post(
            f"/seller/{bazaar.a_id}/orders/{part}/decline", json={"reason": "None left"}
        )
        assert declined.status_code == 200, declined.text
        news = buyer[0].get("/me/notifications").json()
        mine = next(one for one in news if one["template"] == "order.seller_declined")
        return int(mine["params"].get("elsewhere", 0))

    assert told(bazaar.buyer()) == 1
    # Whoever declines has hidden the rival: the buyer still hears of it.
    assert bazaar.a.post("/hidden/shops", json={"store_slug": "beta"}).status_code == 200
    assert told(bazaar.buyer()) == 1
    # The buyer has hidden it, or it takes nothing from them: it is not named.
    hides = bazaar.buyer()
    assert hides[0].post("/hidden/shops", json={"store_slug": "beta"}).status_code == 200
    assert told(hides) == 0
    refused = bazaar.buyer()
    user_id = uuid.UUID(refused[0].get("/me").json()["id"])
    db.add(BuyerRefusal(seller_id=uuid.UUID(bazaar.b_id), user_id=user_id))
    db.commit()
    assert told(refused) == 0


def test_staff_see_the_same_person_with_and_without_an_account(
    bazaar: Bazaar, db: DbSession
) -> None:
    who = bazaar.buyer()
    _refuse(bazaar, _ordered(bazaar, who))
    (mine,) = db.scalars(select(BuyerRefusal)).all()
    _, c_id = make_seller(bazaar.staff, "0911000003", tin="0000000003", trade_name="Gamma", contact_phone="0911000003")  # fmt: skip
    for seller_id, user_id in ((bazaar.b_id, None), (c_id, mine.user_id)):
        db.add(
            BuyerRefusal(
                seller_id=uuid.UUID(seller_id), user_id=user_id, phone_hash=mine.phone_hash
            )
        )
    db.commit()
    (buyer,) = bazaar.staff.get("/admin/buyers-refused").json()["buyers"]
    assert len(buyer["shops"]) == 3

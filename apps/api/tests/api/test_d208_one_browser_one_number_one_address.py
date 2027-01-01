"""D-208: what one browser, one number and a whole address may have open, the number that Telegram
confirms, what the shop reads, and who was turned away. Every test here fails on the code before."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session as DbSession

from markx.core import ethiopian, settings_store
from markx.notifications import staff_texts, texts
from markx.notifications.models import Notification, Outbox
from markx.ops import refused, retention, staff_news
from markx.ops.models import PersonRefused, StaffNotice
from markx.orders import crowd, number
from markx.orders.deadlines import ADDIS_ABABA
from markx.orders.models import NumberProof, Order, SellerOrder
from tests import telegram_play as telegram
from tests.api.test_d108_guest_checkout import _place, _split, _stored
from tests.api.test_d119_email_sign_in import _registered
from tests.api.test_d202_inside_telegram import _open
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import add_to_cart, address_body, checkout

HERE = "198.51.100.77"
TG = 700_208_001


@pytest.fixture
def bazaar(db: DbSession, telegram_linking: Any) -> Bazaar:
    return Bazaar(db, stock=60)


def _set(db: DbSession, **values: int) -> None:
    for name, value in values.items():
        settings_store.set_setting(db, f"guest_checkout.{name}", value)
    db.commit()


def _order(
    bazaar: Bazaar, phone: str, browser: ApiClient | None = None, *, pieces: int = 1, lang: str = "en",
    offer: str = "a128",
) -> tuple[ApiClient, Any]:  # fmt: skip
    browser = browser or ApiClient(ip=HERE)
    add_to_cart(browser, getattr(bazaar, offer)["id"], pieces)
    return browser, _place(browser, bazaar, phone=phone, lang=lang)


def _fine(answer: Any) -> dict[str, Any]:
    assert answer.status_code == 201, answer.text
    return dict(answer.json())


def _details(answer: Any, code: str) -> dict[str, Any]:
    assert (answer.status_code, error_code(answer)) == (409, code), answer.text
    return dict(answer.json()["error"]["details"])


def _confirm(browser: ApiClient, phone: str, shared: str, tg: int = TG, **more: Any) -> str:
    """The person presses the page's button, opens the bot and shares the number of this Telegram."""
    made = browser.post("/checkout/number", json={"phone": phone})
    assert made.status_code == 200, made.text
    asked = telegram.open_link(made.json()["link"].split("start=")[1], tg)
    assert asked["reply_markup"]["keyboard"][0][0]["request_contact"] is True
    assert _stands(browser, phone) == "waiting"
    return str(telegram.share_phone(tg, shared, **more)["text"])


def _stands(browser: ApiClient, phone: str) -> str:
    answer = browser.post("/checkout/number/standing", json={"phone": phone})
    assert answer.status_code == 200, answer.text
    return str(answer.json()["state"])


# -- one browser ------------------------------------------------------------------------------------


def test_one_browser_has_three_open_orders_whichever_numbers_are_typed(
    bazaar: Bazaar, db: DbSession
) -> None:
    browser = ApiClient(ip=HERE)
    for n in range(3):
        _fine(_order(bazaar, f"091177700{n}", browser)[1])
    refused_ = _details(_order(bazaar, "0911777003", browser)[1], "browser_open_orders")
    assert refused_["limit"] == 3
    assert refused_["link"] == "/lost-order"
    assert "at most 3" in " ".join(refused_["words"])
    # Somebody beside it, behind the same address, orders all the same.
    _fine(_order(bazaar, "0911777003")[1])
    # And so does this browser, once one of its orders has ended.
    first = db.scalar(select(SellerOrder).order_by(SellerOrder.created_at))
    assert first is not None
    assert bazaar.a.post(
        f"/seller/{bazaar.a_id}/orders/{first.id}/decline", json={"reason": "None left"}
    ).status_code == 200  # fmt: skip
    _fine(_place(browser, bazaar, phone="0911777009"))


def test_one_browser_counts_an_account_without_a_number_and_a_guest_together(
    bazaar: Bazaar,
) -> None:
    browser = ApiClient(ip=HERE)
    for n in range(3):
        _fine(_order(bazaar, f"091177701{n}", browser)[1])
    made = {"name": "A", "email": "a@example.com", "password": "a long one indeed 7"}
    assert browser.post("/auth/email/register", json=made).status_code == 201
    place = browser.post("/me/addresses", json=address_body(bazaar.area_id)).json()["id"]
    add_to_cart(browser, bazaar.a128["id"])
    answer = checkout(browser, place, {"alpha": "seller_rider"})
    assert _details(answer, "browser_open_orders")["link"] == "/orders"


def test_one_browser_holds_no_more_pieces_than_one_number(bazaar: Bazaar) -> None:
    browser = ApiClient(ip=HERE)
    for n in range(2):
        _fine(_order(bazaar, f"091177702{n}", browser, pieces=2)[1])
    _, answer = _order(bazaar, "0911777022", browser, pieces=2)
    assert _details(answer, "unconfirmed_offer_limit")["limit"] == 5


def test_one_browser_that_cancels_again_and_again_waits(bazaar: Bazaar) -> None:
    browser = ApiClient(ip=HERE)
    for n in range(3):
        placed = _fine(_order(bazaar, f"091177703{n}", browser)[1])
        route, link = _split(placed["tracking_path"])
        part = browser.get(route, params=link).json()["seller_orders"][0]["id"]
        gone = browser.post(f"{route}/seller-orders/{part}/cancel", params=link)
        assert gone.status_code == 200, gone.text
    assert _details(_order(bazaar, "0911777039", browser)[1], "cancellation_cooldown")
    # Nobody else behind this address waits with it.
    _fine(_order(bazaar, "0911777039")[1])


# -- a whole address, and the way through ---------------------------------------------------------


def test_whoever_meets_the_limit_of_an_address_confirms_the_number_and_orders(
    bazaar: Bazaar, db: DbSession
) -> None:
    _set(db, max_open_orders_per_ip=2)
    first = _fine(_order(bazaar, "0911777101")[1])
    _fine(_order(bazaar, "0911777102")[1])
    browser, answer = _order(bazaar, "0911777103")
    told = _details(answer, "guest_network_limit")
    assert (told["limit_kind"], told["limit"]) == ("open_orders", 2)
    assert told["confirm"]["phone"] == "+251911777103"
    # Whoever has no Telegram reads from when it is possible again: a day after the oldest of them.
    again = _stored(db, first["order_code"]).created_at + timedelta(hours=24)
    assert datetime.fromisoformat(told["order_again_at"]) == again
    assert ethiopian.moment_in_words(again, "en") in told["words"][-1]
    # Nothing of whose orders they are.
    assert first["order_code"] not in answer.text
    # The cart is as it was.
    assert browser.get("/cart").json()["line_count"] == 1
    assert "confirmed" in _confirm(browser, "0911777103", "251911777103")
    assert _stands(browser, "0911777103") == "confirmed"
    placed = _fine(_place(browser, bazaar, phone="0911777103"))
    order = _stored(db, placed["order_code"])
    assert order.number_confirmed is True
    assert order.confirmed_phone_hash == number.number_ref("+251911777103")
    # It counts for its number now, and takes nobody's room behind this address.
    db.execute(
        update(Order).where(Order.id != order.id).values(created_at=text("now() - interval '25 h'"))
    )
    db.commit()
    _fine(_order(bazaar, "0911777104")[1])
    _fine(_order(bazaar, "0911777105")[1])


def test_the_limit_speaks_amharic_and_without_telegram_names_only_the_time(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set(db, max_open_orders_per_ip=1)
    _fine(_order(bazaar, "0911777110")[1])
    told = _details(_order(bazaar, "0911777111", lang="am")[1], "guest_network_limit")
    assert told["words"][1] == crowd.WORDS["confirm"]["am"]
    assert told["confirm"]["button"] == crowd.STEPS["button"]["am"]
    monkeypatch.setattr(number, "available", lambda: False)
    told = _details(_order(bazaar, "0911777112")[1], "guest_network_limit")
    assert told["confirm"] is None
    assert len(told["words"]) == 2
    assert told["words"][1].startswith("You can order again from ")


@pytest.mark.parametrize(
    ("setting", "kind"),
    [
        ("waiting_pieces_per_ip_and_offer", "unconfirmed_offer"),
        ("waiting_pieces_per_ip_and_shop", "unconfirmed_store"),
        ("attempts_per_ip_per_hour", "attempts"),
    ],
)
def test_each_count_of_an_address_has_the_same_way_through(
    bazaar: Bazaar, db: DbSession, setting: str, kind: str
) -> None:
    _set(db, **{setting: 1})
    _fine(_order(bazaar, "0911777120")[1])
    browser, answer = _order(bazaar, "0911777121")
    told = _details(answer, "guest_network_limit")
    assert told["limit_kind"] == kind
    assert told["confirm"]
    assert datetime.fromisoformat(told["order_again_at"]) > datetime.now(UTC)
    _confirm(browser, "0911777121", "+251911777121")
    _fine(_place(browser, bazaar, phone="0911777121"))


def test_very_many_cancellations_behind_one_address_ask_for_the_number_too(
    bazaar: Bazaar, db: DbSession
) -> None:
    _set(db, cancellations_per_ip_per_day=2)
    for n in range(2):
        browser, answer = _order(bazaar, f"091177713{n}")
        route, link = _split(_fine(answer)["tracking_path"])
        part = browser.get(route, params=link).json()["seller_orders"][0]["id"]
        browser.post(f"{route}/seller-orders/{part}/cancel", params=link)
    browser, answer = _order(bazaar, "0911777139")
    assert _details(answer, "guest_network_cooldown")["limit_kind"] == "cancellations"
    _confirm(browser, "0911777139", "251911777139")
    _fine(_place(browser, bazaar, phone="0911777139"))


@pytest.mark.founders_new_account_days
def test_an_account_without_a_number_goes_the_same_way(bazaar: Bazaar, db: DbSession) -> None:
    _set(db, max_open_orders_per_ip=1)
    people = [_registered(f"person{n}@example.com", ip=HERE) for n in range(2)]
    answers = []
    for n, person in enumerate(people):
        body = address_body(bazaar.area_id, phone=f"091177714{n}")
        place = person.post("/me/addresses", json=body).json()["id"]
        add_to_cart(person, bazaar.a128["id"])
        answers.append((place, checkout(person, place, {"alpha": "seller_rider"})))
    _fine(answers[0][1])
    told = _details(answers[1][1], "unconfirmed_network_limit")
    assert told["confirm"]["phone"] == "+251911777141"
    _confirm(people[1], "0911777141", "251911777141")
    placed = _fine(checkout(people[1], answers[1][0], {"alpha": "seller_rider"}))
    assert _stored(db, placed["code"]).number_confirmed is True
    # The account is as it was: nothing was joined to it, and it has no number.
    assert people[1].get("/me").json()["phone"] is None


# -- the proof ------------------------------------------------------------------------------------


def test_a_proof_holds_for_this_browser_and_this_number_alone(
    bazaar: Bazaar, db: DbSession
) -> None:
    _set(db, max_open_orders_per_ip=1)
    _fine(_order(bazaar, "0911777200")[1])
    browser, _ = _order(bazaar, "0911777201")
    _confirm(browser, "0911777201", "251911777201")
    # Another number in the same browser, and the same number in another browser.
    assert _details(_place(browser, bazaar, phone="0911777202"), "guest_network_limit")
    other, answer = _order(bazaar, "0911777201")
    assert _details(answer, "guest_network_limit")
    assert _stands(other, "0911777201") == "none"
    # It ends after thirty days.
    db.execute(update(NumberProof).values(expires_at=text("now()")))
    db.commit()
    assert _details(_place(browser, bazaar, phone="0911777201"), "guest_network_limit")
    assert retention.prune(db, datetime.now(UTC)) > 0
    assert db.scalar(select(func.count(NumberProof.id))) == 0


def test_another_number_or_a_passed_on_contact_proves_nothing(bazaar: Bazaar) -> None:
    browser = ApiClient(ip=HERE)
    said = _confirm(browser, "0911777210", "251911777211")
    assert "+2519••••7210" in said
    assert "+2519••••7211" in said
    assert _stands(browser, "0911777210") == "another_number"
    # A contact of somebody else, or one that was passed on.
    _confirm(browser, "0911777210", "251911777210", owner=12345)
    assert _stands(browser, "0911777210") == "waiting"
    telegram.share_phone(TG, "251911777210", forward_date=1)
    assert _stands(browser, "0911777210") == "waiting"
    telegram.share_phone(TG, "251911777210")
    assert _stands(browser, "0911777210") == "confirmed"


def test_the_link_is_of_the_first_telegram_that_opens_it_and_ends(
    bazaar: Bazaar, db: DbSession
) -> None:
    browser = ApiClient(ip=HERE)
    made = browser.post("/checkout/number", json={"phone": "0911777220"}).json()["link"]
    payload = made.split("start=")[1]
    assert "keyboard" in telegram.open_link(payload, TG)["reply_markup"]
    assert "does not work" in telegram.open_link(payload, TG + 1)["text"]
    db.execute(update(NumberProof).values(expires_at=text("now()")))
    db.commit()
    assert "does not work" in telegram.open_link(payload, TG)["text"]
    assert _stands(browser, "0911777220") == "none"


def test_a_number_that_is_shared_to_sign_in_is_for_signing_in(bazaar: Bazaar) -> None:
    browser, other = ApiClient(ip=HERE), ApiClient(ip=HERE)
    made = browser.post("/checkout/number", json={"phone": "0911777230"}).json()["link"]
    telegram.open_link(made.split("start=")[1], TG)
    telegram.open_link(telegram.start(other), TG)
    assert telegram.code_of(telegram.share_phone(TG, "251911777230"))
    assert _stands(browser, "0911777230") == "waiting"


def test_inside_telegram_the_number_is_confirmed_with_the_press_that_brings_it(
    bazaar: Bazaar, db: DbSession
) -> None:
    _set(db, max_open_orders_per_ip=1)
    _fine(_order(bazaar, "0911777240")[1])
    page = ApiClient(ip=HERE)
    _open(page, TG)
    assert page.post("/telegram-app/phone/ask").status_code == 200
    telegram.share_phone(TG, "251911777241")
    assert page.post("/telegram-app/phone").json()["phone"] == "+251911777241"
    _, answer = _order(bazaar, "0911777241", page)
    assert _stored(db, _fine(answer)["order_code"]).number_confirmed is True


def test_one_confirmed_number_has_three_open_orders(bazaar: Bazaar, db: DbSession) -> None:
    """Also over several accounts: each has one at a time, and the number has three."""
    for n in range(4):
        person = _registered(f"same{n}@example.com", ip=HERE)
        body = address_body(bazaar.area_id, phone="0911777250")
        place = person.post("/me/addresses", json=body).json()["id"]
        _confirm(person, "0911777250", "251911777250")
        add_to_cart(person, bazaar.a256["id"])
        answer = checkout(person, place, {"alpha": "seller_rider"})
        if n < 3:
            _fine(answer)
        else:
            assert _details(answer, "number_open_orders")["limit"] == 3


# -- what the shop reads ---------------------------------------------------------------------------


def _with_account(bazaar: Bazaar, phone: str, on_the_order: str) -> tuple[ApiClient, str]:
    buyer = ApiClient()
    buyer.sign_in(phone)
    place = buyer.post("/me/addresses", json=address_body(bazaar.area_id, phone=on_the_order))
    return buyer, str(place.json()["id"])


def test_the_shop_reads_that_nobody_confirmed_the_number(bazaar: Bazaar, db: DbSession) -> None:
    def seen(code: str) -> dict[str, Any]:
        rows = bazaar.a.get(f"/seller/{bazaar.a_id}/orders").json()
        part = next(one["id"] for one in rows if one["order_code"] == code)
        return dict(bazaar.a.get(f"/seller/{bazaar.a_id}/orders/{part}").json())

    guest = _fine(_order(bazaar, "0911777300")[1])["order_code"]
    assert seen(guest)["number_unconfirmed"] is True
    buyer, place = _with_account(bazaar, "0911777301", "0911777301")
    add_to_cart(buyer, bazaar.a128["id"])
    own = _fine(checkout(buyer, place, {"alpha": "seller_rider"}))["code"]
    assert seen(own)["number_unconfirmed"] is False
    # An account whose goods go to somebody with another number: nobody confirmed that one.
    friend, place = _with_account(bazaar, "0911777302", "0911777303")
    add_to_cart(friend, bazaar.a128["id"])
    other = _fine(checkout(friend, place, {"alpha": "seller_rider"}))["code"]
    assert seen(other)["number_unconfirmed"] is True
    # An order from before says nothing.
    db.execute(update(Order).where(Order.code == other).values(number_confirmed=None))
    db.commit()
    assert seen(other)["number_unconfirmed"] is False
    # The message about the new order says it as well, and only of that order.
    told = {
        str(row["order_code"]): row.get(texts.CALL_FIRST_PARAM)
        for row in db.scalars(
            select(Notification.params).where(Notification.template == "order.placed_for_seller")
        )
    }
    assert told == {guest: True, own: None, other: True}
    for lang in ("en", "am"):
        params = {"order_code": guest, texts.CALL_FIRST_PARAM: True}
        words = texts.render_telegram("order.placed_for_seller", params, lang)
        assert texts.CALL_FIRST[lang] in words
    # Once it is on its way it helps nobody any more.
    part = seen(guest)["id"]
    for step in ("confirm", "ready", "dispatch"):
        done = bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{part}/{step}", json={})
        assert done.status_code == 200, (step, done.text)
    assert seen(guest)["number_unconfirmed"] is False


# -- who was turned away ------------------------------------------------------------------------------


def _lately(staff: ApiClient) -> dict[str, Any]:
    return dict(staff.get("/admin/today").json()["refused"])


def test_today_says_how_many_were_turned_away_and_by_which_rule(
    bazaar: Bazaar, db: DbSession
) -> None:
    assert _lately(bazaar.staff) == {"people": 0, "because_of_strangers": 0, "rules": []}
    _set(db, max_open_orders_per_ip=1)
    first, answer = _order(bazaar, "0911777400")
    _fine(answer)
    _order(bazaar, "0911777400", first)  # a second order of the same number: the own limit
    for n in (1, 2):
        browser, answer = _order(bazaar, f"091177740{n}")
        assert error_code(answer) == "guest_network_limit"
        _place(browser, bazaar, phone=f"091177740{n}")  # pressed again: one person all the same
    found = _lately(bazaar.staff)
    assert (found["people"], found["because_of_strangers"]) == (3, 2)
    assert [(one["rule"], one["people"], one["of_strangers"]) for one in found["rules"]] == [
        ("orders_of_an_address", 2, True), ("open_orders", 1, False),
    ]  # fmt: skip
    assert found["rules"][0]["name_am"] == staff_texts.REFUSED_RULES["orders_of_an_address"]["am"]
    # Nobody can be found by a row, and after a day it is no longer "today".
    db.execute(update(PersonRefused).values(last_at=text("now() - interval '25 hours'")))
    db.commit()
    assert _lately(bazaar.staff)["people"] == 0
    retention.prune(db, datetime.now(UTC) + timedelta(days=31))
    assert db.scalar(select(func.count()).select_from(PersonRefused)) == 0


def test_every_rule_has_a_name_and_is_of_somebody() -> None:
    assert set(staff_texts.REFUSED_RULES) == set(refused.RULES)
    for words in staff_texts.REFUSED_RULES.values():
        assert words["en"]
        assert words["am"]


def _at(hour: int) -> datetime:
    return datetime.now(ADDIS_ABABA).replace(hour=hour, minute=5, second=0, microsecond=0)


def _turned_away(db: DbSession, rule: str, at: datetime, who: int = 1) -> None:
    row = PersonRefused(
        day=at.date(), rule=rule, who=bytes([who]) * 32, times=1, first_at=at, last_at=at
    )
    db.add(row)
    db.commit()


def _told(db: DbSession) -> list[Any]:
    db.rollback()
    return list(
        db.scalars(
            select(Notification.params).where(Notification.template == staff_texts.PEOPLE_REFUSED)
        )
    )


def test_the_founder_hears_of_it_once_a_day_and_not_of_own_limits(
    bazaar: Bazaar, db: DbSession
) -> None:
    db.execute(text("update staff_members set created_at = now() - interval '9 days'"))
    db.commit()
    evening = _at(20)
    _turned_away(db, "open_orders", evening)
    assert staff_news.tell_of_refused(db, evening) == 0
    _turned_away(db, "orders_of_an_address", evening)
    assert (
        staff_news.tell_of_refused(db, evening) == 1
    )  # also after the usual end of the day at 20:00
    db.commit()
    assert staff_news.tell_of_refused(db, evening + timedelta(hours=1)) == 0
    assert [one["count"] for one in _told(db)] == [1]
    notice = db.scalars(select(Notification).where(Notification.template == staff_texts.PEOPLE_REFUSED)).one()  # fmt: skip
    said = staff_news.to_send(db, notice, evening)
    assert said is not None
    words = staff_texts.render(*said, language="en")
    assert "because of others: 1" in words
    assert staff_texts.REFUSED_RULES["orders_of_an_address"]["en"] in words
    assert "ዛሬ" in staff_texts.render(*said, language="am")
    # Told in the evening, it is no news in the morning. What came at night is, at eight.
    morning = evening + timedelta(hours=12)
    assert staff_news.tell_of_refused(db, morning) == 0
    night = evening + timedelta(hours=6)
    _turned_away(db, "front_door", night, who=2)
    assert staff_news.tell_of_refused(db, night) == 0
    assert staff_news.tell_of_refused(db, morning) == 1


@pytest.mark.usefixtures("email_on")
def test_without_telegram_the_founder_gets_it_by_email(bazaar: Bazaar, db: DbSession) -> None:
    db.execute(text("update staff_members set created_at = now() - interval '9 days'"))
    db.execute(
        text(
            "update users set email = 'founder@example.com', email_confirmed_at = now(),"
            " password_changed_at = now(), password_hash = repeat('x', 40) where id in (select user_id from staff_members)"
        )
    )
    db.commit()
    _turned_away(db, "accounts_of_an_address", _at(12))
    assert staff_news.tell_of_refused(db, _at(12)) == 1
    db.commit()
    asked = db.scalars(select(Outbox).where(Outbox.topic == staff_news.TOPIC_EMAIL)).one()
    notice = db.get_one(StaffNotice, asked.payload["notice_id"])
    from markx.notifications import email_texts

    said = staff_news._said(db, notice, _at(12))
    assert said is not None
    mail = email_texts.staff_email(
        to="founder@example.com", language="en", template=said[0], params=said[1], contact="",
        origin="https://example.com",
    )  # fmt: skip
    assert "Buyers were turned away today" in mail.subject


def test_the_front_door_is_counted_and_read(bazaar: Bazaar) -> None:
    page = ApiClient(ip=HERE)
    assert page.get("/door").status_code == 404  # nobody but the front door itself
    marked = {"X-MarkX-Door": "1"}
    turned = page.get("/door", headers={**marked, "Accept": "text/html,*/*"})
    assert (turned.status_code, turned.headers["retry-after"]) == (429, "5")
    assert "ሰከንዶች" in turned.text
    assert 'http-equiv="refresh"' in turned.text
    assert error_code(page.get("/door", headers=marked)) == "rate_limited"
    found = _lately(bazaar.staff)
    assert [(one["rule"], one["people"]) for one in found["rules"]] == [("front_door", 1)]


def test_a_full_counter_of_an_address_is_counted_by_its_rule(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("markx.search.router.PRODUCT_REQUESTS_PER_HOUR", 1)
    settings_store.set_setting(db, "search.requests_per_ip_per_minute", 10)
    settings_store.set_setting(db, "auth.telegram_sign_ins_per_ip_per_hour", 1)
    db.commit()
    page = ApiClient(ip=HERE)
    for _ in range(2):
        page.post("/product-requests", json={"query": "a lamp"})
        page.post("/auth/telegram/sign-in", json={"language": "en"})
    for _ in range(11):
        page.get("/search?q=phone")
    rules = {one["rule"] for one in _lately(bazaar.staff)["rules"]}
    assert rules == {"wishes_of_an_address", "looking", "sign_ins_of_an_address"}


# -- what the review found -----------------------------------------------------------------------


def test_a_browser_that_leaves_out_one_cookie_is_known_by_the_other(bazaar: Bazaar) -> None:
    browser = ApiClient(ip=HERE)
    for n in range(3):
        _fine(_order(bazaar, f"091177790{n}", browser)[1])
        for one in [c for c in browser.http.cookies.jar if c.name.endswith("browser")]:
            browser.http.cookies.delete(one.name)
    assert _details(_order(bazaar, "0911777903", browser)[1], "browser_open_orders")


def test_one_address_leaves_half_of_what_there_is_to_everybody_else(
    bazaar: Bazaar, db: DbSession
) -> None:
    """Somebody who is a new browser with a new number each time: sixty pieces are there."""
    held, answer = 0, None
    for n in range(30):
        browser, answer = _order(bazaar, f"09117781{n:02d}", pieces=2)
        if answer.status_code != 201:
            break
        held += 2
    assert held == 30
    told = _details(answer, "guest_network_limit")
    assert (told["limit_kind"], told["limit"]) == ("unconfirmed_offer", 30)
    # Nobody is sent away: the number is confirmed with one press, and the order goes through.
    assert "confirmed" in _confirm(browser, "0911778115", "251911778115")
    _fine(_place(browser, bazaar, phone="0911778115"))
    _fine(_order(bazaar, "0911778199", ApiClient(ip="203.0.113.9"))[1])
    # Another product of the shop is not held up by it, nor one that is made or sent without a count.
    _fine(_order(bazaar, "0911778198", offer="a256")[1])


def test_of_few_pieces_an_address_gets_as_many_as_one_number(
    db: DbSession, telegram_linking: Any
) -> None:
    few = Bazaar(db, stock=8)
    for n in range(5):
        _fine(_order(few, f"091177820{n}")[1])
    assert _details(_order(few, "0911778209")[1], "guest_network_limit")["limit"] == 5


def test_whoever_confirmed_the_number_is_not_held_up_by_a_stranger_who_typed_it(
    bazaar: Bazaar,
) -> None:
    _fine(_order(bazaar, "0911777500", ApiClient(ip="203.0.113.77"))[1])
    mine, answer = _order(bazaar, "0911777500")
    assert _details(answer, "new_buyer_too_many_open_orders")
    _confirm(mine, "0911777500", "251911777500")
    _fine(_place(mine, bazaar, phone="0911777500"))
    # One open order at a time holds for them as for every new buyer.
    add_to_cart(mine, bazaar.a256["id"])
    assert _details(_place(mine, bazaar, phone="0911777500"), "new_buyer_too_many_open_orders")


def test_in_a_shared_browser_the_own_number_is_a_way_too(bazaar: Bazaar) -> None:
    browser = ApiClient(ip=HERE)
    for n in range(3):
        _fine(_order(bazaar, f"091177760{n}", browser)[1])
    told = _details(_order(bazaar, "0911777603", browser)[1], "browser_open_orders")
    assert told["confirm"]["phone"] == "+251911777603"
    assert crowd.WORDS["confirm"]["en"] in told["words"]
    _confirm(browser, "0911777603", "251911777603")
    _fine(_place(browser, bazaar, phone="0911777603"))


def test_invented_cookies_fill_no_table(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(refused, "NEW_PEOPLE_PER_ADDRESS_PER_HOUR", 5)
    settings_store.set_setting(db, "search.requests_per_ip_per_minute", 10)
    db.commit()
    page = ApiClient(ip=HERE)
    for n in range(50):
        page.get("/search?q=phone", headers={"Cookie": f"markx_browser=invented-{n}"})
    db.rollback()
    rows = db.scalars(select(PersonRefused)).all()
    # The five first, and one for all who came after them. Nothing of the count is lost.
    assert len(rows) == 6
    assert sum(one.times for one in rows) >= 30

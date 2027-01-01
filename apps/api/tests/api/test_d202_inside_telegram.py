"""D-202: MarkX inside Telegram. Every test here fails on the code before D-202, where a page inside
Telegram had no way to sign anybody in for the pages after it.

Telegram is played: its signed start-up data is made with the test bot's token
(`factories.telegram_init_data`), and what it sends to the bot goes through the webhook
(`tests/telegram_play.py`). Nothing is sent to it or received from it, and nothing here proves how a
real phone behaves.
"""

from __future__ import annotations

import base64
import itertools
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import (
    Session,
    StaffRole,
    TelegramAppState,
    TelegramAppVisit,
    User,
)
from markx.audit.models import AuditLog
from markx.core import settings_store
from markx.core.brand import BRAND
from markx.core.config import get_config
from markx.inside import links, to_chat
from markx.notifications import push
from markx.ops import retention
from markx.telegram_bot import keyboards
from tests import telegram_play as tg
from tests.api.test_d119_email_sign_in import PASSWORD, _buyer_with_an_order, _register
from tests.bazaar import A_PHONE, Bazaar
from tests.conftest import TEST_BOT_USERNAME, ApiClient, error_code
from tests.factories import add_to_cart, staff_client, telegram_init_data
from tests.standins.telegram import TelegramStandIn

pytestmark = [
    pytest.mark.founders_telegram_choice,
    pytest.mark.usefixtures("telegram_linking"),
]

ORIGIN = get_config().public_origin.rstrip("/")
A_TG, B_TG, SHOP_TG = 760_000_001, 760_000_002, 760_000_003
EMAIL = "almaz@example.com"
PHONE, PHONE_E164 = "251911223344", "+251911223344"


@pytest.fixture
def prepared(db: DbSession) -> Iterator[None]:
    """The bot has its main Mini App, as Telegram said when it was asked."""
    now = datetime.now(UTC)
    db.merge(
        TelegramAppState(
            id=1, ready=True, username=TEST_BOT_USERNAME, ready_since=now, looked_at=now
        )
    )
    db.commit()
    links.forget()
    yield
    links.forget()


_launches = itertools.count(1)


def _data(telegram_id: int, **more: Any) -> str:
    """Each time Telegram opens a page it signs something new."""
    return telegram_init_data(telegram_id, query_id=f"AAH{next(_launches):024d}", **more)


def _open(page: ApiClient, telegram_id: int, **more: Any) -> dict[str, Any]:
    answer = page.post("/telegram-app/open", json={"init_data": _data(telegram_id, **more)})
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def _state(page: ApiClient) -> dict[str, Any]:
    return dict(page.get("/telegram-app").json())


def _create(page: ApiClient) -> dict[str, Any]:
    answer = page.post("/telegram-app/create", json={"language": "am"})
    assert answer.status_code == 201, answer.text
    return dict(answer.json()["me"])


def _users(db: DbSession) -> int:
    db.expire_all()
    return int(db.scalar(select(func.count()).select_from(User)) or 0)


def _older(db: DbSession, minutes: int) -> None:
    """The page has been open for longer."""
    db.execute(
        update(TelegramAppVisit).values(
            created_at=TelegramAppVisit.created_at - timedelta(minutes=minutes),
            expires_at=TelegramAppVisit.expires_at - timedelta(minutes=minutes),
        )
    )
    db.commit()


# -- who comes in --------------------------------------------------------------------------------


def test_whoever_connected_this_telegram_is_in_at_once_and_their_pages_know_them(
    db: DbSession,
) -> None:
    at_home = ApiClient()
    tg.sign_in_new(at_home, A_TG, PHONE)
    phone = ApiClient()
    assert _open(phone, A_TG) == {
        "standing": "connected", "first_name": None, "fresh": True, "signed_in": True,
        "ask_to_write": False, "ask_for_shop": False, "bot": None, "chat": None, "changed": True,
    }  # fmt: skip
    me = phone.get("/me").json()
    assert (me["phone"], me["sign_in_method"]) == (PHONE_E164, "mini_app")
    # The other sign-in goes on, and the owner is told once of the new one on this phone.
    assert at_home.get("/me").status_code == 200
    told = [n["template"] for n in at_home.get("/me/notifications").json()]
    assert told.count("auth.new_sign_in") == 1
    # Opened again there: no second message, and one sign-in in place of the other.
    _open(phone, A_TG)
    told = [n["template"] for n in at_home.get("/me/notifications").json()]
    assert told.count("auth.new_sign_in") == 1
    live = select(func.count()).select_from(Session).where(Session.revoked_at.is_(None))
    assert db.scalar(live) == 2
    # It ends like any other.
    assert at_home.post("/auth/sign-out-everywhere").status_code == 200
    assert phone.get("/me").status_code == 401


def test_nobody_new_gets_an_account_without_a_yes(db: DbSession) -> None:
    page = ApiClient()
    opened = _open(page, A_TG)
    assert (opened["standing"], opened["signed_in"]) == ("new", False)
    assert _users(db) == 0
    assert page.get("/me").status_code == 401
    state = _state(page)
    assert (state["standing"], state["first_name"], state["signed_in"]) == ("new", "Abebe", False)
    # Looking around and filling a cart need nothing either.
    assert page.get("/catalog/categories").status_code == 200
    assert _users(db) == 0


def test_one_press_makes_an_account_with_this_telegram_and_no_number(db: DbSession) -> None:
    page = ApiClient()
    _open(page, A_TG)
    me = _create(page)
    assert (me["phone"], me["email"], me["name"], me["language"]) == (None, None, "Abebe", "am")
    user = db.scalars(select(User)).one()
    assert (user.telegram_id, user.bound_telegram_id) == (A_TG, A_TG)
    made = db.scalars(select(AuditLog).where(AuditLog.action == "account.created")).one()
    assert made.after == {"method": "mini_app"}
    # The next time they are in at once, on another phone too.
    other = ApiClient()
    assert _open(other, A_TG)["signed_in"] is True
    # A second press makes no second account.
    again = page.post("/telegram-app/create", json={"language": "am"})
    assert (again.status_code, error_code(again)) == (409, "telegram_app_has_account")
    assert _users(db) == 1


def test_the_versions_of_the_rules_are_those_that_the_page_showed(db: DbSession) -> None:
    page = ApiClient()
    _open(page, A_TG)
    answer = page.post("/telegram-app/create", json={"rules_seen": {"buyers": 7}})
    assert (answer.status_code, error_code(answer)) == (409, "markx_rules_changed")
    assert _users(db) == 0


def _connect(page: ApiClient, telegram_id: int) -> Any:
    """What the account page does: the bot shows a code in the Telegram that is really there, and it
    is typed on the page (D-130)."""
    asked = page.post("/me/telegram/link", json={})
    assert asked.status_code in (200, 201), asked.text
    payload = parse_qs(urlsplit(asked.json()["link"]).query)["start"][0]
    code = tg.code_of(tg.open_link(payload, telegram_id))
    return page.post("/me/telegram/code", json={"code": code})


def test_the_email_address_signs_in_and_a_code_from_the_bot_connects_this_telegram(
    db: DbSession,
) -> None:
    _register(ApiClient(), EMAIL)
    page = ApiClient()
    _open(page, A_TG)
    wrong = page.post(
        "/telegram-app/sign-in-email", json={"email": EMAIL, "password": "not this one 1"}
    )
    assert wrong.status_code == 401
    right = page.post("/telegram-app/sign-in-email", json={"email": EMAIL, "password": PASSWORD})
    assert right.status_code == 200, right.text
    assert page.get("/me").json()["email"] == EMAIL
    assert _users(db) == 1
    assert db.scalars(select(User)).one().telegram_id is None
    done = _connect(page, A_TG)
    assert (done.status_code, done.json()["state"]) == (200, "connected"), done.text
    # From now on Telegram alone is enough.
    assert _open(ApiClient(), A_TG)["signed_in"] is True


def test_a_link_that_was_passed_on_gives_nobody_the_account_of_whoever_opens_it(
    db: DbSession,
) -> None:
    """The page was opened with the start-up data of B, who sent the link. Its reader signs in with
    the own email address: B comes in nowhere, and the code goes to the Telegram on this phone."""
    _register(ApiClient(), EMAIL)
    page = ApiClient()
    _open(page, B_TG)
    done = page.post("/telegram-app/sign-in-email", json={"email": EMAIL, "password": PASSWORD})
    assert done.status_code == 200, done.text
    assert _open(ApiClient(), B_TG)["signed_in"] is False
    assert _connect(page, A_TG).json()["state"] == "connected"
    db.expire_all()
    assert db.scalars(select(User)).one().telegram_id == A_TG
    assert _open(ApiClient(), B_TG)["signed_in"] is False
    assert _open(ApiClient(), A_TG)["signed_in"] is True


def test_another_persons_account_is_never_reached_by_a_phone_number(db: DbSession) -> None:
    """F-36: the number belongs to an account that never had Telegram."""
    owner = ApiClient()
    owner.sign_in("0911223344")
    page = ApiClient()
    _open(page, B_TG)
    me = _create(page)
    assert page.post("/telegram-app/phone/ask").status_code == 200
    tg.share_phone(B_TG, PHONE)
    took = page.post("/telegram-app/phone").json()
    # The field of the order may have it, and the account does not.
    # The page says so: in a browser that number leads to the other account.
    assert took == {"state": "here", "phone": PHONE_E164, "of_another": True}
    assert page.get("/me").json()["phone"] is None
    assert page.get("/me").json()["id"] == me["id"] != owner.get("/me").json()["id"]
    assert _users(db) == 2


# -- the start-up data ---------------------------------------------------------------------------


def test_old_changed_and_used_data_opens_nothing(db: DbSession) -> None:
    tg.sign_in_new(ApiClient(), A_TG, PHONE)
    good = _data(A_TG)
    old = telegram_init_data(A_TG, auth_date=int(time.time()) - 301)
    changed = good.replace(str(A_TG), str(B_TG))
    foreign = telegram_init_data(A_TG, bot_token="999999:somebody-elses-bot")
    for data, code in (
        (old, "telegram_data_expired"),
        (changed, "telegram_signature_invalid"),
        (foreign, "telegram_signature_invalid"),
        ("", None),
    ):
        page = ApiClient()
        refused = page.post("/telegram-app/open", json={"init_data": data})
        assert refused.status_code in (403, 422)
        assert code is None or error_code(refused) == code
        assert not page.http.cookies, "nothing is left in the browser"
    first, second = ApiClient(), ApiClient()
    assert first.post("/telegram-app/open", json={"init_data": good}).status_code == 200
    copied = second.post("/telegram-app/open", json={"init_data": good})
    assert (copied.status_code, error_code(copied)) == (403, "telegram_data_used")
    assert second.get("/me").status_code == 401
    # Also with its fields in another order, and in the older route.
    turned = "&".join(reversed(good.split("&")))
    assert second.post("/telegram-app/open", json={"init_data": turned}).status_code == 403
    header = second.post(
        "/auth/telegram", json={"init_data": good}, headers={"X-MarkX-Client": "tma"}
    )
    assert header.status_code == 403
    # The same page, loaded once more, is the same visit, and starts no second session.
    before = db.scalar(select(func.count()).select_from(Session))
    assert first.post("/telegram-app/open", json={"init_data": good}).status_code == 200
    assert first.get("/me").status_code == 200
    assert db.scalar(select(func.count()).select_from(Session)) == before


def test_a_page_without_the_visit_knows_nobody() -> None:
    _open(ApiClient(), A_TG)
    elsewhere = ApiClient()
    assert _state(elsewhere)["standing"] == "none"
    for path, body in (
        ("create", {"language": "en"}),
        ("sign-in-email", {"email": EMAIL, "password": PASSWORD}),
        ("phone/ask", None),
        ("phone", None),
        ("may-write", None),
        ("enter", None),
    ):
        answer = elsewhere.post(f"/telegram-app/{path}", json=body)
        assert (answer.status_code, error_code(answer)) == (409, "telegram_app_open_again"), path


def test_another_telegram_on_the_same_phone_does_not_go_on_with_the_first(db: DbSession) -> None:
    phone = ApiClient()
    _open(phone, A_TG)
    first = _create(phone)
    # The same phone, the other Telegram account of the family, which has no account.
    assert _open(phone, B_TG)["standing"] == "new"
    assert phone.get("/me").status_code == 401
    assert _state(phone)["first_name"] == "Abebe"
    second = _create(phone)
    assert second["id"] != first["id"]
    # And back: each is in as itself.
    assert _open(phone, A_TG)["signed_in"] is True
    assert phone.get("/me").json()["id"] == first["id"]


def test_an_email_account_stays_signed_in_there_in_the_same_telegram_alone(db: DbSession) -> None:
    """The address belongs to somebody whose account has another Telegram account."""
    page = ApiClient()
    _register(page, EMAIL)
    linked = page.post("/me/telegram", json={"init_data": _data(B_TG)})
    assert linked.status_code == 200, linked.text
    phone = ApiClient()
    _open(phone, A_TG)
    done = phone.post("/telegram-app/sign-in-email", json={"email": EMAIL, "password": PASSWORD})
    assert done.status_code == 200, done.text
    # Opened again in the same Telegram: still signed in. In another one: not.
    _open(phone, A_TG)
    assert phone.get("/me").status_code == 200
    _open(phone, 760_000_009)
    assert phone.get("/me").status_code == 401


def test_a_sign_in_of_the_browser_is_not_taken_over_by_a_telegram_nobody_knows() -> None:
    phone = ApiClient()
    _register(phone, EMAIL)
    _open(phone, A_TG)
    assert phone.get("/me").status_code == 401


# -- signing out and coming back -----------------------------------------------------------------


def test_after_signing_out_one_press_brings_the_owner_back_for_ten_minutes(db: DbSession) -> None:
    phone = ApiClient()
    _open(phone, A_TG)
    me = _create(phone)
    assert phone.post("/auth/sign-out").status_code == 200
    assert _state(phone) == {
        "standing": "connected", "first_name": "Abebe", "fresh": True, "signed_in": False,
        "ask_to_write": False, "ask_for_shop": False, "bot": None, "chat": TEST_BOT_USERNAME, "changed": False,
    }  # fmt: skip
    back = phone.post("/telegram-app/enter")
    assert back.status_code == 200, back.text
    assert back.json()["me"]["id"] == me["id"]
    phone.post("/auth/sign-out")
    _older(db, 11)
    assert _state(phone)["fresh"] is False
    late = phone.post("/telegram-app/enter")
    assert (late.status_code, error_code(late)) == (409, "telegram_app_open_again")
    assert phone.get("/me").status_code == 401


def test_signed_out_everywhere_no_open_page_brings_anybody_back() -> None:
    phone = ApiClient()
    _open(phone, A_TG)
    _create(phone)
    other = ApiClient()
    _open(other, A_TG)
    assert other.post("/auth/sign-out-everywhere").status_code == 200
    assert phone.get("/me").status_code == 401
    assert phone.post("/telegram-app/enter").status_code == 409


def test_disconnected_telegram_is_asked_before_it_is_connected_again(db: DbSession) -> None:
    at_home = ApiClient()
    tg.sign_in_new(at_home, A_TG, PHONE)
    assert at_home.delete("/me/telegram").status_code == 200
    phone = ApiClient()
    opened = _open(phone, A_TG)
    assert (opened["standing"], opened["signed_in"]) == ("disconnected", False)
    assert phone.get("/me").status_code == 401
    refused = phone.post("/telegram-app/create", json={"language": "en"})
    assert refused.status_code == 409
    assert phone.post("/telegram-app/enter").status_code == 200
    assert phone.get("/me/telegram").json()["state"] == "connected"
    assert _users(db) == 1


def test_a_blocked_account_does_not_come_in(db: DbSession) -> None:
    tg.sign_in_new(ApiClient(), A_TG, PHONE)
    db.execute(update(User).values(status="blocked"))
    db.commit()
    phone = ApiClient()
    assert _open(phone, A_TG)["standing"] == "blocked"
    assert phone.get("/me").status_code == 401
    assert phone.post("/telegram-app/enter").status_code == 403
    assert phone.post("/telegram-app/create", json={"language": "en"}).status_code == 409


def test_a_page_may_stay_open_for_twelve_hours_and_leaves_nothing_behind(db: DbSession) -> None:
    phone = ApiClient()
    _open(phone, A_TG)
    _older(db, 11 * 60)
    assert _state(phone)["standing"] == "new"
    _older(db, 2 * 60)
    assert _state(phone)["standing"] == "none"
    answer = phone.post("/telegram-app/create", json={"language": "en"})
    assert error_code(answer) == "telegram_app_open_again"
    retention.prune(db, datetime.now(UTC))
    assert db.scalar(select(func.count()).select_from(TelegramAppVisit)) == 0


# -- ordering ------------------------------------------------------------------------------------


def test_the_cart_of_a_visitor_comes_along(db: DbSession) -> None:
    bazaar = Bazaar(db)
    phone = ApiClient()
    _open(phone, A_TG)
    add_to_cart(phone, bazaar.a128["id"])
    _create(phone)
    cart = phone.get("/cart").json()
    assert cart["line_count"] == 1
    # Another Telegram on this phone does not find it.
    visitor = ApiClient()
    _open(visitor, A_TG)
    visitor.post("/auth/sign-out")
    add_to_cart(visitor, bazaar.a128["id"])
    _open(visitor, B_TG)
    assert visitor.get("/cart").json()["line_count"] == 0


def test_the_number_comes_from_telegram_with_one_press_and_only_the_persons_own(
    db: DbSession,
) -> None:
    phone = ApiClient()
    _open(phone, A_TG)
    _create(phone)
    # Nothing was asked for: the bot answers as it always did.
    assert tg.share_phone(A_TG, PHONE).get("text")
    assert phone.post("/telegram-app/phone").json() == {
        "state": "none",
        "phone": None,
        "of_another": False,
    }
    assert phone.post("/telegram-app/phone/ask").status_code == 200
    assert phone.post("/telegram-app/phone").json()["state"] == "waiting"
    # Somebody else's number, or a forwarded one, is not theirs.
    assert tg.share_phone(A_TG, "251911999999", owner=B_TG) == {"ok": True}
    assert phone.post("/telegram-app/phone").json() == {
        "state": "none",
        "phone": None,
        "of_another": False,
    }
    phone.post("/telegram-app/phone/ask")
    tg.share_phone(A_TG, "251911999999", forward_date=1)
    assert phone.post("/telegram-app/phone").json()["state"] == "none"
    phone.post("/telegram-app/phone/ask")
    tg.share_phone(A_TG, "447911123456")
    assert phone.post("/telegram-app/phone").json()["state"] == "none"
    phone.post("/telegram-app/phone/ask")
    # The bot says nothing in the chat: the page does.
    assert tg.share_phone(A_TG, PHONE) == {"ok": True}
    assert phone.post("/telegram-app/phone").json() == {
        "state": "here",
        "phone": PHONE_E164,
        "of_another": False,
    }
    assert phone.get("/me").json()["phone"] == PHONE_E164
    # It is given out once and kept no longer.
    assert phone.post("/telegram-app/phone").json() == {
        "state": "none",
        "phone": None,
        "of_another": False,
    }
    assert db.scalar(select(func.count()).where(TelegramAppVisit.phone.is_not(None))) == 0


def test_a_visitor_without_an_account_gets_the_number_into_the_field_and_nothing_else(
    db: DbSession,
) -> None:
    page = ApiClient()
    _open(page, A_TG)
    page.post("/telegram-app/phone/ask")
    tg.share_phone(A_TG, PHONE)
    assert page.post("/telegram-app/phone").json()["phone"] == PHONE_E164
    assert _users(db) == 0


def test_telegrams_own_question_comes_with_the_first_order(db: DbSession) -> None:
    page = ApiClient()
    _open(page, A_TG)
    # Nobody is promised news that would not come: not a guest.
    assert _state(page)["ask_to_write"] is False
    _create(page)
    assert _state(page)["ask_to_write"] is True
    user = db.scalars(select(User)).one()
    # A message before the yes was refused.
    user.telegram_refused_at = datetime.now(UTC)
    db.commit()
    assert page.post("/telegram-app/may-write").status_code == 200
    db.expire_all()
    assert db.scalars(select(User)).one().telegram_refused_at is None
    assert _state(page)["ask_to_write"] is False
    # Whom the bot may write to already is not asked.
    other = ApiClient()
    _open(other, B_TG, allows_write_to_pm=True)
    _create(other)
    assert _state(other)["ask_to_write"] is False
    # Nor whoever has ordered before; nor somebody whose account has not this Telegram.
    _register(ApiClient(), "else@example.com")
    _buyer_with_an_order(Bazaar(db), EMAIL)
    for address in ("else@example.com", EMAIL):
        there = ApiClient()
        _open(there, SHOP_TG)
        there.post("/telegram-app/sign-in-email", json={"email": address, "password": PASSWORD})
        assert there.get("/me/orders").status_code == 200
        assert _state(there)["ask_to_write"] is False
    assert _connect(there, SHOP_TG).json()["state"] == "connected"
    assert _state(there)["ask_to_write"] is False


def test_the_bot_hears_from_telegram_too_that_it_may_write(db: DbSession) -> None:
    page = ApiClient()
    _open(page, A_TG)
    _create(page)
    db.execute(update(User).values(telegram_refused_at=datetime.now(UTC)))
    db.commit()
    tg.webhook(tg._envelope(A_TG, write_access_allowed={"from_request": True}))
    db.expire_all()
    assert db.scalars(select(User)).one().telegram_refused_at is None


# -- staff ---------------------------------------------------------------------------------------


def test_nobody_becomes_staff_inside_telegram(db: DbSession) -> None:
    staff_client(db, "0911000999", StaffRole.SUPER_ADMIN)
    db.execute(
        text(
            "update users set telegram_id = :t, bound_telegram_id = :t, telegram_linked_at = now()"
        ),
        {"t": A_TG},
    )
    db.commit()
    page = ApiClient()
    assert _open(page, A_TG)["signed_in"] is True
    step = page.post(
        "/auth/staff/step-up", json={"password": "whatever it is 1", "totp_code": "123456"}
    )
    assert (step.status_code, error_code(step)) == (403, "staff_telegram_required")


def test_a_staff_session_in_the_same_browser_ends_when_telegram_opens_it(db: DbSession) -> None:
    staff = staff_client(db, "0911000998", StaffRole.SUPER_ADMIN)
    assert staff.get("/me").json()["session_kind"] == "staff"
    _open(staff, B_TG)
    assert staff.get("/me").status_code == 401


# -- links ---------------------------------------------------------------------------------------


def _urls(markup: dict[str, Any] | None) -> list[tuple[str, str]]:
    assert markup is not None
    return [
        ("inside", one["web_app"]["url"]) if "web_app" in one else ("browser", one["url"])
        for row in markup["inline_keyboard"]
        for one in row
        if "web_app" in one or "url" in one
    ]


def _goes_to(url: str) -> str:
    parts = urlsplit(url)
    assert f"{parts.scheme}://{parts.netloc}" == ORIGIN
    assert parts.path in ("/en/tg", "/am/tg")
    return parse_qs(parts.query)["to"][0]


ORDER = {"order_id": str(uuid.uuid4()), "order_code": "MX-7K3F9Q"}


@pytest.mark.usefixtures("prepared")
def test_the_buttons_of_the_bot_open_the_page_inside_telegram() -> None:
    shop, part = str(uuid.uuid4()), str(uuid.uuid4())
    for template, params, where in (
        ("order.confirmed", ORDER, f"/en/orders/{ORDER['order_id']}"),
        ("order.placed_for_seller", {"seller_id": shop, "seller_order_id": part},
         f"/en/seller/{shop}/orders/{part}"),
        ("question.answered", {"product_slug": "tecno-spark-20"}, "/en/p/tecno-spark-20#questions"),
        ("bill.issued", {"seller_id": shop, "bill_id": part}, f"/en/seller/{shop}/bills/{part}"),
        ("auth.new_sign_in", {}, "/en/account?show=security"),
    ):  # fmt: skip
        ((kind, url),) = _urls(keyboards.for_notification(template, params, "en"))
        assert (kind, _goes_to(url)) == ("inside", where), template
    # The order that was placed: its buyer is signed in there, and no key to it stands in a link.
    path = f"/api/v1/track/{ORDER['order_id']}?expires=1&signature={'a' * 43}"
    ((kind, url),) = _urls(
        keyboards.for_notification("order.placed", {**ORDER, "tracking_path": path}, "en")
    )
    assert (kind, _goes_to(url)) == ("inside", f"/en/orders/{ORDER['order_id']}")
    assert "signature" not in url


@pytest.mark.usefixtures("prepared")
def test_the_staff_area_opens_in_the_browser_always() -> None:
    lists = [{"key": "problems", "path": "problems", "count": 1}]
    for template, params in (
        ("staff.waiting", {"lists": lists}),
        ("staff.invitation_accepted", {}),
        ("staff.order", {"orders": [{"code": "MX-7K3F9Q"}]}),
    ):
        for kind, url in _urls(keyboards.for_notification(template, params, "am")):
            assert kind == "browser", template
            assert url.startswith(f"{ORIGIN}/am/admin"), url


def test_until_the_bot_is_prepared_every_link_is_that_of_the_site() -> None:
    links.forget()
    ((kind, url),) = _urls(keyboards.for_notification("order.confirmed", ORDER, "en"))
    assert (kind, url) == ("browser", f"{ORIGIN}/en/orders/{ORDER['order_id']}")
    assert ApiClient().get("/telegram-app").json()["bot"] is None


@pytest.mark.usefixtures("prepared")
def test_one_setting_leads_everything_back_to_the_site(db: DbSession) -> None:
    assert ApiClient().get("/telegram-app").json()["bot"] == TEST_BOT_USERNAME
    settings_store.set_setting(db, "telegram.open_inside", False)
    db.commit()
    links.forget()
    assert ApiClient().get("/telegram-app").json()["bot"] is None
    ((kind, _),) = _urls(keyboards.for_notification("order.confirmed", ORDER, "en"))
    assert kind == "browser"
    # A link that was given before still opens MarkX there, and signs its owner in.
    tg.sign_in_new(ApiClient(), A_TG, PHONE)
    assert _open(ApiClient(), A_TG)["signed_in"] is True


def test_a_link_names_a_page_in_the_signs_that_telegram_takes() -> None:
    version = uuid.uuid4()
    assert links.product_link("the_bot", "am", "tecno-spark-20", version) == (
        f"https://t.me/the_bot?startapp=am_p_tecno-spark-20_{version.hex}"
    )
    assert links.shop_link("the_bot", "en", "bole") == "https://t.me/the_bot?startapp=en_s_bole"
    page = links.page_link("the_bot", "am", "account?show=security")
    assert page is not None
    packed = page.split("_x_")[1]
    assert base64.urlsafe_b64decode(packed + "=" * (-len(packed) % 4)) == b"account?show=security"
    # Longer than Telegram takes: whoever asks gives the usual link.
    assert links.product_link("the_bot", "am", "a" * 520) is None


@pytest.mark.usefixtures("prepared")
def test_the_price_list_for_telegram_opens_inside_and_the_other_one_on_the_site(
    db: DbSession,
) -> None:
    bazaar = Bazaar(db)
    asked = bazaar.a.get(
        f"/seller/{bazaar.a_id}/price-list", params={"list_lang": "en", "lang": "en"}
    ).json()
    slug = db.scalar(text("select slug from stores where seller_id = :s"), {"s": bazaar.a_id})
    assert asked["text"].endswith(f"{ORIGIN}/en/s/{slug}")
    assert asked["text_for_telegram"].endswith(
        f"https://t.me/{TEST_BOT_USERNAME}?startapp=en_s_{slug}"
    )
    # The products and prices are the same.
    assert asked["text"].split("\n")[:-1] == asked["text_for_telegram"].split("\n")[:-1]
    # In the bot each name opens its product inside Telegram, with its version.
    db.execute(
        text(
            "update users set telegram_id = :t, bound_telegram_id = :t, telegram_linked_at = now()"
            " where phone = :p"
        ),
        {"t": SHOP_TG, "p": "+251" + A_PHONE[1:]},
    )
    db.commit()
    made = tg.press(SHOP_TG, f"l:{uuid.UUID(str(bazaar.a_id)).hex}:en")
    assert made["text"] == asked["text_for_telegram"]
    addresses = [one["url"] for one in made["entities"]]
    assert addresses
    for url in addresses:
        assert url.startswith(f"https://t.me/{TEST_BOT_USERNAME}?startapp=en_"), url
    assert made["link_preview_options"] == {"url": f"{ORIGIN}/en/s/{slug}"}
    # "Send it to me in this chat": the same message.
    sent = bazaar.a.post(f"/seller/{bazaar.a_id}/price-list/send", json={"list_lang": "en"})
    assert sent.status_code == 200, sent.text
    (last,) = [one for one in push.read_dev_push_outbox() if one.get("to_chat")]
    assert (last["text"], last["entities"]) == (made["text"], made["entities"])


# -- what Telegram says of the bot ---------------------------------------------------------------


@pytest.fixture
def telegram(monkeypatch: pytest.MonkeyPatch) -> Iterator[TelegramStandIn]:
    token = "7000000001:TEST-ONLY-AAbbCCddEEffGGhhIIjjKKllMMnnOOpp"
    standin = TelegramStandIn(token)
    standin.start()
    monkeypatch.setenv("MARKX_TELEGRAM_API_URL", standin.base_url)
    config = get_config().model_copy(
        update={
            "telegram_linking_enabled": True, "telegram_bot_username": TEST_BOT_USERNAME,
            "telegram_webhook_secret": "s" * 40, "telegram_bot_token": token,
            "telegram_push_provider": "bot_api", "public_origin": "https://site.example",
        }
    )  # fmt: skip
    monkeypatch.setattr(links, "get_config", lambda: config)
    yield standin
    standin.stop()
    links.forget()


def test_the_worker_hears_from_telegram_that_the_bot_is_prepared(
    db: DbSession, telegram: TelegramStandIn
) -> None:
    telegram.username = TEST_BOT_USERNAME
    assert links.look(db) == 0
    assert (links.bot_of(db), telegram.menu_button) == (None, None)
    telegram.has_main_web_app = True
    assert links.look(db) == 1
    assert links.bot_of(db) == TEST_BOT_USERNAME
    assert telegram.menu_button == {
        "type": "web_app", "text": BRAND, "web_app": {"url": "https://site.example/tg"},
    }  # fmt: skip
    # Asked again, nothing is set anew.
    calls = len(telegram.calls)
    assert links.look(db) == 0
    assert len(telegram.calls) == calls + 1
    # Telegram cannot be reached: it stays as it was.
    telegram.stop()
    assert links.look(db) == 0
    assert links.bot_of(db) == TEST_BOT_USERNAME


def test_a_bot_that_lost_it_and_a_setting_that_is_off_take_the_button_away(
    db: DbSession, telegram: TelegramStandIn
) -> None:
    telegram.username, telegram.has_main_web_app = TEST_BOT_USERNAME, True
    links.look(db)
    settings_store.set_setting(db, "telegram.open_inside", False)
    assert links.look(db) == 1
    assert telegram.menu_button == {"type": "default"}
    settings_store.set_setting(db, "telegram.open_inside", True)
    assert links.look(db) == 1
    telegram.has_main_web_app = False
    assert links.look(db) == 1
    assert (links.bot_of(db), telegram.menu_button) == (None, {"type": "default"})


# -- into the chat -------------------------------------------------------------------------------


def _send(page: ApiClient, **more: Any) -> Any:
    return page.post(
        "/telegram-app/send-file",
        files={"file": ("bole-telegram.png", b"\x89PNG....", more.pop("kind_of", "image/png"))},
        data={key: str(value) for key, value in more.items()},
    )


@pytest.mark.usefixtures("prepared")
def test_a_sign_goes_into_the_persons_own_chat_with_the_link_that_opens_inside() -> None:
    page = ApiClient()
    assert _send(page).status_code == 401
    _open(page, A_TG)
    _create(page)
    assert _send(page, as_photo=True, kind="store", slug="bole", lang="am").status_code == 200
    (sent,) = [one for one in push.read_dev_push_outbox() if one.get("to_chat")]
    assert (sent["to_chat"], sent["file"]) == ("sendPhoto", "bole-telegram.png")
    assert sent["caption"] == f"https://t.me/{TEST_BOT_USERNAME}?startapp=am_s_bole"
    # No other kind of file, and no address of somebody's own making.
    assert _send(page, kind_of="application/x-msdownload").status_code == 422
    assert _send(page, kind="store", slug="https://evil.example").status_code == 422


def test_what_telegram_gets_is_a_form_with_the_file_and_never_the_token_in_a_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = get_config().model_copy(update={"telegram_push_provider": "bot_api"})
    monkeypatch.setattr(to_chat, "get_config", lambda: config)
    seen: list[tuple[str, dict[str, str], bytes]] = []
    answers = [(200, b"{}"), (403, b"Forbidden: bot can't initiate conversation with a user")]

    def transport(url: str, headers: Any, body: bytes, timeout: float) -> tuple[int, bytes]:
        seen.append((url, dict(headers), body))
        return answers.pop(0)

    monkeypatch.setattr(to_chat, "_transport", transport)
    page = ApiClient()
    _open(page, A_TG)
    _create(page)
    assert _send(page).status_code == 200
    url, headers, body = seen[0]
    assert url.endswith("/sendDocument")
    mark = headers["Content-Type"].split("boundary=")[1].encode()
    assert body.count(b"--" + mark) == 3  # the chat, the file, the end: no empty caption
    assert f'name="chat_id"\r\n\r\n{A_TG}\r\n'.encode() in body
    refused = _send(page)
    assert (refused.status_code, error_code(refused)) == (409, "telegram_may_not_write")
    assert str(config.telegram_bot_token) not in refused.text


def test_the_page_says_in_words_what_each_answer_means() -> None:
    """Every code that a page inside Telegram can get has words in both languages."""
    import json

    messages = Path(__file__).resolve().parents[3] / "web" / "messages"
    for lang in ("en", "am"):
        said = json.loads((messages / f"{lang}.json").read_text(encoding="utf-8"))["apiErrors"]
        for code in (
            "telegram_app_open_again", "telegram_app_has_account", "telegram_data_expired",
            "telegram_data_used", "telegram_may_not_write",
            "telegram_not_connected", "telegram_unreachable", "telegram_messages_off",
            "file_not_for_the_chat", "telegram_app_being_removed", "price_list_empty",
        ):  # fmt: skip
            assert said.get(code), (lang, code)

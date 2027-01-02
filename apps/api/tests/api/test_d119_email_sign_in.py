"""Email and password for everyone (D-119; the founder's decision of 9
December 2026), with Telegram as the second way and staff sign-in unchanged.

Each test here fails on the code before D-119: there the routes, the
columns and the recovery codes did not exist, and signing in was Telegram
(or an SMS code) only.

Four tests changed with the founder's rules after the outside review of
pull request #27 (D-119 section 11, "The fixes of the outside review"; the
new rules have their own tests in `test_d119_review_fixes.py`): wrong
passwords from everywhere now slow new tries down instead of locking the
account (D1), wrong tries no longer end a staff code (D1, N4), and staff
make a code only after checking details of the account's own orders, which
works after a waiting period and, when another member of staff could help,
their approval (D2).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any

import pyotp
import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from markx.accounts import router as accounts_router
from markx.accounts.models import AccountRecoveryCode, Session, StaffRole, User
from markx.audit.models import AuditLog
from markx.core import botcheck, cookies, ratelimit, settings_store
from markx.core.config import Config
from markx.core.settings_am import DESCRIPTIONS_AM
from markx.notifications.models import Notification
from markx.orders import service as orders
from markx.orders.deadlines import ADDIS_ABABA
from markx.orders.models import Order
from tests import telegram_play
from tests.api import test_d115_digital as digital_items
from tests.api.test_d108_guest_checkout import _turnstile
from tests.bazaar import Bazaar, assert_stock_is_consistent
from tests.conftest import TEST_BOT_USERNAME, ApiClient, error_code
from tests.deployment.test_bot_check_switch import off
from tests.deployment.test_production_config import production
from tests.factories import (
    STAFF_PASSWORD,
    add_to_cart,
    address_body,
    checkout,
    join_team,
    make_seller,
    make_staff,
    say_where_buyers_pay,
    staff_client,
)

PASSWORD = "a long enough secret"
NEW_PASSWORD = "another long secret"
TG = 7_700_001
TG_PHONE = "+251911223344"
SUPPORT = "0911000300"
CATALOGUE = "0911000301"
OPS = "0911000302"
LINK = re.compile(rf"^https://t\.me/{TEST_BOT_USERNAME}\?start=([A-Za-z0-9_-]{{43}})$")


def _register(
    client: ApiClient, email: str = "abebe@example.com", password: str = PASSWORD, **extra: Any
) -> Any:
    body = {"name": "Abebe Kebede", "email": email, "password": password, "language": "en"}
    return client.post("/auth/email/register", json={**body, **extra})


def _sign_in(client: ApiClient, email: str = "abebe@example.com", password: str = PASSWORD) -> Any:
    return client.post("/auth/email/sign-in", json={"email": email, "password": password})


def _registered(email: str = "abebe@example.com", ip: str = "203.0.113.10") -> ApiClient:
    client = ApiClient(ip=ip)
    response = _register(client, email)
    assert response.status_code == 201, response.text
    return client


def _answer(response: Any) -> dict[str, Any]:
    """The error answer without its request id, which every answer has its own."""
    error = dict(response.json()["error"])
    error.pop("request_id", None)
    return {"status": response.status_code, **error}


def _set(db: DbSession, key: str, value: Any) -> None:
    settings_store.set_setting(db, key, value)
    db.commit()


def _user(db: DbSession, email: str = "abebe@example.com") -> User:
    db.expire_all()
    user = db.scalar(select(User).where(User.email == email))
    assert user is not None
    return user


# -- 1. registering ---------------------------------------------------------------------------


def test_registering_makes_an_account_signed_in_with_an_unconfirmed_email(db: DbSession) -> None:
    client = ApiClient()
    response = _register(client, "  Abebe@Example.COM ")
    assert response.status_code == 201, response.text
    me = response.json()["me"]
    assert response.json()["is_new_account"] is True
    assert me["email"] == "abebe@example.com"  # stored in lower case
    assert me["email_confirmed"] is False  # MarkX cannot send email yet
    assert me["has_password"] is True
    assert me["phone"] is None
    assert me["name"] == "Abebe Kebede"
    assert me["sign_in_method"] == "password"
    # Signed in at once, with the usual HttpOnly session cookie.
    assert client.http.cookies.get("markx_session")
    assert client.get("/me").json()["email"] == "abebe@example.com"
    user = _user(db)
    assert user.email_confirmed_at is None
    assert user.phone is None
    # Stored the way staff passwords are: Argon2id, never the password.
    assert user.password_hash is not None
    assert user.password_hash.startswith("$argon2id$")
    assert PASSWORD not in user.password_hash
    created = db.scalar(select(AuditLog).where(AuditLog.action == "account.created"))
    assert created is not None
    assert created.after == {"method": "email", "email": "a…@example.com"}


def test_an_email_address_is_one_account_whatever_its_capital_letters(db: DbSession) -> None:
    _registered("sara@example.com")
    again = _register(ApiClient(ip="203.0.113.20"), "SARA@example.com")
    assert again.status_code == 409
    assert error_code(again) == "email_in_use"
    assert db.scalar(select(text("count(*)")).select_from(User)) == 1


def test_registering_checks_the_name_the_address_and_the_password(db: DbSession) -> None:
    client = ApiClient()
    short = _register(client, password="too short")
    assert short.status_code == 422
    assert error_code(short) == "password_too_short"
    assert short.json()["error"]["details"]["min_length"] == 10  # PROVISIONAL P-119-1
    for easy in ("1234567890", "password123", "aaaaaaaaaaaa", "abebe@example.com"):
        refused = _register(client, password=easy)
        assert refused.status_code == 422, easy
        assert error_code(refused) == "password_too_easy", easy
    for wrong in ("abebe", "abebe@", "abebe@example", "a b@example.com", "abebe@exa_mple.com"):
        refused = _register(client, email=wrong)
        assert refused.status_code == 422, wrong
        assert error_code(refused) == "email_invalid", wrong
    nameless = client.post(
        "/auth/email/register", json={"name": "  ", "email": "x@example.com", "password": PASSWORD}
    )
    assert nameless.status_code == 422
    # The minimum is a setting the super administrator may change.
    _set(db, "auth.password_min_length", 12)
    assert error_code(_register(client, password="elevenchars")) == "password_too_short"
    assert db.scalar(select(text("count(*)")).select_from(User)) == 0


def test_registering_while_signed_in_is_refused_so_nobody_gets_two_accounts() -> None:
    client = ApiClient()
    client.sign_in("0911000001")
    response = _register(client)
    assert response.status_code == 409
    assert error_code(response) == "already_signed_in"


def test_registering_needs_the_bot_check_like_a_sign_in_code() -> None:
    # The test bot check refuses the token "bot" (`FakeBotCheck`).
    response = _register(ApiClient(), bot_token="bot")
    assert response.status_code == 403
    assert error_code(response) == "bot_check_failed"


def test_turnstile_must_have_been_solved_for_registering_not_for_signing_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    signed_in_widget = _turnstile(monkeypatch, botcheck.SIGN_IN_ACTION)
    refused = _register(ApiClient(ip="203.0.113.92"), bot_token="test-only-token")
    assert refused.status_code == 403
    assert error_code(refused) == "bot_check_failed"
    assert signed_in_widget.calls[0]["remoteip"] == "203.0.113.92"
    register_widget = _turnstile(monkeypatch, botcheck.REGISTER_ACTION)
    made = _register(ApiClient(ip="203.0.113.92"), bot_token="test-only-token")
    assert made.status_code == 201, made.text
    assert len(register_widget.calls) == 1


def test_new_accounts_from_one_address_are_limited(db: DbSession) -> None:
    _set(db, "auth.registrations_per_ip_per_hour", 2)
    client = ApiClient(ip="203.0.113.30")
    assert _register(client, "one@example.com").status_code == 201
    other = ApiClient(ip="203.0.113.30")
    assert _register(other, "two@example.com").status_code == 201
    third = _register(ApiClient(ip="203.0.113.30"), "three@example.com")
    assert third.status_code == 429
    assert error_code(third) == "registrations_paused"
    assert _register(ApiClient(ip="203.0.113.31"), "three@example.com").status_code == 201


# -- 2. signing in ----------------------------------------------------------------------------


def test_signing_in_with_email_and_password(db: DbSession) -> None:
    _registered()
    browser = ApiClient(ip="203.0.113.40")
    response = _sign_in(browser, " ABEBE@example.com")
    assert response.status_code == 200, response.text
    me = response.json()["me"]
    assert me["email"] == "abebe@example.com"
    assert me["sign_in_method"] == "password"
    assert browser.get("/me").status_code == 200
    # The account was already signed in elsewhere: the person is told.
    user = _user(db)
    told = db.scalars(select(Notification.template).where(Notification.user_id == user.id)).all()
    assert "auth.new_sign_in" in told
    session = db.scalar(
        select(Session).where(Session.user_id == user.id).order_by(Session.created_at.desc())
    )
    assert session is not None
    assert session.sign_in_method == "password"


def test_a_new_session_at_every_sign_in() -> None:
    client = _registered()
    first = client.http.cookies.get("markx_session")
    assert _sign_in(client).status_code == 200
    assert client.http.cookies.get("markx_session") != first


# -- 3. and 4. a wrong password, an unknown email: the same answer -----------------------------


def test_a_wrong_password_is_refused() -> None:
    _registered()
    response = _sign_in(ApiClient(ip="203.0.113.41"), password="not the password")
    assert response.status_code == 401
    assert error_code(response) == "email_password_invalid"


def test_an_unknown_email_gets_exactly_the_answer_a_wrong_password_gets() -> None:
    _registered()
    wrong_password = _sign_in(ApiClient(ip="203.0.113.42"), password="not the password")
    unknown_email = _sign_in(ApiClient(ip="203.0.113.43"), email="nobody@example.com")
    assert _answer(unknown_email) == _answer(wrong_password)
    assert _answer(unknown_email) == {
        "status": 401,
        "code": "email_password_invalid",
        "message": "That email address or password is not right.",
        "message_key": "errors.email_password_invalid",
        "details": {},
    }


# -- 5. too many attempts -----------------------------------------------------------------------


def test_too_many_wrong_passwords_from_one_address_pause_that_address(db: DbSession) -> None:
    _registered()
    attacker = ApiClient(ip="203.0.113.50")
    for _ in range(5):  # auth.password_failures_before_pause, PROVISIONAL P-119-2
        assert _sign_in(attacker, password="guess number one").status_code == 401
    paused = _sign_in(attacker)  # even the right password waits now
    assert paused.status_code == 429
    assert error_code(paused) == "password_sign_in_paused"
    assert paused.json()["error"]["details"]["retry_after_seconds"] > 0
    # An outsider locks out only themselves: the owner, elsewhere, signs in.
    assert _sign_in(ApiClient(ip="198.51.100.60")).status_code == 200


def test_an_unknown_email_is_paused_exactly_like_a_known_one() -> None:
    _registered()
    answers = []
    for email in ("abebe@example.com", "nobody@example.com"):
        client = ApiClient(ip="203.0.113.51")
        for _ in range(5):
            _sign_in(client, email=email, password="guess number one")
        answers.append(_answer(_sign_in(client, email=email, password="guess number one")))
    known, unknown = answers
    assert known["code"] == unknown["code"] == "password_sign_in_paused"
    assert known["status"] == unknown["status"] == 429


def test_wrong_passwords_for_one_account_from_everywhere_are_limited(db: DbSession) -> None:
    """Since the outside review of pull request #27 (D1) they slow new tries
    down and lock nobody out; before, they locked the account for everyone,
    its owner included."""
    owner = _registered()
    _set(db, "auth.password_failures_per_account_per_hour", 3)  # PROVISIONAL P-119-4
    _set(db, "auth.sign_in_slow_seconds", 3600)  # PROVISIONAL P-119-14
    for i in range(3):
        assert (
            _sign_in(ApiClient(ip=f"198.51.100.{70 + i}"), password="guess one").status_code == 401
        )
    # A browser new to the account gets one try from that network, then waits.
    assert _sign_in(ApiClient(ip="198.51.100.90"), password="guess one").status_code == 401
    slowed = _sign_in(ApiClient(ip="198.51.100.91"))
    assert slowed.status_code == 429
    assert error_code(slowed) == "password_sign_in_slowed"
    assert slowed.json()["error"]["details"]["retry_after_seconds"] > 0
    # Another network has its own one try: the owner on a new phone gets in.
    assert _sign_in(ApiClient(ip="192.0.2.90")).status_code == 200
    # The owner's own browser is never slowed.
    for _ in range(3):
        assert _sign_in(owner).status_code == 200


def test_attempts_from_one_address_and_from_one_network_are_limited(db: DbSession) -> None:
    """Only wrong ones since D-192: right ones, as many as they are, use up nothing."""
    _registered()
    _set(db, "auth.password_attempts_per_ip_per_hour", 3)  # PROVISIONAL P-119-5
    client = ApiClient(ip="203.0.113.60")
    for _ in range(5):
        assert _sign_in(ApiClient(ip="203.0.113.60")).status_code == 200
    for _ in range(3):
        assert _sign_in(client, password="guess number one").status_code == 401
    limited = _sign_in(client)
    assert limited.status_code == 429
    assert error_code(limited) == "password_attempts_paused"

    _set(db, "auth.password_attempts_per_ip_per_hour", 60)
    _set(db, "auth.password_attempts_per_network_per_hour", 4)  # PROVISIONAL P-119-6
    # Four more addresses of one network (198.51.100.0/24) share its allowance.
    for i in range(4):
        there = f"198.51.100.{10 + i}"
        assert _sign_in(ApiClient(ip=there)).status_code == 200
        assert _sign_in(ApiClient(ip=there), password="guess one").status_code == 401
    limited = _sign_in(ApiClient(ip="198.51.100.200"))
    assert limited.status_code == 429
    assert error_code(limited) == "password_attempts_paused"
    # Another network is not affected.
    assert _sign_in(ApiClient(ip="192.0.2.77")).status_code == 200


# -- 6. "Forgot password" through Telegram ------------------------------------------------------


def _connect_telegram(client: ApiClient, telegram_id: int = TG) -> None:
    """Connect Telegram from the account page (D-093): the bot's one-time link,
    and the code it then shows, typed on the page (D-130)."""
    response = client.post("/me/telegram/link")
    assert response.status_code == 201, response.text
    match = LINK.fullmatch(response.json()["link"])
    assert match, response.json()["link"]
    answer = telegram_play.open_link(match.group(1), telegram_id)
    assert client.get("/me/telegram").json()["state"] == "waiting_for_code"
    typed = client.post("/me/telegram/code", json={"code": telegram_play.code_of(answer)})
    assert typed.status_code == 200, typed.text
    assert client.get("/me/telegram").json()["state"] == "connected"


@pytest.mark.usefixtures("telegram_linking")
def test_an_email_account_connects_telegram_and_recovers_its_password_through_it(
    db: DbSession,
) -> None:
    owner = _registered()
    _connect_telegram(owner)
    # Signing in with that Telegram account is the same account: no second one.
    phone_browser = ApiClient(ip="198.51.100.80")
    signed = telegram_play.sign_in(phone_browser, TG, TG_PHONE)
    assert signed["me"]["email"] == "abebe@example.com"
    assert signed["me"]["sign_in_method"] == "telegram"
    assert signed["is_new_account"] is False
    assert db.scalar(select(text("count(*)")).select_from(User)) == 1
    # Telegram confirmed a number, which the account had none of until now.
    assert _user(db).phone == TG_PHONE
    assert db.scalar(select(AuditLog).where(AuditLog.action == "account.phone_added")) is not None
    # Forgot password: signed in with Telegram, a new one without the old.
    changed = phone_browser.post("/me/password", json={"new_password": NEW_PASSWORD})
    assert changed.status_code == 200, changed.text
    assert _sign_in(ApiClient(ip="198.51.100.81")).status_code == 401
    assert _sign_in(ApiClient(ip="198.51.100.82"), password=NEW_PASSWORD).status_code == 200
    # Whoever knew the old password was signed out everywhere else.
    assert owner.get("/me").status_code == 401
    assert phone_browser.get("/me").status_code == 200
    user = _user(db)
    entry = db.scalar(select(AuditLog).where(AuditLog.action == "account.password_changed"))
    assert entry is not None
    assert entry.after == {"confirmed_by": "telegram"}
    told = db.scalars(select(Notification.template).where(Notification.user_id == user.id)).all()
    assert "auth.password_changed" in told


@pytest.mark.usefixtures("telegram_linking")
def test_a_telegram_sign_in_stands_in_for_the_old_password_for_30_minutes_only(
    db: DbSession,
) -> None:
    """PROVISIONAL P-119-11: an older Telegram session needs the old password."""
    owner = _registered()
    assert owner.get("/me").json()["password_change_needs_current"] is True
    _connect_telegram(owner)
    phone_browser = ApiClient(ip="198.51.100.84")
    signed = telegram_play.sign_in(phone_browser, TG, TG_PHONE)
    assert signed["me"]["password_change_needs_current"] is False
    assert phone_browser.get("/me").json()["password_change_needs_current"] is False
    # Thirty-one minutes later the same session is no proof any more.
    db.execute(
        update(Session)
        .where(Session.user_id == _user(db).id, Session.sign_in_method == "telegram")
        .values(created_at=datetime.now(UTC) - timedelta(minutes=31))
    )
    db.commit()
    assert phone_browser.get("/me").json()["password_change_needs_current"] is True
    refused = phone_browser.post("/me/password", json={"new_password": NEW_PASSWORD})
    assert refused.status_code == 422
    assert error_code(refused) == "current_password_required"
    assert _sign_in(ApiClient(ip="198.51.100.85")).status_code == 200
    # The old password still works there, or a new sign-in with Telegram.
    again = ApiClient(ip="198.51.100.86")
    telegram_play.sign_in(again, TG, TG_PHONE)
    assert again.post("/me/password", json={"new_password": NEW_PASSWORD}).status_code == 200
    assert _sign_in(ApiClient(ip="198.51.100.87"), password=NEW_PASSWORD).status_code == 200


def test_without_telegram_a_new_password_needs_the_current_one() -> None:
    client = _registered()
    missing = client.post("/me/password", json={"new_password": NEW_PASSWORD})
    assert missing.status_code == 422
    assert error_code(missing) == "current_password_required"
    wrong = client.post(
        "/me/password", json={"current_password": "not the password", "new_password": NEW_PASSWORD}
    )
    assert wrong.status_code == 400
    assert error_code(wrong) == "current_password_wrong"
    right = client.post(
        "/me/password", json={"current_password": PASSWORD, "new_password": NEW_PASSWORD}
    )
    assert right.status_code == 200, right.text
    # This browser stays signed in; the new password works.
    assert client.get("/me").status_code == 200
    assert _sign_in(ApiClient(ip="198.51.100.83"), password=NEW_PASSWORD).status_code == 200


# -- 7. "Forgot password" through MarkX staff ---------------------------------------------------


def _lookup(staff: ApiClient, email: str = "abebe@example.com") -> Any:
    return staff.post("/admin/accounts/lookup", json={"email": email})


def _code_for(staff: ApiClient, user_id: str, check: dict[str, Any] | None = None) -> Any:
    """Make a recovery code. Since the outside review of pull request #27
    (D2) staff send what the person told them about one of their own
    orders (`check`); without it, no code is made."""
    if check is None:
        return staff.post(f"/admin/accounts/{user_id}/recovery-code")
    return staff.post(f"/admin/accounts/{user_id}/recovery-code", json=check)


def _ordered_on() -> str:
    return datetime.now(ADDIS_ABABA).date().isoformat()


def _check(
    order: dict[str, Any], item: str = "Galaxy A16", ordered_on: str | None = None
) -> dict[str, Any]:
    """What the person tells staff: an order's code, an item in it, the day."""
    return {"order_code": order["code"], "item": item, "ordered_on": ordered_on or _ordered_on()}


def _buyer_with_an_order(
    bazaar: Bazaar, email: str = "abebe@example.com", ip: str = "203.0.113.10"
) -> tuple[ApiClient, dict[str, Any]]:
    """An account made with email and password that bought one phone."""
    buyer, address = _email_buyer(bazaar, email, ip)
    add_to_cart(buyer, bazaar.a128["id"], 1)
    placed = checkout(buyer, address, RIDER)
    assert placed.status_code == 201, placed.text
    return buyer, dict(placed.json())


def _let_the_wait_pass(db: DbSession) -> None:
    """As if the waiting period (PROVISIONAL P-119-19) had passed."""
    db.execute(
        update(AccountRecoveryCode)
        .where(AccountRecoveryCode.used_at.is_(None), AccountRecoveryCode.revoked_at.is_(None))
        .values(usable_from=datetime.now(UTC) - timedelta(seconds=1))
    )
    db.commit()


def _usable_code(
    db: DbSession,
    staff: ApiClient,
    approver: ApiClient | None,
    order: dict[str, Any],
    email: str = "abebe@example.com",
) -> str:
    """A code the person can use now: made after the check, its waiting
    period passed, and approved by `approver` when it needs that."""
    made = _code_for(staff, _lookup(staff, email).json()["user_id"], _check(order))
    assert made.status_code == 201, made.text
    if made.json()["needs_approval"]:
        assert approver is not None
        waiting = approver.get("/admin/accounts/recovery-codes").json()
        approved = approver.post(f"/admin/accounts/recovery-codes/{waiting[0]['code_id']}/approve")
        assert approved.status_code == 200, approved.text
    _let_the_wait_pass(db)
    return str(made.json()["code"])


def _recover(client: ApiClient, code: str, email: str = "abebe@example.com") -> Any:
    return client.post(
        "/auth/email/recover", json={"email": email, "code": code, "new_password": NEW_PASSWORD}
    )


def test_staff_give_a_recovery_code_and_the_person_chooses_a_new_password(
    bazaar: Bazaar, db: DbSession
) -> None:
    owner, order = _buyer_with_an_order(bazaar)
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    found = _lookup(support, "ABEBE@example.com")
    assert found.status_code == 200, found.text
    account = found.json()
    assert account["email"] == "abebe@example.com"
    assert account["name"] == "Abebe Kebede"
    assert account["telegram_connected"] is False
    assert account["is_staff"] is False
    assert account["refusal"] is None
    # Since the review of pull request #27 (D2): only after checking details
    # of one of the account's own orders.
    made = _code_for(support, account["user_id"], _check(order))
    assert made.status_code == 201, made.text
    code = made.json()["code"]
    assert re.fullmatch(r"[0-9]{16}", code)  # P-119-18; eight digits before the review
    # It works after the waiting period (P-119-19), once a second member of
    # staff approved it (P-119-21): the bazaar's administrator could help.
    waits = datetime.fromisoformat(made.json()["usable_from"]) - datetime.now(UTC)
    assert timedelta(hours=47, minutes=59) < waits <= timedelta(hours=48)
    assert made.json()["needs_approval"] is True
    # Logged: who made a code for whom, never the code itself.
    issued = db.scalar(select(AuditLog).where(AuditLog.action == "account.recovery_code_issued"))
    assert issued is not None
    assert issued.actor_type == "staff"
    assert code not in str(issued.after)
    assert db.scalar(select(AuditLog).where(AuditLog.action == "account.recovery_lookup"))
    stored = db.scalar(select(AccountRecoveryCode))
    assert stored is not None
    assert code.encode() not in bytes(stored.code_hash)
    user = _user(db)
    told = db.scalars(select(Notification.template).where(Notification.user_id == user.id)).all()
    assert "auth.recovery_code_issued" in told

    # The person, on the "Forgot password" page: email, code, new password.
    person = ApiClient(ip="198.51.100.90")
    spaced = f"{code[:4]} {code[4:8]} {code[8:12]} {code[12:]}"
    assert error_code(_recover(person, spaced)) == "recovery_code_invalid"  # too early
    _let_the_wait_pass(db)
    assert error_code(_recover(person, spaced)) == "recovery_code_invalid"  # not approved
    approved = bazaar.staff.post(f"/admin/accounts/recovery-codes/{stored.id}/approve")
    assert approved.status_code == 200, approved.text
    recovered = _recover(person, spaced)
    assert recovered.status_code == 200, recovered.text
    assert recovered.json()["me"]["sign_in_method"] == "recovery_code"
    assert person.get("/me").status_code == 200
    assert owner.get("/me").status_code == 401  # every earlier session ended
    assert _sign_in(ApiClient(ip="198.51.100.91")).status_code == 401
    assert _sign_in(ApiClient(ip="198.51.100.92"), password=NEW_PASSWORD).status_code == 200
    # Used once.
    again = _recover(ApiClient(ip="198.51.100.93"), code)
    assert again.status_code == 400
    assert error_code(again) == "recovery_code_invalid"
    assert db.scalar(select(AuditLog).where(AuditLog.action == "account.password_recovered"))


def test_a_wrong_or_old_code_gets_one_answer_and_wrong_tries_never_end_a_code(
    bazaar: Bazaar, db: DbSession
) -> None:
    """Before the review of pull request #27 five wrong tries ended a code, so
    a stranger could spend a person's code (N4); since D1, a valid code
    always works and wrong tries only pause the place they come from."""
    _, order = _buyer_with_an_order(bazaar)
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    code = _usable_code(db, support, bazaar.staff, order)
    wrong = "0" * 16 if code != "0" * 16 else "1" * 16
    unknown = _recover(ApiClient(ip="198.51.100.94"), code, email="nobody@example.com")
    first_wrong = _recover(ApiClient(ip="198.51.100.95"), wrong)
    assert _answer(unknown) == _answer(first_wrong)
    assert error_code(first_wrong) == "recovery_code_invalid"
    for i in range(8):
        _recover(ApiClient(ip=f"198.51.100.{100 + i}"), wrong)
    # Nine wrong tries: the right code still works.
    assert _recover(ApiClient(ip="198.51.100.110"), code).status_code == 200
    # An expired code does not work.
    _, second_order = _buyer_with_an_order(bazaar, "second@example.com", "203.0.113.11")
    fresh = _usable_code(db, support, bazaar.staff, second_order, "second@example.com")
    db.execute(
        update(AccountRecoveryCode)
        .where(AccountRecoveryCode.used_at.is_(None))
        .values(
            expires_at=datetime.now(UTC) - timedelta(seconds=1),
            usable_from=datetime.now(UTC) - timedelta(hours=2),
            created_at=datetime.now(UTC) - timedelta(hours=50),
        )
    )
    db.commit()
    expired = _recover(ApiClient(ip="198.51.100.111"), fresh, email="second@example.com")
    assert error_code(expired) == "recovery_code_invalid"


def test_the_recovery_tool_follows_the_not_your_own_shop_rule(
    bazaar: Bazaar, db: DbSession
) -> None:
    # The shop's owner signs in with a phone code and adds an email address.
    ops = staff_client(db, OPS, StaffRole.OPERATIONS)
    owner, seller_id = make_seller(ops, "0911000010")
    added = owner.post("/me/email", json={"email": "shop@example.com", "password": PASSWORD})
    assert added.status_code == 200, added.text
    # They have bought something themselves (D2: staff check an order).
    address = owner.post("/me/addresses", json=address_body(bazaar.area_id))
    add_to_cart(owner, bazaar.a128["id"], 1)
    placed = checkout(owner, str(address.json()["id"]), RIDER)
    assert placed.status_code == 201, placed.text
    # A member of support staff who is also on that shop's team.
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    # In the shop's team as themselves: with their own account, by a link (D-127).
    themselves = ApiClient()
    themselves.sign_in(SUPPORT)
    join_team(owner, seller_id, themselves)
    user_id = _lookup(support, "shop@example.com").json()["user_id"]
    refused = _code_for(support, user_id, _check(placed.json()))
    assert refused.status_code == 403
    assert error_code(refused) == "conflict_of_interest"
    entry = db.scalar(select(AuditLog).where(AuditLog.action == "staff.conflict_refused"))
    assert entry is not None
    assert entry.after["attempted"] == "account.recovery_code"
    assert db.scalar(select(AccountRecoveryCode)) is None
    # Another member of staff may help.
    assert _code_for(ops, user_id, _check(placed.json())).status_code == 201


def test_staff_cannot_make_a_code_for_their_own_or_another_staff_account(db: DbSession) -> None:
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    # The staff member's own account, with an email address added to it.
    customer = ApiClient()
    customer.sign_in(SUPPORT)
    assert (
        customer.post(
            "/me/email", json={"email": "support@example.com", "password": PASSWORD}
        ).status_code
        == 200
    )
    own_id = _lookup(support, "support@example.com").json()["user_id"]
    own = _code_for(support, own_id)
    assert own.status_code == 403
    assert error_code(own) == "conflict_own_account"
    # Another member of staff may not open a staff account with a code either.
    ops = staff_client(db, OPS, StaffRole.OPERATIONS)
    assert _lookup(ops, "support@example.com").json()["is_staff"] is True
    other = _code_for(ops, own_id)
    assert other.status_code == 403
    assert error_code(other) == "staff_account_not_recoverable"


def test_only_staff_who_handle_cases_may_use_the_recovery_tool(db: DbSession) -> None:
    _registered()
    catalogue = staff_client(db, CATALOGUE, StaffRole.CATALOGUE)
    assert error_code(_lookup(catalogue)) == "permission_denied"
    visitor = _registered("someone@example.com", ip="203.0.113.70")
    refused = _lookup(visitor)
    assert refused.status_code == 403
    assert error_code(refused) == "staff_only"
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    assert error_code(_lookup(support, "nobody@example.com")) == "account_not_found"


# -- 8. adding an email address to a Telegram account ------------------------------------------


@pytest.mark.usefixtures("telegram_linking")
def test_a_telegram_account_adds_an_email_and_password_and_stays_one_account(
    db: DbSession,
) -> None:
    browser = ApiClient()
    signed = telegram_play.sign_in(browser, TG, TG_PHONE)
    user_id = signed["me"]["id"]
    assert signed["me"]["has_password"] is False
    added = browser.post("/me/email", json={"email": "Tigist@Example.com", "password": PASSWORD})
    assert added.status_code == 200, added.text
    assert added.json()["email"] == "tigist@example.com"
    assert added.json()["has_password"] is True
    assert added.json()["email_confirmed"] is False
    # The same account signs in with the email address now.
    later = _sign_in(ApiClient(ip="198.51.100.120"), "tigist@example.com")
    assert later.status_code == 200, later.text
    assert later.json()["me"]["id"] == user_id
    assert later.json()["me"]["phone"] == TG_PHONE
    assert db.scalar(select(text("count(*)")).select_from(User)) == 1
    assert db.scalar(select(AuditLog).where(AuditLog.action == "account.email_added"))
    told = db.scalars(select(Notification.template)).all()
    assert "auth.email_added" in told
    # A second email address is refused, and so is making a second account with it.
    twice = browser.post("/me/email", json={"email": "other@example.com", "password": PASSWORD})
    assert error_code(twice) == "email_already_added"
    assert error_code(_register(ApiClient(ip="198.51.100.121"), "TIGIST@example.com")) == (
        "email_in_use"
    )


def test_an_address_another_account_has_cannot_be_added() -> None:
    _registered("taken@example.com")
    phone_user = ApiClient(ip="203.0.113.80")
    phone_user.sign_in("0911000002")
    response = phone_user.post(
        "/me/email", json={"email": "Taken@example.com", "password": PASSWORD}
    )
    assert response.status_code == 409
    assert error_code(response) == "email_in_use"


@pytest.mark.usefixtures("telegram_linking")
def test_a_telegram_account_of_another_person_cannot_be_connected_to_an_email_account(
    db: DbSession,
) -> None:
    # Someone already signs in with Telegram account TG.
    telegram_play.sign_in(ApiClient(ip="198.51.100.130"), TG, TG_PHONE)
    email_account = _registered()
    response = email_account.post("/me/telegram/link")
    match = LINK.fullmatch(response.json()["link"])
    assert match
    telegram_play.open_link(match.group(1), TG)
    assert email_account.get("/me/telegram").json()["state"] == "failed"
    assert _user(db).telegram_id is None
    assert db.scalar(select(text("count(*)")).select_from(User)) == 2


# -- 9. ordering with no confirmed phone number: a guest's limits too (P-119-12) ----------------

RIDER = {"alpha": "seller_rider"}


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _email_buyer(bazaar: Bazaar, email: str, ip: str) -> tuple[ApiClient, str]:
    """A new account made with email and password, with one saved address."""
    client = _registered(email, ip=ip)
    made = client.post("/me/addresses", json=address_body(bazaar.area_id))
    assert made.status_code == 201, made.text
    return client, str(made.json()["id"])


def _network_hashes(db: DbSession) -> dict[str | None, bytes | None]:
    db.expire_all()
    rows = db.execute(
        select(User.email, User.phone, Order.buyer_network_hash).join(
            User, User.id == Order.buyer_user_id
        )
    ).all()
    return {email or phone: hashed for email, phone, hashed in rows}


def _names_the_limit_and_the_way_on(refused: Any, kind: str, limit: int) -> None:
    """Since D-208 the refusal says also from when it is possible again, and how to go on now."""
    details = refused.json()["error"]["details"]
    assert (details["limit_kind"], details["limit"]) == (kind, limit)
    assert set(details) == {"limit_kind", "limit", "order_again_at", "words", "confirm"}
    assert datetime.fromisoformat(details["order_again_at"]) > datetime.now(UTC)
    assert details["words"]


def test_accounts_without_a_confirmed_phone_are_counted_per_network_address_like_guests(
    bazaar: Bazaar, db: DbSession
) -> None:
    # Before D-119 every account had a confirmed phone number, so the limits
    # were per account (D.2). One person may now make many accounts with
    # email: three behind one network address, one open order each...
    _set(db, "guest_checkout.max_open_orders_per_ip", 3)  # 200 as MarkX ships (D-208)
    for n in range(3):
        buyer, address = _email_buyer(bazaar, f"buyer{n}@example.com", "203.0.113.150")
        add_to_cart(buyer, bazaar.a128["id"], 1)
        placed = checkout(buyer, address, RIDER)
        assert placed.status_code == 201, placed.text
    # ...and the fourth is refused, as a fourth guest would be (P-108-4).
    fourth, address = _email_buyer(bazaar, "buyer3@example.com", "203.0.113.150")
    add_to_cart(fourth, bazaar.a256["id"], 1)
    refused = checkout(fourth, address, RIDER)
    assert refused.status_code == 409, refused.text
    assert error_code(refused) == "unconfirmed_network_limit"
    _names_the_limit_and_the_way_on(refused, "open_orders", 3)
    assert "buyer0" not in refused.text  # nothing of the others is named
    # An account with a confirmed number, from the same address, is not counted.
    confirmed = ApiClient(ip="203.0.113.150")
    confirmed.sign_in("0911555090")
    made = confirmed.post("/me/addresses", json=address_body(bazaar.area_id))
    add_to_cart(confirmed, bazaar.b128["id"], 1)
    placed = checkout(confirmed, str(made.json()["id"]), {"beta": "shop_collection"})
    assert placed.status_code == 201, placed.text
    # Operations may raise the limit, as for guests.
    _set(db, "guest_checkout.max_open_orders_per_ip", 4)
    assert checkout(fourth, address, RIDER).status_code == 201
    # Only a keyed hash of the address is kept, and only for those accounts.
    hashes = _network_hashes(db)
    expected = orders.unconfirmed_network_hash("203.0.113.150")
    assert [hashes[f"buyer{n}@example.com"] for n in range(4)] == [expected] * 4
    assert hashes["+251911555090"] is None
    assert b"203.0.113.150" not in expected
    assert_stock_is_consistent(db)
    # The database keeps the rule: a guest's order never carries it.
    with pytest.raises(IntegrityError, match="ck_orders_buyer_network_hash_of_an_account"):
        db.execute(
            update(Order)
            .where(Order.buyer_network_hash.is_not(None))
            .values(buyer_network_hash=b"too short")
        )
    db.rollback()


@pytest.mark.usefixtures("telegram_linking")
def test_an_account_without_a_confirmed_phone_is_a_brand_new_buyer_until_telegram_confirms_one(
    bazaar: Bazaar, db: DbSession
) -> None:
    buyer, address = _email_buyer(bazaar, "abebe@example.com", "203.0.113.160")
    # Older than the 30 days an account counts as brand-new (F-27)...
    db.execute(
        update(User)
        .where(User.email == "abebe@example.com")
        .values(created_at=datetime.now(UTC) - timedelta(days=60))
    )
    db.commit()
    add_to_cart(buyer, bazaar.a128["id"], 3)  # 3 x 18,500 + 150 = ETB 55,650
    refused = checkout(buyer, address, RIDER)
    # ...yet with no confirmed number it pays at the door only as a guest may.
    assert refused.status_code == 409, refused.text
    assert error_code(refused) == "new_buyer_order_too_large"
    # The limit, and since D-183 the words that are true for this person.
    details = refused.json()["error"]["details"]
    assert details == {
        "limit_santim": 5_000_000, "words": details["words"], "confirm": details["confirm"],
    }  # fmt: skip
    assert "50,000" in details["words"][0]
    # What to do, with the one button for it, and without Telegram (D-215).
    assert "200,000" in details["words"][1]
    assert details["words"][2].startswith("ያለ ቴሌግራም፦")
    assert details["confirm"]["button"] == "ቁጥሬን በቴሌግራም አረጋግጥ"
    # Telegram confirms a number (the same account, D-101): the account now
    # counts as its age says, and nothing of its address is kept.
    _connect_telegram(buyer)
    telegram_play.sign_in(ApiClient(ip="198.51.100.90"), TG, TG_PHONE)
    assert _user(db).phone == TG_PHONE
    placed = checkout(buyer, address, RIDER)
    assert placed.status_code == 201, placed.text
    assert _network_hashes(db) == {"abebe@example.com": None}


def test_the_units_waiting_count_per_network_address_without_a_confirmed_phone(
    bazaar: Bazaar, db: DbSession
) -> None:
    # Room for bigger orders, so the unit limits (5 of an offer) decide.
    _set(db, "risk.new_account_max_order_value_santim", 100_000_000)
    _set(db, "risk.new_account_max_open_orders", 10)
    _set(db, "guest_checkout.waiting_pieces_per_ip_and_offer", 5)  # 100 as MarkX ships (D-208)
    first, address = _email_buyer(bazaar, "first@example.com", "203.0.113.180")
    add_to_cart(first, bazaar.a128["id"], 3)
    assert checkout(first, address, RIDER).status_code == 201
    neighbour, theirs = _email_buyer(bazaar, "neighbour@example.com", "203.0.113.180")
    add_to_cart(neighbour, bazaar.a128["id"], 3)  # 3 + 3 > 5 from one address
    refused = checkout(neighbour, theirs, RIDER)
    assert error_code(refused) == "unconfirmed_network_limit"
    _names_the_limit_and_the_way_on(refused, "unconfirmed_offer", 5)
    add_to_cart(neighbour, bazaar.a128["id"], 2)  # two fit
    assert checkout(neighbour, theirs, RIDER).status_code == 201
    assert_stock_is_consistent(db)


def test_checkouts_without_a_confirmed_phone_are_limited_per_network_address_each_hour(
    bazaar: Bazaar, db: DbSession
) -> None:
    _set(db, "orders.max_order_value_santim", 1_000_000)
    _set(db, "guest_checkout.attempts_per_ip_per_hour", 2)  # P-108-5's setting
    buyer, address = _email_buyer(bazaar, "busy@example.com", "203.0.113.170")
    add_to_cart(buyer, bazaar.a128["id"], 1)
    assert error_code(checkout(buyer, address, RIDER)) == "order_too_large"
    assert error_code(checkout(buyer, address, RIDER)) == "order_too_large"
    limited = checkout(buyer, address, RIDER)
    assert limited.status_code == 409  # with the way on, since D-208
    assert error_code(limited) == "unconfirmed_network_limit"
    _names_the_limit_and_the_way_on(limited, "attempts", 2)
    assert ratelimit.current("checkout:unconfirmed:ip:203.0.113.170", timedelta(hours=1)) == 3
    # A buyer with a confirmed number behind the same address is not held back.
    confirmed = ApiClient(ip="203.0.113.170")
    confirmed.sign_in("0911555091")
    made = confirmed.post("/me/addresses", json=address_body(bazaar.area_id))
    add_to_cart(confirmed, bazaar.a256["id"], 1)
    # Refused for its total only, never for the address's count.
    assert error_code(checkout(confirmed, str(made.json()["id"]), RIDER)) == "order_too_large"


def test_an_account_without_a_phone_buys_a_digital_item_and_its_shop_sees_no_number(
    bazaar: Bazaar, db: DbSession
) -> None:
    """A digital order has no delivery address: the shop sees the buyer's own
    name and number once it accepts (D-115). An account made with an email
    address has no number, so the shop sees the name and none, and nothing
    fails: the item reaches the buyer once the shop records the payment. The
    shop's list of customers, kept by phone number (S-11), leaves this buyer
    out."""
    say_where_buyers_pay(bazaar.a, bazaar.a_id)  # or it could accept none (D-132)
    listing = digital_items._digital(bazaar, "file")
    added = digital_items._upload(bazaar, listing["product_id"], digital_items.PHOTO)
    assert added.status_code == 200, added.text
    buyer, _ = _email_buyer(bazaar, "dawit@example.com", "203.0.113.180")
    add_to_cart(buyer, listing["offer_id"])
    placed = digital_items._place(buyer, payment_method="telebirr")
    assert placed.status_code == 201, placed.text
    order = placed.json()
    (part,) = order["seller_orders"]
    (item,) = part["items"]
    shop = f"/seller/{bazaar.a_id}/orders/{part['id']}"
    assert bazaar.a.post(f"{shop}/confirm", json={}).status_code == 200
    seen = bazaar.a.get(shop, params={"lang": "en"})
    assert seen.status_code == 200, seen.text
    contact = seen.json()["buyer"]
    assert (contact["recipient_name"], contact["phone"]) == ("Abebe Kebede", None)
    paid = bazaar.a.post(f"{shop}/payment", json={"method": "telebirr"})
    assert paid.status_code == 200, paid.text
    issued = buyer.post(f"/me/orders/{order['id']}/items/{item['id']}/download-link")
    assert issued.status_code == 200, issued.text
    assert buyer.http.get(issued.json()["url"]).content == digital_items.PHOTO
    customers = bazaar.a.get(f"/seller/{bazaar.a_id}/customers", params={"lang": "en"})
    assert customers.status_code == 200, customers.text
    codes = [o["order_code"] for c in customers.json() for o in c["recent_orders"]]
    assert order["code"] not in codes


# -- staff keep their own, stronger sign-in -----------------------------------------------------


def test_an_email_sign_in_never_stands_in_for_telegram_in_the_staff_step(db: DbSession) -> None:
    secret = make_staff(db, SUPPORT, StaffRole.SUPPORT)
    member = ApiClient()
    member.sign_in(SUPPORT)
    assert (
        member.post(
            "/me/email", json={"email": "staff@example.com", "password": PASSWORD}
        ).status_code
        == 200
    )
    browser = ApiClient(ip="198.51.100.140")
    assert _sign_in(browser, "staff@example.com").status_code == 200
    step = browser.post(
        "/auth/staff/step-up",
        json={"password": STAFF_PASSWORD, "totp_code": pyotp.TOTP(secret).now()},
    )
    assert step.status_code == 403
    assert error_code(step) == "staff_telegram_required"
    # The staff desk stays closed to that session.
    assert browser.get("/admin/staff").status_code == 403


# -- the sign-in methods, and a real server ------------------------------------------------------


def test_every_server_offers_email_and_password(client: ApiClient, db: DbSession) -> None:
    methods = client.get("/auth/methods").json()
    assert methods["email"] is True
    # The pages learn the shortest password allowed from the API (P-119-1).
    assert methods["password_min_length"] == 10
    _set(db, "auth.password_min_length", 12)
    assert client.get("/auth/methods").json()["password_min_length"] == 12


def test_a_real_server_allows_email_sign_in_while_every_other_check_stays(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The founder's launch configuration (the bot check off, D-111) starts...
    real = Config(**off())
    assert real.is_real_environment
    # ...and the checks that keep a real server safe still refuse to start.
    for unsafe in (
        {"cookie_secure": False},
        {"bot_check_provider": "fake"},
        {"log_level": "DEBUG"},
    ):
        with pytest.raises(ValueError, match="unsafe configuration"):
            Config(**production(**unsafe))
    monkeypatch.setattr(accounts_router, "get_config", lambda: real)
    monkeypatch.setattr(botcheck, "get_config", lambda: real)
    monkeypatch.setattr(cookies, "get_config", lambda: real)
    client = ApiClient()
    assert client.get("/auth/methods").json()["email"] is True
    response = _register(client)
    assert response.status_code == 201, response.text
    cookie = response.headers["set-cookie"]
    assert "__Host-session=" in cookie  # bound to exactly this address (D-197)
    assert "markx_session=" not in cookie
    assert "HttpOnly" in cookie
    assert "Secure" in cookie  # a real server's cookies


# -- the database keeps the rules ----------------------------------------------------------------


def test_the_database_keeps_one_lower_case_address_with_a_password(db: DbSession) -> None:
    now = datetime.now(UTC)
    for values, constraint in (
        ({}, "ck_users_phone_or_email"),
        ({"email": "Upper@example.com", "password_hash": "x", "password_changed_at": now},
         "ck_users_email_lower_case_format"),
        ({"email": "a@example.com"}, "ck_users_email_comes_with_a_password"),
        ({"phone": "+251911000099", "email_confirmed_at": now}, "ck_users_confirmed_email_exists"),
    ):  # fmt: skip
        db.add(User(language="en", **values))
        with pytest.raises(IntegrityError, match=constraint):
            db.flush()
        db.rollback()


def test_the_sign_in_settings_are_provisional_in_both_languages() -> None:
    keys = [
        "auth.password_min_length", "auth.password_failures_before_pause",
        "auth.password_pause_minutes", "auth.password_failures_per_account_per_hour",
        "auth.password_attempts_per_ip_per_hour", "auth.password_attempts_per_network_per_hour",
        "auth.registrations_per_ip_per_hour", "auth.recovery_code_minutes",
    ]  # fmt: skip
    specs = settings_store.SETTINGS
    # What a whole address or network may do has new values since D-208.
    wider = {5: 300, 6: 1_500, 7: 300}
    for number, key in enumerate(keys, start=1):
        name = "P-208-7" if number in wider else f"P-119-{number}"
        assert specs[key].description.startswith(f"PROVISIONAL ({name})"), key
        assert DESCRIPTIONS_AM[key].startswith(f"ጊዜያዊ ({name})"), key
        assert specs[key].default == wider.get(number, specs[key].default), key
    assert specs["auth.password_min_length"].default == 10

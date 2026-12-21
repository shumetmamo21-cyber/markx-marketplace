"""F-36, decided by the founder (D-121): signing in with Telegram never
connects to an existing account just because the phone number matches, not
even an account that never had a Telegram account.

The only ways to connect Telegram to an existing account are:

* signing in to that account first, with its email address and password,
  and connecting Telegram there (on the account page, or with "Sign in with
  email and connect Telegram" when Telegram asks); or
* an invitation link made for that person by whoever added them (a shop's
  team manager for a team member, a super administrator for a member of
  staff), opened in Telegram by the Telegram account that has the number
  the link was made for.

Everything else asks first, as F-35 decided (D-120), and "Create a new
account" is refused while the number is on another account: one number, one
account.

Every test here runs as MarkX ships. Each fails on the code before D-121,
where the first Telegram account that shared an account's number was
connected to it and signed in, and no invitation link existed.

Telegram is played by the tests (`tests/telegram_play.py`): nothing is sent
to or received from Telegram.
"""

from __future__ import annotations

import ast
import re
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pyotp
import pytest
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

import markx
from markx.accounts import telegram_sign_in
from markx.accounts.models import AccountRecoveryCode, Session, StaffRole, User
from markx.audit.models import AuditLog
from markx.audit.service import Actor
from markx.core import settings_store
from markx.core.db import get_session_factory
from markx.core.phone import normalize_phone
from markx.core.settings_am import DESCRIPTIONS_AM
from markx.sellers import service as sellers
from markx.sellers.models import Seller
from tests import telegram_play as tg
from tests.api.test_d119_email_sign_in import (
    PASSWORD,
    RIDER,
    _recover,
    _registered,
    _usable_code,
)
from tests.bazaar import Bazaar
from tests.conftest import TEST_BOT_USERNAME, ApiClient, error_code
from tests.factories import (
    STAFF_PASSWORD,
    add_to_cart,
    approve_seller,
    checkout,
    make_seller,
    make_staff,
    staff_client,
    start_application,
    submit_application,
)

pytestmark = [
    pytest.mark.founders_telegram_choice,
    pytest.mark.usefixtures("telegram_linking"),
]

ADMIN = "0911000300"
SUPPORT = "0911000310"
OWNER = "0911000010"
OTHER_OWNER = "0911000020"
LOCAL = "0911556677"  # the number a shop or staff typed
PHONE = "251911556677"  # the same number, as Telegram shares it
E164 = "+251911556677"
OTHER_PHONE = "251911778899"
EMAIL = "sara@example.com"
SARA_TG = 740_600_100  # the person the number belongs to today
STRANGER_TG = 740_600_999  # someone else
INVITATION_LINK = re.compile(
    rf"^https://t\.me/{TEST_BOT_USERNAME}\?start=(iv-[A-Za-z0-9_-]{{43}})$"
)


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


# -- helpers ----------------------------------------------------------------------------------


def _user(db: DbSession, **where: Any) -> User | None:
    db.rollback()
    db.expire_all()
    query = select(User)
    for column, value in where.items():
        query = query.where(getattr(User, column) == value)
    return db.scalar(query)


def _users(db: DbSession) -> int:
    db.rollback()
    return int(db.scalar(select(func.count()).select_from(User)) or 0)


def _audit(db: DbSession, action: str) -> list[AuditLog]:
    db.rollback()
    return list(db.scalars(select(AuditLog).where(AuditLog.action == action)))


def _shop_with_a_member_added_by_number(
    db: DbSession, owner_phone: str = OWNER, tin: str = "0012345678", trade_name: str = "Abebe"
) -> tuple[ApiClient, str, dict[str, Any]]:
    """A trading shop whose owner added a manager by typing a phone number
    nobody has an account for. Returns the owner's browser, the shop's id and
    the new member as the API lists it."""
    staff = staff_client(db, ADMIN)
    owner, seller_id = make_seller(staff, owner_phone, tin=tin, trade_name=trade_name)
    added = owner.post(f"/seller/{seller_id}/members", json={"phone": LOCAL})
    assert added.status_code == 201, added.text
    return owner, seller_id, dict(added.json())


def _to_the_question(browser: ApiClient, telegram_id: int, phone: str = PHONE) -> dict[str, Any]:
    """Continue with Telegram up to the moment Telegram confirmed the number.
    Returns the bot's answer to the shared number."""
    tg.open_link(tg.start(browser), telegram_id)
    return tg.share_phone(telegram_id, phone)


def _nobody_is_signed_in(browser: ApiClient) -> None:
    assert browser.get("/me").status_code == 401
    assert browser.get("/me/addresses").status_code == 401
    assert browser.get("/me/orders").status_code == 401


def _asked_then_refused(db: DbSession, browser: ApiClient, telegram_id: int) -> None:
    """Someone whose Telegram account has no MarkX account shares a number
    that is on an account: MarkX asks first, as for anyone new (F-35), and
    "Create a new account" is refused. Nobody is signed in at any point, and
    no account is made, connected or changed."""
    people = _users(db)
    answer = _to_the_question(browser, telegram_id)
    # Exactly what a brand-new person is asked: the question does not say
    # whether the number has an account.
    assert answer["text"] == telegram_sign_in.REPLIES["choose"]
    state = tg.check(browser).json()
    assert (state["state"], state["me"]) == ("choosing", None)
    _nobody_is_signed_in(browser)
    created = browser.post("/auth/telegram/sign-in/create")
    assert created.status_code == 200, created.text
    assert (created.json()["state"], created.json()["reason"], created.json()["me"]) == (
        "refused",
        "phone_on_other_account",
        None,
    )
    _nobody_is_signed_in(browser)
    assert _users(db) == people, "no account was made"
    assert _user(db, telegram_id=telegram_id) is None
    assert _user(db, bound_telegram_id=telegram_id) is None
    assert _audit(db, "telegram.linked") == []


def _make_invitation(inviter: ApiClient, path: str) -> str:
    """The inviter asks for an invitation link. Returns its start payload."""
    made = inviter.post(path)
    assert made.status_code == 201, made.text
    match = INVITATION_LINK.fullmatch(made.json()["link"])
    assert match, made.json()["link"]
    expires = datetime.fromisoformat(made.json()["expires_at"])
    assert expires > datetime.now(UTC)
    return match.group(1)


def _member_invitation(owner: ApiClient, seller_id: str, member_id: str) -> str:
    return _make_invitation(owner, f"/seller/{seller_id}/members/{member_id}/invitation")


def _replies() -> dict[str, str]:
    from markx.accounts import invitations

    return dict(invitations.REPLIES)


def _accept(payload: str, telegram_id: int, phone: str = PHONE) -> dict[str, Any]:
    """The person opens the invitation link in Telegram and shares their
    number with Telegram's button. Returns the bot's last answer."""
    opened = tg.open_link(payload, telegram_id)
    assert opened["text"] == _replies()["share_phone"], opened
    assert opened["reply_markup"]["keyboard"][0][0]["request_contact"] is True
    return tg.share_phone(telegram_id, phone)


def _invitation_rows(db: DbSession) -> list[dict[str, Any]]:
    db.rollback()
    rows = db.execute(
        text(
            "select status, failure_reason, telegram_id, kind, octet_length(token_hash) as bytes "
            "from account_invitations order by created_at, id"
        )
    )
    return [dict(row._mapping) for row in rows]


# == 1. a recycled number never reaches an account that has no Telegram ======================


def test_a_recycled_number_never_reaches_a_team_member_added_by_number(db: DbSession) -> None:
    """A shop's owner added a manager by phone number. The phone company has
    since given that number to a stranger, who continues with Telegram."""
    _owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    account = _user(db, phone=E164)
    assert account is not None
    assert (account.telegram_id, account.bound_telegram_id) == (None, None)

    stranger = ApiClient(ip="192.0.2.50")
    _asked_then_refused(db, stranger, STRANGER_TG)
    # The account is exactly as the owner made it, and the shop is out of reach.
    after = _user(db, phone=E164)
    assert after is not None
    assert str(after.id) == member["user_id"]
    assert (after.telegram_id, after.bound_telegram_id, after.last_seen_at) == (None, None, None)
    assert stranger.get(f"/seller/{seller_id}").status_code == 401
    # Trying again changes nothing: the number alone is never enough.
    _asked_then_refused(db, ApiClient(ip="192.0.2.51"), STRANGER_TG)


def test_a_recycled_number_never_reaches_a_staff_account_made_by_number(db: DbSession) -> None:
    """A super administrator made a staff account by phone number; a stranger
    who now has the number cannot reach it, with or without the password."""
    secret = make_staff(db, LOCAL, StaffRole.SUPPORT)
    stranger = ApiClient(ip="192.0.2.52")
    _asked_then_refused(db, stranger, STRANGER_TG)
    # No session, so the staff step has nothing to stand on.
    step = stranger.post(
        "/auth/staff/step-up",
        json={"password": STAFF_PASSWORD, "totp_code": pyotp.TOTP(secret).now()},
    )
    assert step.status_code == 401
    account = _user(db, phone=E164)
    assert account is not None
    assert (account.telegram_id, account.bound_telegram_id) == (None, None)


def test_a_recycled_number_never_reaches_an_account_with_orders_made_by_sms(
    bazaar: Bazaar, db: DbSession
) -> None:
    """An account made with an SMS code, with an address and an order, that
    never had Telegram: a stranger with its number reads nothing of it."""
    buyer, address = bazaar.buyer(LOCAL)
    add_to_cart(buyer, bazaar.a128["id"], 1)
    assert checkout(buyer, address, RIDER).status_code == 201
    assert buyer.post("/auth/sign-out").status_code == 200

    stranger = ApiClient(ip="192.0.2.53")
    _asked_then_refused(db, stranger, STRANGER_TG)
    account = _user(db, phone=E164)
    assert account is not None
    assert (account.telegram_id, account.bound_telegram_id) == (None, None)


def test_the_bots_create_button_is_refused_too(db: DbSession) -> None:
    _shop_with_a_member_added_by_number(db)
    people = _users(db)
    browser = ApiClient(ip="192.0.2.54")
    assert _to_the_question(browser, STRANGER_TG)["text"] == telegram_sign_in.REPLIES["choose"]
    pressed = tg.webhook(tg._envelope(STRANGER_TG, text=telegram_sign_in.CREATE_BUTTON))
    assert pressed["text"] == telegram_sign_in.REPLIES["refused"]
    state = tg.check(browser).json()
    assert (state["state"], state["reason"], state["me"]) == (
        "refused",
        "phone_on_other_account",
        None,
    )
    _nobody_is_signed_in(browser)
    assert _users(db) == people
    assert _user(db, bound_telegram_id=STRANGER_TG) is None


def test_with_the_question_switched_off_the_number_is_refused_at_once(db: DbSession) -> None:
    """Operations may switch F-35's question off (the setting
    `auth.telegram_ask_before_new_account`). The number still opens nothing."""
    _shop_with_a_member_added_by_number(db)
    settings_store.set_setting(db, "auth.telegram_ask_before_new_account", False)
    db.commit()
    people = _users(db)
    browser = ApiClient(ip="192.0.2.55")
    answer = _to_the_question(browser, STRANGER_TG)
    assert answer["text"] == telegram_sign_in.REPLIES["refused"]
    state = tg.check(browser).json()
    assert (state["state"], state["reason"], state["me"]) == (
        "refused",
        "phone_on_other_account",
        None,
    )
    _nobody_is_signed_in(browser)
    assert _users(db) == people
    account = _user(db, phone=E164)
    assert account is not None
    assert (account.telegram_id, account.bound_telegram_id) == (None, None)


def test_a_blocked_account_with_the_number_is_answered_like_any_other(db: DbSession) -> None:
    """The stranger's Telegram account has nothing to do with the account
    that has the number, so they are not told that it is blocked."""
    _shop_with_a_member_added_by_number(db)
    db.execute(text("update users set status = 'blocked' where phone = :phone"), {"phone": E164})
    db.commit()
    _asked_then_refused(db, ApiClient(ip="192.0.2.56"), STRANGER_TG)


def test_a_refused_person_can_still_make_an_account_with_another_number(db: DbSession) -> None:
    """The refusal is about the number, not the person: with a number nobody
    has, the same Telegram account makes its own account as usual."""
    _shop_with_a_member_added_by_number(db)
    _asked_then_refused(db, ApiClient(ip="192.0.2.57"), STRANGER_TG)
    browser = ApiClient(ip="192.0.2.58")
    assert (
        _to_the_question(browser, STRANGER_TG, OTHER_PHONE)["text"]
        == (telegram_sign_in.REPLIES["choose"])
    )
    made = browser.post("/auth/telegram/sign-in/create").json()
    assert (made["state"], made["is_new_account"]) == ("signed_in", True)
    assert made["me"]["phone"] == f"+{OTHER_PHONE}"
    assert made["me"]["sellers"] == []


def test_after_a_staff_recovery_code_the_number_alone_still_connects_nothing(
    bazaar: Bazaar, db: DbSession
) -> None:
    """Before D-121, the seven days after a staff recovery code (D-119,
    P-119-20) only delayed the first Telegram account with the account's
    number: afterwards it took the account. Now the number alone connects
    nothing, during the seven days or after them; the person signed in to
    the account connects Telegram there, as before, once they are over."""
    person, address = bazaar.buyer(LOCAL)
    assert person.post("/me/email", json={"email": EMAIL, "password": PASSWORD}).status_code == 200
    add_to_cart(person, bazaar.a128["id"], 1)
    placed = checkout(person, address, RIDER)
    assert placed.status_code == 201, placed.text
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    code = _usable_code(db, support, bazaar.staff, placed.json(), EMAIL)
    owner = ApiClient(ip="198.51.100.82")
    assert _recover(owner, code, EMAIL).status_code == 200

    # During the seven days: refused for the number itself, like any number
    # that is on an account, and signed in nowhere.
    _asked_then_refused(db, ApiClient(ip="198.51.100.83"), STRANGER_TG)
    assert owner.get("/me").json()["telegram_connect_blocked_until"] is not None
    # After them: exactly the same. Before D-121 this sign-in took the account.
    db.execute(
        update(AccountRecoveryCode)
        .where(AccountRecoveryCode.used_at.is_not(None))
        .values(used_at=datetime.now(UTC) - timedelta(days=7, minutes=1))
    )
    db.commit()
    _asked_then_refused(db, ApiClient(ip="198.51.100.84"), STRANGER_TG)
    account = _user(db, phone=E164)
    assert account is not None
    assert (account.telegram_id, account.bound_telegram_id) == (None, None)
    # The owner, signed in, connects their own Telegram account on the
    # account page (D-093), which the seven days no longer hold back.
    assert owner.get("/me").json()["telegram_connect_blocked_until"] is None
    link = owner.post("/me/telegram/link")
    assert link.status_code == 201, link.text
    assert tg.open_link(link.json()["link"].rsplit("start=", 1)[1], SARA_TG)["text"].startswith(
        "✅"
    )
    account = _user(db, phone=E164)
    assert account is not None
    assert (account.telegram_id, account.bound_telegram_id) == (SARA_TG, SARA_TG)


def test_a_refused_number_leaves_the_owners_recovery_request_alone(
    bazaar: Bazaar, db: DbSession
) -> None:
    """Before D-121 the first Telegram account with the account's number was
    signed in to it, and that sign-in cancelled the recovery code staff had
    made for the owner (`owner_signed_in`). Now whoever holds the number is
    nobody to the account: refused, and the owner's code still works."""
    person, address = bazaar.buyer(LOCAL)
    assert person.post("/me/email", json={"email": EMAIL, "password": PASSWORD}).status_code == 200
    add_to_cart(person, bazaar.a128["id"], 1)
    placed = checkout(person, address, RIDER)
    assert placed.status_code == 201, placed.text
    assert person.post("/auth/sign-out").status_code == 200
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    code = _usable_code(db, support, bazaar.staff, placed.json(), EMAIL)

    _asked_then_refused(db, ApiClient(ip="198.51.100.85"), STRANGER_TG)
    db.rollback()
    request = db.scalar(select(AccountRecoveryCode))
    assert request is not None
    assert (request.revoked_at, request.revoked_reason, request.used_at) == (None, None, None)
    assert _audit(db, "account.recovery_cancelled") == []
    owner = ApiClient(ip="198.51.100.86")
    assert _recover(owner, code, EMAIL).status_code == 200
    assert owner.get("/me").json()["email"] == EMAIL


# == 2. signing in first, then connecting Telegram, still works =============================


def _account_with_a_number_and_a_password(ip: str = "203.0.113.70") -> str:
    """An account made with an SMS code that added an email address and a
    password and never had Telegram; signed out. Returns its id."""
    person = ApiClient(ip=ip)
    signed_in = person.sign_in(LOCAL)
    added = person.post("/me/email", json={"email": EMAIL, "password": PASSWORD})
    assert added.status_code == 200, added.text
    assert person.post("/auth/sign-out").status_code == 200
    return str(signed_in["me"]["id"])


def test_the_number_alone_opens_nothing_but_the_password_connects_telegram(
    db: DbSession,
) -> None:
    """ "Sign in with email and connect Telegram": the person proves the
    account is theirs with its password, and only then is Telegram connected."""
    account_id = _account_with_a_number_and_a_password()
    people = _users(db)
    browser = ApiClient(ip="192.0.2.60")
    # Telegram confirmed the account's own number, and still nobody is
    # signed in: MarkX asks.
    assert _to_the_question(browser, SARA_TG)["text"] == telegram_sign_in.REPLIES["choose"]
    assert tg.check(browser).json()["state"] == "choosing"
    _nobody_is_signed_in(browser)
    before = _user(db, phone=E164)
    assert before is not None
    assert (before.telegram_id, before.bound_telegram_id) == (None, None)
    # A wrong password connects nothing.
    wrong = browser.post(
        "/auth/telegram/sign-in/connect-email", json={"email": EMAIL, "password": "not the one"}
    )
    assert wrong.status_code == 401, wrong.text
    _nobody_is_signed_in(browser)
    # The right one signs in and connects Telegram to that very account.
    connected = browser.post(
        "/auth/telegram/sign-in/connect-email", json={"email": EMAIL, "password": PASSWORD}
    )
    assert connected.status_code == 200, connected.text
    body = connected.json()
    assert (body["telegram_connected"], body["reason"]) == (True, None)
    assert (body["me"]["id"], body["me"]["phone"], body["me"]["email"]) == (
        account_id,
        E164,
        EMAIL,
    )
    after = _user(db, phone=E164)
    assert after is not None
    assert (str(after.id), after.telegram_id, after.bound_telegram_id) == (
        account_id,
        SARA_TG,
        SARA_TG,
    )
    assert _users(db) == people, "no second account"
    methods = [entry.after["method"] for entry in _audit(db, "telegram.linked") if entry.after]
    assert methods == ["telegram_sign_in_email"]
    # From now on Telegram alone signs in to it, with no question.
    again = tg.sign_in(ApiClient(ip="192.0.2.61"), SARA_TG, PHONE)
    assert (again["me"]["id"], again["is_new_account"]) == (account_id, False)


def test_signing_in_first_and_connecting_on_the_account_page_still_works(db: DbSession) -> None:
    """The account page's "Connect Telegram" (D-093), for someone signed in
    with their email address and password."""
    account_id = _account_with_a_number_and_a_password()
    # Before connecting, Telegram with the account's number signs nobody in.
    early = ApiClient(ip="192.0.2.62")
    assert _to_the_question(early, SARA_TG)["text"] == telegram_sign_in.REPLIES["choose"]
    _nobody_is_signed_in(early)

    person = ApiClient(ip="203.0.113.71")
    signed_in = person.post("/auth/email/sign-in", json={"email": EMAIL, "password": PASSWORD})
    assert signed_in.status_code == 200, signed_in.text
    link = person.post("/me/telegram/link")
    assert link.status_code == 201, link.text
    token = link.json()["link"].rsplit("start=", 1)[1]
    assert tg.open_link(token, SARA_TG)["text"].startswith("✅")
    assert person.get("/me/telegram").json()["state"] == "connected"
    account = _user(db, phone=E164)
    assert account is not None
    assert (str(account.id), account.telegram_id) == (account_id, SARA_TG)
    # Telegram now signs in to that account, and a stranger with the number
    # is refused as for any account that has a Telegram account (D-101).
    again = tg.sign_in(ApiClient(ip="192.0.2.63"), SARA_TG, PHONE)
    assert again["me"]["id"] == account_id
    stranger = ApiClient(ip="192.0.2.64")
    assert _to_the_question(stranger, STRANGER_TG)["text"] == telegram_sign_in.REPLIES["refused"]
    assert tg.check(stranger).json()["reason"] == "phone_on_other_telegram"


# == 3. an invitation link made for that person ==============================================


def test_an_invitation_link_connects_telegram_to_a_team_member_added_by_number(
    db: DbSession,
) -> None:
    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    # The owner sees that this person cannot sign in yet and needs a link.
    listed = {m["id"]: m for m in owner.get(f"/seller/{seller_id}/members").json()}
    assert listed[member["id"]]["can_invite"] is True
    assert all(m["can_invite"] is False for m in listed.values() if m["id"] != member["id"])

    payload = _member_invitation(owner, seller_id, member["id"])
    # Only a keyed hash of the link is stored.
    rows = _invitation_rows(db)
    assert [(r["status"], r["kind"], r["bytes"], r["telegram_id"]) for r in rows] == [
        ("pending", "seller_member", 32, None)
    ]
    made = _audit(db, "account.invitation_created")
    assert len(made) == 1
    assert payload.removeprefix("iv-") not in str(made[0].after)

    # The person opens it in Telegram and shares the number it was made for.
    answer = _accept(payload, SARA_TG)
    assert answer["text"] == _replies()["accepted"]
    account = _user(db, phone=E164)
    assert account is not None
    assert (str(account.id), account.telegram_id, account.bound_telegram_id) == (
        member["user_id"],
        SARA_TG,
        SARA_TG,
    )
    assert [(r["status"], r["telegram_id"]) for r in _invitation_rows(db)] == [("used", SARA_TG)]
    methods = [entry.after["method"] for entry in _audit(db, "telegram.linked") if entry.after]
    assert methods == ["invitation"]
    assert len(_audit(db, "account.invitation_used")) == 1

    # Telegram now signs in to that account, with no question, and the
    # person is the shop's manager.
    browser = ApiClient(ip="192.0.2.70")
    signed_in = tg.sign_in(browser, SARA_TG, PHONE)
    assert (signed_in["me"]["id"], signed_in["is_new_account"]) == (member["user_id"], False)
    assert [s["seller_id"] for s in signed_in["me"]["sellers"]] == [seller_id]
    assert browser.get(f"/seller/{seller_id}").status_code == 200
    # No link is needed any more.
    listed = {m["id"]: m for m in owner.get(f"/seller/{seller_id}/members").json()}
    assert listed[member["id"]]["can_invite"] is False
    again = owner.post(f"/seller/{seller_id}/members/{member['id']}/invitation")
    assert (again.status_code, error_code(again)) == (409, "invitation_not_available")


def test_an_invitation_link_works_once(db: DbSession) -> None:
    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    payload = _member_invitation(owner, seller_id, member["id"])
    assert _accept(payload, SARA_TG)["text"] == _replies()["accepted"]
    # Opened again, by the same person or by anyone else: not valid.
    for telegram_id in (SARA_TG, STRANGER_TG):
        assert tg.open_link(payload, telegram_id)["text"] == _replies()["invalid"]
    assert _user(db, bound_telegram_id=STRANGER_TG) is None
    assert [r["status"] for r in _invitation_rows(db)] == ["used"]


def test_an_invitation_link_needs_the_number_it_was_made_for(db: DbSession) -> None:
    """Someone who got hold of the link, but whose Telegram account has
    another number, connects nothing; and the link is spent."""
    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    payload = _member_invitation(owner, seller_id, member["id"])
    answer = _accept(payload, STRANGER_TG, OTHER_PHONE)
    assert answer["text"] == _replies()["refused"]
    account = _user(db, phone=E164)
    assert account is not None
    assert (account.telegram_id, account.bound_telegram_id) == (None, None)
    assert _user(db, bound_telegram_id=STRANGER_TG) is None
    assert [(r["status"], r["failure_reason"]) for r in _invitation_rows(db)] == [
        ("refused", "phone_mismatch")
    ]
    assert _audit(db, "telegram.linked") == []
    # Spent: even the right person needs a new link now.
    assert tg.open_link(payload, SARA_TG)["text"] == _replies()["invalid"]
    fresh = _member_invitation(owner, seller_id, member["id"])
    assert _accept(fresh, SARA_TG)["text"] == _replies()["accepted"]


def test_only_the_persons_own_shared_number_is_accepted(db: DbSession) -> None:
    """As for signing in (D-101): a contact that is someone else's, or was
    forwarded, proves nothing; the bot asks again."""
    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    payload = _member_invitation(owner, seller_id, member["id"])
    assert tg.open_link(payload, STRANGER_TG)["text"] == _replies()["share_phone"]
    someone_elses = tg.share_phone(STRANGER_TG, PHONE, owner=SARA_TG)
    assert someone_elses["text"] == telegram_sign_in.REPLIES["own_number_only"]
    forwarded = tg.share_phone(STRANGER_TG, PHONE, forward_date=1_790_000_000)
    assert forwarded["text"] == telegram_sign_in.REPLIES["own_number_only"]
    account = _user(db, phone=E164)
    assert account is not None
    assert account.bound_telegram_id is None


def test_an_invitation_link_expires(db: DbSession) -> None:
    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    payload = _member_invitation(owner, seller_id, member["id"])
    db.execute(
        text(
            "update account_invitations set created_at = :made, expires_at = :ended "
            "where status = 'pending'"
        ),
        {
            "made": datetime.now(UTC) - timedelta(days=30),
            "ended": datetime.now(UTC) - timedelta(seconds=1),
        },
    )
    db.commit()
    assert tg.open_link(payload, SARA_TG)["text"] == _replies()["invalid"]
    account = _user(db, phone=E164)
    assert account is not None
    assert account.bound_telegram_id is None
    # The lifetime is a setting, PROVISIONAL, described in both languages.
    hours = settings_store.get_int(db, "auth.invitation_link_hours")
    assert hours == 72
    assert "auth.invitation_link_hours" in DESCRIPTIONS_AM
    fresh = owner.post(f"/seller/{seller_id}/members/{member['id']}/invitation").json()
    lives = datetime.fromisoformat(fresh["expires_at"]) - datetime.now(UTC)
    assert timedelta(hours=71, minutes=59) < lives <= timedelta(hours=72)


def test_a_newer_invitation_link_replaces_the_older_one(db: DbSession) -> None:
    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    first = _member_invitation(owner, seller_id, member["id"])
    second = _member_invitation(owner, seller_id, member["id"])
    assert first != second
    assert tg.open_link(first, SARA_TG)["text"] == _replies()["invalid"]
    assert _accept(second, SARA_TG)["text"] == _replies()["accepted"]
    assert [r["status"] for r in _invitation_rows(db)] == ["revoked", "used"]


def test_another_shops_newer_link_never_ends_this_shops_link(db: DbSession) -> None:
    """Two shops added the same number, and each may make a link. A newer
    link ends only the older one of the same shop: otherwise a stranger's
    shop could keep the person out by making links again and again. Once one
    is accepted, the account has its person and every other link is over."""
    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    staff = staff_client(db, "0911000301")
    other_owner, other_id = make_seller(staff, OTHER_OWNER, tin="0099999999", trade_name="Beta")
    also = other_owner.post(f"/seller/{other_id}/members", json={"phone": LOCAL})
    assert also.status_code == 201, also.text
    first = _member_invitation(owner, seller_id, member["id"])
    assert tg.open_link(first, SARA_TG)["text"] == _replies()["share_phone"]
    others = [_member_invitation(other_owner, other_id, also.json()["id"]) for _ in range(2)]
    assert [r["status"] for r in _invitation_rows(db)] == ["opened", "revoked", "pending"]
    assert tg.share_phone(SARA_TG, PHONE)["text"] == _replies()["accepted"]
    assert _seats(db, member["user_id"]) == {seller_id: True, other_id: False}
    assert [r["status"] for r in _invitation_rows(db)] == ["used", "revoked", "revoked"]
    for telegram_id in (SARA_TG, STRANGER_TG):
        assert tg.open_link(others[1], telegram_id)["text"] == _replies()["invalid"]


def test_the_database_keeps_one_open_link_for_each_maker(db: DbSession) -> None:
    """Whatever the code does: one open link per account and shop, and one
    per account from staff, whose links have no shop."""
    from markx.accounts import invitations
    from markx.accounts.models import AccountInvitationKind

    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    _member_invitation(owner, seller_id, member["id"])
    make_staff(db, "0911000312", StaffRole.SUPPORT)
    helper = _user(db, phone=normalize_phone("0911000312"))
    assert helper is not None
    invitations.create(db, Actor.system(), user_id=helper.id, kind=AccountInvitationKind.STAFF)
    db.commit()
    assert [(r["kind"], r["status"]) for r in _invitation_rows(db)] == [
        ("seller_member", "pending"),
        ("staff", "pending"),
    ]
    for kind in ("seller_member", "staff"):
        with pytest.raises(IntegrityError, match="uq_account_invitations_one_open_per_maker"):
            db.execute(
                text(
                    "insert into account_invitations "
                    "(id, user_id, kind, seller_id, token_hash, expires_at) "
                    "select gen_random_uuid(), user_id, kind, seller_id, "
                    "sha256('another'::bytea), expires_at "
                    "from account_invitations where kind = :kind"
                ),
                {"kind": kind},
            )
        db.rollback()


def test_no_invitation_link_for_an_account_that_already_signs_in(db: DbSession) -> None:
    """A link is only for an account nobody has ever signed in to. An account
    with a history is never handed over by a link: its owner signs in."""
    staff = staff_client(db, ADMIN)
    owner, seller_id = make_seller(staff, OWNER)
    # This person made their own account (an SMS code) before being added.
    person = ApiClient(ip="203.0.113.80")
    person.sign_in(LOCAL)
    added = owner.post(f"/seller/{seller_id}/members", json={"phone": LOCAL})
    assert added.status_code == 201, added.text
    assert added.json()["can_invite"] is False
    refused = owner.post(f"/seller/{seller_id}/members/{added.json()['id']}/invitation")
    assert (refused.status_code, error_code(refused)) == (409, "invitation_not_available")
    # Nor for the owner's own membership.
    mine = next(m for m in owner.get(f"/seller/{seller_id}/members").json() if m["role"] == "owner")
    refused = owner.post(f"/seller/{seller_id}/members/{mine['id']}/invitation")
    assert (refused.status_code, error_code(refused)) == (409, "invitation_not_available")
    assert _invitation_rows(db) == []


def test_a_link_stops_working_once_the_account_was_signed_in_to(db: DbSession) -> None:
    """Made while nobody had signed in; then the account's holder signed in
    another way (an SMS code, where SMS is on). The link hands nothing over."""
    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    payload = _member_invitation(owner, seller_id, member["id"])
    ApiClient(ip="203.0.113.81").sign_in(LOCAL)
    assert _accept(payload, STRANGER_TG)["text"] == _replies()["refused"]
    account = _user(db, phone=E164)
    assert account is not None
    assert account.bound_telegram_id is None
    assert [(r["status"], r["failure_reason"]) for r in _invitation_rows(db)] == [
        ("refused", "account_in_use")
    ]


def test_a_telegram_account_that_has_a_markx_account_cannot_use_an_invitation(
    db: DbSession,
) -> None:
    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    # The stranger already has their own MarkX account, with another number.
    browser = ApiClient(ip="192.0.2.80")
    _to_the_question(browser, STRANGER_TG, OTHER_PHONE)
    assert browser.post("/auth/telegram/sign-in/create").json()["state"] == "signed_in"
    payload = _member_invitation(owner, seller_id, member["id"])
    # Their Telegram account now shows the invited number (they changed SIM).
    assert _accept(payload, STRANGER_TG)["text"] == _replies()["refused"]
    account = _user(db, phone=E164)
    assert account is not None
    assert account.bound_telegram_id is None
    assert [(r["status"], r["failure_reason"]) for r in _invitation_rows(db)] == [
        ("refused", "telegram_in_use")
    ]


def _seats(db: DbSession, user_id: str) -> dict[str, bool]:
    """The account's team seats: shop id to "switched on"."""
    db.rollback()
    rows = db.execute(
        text("select seller_id, is_active from seller_members where user_id = :user"),
        {"user": user_id},
    )
    return {str(row.seller_id): row.is_active for row in rows}


def test_an_invitation_link_conveys_only_what_its_maker_gave(db: DbSession) -> None:
    """A second shop added the same number. It cannot stop the first shop's
    link (a stranger's shop could otherwise keep the person out), and the
    link hands over the first shop's seat only: the second shop's is switched
    off, and that shop can add the person again."""
    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    payload = _member_invitation(owner, seller_id, member["id"])
    staff = staff_client(db, "0911000301")
    other_owner, other_id = make_seller(staff, OTHER_OWNER, tin="0099999999", trade_name="Beta")
    also = other_owner.post(f"/seller/{other_id}/members", json={"phone": LOCAL})
    assert also.status_code == 201, also.text
    assert also.json()["user_id"] == member["user_id"]
    # Both shops still see that a link can be made.
    for who, shop in ((owner, seller_id), (other_owner, other_id)):
        listed = {m["user_id"]: m for m in who.get(f"/seller/{shop}/members").json()}
        assert listed[member["user_id"]]["can_invite"] is True
    assert _seats(db, member["user_id"]) == {seller_id: True, other_id: True}
    # The first shop's link, made before the second shop added the number.
    assert _accept(payload, SARA_TG)["text"] == _replies()["accepted"]
    assert _seats(db, member["user_id"]) == {seller_id: True, other_id: False}
    browser = ApiClient(ip="192.0.2.98")
    me = tg.sign_in(browser, SARA_TG, PHONE)["me"]
    assert [s["seller_id"] for s in me["sellers"]] == [seller_id]
    assert browser.get(f"/seller/{other_id}/orders").status_code == 404
    assert also.json()["id"] not in {
        m["id"] for m in other_owner.get(f"/seller/{other_id}/members").json()
    }
    switched_off = [
        entry
        for entry in _audit(db, "seller_member.remove")
        if (entry.after or {}).get("reason") == "another_invitation_accepted"
    ]
    assert [(e.actor_type, e.actor_user_id, e.target_id) for e in switched_off] == [
        ("system", None, also.json()["id"])
    ]
    # The second shop adds the person again: they have their own account now.
    again = other_owner.post(f"/seller/{other_id}/members", json={"phone": LOCAL})
    assert again.status_code == 201, again.text
    assert again.json()["can_invite"] is False
    assert _seats(db, member["user_id"]) == {seller_id: True, other_id: True}


def test_a_seat_in_a_closed_shop_never_blocks_a_link(db: DbSession) -> None:
    """Closing a shop leaves its team seats behind, and nobody can remove
    them. They convey nothing, so they stop no other shop's link."""
    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    closed = owner.post(f"/seller/{seller_id}/close")
    assert closed.status_code == 200, closed.text
    assert _seats(db, member["user_id"]) == {seller_id: True}
    staff = staff_client(db, "0911000301")
    other_owner, other_id = make_seller(staff, OTHER_OWNER, tin="0099999999", trade_name="Beta")
    also = other_owner.post(f"/seller/{other_id}/members", json={"phone": LOCAL})
    assert also.status_code == 201, also.text
    assert also.json()["can_invite"] is True
    payload = _member_invitation(other_owner, other_id, also.json()["id"])
    assert _accept(payload, SARA_TG)["text"] == _replies()["accepted"]
    assert _seats(db, member["user_id"]) == {seller_id: False, other_id: True}


def test_no_link_reaches_an_account_that_owns_a_shop(db: DbSession) -> None:
    """An application is sent by someone signed in, so an owner's account
    has a history. One made by hand on the server would not: a shop always
    keeps its owner, and nobody else's link gives that account away."""
    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    staff = staff_client(db, "0911000301")
    _, other_id = make_seller(staff, OTHER_OWNER, tin="0099999999", trade_name="Beta")
    # As if made by hand: nobody has ever signed in to the other owner's account.
    other = _user(db, phone=normalize_phone(OTHER_OWNER))
    assert other is not None
    db.execute(delete(Session).where(Session.user_id == other.id))
    db.execute(update(User).where(User.id == other.id).values(last_seen_at=None))
    db.commit()
    freed = owner.delete(f"/seller/{seller_id}/members/{member['id']}")
    assert freed.status_code == 200, freed.text
    added = owner.post(f"/seller/{seller_id}/members", json={"phone": OTHER_OWNER})
    assert added.status_code == 201, added.text
    assert added.json()["can_invite"] is False
    refused = owner.post(f"/seller/{seller_id}/members/{added.json()['id']}/invitation")
    assert (refused.status_code, error_code(refused)) == (409, "invitation_not_available")
    assert _seats(db, added.json()["user_id"]) == {seller_id: True, other_id: True}


def test_a_shop_not_yet_approved_adds_nobody(db: DbSession) -> None:
    """Anyone signed in may apply to sell (D-118). A number typed for
    someone new is put on an account made for them, and its real holder then
    cannot make their own with Telegram. So a shop MarkX has not approved
    adds nobody, and its answer is the same for every number: an applicant
    cannot use it to learn who uses MarkX."""
    staff = staff_client(db, ADMIN)
    owner, seller_id = make_seller(staff, OWNER)
    made_by_a_shop = owner.post(f"/seller/{seller_id}/members", json={"phone": "0911778899"})
    assert made_by_a_shop.status_code == 201, made_by_a_shop.text
    uses_markx = ApiClient(ip="203.0.113.82")
    uses_markx.sign_in("0911334455")
    applicant, draft_id = start_application(staff, OTHER_OWNER, tin="0099999999")
    people = _users(db)
    path = f"/seller/{draft_id}/members"

    def refused_alike() -> None:
        told = []
        # On no account; on one a shop made, never used; of someone who signs in.
        for number in (LOCAL, "0911778899", "0911334455"):
            answer = applicant.post(path, json={"phone": number})
            assert (answer.status_code, error_code(answer)) == (409, "member_needs_approved_shop")
            told.append({k: v for k, v in answer.json()["error"].items() if k != "request_id"})
        assert told[0] == told[1] == told[2], "the answer says whether a number uses MarkX"

    refused_alike()  # still a draft
    submit_application(applicant, draft_id)
    refused_alike()  # waiting for MarkX
    assert _users(db) == people, "an account was made"
    assert uses_markx.get("/me").json()["unread_notifications"] == 0
    assert len(_audit(db, "seller_member.add")) == 1  # the approved shop's
    # So the number's holder is asked, and makes their own account.
    browser = ApiClient(ip="192.0.2.99")
    assert _to_the_question(browser, SARA_TG)["text"] == telegram_sign_in.REPLIES["choose"]
    created = browser.post("/auth/telegram/sign-in/create")
    assert created.status_code == 200, created.text
    assert created.json()["state"] == "signed_in", created.text
    assert created.json()["me"]["phone"] == E164
    # Once MarkX approves the shop, it adds people as every shop does.
    approve_seller(staff, draft_id)
    joined = applicant.post(path, json={"phone": LOCAL})
    assert joined.status_code == 201, joined.text
    assert joined.json()["can_invite"] is False
    assert joined.json()["user_id"] == created.json()["me"]["id"]


@pytest.mark.parametrize("approved", [False, True])
def test_a_shop_closed_while_an_addition_waits_adds_nobody(db: DbSession, approved: bool) -> None:
    """An addition sent at the same moment as the shop's closing saw a shop
    that was open, then waited for its row. It is refused as for any closed
    shop: closing an application does not get around the rule above, and no
    account is left in a shop where nobody could free the number again."""
    staff = staff_client(db, ADMIN)
    if approved:
        owner, seller_id = make_seller(staff, OWNER)
    else:
        owner, seller_id = start_application(staff, OWNER)
    people = _users(db)

    def add() -> Any:
        return owner.post(f"/seller/{seller_id}/members", json={"phone": LOCAL})

    with ThreadPoolExecutor(max_workers=1) as pool, get_session_factory()() as closing:
        shop = closing.get(Seller, uuid.UUID(seller_id))
        assert shop is not None
        sellers.close_seller(closing, Actor.system(), shop)
        adding = pool.submit(add)  # finds the shop still open, then waits
        _wait_until_someone_waits_for_a_lock(db)
        closing.commit()
        answer = adding.result(timeout=30)
    assert (answer.status_code, error_code(answer)) == (403, "seller_closed")
    assert _users(db) == people, "an account was made"
    assert _user(db, phone=E164) is None


def test_someone_with_an_email_account_keeps_one_account(db: DbSession) -> None:
    """What the Team page advises before a number is typed: the person first
    connects Telegram on their account page and signs in with Telegram once.
    Their account then has their number, and the shop adds that account."""
    person = _registered(EMAIL, ip="203.0.113.84")
    mine = person.get("/me").json()
    assert mine["phone"] is None
    link = person.post("/me/telegram/link")
    assert link.status_code == 201, link.text
    connected = tg.open_link(link.json()["link"].rsplit("start=", 1)[1], SARA_TG)
    assert connected["text"].startswith("✅")
    again = tg.sign_in(ApiClient(ip="192.0.2.100"), SARA_TG, PHONE)
    assert (again["me"]["id"], again["me"]["phone"]) == (mine["id"], E164)
    people = _users(db)
    owner, seller_id = make_seller(staff_client(db, ADMIN), OWNER)
    added = owner.post(f"/seller/{seller_id}/members", json={"phone": LOCAL})
    assert added.status_code == 201, added.text
    # At once, with no link: it is the account they already had.
    assert (added.json()["user_id"], added.json()["can_invite"]) == (mine["id"], False)
    assert [s["seller_id"] for s in person.get("/me").json()["sellers"]] == [seller_id]
    assert _users(db) == people + 2, "only the owner and the administrator are new"


def test_a_shops_link_never_reaches_a_staff_account(db: DbSession) -> None:
    """The number is a staff account's (made by a super administrator). A
    shop that adds the same number cannot make a link for it."""
    make_staff(db, LOCAL, StaffRole.SUPPORT)
    staff = staff_client(db, ADMIN)
    owner, seller_id = make_seller(staff, OWNER)
    added = owner.post(f"/seller/{seller_id}/members", json={"phone": LOCAL})
    assert added.status_code == 201, added.text
    assert added.json()["can_invite"] is False
    refused = owner.post(f"/seller/{seller_id}/members/{added.json()['id']}/invitation")
    assert (refused.status_code, error_code(refused)) == (409, "invitation_not_available")
    assert _invitation_rows(db) == []


def test_removing_the_member_ends_their_invitation(db: DbSession) -> None:
    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    payload = _member_invitation(owner, seller_id, member["id"])
    assert owner.delete(f"/seller/{seller_id}/members/{member['id']}").status_code == 200
    assert _accept(payload, SARA_TG)["text"] == _replies()["refused"]
    account = _user(db, phone=E164)
    assert account is not None
    assert account.bound_telegram_id is None
    assert [(r["status"], r["failure_reason"]) for r in _invitation_rows(db)] == [
        ("refused", "access_removed")
    ]
    gone = owner.post(f"/seller/{seller_id}/members/{member['id']}/invitation")
    assert (gone.status_code, error_code(gone)) == (404, "member_not_found")


def test_only_this_shops_team_manager_makes_its_invitation_links(db: DbSession) -> None:
    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    staff = staff_client(db, "0911000301")
    other_owner, other_id = make_seller(staff, OTHER_OWNER, tin="0099999999", trade_name="Beta")
    path = f"/members/{member['id']}/invitation"
    # Another shop's owner: this shop does not exist for them, and a member's
    # id under their own shop's id is not found.
    outside = other_owner.post(f"/seller/{seller_id}{path}")
    assert (outside.status_code, error_code(outside)) == (404, "seller_not_found")
    crossed = other_owner.post(f"/seller/{other_id}{path}")
    assert (crossed.status_code, error_code(crossed)) == (404, "member_not_found")
    # A visitor, and staff with a staff session, make none either.
    assert ApiClient().post(f"/seller/{seller_id}{path}").status_code == 401
    assert staff.post(f"/seller/{seller_id}{path}").status_code in (403, 404)
    assert _invitation_rows(db) == []
    assert owner.post(f"/seller/{seller_id}{path}").status_code == 201


def test_a_super_administrator_makes_a_staff_members_invitation_link(db: DbSession) -> None:
    admin = staff_client(db, ADMIN)
    created = admin.post(
        "/admin/staff",
        json={
            "phone": LOCAL,
            "name": "Sara Support",
            "role": "support",
            "password": STAFF_PASSWORD,
        },
    )
    assert created.status_code == 201, created.text
    staff_id = created.json()["staff"]["id"]
    secret = created.json()["totp_secret"]
    listed = {row["id"]: row for row in admin.get("/admin/staff").json()}
    assert listed[staff_id]["can_invite"] is True
    # The administrator's own account signs in already: no link for it.
    assert [row["can_invite"] for row in listed.values() if row["id"] != staff_id] == [False]

    # Only a super administrator may make one.
    operations = staff_client(db, "0911000302", StaffRole.OPERATIONS)
    assert operations.post(f"/admin/staff/{staff_id}/invitation").status_code == 403
    assert ApiClient().post(f"/admin/staff/{staff_id}/invitation").status_code == 401

    payload = _make_invitation(admin, f"/admin/staff/{staff_id}/invitation")
    assert [(r["status"], r["kind"]) for r in _invitation_rows(db)] == [("pending", "staff")]
    assert _accept(payload, SARA_TG)["text"] == _replies()["accepted"]
    # Telegram signs in to the staff member's account; the staff step is
    # still their password and authenticator code, exactly as before.
    browser = ApiClient(ip="192.0.2.90")
    signed_in = tg.sign_in(browser, SARA_TG, PHONE)
    assert signed_in["me"]["id"] == created.json()["staff"]["user_id"]
    assert browser.get("/me").json()["staff"] is None, "Telegram alone carries no staff powers"
    step = browser.post(
        "/auth/staff/step-up",
        json={"password": STAFF_PASSWORD, "totp_code": pyotp.TOTP(secret).now()},
    )
    assert step.status_code == 200, step.text
    assert step.json()["me"]["staff"]["role"] == "support"
    listed = {row["id"]: row for row in admin.get("/admin/staff").json()}
    assert listed[staff_id]["can_invite"] is False


def test_a_staff_link_stops_with_the_staff_account(db: DbSession) -> None:
    admin = staff_client(db, ADMIN)
    created = admin.post(
        "/admin/staff",
        json={
            "phone": LOCAL,
            "name": "Sara Support",
            "role": "support",
            "password": STAFF_PASSWORD,
        },
    )
    staff_id = created.json()["staff"]["id"]
    payload = _make_invitation(admin, f"/admin/staff/{staff_id}/invitation")
    off = admin.post(
        f"/admin/staff/{staff_id}/active", json={"active": False, "reason": "left MarkX"}
    )
    assert off.status_code == 200, off.text
    assert _accept(payload, SARA_TG)["text"] == _replies()["refused"]
    account = _user(db, phone=E164)
    assert account is not None
    assert account.bound_telegram_id is None
    again = admin.post(f"/admin/staff/{staff_id}/invitation")
    assert (again.status_code, error_code(again)) == (409, "invitation_not_available")
    missing = admin.post("/admin/staff/00000000-0000-7000-8000-000000000000/invitation")
    assert (missing.status_code, error_code(missing)) == (404, "staff_not_found")


def test_a_shop_cannot_keep_a_new_member_of_staff_out(db: DbSession) -> None:
    """A shop added the number of a new member of staff. The super
    administrator's link still works, and hands over the staff account
    only: the shop's seat is switched off."""
    admin = staff_client(db, ADMIN)
    created = admin.post(
        "/admin/staff",
        json={
            "phone": LOCAL,
            "name": "Sara Support",
            "role": "support",
            "password": STAFF_PASSWORD,
        },
    )
    assert created.status_code == 201, created.text
    staff_id = created.json()["staff"]["id"]
    owner, seller_id = make_seller(admin, OWNER)
    added = owner.post(f"/seller/{seller_id}/members", json={"phone": LOCAL})
    assert added.status_code == 201, added.text
    listed = {row["id"]: row for row in admin.get("/admin/staff").json()}
    assert listed[staff_id]["can_invite"] is True
    payload = _make_invitation(admin, f"/admin/staff/{staff_id}/invitation")
    assert _accept(payload, SARA_TG)["text"] == _replies()["accepted"]
    assert _seats(db, added.json()["user_id"]) == {seller_id: False}
    browser = ApiClient(ip="192.0.2.94")
    me = tg.sign_in(browser, SARA_TG, PHONE)["me"]
    assert me["sellers"] == []
    step = browser.post(
        "/auth/staff/step-up",
        json={
            "password": STAFF_PASSWORD,
            "totp_code": pyotp.TOTP(created.json()["totp_secret"]).now(),
        },
    )
    assert step.status_code == 200, step.text
    assert step.json()["me"]["staff"]["role"] == "support"


def test_the_bot_warns_that_an_invitation_opens_a_second_account(db: DbSession) -> None:
    """Someone who has a MarkX account with an email address is told, in both
    languages and before they share their number, that the link opens another
    account, and that their Telegram cannot go to their first one afterwards.
    The second half of the test is that this is so."""
    asked = _replies()["share_phone"]
    assert "It opens a new MarkX account made for that number." in asked
    assert (
        "If you already have a MarkX account with an email address, this will be a second, "
        "separate one, and this Telegram account cannot be connected to your first account "
        "afterwards."
    ) in asked
    assert "በኢሜይል አድራሻ የተከፈተ የማርክኤክስ መለያ ካለዎት ይህ ሁለተኛ፣ የተለየ መለያ ይሆናል" in asked
    assert "ከመጀመሪያው መለያዎ ጋር ሊገናኝ አይችልም" in asked

    person = _registered(EMAIL, ip="203.0.113.83")
    first_account = person.get("/me").json()["id"]
    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    payload = _member_invitation(owner, seller_id, member["id"])
    assert _accept(payload, SARA_TG)["text"] == _replies()["accepted"]
    assert member["user_id"] != first_account
    link = person.post("/me/telegram/link")
    assert link.status_code == 201, link.text
    tg.open_link(link.json()["link"].rsplit("start=", 1)[1], SARA_TG)
    assert person.get("/me/telegram").json()["state"] != "connected"
    own = _user(db, email=EMAIL)
    assert own is not None
    assert (str(own.id), own.bound_telegram_id) == (first_account, None)


def test_the_bots_answers_to_an_invitation_are_in_both_languages() -> None:
    replies = _replies()
    assert set(replies) == {"share_phone", "accepted", "invalid", "refused"}
    for key, words in replies.items():
        amharic, _, english = words.partition("\n")
        assert re.search(r"[\u1200-\u137F]", amharic), key
        assert not re.search(r"[A-Za-z]{2,}", amharic), key
        assert re.search(r"[A-Za-z]{4,}", english), key
        assert not re.search(r"[\u1200-\u137F]", english), key
    # Someone who accepted the link and opens it again is told how to sign in.
    assert (
        "If you have already accepted it, open MarkX and press “Continue with Telegram”."
        in (replies["invalid"])
    )
    assert "ግብዣውን አስቀድመው ከተቀበሉ ማርክኤክስን ይክፈቱና «በቴሌግራም ቀጥል»ን ይጫኑ።" in replies["invalid"]


def test_the_audit_log_says_who_tried_a_link_and_never_shows_it(db: DbSession) -> None:
    """Until a link is accepted nobody has proved to be the person it was
    made for. So opening and refusing it are recorded as MarkX's own doing,
    with a keyed reference to the Telegram account that tried, and not as
    something the invited account did. The link itself is recorded nowhere."""
    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    payload = _member_invitation(owner, seller_id, member["id"])
    assert _accept(payload, STRANGER_TG, OTHER_PHONE)["text"] == _replies()["refused"]
    opened, refused = (
        _audit(db, "account.invitation_opened"), _audit(db, "account.invitation_refused"),
    )  # fmt: skip
    assert [(e.actor_type, e.actor_user_id) for e in opened + refused] == [("system", None)] * 2
    assert {e.target_id for e in opened + refused} == {member["user_id"]}
    assert refused[0].after["reason"] == "phone_mismatch"
    strangers = {e.after["telegram_ref"] for e in opened + refused}
    assert len(strangers) == 1
    assert re.fullmatch(r"[0-9a-f]{32}", next(iter(strangers)))
    # The right person's link: opened twice, recorded once, then used by them.
    fresh = _member_invitation(owner, seller_id, member["id"])
    assert tg.open_link(fresh, SARA_TG)["text"] == _replies()["share_phone"]
    assert _accept(fresh, SARA_TG)["text"] == _replies()["accepted"]
    assert len(_audit(db, "account.invitation_opened")) == 2
    (used,) = _audit(db, "account.invitation_used")
    assert (used.actor_type, str(used.actor_user_id)) == ("user", member["user_id"])
    assert used.after["telegram_ref"] not in strangers
    db.rollback()
    everything = " ".join(
        str(row) for row in db.execute(text("select before, after from audit_log")).all()
    )
    for secret in (payload, fresh):
        assert secret.removeprefix("iv-") not in everything
    for telegram_id in (STRANGER_TG, SARA_TG):
        assert str(telegram_id) not in everything


# MarkX's first staff account is made by hand, from a Python prompt on the
# server (docs/DEPLOYMENT.md, "After the launch"), when nobody can sign in to
# the staff desk yet. On a server staff sign in with Telegram first (D-101).


@pytest.mark.usefixtures("sms_off")
def test_the_first_member_of_staff_signs_in_with_telegram_before_the_role_is_added(
    db: DbSession,
) -> None:
    """The way the documents now give: the founder signs in with Telegram,
    which makes their own account; the staff role is then added by hand to
    that account, found by its number. Nobody else's account is involved."""
    from markx.accounts import service

    founder = ApiClient(ip="192.0.2.92")
    assert _to_the_question(founder, SARA_TG)["text"] == telegram_sign_in.REPLIES["choose"]
    made = founder.post("/auth/telegram/sign-in/create").json()
    assert (made["state"], made["is_new_account"]) == ("signed_in", True)
    people = _users(db)
    created = service.create_staff(
        db,
        raw_phone=LOCAL,
        name="Founder",
        role=StaffRole.SUPER_ADMIN,
        password=STAFF_PASSWORD,
        actor_user_id=None,
    )
    db.commit()
    assert str(created.staff.user_id) == made["me"]["id"]
    assert _users(db) == people, "the role went to the founder's own account"
    # Signed in with Telegram, the founder takes the staff step.
    browser = ApiClient(ip="192.0.2.93")
    assert tg.sign_in(browser, SARA_TG, PHONE)["me"]["id"] == made["me"]["id"]
    step = browser.post(
        "/auth/staff/step-up",
        json={"password": STAFF_PASSWORD, "totp_code": pyotp.TOTP(created.totp_secret).now()},
    )
    assert step.status_code == 200, step.text
    assert step.json()["me"]["staff"]["role"] == "super_admin"
    # An account its owner signs in to is never offered a link.
    listed = browser.get("/admin/staff").json()
    assert [row["can_invite"] for row in listed] == [False]
    refused = browser.post(f"/admin/staff/{listed[0]['id']}/invitation")
    assert (refused.status_code, error_code(refused)) == (409, "invitation_not_available")


@pytest.mark.usefixtures("sms_off")
def test_a_first_staff_account_made_by_number_gets_its_link_by_hand(db: DbSession) -> None:
    """The way the documents gave before D-121: the staff account was made
    by hand from the founder's number, before the founder ever signed in.
    The number alone no longer reaches it, and no member of staff can sign
    in to make its link, so the link is made the way the account was: by
    hand, on the server. Every rule of an invitation link still holds."""
    from markx.accounts import invitations
    from markx.accounts.models import AccountInvitationKind
    from markx.audit.service import Actor
    from markx.core.errors import Conflict

    secret = make_staff(db, LOCAL, StaffRole.SUPER_ADMIN)
    _asked_then_refused(db, ApiClient(ip="192.0.2.94"), SARA_TG)
    account = _user(db, phone=E164)
    assert account is not None
    made = invitations.create(
        db, Actor.system(), user_id=account.id, kind=AccountInvitationKind.STAFF
    )
    db.commit()
    match = INVITATION_LINK.fullmatch(made.link)
    assert match, made.link
    created = _audit(db, "account.invitation_created")
    assert [(entry.actor_type, entry.actor_user_id) for entry in created] == [("system", None)]
    # The founder opens it in Telegram and shares the number the account has.
    assert _accept(match.group(1), SARA_TG)["text"] == _replies()["accepted"]
    browser = ApiClient(ip="192.0.2.95")
    assert tg.sign_in(browser, SARA_TG, PHONE)["me"]["id"] == str(account.id)
    step = browser.post(
        "/auth/staff/step-up",
        json={"password": STAFF_PASSWORD, "totp_code": pyotp.TOTP(secret).now()},
    )
    assert step.status_code == 200, step.text
    assert step.json()["me"]["staff"]["role"] == "super_admin"
    # Once someone has signed in to the account, no more links, by hand or not.
    with pytest.raises(Conflict) as refused:
        invitations.create(db, Actor.system(), user_id=account.id, kind=AccountInvitationKind.STAFF)
    assert refused.value.code == "invitation_not_available"
    db.rollback()


def test_invitation_links_are_limited_and_need_the_bot(
    db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from markx.accounts import invitations, telegram_link
    from markx.core.config import get_config

    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    path = f"/seller/{seller_id}/members/{member['id']}/invitation"
    for _ in range(invitations.LINKS_PER_INVITER_PER_HOUR):
        assert owner.post(path).status_code == 201
    limited = owner.post(path)
    assert (limited.status_code, error_code(limited)) == (429, "rate_limited")
    # Without the bot (as on a server where Telegram is not set up) there is
    # no link to make, and the list says so.
    off = get_config().model_copy(update={"telegram_linking_enabled": False})
    monkeypatch.setattr(telegram_link, "get_config", lambda: off)
    listed = {m["id"]: m for m in owner.get(f"/seller/{seller_id}/members").json()}
    assert listed[member["id"]]["can_invite"] is False


def test_old_invitation_links_are_deleted_and_the_audit_log_keeps_the_record(
    db: DbSession,
) -> None:
    """Nothing is kept longer than needed: a link lives 14 days at most, and
    its row goes after 30 (like a Telegram sign-in's). Who invited whom stays
    in the audit log, which nothing rewrites."""
    from markx.ops import retention

    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    used = _member_invitation(owner, seller_id, member["id"])
    assert _accept(used, SARA_TG)["text"] == _replies()["accepted"]
    assert settings_store.SETTINGS["auth.invitation_link_hours"].maximum == 14 * 24
    assert timedelta(hours=14 * 24) < retention.ACCOUNT_INVITATIONS_KEPT
    now = datetime.now(UTC)
    retention.prune(db, now + timedelta(days=29))
    db.commit()
    assert [row["status"] for row in _invitation_rows(db)] == ["used"]
    retention.prune(db, now + timedelta(days=31))
    db.commit()
    assert _invitation_rows(db) == []
    pruned = _audit(db, "retention.prune")
    assert sum(entry.after["account_invitations"] for entry in pruned if entry.after) == 1
    assert len(_audit(db, "account.invitation_created")) == 1
    assert len(_audit(db, "account.invitation_used")) == 1
    # The account keeps its Telegram account: the link's row was only the way in.
    account = _user(db, phone=E164)
    assert account is not None
    assert account.bound_telegram_id == SARA_TG


def test_an_invitation_and_a_sign_in_do_not_get_in_each_others_way(db: DbSession) -> None:
    """One Telegram account, an invitation opened and a website sign-in
    opened after it: the shared number answers the one opened last."""
    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    payload = _member_invitation(owner, seller_id, member["id"])
    assert tg.open_link(payload, SARA_TG)["text"] == _replies()["share_phone"]
    browser = ApiClient(ip="192.0.2.95")
    tg.open_link(tg.start(browser), SARA_TG)
    # The sign-in was opened last: the number goes to it, and it asks first.
    assert tg.share_phone(SARA_TG, PHONE)["text"] == telegram_sign_in.REPLIES["choose"]
    account = _user(db, phone=E164)
    assert account is not None
    assert account.bound_telegram_id is None
    # The invitation is still waiting: opened first, it takes the next one.
    assert tg.share_phone(SARA_TG, PHONE)["text"] == _replies()["accepted"]
    account = _user(db, phone=E164)
    assert account is not None
    assert account.bound_telegram_id == SARA_TG


def test_the_telegram_account_that_opened_a_link_may_open_it_again(db: DbSession) -> None:
    """The bot's answer with the button can be lost on the way, and another
    keyboard can take its place. The person cannot start again alone (the
    link came from someone else), so the Telegram account that opened a link
    may open it again while it waits; nobody else can, and a link that was
    used stays used."""
    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    payload = _member_invitation(owner, seller_id, member["id"])
    for _ in range(2):
        opened = tg.open_link(payload, SARA_TG)
        assert opened["text"] == _replies()["share_phone"], opened
        assert opened["reply_markup"]["keyboard"][0][0]["request_contact"] is True
    assert tg.open_link(payload, STRANGER_TG)["text"] == _replies()["invalid"]
    assert [(r["status"], r["telegram_id"]) for r in _invitation_rows(db)] == [("opened", SARA_TG)]
    # A website sign-in opened after it takes the number first, and its
    # question takes the place of the button.
    browser = ApiClient(ip="192.0.2.97")
    tg.open_link(tg.start(browser), SARA_TG)
    assert tg.share_phone(SARA_TG, PHONE)["text"] == telegram_sign_in.REPLIES["choose"]
    # The link opened again: the button is back, and the number is for it.
    assert tg.open_link(payload, SARA_TG)["text"] == _replies()["share_phone"]
    assert tg.share_phone(SARA_TG, PHONE)["text"] == _replies()["accepted"]
    account = _user(db, phone=E164)
    assert account is not None
    assert account.bound_telegram_id == SARA_TG
    assert tg.open_link(payload, SARA_TG)["text"] == _replies()["invalid"]
    assert [r["status"] for r in _invitation_rows(db)] == ["used"]


@pytest.mark.parametrize("ended", ["replaced", "expired"])
def test_a_number_shared_after_its_link_ended_is_told_so(db: DbSession, ended: str) -> None:
    """The person opened the link, and it was replaced or ran out before they
    shared their number. They are told to ask for a new link, not that no
    sign-in is waiting: they asked for none."""
    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    payload = _member_invitation(owner, seller_id, member["id"])
    assert tg.open_link(payload, SARA_TG)["text"] == _replies()["share_phone"]
    if ended == "replaced":
        _member_invitation(owner, seller_id, member["id"])
    else:
        db.execute(
            text(
                "update account_invitations set created_at = :made, expires_at = :ended "
                "where status = 'opened'"
            ),
            {
                "made": datetime.now(UTC) - timedelta(days=30),
                "ended": datetime.now(UTC) - timedelta(seconds=1),
            },
        )
        db.commit()
    for _ in range(2):
        answer = tg.share_phone(SARA_TG, PHONE)
        assert answer["text"] == _replies()["invalid"]
        assert answer["reply_markup"] == {"remove_keyboard": True}
    account = _user(db, phone=E164)
    assert account is not None
    assert account.bound_telegram_id is None
    # A website sign-in opened after it takes the number, as always.
    browser = ApiClient(ip="192.0.2.94")
    assert _to_the_question(browser, SARA_TG)["text"] == telegram_sign_in.REPLIES["choose"]
    # And a new link works.
    fresh = _member_invitation(owner, seller_id, member["id"])
    assert _accept(fresh, SARA_TG)["text"] == _replies()["accepted"]


def test_a_number_nobody_asked_for_is_still_told_that_nothing_waits(db: DbSession) -> None:
    """Pressing the button once more after accepting, or without having
    opened anything, is no business of an invitation (D-101's answer)."""
    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    payload = _member_invitation(owner, seller_id, member["id"])
    assert _accept(payload, SARA_TG)["text"] == _replies()["accepted"]
    nothing = telegram_sign_in.REPLIES["nothing_waiting"]
    assert tg.share_phone(SARA_TG, PHONE)["text"] == nothing
    assert tg.share_phone(STRANGER_TG, OTHER_PHONE)["text"] == nothing


# -- at the same moment ------------------------------------------------------------------------
#
# AGENTS.md, section 3: a contention test for any operation that takes two
# locks. Making a link takes the account's row, then its open links; using
# one takes the account's row, the link's row, then the Telegram account's
# lock. Each test below has several requests open at once.


def _race(workers: int, task: Callable[[int], Any]) -> list[Any]:
    barrier = threading.Barrier(workers)

    def run(index: int) -> Any:
        barrier.wait(timeout=60)
        return task(index)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(run, range(workers)))


def _wait_until_someone_waits_for_a_lock(db: DbSession) -> None:
    """Until another connection to this database is stopped by a lock."""
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        db.rollback()
        waiting = db.scalar(
            text(
                "select count(*) from pg_stat_activity "
                "where datname = current_database() and wait_event_type = 'Lock'"
            )
        )
        if waiting:
            return
        time.sleep(0.02)
    raise AssertionError("nobody waited for the lock")


def _late() -> set[str]:
    """What the bot says to a number that came too late for a link: the link
    is no longer valid, or nothing is waiting for this Telegram account."""
    return {_replies()["invalid"], telegram_sign_in.REPLIES["nothing_waiting"]}


def test_links_asked_for_at_once_leave_exactly_one_that_works(db: DbSession) -> None:
    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    path = f"/seller/{seller_id}/members/{member['id']}/invitation"
    browsers = []
    for _ in range(4):
        copy = ApiClient()
        copy.http.cookies = owner.http.cookies
        browsers.append(copy)
    made = _race(4, lambda i: browsers[i].post(path))
    assert [r.status_code for r in made] == [201] * 4, [r.text for r in made]
    assert sorted(r["status"] for r in _invitation_rows(db)) == [
        "pending", "revoked", "revoked", "revoked",
    ]  # fmt: skip
    payloads = []
    for response in made:
        match = INVITATION_LINK.fullmatch(response.json()["link"])
        assert match, response.json()["link"]
        payloads.append(match.group(1))
    assert len(set(payloads)) == 4
    answers = [tg.open_link(payload, SARA_TG + i)["text"] for i, payload in enumerate(payloads)]
    assert answers.count(_replies()["share_phone"]) == 1
    assert answers.count(_replies()["invalid"]) == 3
    assert len(_audit(db, "account.invitation_created")) == 4


def test_one_link_opened_by_several_telegram_accounts_at_once_belongs_to_one(
    db: DbSession,
) -> None:
    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    payload = _member_invitation(owner, seller_id, member["id"])
    openers = [SARA_TG + i for i in range(4)]
    answers = _race(4, lambda i: tg.open_link(payload, openers[i])["text"])
    assert answers.count(_replies()["share_phone"]) == 1
    assert answers.count(_replies()["invalid"]) == 3
    rows = _invitation_rows(db)
    assert [r["status"] for r in rows] == ["opened"]
    winner = openers[answers.index(_replies()["share_phone"])]
    assert rows[0]["telegram_id"] == winner
    # The number from any other Telegram account goes to no invitation.
    loser = next(t for t in openers if t != winner)
    assert tg.share_phone(loser, PHONE)["text"] == telegram_sign_in.REPLIES["nothing_waiting"]
    assert tg.share_phone(winner, PHONE)["text"] == _replies()["accepted"]
    account = _user(db, phone=E164)
    assert account is not None
    assert account.bound_telegram_id == winner
    assert _user(db, bound_telegram_id=loser) is None


def test_a_number_shared_twice_at_once_connects_telegram_once(db: DbSession) -> None:
    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    payload = _member_invitation(owner, seller_id, member["id"])
    assert tg.open_link(payload, SARA_TG)["text"] == _replies()["share_phone"]
    answers = _race(2, lambda i: tg.share_phone(SARA_TG, PHONE)["text"])
    assert answers.count(_replies()["accepted"]) == 1, answers
    assert next(a for a in answers if a != _replies()["accepted"]) in _late(), answers
    assert [r["status"] for r in _invitation_rows(db)] == ["used"]
    assert len(_audit(db, "telegram.linked")) == 1
    assert len(_audit(db, "account.invitation_used")) == 1
    account = _user(db, phone=E164)
    assert account is not None
    assert account.bound_telegram_id == SARA_TG


def test_a_new_link_made_while_the_old_one_is_used_ends_one_way_or_the_other(
    db: DbSession,
) -> None:
    """Both take the account's row first, so neither waits for the other in
    a circle: either the old link was used and no new one is made, or the
    new one was made and the old one is over."""
    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    path = f"/seller/{seller_id}/members/{member['id']}/invitation"
    payload = _member_invitation(owner, seller_id, member["id"])
    assert tg.open_link(payload, SARA_TG)["text"] == _replies()["share_phone"]

    def task(index: int) -> Any:
        if index == 0:
            return owner.post(path)
        return tg.share_phone(SARA_TG, PHONE)["text"]

    made, shared = _race(2, task)
    account = _user(db, phone=E164)
    assert account is not None
    statuses = [r["status"] for r in _invitation_rows(db)]
    if shared == _replies()["accepted"]:
        assert (made.status_code, error_code(made)) == (409, "invitation_not_available")
        assert account.bound_telegram_id == SARA_TG
        assert statuses == ["used"]
    else:
        assert made.status_code == 201, made.text
        assert shared == _replies()["invalid"], shared
        assert account.bound_telegram_id is None
        assert statuses == ["revoked", "pending"]
        match = INVITATION_LINK.fullmatch(made.json()["link"])
        assert match
        assert _accept(match.group(1), SARA_TG)["text"] == _replies()["accepted"]


def test_a_link_used_while_the_same_telegram_account_chooses_leaves_one_account(
    db: DbSession,
) -> None:
    """Sara's Telegram account waits at the question of a website sign-in
    (the number it shared is on the account made for her), and her
    invitation link is used at the same moment as "Create a new account" is
    pressed. Whichever comes first, no second account is made, and her
    Telegram account is on the account made for her and on no other."""
    owner, seller_id, member = _shop_with_a_member_added_by_number(db)
    payload = _member_invitation(owner, seller_id, member["id"])
    browser = ApiClient(ip="192.0.2.96")
    assert _to_the_question(browser, SARA_TG)["text"] == telegram_sign_in.REPLIES["choose"]
    assert tg.open_link(payload, SARA_TG)["text"] == _replies()["share_phone"]
    people = _users(db)

    def task(index: int) -> Any:
        if index == 0:
            return browser.post("/auth/telegram/sign-in/create")
        return tg.share_phone(SARA_TG, PHONE)["text"]

    created, shared = _race(2, task)
    assert shared == _replies()["accepted"], shared
    if created.status_code == 409:
        # What the page is told when the accounts changed at that very
        # moment (D-101): nothing was done, and the person presses again.
        assert error_code(created) == "telegram_sign_in_busy", created.text
        created = browser.post("/auth/telegram/sign-in/create")
    assert created.status_code == 200, created.text
    account = _user(db, phone=E164)
    assert account is not None
    assert account.bound_telegram_id == SARA_TG
    assert _users(db) == people, "no second account was made"
    with_her_telegram = list(
        db.scalars(
            select(User.id).where(
                (User.telegram_id == SARA_TG) | (User.bound_telegram_id == SARA_TG)
            )
        )
    )
    assert with_her_telegram == [account.id]
    # The page's answer: refused (the number was still only a number), or
    # signed in to the account that is hers now. Never to any other.
    state = created.json()
    assert state["state"] in {"refused", "signed_in"}, state
    if state["state"] == "signed_in":
        assert state["me"]["id"] == str(account.id)
    else:
        assert state["reason"] == "phone_on_other_account"


# == 4. nothing brings the old rule back =====================================================


def test_no_setting_and_no_code_path_brings_the_old_rule_back(db: DbSession) -> None:
    """Before D-121 a Telegram sign-in was connected to the account that had
    its number. That path is kept only for the tests written before D-121
    (`tests/conftest.py`), behind one switch that is off and that nothing in
    MarkX turns on: no setting, no environment variable, no route."""
    assert telegram_sign_in._NUMBER_CONNECTS_AS_BEFORE_D121 is False
    name = "_NUMBER_CONNECTS_AS_BEFORE_D121"
    package = Path(markx.__file__).parent
    mentions: list[str] = []
    assigned: list[str] = []
    for path in sorted(package.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        if name not in source:
            continue
        mentions.append(path.relative_to(package).as_posix())
        for node in ast.walk(ast.parse(source)):
            targets: list[ast.expr] = []
            if isinstance(node, ast.Assign):
                targets = list(node.targets)
            elif isinstance(node, ast.AnnAssign | ast.AugAssign):
                targets = [node.target]
            for target in targets:
                if isinstance(target, ast.Name) and target.id == name:
                    assigned.append(ast.unparse(node))
                if isinstance(target, ast.Attribute) and target.attr == name:
                    assigned.append(ast.unparse(node))
    assert mentions == ["accounts/telegram_sign_in.py"]
    assert assigned == [f"{name} = False"]
    # No setting mentions connecting by number either.
    keys = [row["key"] for row in settings_store.list_settings(db)]
    assert not [key for key in keys if "number_connects" in key or "claim" in key]

"""F-35, decided by the founder (D-120): when someone continues with
Telegram and no MarkX account has that Telegram account, MarkX asks first,
"Create a new account" or "Sign in with email and connect Telegram", on the
website, in the bot or in the Mini App, and makes nothing until they choose.

Every test here runs as MarkX ships (the `founders_telegram_choice` marker).
Each fails on the code before D-120, where the Telegram sign-in made the new
account at once and neither the question nor its two routes existed.

Telegram is played by the tests (`tests/telegram_play.py`): nothing is sent
to or received from Telegram.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts import telegram_sign_in
from markx.accounts.models import (
    StaffRole,
    TelegramSignIn,
    TelegramSignInStatus,
    User,
)
from markx.audit.models import AuditLog
from markx.core import settings_store
from markx.core.settings_am import DESCRIPTIONS_AM
from tests import telegram_play as tg
from tests.api.test_d119_email_sign_in import (
    PASSWORD,
    _buyer_with_an_order,
    _register,
    _usable_code,
)
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import staff_client, telegram_init_data

pytestmark = [
    pytest.mark.founders_telegram_choice,
    pytest.mark.usefixtures("telegram_linking"),
]

EMAIL = "abebe@example.com"
A_TG = 730_500_100
B_TG = 730_500_200
STRANGER_TG = 730_500_999
PHONE = "251911223344"  # as Telegram shares it
PHONE_E164 = "+251911223344"
OTHER_PHONE = "251911556677"
SUPPORT = "0911000410"


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _users(db: DbSession) -> int:
    db.expire_all()
    return int(db.scalar(select(func.count()).select_from(User)) or 0)


def _user(db: DbSession, **where: Any) -> User | None:
    db.expire_all()
    query = select(User)
    for column, value in where.items():
        query = query.where(getattr(User, column) == value)
    return db.scalar(query)


def _to_the_code(browser: ApiClient, telegram_id: int, phone: str = PHONE) -> dict[str, Any]:
    """Continue with Telegram up to the moment Telegram confirmed the number.
    Returns the bot's answer to the shared number, with the code (D-130)."""
    tg.open_link(tg.start(browser), telegram_id)
    return tg.share_phone(telegram_id, phone)


def _to_the_question(browser: ApiClient, telegram_id: int, phone: str = PHONE) -> dict[str, Any]:
    """The same, and the code typed on the page: the page asks its question."""
    answer = _to_the_code(browser, telegram_id, phone)
    assert tg.type_code(browser, answer).status_code == 200
    return answer


def _press(telegram_id: int, button: str) -> dict[str, Any]:
    """The person presses one of the bot's buttons (under the code, D-130)."""
    data = {telegram_sign_in.CREATE_BUTTON: "si:create", telegram_sign_in.EMAIL_BUTTON: "si:email"}
    return tg.press(telegram_id, data[button])


def _create(browser: ApiClient) -> Any:
    return browser.post("/auth/telegram/sign-in/create")


def _connect(browser: ApiClient, email: str = EMAIL, password: str = PASSWORD) -> Any:
    return browser.post(
        "/auth/telegram/sign-in/connect-email", json={"email": email, "password": password}
    )


def _email_account(email: str = EMAIL, ip: str = "203.0.113.60") -> str:
    """An account made with an email address and a password, then signed
    out. Returns its id."""
    client = ApiClient(ip=ip)
    made = _register(client, email)
    assert made.status_code == 201, made.text
    assert client.post("/auth/sign-out").status_code == 200
    return str(made.json()["me"]["id"])


def _row(db: DbSession) -> TelegramSignIn:
    db.expire_all()
    row = db.scalar(select(TelegramSignIn).order_by(TelegramSignIn.created_at.desc()).limit(1))
    assert row is not None
    return row


# == 1. nothing is made before the choice =====================================================


def test_no_account_is_made_before_the_choice_on_the_website_or_in_the_bot(
    db: DbSession,
) -> None:
    before = _users(db)
    browser = ApiClient(ip="192.0.2.10")
    answer = _to_the_code(browser, A_TG)
    # The bot asks, in both languages, with the two choices as buttons.
    assert tg.words_of(answer) == telegram_sign_in.REPLIES["choose"]
    assert "Create a new account" in answer["text"]
    assert "አዲስ መለያ" in answer["text"]
    buttons = [row[0]["text"] for row in answer["reply_markup"]["inline_keyboard"]]
    assert buttons[1:] == [telegram_sign_in.CREATE_BUTTON, telegram_sign_in.EMAIL_BUTTON]
    # The page asks too, once the code is typed there, and nobody is signed in.
    assert tg.check(browser).json()["state"] == "waiting_for_code"
    assert _users(db) == before
    state = tg.type_code(browser, answer)
    assert state.status_code == 200, state.text
    assert state.json()["state"] == "choosing"
    assert state.json()["me"] is None
    assert browser.get("/me").status_code == 401
    # Nothing was made: no account, no Telegram account or number taken.
    assert _users(db) == before
    assert _user(db, phone=PHONE_E164) is None
    assert _user(db, bound_telegram_id=A_TG) is None
    row = _row(db)
    assert row.status == TelegramSignInStatus.CHOOSING
    assert row.user_id is None
    assert row.phone == PHONE_E164  # kept only while the person chooses
    # Asking again keeps it waiting: still nothing made.
    assert tg.check(browser).json()["state"] == "choosing"
    assert tg.share_phone(A_TG, PHONE)["text"] == telegram_sign_in.REPLIES["nothing_waiting"]
    assert _users(db) == before


def test_an_unanswered_question_expires_and_makes_nothing(db: DbSession) -> None:
    before = _users(db)
    browser = ApiClient(ip="192.0.2.11")
    _to_the_question(browser, A_TG)
    db.execute(
        update(TelegramSignIn).values(
            expires_at=datetime.now(UTC) - timedelta(seconds=1),
            created_at=datetime.now(UTC) - timedelta(minutes=20),
        )
    )
    db.commit()
    assert tg.check(browser).json()["state"] == "expired"
    late = _create(browser)
    assert (late.status_code, error_code(late)) == (409, "telegram_choice_not_waiting")
    pressed = _press(A_TG, telegram_sign_in.CREATE_BUTTON)
    assert pressed["text"] == telegram_sign_in.REPLIES["nothing_waiting"]
    assert error_code(_connect(browser)) == "telegram_choice_not_waiting"
    assert _users(db) == before


def test_starting_again_forgets_the_number_and_makes_nothing(db: DbSession) -> None:
    before = _users(db)
    browser = ApiClient(ip="192.0.2.12")
    _to_the_question(browser, A_TG)
    tg.start(browser)  # "Start again" on the page
    db.expire_all()
    rows = db.scalars(select(TelegramSignIn).order_by(TelegramSignIn.created_at)).all()
    assert [r.status for r in rows] == [TelegramSignInStatus.REVOKED, TelegramSignInStatus.PENDING]
    assert [r.phone for r in rows] == [None, None]
    assert _users(db) == before


def test_the_mini_app_asks_instead_of_making_an_account(db: DbSession) -> None:
    """The Mini App's sign-in never made an account; since D-120 its answer
    names the two choices. (The Mini App's own screen is not built yet.)"""
    before = _users(db)
    answer = ApiClient().post(
        "/auth/telegram",
        json={"init_data": telegram_init_data(A_TG)},
        headers={"X-MarkX-Client": "tma"},
    )
    assert (answer.status_code, error_code(answer)) == (409, "telegram_not_linked")
    assert answer.json()["error"]["details"] == {
        "choices": ["create_account", "sign_in_with_email"]
    }
    assert "Create a new account" in answer.json()["error"]["message"]
    assert _users(db) == before


# == 2. "Sign in with email and connect Telegram" =============================================


def test_the_email_way_connects_telegram_to_the_email_account(db: DbSession) -> None:
    account_id = _email_account()
    before = _users(db)
    browser = ApiClient(ip="192.0.2.20")
    _to_the_question(browser, A_TG)
    connected = _connect(browser)
    assert connected.status_code == 200, connected.text
    body = connected.json()
    assert body["telegram_connected"] is True
    assert body["reason"] is None
    assert body["me"]["id"] == account_id
    assert body["me"]["sign_in_method"] == "password"
    # One account: the email account, now with Telegram and the number
    # Telegram confirmed.
    assert _users(db) == before
    account = _user(db, id=uuid.UUID(account_id))
    assert account is not None
    assert (account.telegram_id, account.bound_telegram_id) == (A_TG, A_TG)
    assert account.phone == PHONE_E164
    assert browser.get("/me").json()["id"] == account_id
    linked = db.scalar(select(AuditLog).where(AuditLog.action == "telegram.linked"))
    assert linked is not None
    assert linked.after == {"method": "telegram_sign_in_email"}
    assert db.scalar(select(AuditLog).where(AuditLog.action == "account.phone_added"))
    row = _row(db)
    assert (row.status, row.user_id, row.phone) == (
        TelegramSignInStatus.CONSUMED,
        uuid.UUID(account_id),
        None,
    )
    # From now on Telegram opens that account at once, with no question.
    again = tg.sign_in(ApiClient(ip="192.0.2.21"), A_TG, PHONE)
    assert again["me"]["id"] == account_id
    assert again["is_new_account"] is False
    assert _users(db) == before


def test_a_wrong_password_connects_nothing_and_the_question_still_waits(db: DbSession) -> None:
    account_id = _email_account()
    before = _users(db)
    browser = ApiClient(ip="192.0.2.22")
    _to_the_question(browser, A_TG)
    wrong = _connect(browser, password="not the right password")
    assert (wrong.status_code, error_code(wrong)) == (401, "email_password_invalid")
    assert browser.get("/me").status_code == 401
    account = _user(db, id=uuid.UUID(account_id))
    assert account is not None
    assert (account.telegram_id, account.bound_telegram_id, account.phone) == (None, None, None)
    assert tg.check(browser).json()["state"] == "choosing"
    # The right password then connects it.
    assert _connect(browser).json()["telegram_connected"] is True
    assert _users(db) == before


def test_the_bots_email_button_sends_the_person_to_the_page(db: DbSession) -> None:
    account_id = _email_account()
    before = _users(db)
    browser = ApiClient(ip="192.0.2.23")
    _to_the_question(browser, A_TG)
    pressed = _press(A_TG, telegram_sign_in.EMAIL_BUTTON)
    assert pressed["text"] == telegram_sign_in.REPLIES["use_email"]
    assert "No new account is made" in pressed["text"]
    # Signing in with email happens only on the page; it still waits there.
    assert tg.check(browser).json()["state"] == "choosing"
    assert _users(db) == before
    connected = _connect(browser)
    assert connected.json()["telegram_connected"] is True
    assert connected.json()["me"]["id"] == account_id


def test_the_email_way_works_only_in_the_browser_that_continued_with_telegram(
    db: DbSession,
) -> None:
    _email_account()
    _to_the_question(ApiClient(ip="192.0.2.24"), A_TG)
    elsewhere = ApiClient(ip="192.0.2.25")
    refused = _connect(elsewhere)
    assert (refused.status_code, error_code(refused)) == (409, "telegram_choice_not_waiting")
    # Not even signed in: this route signs in only to connect.
    assert elsewhere.get("/me").status_code == 401
    assert _user(db, bound_telegram_id=A_TG) is None


def test_the_mini_app_connects_telegram_after_signing_in_with_email(db: DbSession) -> None:
    """The Mini App's email way: sign in with email, then connect this
    Telegram account (`POST /me/telegram`, the existing rules of D-093)."""
    account_id = _email_account()
    before = _users(db)
    client = ApiClient(ip="192.0.2.26")
    assert client.post(
        "/auth/email/sign-in", json={"email": EMAIL, "password": PASSWORD}
    ).status_code == 200  # fmt: skip
    linked = client.post("/me/telegram", json={"init_data": telegram_init_data(A_TG)})
    assert linked.status_code == 200, linked.text
    account = _user(db, id=uuid.UUID(account_id))
    assert account is not None
    assert (account.telegram_id, account.bound_telegram_id) == (A_TG, A_TG)
    mini = ApiClient().post(
        "/auth/telegram",
        json={"init_data": telegram_init_data(A_TG)},
        headers={"X-MarkX-Client": "tma"},
    )
    assert mini.status_code == 200, mini.text
    assert mini.json()["me"]["id"] == account_id
    assert _users(db) == before


# == 3. "Create a new account" still works ======================================================


def test_create_a_new_account_on_the_page(db: DbSession) -> None:
    before = _users(db)
    browser = ApiClient(ip="192.0.2.30")
    _to_the_question(browser, A_TG)
    made = _create(browser)
    assert made.status_code == 200, made.text
    assert made.json()["state"] == "signed_in"
    assert made.json()["is_new_account"] is True
    assert made.json()["me"]["sign_in_method"] == "telegram"
    assert _users(db) == before + 1
    account = _user(db, bound_telegram_id=A_TG)
    assert account is not None
    assert (account.telegram_id, account.phone) == (A_TG, PHONE_E164)
    assert browser.get("/me").json()["id"] == str(account.id)
    assert _row(db).phone is None
    # Made once: the question is answered.
    twice = _create(browser)
    assert (twice.status_code, error_code(twice)) == (409, "telegram_choice_not_waiting")
    assert _users(db) == before + 1


def test_create_a_new_account_with_the_bots_button(db: DbSession) -> None:
    before = _users(db)
    browser = ApiClient(ip="192.0.2.31")
    _to_the_question(browser, A_TG)
    pressed = _press(A_TG, telegram_sign_in.CREATE_BUTTON)
    assert pressed["text"] == telegram_sign_in.REPLIES["created"]
    assert _users(db) == before + 1
    # The page that started notices and is signed in.
    state = tg.check(browser).json()
    assert state["state"] == "signed_in"
    assert state["is_new_account"] is True
    assert _user(db, bound_telegram_id=A_TG) is not None


def test_a_known_telegram_account_is_never_asked(db: DbSession) -> None:
    browser = ApiClient(ip="192.0.2.32")
    _to_the_question(browser, A_TG)
    first = _create(browser).json()["me"]["id"]
    before = _users(db)
    other = ApiClient(ip="192.0.2.33")
    answer = _to_the_code(other, A_TG)
    assert tg.words_of(answer) == telegram_sign_in.REPLIES["code"]
    state = tg.type_code(other, answer).json()
    assert (state["state"], state["me"]["id"], state["is_new_account"]) == (
        "signed_in",
        first,
        False,
    )
    assert _users(db) == before


# == 4. one Telegram account, one account; recycled numbers ===================================


def test_a_recycled_number_never_reaches_its_old_account_through_the_question(
    db: DbSession,
) -> None:
    """Person A signs in with Telegram A and number P and keeps an email
    address. P is given to a stranger: their Telegram sign-in is refused, as
    D-101 rule 2a says; no question is asked and nothing is made."""
    a = ApiClient(ip="192.0.2.40")
    _to_the_question(a, A_TG)
    a_id = _create(a).json()["me"]["id"]
    assert a.post("/me/email", json={"email": EMAIL, "password": PASSWORD}).status_code == 200
    assert a.delete("/me/telegram").status_code == 200  # disconnected; still A's
    before = _users(db)
    stranger = ApiClient(ip="203.0.113.40")
    answer = _to_the_question(stranger, STRANGER_TG)
    # The bot says nothing of it; the page does, once the code is typed there.
    assert tg.words_of(answer) == telegram_sign_in.REPLIES["code"]
    state = tg.check(stranger).json()
    assert (state["state"], state["reason"]) == ("refused", "phone_on_other_telegram")
    assert error_code(_create(stranger)) == "telegram_choice_not_waiting"
    assert error_code(_connect(stranger)) == "telegram_choice_not_waiting"
    assert _users(db) == before
    account = _user(db, id=uuid.UUID(a_id))
    assert account is not None
    assert (account.telegram_id, account.bound_telegram_id, account.phone) == (
        None,
        A_TG,
        PHONE_E164,
    )


def test_an_email_account_that_belongs_to_another_telegram_account_is_never_connected(
    db: DbSession,
) -> None:
    """Rule 2a of D-101 holds on the email way: an account keeps the first
    Telegram account it had, even after "Disconnect Telegram"."""
    a = ApiClient(ip="192.0.2.41")
    _to_the_question(a, A_TG)
    a_id = _create(a).json()["me"]["id"]
    assert a.post("/me/email", json={"email": EMAIL, "password": PASSWORD}).status_code == 200
    assert a.delete("/me/telegram").status_code == 200
    before = _users(db)
    # Someone with another Telegram account and a number nobody has, who
    # knows the account's password, chooses the email way.
    browser = ApiClient(ip="192.0.2.42")
    _to_the_question(browser, B_TG, OTHER_PHONE)
    answer = _connect(browser)
    assert answer.status_code == 200, answer.text
    assert (answer.json()["telegram_connected"], answer.json()["reason"]) == (
        False,
        "account_has_other_telegram",
    )
    account = _user(db, id=uuid.UUID(a_id))
    assert account is not None
    assert (account.telegram_id, account.bound_telegram_id, account.phone) == (
        None,
        A_TG,
        PHONE_E164,
    )
    assert _user(db, bound_telegram_id=B_TG) is None
    assert _user(db, phone="+251911556677") is None
    assert _users(db) == before
    assert _row(db).phone is None


def test_a_number_taken_while_the_person_chooses_is_never_moved(db: DbSession) -> None:
    """The number of a waiting question becomes another account's (one tied
    to another Telegram account) before the person chooses: neither choice
    moves it or reaches that account."""
    _email_account()
    browser = ApiClient(ip="192.0.2.43")
    _to_the_question(browser, STRANGER_TG)
    # Meanwhile P becomes account B's, which belongs to Telegram account B.
    b = ApiClient(ip="192.0.2.44")
    _to_the_question(b, B_TG)
    b_id = _create(b).json()["me"]["id"]
    before = _users(db)
    connected = _connect(browser)
    assert (connected.json()["telegram_connected"], connected.json()["reason"]) == (
        False,
        "phone_in_use",
    )
    email_account = _user(db, email=EMAIL)
    assert email_account is not None
    assert (email_account.telegram_id, email_account.phone) == (None, None)
    # The "create" choice is refused in the same way, in a second browser.
    other = ApiClient(ip="192.0.2.45")
    _to_the_question(other, STRANGER_TG, OTHER_PHONE)
    db.execute(
        update(TelegramSignIn)
        .where(TelegramSignIn.status == TelegramSignInStatus.CHOOSING)
        .values(phone=PHONE_E164)
    )
    db.commit()
    refused = _create(other)
    assert (refused.json()["state"], refused.json()["reason"]) == (
        "refused",
        "phone_on_other_telegram",
    )
    b_account = _user(db, id=uuid.UUID(b_id))
    assert b_account is not None
    assert (b_account.telegram_id, b_account.phone) == (B_TG, PHONE_E164)
    assert _user(db, bound_telegram_id=STRANGER_TG) is None
    assert _users(db) == before


def test_a_telegram_account_taken_while_the_person_chooses_is_refused(db: DbSession) -> None:
    """While the person chose, the same Telegram account became another
    account's: the email way refuses it, and nothing moves."""
    _email_account()
    other_id = _email_account("other@example.com", ip="203.0.113.61")
    browser = ApiClient(ip="192.0.2.46")
    _to_the_question(browser, A_TG)
    db.execute(
        update(User)
        .where(User.id == uuid.UUID(other_id))
        .values(telegram_id=A_TG, bound_telegram_id=A_TG, telegram_linked_at=datetime.now(UTC))
    )
    db.commit()
    before = _users(db)
    answer = _connect(browser)
    assert answer.status_code == 200, answer.text
    assert (answer.json()["telegram_connected"], answer.json()["reason"]) == (
        False,
        "telegram_in_use",
    )
    email_account = _user(db, email=EMAIL)
    assert email_account is not None
    assert (email_account.telegram_id, email_account.bound_telegram_id) == (None, None)
    owner = _user(db, bound_telegram_id=A_TG)
    assert owner is not None
    assert str(owner.id) == other_id
    assert _users(db) == before


def test_after_a_staff_recovery_code_the_email_way_connects_no_telegram_for_7_days(
    bazaar: Bazaar, db: DbSession
) -> None:
    """D-119's protection (P-119-20) holds on the email way: whoever got in
    with a staff code cannot bind their own Telegram account to the account."""
    _, order = _buyer_with_an_order(bazaar, ip="192.0.2.52")
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    code = _usable_code(db, support, bazaar.staff, order)
    taker = ApiClient(ip="203.0.113.52")
    recovered = taker.post(
        "/auth/email/recover",
        json={"email": EMAIL, "code": code, "new_password": "the takers new secret"},
    )
    assert recovered.status_code == 200, recovered.text
    before = _users(db)
    browser = ApiClient(ip="203.0.113.53")
    _to_the_question(browser, STRANGER_TG, OTHER_PHONE)
    answer = _connect(browser, password="the takers new secret")
    assert answer.status_code == 200, answer.text
    assert (answer.json()["telegram_connected"], answer.json()["reason"]) == (
        False,
        "recently_recovered",
    )
    account = _user(db, email=EMAIL)
    assert account is not None
    assert (account.telegram_id, account.bound_telegram_id) == (None, None)
    assert _user(db, bound_telegram_id=STRANGER_TG) is None
    assert _users(db) == before


# == 5. the switch ==============================================================================


def test_the_question_is_on_as_markx_ships_and_described_in_both_languages(
    db: DbSession,
) -> None:
    assert settings_store.get_bool(db, "auth.telegram_ask_before_new_account") is True
    spec = settings_store.SETTINGS["auth.telegram_ask_before_new_account"]
    assert "F-35" in spec.description
    assert "F-35" in DESCRIPTIONS_AM["auth.telegram_ask_before_new_account"]


def test_with_the_question_switched_off_the_account_is_made_at_once(db: DbSession) -> None:
    settings_store.set_setting(db, "auth.telegram_ask_before_new_account", False)
    db.commit()
    before = _users(db)
    signed = tg.sign_in(ApiClient(ip="192.0.2.60"), A_TG, PHONE)
    assert signed["is_new_account"] is True
    assert _users(db) == before + 1

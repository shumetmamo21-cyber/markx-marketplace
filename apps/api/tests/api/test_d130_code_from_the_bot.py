"""F-25, decided by the founder (D-130): a link to MarkX's bot opens nothing by
itself. The bot shows a code of six digits, and only the page on which the
step began can use it: to sign in, for both choices of F-35, for staff, and to
connect Telegram on the account page.

Telegram is played by the tests (`tests/telegram_play.py`): nothing is sent to
or received from Telegram. Every test here fails on the code before D-130,
where the shared number, a button of the bot or Start alone was enough.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from markx.accounts import telegram_codes, telegram_link, telegram_sign_in
from markx.accounts.models import Session, TelegramLinkToken, TelegramSignIn, User
from markx.audit.models import AuditLog
from markx.core.brand import BRAND
from tests import telegram_play as tg
from tests.api.test_d119_email_sign_in import PASSWORD, _register
from tests.conftest import ApiClient, error_code
from tests.factories import telegram_init_data

pytestmark = [
    pytest.mark.founders_telegram_choice,
    pytest.mark.usefixtures("telegram_linking"),
]

SENDER_TG = 741_000_100
PERSON_TG = 741_000_200
PHONE = "251911223344"
E164 = "+251911223344"
EMAIL = "abebe@example.com"
ETHIOPIC = re.compile(r"[\u1200-\u137f]")


def _race(workers: int, task: Callable[[int], Any]) -> list[Any]:
    barrier = threading.Barrier(workers)

    def run(index: int) -> Any:
        barrier.wait(timeout=60)
        return task(index)

    with ThreadPoolExecutor(workers) as pool:
        return list(pool.map(run, range(workers)))


def _count(db: DbSession, what: Any) -> int:
    db.rollback()
    return int(db.scalar(select(func.count()).select_from(what)) or 0)


def _wrong(code: str) -> str:
    return f"{(int(code) + 1) % 1_000_000:06d}"


def _shared(browser: ApiClient, telegram_id: int = PERSON_TG, phone: str = PHONE) -> dict[str, Any]:
    """The sign-in begins in `browser`; the link is opened, and the number
    shared, by the holder of `telegram_id`. Returns the bot's answer."""
    tg.open_link(tg.start(browser), telegram_id)
    return tg.share_phone(telegram_id, phone)


def _account_with_telegram(telegram_id: int = PERSON_TG, phone: str = PHONE) -> str:
    browser = ApiClient(ip="192.0.2.200")
    assert tg.type_code(browser, _shared(browser, telegram_id, phone)).status_code == 200
    made = browser.post("/auth/telegram/sign-in/create").json()
    assert made["state"] == "signed_in", made
    return str(made["me"]["id"])


def _link_token(client: ApiClient) -> str:
    asked = client.post("/me/telegram/link")
    assert asked.status_code == 201, asked.text
    return str(asked.json()["link"].rsplit("start=", 1)[1])


def _email_account(email: str = EMAIL, ip: str = "203.0.113.90") -> ApiClient:
    client = ApiClient(ip=ip)
    made = _register(client, email)
    assert made.status_code == 201, made.text
    return client


# == 1. signing in ================================================================================


def test_a_link_passed_on_gives_the_sender_nothing_without_the_code(db: DbSession) -> None:
    """Somebody begins a sign-in and passes the link on; the other person has an
    account, opens the link and shares their number. The sender's page is told
    only that a code is waited for."""
    _account_with_telegram()
    sender = ApiClient(ip="203.0.113.10")
    sessions = _count(db, Session)
    answer = _shared(sender)
    for _ in range(3):
        state = tg.check(sender).json()
        assert (state["state"], state["me"], state["reason"]) == ("waiting_for_code", None, None)
    assert sender.get("/me").status_code == 401
    assert _count(db, Session) == sessions
    # Nor does anything the person presses in the bot help the sender.
    for data in ("si:create", "si:email"):
        tg.press(PERSON_TG, data)
        assert tg.check(sender).json()["state"] == "waiting_for_code"
    assert sender.post("/auth/telegram/sign-in/create").status_code == 409
    assert (
        sender.post(
            "/auth/telegram/sign-in/connect-email", json={"email": EMAIL, "password": PASSWORD}
        ).status_code
        == 409
    )
    assert sender.get("/me").status_code == 401
    # The person's own browser cannot use it either: it began nothing.
    assert tg.type_code(ApiClient(ip="203.0.113.11"), answer).json()["state"] == "none"


def test_a_new_persons_press_in_the_bot_makes_nothing_before_the_code(db: DbSession) -> None:
    browser = ApiClient(ip="203.0.113.12")
    answer = _shared(browser)
    assert tg.words_of(answer) == telegram_sign_in.REPLIES["choose"]
    pressed = tg.press(PERSON_TG, "si:create")
    assert tg.words_of(pressed) == telegram_sign_in.REPLIES["create_after_code"]
    assert tg.code_of(pressed) == tg.code_of(answer)
    assert _count(db, User) == 0
    assert tg.check(browser).json()["state"] == "waiting_for_code"
    # What they pressed happens once the code is typed where they began.
    done = tg.type_code(browser, answer).json()
    assert (done["state"], done["is_new_account"]) == ("signed_in", True)
    assert done["me"]["phone"] == E164
    assert _count(db, User) == 1


def test_the_email_way_chosen_in_the_bot_waits_for_the_code_too(db: DbSession) -> None:
    owner = _email_account()
    account_id = owner.get("/me").json()["id"]
    browser = ApiClient(ip="203.0.113.13")
    answer = _shared(browser)
    pressed = tg.press(PERSON_TG, "si:email")
    assert tg.words_of(pressed) == telegram_sign_in.REPLIES["email_after_code"]
    body = {"email": EMAIL, "password": PASSWORD}
    early = browser.post("/auth/telegram/sign-in/connect-email", json=body)
    assert (early.status_code, error_code(early)) == (409, "telegram_choice_not_waiting")
    assert browser.get("/me").status_code == 401
    db.rollback()
    assert db.scalar(select(User.id).where(User.telegram_id == PERSON_TG)) is None
    asked = tg.type_code(browser, answer).json()
    # The page opens on what was chosen.
    assert (asked["state"], asked["choice"]) == ("choosing", "email")
    done = browser.post("/auth/telegram/sign-in/connect-email", json=body).json()
    assert (done["telegram_connected"], done["me"]["id"]) == (True, account_id)


def test_the_choice_may_still_be_changed_and_made_on_the_page(db: DbSession) -> None:
    browser = ApiClient(ip="203.0.113.14")
    answer = _shared(browser)
    tg.press(PERSON_TG, "si:create")
    tg.press(PERSON_TG, "si:email")
    asked = tg.type_code(browser, answer).json()
    assert asked["state"] == "choosing"
    assert _count(db, User) == 0
    assert browser.post("/auth/telegram/sign-in/create").json()["state"] == "signed_in"


def test_a_button_pressed_after_the_code_does_what_it_says(db: DbSession) -> None:
    browser = ApiClient(ip="203.0.113.15")
    answer = _shared(browser)
    assert tg.type_code(browser, answer).json()["state"] == "choosing"
    pressed = tg.press(PERSON_TG, "si:create")
    assert pressed["text"] == telegram_sign_in.REPLIES["created"]
    assert _count(db, User) == 1
    assert tg.check(browser).json()["state"] == "signed_in"


def test_five_wrong_codes_end_the_sign_in(db: DbSession) -> None:
    _account_with_telegram()
    browser = ApiClient(ip="203.0.113.16")
    code = tg.code_of(_shared(browser))
    for left in (4, 3, 2, 1):
        wrong = tg.type_code(browser, _wrong(code))
        assert wrong.status_code == 200, wrong.text
        body = wrong.json()
        assert (body["state"], body["wrong_code"], body["tries_left"]) == (
            "waiting_for_code",
            True,
            left,
        )
        assert tg.check(browser).json()["wrong_code"] is False
    last = tg.type_code(browser, _wrong(code)).json()
    assert (last["state"], last["reason"], last["me"]) == ("refused", "wrong_codes", None)
    # The right one comes too late; the person starts again.
    late = tg.type_code(browser, code).json()
    assert (late["state"], late["me"]) == ("refused", None)
    assert browser.get("/me").status_code == 401
    assert tg.type_code(browser, _shared(browser)).json()["state"] == "signed_in"


def test_the_right_code_on_the_fifth_try_still_works() -> None:
    _account_with_telegram()
    browser = ApiClient(ip="203.0.113.17")
    code = tg.code_of(_shared(browser))
    for _ in range(4):
        tg.type_code(browser, _wrong(code))
    assert tg.type_code(browser, code).json()["state"] == "signed_in"


def test_wrong_codes_sent_all_at_once_are_all_counted(db: DbSession) -> None:
    _account_with_telegram()
    browser = ApiClient(ip="203.0.113.18")
    code = tg.code_of(_shared(browser))
    secret = browser.http.cookies.get("markx_tg_sign_in")

    def guess(index: int) -> Any:
        twin = ApiClient(ip="203.0.113.18")
        twin.http.cookies.set("markx_tg_sign_in", secret, path="/api/v1/auth/telegram/sign-in")
        return tg.type_code(twin, f"{(int(code) + 1 + index) % 1_000_000:06d}").json()["state"]

    states = _race(12, guess)
    assert set(states) == {"waiting_for_code", "refused"}
    assert states.count("waiting_for_code") == 4
    assert tg.type_code(browser, code).json()["state"] == "refused"


def test_a_code_works_once_and_ends_with_its_link(db: DbSession) -> None:
    _account_with_telegram()
    browser = ApiClient(ip="203.0.113.19")
    code = tg.code_of(_shared(browser))
    db.execute(
        update(TelegramSignIn)
        .where(TelegramSignIn.status == "code_shown")
        .values(
            created_at=func.now() - timedelta(minutes=20),
            expires_at=func.now() - timedelta(seconds=1),
        )
    )
    db.commit()
    assert tg.type_code(browser, code).json()["state"] == "expired"
    assert browser.get("/me").status_code == 401
    fresh = tg.code_of(_shared(browser))
    secret = browser.http.cookies.get("markx_tg_sign_in")
    assert tg.type_code(browser, fresh).json()["state"] == "signed_in"
    twin = ApiClient(ip="203.0.113.19")
    twin.http.cookies.set("markx_tg_sign_in", secret, path="/api/v1/auth/telegram/sign-in")
    assert tg.type_code(twin, fresh).json()["state"] == "none"


def test_a_code_of_an_earlier_start_is_of_no_use() -> None:
    _account_with_telegram()
    browser = ApiClient(ip="203.0.113.20")
    first = tg.code_of(_shared(browser))
    second = tg.code_of(_shared(browser))
    if first != second:  # one in a million
        assert tg.type_code(browser, first).json()["wrong_code"] is True
    assert tg.type_code(browser, second).json()["state"] == "signed_in"


@pytest.mark.parametrize("typed", ["{0}  ", "{1} {2}", "{1}-{2}", "arabic"])
def test_a_code_is_read_as_people_type_and_paste_it(typed: str) -> None:
    _account_with_telegram()
    browser = ApiClient(ip="203.0.113.21")
    code = tg.code_of(_shared(browser))
    if typed == "arabic":
        sent = code.translate({ord("0") + i: 0x660 + i for i in range(10)})
    else:
        sent = typed.format(code, code[:3], code[3:])
    assert tg.type_code(browser, sent).json()["state"] == "signed_in"


@pytest.mark.parametrize("typed", ["12345", "1234567", "abcdef", "፩፪፫፬፭፮", "12 34"])
def test_what_is_no_code_is_not_counted_as_a_try(typed: str) -> None:
    _account_with_telegram()
    browser = ApiClient(ip="203.0.113.22")
    code = tg.code_of(_shared(browser))
    for _ in range(6):
        refused = tg.type_code(browser, typed)
        assert (refused.status_code, error_code(refused)) == (422, "telegram_code_six_digits")
    assert tg.type_code(browser, code).json()["state"] == "signed_in"


def test_the_bot_shows_the_same_code_again_only_to_the_same_telegram_account() -> None:
    """Its answer can be lost on the way: the link opened again, or the number
    shared again, shows the code once more."""
    browser = ApiClient(ip="203.0.113.23")
    payload = tg.start(browser)
    tg.open_link(payload, PERSON_TG)
    again = tg.open_link(payload, PERSON_TG)
    assert again["text"] == telegram_sign_in.REPLIES["share_phone"]
    code = tg.code_of(tg.share_phone(PERSON_TG, PHONE))
    assert tg.code_of(tg.open_link(payload, PERSON_TG)) == code
    assert tg.code_of(tg.share_phone(PERSON_TG, PHONE)) == code
    other = tg.open_link(payload, SENDER_TG)
    assert other["text"] == telegram_sign_in.REPLIES["invalid"]


def test_the_bot_says_what_the_code_is_for_and_makes_copying_easy() -> None:
    _account_with_telegram()
    known = _shared(ApiClient(ip="203.0.113.24"))
    new = _shared(ApiClient(ip="203.0.113.25"), SENDER_TG, "251911000777")
    connecting = tg.open_link(_link_token(_email_account()), 741_000_300)
    pressed = [tg.press(SENDER_TG, data) for data in ("si:create", "si:email")]
    for answer in (known, new, connecting, *pressed):
        words = tg.words_of(answer)
        assert f"Type it only on the {BRAND} page where you started yourself" in words
        assert "Never give it to anyone" in words
        assert f"{BRAND} never asks you for it" in words
        assert telegram_codes.NEVER_GIVE["am"] in words
        assert len(ETHIOPIC.findall(words)) > 40
        # One tap copies it: a button for that, and the digits marked as code.
        code = tg.code_of(answer)
        assert answer["reply_markup"]["inline_keyboard"][0] == [
            {"text": telegram_codes.COPY_BUTTON, "copy_text": {"text": code}}
        ]
        assert answer["entities"] == [{"type": "code", "offset": 0, "length": 6}]
        assert answer["text"][:6] == code
    # The two choices stand only where they will be needed.
    assert len(known["reply_markup"]["inline_keyboard"]) == 1
    assert [row[0]["callback_data"] for row in new["reply_markup"]["inline_keyboard"][1:]] == [
        "si:create",
        "si:email",
    ]


def test_the_code_is_nowhere_in_the_database_or_the_audit_log(
    db: DbSession, migrator_engine: Any
) -> None:
    browser = ApiClient(ip="203.0.113.26")
    code = tg.code_of(_shared(browser))
    client = _email_account()
    connect = tg.code_of(tg.open_link(_link_token(client), SENDER_TG))
    with migrator_engine.connect() as connection:
        for table in ("telegram_sign_ins", "telegram_link_tokens", "audit_log", "outbox"):
            for (row,) in connection.execute(text(f"select t::text from {table} t")):
                fields = re.split(r"[^0-9a-z]+", row)
                assert code not in fields
                assert connect not in fields


def test_a_sign_in_confirmed_before_this_rule_starts_again(db: DbSession) -> None:
    """A sign-in that was under way when this was deployed: its number was
    confirmed, or its question asked, without a code. It opens nothing."""
    account_id = _account_with_telegram()
    browser = ApiClient(ip="203.0.113.27")
    _shared(browser)
    db.execute(
        text(
            "update telegram_sign_ins set status = 'confirmed', user_id = :u, phone = null, "
            "confirmed_at = now() where status = 'code_shown'"
        ),
        {"u": account_id},
    )
    db.commit()
    assert tg.check(browser).json()["state"] == "expired"
    assert browser.get("/me").status_code == 401
    asking = ApiClient(ip="203.0.113.28")
    _shared(asking, SENDER_TG, "251911000777")
    db.execute(text("update telegram_sign_ins set status = 'choosing' where status = 'code_shown'"))
    db.commit()
    assert tg.check(asking).json()["state"] == "expired"
    assert asking.post("/auth/telegram/sign-in/create").status_code == 409
    pressed = tg.press(SENDER_TG, "si:create")
    assert pressed["text"] == telegram_sign_in.REPLIES["nothing_waiting"]
    assert _count(db, User) == 1


def test_the_code_must_be_sent_by_a_markx_page() -> None:
    browser = ApiClient(ip="203.0.113.29")
    code = tg.code_of(_shared(browser))
    browser.send_client_header = False
    assert tg.type_code(browser, code).status_code == 403


# == 2. connecting Telegram on the account page ===================================================


def test_start_alone_connects_nothing_and_the_code_works_only_where_it_began(
    db: DbSession,
) -> None:
    """Somebody asks for a link on their account page and passes it on. The
    other person presses Start: their Telegram stays their own."""
    sender = _email_account()
    answer = tg.open_link(_link_token(sender), PERSON_TG)
    assert tg.words_of(answer) == telegram_link.REPLIES[telegram_link.Outcome.CODE_SHOWN]
    state = sender.get("/me/telegram").json()
    assert (state["state"], state["tries_left"], state["link"]) == ("waiting_for_code", 5, None)
    db.rollback()
    assert db.scalar(select(User.id).where(User.telegram_id == PERSON_TG)) is None
    assert db.scalar(select(User.id).where(User.bound_telegram_id == PERSON_TG)) is None
    # Another sign-in to the same account did not ask for this link.
    elsewhere = ApiClient(ip="203.0.113.91")
    assert (
        elsewhere.post(
            "/auth/email/sign-in", json={"email": EMAIL, "password": PASSWORD}
        ).status_code
        == 200
    )
    assert elsewhere.get("/me/telegram").json()["state"] == "pending"
    code = tg.code_of(answer)
    refused = elsewhere.post("/me/telegram/code", json={"code": code})
    assert (refused.status_code, error_code(refused)) == (409, "telegram_code_not_waiting")
    # Where it began, the code connects it.
    done = sender.post("/me/telegram/code", json={"code": code})
    assert (done.status_code, done.json()["state"]) == (200, "connected")
    again = sender.post("/me/telegram/code", json={"code": code})
    assert error_code(again) == "telegram_code_not_waiting"


def test_five_wrong_codes_end_the_link_and_connect_nothing(db: DbSession) -> None:
    client = _email_account()
    code = tg.code_of(tg.open_link(_link_token(client), PERSON_TG))
    for left in (4, 3, 2, 1):
        body = client.post("/me/telegram/code", json={"code": _wrong(code)}).json()
        assert (body["state"], body["wrong_code"], body["tries_left"]) == (
            "waiting_for_code",
            True,
            left,
        )
    last = client.post("/me/telegram/code", json={"code": _wrong(code)}).json()
    assert (last["state"], last["wrong_codes"]) == ("failed", True)
    assert client.get("/me/telegram").json()["wrong_codes"] is True
    late = client.post("/me/telegram/code", json={"code": code})
    assert error_code(late) == "telegram_code_not_waiting"
    db.rollback()
    assert db.scalar(select(User.id).where(User.telegram_id == PERSON_TG)) is None
    refused = db.scalars(select(AuditLog).where(AuditLog.action == "telegram.link_refused")).one()
    assert refused.after is not None
    assert refused.after["reason"] == "wrong_codes"
    # A new link works.
    code = tg.code_of(tg.open_link(_link_token(client), PERSON_TG))
    assert client.post("/me/telegram/code", json={"code": code}).json()["state"] == "connected"


def test_the_code_ends_with_its_link_a_newer_link_and_a_disconnect(db: DbSession) -> None:
    client = _email_account()
    old = tg.code_of(tg.open_link(_link_token(client), PERSON_TG))
    fresh_token = _link_token(client)
    assert client.get("/me/telegram").json()["state"] == "pending"
    assert client.post("/me/telegram/code", json={"code": old}).status_code == 409
    code = tg.code_of(tg.open_link(fresh_token, PERSON_TG))
    assert client.delete("/me/telegram").status_code == 200  # "Cancel"
    assert client.post("/me/telegram/code", json={"code": code}).status_code == 409
    code = tg.code_of(tg.open_link(_link_token(client), PERSON_TG))
    db.execute(
        update(TelegramLinkToken)
        .where(TelegramLinkToken.status == "pending")
        .values(expires_at=TelegramLinkToken.created_at + timedelta(milliseconds=1))
    )
    db.commit()
    assert client.post("/me/telegram/code", json={"code": code}).status_code == 409
    assert client.get("/me/telegram").json()["state"] == "expired"
    db.rollback()
    assert db.scalar(select(User.id).where(User.telegram_id == PERSON_TG)) is None


def test_the_rules_of_connecting_are_checked_again_when_the_code_is_typed(db: DbSession) -> None:
    """While the code is waited for, the same Telegram account becomes another
    account's: it is not connected here."""
    client = _email_account()
    code = tg.code_of(tg.open_link(_link_token(client), PERSON_TG))
    _account_with_telegram()
    refused = client.post("/me/telegram/code", json={"code": code}).json()
    assert (refused["state"], refused["wrong_code"], refused["wrong_codes"]) == (
        "failed",
        False,
        False,
    )
    db.rollback()
    owner = db.scalar(select(User.email).where(User.telegram_id == PERSON_TG))
    assert owner is None


def test_the_link_forgets_the_telegram_account_once_it_is_over(db: DbSession) -> None:
    client = _email_account()
    code = tg.code_of(tg.open_link(_link_token(client), PERSON_TG))
    db.rollback()
    assert db.scalars(select(TelegramLinkToken.telegram_id)).all() == [PERSON_TG]
    client.post("/me/telegram/code", json={"code": code})
    db.rollback()
    assert db.scalars(select(TelegramLinkToken.telegram_id)).all() == [None]
    with pytest.raises(IntegrityError, match="telegram_account_only_while_it_waits"):
        db.execute(update(TelegramLinkToken).values(telegram_id=1))
    db.rollback()


# == 7. connecting Telegram or adding an email address: is it you? ================================


def _sign_in_was(db: DbSession, client: ApiClient, minutes: float) -> None:
    """The client's session began `minutes` ago."""
    me = client.get("/me").json()["id"]
    db.execute(
        update(Session)
        .where(Session.user_id == me)
        .values(created_at=datetime.now(UTC) - timedelta(minutes=minutes))
    )
    db.commit()


def test_after_ten_minutes_connecting_telegram_needs_the_password(db: DbSession) -> None:
    client = _email_account()
    assert client.get("/me").json()["proof_needed"] == "none"
    _sign_in_was(db, client, 9.5)
    assert client.get("/me").json()["proof_needed"] == "none"
    assert client.post("/me/telegram/link").status_code == 201
    _sign_in_was(db, client, 10.5)
    assert client.get("/me").json()["proof_needed"] == "password"
    for body in (None, {}, {"password": None}):
        refused = client.post("/me/telegram/link", json=body)
        assert (refused.status_code, error_code(refused)) == (422, "account_password_required")
    wrong = client.post("/me/telegram/link", json={"password": "not the right one"})
    assert (wrong.status_code, error_code(wrong)) == (400, "current_password_wrong")
    right = client.post("/me/telegram/link", json={"password": PASSWORD})
    assert right.status_code == 201, right.text
    # The Mini App's way asks the same.
    data = telegram_init_data(PERSON_TG)
    refused = client.post("/me/telegram", json={"init_data": data})
    assert (refused.status_code, error_code(refused)) == (422, "account_password_required")
    assert (
        client.post("/me/telegram", json={"init_data": data, "password": PASSWORD}).status_code
        == 200
    )


def test_guessing_the_password_there_is_limited(db: DbSession) -> None:
    client = _email_account()
    _sign_in_was(db, client, 60)
    codes = [
        error_code(client.post("/me/telegram/link", json={"password": f"wrong {i}"}))
        for i in range(12)
    ]
    assert codes[0] == "current_password_wrong"
    assert codes[-1] in ("current_password_paused", "rate_limited")
    refused = client.post("/me/telegram/link", json={"password": PASSWORD})
    assert refused.status_code == 429


def test_adding_an_email_address_needs_a_recent_sign_in(db: DbSession) -> None:
    client = ApiClient(ip="203.0.113.95")
    client.sign_in("0911223344")
    _sign_in_was(db, client, 11)
    assert client.get("/me").json()["proof_needed"] == "sign_in"
    body = {"email": EMAIL, "password": PASSWORD}
    for path, sent in (("/me/email", body), ("/me/telegram/link", {})):
        refused = client.post(path, json=sent)
        assert (refused.status_code, error_code(refused)) == (403, "recent_sign_in_required")
    db.rollback()
    assert db.scalar(select(User.email)) is None
    client.sign_in("0911223344")
    assert client.post("/me/email", json=body).status_code == 200


def test_disconnecting_never_needs_the_password(db: DbSession) -> None:
    client = _email_account()
    code = tg.code_of(tg.open_link(_link_token(client), PERSON_TG))
    assert client.post("/me/telegram/code", json={"code": code}).json()["state"] == "connected"
    _sign_in_was(db, client, 600)
    assert client.delete("/me/telegram").status_code == 200


# == what the independent review asked for =========================================================


def _again(update_sent: dict[str, Any]) -> dict[str, Any]:
    """Telegram did not get the answer and delivers the very same update again."""
    return tg.webhook(update_sent)


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """What Telegram delivered, so that a test can deliver it once more."""
    kept: list[dict[str, Any]] = []
    real = tg.webhook

    def keep(delivered: dict[str, Any]) -> dict[str, Any]:
        kept.append(delivered)
        return real(delivered)

    monkeypatch.setattr(tg, "webhook", keep)
    return kept


def test_a_code_lost_on_its_way_comes_with_telegrams_second_delivery(
    db: DbSession, sent: list[dict[str, Any]]
) -> None:
    """The bot is the only place that shows the code, so a repeated update
    shows it again, and changes nothing."""
    browser = ApiClient(ip="203.0.113.60")
    first = _shared(browser)
    assert _again(sent[-1]) == first
    pressed = tg.press(PERSON_TG, "si:create")
    assert _again(sent[-1]) == pressed
    assert tg.code_of(pressed) == tg.code_of(first)
    assert tg.type_code(browser, first).status_code == 200
    # Typed: nothing is shown any more, also for the older deliveries.
    for delivered in sent[1:3]:
        assert _again(delivered) == {"ok": True}

    client = _email_account()
    shown = tg.open_link(_link_token(client), PERSON_TG + 7)
    delivered = sent[-1]
    assert _again(delivered) == shown
    assert client.post("/me/telegram/code", json={"code": tg.code_of(shown)}).status_code == 200
    assert _again(delivered) == {"ok": True}
    assert client.get("/me/telegram").json()["state"] == "connected"


def test_the_code_is_shown_again_to_nobody_else(db: DbSession, sent: list[dict[str, Any]]) -> None:
    _shared(ApiClient(ip="203.0.113.61"))
    delivered = sent[-1]
    message = dict(delivered["message"])
    for changed in (
        {**message, "from": {**message["from"], "id": 99}, "chat": {**message["chat"], "id": 99}},
        {**message, "chat": {"id": -5, "type": "group"}},
        {**message, "from": {**message["from"], "is_bot": True}},
    ):
        assert _again({**delivered, "message": changed}) == {"ok": True}


def test_an_expired_code_makes_and_connects_nothing(db: DbSession) -> None:
    browser = ApiClient(ip="203.0.113.62")
    answer = _shared(browser)
    db.execute(
        update(TelegramSignIn).values(
            expires_at=TelegramSignIn.created_at + timedelta(milliseconds=1)
        )
    )
    db.commit()
    accounts = _count(db, User)
    assert tg.type_code(browser, answer).json()["state"] == "expired"
    assert _count(db, User) == accounts
    db.rollback()
    row = db.scalars(select(TelegramSignIn)).one()
    assert (row.code_typed_at, row.user_id, row.status) == (None, None, "code_shown")


def test_starting_again_in_a_browser_ends_the_sign_in_that_waited_there(db: DbSession) -> None:
    browser = ApiClient(ip="203.0.113.63")
    answer = _shared(browser)
    tg.start(browser)
    db.rollback()
    old = db.scalars(select(TelegramSignIn).order_by(TelegramSignIn.created_at)).first()
    assert old is not None
    assert (old.status, old.phone) == ("revoked", None)
    assert tg.type_code(browser, answer).json()["state"] == "waiting"


def test_whoever_never_types_the_code_leaves_no_number_and_no_telegram_account(
    db: DbSession,
) -> None:
    from markx.ops import retention

    _shared(ApiClient(ip="203.0.113.64"))
    client = _email_account()
    tg.open_link(_link_token(client), PERSON_TG + 7)
    now = datetime.now(UTC)
    retention.prune(db, now)
    db.commit()
    # Still waited for: untouched.
    assert db.scalars(select(TelegramSignIn.phone)).one() == E164
    retention.prune(db, now + timedelta(hours=2))
    db.commit()
    sign_in = db.scalars(select(TelegramSignIn)).one()
    link = db.scalars(select(TelegramLinkToken)).one()
    assert (sign_in.phone, sign_in.telegram_id, sign_in.status) == (None, None, "revoked")
    assert (link.telegram_id, link.status) == (None, "revoked")
    entry = db.scalar(select(AuditLog).where(AuditLog.action == "retention.prune"))
    assert entry is not None
    assert entry.after is not None
    assert entry.after["telegram_codes_given_up"] == 2


def test_guessing_the_password_there_is_limited_for_the_account_in_every_session(
    db: DbSession,
) -> None:
    """Not only by the pause of one session."""
    from markx.accounts import passwords

    client = _email_account()
    codes = []
    for _ in range(passwords.CHANGES_PER_ACCOUNT_PER_HOUR + 1):
        db.execute(text("delete from rate_limit_counters where bucket like '%session%'"))
        db.commit()
        _sign_in_was(db, client, 60)
        codes.append(
            error_code(client.post("/me/telegram/link", json={"password": "wrong wrong 1"}))
        )
    assert codes[-1] == "rate_limited", codes


def test_the_daily_job_and_a_new_link_at_the_same_moment_do_not_block_each_other(
    db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The job takes the accounts before their links, as asking for a new link
    does; the other way round the two could wait for each other for ever."""
    from markx.core.db import session_scope
    from markx.ops import retention
    from markx.teams import service as teams

    client = _email_account()
    tg.open_link(_link_token(client), PERSON_TG)
    db.execute(
        text("update users set new_email = 'new@example.com', new_email_asked_at = now() - interval '9 days'")
    )  # fmt: skip
    db.execute(
        text("update telegram_link_tokens set created_at = now() - interval '4 hours', "
             "expires_at = now() - interval '3 hours'")
    )  # fmt: skip
    db.commit()
    held, asked = threading.Event(), threading.Event()
    real = teams.note_expired

    def in_the_middle(session: DbSession, now: datetime) -> int:
        held.set()
        asked.wait(timeout=1.5)
        return real(session, now)

    monkeypatch.setattr(teams, "note_expired", in_the_middle)

    def job() -> str:
        with session_scope() as session:
            retention.prune(session, datetime.now(UTC))
        return "done"

    def person() -> int:
        held.wait(timeout=30)
        status = client.post("/me/telegram/link").status_code
        asked.set()
        return int(status)

    with ThreadPoolExecutor(2) as pool:
        first, second = pool.submit(job), pool.submit(person)
        assert (first.result(timeout=30), second.result(timeout=30)) == ("done", 201)

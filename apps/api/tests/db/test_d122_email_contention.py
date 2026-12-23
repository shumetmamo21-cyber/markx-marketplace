"""One link, one place in the total, once, also at the same moment (D-122).

* Using a link locks the account, then the link (`email_links.confirm`,
  `email_links.reset`); making one locks the account, then takes a place in
  the total for 24 hours under an advisory lock (`email_links._prepare`,
  `notifications.email.reserve`). Always in that order, so none of them ever
  waits for another that waits for it.
* The other ways to a new password and out of every session take the
  account's row first too (`passwords.recover_with_code`,
  `passwords.sign_out_everywhere`): a code from MarkX staff and a link used
  at the same moment never wait for each other, and a link that is just
  being made is ended as well.
* So do all the requests that write one of its sessions and the account
  itself: a sign-in that ends the browser's older session, and any request
  that notes when its session was last seen. "Sign out on every device" waits
  for those sessions, with email on or off.
* The account's row is held `FOR NO KEY UPDATE` (D-027), so staff who stop a
  code, and must then tell its owner, never wait for a link that waits for
  that code.
* A link used twice at once works once. Two links of one account used at
  once: one works and ends the other. Two workers never take the last place
  twice. The old password starts no session once a new one was chosen.

Each race runs several times, or is held at the one moment that matters.
These tests fail on the code before D-122: everything they call is new.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any

import pyotp
import pytest
from sqlalchemy import event, func, select, text, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts import email_links, passwords
from markx.accounts import telegram_sign_in as telegram_web
from markx.accounts.models import (
    AccountRecoveryCode,
    EmailLink,
    EmailLinkPurpose,
    Session,
    StaffRole,
    TelegramSignIn,
    TelegramSignInStatus,
    User,
)
from markx.audit.service import Actor
from markx.core import settings_store
from markx.core.db import get_engine, session_scope
from markx.core.errors import AppError
from markx.core.ids import uuid7
from markx.core.security import verify_password
from markx.notifications import email
from markx.notifications.models import EmailPurpose, EmailRecord
from tests.api.test_d119_email_sign_in import (
    PASSWORD,
    SUPPORT,
    _buyer_with_an_order,
    _registered,
    _usable_code,
    _user,
)
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, latest_code, let_resend_cooldown_pass
from tests.db.test_d108_guest_limit_contention import _race
from tests.factories import STAFF_PASSWORD, make_staff, staff_client

EMAIL = "abebe@example.com"
BY_CODE = "chosen with the staff code"


def _account(db: DbSession, number: int = 0, *, confirmed: bool = True) -> uuid.UUID:
    address = f"person{number}@example.com" if number else EMAIL
    _registered(address, ip=f"203.0.113.{60 + number}")
    user_id = _user(db, address).id
    if confirmed:
        db.execute(update(User).where(User.id == user_id).values(email_confirmed_at=func.now()))
    db.commit()
    return user_id


def _link(db: DbSession, user_id: uuid.UUID, purpose: EmailLinkPurpose) -> str:
    user = db.get(User, user_id)
    assert user is not None
    assert user.email is not None
    token = email_links._new_token()
    now = datetime.now(UTC)
    db.add(
        EmailLink(
            id=uuid7(),
            user_id=user_id,
            purpose=purpose.value,
            email_ref=email.address_reference(user.email),
            token_hash=email_links._token_hash(purpose, token),
            created_at=now,
            expires_at=now + timedelta(minutes=30),
        )
    )
    db.commit()
    return token


def _reset(token: str, index: int) -> str:
    password = f"new password {index} here"
    with session_scope() as session:
        email_links.reset(
            session, token=token, new_password=password, ip=f"198.51.100.{index + 1}",
            user_agent=None, previous_session_token=None,
        )  # fmt: skip
    return password


def _check_one_reset(db: DbSession, results: list[Any]) -> None:
    won = [r for r in results if not isinstance(r, AppError)]
    assert len(won) == 1, results
    assert {r.code for r in results if isinstance(r, AppError)} == {"email_link_invalid"}
    user = _user(db)
    assert user.password_hash is not None
    assert verify_password(user.password_hash, won[0])
    # One browser is signed in: the one whose password it is.
    open_sessions = db.scalar(
        select(func.count()).select_from(Session).where(Session.revoked_at.is_(None))
    )
    assert open_sessions == 1


@pytest.mark.parametrize("round_", range(5))
def test_one_link_used_twice_at_once_chooses_one_password(db: DbSession, round_: int) -> None:
    token = _link(db, _account(db), EmailLinkPurpose.RESET)
    _check_one_reset(db, _race(3, lambda index: _reset(token, index)))
    db.rollback()
    assert db.scalar(select(func.count(EmailLink.used_at))) == 1


@pytest.mark.parametrize("round_", range(5))
def test_two_links_of_one_account_at_once_one_works_and_ends_the_other(
    db: DbSession, round_: int
) -> None:
    user_id = _account(db)
    tokens = [_link(db, user_id, EmailLinkPurpose.RESET) for _ in range(2)]
    _check_one_reset(db, _race(2, lambda index: _reset(tokens[index], index)))
    db.rollback()
    ends = db.execute(select(EmailLink.used_at, EmailLink.revoked_at)).all()
    assert sorted((used is None, ended is None) for used, ended in ends) == [
        (False, True), (True, False),
    ]  # fmt: skip


@pytest.mark.parametrize("round_", range(3))
def test_one_confirmation_opened_twice_at_once_says_confirmed_both_times(
    db: DbSession, round_: int
) -> None:
    """Two tabs, or an impatient second press: nobody sees an error."""
    user_id = _account(db, confirmed=False)
    tokens = [_link(db, user_id, EmailLinkPurpose.CONFIRM) for _ in range(2)]

    def task(index: int) -> bool:
        with session_scope() as session:
            user = session.get(User, user_id)
            own = session.scalar(select(Session).where(Session.user_id == user_id))
            assert user is not None
            assert own is not None
            token = tokens[0] if round_ == 0 else tokens[index]
            actor = Actor(type="user", user_id=user_id, ip=None)
            confirmed = email_links.confirm(session, user, own, token=token, actor=actor)
            return confirmed.email_confirmed_at is not None

    assert _race(2, task) == [True, True]
    db.rollback()
    assert db.scalar(select(func.count(EmailLink.used_at))) == 1


@pytest.mark.parametrize("round_", range(5))
def test_two_workers_never_take_the_last_place_twice(db: DbSession, round_: int) -> None:
    accounts = [_account(db, number) for number in range(1, 4)]
    settings_store.set_setting(db, "email.daily_total", 2)
    db.commit()
    now = datetime.now(UTC)

    def task(index: int) -> Any:
        with session_scope() as session:
            taken = email.reserve(
                session, purpose=EmailPurpose.RESET, address=EMAIL, user_id=accounts[index],
                now=now,
            )  # fmt: skip
            return "room" if isinstance(taken, EmailRecord) else taken

    assert sorted(_race(3, task)) == ["room", "room", "total"]
    db.rollback()
    assert email.counted(db, now).total == 2


@pytest.mark.parametrize("round_", range(5))
def test_a_new_link_and_a_used_link_at_once_leave_no_open_link_behind(
    db: DbSession, round_: int
) -> None:
    """The worker makes a link while the person uses an earlier one. Whichever
    comes first: after the new password no link still opens the account."""
    user_id = _account(db)
    token = _link(db, user_id, EmailLinkPurpose.RESET)
    asked_at = datetime.now(UTC)
    ask = email_links._Ask(EmailLinkPurpose.RESET, user_id, "en", asked_at)

    def task(index: int) -> Any:
        if index == 0:
            return _reset(token, index)
        return email_links._prepare(ask, datetime.now(UTC))

    results = _race(2, task)
    assert not [r for r in results if isinstance(r, AppError)], results
    db.rollback()
    still_open = db.scalar(
        select(func.count())
        .select_from(EmailLink)
        .where(EmailLink.used_at.is_(None), EmailLink.revoked_at.is_(None))
    )
    assert still_open == 0


# -- together with the other ways in and out ----------------------------------------------------


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _account_with_a_code(db: DbSession, bazaar: Bazaar) -> tuple[uuid.UUID, str]:
    """A confirmed account for which MarkX staff made a code that works now."""
    _, order = _buyer_with_an_order(bazaar)
    db.execute(update(User).where(User.email == EMAIL).values(email_confirmed_at=func.now()))
    db.commit()
    code = _usable_code(db, staff_client(db, SUPPORT, StaffRole.SUPPORT), bazaar.staff, order)
    return _user(db).id, code


def _recover(code: str, network: int = 100) -> str:
    with session_scope() as session:
        passwords.recover_with_code(
            session, raw_email=EMAIL, code=code, new_password=BY_CODE,
            ip=f"198.51.{network}.90", user_agent=None, previous_session_token=None,
        )  # fmt: skip
    return BY_CODE


def _sign_out_everywhere(user_id: uuid.UUID) -> None:
    with session_scope() as session:
        passwords.sign_out_everywhere(session, user_id)


def _open_links(db: DbSession) -> int:
    db.rollback()
    still_open = EmailLink.used_at.is_(None) & EmailLink.revoked_at.is_(None)
    return int(db.scalar(select(func.count()).select_from(EmailLink).where(still_open)) or 0)


def _open_sessions(db: DbSession, user_id: uuid.UUID) -> list[str | None]:
    db.rollback()
    return list(
        db.scalars(
            select(Session.sign_in_method).where(
                Session.user_id == user_id, Session.revoked_at.is_(None)
            )
        )
    )


def test_a_link_and_a_code_from_staff_at_once_choose_one_password(
    db: DbSession, bazaar: Bazaar
) -> None:
    """Both change the account and end the other. Neither may be cut off by the
    database because each waits for what the other holds."""
    user_id, code = _account_with_a_code(db, bazaar)
    for round_ in range(8):
        token = _link(db, user_id, EmailLinkPurpose.RESET)

        def task(index: int, token: str = token, network: int = 100 + round_) -> str:
            # Each time from another place: the one who comes second has a code
            # that no longer works, which counts as a wrong try.
            return _reset(token, 0) if index == 0 else _recover(code, network)

        results = _race(2, task)
        won = [r for r in results if not isinstance(r, AppError)]
        assert len(won) == 1, results
        lost = results[1] if won[0] == results[0] else results[0]
        assert lost.code in ("email_link_invalid", "recovery_code_invalid")
        chosen = _user(db).password_hash
        assert chosen is not None
        assert verify_password(chosen, won[0])
        assert _open_links(db) == 0
        assert len(_open_sessions(db, user_id)) == 1
        # Again from the start: the code is open once more.
        db.execute(
            text(
                "update account_recovery_codes set used_at = null, revoked_at = null,"
                " revoked_reason = null"
            )
        )
        db.commit()


def _until_someone_waits_for_a_lock() -> None:
    for _ in range(200):
        with session_scope() as session:
            waiting = session.scalar(
                text(
                    "select count(*) from pg_stat_activity"
                    " where datname = current_database() and wait_event_type = 'Lock'"
                )
            )
        if waiting:
            return
        time.sleep(0.01)


def test_a_link_and_staff_stopping_a_code_never_wait_for_each_other(
    db: DbSession, bazaar: Bazaar, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Staff hold the code and then tell its owner, which refers to the
    account's row; the link holds the account's row and then ends the code."""
    user_id, _ = _account_with_a_code(db, bazaar)
    token = _link(db, user_id, EmailLinkPurpose.RESET)
    row = db.scalar(select(AccountRecoveryCode))
    assert row is not None
    code_id, staff_id = row.id, row.issued_by_user_id
    db.rollback()
    holding = threading.Event()

    def while_the_link_waits(*_: Any) -> None:
        holding.set()
        _until_someone_waits_for_a_lock()

    monkeypatch.setattr(passwords, "_refuse_conflict_for", while_the_link_waits)

    def task(index: int) -> str:
        if index == 0:
            assert holding.wait(30)
            return _reset(token, 0)
        with session_scope() as session:
            passwords.reject_recovery_code(session, Actor(type="user", user_id=staff_id), code_id)
        return "stopped"

    assert _race(2, task) == ["new password 0 here", "stopped"]
    assert _open_sessions(db, user_id) == ["email_link"]


def test_a_code_from_staff_and_a_change_of_password_never_wait_for_each_other(
    db: DbSession, bazaar: Bazaar, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Older than the links: one held the code and wanted the account, the other
    held the account and wanted the code, and the database cut one of them off."""
    user_id, code = _account_with_a_code(db, bazaar)
    own = db.scalar(
        select(Session.id).where(Session.user_id == user_id, Session.kind == "customer")
    )
    db.rollback()
    holding = threading.Event()
    end_other_sessions = passwords._end_other_sessions

    def while_the_code_waits(*arguments: Any) -> None:
        if not holding.is_set():
            holding.set()
            _until_someone_waits_for_a_lock()
        end_other_sessions(*arguments)

    monkeypatch.setattr(passwords, "_end_other_sessions", while_the_code_waits)

    def task(index: int) -> str:
        if index == 0:
            assert holding.wait(30)
            return _recover(code)
        with session_scope() as session:
            user, mine = session.get(User, user_id), session.get(Session, own)
            assert user is not None
            assert mine is not None
            passwords.change_password(
                session, user, mine, current_password=PASSWORD, new_password="changed by hand",
                actor=Actor(type="user", user_id=user_id),
            )  # fmt: skip
        return "changed by hand"

    by_code, changed = _race(2, task)
    assert changed == "changed by hand"
    assert isinstance(by_code, AppError)  # the change came first and ended the code
    assert by_code.code == "recovery_code_invalid"
    chosen = _user(db).password_hash
    assert chosen is not None
    assert verify_password(chosen, "changed by hand")


@pytest.mark.parametrize("way", ["a code from staff", "sign out everywhere"])
def test_a_link_that_is_just_being_made_is_ended_as_well(
    db: DbSession, bazaar: Bazaar, monkeypatch: pytest.MonkeyPatch, way: str
) -> None:
    """Asked for by someone who has the mailbox open, a moment before the owner
    puts everyone out: the link in that email must open nothing."""
    user_id, code = _account_with_a_code(db, bazaar)
    ask = email_links._Ask(EmailLinkPurpose.RESET, user_id, "en", datetime.now(UTC))
    making, done = threading.Event(), threading.Event()
    write = email_links.email_texts.reset_email

    def slowly(**words: Any) -> Any:
        making.set()
        done.wait(1)  # the other one must be waiting for this link, not pass it by
        return write(**words)

    monkeypatch.setattr(email_links.email_texts, "reset_email", slowly)

    def task(index: int) -> Any:
        if index == 0:
            return email_links._prepare(ask, datetime.now(UTC))
        assert making.wait(30)
        if way == "sign out everywhere":
            _sign_out_everywhere(user_id)
        else:
            _recover(code)
        done.set()
        return None

    ready, _ = _race(2, task)
    assert isinstance(ready, email_links._Ready)
    assert _open_links(db) == 0
    token = ready.message.text.split("#", 1)[1].split()[0]
    with pytest.raises(AppError) as refused:
        _reset(token, 0)
    assert refused.value.code == "email_link_invalid"


@pytest.mark.parametrize("round_", range(4))
def test_a_link_used_while_signing_out_everywhere_leaves_nobody_from_before(
    db: DbSession, round_: int
) -> None:
    user_id = _account(db)
    token = _link(db, user_id, EmailLinkPurpose.RESET)

    def task(index: int) -> Any:
        return _reset(token, index) if index == 0 else _sign_out_everywhere(user_id)

    by_link = _race(2, task)[0]
    # Used first: the new password stays and its browser is out again. Used
    # second: the link had ended.
    if isinstance(by_link, AppError):
        assert by_link.code == "email_link_invalid"
    assert _open_links(db) == 0
    assert _open_sessions(db, user_id) == []


def _two_browsers(db: DbSession, what: str) -> tuple[Callable[[], Any], ApiClient]:
    """One account, open in two browsers for a while, with email off: what the
    first one asks for, and the second one."""
    first, second = ApiClient(ip="203.0.113.71"), ApiClient(ip="203.0.113.72")
    ask: Callable[[], Any]
    if what == "a staff sign-in":
        code = pyotp.TOTP(make_staff(db, "0911000323"))

        def staff(client: ApiClient) -> Any:
            # A code works once; the next one would come only in 30 seconds.
            with session_scope() as session:
                session.execute(text("update staff_members set totp_last_step = null"))
            return client.post(
                "/auth/staff/sign-in",
                json={"phone": "0911000323", "password": STAFF_PASSWORD, "totp_code": code.now()},
            )

        for client in (first, second):
            assert staff(client).status_code == 200
        ask = partial(staff, first)
    else:
        for client in (first, second):
            client.sign_in("0911000322")
        ask = partial(first.patch, "/me", json={"name": "Abebe Kebede"})
    if what == "a sign-in by SMS":
        let_resend_cooldown_pass("0911000322")
        body = {"phone": "0911000322", "language": "en"}
        assert first.post("/auth/otp/request", json=body).status_code == 200
        body = {"phone": "0911000322", "code": latest_code("0911000322")}
        ask = partial(first.post, "/auth/otp/verify", json=body)
    elif what == "a sign-in with Telegram":
        # The person has pressed "Yes, sign me in" in Telegram; their browser asks.
        now = datetime.now(UTC)
        db.add(
            TelegramSignIn(
                id=uuid7(), token_hash=telegram_web.token_hash("t" * 40),
                browser_hash=telegram_web.browser_hash("s" * 40),
                status=TelegramSignInStatus.CONFIRMED.value, language="en", telegram_id=4242,
                user_id=db.scalar(select(User.id).where(User.phone == "+251911000322")),
                created_at=now, expires_at=now + timedelta(minutes=10), opened_at=now,
                confirmed_at=now, code_typed_at=now,
            )
        )  # fmt: skip
        first.http.cookies.set("markx_tg_sign_in", "s" * 40)
        ask = partial(first.post, "/auth/telegram/sign-in/check", json={})
    # Last seen a while ago: the next request notes that it was seen again.
    db.execute(text("update sessions set last_seen_at = last_seen_at - interval '5 minutes'"))
    db.commit()
    return ask, second


@pytest.mark.parametrize(
    "what", ["a changed name", "a sign-in by SMS", "a sign-in with Telegram", "a staff sign-in"]
)
def test_signing_out_everywhere_never_ends_in_an_error_beside_another_request(
    db: DbSession, telegram_linking: Any, what: str
) -> None:
    """Found in the second review: "Sign out on every device" holds the account
    and waits for its sessions. A request that held one of these and only then
    asked for the account waited for it, and one of the two ended in an error."""
    ask, second = _two_browsers(db, what)
    before = set(db.scalars(select(Session.id)))
    db.rollback()
    asked, done = threading.Event(), threading.Event()
    engine = get_engine()

    @event.listens_for(engine, "before_cursor_execute")
    def _hold_the_first(
        conn: Any, cursor: Any, statement: str, parameters: Any, context: Any, many: bool
    ) -> None:
        """Just before a request asks for the account's row for the first time,
        until the other one waits for something or is done."""
        words = " ".join(statement.lower().split())
        wants = words.startswith("update users") or (
            "from users" in words and words.endswith("for no key update")
        )
        if not wants or asked.is_set():
            return
        asked.set()
        for _ in range(500):
            if done.wait(0.02):
                return
            with engine.connect() as other:
                if other.scalar(
                    text(
                        "select count(*) from pg_stat_activity"
                        " where datname = current_database() and wait_event_type = 'Lock'"
                    )
                ):
                    return

    def task(index: int) -> Any:
        if index == 0:
            return ask()
        assert asked.wait(30)
        try:
            return second.post("/auth/sign-out-everywhere", json={})
        finally:
            done.set()

    try:
        answers = _race(2, task)
    finally:
        event.remove(engine, "before_cursor_execute", _hold_the_first)
    assert [answer.status_code for answer in answers] == [200, 200], [a.text for a in answers]
    # Nobody from before is still signed in.
    still_open = set(db.scalars(select(Session.id).where(Session.revoked_at.is_(None))))
    assert not still_open & before
    assert len(still_open) == (0 if what == "a changed name" else 1)


def test_the_old_password_starts_no_session_after_a_new_one_was_chosen(
    db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Checking a password takes a moment. Whoever still types the old one in
    the moment its owner chooses a new one must not stay signed in."""
    user_id = _account(db)
    token = _link(db, user_id, EmailLinkPurpose.RESET)
    checked = passwords.verify_password

    def then_the_owner_chooses_a_new_one(password_hash: str, password: str) -> bool:
        right = checked(password_hash, password)
        assert right
        _reset(token, 0)
        return right

    monkeypatch.setattr(passwords, "verify_password", then_the_owner_chooses_a_new_one)
    with session_scope() as session, pytest.raises(AppError) as refused:
        passwords.sign_in(
            session, raw_email=EMAIL, password=PASSWORD, ip="198.51.100.91", user_agent=None,
            previous_session_token=None,
        )  # fmt: skip
    assert refused.value.code == "email_password_invalid"
    assert _open_sessions(db, user_id) == ["email_link"]


@pytest.mark.parametrize("round_", range(4))
def test_the_old_password_and_a_link_at_once_leave_only_the_links_browser(
    db: DbSession, round_: int
) -> None:
    user_id = _account(db)
    token = _link(db, user_id, EmailLinkPurpose.RESET)

    def task(index: int) -> Any:
        if index == 0:
            return _reset(token, index)
        with session_scope() as session:
            passwords.sign_in(
                session, raw_email=EMAIL, password=PASSWORD, ip="198.51.100.92",
                user_agent=None, previous_session_token=None,
            )  # fmt: skip
        return "signed in"

    results = _race(2, task)
    assert not isinstance(results[0], AppError), results
    assert _open_sessions(db, user_id) == ["email_link"]

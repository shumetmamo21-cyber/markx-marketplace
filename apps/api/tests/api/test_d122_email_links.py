"""One-time links by email (D-122): confirming an email address, and "Forgot
password?" with the same safety rules as recovery through Telegram (D-119).

Every test goes the whole way: the website's request, the worker, a mail
server on this machine (`tests/standins/smtp.py`), the link out of the email
it was given, and the page's request with that link. Nothing reaches a real
mail server or a real person.

Each test fails on the code before D-122, where MarkX could not send email
and none of the routes existed.
"""

from __future__ import annotations

import logging
import re
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import pyotp
import pytest
from sqlalchemy import Text, cast, event, func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from markx.accounts import email_links
from markx.accounts.models import (
    AccountRecoveryCode,
    EmailLink,
    Session,
    StaffMember,
    StaffRole,
    User,
)
from markx.audit.models import AuditLog
from markx.core import botcheck, ratelimit, settings_store
from markx.core.brand import BRAND
from markx.core.config import get_config
from markx.core.db import get_engine
from markx.core.errors import RateLimited
from markx.core.models import RateLimitCounter
from markx.core.security import encrypt_text, hash_password
from markx.notifications import email as sending
from markx.notifications import service as notifications
from markx.notifications.models import EmailRecord, Notification, Outbox
from markx.ops import retention
from markx.worker import outbox, runner
from markx.worker.outbox import drain
from tests import telegram_play as tg
from tests.api.test_d108_guest_checkout import _turnstile
from tests.api.test_d119_email_sign_in import (
    NEW_PASSWORD,
    PASSWORD,
    _answer,
    _buyer_with_an_order,
    _connect_telegram,
    _register,
    _registered,
    _sign_in,
    _usable_code,
    _user,
)
from tests.bazaar import Bazaar
from tests.conftest import (
    TEST_MAILBOX,
    TEST_MAILBOX_PASSWORD,
    ApiClient,
    error_code,
)
from tests.factories import STAFF_PASSWORD, make_staff, staff_client
from tests.standins import smtp
from tests.standins.smtp import SmtpStandIn

EMAIL = "abebe@example.com"
SUPPORT = "0911000320"
LINK = re.compile(r"^http://testserver/(en|am)/(confirm-email|reset-password)#([0-9a-f]{64})$")


# -- helpers ------------------------------------------------------------------------------------


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _set(db: DbSession, key: str, value: Any) -> None:
    settings_store.set_setting(db, key, value)
    db.commit()


def _worker() -> None:
    """The worker sends what is due now."""
    report = drain(limit=None)
    assert (report.retried, report.failed) == (0, 0)


def _ask(client: ApiClient, email: str = EMAIL, language: str = "en", **extra: Any) -> Any:
    return client.post("/auth/email/forgot", json={"email": email, "language": language, **extra})


def _links(taken: smtp.Taken) -> dict[str, tuple[str, str]]:
    """Each language's page and token, as they stand in the email's text."""
    found = [LINK.fullmatch(line) for line in taken.part("plain").splitlines()]
    return {m.group(1): (m.group(2), m.group(3)) for m in found if m is not None}


def _token(standin: SmtpStandIn, page: str, index: int = -1) -> str:
    links = _links(standin.taken[index])
    assert links["en"] == links["am"]  # each language's own page, one and the same link
    assert links["en"][0] == page
    return links["en"][1]


def _confirm(client: ApiClient, token: str) -> Any:
    return client.post("/me/email/confirm", json={"token": token})


def _reset(client: ApiClient, token: str, password: str = NEW_PASSWORD) -> Any:
    return client.post("/auth/email/reset", json={"token": token, "new_password": password})


def _confirmed(standin: SmtpStandIn, email: str = EMAIL, ip: str = "203.0.113.10") -> ApiClient:
    """An account whose owner opened the first link MarkX emailed."""
    client = _registered(email, ip=ip)
    _worker()
    response = _confirm(client, _token(standin, "confirm-email"))
    assert response.status_code == 200, response.text
    assert response.json()["email_confirmed"] is True
    return client


def _reset_token(standin: SmtpStandIn, email: str = EMAIL, ip: str = "198.51.100.20") -> str:
    asked = _ask(ApiClient(ip=ip), email)
    assert asked.status_code == 202, asked.text
    _worker()
    assert standin.taken[-1].recipient == email
    return _token(standin, "reset-password")


def _later(db: DbSession, by: timedelta) -> None:
    """As if the emails, their links and the waiting messages were older."""
    for table, columns in (
        ("email_messages", ("created_at", "completed_at")),
        ("email_links", ("created_at", "expires_at", "used_at", "revoked_at")),
        ("outbox", ("run_after",)),
        ("users", ("password_changed_at",)),
    ):
        changes = ", ".join(f"{column} = {column} - :by" for column in columns)
        db.execute(text(f"update {table} set {changes}"), {"by": by})
    for row in db.scalars(select(Outbox).where(Outbox.topic == email_links.TOPIC_LINK)):
        asked_at = datetime.fromisoformat(row.payload["asked_at"]) - by
        row.payload = {**row.payload, "asked_at": asked_at.isoformat()}
    db.commit()


def _make_staff_of(db: DbSession, email: str = EMAIL) -> str:
    """The account's owner becomes a member of MarkX staff; returns their
    authenticator secret."""
    secret = pyotp.random_base32()
    db.add(
        StaffMember(
            user_id=_user(db, email).id,
            role=StaffRole.SUPPORT.value,
            password_hash=hash_password(STAFF_PASSWORD),
            totp_secret_encrypted=encrypt_text(secret),
        )
    )
    db.commit()
    return secret


def _waiting(db: DbSession) -> list[dict[str, Any]]:
    db.rollback()
    return list(
        db.scalars(
            select(Outbox.payload)
            .where(Outbox.topic == email_links.TOPIC_LINK, Outbox.status == "pending")
            .order_by(Outbox.id)
        )
    )


def _told(db: DbSession, email: str = EMAIL) -> list[str]:
    user_id = _user(db, email).id
    return list(
        db.scalars(select(Notification.template).where(Notification.user_id == user_id)).all()
    )


def _audits(db: DbSession, action: str) -> list[AuditLog]:
    db.rollback()
    return list(
        db.scalars(select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.id)).all()
    )


def _count(db: DbSession, model: Any) -> int:
    db.rollback()
    return int(db.scalar(select(func.count()).select_from(model)) or 0)


# == 1. while email is off, everything works exactly as before ===================================


def test_while_email_is_off_nothing_is_offered_asked_for_or_sent(
    db: DbSession, client: ApiClient, mail_server: SmtpStandIn
) -> None:
    offer = client.get("/auth/email")
    assert offer.status_code == 200
    assert offer.json()["on"] is False
    owner = _registered()
    for response in (
        _ask(ApiClient(ip="198.51.100.21")),
        owner.post("/me/email/confirmation", json={"language": "en"}),
    ):
        assert (response.status_code, error_code(response)) == (403, "email_sending_off")
    # A Telegram account that adds an address, too.
    sara = ApiClient(ip="203.0.113.30")
    sara.sign_in("0911000321")
    added = sara.post("/me/email", json={"email": "sara@example.com", "password": PASSWORD})
    assert added.status_code == 200
    assert added.json()["email_confirmed"] is False
    # Every address is taken as before, one no email could be written to as well.
    odd = _register(ApiClient(ip="203.0.113.36"), "=?utf-8?q?a?=@example.com")
    assert odd.status_code == 201
    db.rollback()
    topics = set(db.scalars(select(Outbox.topic)).all())
    assert email_links.TOPIC_LINK not in topics
    assert _count(db, EmailRecord) == _count(db, EmailLink) == 0
    counters = db.scalars(select(RateLimitCounter.bucket)).all()
    assert not [bucket for bucket in counters if bucket.startswith("email:")]
    assert mail_server.connections == 0


def test_a_request_made_before_email_was_switched_off_sends_nothing(
    email_on: SmtpStandIn, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    _registered()
    assert len(_waiting(db)) == 1
    monkeypatch.setattr(email_links, "get_config", get_config)  # the shipped setting: off
    _worker()
    assert _waiting(db) == []
    assert email_on.connections == 0


def test_links_that_went_out_keep_working_after_email_was_switched_off(
    email_on: SmtpStandIn, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The deployment guide promises it: nobody holds a link that is told
    "MarkX does not send email"."""
    _confirmed(email_on)
    reset = _reset_token(email_on)
    sara = _registered("sara@example.com", ip="203.0.113.77")
    _worker()
    confirm = _token(email_on, "confirm-email")
    monkeypatch.setattr(email_links, "get_config", get_config)  # the shipped setting: off
    person = ApiClient(ip="198.51.100.88")
    assert person.get("/auth/email").json()["on"] is False
    assert _confirm(sara, confirm).status_code == 200
    check = person.post("/auth/email/reset/check", json={"token": reset})
    assert check.status_code == 200
    assert _reset(person, reset).status_code == 200


# == 2. confirming an email address ===============================================================


def test_a_new_account_gets_a_link_that_confirms_its_address_once(
    email_on: SmtpStandIn, db: DbSession, client: ApiClient
) -> None:
    offer = client.get("/auth/email").json()
    assert offer == {"on": True, "reset_minutes": 30, "confirm_hours": 24}
    owner = _registered()
    assert owner.get("/me").json()["email_confirmed"] is False
    _worker()
    (taken,) = email_on.taken
    assert taken.recipient == EMAIL
    assert "Confirm your email address" in str(taken.message["Subject"])
    assert "Abebe Kebede" not in taken.part("plain") + taken.part("html")  # nothing typed
    token = _token(email_on, "confirm-email")
    confirmed = _confirm(owner, token)
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["email_confirmed"] is True
    first = _user(db).email_confirmed_at
    assert first is not None
    link = db.scalar(select(EmailLink))
    assert link is not None
    assert link.used_at is not None
    # Opened again it says so again, and changes nothing.
    assert _confirm(owner, token).json()["email_confirmed"] is True
    assert _user(db).email_confirmed_at == first
    (entry,) = _audits(db, "account.email_confirmed")
    assert entry.after == {"email": "a…@example.com", "link_id": str(link.id)}
    assert [e.after for e in _audits(db, "account.email_link_sent")] == [
        {"purpose": "confirm", "link_id": str(link.id)}
    ]


def test_neither_the_link_nor_the_address_is_kept(email_on: SmtpStandIn, db: DbSession) -> None:
    _registered()
    (waiting,) = _waiting(db)
    assert set(waiting) == {
        "purpose", "user_id", "language", "asked_at", "known_browser", "deferred",
    }  # fmt: skip
    assert EMAIL not in str(waiting)
    _worker()
    token = _token(email_on, "confirm-email")
    for table in ("email_links", "email_messages", "outbox", "audit_log", "rate_limit_counters"):
        rows = db.execute(text(f"select row_to_json(t)::text from {table} t")).scalars().all()
        for row in rows:
            assert token not in row, table
            assert token.encode().hex() not in row, table
            assert EMAIL not in row, table


def test_the_emails_people_get_say_what_the_settings_say(
    email_on: SmtpStandIn, db: DbSession, client: ApiClient
) -> None:
    """MarkX's support contact, and how long each link really works: numbers
    the founder may change (P-122-8, P-122-10)."""
    _set(db, "support.contact", "0911000999")
    _set(db, "auth.email_confirm_hours", 36)
    _set(db, "auth.email_reset_minutes", 45)
    offer = client.get("/auth/email").json()
    assert (offer["confirm_hours"], offer["reset_minutes"]) == (36, 45)
    _confirmed(email_on)
    _reset_token(email_on)
    confirm, reset = email_on.taken
    for taken, life in ((confirm, ("36 hours", "ለ36 ሰዓት")), (reset, ("45 minutes", "ለ45 ደቂቃ"))):
        for part in ("plain", "html"):
            for words in ("0911000999", *life):
                assert words in taken.part(part), (part, words)
    db.rollback()
    lives = {x.purpose: x.expires_at - x.created_at for x in db.scalars(select(EmailLink))}
    assert lives == {"confirm": timedelta(hours=36), "reset": timedelta(minutes=45)}


def test_the_email_starts_in_the_language_of_the_page(email_on: SmtpStandIn) -> None:
    for number, language in enumerate(("am", "en")):
        client = ApiClient(ip=f"203.0.113.{40 + number}")
        response = _register(client, f"{language}@example.com", language=language)
        assert response.status_code == 201, response.text
        _worker()
        lines = [line for line in email_on.taken[-1].part("plain").splitlines() if "http" in line]
        assert lines[0].startswith(f"http://testserver/{language}/confirm-email#")


def test_adding_an_address_to_an_account_sends_the_link_too(email_on: SmtpStandIn) -> None:
    sara = ApiClient(ip="203.0.113.31")
    sara.sign_in("0911000322")
    added = sara.post("/me/email", json={"email": "sara@example.com", "password": PASSWORD})
    assert added.status_code == 200, added.text
    _worker()
    assert email_on.taken[-1].recipient == "sara@example.com"
    assert _confirm(sara, _token(email_on, "confirm-email")).json()["email_confirmed"] is True


@pytest.mark.parametrize("language", ["en", "am"])
def test_that_link_too_comes_in_the_language_of_the_page(
    email_on: SmtpStandIn, language: str
) -> None:
    """An account made with Telegram has the language of Telegram, not of the
    page the person is on."""
    sara = ApiClient(ip="203.0.113.31")
    sara.sign_in("0911000322")
    other = "am" if language == "en" else "en"
    assert sara.patch("/me", json={"language": other}).status_code == 200
    body = {"email": "sara@example.com", "password": PASSWORD, "language": language}
    assert sara.post("/me/email", json=body).status_code == 200
    _worker()
    lines = [line for line in email_on.taken[-1].part("plain").splitlines() if "http" in line]
    assert lines[0].startswith(f"http://testserver/{language}/confirm-email#")


def test_an_address_no_email_can_be_written_to_is_not_taken(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    """In an email "=?" begins encoded text (RFC 2047): no email reaches such an
    address. Someone who has one from before still signs in with it."""
    odd = "=?utf-8?q?a?=@example.com"
    refused = _register(ApiClient(ip="203.0.113.33"), odd)
    assert (refused.status_code, error_code(refused)) == (422, "email_invalid")
    sara = ApiClient(ip="203.0.113.31")
    sara.sign_in("0911000322")
    refused = sara.post("/me/email", json={"email": odd, "password": PASSWORD})
    assert (refused.status_code, error_code(refused)) == (422, "email_invalid")
    _registered()
    db.execute(update(User).where(User.email == EMAIL).values(email=odd))
    db.commit()
    assert _sign_in(ApiClient(ip="203.0.113.34"), odd).status_code == 200


def test_the_pages_know_for_whom_a_link_by_email_would_work(
    email_on: SmtpStandIn, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """So that no page promises a link that never comes: not before the address
    is confirmed, never for staff (P-119-10), not while no email goes out."""

    def says(client: ApiClient) -> Any:
        return client.get("/me").json()["email_recovery"]

    owner = _registered()
    assert says(owner) is False
    _worker()
    first = email_on.taken[-1].part("plain")
    assert f"{BRAND} can email you a link to choose a new password" in first
    assert _confirm(owner, _token(email_on, "confirm-email")).json()["email_recovery"] is True
    assert says(owner) is True
    _set(db, "email.daily_total", 0)  # switched off by the staff
    assert says(owner) is False
    assert owner.get("/auth/email").json()["on"] is False
    _set(db, "email.daily_total", 399)
    _make_staff_of(db)
    assert says(owner) is False
    # Nor does the email that confirms a staff member's address promise it.
    sara = _registered("sara@example.com", ip="203.0.113.35")
    _make_staff_of(db, "sara@example.com")
    _worker()
    (page, token) = _links(email_on.taken[-1])["en"]
    assert page == "confirm-email"
    for words in ("choose a new password", "አዲስ የሚመርጡበትን"):
        assert words not in email_on.taken[-1].part("plain")
    assert _confirm(sara, token).json()["email_recovery"] is False


def test_a_link_confirms_only_from_inside_the_account_that_has_the_address(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    """Otherwise anyone could make an account with another person's address
    and wait for that person to confirm it for them (P-122-7)."""
    stranger = _registered()  # someone else's address, typed by a stranger
    _worker()
    token = _token(email_on, "confirm-email")
    person = ApiClient(ip="198.51.100.30")
    unsigned = _confirm(person, token)
    assert unsigned.status_code == 401
    own = _registered("person@example.com", ip="198.51.100.31")
    other_account = _confirm(own, token)
    assert (other_account.status_code, error_code(other_account)) == (400, "email_link_invalid")
    assert _user(db).email_confirmed_at is None
    assert _user(db, "person@example.com").email_confirmed_at is None
    # The link is not used up by any of it.
    assert _confirm(stranger, token).status_code == 200


def test_a_wrong_used_replaced_or_old_link_gets_one_answer(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner = _registered()
    _worker()
    first = _token(email_on, "confirm-email")
    not_a_link = _confirm(owner, "0" * 64)
    assert (not_a_link.status_code, error_code(not_a_link)) == (400, "email_link_invalid")
    for nonsense in ("abc", "ሊንክ", first.upper(), f"{first}0"):
        assert _answer(_confirm(owner, nonsense)) == _answer(not_a_link), nonsense
    _later(db, timedelta(hours=23, minutes=58))
    asked = owner.post("/me/email/confirmation", json={"language": "am"})
    assert asked.status_code == 202, asked.text
    _worker()
    second = _token(email_on, "confirm-email")
    assert second != first
    _later(db, timedelta(minutes=3))  # the first is now over 24 hours old
    assert _answer(_confirm(owner, first)) == _answer(not_a_link)
    assert _confirm(owner, second).status_code == 200


def test_with_two_links_open_either_works_and_ends_the_other(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner = _registered()
    assert owner.post("/me/email/confirmation", json={}).status_code == 202
    _worker()
    assert len(email_on.taken) == 2
    assert _confirm(owner, _token(email_on, "confirm-email", 0)).status_code == 200
    db.rollback()
    ends = db.execute(
        select(EmailLink.used_at.is_not(None), EmailLink.revoked_at.is_not(None)).order_by(
            EmailLink.id
        )
    ).all()
    assert sorted(tuple(row) for row in ends) == [(False, True), (True, False)]


def test_asking_again_needs_an_address_that_is_not_confirmed_yet(email_on: SmtpStandIn) -> None:
    owner = _confirmed(email_on)
    again = owner.post("/me/email/confirmation", json={})
    assert (again.status_code, error_code(again)) == (409, "email_already_confirmed")
    nobody = ApiClient(ip="203.0.113.32")
    nobody.sign_in("0911000323")
    none = nobody.post("/me/email/confirmation", json={})
    assert (none.status_code, error_code(none)) == (409, "no_password_yet")
    assert ApiClient().post("/me/email/confirmation", json={}).status_code == 401


def test_the_confirmation_routes_are_for_the_persons_own_session(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    staff = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    for path, body in (
        ("/me/email/confirmation", {}),
        ("/me/email/confirm", {"token": "0" * 64}),
    ):
        refused = staff.post(path, json=body)
        assert (refused.status_code, error_code(refused)) == (403, "customer_session_required")


def test_a_person_asks_for_a_confirmation_only_so_often(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner = _registered()  # the first one, by itself
    for _ in range(2):
        assert owner.post("/me/email/confirmation", json={}).status_code == 202
    limited = owner.post("/me/email/confirmation", json={})
    assert (limited.status_code, error_code(limited)) == (429, "email_address_paused")
    assert limited.json()["error"]["details"]["retry_after_seconds"] > 0
    # Old and wrong links cost no email, and never stop the right one.
    _worker()
    for _ in range(25):
        assert error_code(_confirm(owner, "0" * 64)) == "email_link_invalid"
    assert _confirm(owner, _token(email_on, "confirm-email")).status_code == 200


def test_strangers_on_the_network_never_stop_a_signed_in_person(
    email_on: SmtpStandIn, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The founder's rule from the review of D-119: other people's attempts
    from a shared address never lock the owner out."""
    _set(db, "auth.email_requests_per_ip_per_hour", 2)
    _set(db, "auth.email_requests_per_network_per_day", 3)
    owner = _registered(ip="198.51.100.31")
    for number in range(5):
        _ask(ApiClient(ip=f"198.51.100.{31 + number % 2}"), f"nobody{number}@example.com")
    stranger = _ask(ApiClient(ip="198.51.100.31"), "nobody@example.com")
    assert (stranger.status_code, error_code(stranger)) == (429, "email_requests_paused")
    # People who are signed in have a count that strangers never touch. Accounts
    # are free to make, so they have a limit as well, all together.
    monkeypatch.setattr(email_links, "OURS_PER_NETWORK_PER_DAY", 2)
    assert owner.post("/me/email/confirmation", json={}).status_code == 202
    sara = ApiClient(ip="198.51.100.31")
    sara.sign_in("0911000322")
    added = sara.post("/me/email", json={"email": "sara@example.com", "password": PASSWORD})
    assert added.status_code == 200
    limited = owner.post("/me/email/confirmation", json={})
    assert (limited.status_code, error_code(limited)) == (429, "email_requests_paused")
    _worker()
    assert sorted(taken.recipient for taken in email_on.taken) == [EMAIL, EMAIL, "sara@example.com"]


@pytest.mark.parametrize(
    ("spellings", "one_inbox"),
    [
        (["v.ictim@gmail.com", "victim+1@gmail.com", "vic.tim+2@googlemail.com"], True),
        (["victim+1@example.com", "victim+2@example.com", "victim+3@example.com"], True),
        (["v.ictim@example.com", "vi.ctim@example.com", "vic.tim@example.com"], False),
    ],
)
def test_one_inbox_gets_only_so_many_confirmations_however_it_is_written(
    email_on: SmtpStandIn, db: DbSession, spellings: list[str], one_inbox: bool
) -> None:
    """Accounts are free to make, and many spellings reach one person: without
    this a stranger could send them an email for every spelling (P-122-4)."""
    addresses = [spellings[0].replace("v.ictim", "victim").replace("+1", ""), *spellings]
    for number, address in enumerate(addresses):
        # Each account can be made; only the email stays away.
        _registered(address, ip=f"203.0.113.{100 + number}")
    _worker()
    assert len(email_on.taken) == (email_links.ASKED_PER_HOUR if one_inbox else len(addresses))
    # Its owner is told why, when they ask for it themselves.
    told = ApiClient(ip="203.0.113.140")
    assert _sign_in(told, addresses[-1]).status_code == 200
    asked = told.post("/me/email/confirmation", json={})
    if one_inbox:
        assert (asked.status_code, error_code(asked)) == (429, "email_address_paused")
    else:
        assert asked.status_code == 202


@pytest.fixture
def over_a_day(db: DbSession, monkeypatch: pytest.MonkeyPatch) -> None:
    """The limits of an hour are out of the way, as for someone who comes back
    every hour: what is left are the limits of a day."""
    monkeypatch.setattr(email_links, "ASKED_PER_HOUR", 1000)
    _set(db, "auth.email_requests_per_ip_per_hour", 1000)
    _set(db, "auth.email_per_address_per_hour", 100)


@pytest.mark.usefixtures("over_a_day")
def test_one_account_asks_for_five_confirmations_a_day_from_everywhere_together(
    email_on: SmtpStandIn,
) -> None:
    owner = _registered()  # the first one, by itself
    browsers = [owner, *(_signed_in_once(EMAIL, f"198.51.{160 + i}.10") for i in range(2))]
    answers = [
        browser.post("/me/email/confirmation", json={}) for browser in browsers for _ in range(2)
    ]
    assert [r.status_code for r in answers] == [202] * 4 + [429] * 2
    assert {error_code(r) for r in answers[4:]} == {"email_address_paused"}
    _worker()
    assert len(email_on.taken) == 5


@pytest.mark.usefixtures("over_a_day")
def test_one_inbox_gets_five_confirmations_a_day_from_one_network_and_ten_in_all(
    email_on: SmtpStandIn,
) -> None:
    """Someone makes accounts with ever new spellings of a stranger's address."""
    numbers = iter(range(1, 100))

    def spellings(network: int, accounts: int) -> int:
        before = len(email_on.taken)
        for i in range(accounts):
            _registered(f"victim+{next(numbers)}@example.com", ip=f"203.0.{network}.{i + 1}")
        _worker()
        return len(email_on.taken) - before

    assert [spellings(150, 6), spellings(151, 6), spellings(152, 1)] == [5, 5, 0]


@pytest.mark.usefixtures("over_a_day")
@pytest.mark.parametrize(
    ("mine", "strangers"),
    [
        ("abebe@example.com", "abebe+{}@example.com"),
        ("abebe.kebede@gmail.com", "abebekebede+{}@googlemail.com"),
        ("abebe+markx@example.com", "abebe+{}@example.com"),  # nobody has `abebe@` itself
    ],
)
def test_strangers_with_accounts_of_my_inbox_never_stop_me(
    email_on: SmtpStandIn, db: DbSession, mine: str, strangers: str
) -> None:
    """Accounts are free to make, with ever new spellings of my address. They
    use up what my inbox gets in a day; my own account still has its own share,
    and only one account of an inbox has that (found in the second review)."""
    owner = _registered(mine, ip="198.51.100.10")
    others = [
        _registered(strangers.format(number), ip=f"203.0.{150 + number % 2}.{number + 1}")
        for number in range(12)
    ]
    _worker()
    assert len(email_on.taken) == 10  # my inbox's share, mine among them
    refused = others[-1].post("/me/email/confirmation", json={})
    assert (refused.status_code, error_code(refused)) == (429, "email_address_paused")
    asked = [owner.post("/me/email/confirmation", json={}) for _ in range(5)]
    assert [r.status_code for r in asked] == [202] * 4 + [429]  # five a day, with the first
    _worker()
    assert len(email_on.taken) == 14  # never more than fifteen a day for one inbox
    assert _confirm(owner, _token(email_on, "confirm-email")).status_code == 200


@pytest.mark.usefixtures("over_a_day")
def test_the_address_without_a_plus_holds_the_inbox_also_when_strangers_came_first(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    for number in range(12):
        _registered(f"abebe+{number}@example.com", ip=f"203.0.{150 + number % 2}.{number + 1}")
    # Someone else's inbox, however alike it looks, is not mine.
    _registered("abebe@example.org", ip="203.0.160.1")
    _registered("abebekebede@example.com", ip="203.0.161.1")
    _worker()
    before = len(email_on.taken)
    owner = _registered("abebe@example.com", ip="198.51.100.10")
    _worker()
    assert [taken.recipient for taken in email_on.taken[before:]] == ["abebe@example.com"]
    assert _confirm(owner, _token(email_on, "confirm-email")).status_code == 200


@pytest.mark.usefixtures("over_a_day")
def test_a_blocked_account_holds_no_inbox(email_on: SmtpStandIn, db: DbSession) -> None:
    """Someone made an account with my very address and was blocked for it. It
    can ask for nothing any more: the share kept for the inbox's own account
    goes to the oldest one that can sign in, mine."""
    _registered("abebe@example.com", ip="203.0.160.1")
    db.execute(update(User).where(User.email == "abebe@example.com").values(status="blocked"))
    db.commit()
    owner = _registered("abebe+markx@example.com", ip="198.51.100.10")
    for number in range(12):
        _registered(f"abebe+{number}@example.com", ip=f"203.0.{150 + number % 2}.{number + 1}")
    _worker()
    before = len(email_on.taken)
    asked = owner.post("/me/email/confirmation", json={})
    assert asked.status_code == 202, asked.text
    _worker()
    assert [taken.recipient for taken in email_on.taken[before:]] == ["abebe+markx@example.com"]
    assert _confirm(owner, _token(email_on, "confirm-email")).status_code == 200


def test_a_limit_never_stands_in_the_way_of_making_an_account(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    _set(db, "auth.email_requests_per_ip_per_hour", 1)
    _registered("one@example.com")
    second = _register(ApiClient(), "two@example.com")
    assert second.status_code == 201, second.text
    _worker()
    assert [taken.recipient for taken in email_on.taken] == ["one@example.com"]


# == 3. "Forgot password?" by email =================================================================


def test_a_link_by_email_chooses_a_new_password_once(email_on: SmtpStandIn, db: DbSession) -> None:
    owner = _confirmed(email_on)
    token = _reset_token(email_on)
    assert "Choose a new password" in str(email_on.taken[-1].message["Subject"])
    person = ApiClient(ip="198.51.100.40")
    done = _reset(person, token)
    assert done.status_code == 200, done.text
    me = done.json()["me"]
    assert (me["email"], me["sign_in_method"]) == (EMAIL, "email_link")
    # Signed in there; everyone who was signed in before is out.
    assert person.get("/me").status_code == 200
    assert owner.get("/me").status_code == 401
    assert _sign_in(ApiClient(ip="198.51.100.41")).status_code == 401
    assert _sign_in(ApiClient(ip="198.51.100.42"), password=NEW_PASSWORD).status_code == 200
    # Once: the same link again is a link that does not work.
    again = _reset(ApiClient(ip="198.51.100.43"), token, "a third long secret")
    assert (again.status_code, error_code(again)) == (400, "email_link_invalid")
    assert _sign_in(ApiClient(ip="198.51.100.44"), password=NEW_PASSWORD).status_code == 200
    # Logged, and the person is told in the app.
    (entry,) = _audits(db, "account.password_recovered")
    assert entry.after is not None
    assert entry.after["method"] == "email_link"
    assert token not in str(entry.after)
    assert "auth.password_changed" in _told(db)


def test_the_answer_never_says_whether_an_account_has_the_address(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    """The founder's rule: the same answer, after the same work, whether or
    not an email exists. Only the right person gets an email. So too the
    next answer, after the worker did what it does for each of them."""
    _confirmed(email_on)
    _registered("unconfirmed@example.com", ip="203.0.113.41")
    # Not confirmed either, and in use: a phone number (D-131).
    _registered("used@example.com", ip="203.0.113.44")
    _confirmed(email_on, "blocked@example.com", ip="203.0.113.42")
    _confirmed(email_on, "staff@example.com", ip="203.0.113.43")
    _worker()
    db.execute(update(User).where(User.email == "used@example.com").values(phone="+251911223399"))
    db.execute(update(User).where(User.email == "blocked@example.com").values(status="blocked"))
    db.commit()
    _make_staff_of(db, "staff@example.com")
    email_on.taken.clear()
    kinds = ["nobody", "abebe", "unconfirmed", "used", "blocked", "staff"]
    for turn in range(2):
        seen: dict[str, tuple[Any, ...]] = {}
        for number, kind in enumerate(kinds):
            visitor = ApiClient(ip=f"198.51.{100 + 10 * turn + number}.50")
            with _statements() as statements:
                response = _ask(visitor, f"{kind}@example.com")
            headers = {k: v for k, v in response.headers.items() if k.lower() != "x-request-id"}
            seen[kind] = (response.status_code, response.json(), headers, statements)
            assert response.status_code == 202, response.text
            if turn == 1:  # and what the worker does for one, before the next asks
                _worker()
        for kind in kinds[1:]:
            assert seen[kind] == seen["nobody"], (turn, kind)
        if turn == 0:
            # The person behind the counter sees no difference: one message each.
            assert len(_waiting(db)) == len(kinds)
            _worker()
        # Two people get one: whoever confirmed the address, and, since D-131,
        # whoever has the mailbox of an account that holds nothing yet.
        assert [taken.recipient for taken in email_on.taken] == [
            EMAIL, "unconfirmed@example.com",
        ] * (turn + 1)  # fmt: skip


@contextmanager
def _statements() -> Iterator[list[str]]:
    """The database statements a request runs: its work, whatever the clock says."""
    seen: list[str] = []

    def note(_c: Any, _cur: Any, statement: str, *_rest: Any) -> None:
        seen.append(statement)

    event.listen(get_engine(), "before_cursor_execute", note)
    try:
        yield seen
    finally:
        event.remove(get_engine(), "before_cursor_execute", note)


def test_a_weak_new_password_never_uses_up_the_link(email_on: SmtpStandIn, db: DbSession) -> None:
    _confirmed(email_on)
    token = _reset_token(email_on)
    person = ApiClient(ip="198.51.100.45")
    for weak, code in (
        ("too short", "password_too_short"),
        ("password123", "password_too_easy"),
        (EMAIL, "password_too_easy"),  # the address itself
    ):
        refused = _reset(person, token, weak)
        assert (refused.status_code, error_code(refused)) == (422, code), weak
    assert _reset(person, token).status_code == 200


def test_a_link_works_for_30_minutes_and_only_for_its_own_purpose(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner = _registered()
    _worker()
    confirm_token = _token(email_on, "confirm-email")
    # A link that confirms an address chooses no password, ...
    wrong_kind = _reset(ApiClient(ip="198.51.100.46"), confirm_token)
    assert (wrong_kind.status_code, error_code(wrong_kind)) == (400, "email_link_invalid")
    assert _confirm(owner, confirm_token).status_code == 200
    # ... and the other way round.
    token = _reset_token(email_on)
    assert error_code(_confirm(owner, token)) == "email_link_invalid"
    _later(db, timedelta(minutes=30, seconds=1))
    late = _reset(ApiClient(ip="198.51.100.47"), token)
    assert _answer(late) == _answer(wrong_kind)
    assert _sign_in(ApiClient(ip="198.51.100.48")).status_code == 200  # the old password stays


def test_any_new_password_ends_the_links_that_are_still_open(
    email_on: SmtpStandIn, bazaar: Bazaar, db: DbSession
) -> None:
    # Changed by the signed-in person.
    owner = _confirmed(email_on)
    token = _reset_token(email_on)
    changed = owner.post(
        "/me/password", json={"current_password": PASSWORD, "new_password": "my own new secret"}
    )
    assert changed.status_code == 200, changed.text
    assert error_code(_reset(ApiClient(ip="198.51.100.49"), token)) == "email_link_invalid"
    # Chosen with another link.
    first = _reset_token(email_on, ip="198.51.101.20")
    second = _reset_token(email_on, ip="198.51.102.20")
    assert _reset(ApiClient(ip="198.51.100.50"), second).status_code == 200
    assert error_code(_reset(ApiClient(ip="198.51.100.51"), first)) == "email_link_invalid"
    # Chosen with a code from MarkX staff.
    _, order = _buyer_with_an_order(bazaar, "sara@example.com", "203.0.113.44")
    db.execute(
        update(User)
        .where(User.email == "sara@example.com")
        .values(email_confirmed_at=datetime.now(UTC))
    )
    db.commit()
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    code = _usable_code(db, support, bazaar.staff, order, "sara@example.com")
    third = _reset_token(email_on, "sara@example.com", ip="198.51.103.20")
    recovered = ApiClient(ip="198.51.100.52").post(
        "/auth/email/recover",
        json={"email": "sara@example.com", "code": code, "new_password": NEW_PASSWORD},
    )
    assert recovered.status_code == 200, recovered.text
    assert error_code(_reset(ApiClient(ip="198.51.100.53"), third)) == "email_link_invalid"


def test_signing_out_everywhere_ends_the_links_that_are_still_open(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    """Someone else had the mailbox open for a moment and kept a link: what the
    owner presses to put everyone out puts that link out too."""
    owner = _confirmed(email_on)
    token = _reset_token(email_on)
    # The email itself says what to do.
    assert "change your password on your account page" in email_on.taken[-1].part("plain")
    assert owner.post("/auth/sign-out-everywhere").status_code == 200
    assert error_code(_reset(ApiClient(ip="198.51.100.49"), token)) == "email_link_invalid"
    assert _sign_in(ApiClient(ip="198.51.100.50")).status_code == 200  # the old password stays


def test_the_page_says_which_account_a_link_is_for_and_uses_nothing_up(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    """A stranger may send someone the link to the stranger's own account: the
    page shows whose it is before a password is typed."""
    owner = _confirmed(email_on)
    first, second = (_reset_token(email_on, ip=f"198.51.10{i}.20") for i in range(2))
    person = ApiClient(ip="198.51.100.49")

    def check(token: str) -> Any:
        return person.post("/auth/email/reset/check", json={"token": token})

    for _ in range(3):
        shown = check(first)
        assert (shown.status_code, shown.json()) == (200, {"email": "a…@example.com"})
    assert owner.get("/me").status_code == 200  # nobody was signed out
    refused = check("0" * 64)
    assert (refused.status_code, error_code(refused)) == (400, "email_link_invalid")
    dead = _answer(refused)
    assert _reset(person, first).status_code == 200
    # A used link, one that was replaced, another purpose's, a staff member's:
    # one answer, the same as when it is used.
    assert _answer(check(first)) == _answer(check(second)) == dead
    assert _answer(_reset(person, first)) == dead
    third = _reset_token(email_on, ip="198.51.104.20")
    _later(db, timedelta(minutes=30, seconds=1))
    assert _answer(check(third)) == dead
    fourth = _reset_token(email_on, ip="198.51.105.20")
    assert check(fourth).status_code == 200
    _make_staff_of(db)
    assert _answer(check(fourth)) == dead
    assert _count(db, StaffMember) == 1


def test_a_link_works_only_while_the_account_has_the_address_it_went_to(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    """Whoever still reads the old mailbox gets nothing with the old links."""

    def move(old: str, new: str) -> None:
        db.execute(update(User).where(User.email == old).values(email=new))
        db.commit()

    owner = _registered()
    _worker()
    to_confirm = _token(email_on, "confirm-email")
    move(EMAIL, "new@example.com")
    assert error_code(_confirm(owner, to_confirm)) == "email_link_invalid"
    assert _user(db, "new@example.com").email_confirmed_at is None
    move("new@example.com", EMAIL)
    assert _confirm(owner, to_confirm).status_code == 200
    token = _reset_token(email_on)
    move(EMAIL, "new@example.com")
    person = ApiClient(ip="198.51.100.49")
    check = person.post("/auth/email/reset/check", json={"token": token})
    assert error_code(check) == "email_link_invalid"
    assert _answer(_reset(person, token)) == _answer(check)
    move("new@example.com", EMAIL)  # nothing used it up
    assert _reset(person, token).status_code == 200


def test_choosing_a_new_password_ends_the_session_this_browser_had(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    """On a family computer someone else was signed in: their session does not
    stay open unseen when this browser gets a new one."""
    _confirmed(email_on)
    browser = _registered("sara@example.com", ip="203.0.113.50")
    elsewhere = _signed_in_once("sara@example.com", "203.0.113.51")
    assert _reset(browser, _reset_token(email_on)).status_code == 200
    assert browser.get("/me").json()["email"] == EMAIL
    db.rollback()
    ends = db.scalars(
        select(Session.revoked_at.is_not(None))
        .where(Session.user_id == _user(db, "sara@example.com").id)
        .order_by(Session.id)
    ).all()
    assert ends == [True, False]
    assert elsewhere.get("/me").status_code == 200  # only the one in this browser


def test_a_request_from_before_a_new_password_sends_no_link(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner = _confirmed(email_on)
    assert _ask(ApiClient(ip="198.51.100.54")).status_code == 202
    changed = owner.post(
        "/me/password", json={"current_password": PASSWORD, "new_password": NEW_PASSWORD}
    )
    assert changed.status_code == 200
    sent = len(email_on.taken)
    _worker()
    # No link; only the notice that the password was changed (D-130).
    [notice] = email_on.taken[sent:]
    assert "Your password was changed" in str(notice.message["Subject"])
    assert "reset-password" not in notice.part("plain")


def test_the_reset_ends_a_code_staff_made_that_still_waits(
    email_on: SmtpStandIn, bazaar: Bazaar, db: DbSession
) -> None:
    _, order = _buyer_with_an_order(bazaar)
    db.execute(update(User).where(User.email == EMAIL).values(email_confirmed_at=datetime.now(UTC)))
    db.commit()
    support = staff_client(db, SUPPORT, StaffRole.SUPPORT)
    code = _usable_code(db, support, bazaar.staff, order)
    assert _reset(ApiClient(ip="198.51.100.55"), _reset_token(email_on)).status_code == 200
    refused = ApiClient(ip="198.51.100.56").post(
        "/auth/email/recover", json={"email": EMAIL, "code": code, "new_password": PASSWORD}
    )
    assert error_code(refused) == "recovery_code_invalid"
    db.rollback()
    row = db.scalar(select(AccountRecoveryCode))
    assert row is not None
    assert row.revoked_at is not None


def test_a_link_never_opens_a_staff_or_a_blocked_account(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    _confirmed(email_on)
    _confirmed(email_on, "sara@example.com", ip="203.0.113.45")
    staff_token = _reset_token(email_on)
    blocked_token = _reset_token(email_on, "sara@example.com", ip="198.51.101.21")
    # Both changed after their link was sent.
    _make_staff_of(db)
    db.execute(update(User).where(User.email == "sara@example.com").values(status="blocked"))
    db.commit()
    staff = _reset(ApiClient(ip="198.51.100.57"), staff_token)
    assert (staff.status_code, error_code(staff)) == (400, "email_link_invalid")
    person = ApiClient(ip="198.51.100.58")
    # Said when the page opens, before anyone has thought up a new password.
    check = person.post("/auth/email/reset/check", json={"token": blocked_token})
    blocked = _reset(person, blocked_token)
    assert _answer(check) == _answer(blocked)
    assert (blocked.status_code, error_code(blocked)) == (403, "account_blocked")
    # Asking again sends neither of them anything.
    sent = len(email_on.taken)
    for number, email in enumerate((EMAIL, "sara@example.com")):
        assert _ask(ApiClient(ip=f"198.51.{104 + number}.20"), email).status_code == 202
    _worker()
    assert len(email_on.taken) == sent


def test_a_session_from_an_emailed_link_never_becomes_a_staff_session(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    """Staff keep their own stronger sign-in (D-119): Telegram first, then
    the staff step. An emailed link never stands in for Telegram, not even
    with the right staff password and authenticator code."""
    _confirmed(email_on)
    person = ApiClient(ip="198.51.100.59")
    assert _reset(person, _reset_token(email_on)).status_code == 200
    code = pyotp.TOTP(_make_staff_of(db)).now()
    refused = person.post(
        "/auth/staff/step-up", json={"password": STAFF_PASSWORD, "totp_code": code}
    )
    assert (refused.status_code, error_code(refused)) == (403, "staff_telegram_required")
    assert db.scalar(select(func.count()).select_from(Session).where(Session.kind == "staff")) == 0


@pytest.mark.usefixtures("telegram_linking")
def test_after_a_reset_the_account_connects_no_telegram_for_seven_days(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    """Whoever got into the mailbox cannot bind their own Telegram to the
    account for good (D-101 rule 2a) before its owner can notice (P-122-9)."""
    _confirmed(email_on)
    person = ApiClient(ip="198.51.100.60")
    done = _reset(person, _reset_token(email_on))
    until = datetime.fromisoformat(done.json()["me"]["telegram_connect_blocked_until"])
    wait = until - datetime.now(UTC)
    assert timedelta(days=6, hours=23) < wait <= timedelta(days=7)
    refused = person.post("/me/telegram/link")
    assert (refused.status_code, error_code(refused)) == (409, "telegram_connect_waiting")
    # The founder may switch the wait off, and on again.
    _set(db, "auth.email_reset_telegram_block_days", 0)
    assert person.get("/me").json()["telegram_connect_blocked_until"] is None
    _set(db, "auth.email_reset_telegram_block_days", 7)
    # Seven days later it may. The link's record is still there to tell by.
    _later(db, timedelta(days=7, seconds=5))
    retention.prune(db, datetime.now(UTC))
    db.commit()
    assert person.get("/me").json()["telegram_connect_blocked_until"] is None
    _connect_telegram(person)


@pytest.mark.usefixtures("telegram_linking")
def test_an_account_with_telegram_keeps_it_and_may_use_email_as_well(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    owner = _confirmed(email_on)
    _connect_telegram(owner)
    person = ApiClient(ip="198.51.100.61")
    assert _reset(person, _reset_token(email_on)).status_code == 200
    # Whoever reads the mailbox cannot swap the Telegram account for another.
    bound = _user(db).bound_telegram_id
    assert bound is not None
    assert person.delete("/me/telegram").status_code in (200, 204)
    assert _user(db).bound_telegram_id == bound
    assert person.get("/me").json()["telegram_connect_blocked_until"] is not None
    signed = tg.sign_in(ApiClient(ip="198.51.100.62"), bound, "+251911223344")
    assert signed["me"]["email"] == EMAIL


# == 4. limits ========================================================================================


def test_a_robot_cannot_ask_and_the_check_must_be_this_forms_own(
    email_on: SmtpStandIn, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    refused = _ask(ApiClient(), bot_token="bot")
    assert (refused.status_code, error_code(refused)) == (403, "bot_check_failed")
    counters = db.scalars(select(RateLimitCounter.bucket)).all()
    assert not [bucket for bucket in counters if bucket.startswith("email:")]
    for_registering = _turnstile(monkeypatch, botcheck.REGISTER_ACTION)
    refused = _ask(ApiClient(ip="203.0.113.93"), bot_token="test-only-token")
    assert (refused.status_code, error_code(refused)) == (403, "bot_check_failed")
    assert for_registering.calls[0]["remoteip"] == "203.0.113.93"
    _turnstile(monkeypatch, botcheck.FORGOT_PASSWORD_ACTION)
    assert _ask(ApiClient(ip="203.0.113.93"), bot_token="test-only-token").status_code == 202


def test_links_for_one_address_are_limited_alike_whether_or_not_it_exists(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    _confirmed(email_on)
    answers: dict[str, list[Any]] = {}
    for number, address in enumerate((EMAIL, "nobody@example.com")):
        home = 110 + number  # each address from networks of its own
        got = [_ask(ApiClient(ip=f"198.51.{home}.{i}"), address) for i in range(1, 5)]
        got += [_ask(ApiClient(ip=f"192.0.{home}.{i}"), address) for i in range(1, 4)]
        answers[address] = [
            (r.status_code, error_code(r) if r.status_code != 202 else None) for r in got
        ]
    paused = (429, "email_address_paused")
    # One network may ask three times in an hour; another one still can, up
    # to five from everywhere together (P-122-4).
    assert answers[EMAIL] == [(202, None)] * 3 + [paused] + [(202, None)] * 2 + [paused]
    assert answers["nobody@example.com"] == answers[EMAIL]
    sent = len(email_on.taken)
    _worker()
    assert len(email_on.taken) == sent + 5


@pytest.mark.usefixtures("over_a_day")
def test_links_for_one_address_are_limited_over_a_day_as_well(email_on: SmtpStandIn) -> None:
    """Five from one network and ten in all, also for an address no account has
    (P-122-4); and five for a browser that signed in to the account before."""
    owner = _confirmed(email_on, ip="203.0.113.10")
    answers: dict[str, list[Any]] = {}
    for number, address in enumerate((EMAIL, "nobody@example.com")):
        home = 150 + number  # each address from networks of its own
        places = [f"198.51.{home}.{i}" for i in range(1, 7)]
        places += [f"192.0.{home}.{i}" for i in range(1, 7)] + [f"203.0.{home}.1"]
        got = [_ask(ApiClient(ip=place), address) for place in places]
        answers[address] = [
            (r.status_code, error_code(r) if r.status_code != 202 else None) for r in got
        ]
    paused = (429, "email_address_paused")
    asked = [(202, None)] * 5 + [paused]
    assert answers[EMAIL] == [*asked, *asked, paused]
    assert answers["nobody@example.com"] == answers[EMAIL]
    known = [_ask(owner) for _ in range(6)]
    assert [r.status_code for r in known] == [202] * 5 + [429]
    _worker()
    assert [taken.recipient for taken in email_on.taken] == [EMAIL] * (1 + 10 + 5)


def test_strangers_cannot_stop_the_owners_own_browser(email_on: SmtpStandIn, db: DbSession) -> None:
    owner = _confirmed(email_on, ip="203.0.113.10")
    owner.post("/auth/sign-out")
    for number in range(4):
        for i in range(4):
            _ask(ApiClient(ip=f"198.51.{120 + number}.{i + 1}"))
    stranger = _ask(ApiClient(ip="198.51.130.1"))
    assert (stranger.status_code, error_code(stranger)) == (429, "email_address_paused")
    # The browser that signed in to this account before has its own share, also
    # where strangers on the same network used up the network's, ...
    _set(db, "auth.email_requests_per_ip_per_hour", 5)
    for number in range(6):
        paused = _ask(ApiClient(ip="203.0.113.10"), f"nobody{number}@example.com")
    assert error_code(paused) == "email_requests_paused"
    # ... and when strangers used up what the account gets in 24 hours.
    _worker()
    by_strangers = len(email_on.taken) - 1
    assert by_strangers == 5  # as many as all networks together may ask for in an hour
    _set(db, "auth.email_per_account_per_day", by_strangers + 1)
    unseen = _ask(ApiClient(ip="198.51.131.1"))
    assert unseen.status_code == 429
    assert [_ask(owner).status_code for _ in range(4)] == [202, 202, 202, 429]
    _worker()
    assert len(email_on.taken) == 1 + by_strangers + 3
    assert _reset(owner, _token(email_on, "reset-password")).status_code == 200


def test_a_known_browser_is_told_when_no_link_will_come(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    """Once also the part kept for such browsers is used up. A stranger gets the
    same answer as always, and no email."""
    owner = _confirmed(email_on)
    _set(db, "auth.email_per_account_per_day", 1)  # the confirmation used it up
    monday = [_ask(owner).status_code for _ in range(3)]
    _worker()
    db.execute(text("delete from rate_limit_counters"))  # an hour, or a day, later
    db.commit()
    tuesday = [_ask(owner).status_code for _ in range(2)]
    _worker()
    assert (monday, tuesday) == ([202] * 3, [202] * 2)
    assert len(email_on.taken) == 1 + sending.KEPT_FOR_KNOWN_BROWSERS
    told = _ask(owner)
    assert (told.status_code, error_code(told)) == (429, "email_address_paused")
    assert _ask(ApiClient(ip="198.51.100.32")).status_code == 202
    _worker()
    assert len(email_on.taken) == 1 + sending.KEPT_FOR_KNOWN_BROWSERS


def _signed_in_once(address: str, ip: str) -> ApiClient:
    browser = ApiClient(ip=ip)
    assert _sign_in(browser, address).status_code == 200
    return browser


def _on_the_road(browser: ApiClient, ip: str) -> ApiClient:
    """The same browser, with everything it keeps, on another network."""
    there = ApiClient(ip=ip)
    for cookie in browser.http.cookies.jar:
        there.http.cookies.jar.set_cookie(cookie)
    return there


def test_many_accounts_and_browsers_never_get_round_the_limit_of_a_network(
    email_on: SmtpStandIn, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Someone makes accounts, confirms them and signs in to each in browsers of
    their own: one network still gets only so many emails (P-122-3), those kept
    for people MarkX knows and those of everyone else there together."""
    mine = [f"mine{number}@example.com" for number in range(3)]
    for number, address in enumerate(mine):
        _confirmed(email_on, address, ip=f"203.0.{110 + number}.10")
    browsers = [
        (_signed_in_once(address, f"198.51.100.{33 + i}"), address)
        for address in mine
        for i in range(2)
    ]
    monkeypatch.setattr(email_links, "OURS_PER_NETWORK_PER_DAY", 3)
    _set(db, "auth.email_requests_per_network_per_day", 2)
    answers = [_ask(browser, address) for browser, address in browsers]
    assert [r.status_code for r in answers] == [202] * 5 + [429]
    assert error_code(answers[5]) == "email_requests_paused"
    assert _ask(ApiClient(ip="198.51.100.33"), "nobody@example.com").status_code == 429
    # Other networks have their own, and what was refused here took nothing of
    # what this browser may ask for there.
    last, address = browsers[5]
    assert {_ask(last, address).status_code for _ in range(6)} == {429}
    elsewhere = _on_the_road(last, "198.51.99.33")
    answers = [_ask(elsewhere, address) for _ in range(4)]
    assert [r.status_code for r in answers] == [202] * 3 + [429]
    assert error_code(answers[3]) == "email_address_paused"


@pytest.mark.parametrize("how", ["one browser, many accounts", "one account, many browsers"])
def test_nobody_uses_up_a_network_for_the_people_markx_knows_there(
    email_on: SmtpStandIn, db: DbSession, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    """What is kept for them can be used up by someone who goes to some length.
    They then count as everyone else there does: nobody MarkX knows is refused
    what a stranger beside them still gets (found in the second review)."""
    place = "198.51.100.33"
    _confirmed(email_on, ip="203.0.110.10")
    owner = _signed_in_once(EMAIL, place)
    neighbour = _registered("hana@example.com", ip=place)
    _worker()
    monkeypatch.setattr(email_links, "OURS_PER_NETWORK_PER_DAY", 5)
    if how == "one browser, many accounts":
        browser = ApiClient(ip=place)
        for number in range(3):
            assert _register(browser, f"mine{number}@example.com").status_code == 201
            for _ in range(2):
                assert browser.post("/me/email/confirmation", json={}).status_code == 202
            browser.post("/auth/sign-out")
    else:
        _confirmed(email_on, "mine@example.com", ip="203.0.111.10")
        for _ in range(2):
            browser = _signed_in_once("mine@example.com", place)
            assert [_ask(browser, "mine@example.com").status_code for _ in range(3)] == [202] * 3
    # The five kept for them are gone. A stranger there is served ...
    assert _ask(ApiClient(ip=place), "nobody@example.com").status_code == 202
    # ... and so are the owner's own browser and someone who is signed in.
    _worker()
    before = len(email_on.taken)
    assert _ask(owner).status_code == 202
    assert neighbour.post("/me/email/confirmation", json={}).status_code == 202
    _worker()
    assert [taken.recipient for taken in email_on.taken[before:]] == [EMAIL, "hana@example.com"]


def test_someone_with_one_account_of_their_own_never_stops_the_owner(
    email_on: SmtpStandIn, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On a shared network: their own requests are refused at their own share,
    and what is refused there takes nothing from anyone (found in review)."""
    place = "198.51.100.33"
    _confirmed(email_on, ip="203.0.110.10")
    _confirmed(email_on, "mine@example.com", ip="203.0.111.10")
    owner, other = _signed_in_once(EMAIL, place), _signed_in_once("mine@example.com", place)
    monkeypatch.setattr(email_links, "OURS_PER_NETWORK_PER_DAY", 4)
    answers = [_ask(other, "mine@example.com") for _ in range(12)]
    assert [r.status_code for r in answers] == [202] * 3 + [429] * 9
    assert {error_code(r) for r in answers[3:]} == {"email_address_paused"}
    # Nor do more browsers of theirs, once the account had its emails.
    _worker()
    _set(db, "auth.email_per_account_per_day", 1)
    monkeypatch.setattr(sending, "KEPT_FOR_KNOWN_BROWSERS", 3)
    more = [_ask(_signed_in_once("mine@example.com", place), "mine@example.com") for _ in range(3)]
    assert {error_code(r) for r in more} == {"email_address_paused"}
    assert _ask(owner).status_code == 202


def test_one_network_never_takes_everyones_emails(db: DbSession) -> None:
    """Even just before and just after the day changes (midnight UTC): of the
    emails for 24 hours at least a fifth is left to everyone else."""
    strangers = settings_store.get_int(db, "auth.email_requests_per_network_per_day")
    # Those of everyone are counted over any 24 hours since D-208, and so are those of new accounts and
    # of guests, which count apart from them; those kept for people MarkX knows by the day.
    news = email_links.NEWS_PER_NETWORK_PER_DAY
    any_day = strangers + news + 2 * email_links.OURS_PER_NETWORK_PER_DAY
    assert any_day <= settings_store.get_int(db, "email.daily_total") * 4 // 5
    late, early = datetime(2027, 1, 9, 23, 58, tzinfo=UTC), datetime(2027, 1, 10, 0, 2, tzinfo=UTC)
    for _ in range(strangers):
        ratelimit.hit_in_any_day("email:net:midnight", strangers, now=late)
    for now in (late, early, late + timedelta(hours=23, minutes=59)):
        for _ in range(3):  # a refusal counts nothing, and says when there is room again
            with pytest.raises(RateLimited) as refused:
                ratelimit.hit_in_any_day("email:net:midnight", strangers, now=now)
        seconds = refused.value.details["retry_after_seconds"]
        assert ratelimit.full_in_any_day("email:net:midnight", strangers, now=now) == seconds
        again = now + timedelta(seconds=seconds)
        assert ratelimit.full_in_any_day("email:net:midnight", strangers, now=again) is None
        assert again - late <= timedelta(hours=25)


def test_what_one_network_gets_is_counted_over_all_kinds_of_requests(db: DbSession) -> None:
    """Counted as they are asked for, and not as they are written down (D-208)."""
    got = 0
    for whose in ("email", "email:new", "email:guest"):
        for number in range(400):
            try:
                email_links._count_request(db, f"198.51.100.{number % 250 + 1}", whose)
            except RateLimited:
                break
            got += 1
    ours = 2 * email_links.OURS_PER_NETWORK_PER_DAY
    assert got + ours <= settings_store.get_int(db, "email.daily_total") * 4 // 5


def test_requests_from_one_place_are_limited_whatever_the_address(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    _set(db, "auth.email_requests_per_ip_per_hour", 3)
    visitor = ApiClient(ip="198.51.140.1")
    for i in range(2):
        assert _ask(visitor, f"nobody{i}@example.com").status_code == 202
    malformed = _ask(visitor, "nobody")
    assert (malformed.status_code, error_code(malformed)) == (422, "email_invalid")
    limited = _ask(visitor, "nobody3@example.com")  # the malformed one counted
    assert (limited.status_code, error_code(limited)) == (429, "email_requests_paused")
    # The whole network, over a day.
    _set(db, "auth.email_requests_per_network_per_day", 5)
    neighbours = [
        _ask(ApiClient(ip=f"198.51.140.{i}"), f"neighbour{i}@example.com") for i in range(2, 5)
    ]
    assert [r.status_code for r in neighbours] == [202, 202, 429]
    assert _ask(ApiClient(ip="198.51.141.1"), "elsewhere@example.com").status_code == 202


def test_one_account_gets_only_so_many_emails_whoever_asks(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    _confirmed(email_on)
    _set(db, "auth.email_per_account_per_day", 2)
    assert _reset_token(email_on)
    sent = len(email_on.taken)
    assert _ask(ApiClient(ip="198.51.101.30")).status_code == 202  # the answer never says
    _worker()
    assert len(email_on.taken) == sent == 2
    assert _waiting(db) == []


def test_wrong_links_count_where_they_come_from_and_never_stop_a_good_link(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    _confirmed(email_on)
    token = _reset_token(email_on)
    _set(db, "auth.password_attempts_per_ip_per_hour", 3)
    guesser = ApiClient(ip="198.51.100.70")
    # A link that does not work is always said to be one: "wait and try again"
    # would keep the person waiting for a link that no wait brings back.
    answers = [_reset(guesser, "0" * 64) for _ in range(5)]
    assert {error_code(r) for r in answers} == {"email_link_invalid"}
    # They count like wrong passwords from this place ...
    paused = _sign_in(guesser, password="not the password")
    assert (paused.status_code, error_code(paused)) == (429, "password_attempts_paused")
    # ... and the person's own link works all the same, from that very place.
    assert _reset(guesser, token).status_code == 200


def test_everyone_is_told_when_no_more_email_goes_out(email_on: SmtpStandIn, db: DbSession) -> None:
    owner = _registered()
    _worker()
    _later(db, timedelta(hours=22, minutes=30))
    _set(db, "email.daily_total", 1)
    answers = [
        _ask(ApiClient(ip="198.51.100.71")),
        _ask(ApiClient(ip="198.51.100.72"), "nobody@example.com"),
        owner.post("/me/email/confirmation", json={}),
    ]
    assert {(r.status_code, error_code(r)) for r in answers} == {(503, "email_unavailable_now")}
    # A new account can still be made; its email waits for room.
    assert _register(ApiClient(ip="198.51.100.73"), "new@example.com").status_code == 201
    for _ in range(2):  # it looks again every hour
        _worker()
        assert len(email_on.taken) == 1
        assert len(_waiting(db)) == 1
        _later(db, timedelta(hours=1))
    _worker()
    assert email_on.taken[-1].recipient == "new@example.com"


# == 5. when the mail server is in trouble =============================================================


def test_after_trouble_the_worker_waits_and_then_sends(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    _confirmed(email_on)
    email_on.answers["AUTH"] = "454 4.7.0 Temporary authentication failure"
    assert _ask(ApiClient(ip="198.51.100.74")).status_code == 202
    _worker()
    db.rollback()
    failed = db.scalar(select(EmailRecord).where(EmailRecord.status == "failed"))
    assert failed is not None
    assert failed.error_code == "provider_unavailable"
    # Nobody got that link, so nobody can use it; the request waits.
    assert len(_waiting(db)) == 1
    calls = email_on.connections
    _worker()
    assert email_on.connections == calls  # not before the wait is over
    del email_on.answers["AUTH"]
    _later(db, timedelta(minutes=2))
    _worker()
    assert email_on.taken[-1].recipient == EMAIL
    assert _reset(ApiClient(ip="198.51.100.75"), _token(email_on, "reset-password")).is_success
    db.rollback()
    states = db.execute(
        select(cast(EmailLink.purpose, Text), EmailLink.revoked_at.is_not(None)).order_by(
            EmailLink.id
        )
    ).all()
    assert [tuple(row) for row in states] == [("confirm", False), ("reset", True), ("reset", False)]


def test_during_the_wait_the_mail_server_is_not_called_for_anyone(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    email_on.answers["AUTH"] = "454 4.7.0 Temporary authentication failure"
    _registered()
    _worker()
    assert email_on.connections == 1
    _registered("second@example.com", ip="203.0.113.74")
    _worker()
    assert email_on.connections == 1
    assert len(_waiting(db)) == 2
    # Both get their links when it is over, and no one has to ask again.
    del email_on.answers["AUTH"]
    _later(db, timedelta(minutes=2))
    _worker()
    assert {taken.recipient for taken in email_on.taken} == {EMAIL, "second@example.com"}
    assert _waiting(db) == []


def _ask_for(standin: SmtpStandIn, purpose: str) -> int:
    """Someone asks for a link; returns how many emails had gone out before."""
    if purpose == "reset":
        _confirmed(standin)
        assert _ask(ApiClient(ip="198.51.100.76")).status_code == 202
    else:
        _registered()
    return len(standin.taken)


@pytest.mark.parametrize("too_late", [False, True])
@pytest.mark.parametrize(("purpose", "minutes"), [("reset", 15), ("confirm", 6 * 60)])
def test_a_request_nobody_waits_for_any_more_is_given_up(
    email_on: SmtpStandIn, db: DbSession, purpose: str, minutes: int, too_late: bool
) -> None:
    """The worker was away: a link that comes hours after it was asked for only
    makes someone wonder who asked (P-122-11)."""
    sent = _ask_for(email_on, purpose)
    half_a_minute = timedelta(seconds=30)
    _later(db, timedelta(minutes=minutes) + (half_a_minute if too_late else -half_a_minute))
    _worker()
    assert len(email_on.taken) == (sent if too_late else sent + 1)
    assert _waiting(db) == []


@pytest.mark.parametrize(
    ("purpose", "step", "tries"),
    [
        ("reset", 1, [0, 1, 3, 7]),
        ("confirm", 5, [0, 5, 10, 15, 25, *range(45, 6 * 60, 30)]),
    ],
)
def test_so_is_one_that_was_put_off_while_the_mail_server_was_away(
    email_on: SmtpStandIn, db: DbSession, purpose: str, step: int, tries: list[int]
) -> None:
    """It is tried less and less often, and then no more. With the last try it
    is over at once: nothing is left waiting for a time that comes too late."""
    sent = _ask_for(email_on, purpose)
    email_on.answers["CONNECT"] = "421 4.3.0 down for a while"
    at: list[int] = []
    over: list[int] = []
    for minute in range(0, tries[-1] + 60, step):
        before = email_on.connections
        _worker()
        if email_on.connections > before:
            at.append(minute)
        if _waiting(db) == []:
            over.append(minute)
        _later(db, timedelta(minutes=step))
    assert at == tries
    assert over[0] == tries[-1]
    # The mail server is back: nobody gets a link they stopped waiting for.
    del email_on.answers["CONNECT"]
    _worker()
    assert len(email_on.taken) == sent


def test_a_wrong_app_password_is_said_to_everyone_alike(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    _confirmed(email_on)
    email_on.password = "the mailbox got a new one"
    assert _ask(ApiClient(ip="198.51.100.77")).status_code == 202
    _worker()
    for number, address in enumerate((EMAIL, "nobody@example.com")):
        told = _ask(ApiClient(ip=f"198.51.{105 + number}.77"), address)
        assert (told.status_code, error_code(told)) == (503, "email_unavailable_now")
    # For as long as MarkX waits: ten minutes for a password that is refused.
    _later(db, timedelta(minutes=9, seconds=30))
    told = _ask(ApiClient(ip="198.51.107.77"))
    assert (told.status_code, error_code(told)) == (503, "email_unavailable_now")
    # Whoever asks after that is the next try, and gets the link if it goes well.
    _later(db, timedelta(seconds=31))
    email_on.password = TEST_MAILBOX_PASSWORD
    assert _ask(ApiClient(ip="198.51.108.77")).status_code == 202
    _worker()
    assert _reset(ApiClient(), _token(email_on, "reset-password")).status_code == 200


def test_nobody_is_sent_away_for_a_wait_of_a_few_minutes(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    """The waits after trouble are 1, 2, 4 and then 8 minutes. In the short ones
    the link is promised, for the worker soon tries again; in the long one
    people are told, from its first minute to its last (P-122-11)."""
    _confirmed(email_on)
    email_on.answers["CONNECT"] = "421 4.3.0 busy"
    assert _ask(ApiClient(ip="198.51.100.81")).status_code == 202
    told: list[int] = []
    for minute in range(16):  # tried at minute 0, 1, 3 and 7
        _worker()
        answer = _ask(ApiClient(ip=f"198.51.{180 + minute}.1"), f"nobody{minute}@example.com")
        assert answer.status_code in (202, 503)
        if answer.status_code == 503:
            told.append(minute)
        _later(db, timedelta(minutes=1))
    assert told == list(range(7, 15))


def test_an_email_that_may_have_gone_out_is_not_sent_twice(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    _confirmed(email_on)
    email_on.answers["MESSAGE"] = smtp.HANG_UP
    assert _ask(ApiClient(ip="198.51.100.78")).status_code == 202
    _worker()
    db.rollback()
    record = db.scalar(select(EmailRecord).order_by(EmailRecord.id.desc()).limit(1))
    assert record is not None
    assert (record.status, record.error_code) == ("unknown", "email_deferred")
    assert _waiting(db) == []
    # Should it have arrived after all, its link works.
    link = db.scalar(select(EmailLink).where(EmailLink.purpose == "reset"))
    assert link is not None
    assert (link.used_at, link.revoked_at) == (None, None)


def test_an_address_the_mail_server_refuses_holds_up_nobody_else(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    _registered("refused@example.com", ip="203.0.113.46")
    email_on.answers["RCPT"] = "550 5.1.1 no such user"
    _worker()
    assert _waiting(db) == []  # the same answer next time: not tried again
    del email_on.answers["RCPT"]
    _registered("sara@example.com", ip="203.0.113.47")
    _worker()
    assert email_on.taken[-1].recipient == "sara@example.com"


@pytest.mark.parametrize(
    "odd_answers",
    [
        {"RCPT": smtp.SAY_NOTHING},
        {"RCPT": "421 4.7.0 try again later"},
        {"RCPT": smtp.HANG_UP},
        {"DATA": "451 4.3.0 not now"},
        {"MESSAGE": "452 4.2.2 over quota"},
    ],
)
def test_trouble_with_one_address_holds_up_nobody_else(
    email_on: SmtpStandIn, db: DbSession, odd_answers: dict[str, str]
) -> None:
    """Strangers choose the addresses: none of them may stop everyone's email."""
    sending.get_config().email_timeout_seconds = 0.4  # the test's own copy (`email_on`)
    _confirmed(email_on)
    email_on.answers_for["odd@slow.example"] = odd_answers
    for number in range(3):
        _registered(f"person{number}@example.com", ip=f"203.0.113.{120 + number}")
        if number == 0:
            _registered("odd@slow.example", ip="203.0.113.130")
    assert _ask(ApiClient(ip="198.51.100.79")).status_code == 202
    _worker()
    assert sorted(taken.recipient for taken in email_on.taken[1:]) == [
        EMAIL, "person0@example.com", "person1@example.com", "person2@example.com",
    ]  # fmt: skip
    # Nobody is told that MarkX cannot send email, and only that one waits.
    assert sending.pause(db, datetime.now(UTC)) is None
    assert _ask(ApiClient(ip="198.51.101.79")).status_code == 202
    waiting = [ask for ask in _waiting(db) if ask["purpose"] == "confirm"]
    assert [ask["deferred"] for ask in waiting] == [1]


def test_an_address_no_email_can_be_written_to_holds_up_nobody_else(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    """Such an account can still be there from before: one of them stopped
    everyone's email for six hours."""
    _registered("odd@example.com")
    db.execute(
        update(User)
        .where(User.email == "odd@example.com")
        .values(email="=?utf-8?q?a?=@example.com")
    )
    db.commit()
    _registered("sara@example.com", ip="203.0.113.47")
    _worker()
    assert [taken.recipient for taken in email_on.taken] == ["sara@example.com"]
    assert sending.pause(db, datetime.now(UTC)) is None
    assert _waiting(db) == []  # the same next time: not tried again
    assert db.scalars(
        select(EmailRecord.error_code).where(EmailRecord.status == "failed")
    ).all() == ["message_invalid"]


@pytest.mark.parametrize(
    ("purpose", "tries"), [("confirm", [0, 5, 20, 65, 185]), ("reset", [0, 5])]
)
def test_an_address_the_server_cannot_take_now_is_tried_a_few_times_only(
    email_on: SmtpStandIn, db: DbSession, purpose: str, tries: list[int]
) -> None:
    """Each try signs in to the mailbox. Every minute for hours would look like
    an attack to the provider, and end everyone's email."""
    if purpose == "reset":
        _confirmed(email_on)
        assert _ask(ApiClient(ip="198.51.100.80")).status_code == 202
    else:
        _registered()
    email_on.answers["RCPT"] = "450 4.2.1 receiving mail too quickly"
    at: list[int] = []
    for minute in range(0, 7 * 60, 5):
        before = email_on.connections
        _worker()
        if email_on.connections > before:
            assert email_on.connections == before + 1
            at.append(minute)
        _later(db, timedelta(minutes=5))
    assert at == tries
    assert _waiting(db) == []


def test_a_worker_told_to_stop_finishes_the_email_in_hand_and_leaves(
    email_on: SmtpStandIn, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An email takes a while; a release gives the worker a minute to leave, and
    what is cut off in the middle might be sent a second time."""
    for number in range(4):
        _registered(f"person{number}@example.com", ip=f"203.0.113.{140 + number}")
    stop = threading.Event()
    keep = email_on.keep

    def then_stop(taken: smtp.Taken) -> None:
        keep(taken)
        stop.set()

    monkeypatch.setattr(email_on, "keep", then_stop)
    runner.run_forever(stop)
    assert len(email_on.taken) == 1
    assert len(_waiting(db)) == 3  # for the next worker


def test_emails_that_take_long_hold_up_neither_the_rest_nor_the_worker(
    email_on: SmtpStandIn, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A mail server that lets MarkX in and then says nothing: after a minute
    with it the other emails stay for the next pass, so that everything else
    goes out and the worker shows in time that it is alive (found in the
    second review)."""
    longest = outbox.EMAIL_SECONDS_PER_PASS + 2 * get_config().email_timeout_seconds
    assert longest < runner.HEARTBEAT_STALE_AFTER_SECONDS / 2
    for number in range(5):
        _registered(f"person{number}@example.com", ip=f"203.0.113.{140 + number}")
    notifications.enqueue(db, "something.else", {})
    db.commit()
    done: list[str] = []

    # A clock of the test's own: how fast this machine is decides nothing.
    clock = [1000.0]
    monkeypatch.setattr(outbox.time, "monotonic", lambda: clock[0])

    def slow(_: DbSession, row: Outbox) -> None:
        clock[0] += outbox.EMAIL_SECONDS_PER_PASS * 0.6
        done.append("email")

    handlers = {
        email_links.TOPIC_LINK: slow,
        "something.else": lambda *_: done.append("the rest"),
    }
    assert drain(handlers=handlers).handled == 3
    assert done == ["email", "email", "the rest"]
    assert drain(handlers=handlers).handled == 2
    assert drain(handlers=handlers).handled == 1
    assert done.count("email") == 5
    assert _waiting(db) == []


def test_a_single_run_still_sends_everything_that_waits(
    email_on: SmtpStandIn, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`python -m markx.worker --once` leaves nothing behind (D-082)."""
    monkeypatch.setattr(outbox, "EMAIL_SECONDS_PER_PASS", 0.0)
    for number in range(3):
        _registered(f"person{number}@example.com", ip=f"203.0.113.{140 + number}")
    assert drain(limit=None).handled == 3
    assert len(email_on.taken) == 3


# == 6. keeping and forgetting ==========================================================================


def test_old_records_and_links_are_deleted(email_on: SmtpStandIn, db: DbSession) -> None:
    _registered()
    _worker()
    now = datetime.now(UTC)
    assert retention.prune(db, now + timedelta(days=29)) >= 0
    assert (_count(db, EmailRecord), _count(db, EmailLink)) == (1, 1)
    retention.prune(db, now + timedelta(days=31))
    db.commit()
    assert (_count(db, EmailRecord), _count(db, EmailLink)) == (0, 1)
    retention.prune(db, now + timedelta(days=36))
    db.commit()
    assert _count(db, EmailLink) == 0
    entries = _audits(db, "retention.prune")
    assert sum((e.after or {})["email_messages"] for e in entries) == 1
    assert sum((e.after or {})["email_links"] for e in entries) == 1
    # Kept longer than the longest wait before Telegram can be connected.
    longest = settings_store.SETTINGS["auth.email_reset_telegram_block_days"].maximum
    assert longest is not None
    assert timedelta(days=longest) < retention.EMAIL_LINKS_KEPT


@pytest.mark.parametrize(
    ("table", "change", "rule"),
    [
        ("email_links", "purpose = 'other'", "purpose_allowed"),
        ("email_links", "token_hash = 'short'", "token_hash_length"),
        ("email_links", "email_ref = 'short'", "email_ref_is_a_keyed_hash"),
        ("email_links", "expires_at = created_at", "expires_after_creation"),
        ("email_links", "used_at = now(), revoked_at = now()", "used_or_revoked"),
        ("email_messages", "purpose = 'other'", "purpose_allowed"),
        ("email_messages", "status = 'other'", "status_allowed"),
        ("email_messages", "email_ref = 'short'", "email_ref_is_a_keyed_hash"),
        ("email_messages", "user_id = null", "a_test_has_no_account"),
        ("email_messages", "purpose = 'test'", "a_test_has_no_account"),
        ("email_messages", "status = 'failed'", "failure_has_an_error_code"),
        ("email_messages", "error_code = 'timeout'", "failure_has_an_error_code"),
        (
            "email_messages",
            "status = 'failed', error_code = repeat('x', 65)",
            "error_code_length",
        ),
        ("email_messages", "completed_at = null", "completed_once_answered"),
        ("email_messages", "status = 'pending'", "completed_once_answered"),
    ],
)
def test_the_database_itself_keeps_the_rules_of_both_tables(
    email_on: SmtpStandIn, db: DbSession, table: str, change: str, rule: str
) -> None:
    _registered()
    _worker()
    with pytest.raises(IntegrityError, match=f'"ck_{table}_{rule}"'):
        db.execute(text(f"update {table} set {change}"))
    db.rollback()
    db.execute(text(f"update {table} set created_at = created_at"))  # the row itself is good


def test_no_log_line_ever_holds_a_link_an_address_or_a_password(
    email_on: SmtpStandIn, db: DbSession, caplog: pytest.LogCaptureFixture
) -> None:
    """The whole way, at the most talkative level: an account is made and its
    address confirmed, a password forgotten and chosen anew, the mail server
    refuses once, and links are used that are none any more."""
    caplog.set_level(logging.DEBUG)
    owner = _confirmed(email_on)
    email_on.answers["AUTH"] = f"535 5.7.8 <{TEST_MAILBOX}> is not known here"
    assert _ask(ApiClient(ip="198.51.100.82")).status_code == 202
    _worker()
    del email_on.answers["AUTH"]
    _later(db, timedelta(minutes=11))
    _worker()
    token = _token(email_on, "reset-password")
    looked_at = {"token": token}
    assert owner.post("/auth/email/reset/check", json=looked_at).status_code == 200
    assert _reset(owner, token, "kurz-7!").status_code == 422
    assert _reset(owner, token).status_code == 200
    assert _reset(owner, token).status_code == 400
    assert owner.post("/auth/email/reset/check", json=looked_at).status_code == 400
    assert _confirm(owner, _token(email_on, "confirm-email", 0)).status_code == 200  # as it was
    wrong = "5a" * 32
    assert _confirm(owner, wrong).status_code == 400
    lines = [f"{record.getMessage()} {vars(record)}" for record in caplog.records]
    assert any("email not sent" in line for line in lines)  # it does listen
    everything = caplog.text + "\n".join(lines)
    secrets = [EMAIL, PASSWORD, NEW_PASSWORD, "kurz-7!", TEST_MAILBOX, TEST_MAILBOX_PASSWORD]
    secrets += [_token(email_on, "confirm-email", 0), token, wrong, "is not known here"]
    secrets += ["never asks for your password"]  # from the text of every email
    for secret in secrets:
        assert secret not in everything, f"{secret[:6]}…"


def test_the_new_routes_keep_the_request_forgery_checks(email_on: SmtpStandIn) -> None:
    owner = _registered()
    bare = ApiClient(ip="192.0.2.61", send_client_header=False)
    for path, body in (
        ("/auth/email/forgot", {"email": EMAIL}),
        ("/auth/email/reset", {"token": "0" * 64, "new_password": NEW_PASSWORD}),
        ("/auth/email/reset/check", {"token": "0" * 64}),
    ):
        answer = bare.post(path, json=body)
        assert (answer.status_code, error_code(answer)) == (403, "csrf_header_missing"), path
    owner.send_csrf = False
    for path, body in (
        ("/me/email/confirmation", {}),
        ("/me/email/confirm", {"token": "0" * 64}),
    ):
        answer = owner.post(path, json=body)
        assert error_code(answer) == "csrf_token_invalid", path


def test_a_request_for_a_deleted_account_is_dropped(email_on: SmtpStandIn, db: DbSession) -> None:
    db.add(
        Outbox(
            id=uuid.uuid4(),
            topic=email_links.TOPIC_LINK,
            payload={
                "purpose": "reset",
                "user_id": str(uuid.uuid4()),
                "language": "en",
                "asked_at": datetime.now(UTC).isoformat(),
            },
        )
    )
    db.commit()
    _worker()
    assert _waiting(db) == []
    assert email_on.connections == 0


def test_staff_who_made_a_staff_member_of_the_account_see_nothing_new(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    """The staff's own phone account can have an address and confirm it."""
    make_staff(db, SUPPORT, StaffRole.SUPPORT)
    own = ApiClient(ip="203.0.113.48")
    own.sign_in(SUPPORT)
    added = own.post("/me/email", json={"email": "support@example.com", "password": PASSWORD})
    assert added.status_code == 200, added.text
    _worker()
    assert _confirm(own, _token(email_on, "confirm-email")).json()["email_confirmed"] is True

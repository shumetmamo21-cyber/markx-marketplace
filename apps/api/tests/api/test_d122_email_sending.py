"""Sending email (D-122): the server's four settings, the conversation with
the mail server, the delivery records and the total for 24 hours, the words,
the operator's test email and the monitoring.

The mail server is `tests/standins/smtp.py`, over a real, encrypted
connection with a certificate that is checked. Nothing here can reach a real
mail server or a real person, and the addresses are examples.

Each test fails on the code before D-122: MarkX could not send email.
"""

from __future__ import annotations

import json
import logging
import re
import smtplib
import socket
import ssl
import time
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session as DbSession

from markx.accounts import email_links
from markx.accounts.models import EmailLinkPurpose
from markx.core import settings_store
from markx.core.brand import BRAND, BRAND_AM
from markx.core.config import Config
from markx.core.db import session_scope
from markx.core.errors import ValidationFailed
from markx.core.ids import uuid7
from markx.core.settings_am import DESCRIPTIONS_AM
from markx.notifications import email, email_texts
from markx.notifications.email import EmailErrorCode as Code
from markx.notifications.email import EmailSendError, OutgoingEmail, SmtpEmailSender
from markx.notifications.models import EmailPurpose, EmailRecord, EmailStatus
from markx.ops import checks, email_test, retention
from tests.api.test_d119_email_sign_in import _registered, _user
from tests.conftest import TEST_MAILBOX, TEST_MAILBOX_PASSWORD
from tests.deployment.test_production_config import production, refusal
from tests.standins import smtp
from tests.standins.smtp import SmtpStandIn

ADDRESS = TEST_MAILBOX
PASSWORD = TEST_MAILBOX_PASSWORD
TO = "abebe@example.com"
AMHARIC = "አዲስ የይለፍ ቃል ይምረጡ"
EMAIL = OutgoingEmail(
    to=TO, subject=f"{BRAND}: test / {AMHARIC}", text=f".first line\n{AMHARIC}\n", html="<p>.x</p>"
)


def _set(db: DbSession, key: str, value: Any) -> None:
    settings_store.set_setting(db, key, value)
    db.commit()


@pytest.fixture
def trusting(mail_certificate: tuple[Path, Path]) -> ssl.SSLContext:
    """What a server has when the mail server's certificate is a good one."""
    return ssl.create_default_context(cafile=str(mail_certificate[0]))


def _sender(standin: SmtpStandIn, tls: ssl.SSLContext | None, **changes: Any) -> SmtpEmailSender:
    options: dict[str, Any] = {
        "address": ADDRESS,
        "server": "localhost",
        "port": standin.port,
        "password": PASSWORD,
        "timeout_seconds": 5.0,
        "our_name": "markx.example",
        "tls": tls,
    }
    return SmtpEmailSender(**{**options, **changes})


def _fails(sender: SmtpEmailSender, message: OutgoingEmail = EMAIL) -> EmailSendError:
    with pytest.raises(EmailSendError) as caught:
        sender.send(message, reference="r-1")
    return caught.value


# -- 1. the settings: only from the server, and off until all four are there -----------------


def test_email_is_off_until_all_four_settings_are_there() -> None:
    """Nothing is written in the code: no address, server, port or password."""
    names = ["email_address", "email_smtp_server", "email_smtp_port", "email_smtp_password"]
    assert [Config.model_fields[name].default for name in names] == [None] * 4
    nothing = Config(**production())
    assert not nothing.email_on
    assert not any("email" in warning for warning in nothing.startup_warnings())
    # An empty line in the settings file is a setting that is not there.
    empty = Config(**production(**dict.fromkeys(names, " ")))
    assert len(empty.email_settings_missing) == 4
    values = {
        "email_address": ADDRESS,
        "email_smtp_server": "smtp.mail.example",
        "email_smtp_port": "587",
        "email_smtp_password": PASSWORD,
    }
    for name in names:
        some = Config(**production(**{k: value for k, value in values.items() if k != name}))
        assert not some.email_on, name
        assert some.email_settings_missing == [f"MARKX_{name.upper()}"]
        # A real server says at its start which one is missing, and no value.
        (warning,) = [w for w in some.startup_warnings() if "email is OFF" in w]
        assert f"MARKX_{name.upper()}" in warning
        assert PASSWORD not in warning
        assert ADDRESS not in warning
    everything = Config(**production(**values))
    assert everything.email_on
    assert everything.email_smtp_port == 587
    assert not any("email" in warning for warning in everything.startup_warnings())
    assert PASSWORD not in repr(everything)


@pytest.mark.parametrize(
    ("given", "used"),
    [
        ("abcd efgh ijkl mnop", "abcdefghijklmnop"),  # as a mail provider shows it
        ("abcdefghijklmnop", "abcdefghijklmnop"),
        ("  abcd efgh ijkl mnop \n", "abcdefghijklmnop"),
        ("abcd\u00a0efgh\u00a0ijkl\u00a0mnop", "abcdefghijklmnop"),  # copied from a web page
        ("abcd\u202fefgh \u200bijkl\tmnop\u00a0", "abcdefghijklmnop"),
        ("four words of mine", "four words of mine"),  # another kind of password, as it is
    ],
)
def test_an_app_password_works_with_or_without_the_spaces_it_is_shown_with(
    given: str, used: str
) -> None:
    password = Config(email_smtp_password=given).email_smtp_password
    assert password is not None
    assert password.get_secret_value() == used


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("email_address", f"{BRAND} <markx-test@mail.example>"),
        ("email_address", "markx-test@mail.example, other@mail.example"),
        ("email_address", "markx-test@mail.example\nBcc: other@mail.example"),
        ("email_address", "markx-test"),
        ("email_address", "=?utf-8?q?markx?=@mail.example"),
        ("email_smtp_server", "https://smtp.mail.example"),
        ("email_smtp_server", "smtp.mail.example:587"),
        ("email_smtp_port", "0"),
        ("email_smtp_port", "70000"),
        ("email_smtp_port", "five"),
        ("email_smtp_password", "ይለፍ-ቃል-ቃል"),
    ],
)
def test_a_setting_that_cannot_be_right_stops_the_server_and_says_which(
    setting: str, value: str
) -> None:
    with pytest.raises(ValidationError) as caught:
        Config(**{setting: value})
    assert f"MARKX_{setting.upper()}" in str(caught.value)
    if setting == "email_smtp_password":
        assert value not in str(caught.value)


def test_a_real_server_only_sends_through_a_real_mail_server_encrypted() -> None:
    good = {
        "email_address": ADDRESS,
        "email_smtp_server": "smtp.mail.example",
        "email_smtp_password": PASSWORD,
    }
    for port in (465, 587):
        assert Config(**production(**good, email_smtp_port=port)).email_on
    # Port 25 is for mail servers among themselves, and 2587 is a laptop's.
    for port in (25, 2587):
        assert "MARKX_EMAIL_SMTP_PORT must be 587 or 465" in refusal(**good, email_smtp_port=port)
    for server in ("localhost", "127.0.0.1", "mail.localhost"):
        text = refusal(**{**good, "email_smtp_server": server}, email_smtp_port=587)
        assert "MARKX_EMAIL_SMTP_SERVER" in text, server
    text = refusal(**{**good, "email_smtp_password": "change-me"}, email_smtp_port=587)
    assert "MARKX_EMAIL_SMTP_PASSWORD must be the real app password" in text
    # And a real server starts without any of them, as it did before D-122.
    assert not Config(**production()).email_on


# -- 2. the conversation with the mail server -------------------------------------------------


def test_an_email_arrives_over_an_encrypted_signed_in_connection(
    mail_server: SmtpStandIn, trusting: ssl.SSLContext
) -> None:
    _sender(mail_server, trusting).send(EMAIL, reference="r-1")
    (taken,) = mail_server.taken
    assert (taken.sender, taken.recipient) == (ADDRESS, TO)
    message = taken.message
    assert str(message["From"]) == f"{BRAND} <{ADDRESS}>"
    assert str(message["To"]) == TO
    assert str(message["Subject"]) == EMAIL.subject  # Amharic letters included
    assert message["Auto-Submitted"] == "auto-generated"
    assert message["Date"] is not None
    assert str(message["Message-ID"]).endswith("@mail.example>")
    assert taken.part("plain").splitlines() == EMAIL.text.splitlines()
    assert taken.part("html").strip() == EMAIL.html
    # Nothing but "hello" and "let us encrypt" before the encryption.
    assert mail_server.commands == [
        "EHLO markx.example", "STARTTLS", "EHLO markx.example", "AUTH PLAIN",
        "MAIL", "RCPT", "DATA", "QUIT",
    ]  # fmt: skip


def test_port_465_is_encrypted_from_the_first_byte(
    mail_server: SmtpStandIn,
    trusting: ssl.SSLContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert email.IMPLICIT_TLS_PORT == 465
    mail_server.implicit_tls = True
    monkeypatch.setattr(email, "IMPLICIT_TLS_PORT", mail_server.port)
    _sender(mail_server, trusting).send(EMAIL, reference="r-1")
    assert len(mail_server.taken) == 1
    assert "STARTTLS" not in mail_server.commands


def test_a_line_that_starts_with_a_dot_stays_as_it_is(
    mail_server: SmtpStandIn,
    trusting: ssl.SSLContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A lone dot ends an email in SMTP; one inside the text must not."""
    raw = b"Subject: dots\r\n\r\n.\r\n..two\r\nlast"
    monkeypatch.setattr(email, "build_message", lambda *_args, **_kwargs: raw)
    _sender(mail_server, trusting).send(EMAIL, reference="r-1")
    assert mail_server.taken[0].raw == raw + b"\r\n"


def test_only_the_greeting_is_said_to_a_server_that_does_not_encrypt(
    mail_server: SmtpStandIn, trusting: ssl.SSLContext
) -> None:
    """The greeting is the site's own name, as a server must be asked with
    whether it encrypts at all. Never the mailbox, the password or an address."""
    mail_server.offer_starttls = False
    failure = _fails(_sender(mail_server, trusting))
    assert (failure.code, failure.status) == (Code.TLS_FAILED, EmailStatus.FAILED)
    assert mail_server.taken == []
    assert mail_server.commands == ["EHLO markx.example"]


@pytest.mark.parametrize("offers_and_refuses", [False, True])
def test_a_server_that_takes_everything_in_the_clear_is_told_nothing_either(
    mail_server: SmtpStandIn, trusting: ssl.SSLContext, offers_and_refuses: bool
) -> None:
    """Someone on the way can take the offer to encrypt out of the server's
    answer. MarkX then stops: it never signs in or sends in the clear, however
    willing the server is (found in review: no test noticed that)."""
    mail_server.takes_all_in_the_clear = True
    mail_server.offer_starttls = offers_and_refuses
    if offers_and_refuses:
        mail_server.answers["STARTTLS"] = "454 4.7.0 not now"
    failure = _fails(_sender(mail_server, trusting))
    said = Code.PROVIDER_UNAVAILABLE if offers_and_refuses else Code.TLS_FAILED
    assert (failure.code, failure.status) == (said, EmailStatus.FAILED)
    assert mail_server.taken == []
    heard = ["EHLO markx.example", "STARTTLS"]
    assert mail_server.commands == (heard if offers_and_refuses else heard[:1])
    # It would have taken it: a careless program gets everything through.
    with smtplib.SMTP("localhost", mail_server.port, timeout=5) as careless:
        careless.login(ADDRESS, PASSWORD)
        careless.sendmail(ADDRESS, [TO], b"Subject: x\r\n\r\nx\r\n")
    assert len(mail_server.taken) == 1


def test_only_the_greeting_is_said_to_a_server_that_is_not_the_one_it_should_be(
    mail_server: SmtpStandIn, tmp_path: Path
) -> None:
    # Its certificate is signed by nobody the system trusts ...
    assert _fails(_sender(mail_server, None)).code == Code.TLS_FAILED
    # ... or is a good one for another name.
    other = smtp.make_certificate(tmp_path, "other.example")
    elsewhere = SmtpStandIn(ADDRESS, PASSWORD, *other)
    elsewhere.start()
    try:
        trusts_other = ssl.create_default_context(cafile=str(other[0]))
        assert _fails(_sender(elsewhere, trusts_other)).code == Code.TLS_FAILED
    finally:
        elsewhere.stop()
    for standin in (mail_server, elsewhere):
        assert standin.taken == []
        assert standin.commands == ["EHLO markx.example", "STARTTLS"]


@pytest.mark.parametrize(
    ("answers", "code", "status"),
    [
        # What the mail provider's own pages say it answers.
        ({"AUTH": "535 5.7.8 Username and Password not accepted"}, Code.AUTH_FAILED, "failed"),
        ({"AUTH": "534 5.7.9 Application-specific password required"}, Code.AUTH_FAILED, "failed"),
        ({"AUTH": "454 4.7.0 Too many login attempts"}, Code.PROVIDER_UNAVAILABLE, "failed"),
        ({"MAIL": "553 5.7.1 not your address"}, Code.AUTH_FAILED, "failed"),
        ({"MAIL": "421 4.7.0 try again later"}, Code.PROVIDER_UNAVAILABLE, "failed"),
        ({"CONNECT": "421 4.3.0 busy"}, Code.PROVIDER_UNAVAILABLE, "failed"),
        ({"STARTTLS": "454 4.7.0 not now"}, Code.PROVIDER_UNAVAILABLE, "failed"),
        ({"CONNECT": smtp.HANG_UP}, Code.CONNECTION_FAILED, "failed"),
        ({"AUTH": smtp.HANG_UP}, Code.CONNECTION_FAILED, "failed"),
        ({"MAIL": smtp.HANG_UP}, Code.CONNECTION_FAILED, "failed"),
        # Once an address was named, whatever is said is about that one email ...
        ({"RCPT": "550 5.1.1 no such user"}, Code.RECIPIENT_REFUSED, "failed"),
        ({"RCPT": "450 4.2.1 receiving mail too quickly"}, Code.EMAIL_DEFERRED, "failed"),
        ({"RCPT": "421 4.7.0 try again later"}, Code.EMAIL_DEFERRED, "failed"),
        ({"RCPT": smtp.HANG_UP}, Code.EMAIL_DEFERRED, "failed"),
        ({"DATA": "250 2.0.0 what?"}, Code.EMAIL_DEFERRED, "failed"),
        ({"MESSAGE": "552 5.2.3 too large"}, Code.MESSAGE_REFUSED, "failed"),
        ({"MESSAGE": "421 4.7.0 try again later"}, Code.EMAIL_DEFERRED, "failed"),
        ({"MESSAGE": "452 4.2.2 over quota"}, Code.EMAIL_DEFERRED, "failed"),
        # ... but for the mailbox's own limit, said first in the answer: further
        # on it may be part of an address the server repeats.
        ({"RCPT": "550 5.4.5 Daily user sending limit exceeded"}, Code.RATE_LIMITED, "failed"),
        ({"DATA": "550 5.4.5 Daily user sending limit exceeded"}, Code.RATE_LIMITED, "failed"),
        ({"RCPT": "550 <5.4.5@example.com>: unknown"}, Code.RECIPIENT_REFUSED, "failed"),
        # No yes and no no once the server had the email: nobody can say.
        ({"MESSAGE": smtp.HANG_UP}, Code.EMAIL_DEFERRED, "unknown"),
        ({"MESSAGE": "354 go on"}, Code.EMAIL_DEFERRED, "unknown"),
        ({"MESSAGE": "thank you"}, Code.EMAIL_DEFERRED, "unknown"),
    ],
)
def test_every_refusal_gets_its_own_plain_reason(
    mail_server: SmtpStandIn,
    trusting: ssl.SSLContext,
    answers: dict[str, str],
    code: Code,
    status: str,
) -> None:
    mail_server.answers.update(answers)
    failure = _fails(_sender(mail_server, trusting))
    assert (failure.code, failure.status.value) == (code, status)
    assert str(failure) == code.value  # never the server's words
    assert mail_server.taken == []


def test_any_yes_after_the_email_was_handed_over_means_it_was_taken(
    mail_server: SmtpStandIn, trusting: ssl.SSLContext
) -> None:
    """RFC 5321, 4.2: the first digit decides. Taking a yes for a no would send
    the person a second email and end the link in the first."""
    mail_server.answers["MESSAGE"] = "251 2.0.0 accepted, will forward"
    _sender(mail_server, trusting).send(EMAIL, reference="r-1")


@pytest.mark.parametrize("then_hangs_up", [False, True])
@pytest.mark.parametrize("ways", ["LOGIN PLAIN", "PLAIN", "LOGIN", "LOGIN PLAIN XOAUTH2"])
def test_a_wrong_password_is_offered_once_and_told_apart_from_everything_else(
    mail_server: SmtpStandIn, trusting: ssl.SSLContext, ways: str, then_hangs_up: bool
) -> None:
    mail_server.sign_in_ways = ways
    if then_hangs_up:
        mail_server.hang_up_after = {"AUTH"}
    failure = _fails(_sender(mail_server, trusting, password="wrongwrongwrongw"))
    assert (failure.code, failure.smtp_code, failure.enhanced_code) == (
        Code.AUTH_FAILED, 535, "5.7.8",
    )  # fmt: skip
    way = "PLAIN" if "PLAIN" in ways else "LOGIN"
    assert [c for c in mail_server.commands if c.startswith("AUTH")] == [f"AUTH {way}"]
    # The right one signs in, in the same way.
    mail_server.hang_up_after = set()
    _sender(mail_server, trusting).send(EMAIL, reference="r-2")
    assert len(mail_server.taken) == 1


@pytest.mark.parametrize("ways", ["", "XOAUTH2 OAUTHBEARER"])
def test_a_server_that_takes_no_password_is_told_apart_too(
    mail_server: SmtpStandIn, trusting: ssl.SSLContext, ways: str
) -> None:
    mail_server.sign_in_ways = ways
    failure = _fails(_sender(mail_server, trusting))
    assert (failure.code, failure.status) == (Code.SIGN_IN_NOT_OFFERED, EmailStatus.FAILED)
    assert not {"AUTH PLAIN", "AUTH LOGIN", "MAIL"} & set(mail_server.commands)


def test_an_address_no_email_can_be_written_to_is_about_that_address_alone(
    mail_server: SmtpStandIn, trusting: ssl.SSLContext
) -> None:
    """In an email's header "=?" begins encoded text (RFC 2047), so Python can
    write no header to such an address. A stranger chooses it: it must never
    look like trouble with the mail server, which would stop everyone's email."""
    odd = OutgoingEmail(to="=?utf-8?q?a?=@example.com", subject="x", text="x", html="<p>x</p>")
    failure = _fails(_sender(mail_server, trusting), odd)
    assert (failure.code, failure.status) == (Code.MESSAGE_INVALID, EmailStatus.FAILED)
    assert mail_server.connections == 0
    # What is about one email, or one address, never stops the others.
    about_one_email = {
        Code.RECIPIENT_REFUSED, Code.MESSAGE_REFUSED, Code.EMAIL_DEFERRED, Code.MESSAGE_INVALID,
    }  # fmt: skip
    assert set(Code) - about_one_email == email.TROUBLE


@pytest.mark.parametrize(
    ("step", "code", "status"),
    [
        ("CONNECT", Code.TIMEOUT, "failed"),
        ("AUTH", Code.TIMEOUT, "failed"),
        ("RCPT", Code.EMAIL_DEFERRED, "failed"),
        ("MESSAGE", Code.EMAIL_DEFERRED, "unknown"),
    ],
)
def test_a_server_that_says_nothing_never_keeps_the_worker_waiting(
    mail_server: SmtpStandIn, trusting: ssl.SSLContext, step: str, code: Code, status: str
) -> None:
    mail_server.answers[step] = smtp.SAY_NOTHING
    began = time.monotonic()
    failure = _fails(_sender(mail_server, trusting, timeout_seconds=0.6))
    assert (failure.code, failure.status.value) == (code, status)
    assert time.monotonic() - began < 4


@pytest.mark.parametrize("implicit_tls", [False, True])
def test_a_server_that_answers_letter_by_letter_gets_no_more_time(
    mail_server: SmtpStandIn,
    trusting: ssl.SSLContext,
    monkeypatch: pytest.MonkeyPatch,
    implicit_tls: bool,
) -> None:
    """One limit for the whole email: not one for every line, letter or step."""
    mail_server.seconds_per_letter = 0.04  # a greeting alone takes most of a second
    if implicit_tls:
        mail_server.implicit_tls = True
        monkeypatch.setattr(email, "IMPLICIT_TLS_PORT", mail_server.port)
    began = time.monotonic()
    failure = _fails(_sender(mail_server, trusting, timeout_seconds=1.2))
    assert (failure.code, failure.status) == (Code.TIMEOUT, EmailStatus.FAILED)
    assert 1.0 < time.monotonic() - began < 2.2


def test_a_server_name_with_many_silent_addresses_gets_no_more_time(
    trusting: ssl.SSLContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Silent:
        def __init__(self, *_: Any) -> None:
            self.seconds = 60.0

        def settimeout(self, seconds: float) -> None:
            self.seconds = seconds

        def connect(self, _: Any) -> None:
            time.sleep(self.seconds)
            raise TimeoutError

        def close(self) -> None:
            pass

    where = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.1", 587))
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_args, **_kwargs: [where] * 4)
    monkeypatch.setattr(socket, "socket", Silent)
    sender = SmtpEmailSender(
        address=ADDRESS, server="mail.example", port=587, password=PASSWORD,
        timeout_seconds=0.5, tls=trusting,
    )  # fmt: skip
    began = time.monotonic()
    failure = _fails(sender)
    assert (failure.code, failure.status) == (Code.TIMEOUT, EmailStatus.FAILED)
    assert time.monotonic() - began < 1.5


def test_a_mail_server_that_is_not_there(trusting: ssl.SSLContext) -> None:
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    sender = SmtpEmailSender(
        address=ADDRESS, server="localhost", port=port, password=PASSWORD,
        timeout_seconds=2, tls=trusting,
    )  # fmt: skip
    failure = _fails(sender)
    assert (failure.code, failure.status) == (Code.CONNECTION_FAILED, EmailStatus.FAILED)


@pytest.mark.parametrize(
    ("step", "code"),
    [
        ("CONNECT", Code.PROVIDER_UNAVAILABLE),
        ("EHLO", Code.PROVIDER_UNAVAILABLE),
        ("STARTTLS", Code.PROVIDER_UNAVAILABLE),
        ("AUTH", Code.AUTH_FAILED),
        ("MAIL", Code.AUTH_FAILED),
        ("RCPT", Code.RECIPIENT_REFUSED),
        ("DATA", Code.MESSAGE_REFUSED),
        ("MESSAGE", Code.MESSAGE_REFUSED),
    ],
)
def test_the_log_never_holds_an_address_a_password_or_the_servers_words(
    mail_server: SmtpStandIn,
    trusting: ssl.SSLContext,
    caplog: pytest.LogCaptureFixture,
    step: str,
    code: Code,
) -> None:
    """Wherever the server says no: its words may repeat any of them."""
    caplog.set_level(logging.DEBUG)
    words = f"550 5.1.1 <{TO}> from <{ADDRESS}> {PASSWORD}: no such user here"
    mail_server.answers[step] = words
    sender = _sender(mail_server, trusting)
    failure = _fails(sender)
    (record,) = [r for r in caplog.records if r.name == "markx.email"]
    assert (record.email_error, record.email_smtp_code) == (code.value, 550)  # type: ignore[attr-defined]
    everything = "\n".join(
        [caplog.text, repr(failure), repr(sender), *(str(vars(r)) for r in caplog.records)]
    )
    for secret in (TO, ADDRESS, PASSWORD, "no such user here"):
        assert secret not in everything, secret


def test_the_mail_server_is_told_the_sites_own_name() -> None:
    assert email._our_name("https://markx.example") == "markx.example"
    # Before the domain exists the site may be a bare address (RFC 5321, 4.1.3).
    assert email._our_name("https://203.0.113.7:8443") == "[203.0.113.7]"
    assert email._our_name("https://[2001:db8::7]") == "[IPv6:2001:db8::7]"


def test_a_silent_address_of_the_server_leaves_time_for_the_next_one(
    mail_server: SmtpStandIn, trusting: ssl.SSLContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Most mail servers have an IPv6 and an IPv4 address. Where the way to the
    first one swallows what is sent, the second one works (second review)."""
    connect, tried = socket.socket.connect, []

    def swallowed(self: socket.socket, where: Any) -> None:
        tried.append(where[0])
        if where[0] == "192.0.2.1":
            time.sleep(self.gettimeout() or 60)
            raise TimeoutError
        connect(self, where)

    places = [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, mail_server.port))
        for address in ("192.0.2.1", "127.0.0.1")
    ]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_args, **_kwargs: places)
    monkeypatch.setattr(socket.socket, "connect", swallowed)
    _sender(mail_server, trusting, timeout_seconds=3.0).send(EMAIL, reference="r-1")
    assert tried == ["192.0.2.1", "127.0.0.1"]
    assert len(mail_server.taken) == 1


# -- 3. the records and the total for 24 hours -------------------------------------------------


NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


def _record(
    db: DbSession,
    *,
    purpose: str = "test",
    user_id: Any = None,
    ago: timedelta = timedelta(minutes=1),
    error: Code | None = None,
    status: str | None = None,
    now: datetime = NOW,
    to: str = TO,
) -> None:
    outcome = status or ("failed" if error else "accepted")
    db.add(
        EmailRecord(
            id=uuid7(), purpose=purpose, user_id=user_id, email_ref=email.address_reference(to),
            status=outcome, error_code=error.value if error else None, created_at=now - ago,
            completed_at=None if outcome == "pending" else now - ago,
        )
    )  # fmt: skip
    db.commit()


def _reserve(
    db: DbSession, purpose: EmailPurpose, user_id: Any = None, known_browser: bool = False
) -> Any:
    taken = email.reserve(
        db, purpose=purpose, address=TO, user_id=user_id, now=NOW, known_browser=known_browser
    )
    db.rollback()
    return taken


def test_a_record_is_kept_of_every_email_without_the_address_or_the_text(db: DbSession) -> None:
    class Sender:
        def send(self, message: OutgoingEmail, *, reference: str) -> None:
            with session_scope() as other:  # committed before the mail server is called
                row = other.scalar(select(EmailRecord))
                assert row is not None
                assert (str(row.id), row.status) == (reference, "pending")

    record = email.reserve(
        db, purpose=EmailPurpose.TEST, address=" Abebe@Example.com ", user_id=None, now=NOW
    )
    assert isinstance(record, EmailRecord)
    record_id = record.id
    db.commit()
    email.send_reserved(record_id, Sender(), EMAIL)
    db.expire_all()
    row = db.scalar(select(EmailRecord))
    assert row is not None
    assert (row.status, row.error_code) == ("accepted", None)
    assert row.completed_at is not None
    assert bytes(row.email_ref) == email.address_reference(TO)
    kept = " ".join(str(getattr(row, column.name)) for column in EmailRecord.__table__.columns)
    assert "abebe" not in kept.lower()


def test_an_error_in_our_own_code_never_leaves_a_record_open(
    db: DbSession, caplog: pytest.LogCaptureFixture
) -> None:
    class Broken:
        def send(self, message: OutgoingEmail, *, reference: str) -> None:
            raise ValueError(f"cannot send to {message.to}")

    record = email.reserve(db, purpose=EmailPurpose.TEST, address=TO, user_id=None, now=NOW)
    assert isinstance(record, EmailRecord)
    record_id = record.id
    db.commit()
    with pytest.raises(EmailSendError) as caught:
        email.send_reserved(record_id, Broken(), EMAIL)
    assert (caught.value.code, caught.value.status) == (Code.SEND_ERROR, EmailStatus.UNKNOWN)
    db.expire_all()
    row = db.get(EmailRecord, record_id)
    assert row is not None
    assert (row.status, row.error_code) == ("unknown", "send_error")
    assert TO not in caplog.text


def test_never_400_emails_in_any_24_hours(db: DbSession) -> None:
    """The founder's rule for Gmail, and as long as no mail server is set (D-197). The shipped total is
    399, and no one can raise it."""
    spec = settings_store.SETTINGS["email.daily_total"]
    assert (spec.default, settings_store.most_emails_a_day()) == (399, 399)
    with pytest.raises(ValidationFailed):
        settings_store.set_setting(db, "email.daily_total", 400)
    db.rollback()
    _set(db, "email.daily_total", 3)
    _record(db, ago=timedelta(hours=23, minutes=59))
    _record(db, error=Code.TIMEOUT, status="unknown")  # it may have gone out: it counts
    _record(db, status="pending")  # being sent now: it counts
    _record(db, ago=timedelta(hours=24))  # out of the window
    _record(db, error=Code.AUTH_FAILED)  # certainly not sent
    assert email.counted(db, NOW).total == 3
    for purpose in EmailPurpose:
        assert not email.has_room(db, purpose, NOW), purpose
    assert _reserve(db, EmailPurpose.TEST) is email.NoRoom.TOTAL
    # A calendar day changes nothing: only the 24 hours do.
    later = NOW + timedelta(minutes=2)
    assert email.reserve(
        db, purpose=EmailPurpose.TEST, address=TO, user_id=None, now=later
    ) not in (email.NoRoom.TOTAL, email.NoRoom.ACCOUNT)  # fmt: skip
    db.rollback()
    _set(db, "email.daily_total", 0)  # switched off by the staff
    assert not email.has_room(db, EmailPurpose.RESET, NOW + timedelta(days=9))


def test_new_accounts_cannot_use_up_the_emails_of_people_who_forgot_their_password(
    db: DbSession,
) -> None:
    _registered(TO)
    user_id = _user(db, TO).id
    assert settings_store.get_int(db, "email.daily_confirmations") == 300
    _set(db, "email.daily_confirmations", 2)
    for _ in range(2):
        _record(db, purpose="confirm", user_id=user_id)
    assert _reserve(db, EmailPurpose.CONFIRM, user_id) is email.NoRoom.TOTAL
    assert isinstance(_reserve(db, EmailPurpose.RESET, user_id), EmailRecord)


def test_one_account_gets_only_so_many_emails(db: DbSession) -> None:
    _registered(TO)
    _registered("sara@example.com", ip="198.51.100.4")
    user_id, other_id = _user(db, TO).id, _user(db, "sara@example.com").id
    _set(db, "auth.email_per_account_per_day", 2)
    _record(db, purpose="confirm", user_id=user_id)
    _record(db, purpose="reset", user_id=user_id)
    assert _reserve(db, EmailPurpose.RESET, user_id) is email.NoRoom.ACCOUNT
    assert isinstance(_reserve(db, EmailPurpose.RESET, other_id), EmailRecord)
    # Five more are kept for what the owner asks for in a browser that has
    # signed in to the account before: strangers cannot use these up.
    for _ in range(email.KEPT_FOR_KNOWN_BROWSERS):
        taken = _reserve(db, EmailPurpose.RESET, user_id, known_browser=True)
        assert isinstance(taken, EmailRecord)
        _record(db, purpose="reset", user_id=user_id)
    taken = _reserve(db, EmailPurpose.RESET, user_id, known_browser=True)
    assert taken is email.NoRoom.ACCOUNT


def test_after_trouble_with_the_mail_server_sending_waits_longer_and_longer(
    db: DbSession,
) -> None:
    def waits() -> float | None:
        pause = email.pause(db, NOW)
        if pause is None:
            return None
        lengths.append(int(pause.length.total_seconds() / 60))
        return (pause.until - NOW).total_seconds() / 60

    lengths: list[int] = []

    second = timedelta(seconds=1)
    assert waits() is None
    for number, minutes in enumerate((1, 2, 4, 8, 16, 30, 30), start=1):
        _record(db, error=Code.CONNECTION_FAILED, ago=second * (20 - number))
        wait = waits()
        assert wait is not None
        assert minutes - 1 < wait <= minutes, (number, wait)
        assert lengths[-1] == minutes  # the whole wait, however much of it is over
        pause = email.pause(db, NOW)
        assert pause is not None
        assert email.pause(db, pause.until - second) == pause  # to its last moment
        assert email.pause(db, pause.until) is None  # and not longer
    # An email MarkX could not write never reached the server: it changes nothing.
    _record(db, error=Code.MESSAGE_INVALID, ago=second * 5)
    wait = waits()
    assert wait is not None
    assert 29 < wait <= 30
    # An address the server refuses says nothing about MarkX, but that the
    # server talks to MarkX again: the wait is over.
    _record(db, error=Code.RECIPIENT_REFUSED, ago=second * 3)
    assert waits() is None
    # A wrong app password, or a server that takes none, waits at least ten
    # minutes from the first time.
    for code in (Code.SIGN_IN_NOT_OFFERED, Code.AUTH_FAILED):
        _record(db, error=code, ago=second * 2)
        wait = waits()
        assert wait is not None
        assert 9 < wait <= 10
    _record(db, error=Code.RATE_LIMITED, ago=second * 1)
    wait = waits()
    assert wait is not None
    assert 59 < wait <= 60
    _record(db, ago=timedelta(0))
    assert waits() is None


# -- 4. the words --------------------------------------------------------------------------------


LINKS = {code: f"https://markx.example/{code}/reset-password#{'ab' * 32}" for code in ("en", "am")}
CONTACT = 'Call 0911 <000> & "ask"'


def _all_emails(language: str, contact: str = CONTACT) -> dict[str, OutgoingEmail]:
    common: dict[str, Any] = {
        "to": TO, "language": language, "contact": contact, "origin": "https://markx.example",
    }  # fmt: skip
    return {
        "confirm": email_texts.confirm_email(**common, links=LINKS, hours=24),
        "reset": email_texts.reset_email(**common, links=LINKS, minutes=30),
        "test": email_texts.test_email(**common),
    }


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.words = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, dict(attrs)))

    def handle_data(self, data: str) -> None:
        self.words += data


def _page(html: str) -> _Page:
    page = _Page()
    page.feed(html)
    return page


@pytest.mark.parametrize("language", ["en", "am"])
def test_every_email_is_in_both_languages_the_pages_own_first(language: str) -> None:
    first, second = ("en", "am") if language == "en" else ("am", "en")
    english = f"{BRAND} never asks for your password by email."
    amharic = f"{BRAND_AM} የይለፍ ቃልዎን በኢሜይል ፈጽሞ አይጠይቅም።"
    lines = {"en": english, "am": amharic}
    for kind, message in _all_emails(language).items():
        page = _page(message.html)
        for body in (message.text, page.words):
            assert body.index(lines[first]) < body.index(lines[second]), kind
            assert re.search("[\u1200-\u137f]", body), kind
        # Each language says as much as the other: the same number of parts.
        blocks = message.text.split("----------")
        assert len(blocks) == 2, kind
        assert blocks[0].count("\n\n") == blocks[1].count("\n\n") + 1, kind  # "MarkX" on top
        assert message.subject.startswith(f"{BRAND}: "), kind
        assert re.search("[\u1200-\u137f]", message.subject), kind
        assert ("html", {"lang": first}) in page.tags, kind
        assert [a["lang"] for t, a in page.tags if t == "div" and "lang" in a] == [first, second]


def test_the_links_open_each_languages_own_page_and_the_time_is_said() -> None:
    for kind, words in {
        "confirm": ("24 hours", "ለ24 ሰዓት"),
        "reset": ("30 minutes", "ለ30 ደቂቃ"),
    }.items():
        message = _all_emails("en")[kind]
        page = _page(message.html)
        for body in (message.text, page.words):
            for link in LINKS.values():
                assert link in body, kind
            for word in words:
                assert word in body, kind
        targets = [attrs["href"] for tag, attrs in page.tags if tag == "a"]
        assert set(targets) == set(LINKS.values())


def test_every_email_shows_the_support_contact_or_the_help_page() -> None:
    for kind, message in _all_emails("en").items():
        for body in (message.text, _page(message.html).words):
            assert f"{BRAND} support: {CONTACT}" in body, kind
            assert f"የ{BRAND_AM} ድጋፍ፦ {CONTACT}" in body, kind
        assert "<000>" not in message.html  # escaped, never markup
    # Before the founder has set it: the Help page, never an empty line.
    for kind, message in _all_emails("am", contact="  ").items():
        assert "https://markx.example/am/help" in message.text, kind
        assert "https://markx.example/en/help" in message.text, kind
        assert f"{BRAND} support:" not in message.text, kind


def test_an_email_loads_nothing_and_follows_nobody() -> None:
    for kind, message in _all_emails("en").items():
        tags = {tag for tag, _ in _page(message.html).tags}
        assert tags <= {
            "html", "head", "meta", "title", "body", "div", "p", "a", "hr",
        }, kind  # fmt: skip
        assert "url(" not in message.html, kind
        assert "src=" not in message.html, kind


# -- 5. the operator's test email -----------------------------------------------------------------


def test_the_test_email_arrives_and_is_counted(
    email_on: SmtpStandIn, db: DbSession, capsys: pytest.CaptureFixture[str]
) -> None:
    _set(db, "support.contact", "0911000999")
    assert email_test.main([TO]) == 0
    (taken,) = email_on.taken
    assert taken.recipient == TO
    assert f"This is a test email from {BRAND}" in taken.part("plain")
    assert f"ይህ ከ{BRAND_AM} የተላከ የሙከራ ኢሜይል ነው" in taken.part("plain")
    assert "0911000999" in taken.part("plain")
    said = capsys.readouterr().out
    assert said.startswith("SENT: ")
    assert "spam folder" in said
    for secret in (TO, ADDRESS, PASSWORD):
        assert secret not in said
    assert email.counted(db, datetime.now(UTC)).total == 1


def test_the_test_command_says_which_settings_are_missing(
    capsys: pytest.CaptureFixture[str], db: DbSession
) -> None:
    assert email_test.main([TO]) == 1
    said = capsys.readouterr().out
    assert said.startswith("NOT SENT: email is OFF on this server.")
    for name in ("ADDRESS", "SMTP_SERVER", "SMTP_PORT", "SMTP_PASSWORD"):
        assert f"MARKX_EMAIL_{name}" in said
    assert db.scalar(select(EmailRecord.id)) is None


@pytest.mark.parametrize(
    ("answers", "expected"),
    [
        ({"AUTH": "535 5.7.8 not accepted"}, "NOT SENT: the mail server does not accept"),
        ({"AUTH": "535 5.7.8 not accepted"}, "make a new app password"),
        ({"RCPT": "550 5.1.1 no such user"}, "refuses the address you gave"),
        ({"RCPT": "421 4.7.0 no such user"}, "accepted the mailbox and its password"),
        ({"RCPT": "550 5.4.5 limit"}, "Try again tomorrow"),
        ({"MESSAGE": smtp.HANG_UP}, "NOT CERTAIN: the mail server had the email"),
    ],
)
def test_the_test_command_says_what_to_do_when_it_does_not_work(
    email_on: SmtpStandIn,
    capsys: pytest.CaptureFixture[str],
    answers: dict[str, str],
    expected: str,
) -> None:
    email_on.answers.update(answers)
    assert email_test.main([TO]) == 1
    said = capsys.readouterr().out
    assert expected in said
    for secret in (TO, ADDRESS, PASSWORD, "no such user"):
        assert secret not in said
    assert set(email_test.WHAT_TO_DO) == set(Code)


def test_the_test_command_never_blames_the_encryption_or_the_network_for_something_else(
    email_on: SmtpStandIn, capsys: pytest.CaptureFixture[str]
) -> None:
    email_on.sign_in_ways = "XOAUTH2"
    assert email_test.main([TO]) == 1
    said = capsys.readouterr().out
    assert "NOT SENT: the mail server was reached, but it offers no signing in" in said
    assert email_test.main(["=?utf-8?q?a?=@example.com"]) == 1
    said = capsys.readouterr().out
    assert f"NOT SENT: {BRAND} cannot write an email to the address you gave." in said
    # Why, by its kind, is in the log line above it, which the command prints.
    log = [json.loads(line) for line in said.splitlines() if line.startswith("{")]
    assert [entry["email_error"] for entry in log] == ["message_invalid"]


def test_the_test_command_says_which_setting_is_not_right_in_one_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    wrong = {"email_smtp_port": "five", "email_smtp_password": "ይለፍ-ቃል", "sms_timeout_seconds": "x"}
    monkeypatch.setattr(email_test, "get_config", lambda: Config(**wrong))
    assert email_test.main([TO]) == 1
    said = capsys.readouterr().out
    assert said.startswith("NOT SENT: a setting of this server is not right: ")
    assert said.count("\n") == 1
    for name in ("MARKX_EMAIL_SMTP_PORT must be", "MARKX_EMAIL_SMTP_PASSWORD holds", "SMS_TIMEOUT"):
        assert name in said
    assert "five" not in said
    assert "ይለፍ" not in said


def test_the_test_command_refuses_what_is_no_address_and_a_used_up_total(
    email_on: SmtpStandIn, db: DbSession, capsys: pytest.CaptureFixture[str]
) -> None:
    assert email_test.main(["abebe"]) == 1
    assert "not an email address" in capsys.readouterr().out
    _set(db, "email.daily_total", 0)
    assert email_test.main([TO]) == 1
    assert "email.daily_total" in capsys.readouterr().out
    assert email_on.connections == 0


# -- 6. monitoring -----------------------------------------------------------------------------------


def test_staff_are_warned_before_the_emails_run_out(db: DbSession) -> None:
    now = datetime.now(UTC)
    _set(db, "email.daily_total", 5)
    for _ in range(3):
        _record(db, now=now)
    assert checks.email_budget(db, now) == []
    _record(db, now=now)
    (warned,) = checks.email_budget(db, now)
    assert (warned.key, warned.severity) == ("email.budget", "warning")
    _record(db, now=now)
    (used_up,) = checks.email_budget(db, now)
    assert (used_up.severity, used_up.details) == ("critical", {"sent": 5, "limit": 5})
    assert {checks.email_budget, checks.email_failures} <= set(checks.WATCH)


def test_staff_are_told_when_new_accounts_get_no_confirmation_any_more(db: DbSession) -> None:
    """The part of the total for confirmations is used up long before the total
    is: 300 of 399 is not yet the 80 percent that warns about the total."""
    _registered(TO)
    user_id = _user(db, TO).id
    now = datetime.now(UTC)
    _set(db, "email.daily_total", 20)
    _set(db, "email.daily_confirmations", 5)
    for _ in range(3):
        _record(db, now=now, purpose="confirm", user_id=user_id)
    _record(db, now=now, purpose="reset", user_id=user_id)
    assert checks.email_budget(db, now) == []
    _record(db, now=now, purpose="confirm", user_id=user_id)
    (warned,) = checks.email_budget(db, now)
    assert (warned.key, warned.severity) == ("email.confirmations", "warning")
    _record(db, now=now, purpose="confirm", user_id=user_id)
    (used_up,) = checks.email_budget(db, now)
    assert (used_up.key, used_up.severity) == ("email.confirmations", "critical")
    assert used_up.details == {"sent": 5, "limit": 5}
    assert "Forgot password" in used_up.summary


def test_nothing_is_said_about_a_mail_server_while_email_is_off(db: DbSession) -> None:
    now = datetime.now(UTC)
    _record(db, now=now, error=Code.AUTH_FAILED)
    assert checks.email_failures(db, now) == []


@pytest.mark.usefixtures("email_on")
def test_staff_are_told_when_the_mail_server_takes_nothing(db: DbSession) -> None:
    now = datetime.now(UTC)
    _record(db, now=now, error=Code.AUTH_FAILED, ago=timedelta(minutes=9))
    # An app password that is not accepted is told at the first email.
    (finding,) = checks.email_failures(db, now)
    assert (finding.key, finding.severity) == ("email.failures", "critical")
    assert "app password" in finding.summary
    # An email that goes out closes it.
    _record(db, now=now, ago=timedelta(minutes=8))
    assert checks.email_failures(db, now) == []
    # Anything else is told after three; that the server refuses one person's
    # address is not about MarkX, and does not hide them.
    _record(db, now=now, error=Code.TIMEOUT, ago=timedelta(minutes=7))
    _record(db, now=now, error=Code.CONNECTION_FAILED, ago=timedelta(minutes=6))
    _record(db, now=now, error=Code.RECIPIENT_REFUSED, ago=timedelta(minutes=5))
    assert checks.email_failures(db, now) == []
    _record(db, now=now, error=Code.TIMEOUT, ago=timedelta(minutes=4))
    (finding,) = checks.email_failures(db, now)
    assert finding.details == {"not_sent": {"connection_failed": 1, "timeout": 2}}


@pytest.mark.usefixtures("email_on")
def test_the_alert_stays_until_an_email_really_goes_out(db: DbSession) -> None:
    """Nobody is told "Resolved" because the server said something else the
    next time, or because nobody asked for an email for a day."""
    now = datetime.now(UTC)
    _record(db, now=now, ago=timedelta(days=9))
    _record(db, now=now, error=Code.AUTH_FAILED, ago=timedelta(days=8, minutes=9))
    for code in (Code.PROVIDER_UNAVAILABLE, Code.RECIPIENT_REFUSED, Code.EMAIL_DEFERRED):
        (finding,) = checks.email_failures(db, now)
        assert "app password" in finding.summary, code
        _record(db, now=now, error=code, ago=timedelta(days=8))
    (finding,) = checks.email_failures(db, now)
    assert "app password" in finding.summary
    # The mailbox's own limit, and a server that takes no password, are told
    # at once too, each in its own words.
    _record(db, now=now, error=Code.RATE_LIMITED, ago=timedelta(days=3))
    (finding,) = checks.email_failures(db, now)
    assert "as much as its provider allows" in finding.summary
    _record(db, now=now, error=Code.SIGN_IN_NOT_OFFERED, ago=timedelta(days=2))
    (finding,) = checks.email_failures(db, now)
    assert "offers no signing in with a password" in finding.summary
    _record(db, now=now, ago=timedelta(days=1))
    assert checks.email_failures(db, now) == []


@pytest.mark.usefixtures("email_on")
def test_nor_does_the_daily_clean_up_end_the_alert(
    db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nobody asks for a link for a month: the app password is as wrong as
    before, and the records that say so stay (found in the second review)."""

    def kept(after: timedelta) -> int:
        retention.prune(db, now + after)
        db.commit()
        return len(db.scalars(select(EmailRecord)).all())

    now = datetime.now(UTC)
    _record(db, now=now, ago=timedelta(days=3))
    _record(db, now=now, error=Code.RECIPIENT_REFUSED, ago=timedelta(days=2))
    _record(db, now=now, error=Code.AUTH_FAILED, ago=timedelta(days=1))
    assert kept(timedelta(days=20)) == 3
    assert kept(timedelta(days=400)) == 1
    (finding,) = checks.email_failures(db, now + timedelta(days=400))
    assert "app password" in finding.summary
    # With the next email that goes out it ends, and the records go as usual.
    _record(db, now=now, ago=timedelta(days=-400))
    assert checks.email_failures(db, now + timedelta(days=400)) == []
    assert kept(timedelta(days=401)) == 1
    assert kept(timedelta(days=431)) == 0
    # With email switched off nothing is waited for.
    _record(db, now=now, error=Code.AUTH_FAILED)
    monkeypatch.setattr(retention, "get_config", Config)
    assert kept(timedelta(days=29)) == 1
    assert kept(timedelta(days=31)) == 0


@pytest.mark.usefixtures("email_on")
def test_one_persons_address_raises_no_alarm_but_three_peoples_do(db: DbSession) -> None:
    now = datetime.now(UTC)
    for minutes in (9, 8, 7, 6):
        _record(db, now=now, error=Code.EMAIL_DEFERRED, ago=timedelta(minutes=minutes))
    assert checks.email_failures(db, now) == []
    _record(db, now=now, error=Code.EMAIL_DEFERRED, to="sara@example.com", status="unknown")
    assert checks.email_failures(db, now) == []
    _record(db, now=now, error=Code.EMAIL_DEFERRED, to="hana@example.com")
    (finding,) = checks.email_failures(db, now)
    assert finding.severity == "critical"
    assert "are not getting their links" in finding.summary


def test_a_database_error_leaves_out_the_parameters_of_its_query() -> None:
    """They may be an address or a number, for example when the database went
    away. What PostgreSQL itself says about a value it refuses is not ours to
    leave out (D-122, section 3)."""
    with session_scope() as db, pytest.raises(DBAPIError) as caught:
        db.execute(text("select 1 / 0 where :typed <> ''"), {"typed": TO})
    assert "select 1 / 0" in str(caught.value)
    assert "parameters hidden" in str(caught.value)
    assert TO not in str(caught.value)


# -- 7. the settings in the staff area ----------------------------------------------------------------


def test_the_email_settings_are_provisional_in_both_languages() -> None:
    """Each with the number the founder was told (D-122), and the least and the
    most the staff can make of it."""
    shipped = {
        "email.daily_total": (1, 399, 0, settings_store.MOST_A_DAY),
        "email.daily_confirmations": (2, 300, 0, 399),
        "auth.email_per_address_per_hour": (4, 5, 1, 100),
        "auth.email_per_address_per_day": (4, 10, 1, 100),
        "auth.email_per_account_per_day": (5, 20, 1, 100),
        "auth.email_reset_minutes": (8, 30, 10, 120),
        "auth.email_reset_telegram_block_days": (9, 7, 0, 30),
        "auth.email_confirm_hours": (10, 24, 2, 72),
    }
    for key, (number, default, least, most) in shipped.items():
        spec = settings_store.SETTINGS[key]
        assert (spec.default, spec.minimum, spec.maximum) == (default, least, most), key
        assert spec.description.startswith(f"PROVISIONAL (P-122-{number})"), key
        assert DESCRIPTIONS_AM[key].startswith(f"ጊዜያዊ (P-122-{number})"), key
    # What a whole address and network may ask for has new values since D-208.
    for key, most in (("ip_per_hour", 1000), ("network_per_day", 10000)):
        spec = settings_store.SETTINGS[f"auth.email_requests_per_{key}"]
        assert (spec.default, spec.minimum, spec.maximum) == (
            {"ip_per_hour": 150, "network_per_day": 250}[key], 1, most,
        )  # fmt: skip
        assert spec.description.startswith("PROVISIONAL (P-208-7)")
        assert DESCRIPTIONS_AM[spec.key].startswith("ጊዜያዊ (P-208-7)")
    named = {key for key in settings_store.SETTINGS if "email" in key}
    assert set(shipped) == {
        key for key in named if "P-122-" in settings_store.SETTINGS[key].description
    }


def test_the_numbers_that_are_no_settings_are_the_ones_the_founder_was_told() -> None:
    """D-122: P-122-3 to P-122-5 and P-122-11 to P-122-13."""

    def minutes(*waits: timedelta) -> list[float]:
        return [wait / timedelta(minutes=1) for wait in waits]

    assert email_links.OURS_PER_NETWORK_PER_DAY == 50
    assert (email_links.ASKED_PER_HOUR, email_links.ASKED_PER_DAY) == (3, 5)
    assert email.KEPT_FOR_KNOWN_BROWSERS == 5
    assert set(email_links.GIVE_UP) == set(EmailLinkPurpose)
    given_up = [email_links.GIVE_UP[p] for p in (EmailLinkPurpose.RESET, EmailLinkPurpose.CONFIRM)]
    assert minutes(*given_up) == [15, 6 * 60]
    assert minutes(email_links.WAIT_TOLD, *email_links.DEFERRED_WAITS) == [5, 5, 15, 45, 120]
    kept = (retention.EMAIL_MESSAGES_KEPT, retention.EMAIL_LINKS_KEPT)
    assert [age.days for age in kept] == [30, 35]
    assert checks.EMAIL_FAILURES_ALERT == 3

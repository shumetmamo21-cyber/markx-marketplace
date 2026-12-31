"""D-197: MarkX's email from its own domain, with any mail service: a sign-in name of its own, a limit
that the founder enters, an address for people's answers, and MarkX's own look whether the domain says
that its emails are genuine. Every test here fails on the code before D-197."""

from __future__ import annotations

import socket
import ssl
import struct
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy.orm import Session as DbSession

from markx.core import addresses, settings_store
from markx.core.config import Config, get_config
from markx.core.errors import ValidationFailed
from markx.notifications import email, genuine
from markx.notifications.email import OutgoingEmail, SmtpEmailSender
from markx.notifications.genuine import CannotAsk, look
from markx.ops import checks, email_test
from tests.conftest import TEST_MAILBOX_PASSWORD
from tests.deployment.test_production_config import production
from tests.factories import staff_client
from tests.standins.smtp import SmtpStandIn

FROM = "hello@abuvo.com"
EMAIL = OutgoingEmail(to="abebe@example.com", subject="ሰላም", text="ሰላም\n", html="<p>ሰላም</p>")
SES = "email-smtp.eu-central-1.amazonaws.com"
GOOD = {
    "abuvo.com": ["something else", "v=spf1 include:amazonses.com ~all"],
    "abc._domainkey.abuvo.com": ["k=rsa; p=MIGfMA0"],
    "def._domainkey.abuvo.com": ["p=MIGfMA1"],
    "_dmarc.abuvo.com": ["v=DMARC1; p=none"],
}


def _config(**changes: Any) -> Config:
    values: dict[str, Any] = {
        "public_origin": "https://abuvo.com",
        "email_address": FROM,
        "email_smtp_server": SES,
        "email_smtp_port": 587,
        "email_smtp_password": "a-password-of-the-service",
        "email_dkim": "abc, def",
    }
    return Config(**production(**(values | changes)))


def _seen(there: dict[str, list[str]], config: Config | None = None) -> genuine.Look:
    return look(config or _config(), "abuvo.com", lambda name, _until: there.get(name, []))


@pytest.fixture
def trusting(mail_certificate: tuple[Path, Path]) -> ssl.SSLContext:
    """A client that trusts the stand-in's certificate, and no other."""
    return ssl.create_default_context(cafile=str(mail_certificate[0]))


# -- signing in, and where answers go -----------------------------------------------------------


def test_a_mail_service_has_a_sign_in_name_of_its_own(
    mail_server: SmtpStandIn, trusting: ssl.SSLContext
) -> None:
    """The name of the service signs in; the emails come from MarkX's own address all the same."""
    mail_server.address, mail_server.user = FROM, "AKIAEXAMPLE"
    values: dict[str, Any] = {
        "address": FROM, "server": "localhost", "port": mail_server.port,
        "password": TEST_MAILBOX_PASSWORD, "timeout_seconds": 5, "tls": trusting,
    }  # fmt: skip
    with pytest.raises(email.EmailSendError) as refused:
        SmtpEmailSender(**values).send(EMAIL, reference="r")
    assert refused.value.code is email.EmailErrorCode.AUTH_FAILED
    SmtpEmailSender(**values, user="AKIAEXAMPLE", reply_to="people@abuvo.com").send(
        EMAIL, reference="r"
    )
    (taken,) = mail_server.taken
    assert taken.sender == FROM
    assert str(taken.message["From"]).endswith(f"<{FROM}>")
    assert str(taken.message["Reply-To"]) == "people@abuvo.com"


@pytest.mark.usefixtures("email_on")
def test_the_address_for_answers_is_the_one_that_the_founder_entered(
    db: DbSession, mail_server: SmtpStandIn
) -> None:
    founder = staff_client(db, "0911000197")
    path = "/admin/settings/email.reply_to"
    wrong = founder.put(path, json={"value": "not an address"})
    assert (wrong.status_code, wrong.json()["error"]["code"]) == (422, "setting_not_an_address")
    # What no email can carry in its head: each of these would have stopped every email.
    for broken in ("info.@abuvo.com", ".info@abuvo.com", "a..b@abuvo.com"):
        assert founder.put(path, json={"value": broken}).status_code == 422, broken
    for several in ("a@abuvo.com, b@abuvo.com", "a@abuvo.com\nBcc: b@abuvo.com", "<a@abuvo.com>"):
        assert founder.put(path, json={"value": several}).status_code == 422, several
    email.get_email_sender().send(EMAIL, reference="r")
    assert founder.put(path, json={"value": "people@abuvo.com"}).status_code == 200
    email.get_email_sender().send(EMAIL, reference="r")
    before, after = mail_server.taken
    assert before.message["Reply-To"] is None
    assert str(after.message["Reply-To"]) == "people@abuvo.com"


def test_an_address_that_nobody_can_write_to_stops_no_email(
    mail_server: SmtpStandIn, trusting: ssl.SSLContext
) -> None:
    mail_server.address = FROM
    SmtpEmailSender(
        address=FROM, server="localhost", port=mail_server.port, password=TEST_MAILBOX_PASSWORD,
        timeout_seconds=5, tls=trusting, reply_to="info.@abuvo.com",
    ).send(EMAIL, reference="r")  # fmt: skip
    (taken,) = mail_server.taken
    assert taken.message["Reply-To"] is None


def test_the_new_settings_are_looked_at_when_the_server_starts() -> None:
    config = _config(
        email_smtp_user=" AKIAEXAMPLE ",
        email_dkim="abc._domainkey.abuvo.com  DEF._domainkey,ghi",
        email_spf_include="AmazonSES.com",
    )
    assert config.email_smtp_user == "AKIAEXAMPLE"
    # As people copy them, whole lines too.
    assert config.email_dkim_names == ("abc", "def", "ghi")
    assert config.email_spf_include == "amazonses.com"
    assert _config(email_smtp_user=" ", email_dkim="").email_smtp_user is None
    for wrong in ({"email_dkim": "a/b"}, {"email_spf_at": "a b"}, {"email_smtp_user": "ስም"}):
        with pytest.raises(ValidationError):
            _config(**wrong)


# -- how many a day -------------------------------------------------------------------------------


def _with(monkeypatch: pytest.MonkeyPatch, server: str | None) -> None:
    config = SimpleNamespace(email_smtp_server=server)
    monkeypatch.setattr(settings_store, "get_config", lambda: config)


def test_399_a_day_with_gmail_and_what_the_founder_enters_with_another_service(
    db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    for gmail in (None, "smtp.gmail.com", "smtp-relay.gmail.com"):
        _with(monkeypatch, gmail)
        with pytest.raises(ValidationFailed) as refused:
            settings_store.set_setting(db, "email.daily_total", 400)
        assert refused.value.code == "setting_invalid"
        settings_store.set_setting(db, "email.daily_total", 399)
    _with(monkeypatch, SES)
    settings_store.set_setting(db, "email.daily_total", 10_000)
    part = email.parts(db)
    # The parts grow in the same measure: 120, 300 and 50 of 399.
    assert (part.total, part.orders) == (10_000, 3008)
    assert part.confirmations > 300 * 10
    assert part.notices > 50 * 10
    kept = part.total - part.orders - part.confirmations - part.notices
    assert kept >= part.total // 8  # for people who forgot their password, and for warnings
    # Back at Gmail the old number holds at once, whatever was entered before.
    _with(monkeypatch, "smtp.gmail.com")
    assert email.parts(db).total == 399


def test_with_399_or_fewer_every_part_is_what_it_was(
    db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    _with(monkeypatch, SES)
    part = email.parts(db)
    assert (part.total, part.orders, part.confirmations, part.notices) == (399, 120, 180, 50)


# -- can everybody see that the emails are genuine? ----------------------------------------------


def test_everything_stands_at_the_domain() -> None:
    assert _seen(GOOD) == genuine.Look()
    assert _seen(GOOD).yes is True


@pytest.mark.parametrize(
    ("name", "instead", "missing"),
    [
        ("abuvo.com", [], 'SPF: abuvo.com TXT "v=spf1 include:amazonses.com ~all"'),
        ("abuvo.com", ["v=spf1 include:_spf.google.com ~all"], 'SPF: abuvo.com TXT "v=spf1 include:_spf.google.com include:amazonses.com ~all"'),
        # Two of them count as none.
        ("abuvo.com", ["v=spf1 include:amazonses.com ~all", "v=spf1 -all"], 'SPF: abuvo.com TXT "v=spf1 include:amazonses.com -all"'),
        ("def._domainkey.abuvo.com", [], "DKIM: def._domainkey.abuvo.com"),
        ("def._domainkey.abuvo.com", ["k=rsa; p="], "DKIM: def._domainkey.abuvo.com"),
        ("_dmarc.abuvo.com", [], 'DMARC: _dmarc.abuvo.com TXT "v=DMARC1; p=none"'),
        ("_dmarc.abuvo.com", ["v=DMARC1"], 'DMARC: _dmarc.abuvo.com TXT "v=DMARC1; p=none"'),
    ],
)  # fmt: skip
def test_the_line_that_is_missing_is_named_as_it_has_to_be_written(
    name: str, instead: list[str], missing: str
) -> None:
    seen = _seen(GOOD | {name: instead})
    assert seen.missing == (missing,)
    assert seen.yes is False


def test_a_plus_before_the_word_is_the_same_word() -> None:
    assert _seen(GOOD | {"abuvo.com": ["v=spf1 +include:amazonses.com ~all"]}).yes is True


def test_who_sends_for_the_name_today_stays_in_the_line() -> None:
    seen = _seen(GOOD | {"abuvo.com": ["v=spf1 mx include:_spf.google.com -all"]})
    assert seen.missing == (
        'SPF: abuvo.com TXT "v=spf1 mx include:_spf.google.com include:amazonses.com -all"',
    )


def test_an_spf_line_that_points_to_another_one_keeps_its_sender() -> None:
    """Beside "all" the word "redirect" counts no more (RFC 7208, 6.1)."""
    seen = _seen(GOOD | {"abuvo.com": ["v=spf1 redirect=_spf.example.net"]})
    assert seen.missing == (
        'SPF: abuvo.com TXT "v=spf1 include:_spf.example.net include:amazonses.com ~all"',
    )


def test_a_service_that_is_not_known_is_told_in_the_settings() -> None:
    other = _config(email_smtp_server="mail.service.example", email_dkim="")
    there = {
        "abuvo.com": ["v=spf1 include:x.example ~all"],
        "_dmarc.abuvo.com": ["v=DMARC1; p=reject"],
    }
    seen = _seen(there, other)
    assert (seen.missing, seen.unnamed, seen.yes) == ((), True, None)
    told = _config(
        email_smtp_server="mail.service.example", email_dkim="s1", email_spf_at="em1", email_spf_include="x.example",
    )  # fmt: skip
    assert _seen(there, told).missing == (
        'SPF: em1.abuvo.com TXT "v=spf1 include:x.example ~all"', "DKIM: s1._domainkey.abuvo.com",
    )  # fmt: skip


def test_what_could_not_be_asked_for_is_not_called_missing() -> None:
    def nobody_answers(_name: str, _until: float) -> list[str]:
        raise CannotAsk("no answer in time")

    seen = look(_config(), "abuvo.com", nobody_answers)
    assert (seen.missing, seen.unseen, seen.yes) == ((), True, None)


def test_only_emails_from_the_sites_own_domain_are_looked_at() -> None:
    assert genuine.sender_domain(_config()) == "abuvo.com"
    assert genuine.sender_domain(_config(public_origin="https://www.abuvo.com")) == "abuvo.com"
    for other in (
        {"email_address": "markx@gmail.com", "email_smtp_server": "smtp.gmail.com"},
        {"public_origin": "https://35-234-81-91.sslip.io"},
        {"email_smtp_password": ""},
        {"email_address": "a@notabuvo.com"},
    ):
        assert genuine.sender_domain(_config(**other)) is None, other
    assert addresses.own_name("abuvo.com.et")
    assert not addresses.own_name("35.234.81.91")


# -- asking for a name ----------------------------------------------------------------------------


class NameServer:
    """A name server on this machine, over UDP and TCP, with lines of kind TXT and CNAME."""

    def __init__(self) -> None:
        self.lines: dict[str, list[str]] = {}
        self.cut_short = self.silent = self.nonsense = False
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp.bind(("127.0.0.1", 0))
        self.port = self.udp.getsockname()[1]
        self.tcp = socket.create_server(("127.0.0.1", self.port))
        self.over_tcp = 0
        self._over = threading.Event()
        for listens in (self.udp, self.tcp):
            listens.settimeout(0.05)
        self._serving = [threading.Thread(target=serve, daemon=True)
                         for serve in (self._serve_udp, self._serve_tcp)]  # fmt: skip
        for one in self._serving:
            one.start()

    def _answer(self, question: bytes, *, short: bool) -> bytes:
        name, at = [], 12
        while question[at]:
            name.append(question[at + 1 : at + 1 + question[at]].decode())
            at += 1 + question[at]
        asked = question[12 : at + 5]
        if self.nonsense:
            return question[:2] + b"\x81\x80\x00\x01\x00\x09\x00\x00\x00\x00" + asked + b"\xc0"
        found = self.lines.get(".".join(name))
        flags = 0x8180 | (0x0200 if short else 0) | (3 if found is None else 0)
        body = b""
        for text in [] if short else found or []:
            data = text.encode()
            parts = b"".join(
                bytes((len(data[i : i + 255]),)) + data[i : i + 255]
                for i in range(0, len(data), 255)
            )
            # The name once more as a pointer, as real servers write it; a CNAME before it.
            body += b"\xc0\x0c" + struct.pack(">HHIH", 5, 1, 60, 2) + b"\xc0\x0c"
            body += b"\xc0\x0c" + struct.pack(">HHIH", 16, 1, 60, len(parts)) + parts
        count = 0 if short else 2 * len(found or [])
        return question[:2] + struct.pack(">HHHHH", flags, 1, count, 0, 0) + asked + body

    def _serve_udp(self) -> None:
        while not self._over.is_set():
            try:
                question, who = self.udp.recvfrom(2048)
            except TimeoutError:
                continue
            if not self.silent:
                self.udp.sendto(self._answer(question, short=self.cut_short), who)

    def _serve_tcp(self) -> None:
        while not self._over.is_set():
            try:
                line, _ = self.tcp.accept()
            except TimeoutError:
                continue
            with line:
                line.settimeout(5)
                self.over_tcp += 1
                size = struct.unpack(">H", line.recv(2))[0]
                answer = self._answer(line.recv(size), short=False)
                line.sendall(struct.pack(">H", len(answer)))
                line.sendall(answer)

    def close(self) -> None:
        # First both have ended. Else one goes on waiting at a number that the system gives to the next
        # socket of this process, and takes what was meant for another test's stand-in.
        self._over.set()
        for one in self._serving:
            one.join()
        self.udp.close()
        self.tcp.close()


@pytest.fixture
def names() -> Iterator[NameServer]:
    server = NameServer()
    yield server
    server.close()


def _txt(names: NameServer, name: str, seconds: float = 3) -> list[str]:
    return genuine.txt(name, time.monotonic() + seconds, server="127.0.0.1", port=names.port)


def test_the_lines_of_a_name_are_read(names: NameServer) -> None:
    long = "v=DKIM1; k=rsa; p=" + "A" * 390  # in two pieces, as a key of 2048 bits
    names.lines = {"s._domainkey.abuvo.com": [long], "abuvo.com": ["one", "two ሁለት"]}
    assert _txt(names, "s._domainkey.abuvo.com") == [long]
    assert _txt(names, "abuvo.com") == ["one", "two ሁለት"]
    assert _txt(names, "nothing.abuvo.com") == []
    assert names.over_tcp == 0
    names.cut_short = True  # "ask again over TCP"
    assert _txt(names, "s._domainkey.abuvo.com") == [long]
    assert names.over_tcp == 1


def test_a_name_server_that_says_nothing_or_nonsense_is_no_answer(names: NameServer) -> None:
    names.silent = True
    began = time.monotonic()
    with pytest.raises(CannotAsk):
        _txt(names, "abuvo.com", 0.4)
    assert time.monotonic() - began < 2
    names.silent, names.nonsense = False, True
    with pytest.raises(CannotAsk):
        _txt(names, "abuvo.com")


# -- where it is said ------------------------------------------------------------------------------


@pytest.fixture
def at_the_domain(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[str]]:
    """This server at its domain, and what stands there."""
    there = {name: list(lines) for name, lines in GOOD.items()}
    config = _config()
    monkeypatch.setattr(genuine, "get_config", lambda: config)
    monkeypatch.setattr(genuine, "look", lambda c, d: look(c, d, lambda n, _u: there.get(n, [])))
    genuine._kept.clear()
    return there


def test_the_page_before_real_customers_shows_the_domain_the_email_and_search_engines(
    db: DbSession, at_the_domain: dict[str, list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    from markx.admin import launch

    founder = staff_client(db, "0911000198")

    def facts() -> dict[str, dict[str, Any]]:
        marks = founder.get("/admin/before-customers").json()["marks"]
        return {one["key"]: one for one in marks[1]["facts"]}

    config = _config()
    monkeypatch.setattr(launch, "get_config", lambda: config)
    seen = facts()
    assert {key: one["yes"] for key, one in seen.items()} == {
        "domain": True, "own_email": True, "genuine": True, "google_sign_in": False, "search_engines": False,
    }  # fmt: skip
    at_the_domain["_dmarc.abuvo.com"] = []
    genuine._kept.clear()
    seen = facts()
    assert seen["genuine"]["yes"] is False
    assert seen["genuine"]["missing"] == ['DMARC: _dmarc.abuvo.com TXT "v=DMARC1; p=none"']
    config = _config(search_engines="allow")
    monkeypatch.setattr(launch, "get_config", lambda: config)
    assert facts()["search_engines"]["yes"] is True
    # The same word at the address of the server's number opens nothing.
    config = _config(search_engines="allow", public_origin="https://35-234-81-91.sslip.io")
    monkeypatch.setattr(launch, "get_config", lambda: config)
    assert facts()["search_engines"]["yes"] is False


def test_an_alarm_names_the_missing_line(
    db: DbSession, at_the_domain: dict[str, list[str]]
) -> None:
    from datetime import UTC, datetime

    assert checks.email_genuine(db, datetime.now(UTC)) == []
    at_the_domain["def._domainkey.abuvo.com"] = []
    # What was seen is kept for some minutes, so that the page and the watch do not ask all the time.
    assert checks.email_genuine(db, datetime.now(UTC)) == []
    genuine._kept.clear()
    (found,) = checks.email_genuine(db, datetime.now(UTC))
    assert (found.key, found.severity) == ("email.not_genuine", "warning")
    assert "DKIM: def._domainkey.abuvo.com" in found.summary


def test_the_test_email_says_whether_it_is_genuine(at_the_domain: dict[str, list[str]]) -> None:
    assert email_test._genuine().startswith("GENUINE: yes")
    at_the_domain["abuvo.com"] = []
    assert 'SPF: abuvo.com TXT "v=spf1 include:amazonses.com ~all"' in email_test._genuine()


def test_without_an_own_domain_nobody_is_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    def asked(*_: Any) -> None:
        raise AssertionError("asked for a name")

    monkeypatch.setattr(genuine, "look", asked)
    assert get_config().public_origin.startswith("http://")
    assert genuine.now() is None

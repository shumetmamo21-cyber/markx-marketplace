"""Email behind an adapter (D-122).

MarkX hands its email to one mail server over SMTP (RFC 5321, RFC 6409).
Until MarkX has a domain that is an ordinary mailbox at a mail provider,
signed in to with an app password; later it is the domain's own mail. Which
one is only the server's four secret settings (`MARKX_EMAIL_*`): no address,
server, port or password is written anywhere in this repository, and no
email leaves until all four are set (`Config.email_on`).

* `EmailSender` is the one interface: `send(email, reference=...)` returns
  when the mail server took the email, or raises `EmailSendError` with a
  provider-independent code.
* `SmtpEmailSender` is on the standard library only. The connection is always
  encrypted and the server's certificate always checked: port 465 speaks TLS
  from the first byte, any other port must offer STARTTLS. Before that only
  the greeting with the site's own host name is said, never the mailbox, the
  password, an address or the email. One attempt per call, the password
  offered once.
* `email_messages` holds a delivery record per email (`EmailRecord`): never
  the text, the link or the address. It is written and committed before the
  mail server is called (`reserve`), so the total for any 24 hours holds
  whatever happens next, also with several workers at once.
* After a failure that says the mail server takes nothing from MarkX now
  (down, refused, wrong password, its own limit reached), sending waits
  (`pause`), so a wrong password is not tried again and again and
  nothing else the worker does is held up. Whatever goes wrong once a
  person's address was named is about that one email: strangers choose the
  addresses, and none of them may hold up everyone else's email.

The text, the link, the password and the addresses are never logged and
never part of an error message; nor is what the mail server says, which may
repeat them: only its numeric codes.
"""

from __future__ import annotations

import io
import ipaddress
import logging
import math
import re
import smtplib
import socket
import ssl
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.errors import HeaderParseError
from email.headerregistry import Address
from email.message import EmailMessage
from email.policy import SMTP as SMTP_POLICY
from email.utils import format_datetime, make_msgid
from enum import StrEnum
from typing import Any, Protocol
from urllib.parse import urlsplit

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session as DbSession

from markx.core import settings_store
from markx.core.brand import named
from markx.core.config import get_config
from markx.core.db import session_scope
from markx.core.ids import uuid7
from markx.core.security import keyed_hash
from markx.notifications.models import EmailPurpose, EmailRecord, EmailStatus

logger = logging.getLogger("markx.email")

# TLS from the first byte ("SMTPS", RFC 8314); any other port uses STARTTLS.
IMPLICIT_TLS_PORT = 465
# The name shown beside the address.
SENDER_NAME = named("[[brand]]")
# The first key of the advisory lock taken while a place in the total is
# taken. "MXEB".
_TOTAL_LOCK = 0x4D584542
# The mail provider counts any 24 hours, not calendar days; so does MarkX.
TOTAL_WINDOW = timedelta(hours=24)


class EmailErrorCode(StrEnum):
    """Provider-independent reasons an email did not go out."""

    # About MarkX and its mail server: said before any address was named.
    AUTH_FAILED = "auth_failed"  # the address or the app password is not accepted
    SIGN_IN_NOT_OFFERED = "sign_in_not_offered"  # the server takes no password at all
    RATE_LIMITED = "rate_limited"  # the mailbox's own sending limit is reached
    PROVIDER_UNAVAILABLE = "provider_unavailable"  # the server says: try again later
    TLS_FAILED = "tls_failed"  # no encryption offered, or not the server's certificate
    TIMEOUT = "timeout"
    CONNECTION_FAILED = "connection_failed"  # refused, DNS, or the connection broke
    SEND_ERROR = "send_error"  # an error in MarkX's own code around the send
    # About one email: whatever went wrong once its address was named.
    RECIPIENT_REFUSED = "recipient_refused"  # the server refuses this one address
    MESSAGE_REFUSED = "message_refused"  # the server refuses this one email
    # "Not now", no answer, or a connection that broke, for this one email.
    EMAIL_DEFERRED = "email_deferred"
    MESSAGE_INVALID = "message_invalid"  # MarkX cannot write this one email


# Codes that are about MarkX and the mail server, not about one email or one
# person's address: the next email would fail the same way, so sending waits.
# None of them can come from an address: an address typed by a stranger must
# not hold up everyone else's email.
TROUBLE = frozenset(
    {
        EmailErrorCode.AUTH_FAILED,
        EmailErrorCode.SIGN_IN_NOT_OFFERED,
        EmailErrorCode.RATE_LIMITED,
        EmailErrorCode.PROVIDER_UNAVAILABLE,
        EmailErrorCode.TLS_FAILED,
        EmailErrorCode.TIMEOUT,
        EmailErrorCode.CONNECTION_FAILED,
        EmailErrorCode.SEND_ERROR,
    }
)


class EmailSendError(Exception):
    """The email did not go out, or may not have. `status` is `failed` when
    it certainly did not and `unknown` when the connection broke while the
    email itself was being handed over. The string form carries the code
    only: never the text, an address, the password or the server's words."""

    def __init__(
        self,
        code: EmailErrorCode,
        *,
        status: EmailStatus = EmailStatus.FAILED,
        smtp_code: int | None = None,
        enhanced_code: str | None = None,
    ) -> None:
        super().__init__(code.value)
        self.code = code
        self.status = status
        self.smtp_code = smtp_code
        self.enhanced_code = enhanced_code


@dataclass(frozen=True, slots=True)
class OutgoingEmail:
    """One email, as plain text and as HTML; both say the same."""

    to: str
    subject: str
    text: str
    html: str


class EmailSender(Protocol):
    def send(self, email: OutgoingEmail, *, reference: str) -> None: ...


# ------------------------------------------------------------------ the message


def build_message(
    email: OutgoingEmail, *, sender: str, now: datetime, reply_to: str | None = None
) -> bytes:
    """The email as it goes to the mail server. Text and HTML are UTF-8 in
    base64, so no Amharic letter depends on what a server on the way can
    carry. `Auto-Submitted` tells other programs not to answer it; `reply_to` is where a person's
    answer goes, when that is not the address it came from (D-197)."""
    message = EmailMessage(policy=SMTP_POLICY)
    message["From"] = Address(display_name=SENDER_NAME, addr_spec=sender)
    message["To"] = Address(addr_spec=email.to)
    if reply_to:
        try:
            message["Reply-To"] = Address(addr_spec=reply_to)
        except (ValueError, HeaderParseError):
            # An address that nobody can write to never stops an email: it goes out without it.
            logger.warning("email.reply_to is not an address; the email goes out without it")
    message["Subject"] = email.subject
    message["Date"] = format_datetime(now)
    message["Message-ID"] = make_msgid(domain=sender.rpartition("@")[2])
    message["Auto-Submitted"] = "auto-generated"
    message.set_content(email.text, charset="utf-8", cte="base64")
    message.add_alternative(email.html, subtype="html", charset="utf-8", cte="base64")
    return message.as_bytes(policy=SMTP_POLICY)


# ---------------------------------------------------------------- the SMTP adapter

# Only where RFC 2034 puts it, at the start of the answer: further on it may
# be part of an address the server repeats.
_ENHANCED_CODE = re.compile(rb"([245]\.\d{1,3}\.\d{1,3})(?=\s|$)")
_LEADING_DOT = re.compile(rb"(?m)^\.")
# The mailbox has sent as much as its provider allows in a day (Google's
# "Daily user sending limit exceeded").
_SENDING_LIMIT = "5.4.5"
# "Sign in first", "a wrong password", "another way of signing in is needed".
_SIGN_IN_CODES = frozenset({530, 534, 535, 538})
# How long the goodbye may take: the email's fate is decided by then.
_GOODBYE_SECONDS = 2.0


def _enhanced(reply: object) -> str | None:
    """The three-part status code of RFC 3463 in a reply, and nothing else of it."""
    if not isinstance(reply, bytes):
        return None
    found = _ENHANCED_CODE.match(reply)
    return found.group(1).decode("ascii") if found else None


class _Deadline:
    """One limit for the whole conversation, not one per step of it."""

    def __init__(self, seconds: float) -> None:
        self._end = time.monotonic() + seconds

    def left(self) -> float:
        remaining = self._end - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("the time for this email is over")
        return remaining

    def left_at_least(self, seconds: float) -> float:
        """For a wait that may follow or not: never an error by itself."""
        return max(self._end - time.monotonic(), seconds)


class _TimedAnswers(io.RawIOBase):
    """What the mail server says, read with only the time that is left: a
    server that answers letter by letter gets no more than one that is silent."""

    def __init__(self, conversation: _TimedSmtp) -> None:
        self._conversation = conversation

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        sock = self._conversation.sock
        assert sock is not None
        sock.settimeout(self._conversation.deadline.left())
        return sock.recv_into(buffer)


class _TimedSmtp(smtplib.SMTP):
    """`smtplib.SMTP` with one limit for everything it waits for: each address
    of the server's name, each line it sends and each part of an answer. Only
    looking up the server's name is left to the system's own limit."""

    def __init__(self, deadline: _Deadline, server: str, port: int, our_name: str | None) -> None:
        self.deadline = deadline
        super().__init__(server, port, local_hostname=our_name, timeout=deadline.left())

    def _get_socket(self, host: str, port: int, timeout: float) -> socket.socket:
        problem: OSError | None = None
        places = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        for number, (family, kind, protocol, _, where) in enumerate(places, start=1):
            # An address that says nothing gets half of the time that is left,
            # so the next one has a turn as well: a server's IPv6 address, for
            # example, where the way there is closed. The last gets all of it.
            share = 1.0 if number == len(places) else 0.5
            sock = socket.socket(family, kind, protocol)
            try:
                sock.settimeout(self.deadline.left() * share)
                sock.connect(where)
                sock.settimeout(self.deadline.left())  # for the encryption on port 465
            except OSError as exc:
                sock.close()
                problem = exc
            else:
                return sock
        raise problem or OSError("the server's name has no address")

    def send(self, s: Any) -> None:
        if self.sock is not None:
            self.sock.settimeout(self.deadline.left())
        super().send(s)

    def getreply(self) -> tuple[int, bytes]:
        if self.file is None and self.sock is not None:  # new, or just encrypted
            self.file = io.BufferedReader(_TimedAnswers(self))
        answer = super().getreply()
        if self.sock is not None:  # for the encryption that follows STARTTLS
            self.sock.settimeout(self.deadline.left_at_least(0.001))
        return answer


class _TimedSmtpOverTls(smtplib.SMTP_SSL, _TimedSmtp):
    """The same, encrypted from the first byte (port 465)."""

    def __init__(
        self,
        deadline: _Deadline,
        server: str,
        port: int,
        our_name: str | None,
        tls: ssl.SSLContext,
    ) -> None:
        self.deadline = deadline
        smtplib.SMTP_SSL.__init__(
            self, server, port, local_hostname=our_name, timeout=deadline.left(), context=tls
        )


class SmtpEmailSender:
    """Hands one email at a time to one mail server, signed in and encrypted."""

    def __init__(
        self,
        *,
        address: str,
        server: str,
        port: int,
        password: str,
        timeout_seconds: float,
        our_name: str | None = None,
        tls: ssl.SSLContext | None = None,
        user: str | None = None,
        reply_to: str | None = None,
    ) -> None:
        self._address = address
        # A mail service has a sign-in name of its own (D-197); a mailbox signs in with its address.
        self._user = user or address
        self._reply_to = reply_to
        self._server = server
        self._port = port
        self._password = password
        self._timeout = timeout_seconds
        self._our_name = our_name
        # The system's certificate authorities, the host name checked.
        self._tls = tls or ssl.create_default_context()

    def __repr__(self) -> str:  # never the address or the password
        return f"SmtpEmailSender(port={self._port})"

    def send(self, email: OutgoingEmail, *, reference: str) -> None:
        smtp: _TimedSmtp | None = None
        stage = _Stage.WRITING
        try:
            content = build_message(
                email, sender=self._address, now=datetime.now(UTC), reply_to=self._reply_to
            )
            stage = _Stage.SERVER
            smtp = self._connect(_Deadline(self._timeout))
            self._sign_in(smtp)
            self._step(smtp.mail(self._address), _Step.SENDER)
            # From here on it is about this one email.
            stage = _Stage.EMAIL
            self._step(smtp.rcpt(email.to), _Step.RECIPIENT)
            self._step(smtp.docmd("DATA"), _Step.MESSAGE, yes=3)
            # And from here a connection that breaks leaves it open whether
            # the server took the email: it is never sent a second time then.
            stage = _Stage.HANDING_OVER
            self._step(self._hand_over(smtp, content), _Step.MESSAGE)
        except Exception as exc:
            raise self._explained(exc, reference, stage) from None
        finally:
            _say_goodbye(smtp)

    def _connect(self, deadline: _Deadline) -> _TimedSmtp:
        where = (deadline, self._server, self._port, self._our_name)
        if self._port == IMPLICIT_TLS_PORT:
            return _TimedSmtpOverTls(*where, self._tls)
        smtp = _TimedSmtp(*where)
        try:
            smtp.ehlo_or_helo_if_needed()
            # Refuses a server that does not offer it: nothing but the
            # greeting is ever said to a mail server in the clear.
            smtp.starttls(context=self._tls)
        except BaseException:
            smtp.close()
            raise
        return smtp

    def _sign_in(self, smtp: smtplib.SMTP) -> None:
        """The password is offered once. `smtplib.login` offers a refused one
        again in every way the server lists, and only the last answer is
        seen: "too many attempts" would then hide "a wrong password"."""
        smtp.ehlo_or_helo_if_needed()
        listed = smtp.esmtp_features.get("auth", "").upper().split()
        smtp.user, smtp.password = self._user, self._password
        if "PLAIN" in listed:
            smtp.auth("PLAIN", smtp.auth_plain)
        elif "LOGIN" in listed:
            smtp.auth("LOGIN", smtp.auth_login)
        else:
            raise _NoSignIn

    @staticmethod
    def _step(answer: tuple[int, bytes], step: _Step, *, yes: int = 2) -> None:
        """The first digit decides (RFC 5321, 4.2): a yes, a refusal, or
        something that is no answer to this step at all."""
        code, reply = answer
        if code // 100 == yes:
            return
        if 400 <= code < 600:
            raise _Refused(step, code, _enhanced(reply))
        raise _NoAnswer

    @staticmethod
    def _hand_over(smtp: smtplib.SMTP, content: bytes) -> tuple[int, bytes]:
        body = _LEADING_DOT.sub(b"..", content)
        if not body.endswith(b"\r\n"):
            body += b"\r\n"
        smtp.send(body + b".\r\n")
        return smtp.getreply()

    def _explained(self, exc: Exception, reference: str, stage: _Stage) -> EmailSendError:
        """The error in MarkX's own words. Only codes are logged: the mail
        server's words may repeat an address or part of the email."""
        code, smtp_code, enhanced = _classify(exc, stage)
        # A refusal is an answer: only a connection that broke leaves it open.
        open_question = stage is _Stage.HANDING_OVER and not isinstance(exc, _Refused)
        status = EmailStatus.UNKNOWN if open_question else EmailStatus.FAILED
        logger.warning(
            "email not sent",
            extra={
                "email_error": code.value,
                "email_status": status.value,
                "email_stage": stage.value,
                "email_smtp_code": smtp_code,
                "email_enhanced_code": enhanced,
                "email_exception": type(exc).__name__,
                "email_reference": reference,
            },
        )
        return EmailSendError(code, status=status, smtp_code=smtp_code, enhanced_code=enhanced)


class _Stage(StrEnum):
    """How far an email got when something went wrong: whom that is about."""

    WRITING = "writing"  # MarkX could not write it: about this email
    SERVER = "server"  # connecting, encrypting, signing in: about the server
    EMAIL = "email"  # its address was named: about this email
    HANDING_OVER = "handing_over"  # the same, and the server may have it


class _Step(StrEnum):
    SENDER = "sender"
    RECIPIENT = "recipient"
    MESSAGE = "message"


class _Refused(Exception):
    """The mail server said no to a step."""

    def __init__(self, step: _Step, smtp_code: int, enhanced: str | None) -> None:
        super().__init__(str(smtp_code))
        self.step = step
        self.smtp_code = smtp_code
        self.enhanced = enhanced


class _NoAnswer(smtplib.SMTPException):
    """What the mail server said is neither a yes nor a no."""


class _NoSignIn(smtplib.SMTPException):
    """The mail server offers no way of signing in with a password."""


def _say_goodbye(smtp: _TimedSmtp | None) -> None:
    """Whatever the server answers to QUIT, the email's fate is decided."""
    if smtp is None:
        return
    try:
        if smtp.sock is not None:
            smtp.deadline = _Deadline(_GOODBYE_SECONDS)
            smtp.docmd("QUIT")
    except (OSError, smtplib.SMTPException):
        pass
    finally:
        smtp.close()


# What a "no, never" (5xx) at each step means.
_PERMANENT = {
    # The server does not let MarkX send from its own address at all.
    _Step.SENDER: EmailErrorCode.AUTH_FAILED,
    _Step.RECIPIENT: EmailErrorCode.RECIPIENT_REFUSED,
    _Step.MESSAGE: EmailErrorCode.MESSAGE_REFUSED,
}


def _refusal_code(
    smtp_code: int, enhanced: str | None, permanent: EmailErrorCode, stage: _Stage
) -> EmailErrorCode:
    if enhanced == _SENDING_LIMIT:
        return EmailErrorCode.RATE_LIMITED  # the mailbox's limit, whenever it is said
    if stage is _Stage.SERVER and smtp_code in _SIGN_IN_CODES:
        return EmailErrorCode.AUTH_FAILED
    if 500 <= smtp_code < 600:
        return permanent
    if stage is _Stage.SERVER:
        return EmailErrorCode.PROVIDER_UNAVAILABLE
    return EmailErrorCode.EMAIL_DEFERRED


def _classify(exc: BaseException, stage: _Stage) -> tuple[EmailErrorCode, int | None, str | None]:
    """The code, and the server's numeric codes when it gave any."""
    if stage is _Stage.WRITING:
        # The address or the text cannot be written as an email: the next
        # try would end the same way, and nobody else's email is touched.
        return EmailErrorCode.MESSAGE_INVALID, None, None
    if isinstance(exc, _Refused):
        code = _refusal_code(exc.smtp_code, exc.enhanced, _PERMANENT[exc.step], stage)
        return code, exc.smtp_code, exc.enhanced
    if stage is not _Stage.SERVER:
        # Silence, a hang-up or an error of any kind once the address was
        # named: about this email, whatever it was.
        return EmailErrorCode.EMAIL_DEFERRED, None, None
    if isinstance(exc, smtplib.SMTPResponseException):
        # The greeting, EHLO, STARTTLS or signing in. "Too many sign-ins, try
        # later" (454, 421) is not a wrong password.
        permanent = (
            EmailErrorCode.AUTH_FAILED
            if isinstance(exc, smtplib.SMTPAuthenticationError)
            else EmailErrorCode.PROVIDER_UNAVAILABLE
        )
        enhanced = _enhanced(exc.smtp_error)
        return (
            _refusal_code(exc.smtp_code, enhanced, permanent, stage), exc.smtp_code, enhanced
        )  # fmt: skip
    if isinstance(exc, _NoSignIn):
        return EmailErrorCode.SIGN_IN_NOT_OFFERED, None, None
    if isinstance(exc, (smtplib.SMTPNotSupportedError, ssl.SSLError)):
        # STARTTLS is not offered, or the certificate is not the server's.
        return EmailErrorCode.TLS_FAILED, None, None
    if isinstance(exc, TimeoutError) or isinstance(exc.__context__, TimeoutError):
        return EmailErrorCode.TIMEOUT, None, None
    if isinstance(exc, (smtplib.SMTPException, OSError)):
        return EmailErrorCode.CONNECTION_FAILED, None, None
    return EmailErrorCode.SEND_ERROR, None, None


def _our_name(public_origin: str) -> str | None:
    """How MarkX names itself to the mail server: the site's own host name. A
    bare IP address is written in brackets (RFC 5321, 4.1.3)."""
    host = urlsplit(public_origin).hostname
    if host is None:
        return None
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host
    return f"[{address}]" if address.version == 4 else f"[IPv6:{address}]"


def get_email_sender() -> EmailSender:
    config = get_config()
    if not config.email_on:
        # Every caller checks `email_on` first; this is the barrier should
        # one forget.
        raise RuntimeError("email is switched off (its settings are not all set)")
    assert config.email_address is not None
    assert config.email_smtp_server is not None
    assert config.email_smtp_port is not None
    assert config.email_smtp_password is not None
    return SmtpEmailSender(
        address=config.email_address,
        server=config.email_smtp_server,
        port=config.email_smtp_port,
        password=config.email_smtp_password.get_secret_value(),
        timeout_seconds=config.email_timeout_seconds,
        our_name=_our_name(config.public_origin),
        user=config.email_smtp_user,
        reply_to=_reply_to(),
    )


def _reply_to() -> str | None:
    """Where people's answers go (`email.reply_to`, D-197); empty: to the address that sent."""
    with session_scope() as db:
        return settings_store.get_text(db, "email.reply_to") or None


# ------------------------------------------------------------ delivery records


def address_reference(address: str) -> bytes:
    """What the records keep instead of the address: a keyed hash under the
    server secret. A copy of the database alone does not reveal it."""
    return keyed_hash("account-email", address.strip().lower())


@dataclass(frozen=True, slots=True)
class Counted:
    """Emails of the last 24 hours that count: every one except those that
    certainly did not go out."""

    total: int
    confirmations: int
    notices: int
    orders: int = 0


def counted(db: DbSession, now: datetime) -> Counted:
    row = db.execute(
        select(
            func.count(),
            func.count().filter(EmailRecord.purpose == EmailPurpose.CONFIRM.value),
            func.count().filter(EmailRecord.purpose == EmailPurpose.NOTICE.value),
            func.count().filter(EmailRecord.purpose == EmailPurpose.ORDER.value),
        ).where(
            EmailRecord.created_at > now - TOTAL_WINDOW,
            EmailRecord.status != EmailStatus.FAILED.value,
        )
    ).one()
    return Counted(
        total=int(row[0]), confirmations=int(row[1]), notices=int(row[2]), orders=int(row[3])
    )


# PROVISIONAL (P-172-6): once so much of that part is used, no email about a question goes out any
# more: news of orders comes first (D-172).
QUESTIONS_UNTIL = 0.3
# PROVISIONAL (P-184-4): and once so much is used, no shop gets the figures of its week: they wait for
# a quieter hour (`order_email.WEEK_WAITS`).
WEEK_UNTIL = 0.2
# PROVISIONAL (P-166-2): once so much of the part for news of orders is used, what is left of
# it is only for a shop's new orders.
OTHER_ORDER_NEWS_UNTIL = 0.6


@dataclass(frozen=True, slots=True)
class Parts:
    """How the total for 24 hours is divided (D-166). What nobody is promised, an eighth of it
    or more, is there for links to a new password and for warnings, whatever else goes out."""

    total: int
    confirmations: int
    notices: int
    orders: int
    # Of `orders`: where all news but a shop's new order stops.
    other_order_news: int


def parts(db: DbSession) -> Parts:
    """`email.daily_total` is under 400 with Gmail (P-122-1, `most_a_day`). Confirmations stop earlier
    (`email.daily_confirmations`, P-122-2), so that someone who forgot their password is not
    kept waiting by new accounts, and so do the notices of what changed on an account
    (`email.daily_notices`, P-130-4). News of orders have a part of their own
    (`email.daily_order_news`, P-166-1): at most a third, and confirmations leave it free.

    The three numbers are parts of 399. With a mail service that takes more, they grow in the same
    measure as the total (D-197)."""
    total = min(settings_store.get_int(db, "email.daily_total"), settings_store.most_emails_a_day())

    def part(key: str) -> int:
        written = settings_store.get_int(db, key)
        most = settings_store.GMAIL_A_DAY
        return written if total <= most else math.ceil(written * total / most)

    notices = part("email.daily_notices")
    orders = min(part("email.daily_order_news"), total // 3)
    kept = total // 8
    confirmations = min(
        part("email.daily_confirmations"),
        max(total - orders - min(notices, (total + 1) // 8) - kept, 0),
    )
    return Parts(
        total=total,
        confirmations=confirmations,
        # Whatever staff choose here: links for a forgotten password keep their place.
        notices=min(notices, max(total - orders - confirmations - kept, 0)),
        orders=orders,
        other_order_news=min(orders, math.ceil(orders * OTHER_ORDER_NEWS_UNTIL)),
    )


def has_room(
    db: DbSession, purpose: EmailPurpose, now: datetime, *, first: bool = False,
    last: bool = False, week: bool = False,
) -> bool:  # fmt: skip
    """Whether one more email for `purpose` fits its part of the last 24 hours (`parts`).
    `first`: a shop's new order, which comes before all other news of orders. `last`: a question
    to a shop, which comes after all of it. `week`: the figures of a shop's week, the very last."""
    used, part = counted(db, now), parts(db)
    if used.total >= part.total:
        return False
    if purpose is EmailPurpose.CONFIRM:
        return used.confirmations < part.confirmations
    if purpose is EmailPurpose.NOTICE:
        return used.notices < part.notices
    if purpose is EmailPurpose.ORDER:
        if last or week:
            until = WEEK_UNTIL if week else QUESTIONS_UNTIL
            return used.orders < min(math.ceil(part.orders * until), part.orders)
        return used.orders < (part.orders if first else part.other_order_news)
    return True


class NoRoom(StrEnum):
    """Why no email may go out now."""

    TOTAL = "total"  # the total for 24 hours is used up
    ACCOUNT = "account"  # this account had its share


# PROVISIONAL (P-122-5): emails in 24 hours above the account's share, kept for
# what is asked for in a browser that has signed in to the account before:
# strangers can use up the share, never these.
KEPT_FOR_KNOWN_BROWSERS = 5
# PROVISIONAL (P-130-5): notices of what changed (D-130) one account gets by
# email in 24 hours. They have this count of their own, so that whoever is in
# somebody's account cannot use up the links its owner needs to get it back.
NOTICES_PER_ACCOUNT_PER_DAY = 5
# None of these takes a place among the links somebody asks for.
_NOTICES = (EmailPurpose.NOTICE.value, EmailPurpose.WARNING.value, EmailPurpose.ORDER.value)


def account_has_room(
    db: DbSession, user_id: uuid.UUID, now: datetime, *, known_browser: bool
) -> bool:
    """Whether one more email about this account fits its share of 24 hours
    (`auth.email_per_account_per_day`, P-122-5)."""
    used = db.scalar(
        select(func.count())
        .select_from(EmailRecord)
        .where(
            EmailRecord.user_id == user_id,
            EmailRecord.purpose.not_in(_NOTICES),
            EmailRecord.created_at > now - TOTAL_WINDOW,
            EmailRecord.status != EmailStatus.FAILED.value,
        )
    )
    share = settings_store.get_int(db, "auth.email_per_account_per_day")
    return int(used or 0) < share + (KEPT_FOR_KNOWN_BROWSERS if known_browser else 0)


def _notices_have_room(db: DbSession, user_id: uuid.UUID, now: datetime) -> bool:
    used = db.scalar(
        select(func.count())
        .select_from(EmailRecord)
        .where(
            EmailRecord.user_id == user_id,
            EmailRecord.purpose == EmailPurpose.NOTICE.value,
            EmailRecord.created_at > now - TOTAL_WINDOW,
            EmailRecord.status != EmailStatus.FAILED.value,
        )
    )
    return int(used or 0) < NOTICES_PER_ACCOUNT_PER_DAY


def reserve(
    db: DbSession,
    *,
    purpose: EmailPurpose,
    address: str,
    user_id: uuid.UUID | None,
    now: datetime,
    known_browser: bool = False,
    first: bool = False,
    last: bool = False,
    week: bool = False,
) -> EmailRecord | NoRoom:
    """Take one place in the total: a `pending` record, added to the session.
    The caller commits before it sends. The advisory lock makes two workers
    wait for each other here, so they never take the last place twice."""
    db.execute(select(func.pg_advisory_xact_lock(_TOTAL_LOCK, 0)))
    if not has_room(db, purpose, now, first=first, last=last, week=week):
        return NoRoom.TOTAL
    if user_id is not None and not (
        _notices_have_room(db, user_id, now)
        if purpose is EmailPurpose.NOTICE
        else purpose in (EmailPurpose.WARNING, EmailPurpose.ORDER)
        or account_has_room(db, user_id, now, known_browser=known_browser)
    ):
        return NoRoom.ACCOUNT
    record = EmailRecord(
        id=uuid7(),
        purpose=purpose.value,
        user_id=user_id,
        email_ref=address_reference(address),
        status=EmailStatus.PENDING.value,
        created_at=now,
    )
    db.add(record)
    return record


def send_reserved(record_id: uuid.UUID, sender: EmailSender, email: OutgoingEmail) -> None:
    """Send one email whose `pending` record is committed, then store and
    commit the outcome. Raises `EmailSendError` when it did not go out."""
    try:
        sender.send(email, reference=str(record_id))
    except EmailSendError as exc:
        _finish(record_id, exc.status, exc.code)
        raise
    except Exception as exc:
        # An adapter bug must not leave the record pending; only the error's
        # kind is logged, since its words may repeat the address or the text.
        logger.error(
            "the email adapter raised",
            extra={"email_reference": str(record_id), "email_exception": type(exc).__name__},
        )
        _finish(record_id, EmailStatus.UNKNOWN, EmailErrorCode.SEND_ERROR)
        raise EmailSendError(EmailErrorCode.SEND_ERROR, status=EmailStatus.UNKNOWN) from None
    _finish(record_id, EmailStatus.ACCEPTED, None)


def _finish(record_id: uuid.UUID, status: EmailStatus, code: EmailErrorCode | None) -> None:
    with session_scope() as db:
        record = db.get(EmailRecord, record_id, with_for_update=True)
        if record is None:
            return
        record.status = status.value
        record.error_code = code.value if code is not None else None
        record.completed_at = datetime.now(UTC)


# --------------------------------------------------------------- waiting after trouble

# Minutes to wait after so many failures in a row that are about the server.
_PAUSE_STEPS = (1, 2, 4, 8, 16, 30)
# A wrong app password stays wrong until someone renews it; trying it often
# can lock the mailbox. The provider's own limit frees up over hours.
_PAUSE_AT_LEAST = {
    EmailErrorCode.AUTH_FAILED.value: timedelta(minutes=10),
    EmailErrorCode.SIGN_IN_NOT_OFFERED.value: timedelta(minutes=10),
    EmailErrorCode.RATE_LIMITED.value: timedelta(minutes=60),
}
TROUBLE_VALUES = frozenset(code.value for code in TROUBLE)


def recent_attempts(db: DbSession, limit: int) -> list[tuple[str | None, datetime]]:
    """The error code (None: accepted) and the end of the newest attempts the
    mail server was asked to take, newest first. An email MarkX could not
    write says nothing about the server."""
    rows = db.execute(
        select(EmailRecord.error_code, EmailRecord.completed_at)
        .where(
            EmailRecord.completed_at.is_not(None),
            EmailRecord.error_code.is_distinct_from(EmailErrorCode.MESSAGE_INVALID.value),
        )
        .order_by(EmailRecord.completed_at.desc(), EmailRecord.id.desc())
        .limit(limit)
    ).all()
    return [(code, ended) for code, ended in rows if ended is not None]


def not_sent_since_the_last(db: DbSession, now: datetime) -> list[ColumnElement[bool]]:
    """What picks the emails that did not go out, since the last one that did:
    they are why the alert `email.failures` is open (`ops.checks`). The daily
    clean-up leaves them alone (`ops.retention`), however old they are, so
    that only an email that goes out ends the alert."""
    went_out = db.scalar(
        select(func.max(EmailRecord.completed_at)).where(
            EmailRecord.status == EmailStatus.ACCEPTED.value, EmailRecord.completed_at <= now
        )
    )
    return [
        EmailRecord.error_code.is_not(None),
        # That the server refuses one address says nothing about MarkX.
        EmailRecord.error_code != EmailErrorCode.RECIPIENT_REFUSED.value,
        EmailRecord.completed_at <= now,
        *([] if went_out is None else [EmailRecord.completed_at > went_out]),
    ]


@dataclass(frozen=True, slots=True)
class Pause:
    until: datetime
    length: timedelta


def pause(db: DbSession, now: datetime) -> Pause | None:
    """The wait in which no email is tried, after failures that say the mail
    server takes nothing from MarkX now; None when one may be. An email the
    server accepted, or did not take for a reason of its own, ends the wait:
    the server let MarkX in for it."""
    failures: list[tuple[str, datetime]] = []
    for code, ended in recent_attempts(db, len(_PAUSE_STEPS)):
        if code is None or code not in TROUBLE_VALUES:
            break
        failures.append((code, ended))
    if not failures:
        return None
    newest_code, newest_end = failures[0]
    wait = max(
        timedelta(minutes=_PAUSE_STEPS[len(failures) - 1]),
        _PAUSE_AT_LEAST.get(newest_code, timedelta(0)),
    )
    until = newest_end + wait
    return Pause(until, wait) if until > now else None


# How long one email waits that the mail server did not take for a reason of
# its own ("not now" for this address, no answer to it): after the last wait
# it is given up. Everyone else's email goes on meanwhile.
DEFERRED_WAITS = tuple(timedelta(minutes=minutes) for minutes in (5, 15, 45, 120))


@dataclass(frozen=True, slots=True)
class Again:
    when: datetime
    # How often the mail server did not take this email for its own reasons.
    deferred: int


def when_again(db: DbSession, code: EmailErrorCode, deferred: int) -> Again | None:
    """When to try an email again that certainly did not go out; None: never."""
    now = datetime.now(UTC)
    if code in TROUBLE:
        # The mail server takes nothing from MarkX: this email and every other
        # one waits until that is over.
        wait = pause(db, now)
        return Again(wait.until if wait is not None else now + timedelta(minutes=1), deferred)
    if code is not EmailErrorCode.EMAIL_DEFERRED:
        return None  # refused for good, or not to be written: the same next time
    if deferred >= len(DEFERRED_WAITS):
        return None
    return Again(now + DEFERRED_WAITS[deferred], deferred + 1)

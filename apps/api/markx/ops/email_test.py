"""One test email, to see that this server can send email (D-122).

    python -m markx.ops.email_test ADDRESS

It goes the way every email of MarkX goes: the same settings, mail server,
total for 24 hours and delivery record, in English and Amharic. Exit 0 only
when the mail server took it; exit 1, with what to do in words, when it did
not. That it was taken is the last thing MarkX hears: whether it arrived can
only be seen in the inbox of ADDRESS (look in the spam folder too). It is
tried at once, whatever went wrong before, and only once.

On the server: `infra/production/deploy.sh email-test ADDRESS`
(docs/DEPLOYMENT.md, "Email"). It prints no address and no password.
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime

from pydantic import ValidationError

from markx.accounts.passwords import parse_email
from markx.core import settings_store
from markx.core.brand import BRAND, named
from markx.core.config import get_config
from markx.core.db import session_scope
from markx.core.errors import AppError
from markx.core.logging import configure_logging
from markx.notifications import email, email_texts, genuine
from markx.notifications.email import EmailErrorCode
from markx.notifications.models import EmailPurpose, EmailStatus

EXIT_NOT_SENT = 1

WHAT_TO_DO: dict[EmailErrorCode, str] = named(
    {
        EmailErrorCode.AUTH_FAILED: (
            "the mail server does not accept the mailbox and its app password. Check "
            "MARKX_EMAIL_ADDRESS, then make a new app password for that mailbox and put it in "
            "MARKX_EMAIL_SMTP_PASSWORD. (With a mail service: its own sign-in name belongs in "
            "MARKX_EMAIL_SMTP_USER, and it must know the address or its domain.) An app "
            "password ends when the mailbox's own password is changed, and needs 2-step "
            "verification to stay on."
        ),
        EmailErrorCode.SIGN_IN_NOT_OFFERED: (
            "the mail server was reached, but it offers no signing in with a password. Check "
            "MARKX_EMAIL_SMTP_SERVER and MARKX_EMAIL_SMTP_PORT."
        ),
        EmailErrorCode.RATE_LIMITED: (
            "the mailbox has sent as much as its provider allows for now. Try again tomorrow."
        ),
        EmailErrorCode.PROVIDER_UNAVAILABLE: (
            "the mail server says: not now, try again later. Try again in some minutes. If it keeps "
            "saying so, sign in to the mailbox in a browser and look for a message from the provider."
        ),
        EmailErrorCode.TLS_FAILED: (
            "the connection could not be encrypted, so neither the mailbox nor its password was "
            "said. Check MARKX_EMAIL_SMTP_SERVER and MARKX_EMAIL_SMTP_PORT: 587 for STARTTLS, 465 "
            "for TLS."
        ),
        EmailErrorCode.TIMEOUT: (
            "the mail server did not answer in time. Check MARKX_EMAIL_SMTP_SERVER and "
            "MARKX_EMAIL_SMTP_PORT, and that this server may connect out to that port."
        ),
        EmailErrorCode.CONNECTION_FAILED: (
            "the mail server could not be reached. Check MARKX_EMAIL_SMTP_SERVER and "
            "MARKX_EMAIL_SMTP_PORT, and that this server may connect out to that port."
        ),
        EmailErrorCode.RECIPIENT_REFUSED: "the mail server refuses the address you gave. Check it.",
        EmailErrorCode.EMAIL_DEFERRED: (
            "the mail server accepted the mailbox and its password, but did not take this email just "
            "now. Check the address you gave, or try another one, or try again in some minutes."
        ),
        EmailErrorCode.MESSAGE_REFUSED: (
            "the mail server refuses the email itself. Sign in to the mailbox in a browser and look "
            "for a message from the provider."
        ),
        EmailErrorCode.MESSAGE_INVALID: "[[brand]] cannot write an email to the address you gave.",
        EmailErrorCode.SEND_ERROR: "something went wrong inside [[brand]]: the line above says what kind.",
    }
)


def _say(text: str) -> None:
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


def _not_sent(why: str) -> int:
    _say(f"NOT SENT: {why}")
    return EXIT_NOT_SENT


def _refused_settings(exc: ValidationError) -> str:
    """Which settings, and why, in the words of `Config`: never a value."""
    said = [
        error["msg"].removeprefix("Value error, ")
        if error["type"] == "value_error"
        else f"MARKX_{'_'.join(str(part) for part in error['loc']).upper()}: {error['msg']}"
        for error in exc.errors(include_url=False, include_context=False, include_input=False)
    ]
    return "; ".join(said)


def send_test(raw_address: str) -> int:
    try:
        config = get_config()
    except ValidationError as exc:
        return _not_sent(f"a setting of this server is not right: {_refused_settings(exc)}.")
    configure_logging(config.log_level)
    if not config.email_on:
        return _not_sent(
            "email is OFF on this server. Not set: "
            + ", ".join(config.email_settings_missing)
            + '. See docs/DEPLOYMENT.md, "Email".'
        )
    try:
        address = parse_email(raw_address)
    except AppError:
        return _not_sent("that is not an email address, such as name@example.com.")
    with session_scope() as db:
        reserved = email.reserve(
            db, purpose=EmailPurpose.TEST, address=address, user_id=None, now=datetime.now(UTC)
        )
        if isinstance(reserved, email.NoRoom):
            return _not_sent(
                f"{BRAND} has sent all the emails it may send in 24 hours "
                "(the setting email.daily_total)."
            )
        record_id = reserved.id
        message = email_texts.test_email(
            to=address, language="en", contact=settings_store.get_text(db, "support.contact"),
            origin=config.public_origin,
        )  # fmt: skip
    try:
        email.send_reserved(record_id, email.get_email_sender(), message)
    except email.EmailSendError as exc:
        if exc.status is EmailStatus.UNKNOWN:
            _say(
                "NOT CERTAIN: the mail server had the email, but its answer never came. Look in "
                "the inbox of the address you gave, and in its spam folder. If nothing arrives, "
                "try again in some minutes."
            )
            return EXIT_NOT_SENT
        codes = " ".join(str(c) for c in (exc.smtp_code, exc.enhanced_code) if c is not None)
        why = WHAT_TO_DO[exc.code] + (f" (The mail server's code: {codes}.)" if codes else "")
        return _not_sent(why)
    _say(
        "SENT: the mail server took the test email. Now look in the inbox of the address you "
        "gave, and in its spam folder: only there can you see that it arrived."
    )
    _say(f"Links in {BRAND}'s emails open {config.public_origin} (MARKX_PUBLIC_ORIGIN).")
    _say(_genuine())
    return 0


def _genuine() -> str:
    """What the domain says about these emails (D-197)."""
    seen = genuine.now(fresh=True)
    if seen is None:
        return "GENUINE: nothing to look at: it was not sent from the site's own domain."
    if seen.missing:
        return "GENUINE: NOT YET. Missing at the domain: " + "; ".join(seen.missing)
    if seen.unseen:
        return "GENUINE: NOT KNOWN: the names of the domain could not be asked for. Try again."
    if seen.unnamed:
        return (
            "GENUINE: SPF and DMARC are there. DKIM: enter how the mail service calls its lines "
            "(what stands before ._domainkey) in MARKX_EMAIL_DKIM."
        )
    return "GENUINE: yes: SPF, DKIM and DMARC stand at the domain."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m markx.ops.email_test",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("address", help="the email address the test goes to: one you can read")
    return send_test(parser.parse_args(argv).address)


if __name__ == "__main__":
    sys.exit(main())

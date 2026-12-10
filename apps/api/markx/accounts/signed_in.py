"""What every successful sign-in does (D-119; the fixes of the outside
review of pull request #27).

* The browser becomes known to the account (`browsers`): from then on,
  other people's wrong attempts never lock it out of that account (D1).
* A staff recovery request waiting for the account is cancelled: the owner
  is here and needs no code (D2, `recovery_codes`).

Called by signing in with a password, a new account, an SMS code, Telegram
on the website and the Mini App. Not by the use of a staff code itself,
which marks that code used.
"""

from __future__ import annotations

import contextlib
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from markx.accounts import browsers, recovery_codes
from markx.accounts.models import User
from markx.audit.service import Actor
from markx.core import ratelimit
from markx.core import settings_store as settings
from markx.core.errors import RateLimited


def browser_attempts_bucket(reference: str) -> str:
    """A known browser's own email sign-in attempts (P-119-5, `passwords`)."""
    return f"password:browser:{reference}"


def remember_browser(db: Session, user: User, token: str | None, now: datetime) -> None:
    if token is None:
        return
    if browsers.remember(db, user.id, token, now):
        # The browser's own count starts with this sign-in, so a browser is
        # held to the same number of attempts an hour from the start.
        with contextlib.suppress(RateLimited):
            ratelimit.hit(
                browser_attempts_bucket(browsers.reference(token)),
                settings.get_int(db, "auth.password_attempts_per_ip_per_hour"),
                timedelta(hours=1),
            )


def after_sign_in(
    db: Session, user: User, *, browser_token: str | None, now: datetime, actor: Actor
) -> None:
    remember_browser(db, user, browser_token, now)
    recovery_codes.cancel_on_sign_in(db, user.id, now, actor)

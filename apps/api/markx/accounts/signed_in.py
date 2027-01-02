"""What every successful sign-in does (D-119; the fixes of the outside
review of pull request #27).

* The browser becomes known to the account (`browsers`): from then on,
  other people's wrong attempts never lock it out of that account (D1).
* The owner is told of a new sign-in (D-130): when the browser has not signed
  in to the account before, or somebody is signed in to it elsewhere too.
  Never of the sign-in that made the account.
* What this browser had hidden without an account is the account's from now on (D-216).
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
from markx.notifications import security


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
    db: Session,
    user: User,
    *,
    browser_token: str | None,
    now: datetime,
    actor: Actor,
    is_new_account: bool = False,
    signed_in_elsewhere: bool = False,
    tell_owner: bool = True,
) -> None:
    """`tell_owner`: not for the Mini App, which signs in by itself each time it
    is opened inside the owner's own Telegram, nor for a new password chosen
    with a link, which the owner is told of in words of its own."""
    if (
        tell_owner
        and not is_new_account
        and (signed_in_elsewhere or not browsers.is_known(db, user.id, browser_token, now))
    ):
        security.tell(db, user, security.NEW_SIGN_IN)
    remember_browser(db, user, browser_token, now)
    recovery_codes.cancel_on_sign_in(db, user.id, now, actor)
    if browser_token is not None:
        from markx.saying_no import service as saying_no  # it reads orders, which read accounts

        saying_no.into_the_account(db, user.id, browser_token)

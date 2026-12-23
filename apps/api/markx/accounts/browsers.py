"""Known browsers (D-119; the fix of the outside review's D1, the lesson of M3).

A browser that has signed in to an account successfully is *known* to that
account. Other people's wrong attempts never lock it out of that account:
its own attempts are counted on their own, and it is never slowed when an
account is under attack. Before this, twenty wrong passwords from strangers
shut the real owner out everywhere for an hour (D1).

* The browser carries a random token in the `markx_browser` cookie: HttpOnly,
  `SameSite=Lax`, sent only to the sign-in routes (`/api/v1/auth`). MarkX keeps
  a keyed hash of it (`known_browsers`), never the token, and never says
  whether a token is known.
* A token is made the first time a browser signs in or asks for an SMS code
  (`accounts.router`). It becomes known to an account only when that account
  signs in in it, and stays known `auth.known_browser_days` (PROVISIONAL
  P-119-15) after its last sign-in there; `retention.prune` deletes it then.
* One browser may be known to several accounts (a family computer); each
  account knows it on its own.
* The cookie proves nothing by itself: it never signs anyone in. It only
  decides whose attempts a refusal counts. A stolen cookie is no help without
  the password, and the browser's own wrong attempts still pause it.
"""

from __future__ import annotations

import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from markx.accounts.models import KnownBrowser
from markx.core import settings_store
from markx.core.security import keyed_hash

COOKIE = "markx_browser"
# Sent only to the sign-in routes: no other request needs it.
COOKIE_PATH = "/api/v1/auth"
# `secrets.token_urlsafe(32)`: 43 characters of the URL-safe alphabet.
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
# A user id that no account has, so an unknown address does the same work.
_NOBODY = uuid.UUID(int=0)


def presented(raw: str | None) -> str | None:
    """The token from the cookie, or None when there is none or it is not one."""
    return raw if raw is not None and _TOKEN.fullmatch(raw) else None


def new_token() -> str:
    return secrets.token_urlsafe(32)


def browser_hash(token: str) -> bytes:
    return keyed_hash("known-browser", token)


def reference(token: str) -> str:
    """The browser in a rate-limit bucket's name: part of the keyed hash, never the token."""
    return browser_hash(token).hex()[:32]


def kept_days(db: Session) -> int:
    return settings_store.get_int(db, "auth.known_browser_days")


def is_known(db: Session, user_id: uuid.UUID | None, token: str | None, now: datetime) -> bool:
    """Whether the browser with `token` has signed in to `user_id` within the
    kept period. The same query runs for an unknown account, so the time it
    takes says nothing."""
    if token is None:
        return False
    found = db.scalar(
        select(KnownBrowser.id).where(
            KnownBrowser.user_id == (user_id or _NOBODY),
            KnownBrowser.browser_hash == browser_hash(token),
            KnownBrowser.last_signed_in_at > now - timedelta(days=kept_days(db)),
        )
    )
    return user_id is not None and found is not None


def remember(db: Session, user_id: uuid.UUID, token: str, now: datetime) -> bool:
    """Record a successful sign-in of `user_id` in this browser. Returns
    whether the browser was new to the account."""
    known_before = is_known(db, user_id, token, now)
    db.execute(
        pg_insert(KnownBrowser)
        .values(user_id=user_id, browser_hash=browser_hash(token), last_signed_in_at=now)
        .on_conflict_do_update(
            index_elements=[KnownBrowser.user_id, KnownBrowser.browser_hash],
            set_={"last_signed_in_at": now},
        )
    )
    return not known_before


def forget_all(db: Session, user_id: uuid.UUID) -> None:
    """No browser is known to this account any more (D-131): somebody else had
    it. The rows go with the old ones (`forget_old`)."""
    db.execute(
        update(KnownBrowser)
        .where(KnownBrowser.user_id == user_id)
        .values(last_signed_in_at=datetime.fromtimestamp(0, UTC))
    )


def forget_old(db: Session, now: datetime) -> int:
    """For `retention.prune`: browsers not signed in for the kept period."""
    result = db.execute(
        delete(KnownBrowser).where(
            KnownBrowser.last_signed_in_at <= now - timedelta(days=kept_days(db))
        )
    )
    return int(getattr(result, "rowcount", 0) or 0)

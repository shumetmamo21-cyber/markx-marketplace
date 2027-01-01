"""What MarkX asks Google, and what it believes of the answer (D-205).

The plain way for a server (OpenID Connect, "authorization code"): the browser goes to Google with a
word of ours, comes back with a code, and this server alone changes the code for an answer, with its
own secret and with a proof that only whoever began can give (PKCE).

**Why the answer's signature is not looked at:** it comes straight from Google's own address over
HTTPS, in the answer to this server's own question, which the standard takes as proof of who wrote it
(OpenID Connect Core, 3.1.3.7, point 6). An answer that came through the browser would need it.
Everything else in it is looked at: who made it, for whom, until when, and for which question.

**An address for which Google itself vouches** is one of Gmail, or one of a company or school whose
addresses are run by Google (`hd`). Of any other address Google knows only that somebody confirmed it
there once; whose it is today Google does not know, and says so in its own documents.

Nothing that comes from Google or goes to it is written into the log.
"""

from __future__ import annotations

import base64
import binascii
import http.client
import json
import logging
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from markx.core.botcheck import MAX_RESPONSE_BYTES, urllib_transport
from markx.core.config import get_config

logger = logging.getLogger("markx.accounts.google")

ASK_AT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_AT = "https://oauth2.googleapis.com/token"  # noqa: S105 (an address)
MADE_BY = frozenset({"https://accounts.google.com", "accounts.google.com"})
SCOPE = "openid email profile"
GMAIL = "@gmail.com"
TIMEOUT_SECONDS = 8.0
# A clock that runs a little wrong, here or there.
LEEWAY = timedelta(minutes=2)
A_DAY = timedelta(days=1)
MAX_CODE_LENGTH = 2048

Transport = Callable[[str, dict[str, str], float], tuple[int, bytes]]


class GoogleAway(Exception):
    """Google did not answer, or not in words that this server knows."""


class GoogleRefused(Exception):
    """Google does not know this code, or its answer is not for this question."""


@dataclass(frozen=True, slots=True)
class Person:
    """Who came back, as Google says."""

    sub: str
    email: str
    # Google itself vouches for the address (see above).
    vouched: bool
    name: str | None


def available() -> bool:
    return get_config().google_on


def _at(path: str, real: str, *, from_here: bool = False) -> str:
    """A played Google has one address for the browser and may have another one for this server,
    which then stands behind it: in the journeys the server is in a container."""
    played = (get_config().google_played_at or "").split()
    return f"{played[-1 if from_here else 0]}{path}" if played else real


def back_at() -> str:
    """Where Google sends the browser back to. The same words stand in the founder's Google account."""
    return f"{get_config().public_origin}/google"


def address(*, state: str, nonce: str, challenge: str, language: str) -> str:
    """The page at Google. It always asks which account: a phone is often shared."""
    asked = {
        "client_id": str(get_config().google_client_id),
        "redirect_uri": back_at(),
        "response_type": "code",
        "scope": SCOPE,
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account",
        "hl": language,
    }
    return f"{_at('/auth', ASK_AT)}?{urllib.parse.urlencode(asked)}"


def _claims(token: object) -> dict[str, Any]:
    parts = token.split(".") if isinstance(token, str) else []
    if len(parts) != 3:
        raise GoogleAway("no answer about a person")
    try:
        said = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
    except (binascii.Error, ValueError, RecursionError) as exc:
        raise GoogleAway("an answer that cannot be read") from exc
    if not isinstance(said, dict):
        raise GoogleAway("an answer that cannot be read")
    return said


def person(said: dict[str, Any], *, nonce: str, now: datetime) -> Person:
    """Who it is, or `GoogleRefused` if anything of it is not for this very question."""
    ours = str(get_config().google_client_id)
    for_whom = said.get("aud")
    until = said.get("exp")
    if (
        said.get("iss") not in MADE_BY
        or (for_whom != ours and for_whom != [ours])
        or said.get("azp", ours) != ours
        or not isinstance(until, int | float)
        # Good for an hour; what is no time at all ("NaN", a number without an end) is refused too.
        or not (now - LEEWAY).timestamp() <= until <= (now + A_DAY).timestamp()
        or said.get("nonce") != nonce
    ):
        raise GoogleRefused("not for this question")
    sub, email = said.get("sub"), said.get("email")
    if not isinstance(sub, str) or not 1 <= len(sub) <= 255 or not isinstance(email, str):
        raise GoogleRefused("nobody is named")
    # Both ways of writing it are in Google's documents.
    if said.get("email_verified") not in (True, "true"):
        raise GoogleRefused("an address that nobody confirmed there")
    email = email.strip().lower()
    runs_it = said.get("hd")
    name = said.get("name")
    return Person(
        sub=sub,
        email=email,
        vouched=email.endswith(GMAIL) or (isinstance(runs_it, str) and bool(runs_it)),
        name=name if isinstance(name, str) and name.strip() else None,
    )


# The way to Google; the tests put their own here.
transport: Transport = urllib_transport


def ask_who(code: str, *, verifier: str, nonce: str, now: datetime) -> Person:
    """Change the code for an answer. Once: Google takes no code twice."""
    config = get_config()
    assert config.google_client_secret is not None
    fields = {
        "code": code,
        "client_id": str(config.google_client_id),
        "client_secret": config.google_client_secret.get_secret_value(),
        "redirect_uri": back_at(),
        "grant_type": "authorization_code",
        "code_verifier": verifier,
    }
    try:
        status, body = transport(_at("/token", TOKEN_AT, from_here=True), fields, TIMEOUT_SECONDS)
    except (OSError, ValueError, http.client.HTTPException) as exc:
        logger.warning("google did not answer", extra={"why": type(exc).__name__})
        raise GoogleAway("no answer") from exc
    if status in (400, 401, 403):
        # "invalid_client" is ours to repair, everything else the person's to begin again.
        ours = b"invalid_client" in body or b"redirect_uri_mismatch" in body
        logger.log(
            logging.ERROR if ours else logging.INFO, "google refused a sign-in",
            extra={"status": status, "ours": ours},
        )  # fmt: skip
        raise GoogleAway("our words are wrong") if ours else GoogleRefused("no such code")
    if status != 200 or len(body) > MAX_RESPONSE_BYTES:
        logger.warning("google did not answer", extra={"status": status})
        raise GoogleAway("no good answer")
    try:
        answer = json.loads(body)
    except (ValueError, RecursionError) as exc:
        raise GoogleAway("an answer that cannot be read") from exc
    return person(
        _claims(answer.get("id_token") if isinstance(answer, dict) else None), nonce=nonce, now=now
    )

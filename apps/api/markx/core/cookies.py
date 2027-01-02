"""The cookies of this site, each bound to exactly its one address (F-33, D-197).

On a server with HTTPS every name begins with `__Host-`. A browser takes such a cookie only from the
address itself, over HTTPS, for all of it, and gives it back to that address alone: no other site
under the same domain, not even `www.`, can put one there or read it. A laptop has no HTTPS, and a
browser would refuse them there: they have their plain names.

The website reads some of them too: `apps/web/src/lib/cookies.ts` has the same names.
"""

from __future__ import annotations

from typing import Literal

from fastapi import Request, Response

from markx.core.config import get_config

Base = Literal[
    "session",
    "csrf",
    "cart",
    "browser",
    "reading",
    "tg_sign_in",
    "tg_app",
    "in_tg",
    "shell",
    "google",
    "hides",
]


def name_of(cookie: Base) -> str:
    return f"__Host-{cookie}" if get_config().cookie_secure else f"markx_{cookie}"


def read(request: Request, cookie: Base) -> str | None:
    return request.cookies.get(name_of(cookie))


def put(
    response: Response, cookie: Base, value: str, *, max_age: int,
    for_scripts: bool = False, samesite: Literal["lax", "strict"] = "lax",
) -> None:  # fmt: skip
    """`for_scripts`: a page's own scripts may read it; no other cookie is for them."""
    response.set_cookie(
        name_of(cookie), value, max_age=max_age, path="/", secure=get_config().cookie_secure,
        httponly=not for_scripts, samesite=samesite,
    )  # fmt: skip


def drop(response: Response, cookie: Base) -> None:
    """With the same marks as it was given: a browser ignores anything else about such a name."""
    response.delete_cookie(name_of(cookie), path="/", secure=get_config().cookie_secure)

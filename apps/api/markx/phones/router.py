"""The routes of news on a phone (D-203). An order without an account has its own beside the other
places where it is kept (`orders/router.py`)."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response

from markx.accounts.deps import CurrentPrincipal, OptionalPrincipal
from markx.accounts.models import User
from markx.core.http import Db, client_ip
from markx.core.schemas import Ok
from markx.notifications import reach
from markx.phones import service
from markx.phones.schemas import PhoneHereIn, PhoneMovedIn, PhoneOut, PhoneYesIn

router = APIRouter(prefix="/phone", tags=["account"])


def _out(db: Db, user: User | None, endpoint: str | None) -> PhoneOut:
    if user is None:
        return PhoneOut(key=service.public_key(db))
    return PhoneOut(
        key=service.public_key(db),
        on=endpoint is not None and service.is_on_here(db, user, endpoint),
        first=reach.of(db, user).by,
    )


@router.get("", response_model=PhoneOut)
def news_on_phones(principal: OptionalPrincipal, response: Response, db: Db) -> PhoneOut:
    """Whether news can come to phones, and what a browser needs to say yes."""
    response.headers["Cache-Control"] = "no-store"
    return _out(db, principal.user if principal is not None else None, None)


@router.post("/here", response_model=PhoneOut)
def news_on_this_phone(body: PhoneHereIn, principal: CurrentPrincipal, db: Db) -> PhoneOut:
    """The same, for this browser: its own address is not written into a link."""
    return _out(db, principal.user, body.endpoint)


@router.post("/yes", response_model=PhoneOut)
def yes_to_news_on_this_phone(
    body: PhoneYesIn, request: Request, principal: CurrentPrincipal, db: Db
) -> PhoneOut:
    """News of this account come to this browser, for as long as it is signed in there."""
    service.count_network(client_ip(request))
    service.yes_for_account(db, principal.user, principal.session, body.given(), body.language)
    return _out(db, principal.user, body.endpoint)


@router.post("/no", response_model=PhoneOut)
def no_news_on_this_phone(body: PhoneHereIn, principal: CurrentPrincipal, db: Db) -> PhoneOut:
    service.no(db, principal.user, body.endpoint)
    return _out(db, principal.user, body.endpoint)


@router.post("/moved", response_model=Ok)
def this_phone_has_another_address(body: PhoneMovedIn, request: Request, db: Db) -> Ok:
    """The browser changed its own address and says so by itself, without its owner."""
    service.count_network(client_ip(request))
    service.moved(db, body.before, body.given())
    return Ok()

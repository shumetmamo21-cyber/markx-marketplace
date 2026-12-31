"""The routes of deleting the own account, or an order made without one (D-204)."""

from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response

from markx.accounts.deps import CurrentPrincipal
from markx.accounts.models import AccountDeletion
from markx.core.errors import NotFound
from markx.core.http import Db
from markx.leaving import service
from markx.leaving.schemas import LeavingIn, LeavingOut
from markx.orders import service as orders
from markx.orders.models import Order

router = APIRouter()


def _out(row: AccountDeletion | None, found: service.InTheWay) -> LeavingOut:
    return LeavingOut(
        asked_at=row.asked_at if row is not None else None,
        goes_at=row.goes_at if row is not None else None,
        wait_days=service.WAIT.days,
        **asdict(found),
    )


def _of_account(db: Db, user_id: uuid.UUID) -> LeavingOut:
    return _out(
        service.open_one(db, user_id=user_id),
        service.stands_in_the_way(db, user_id, datetime.now(UTC)),
    )


@router.get("/me/deletion", response_model=LeavingOut, tags=["me"])
def is_my_account_going(principal: CurrentPrincipal, db: Db) -> LeavingOut:
    """Whether this account is about to be deleted, and what must be done first."""
    return _of_account(db, principal.user.id)


@router.post("/me/deletion", response_model=LeavingOut, tags=["me"])
def delete_my_account(
    body: LeavingIn, principal: CurrentPrincipal, request: Request, db: Db
) -> LeavingOut:
    """In seven days. With the account's password, or right after signing in."""
    service.ask(
        db, principal.user, principal.session, principal.actor(request), password=body.password
    )
    return _of_account(db, principal.user.id)


@router.delete("/me/deletion", response_model=LeavingOut, tags=["me"])
def keep_my_account(principal: CurrentPrincipal, request: Request, db: Db) -> LeavingOut:
    service.call_back(db, principal.user, principal.actor(request))
    return _of_account(db, principal.user.id)


Expires = Annotated[int, Query(ge=0)]
Signature = Annotated[str, Query(min_length=20, max_length=64)]


def _guests(db: Db, order_id: uuid.UUID, expires: int, signature: str) -> Order:
    """By its own link. Of an order with an account only the account itself decides."""
    order = orders.open_tracking_link(db, order_id, expires=expires, signature=signature)
    if order.buyer_user_id is not None:
        raise NotFound("order_not_found", "That order was not found.")
    return order


def _of_order(db: Db, order: Order, response: Response) -> LeavingOut:
    response.headers["Cache-Control"] = "no-store"
    return _out(
        service.open_one(db, order_id=order.id),
        service.in_the_way_of_order(db, order.id, datetime.now(UTC)),
    )


@router.get("/track/{order_id}/deletion", response_model=LeavingOut, tags=["orders"])
def is_my_order_going(
    order_id: uuid.UUID, expires: Expires, signature: Signature, response: Response, db: Db
) -> LeavingOut:
    return _of_order(db, _guests(db, order_id, expires, signature), response)


@router.post("/track/{order_id}/deletion", response_model=LeavingOut, tags=["orders"])
def delete_what_this_order_says_of_me(
    order_id: uuid.UUID, expires: Expires, signature: Signature, response: Response, db: Db
) -> LeavingOut:
    """Name, number and place of an order made without an account, in seven days."""
    order = _guests(db, order_id, expires, signature)
    service.ask_for_order(db, order)
    return _of_order(db, order, response)


@router.delete("/track/{order_id}/deletion", response_model=LeavingOut, tags=["orders"])
def keep_my_order(
    order_id: uuid.UUID, expires: Expires, signature: Signature, response: Response, db: Db
) -> LeavingOut:
    order = _guests(db, order_id, expires, signature)
    service.call_back_for_order(db, order)
    return _of_order(db, order, response)

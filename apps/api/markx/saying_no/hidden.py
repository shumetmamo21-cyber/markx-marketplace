"""What the person who looks does not want to see (D-216).

A person hides a shop, or what another person writes. It holds everywhere: in every list, in the search, on
the page of a product. So every question for what buyers see asks here, as it asks
`core/shell.py` whether digital goods may stand there. Who looks is known from the request, down to the last
query: somebody signed in by the session, somebody without an account by the cookie `browser`. The database
is asked once for a request, and only when something is listed.

A visitor's browser also says with the cookie `hides` that it has hidden something. Without it nobody is
asked, and the website takes the home page that is the same for everybody.

Staff see everything. So does a message that goes out for nobody in particular.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import ColumnElement, and_, or_, select, true
from sqlalchemy.orm import Session
from starlette.requests import cookie_parser
from starlette.types import ASGIApp, Receive, Scope, Send

from markx.core.cookies import name_of
from markx.core.errors import NotFound
from markx.core.security import hash_token, keyed_hash
from markx.saying_no.models import HiddenShop, HiddenWriter


@dataclass(frozen=True, slots=True)
class Hidden:
    shops: frozenset[uuid.UUID] = frozenset()
    writers: frozenset[uuid.UUID] = frozenset()
    questions: frozenset[uuid.UUID] = frozenset()
    reviews: frozenset[uuid.UUID] = frozenset()

    def __bool__(self) -> bool:
        return bool(self.shops or self.writers or self.questions or self.reviews)


NOTHING = Hidden()


@dataclass(frozen=True, slots=True)
class Owner:
    """Whose list it is: that of an account, or of a browser without one."""

    user_id: uuid.UUID | None = None
    browser_hash: bytes | None = None

    def of(self, table: type[HiddenShop] | type[HiddenWriter]) -> ColumnElement[bool]:
        if self.user_id is not None:
            return table.user_id == self.user_id
        return table.browser_hash == self.browser_hash


@dataclass(slots=True)
class _Looks:
    """One request."""

    headers: Sequence[tuple[bytes, bytes]] = ()
    owner: Owner | None = None
    found: Hidden | None = None


_looks: ContextVar[_Looks | None] = ContextVar("who_looks", default=None)


def browser_ref(token: str) -> bytes:
    """The browser behind the cookie `browser`, as its list knows it."""
    return keyed_hash("hides", token)


def _from(headers: Sequence[tuple[bytes, bytes]]) -> tuple[str | None, str | None]:
    """The session, and the browser where it says that it has hidden something."""
    session = browser = None
    for name, value in headers:
        if name == b"authorization" and value[:7].lower() == b"bearer ":
            session = value[7:].decode("latin-1").strip() or None
        elif name == b"cookie":
            # As every other part of the API reads them: one unusual cookie must not hide the others.
            said = cookie_parser(value.decode("latin-1"))
            session = session or said.get(name_of("session")) or None
            if said.get(name_of("hides")):
                browser = said.get(name_of("browser")) or None
    return session, browser


class WhoLooks:
    """Every request knows who looks, down to the last query."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        token = _looks.set(_Looks(headers=scope["headers"]))
        try:
            await self.app(scope, receive, send)
        finally:
            _looks.reset(token)


def _who(db: Session, looks: _Looks) -> Owner | None:
    from markx.accounts.models import Session as SignIn
    from markx.accounts.models import SessionKind, User, UserStatus

    session, browser = _from(looks.headers)
    if session:
        now = datetime.now(UTC)
        found = db.execute(
            select(SignIn.user_id, SignIn.kind)
            .join(User, User.id == SignIn.user_id)
            .where(
                SignIn.token_hash == hash_token(session), SignIn.revoked_at.is_(None),
                SignIn.expires_at > now, SignIn.idle_expires_at > now,
                User.status == UserStatus.ACTIVE,
            )
        ).one_or_none()  # fmt: skip
        if found is not None:
            return None if found.kind == SessionKind.STAFF else Owner(user_id=found.user_id)
    return Owner(browser_hash=browser_ref(browser)) if browser else None


def of(db: Session, owner: Owner) -> Hidden:
    from markx.sellers.models import SellerMember

    shops = select(HiddenShop.seller_id).where(owner.of(HiddenShop))
    if owner.user_id is not None:
        # Whoever works for a shop by now sees it.
        shops = shops.where(
            HiddenShop.seller_id.not_in(
                select(SellerMember.seller_id).where(
                    SellerMember.user_id == owner.user_id, SellerMember.is_active
                )
            )
        )
    of_ = HiddenWriter
    people = db.execute(
        select(of_.writer_user_id, of_.question_id, of_.review_id).where(owner.of(of_))
    ).all()
    return Hidden(
        frozenset(db.scalars(shops)),
        frozenset(row.writer_user_id for row in people if row.writer_user_id is not None),
        frozenset(row.question_id for row in people if row.question_id is not None),
        frozenset(row.review_id for row in people if row.review_id is not None),
    )


@contextmanager
def looking_as(owner: Owner) -> Iterator[None]:
    """What is written for somebody while another one acts: a buyer's message, when the shop declines."""
    looks = _Looks()
    looks.owner = owner
    token = _looks.set(looks)
    try:
        yield
    finally:
        _looks.reset(token)


def seen(db: Session) -> Hidden:
    """What whoever looks now has hidden."""
    looks = _looks.get()
    if looks is None:
        return NOTHING
    if looks.found is None:
        owner = looks.owner or _who(db, looks)
        looks.found = of(db, owner) if owner is not None else NOTHING
    return looks.found


def looked_again() -> None:
    """Something was hidden or brought back in this request."""
    if (looks := _looks.get()) is not None:
        looks.found = None


def not_hidden(db: Session, seller_id: Any) -> ColumnElement[bool]:
    """For a list that buyers see: nothing of a shop that this person has hidden."""
    shops = seen(db).shops
    return seller_id.not_in(shops) if shops else true()


def hides_shop(db: Session, seller_id: uuid.UUID) -> bool:
    return seller_id in seen(db).shops


def shop_is_hidden(store: Any) -> NotFound:
    return NotFound(
        "store_hidden", "You have hidden this shop.",
        details={"store_slug": store.slug, "store_name": store.name},
    )  # fmt: skip


def readable(db: Session, writer_user_id: Any) -> ColumnElement[bool]:
    """For what people write: nothing of somebody whom this person has hidden. What MarkX does not know
    the writer of any more stays."""
    writers = seen(db).writers
    return or_(writer_user_id.is_(None), writer_user_id.not_in(writers)) if writers else true()


def still_there(db: Session, product_id: Any, owner_seller_id: Any) -> ColumnElement[bool]:
    """A product in a list: not one of a hidden shop's own, and not one that only hidden shops sell."""
    from sqlalchemy import exists
    from sqlalchemy.orm import aliased

    from markx.catalog.models import ProductVariant
    from markx.offers.models import Offer, OfferStatus
    from markx.sellers.models import Seller, SellerStatus

    shops = seen(db).shops
    if not shops:
        return true()

    def sold_by(*whom: Any) -> ColumnElement[bool]:
        version, offer, shop = aliased(ProductVariant), aliased(Offer), aliased(Seller)
        return exists().where(
            version.product_id == product_id, offer.variant_id == version.id,
            offer.status == OfferStatus.ACTIVE, shop.id == offer.seller_id,
            shop.status == SellerStatus.ACTIVE, *(one(shop) for one in whom),
        )  # fmt: skip

    hidden_ones = sold_by(lambda shop: shop.id.in_(shops))
    others = sold_by(lambda shop: shop.id.not_in(shops))
    return and_(
        or_(owner_seller_id.is_(None), owner_seller_id.not_in(shops)), or_(~hidden_ones, others)
    )

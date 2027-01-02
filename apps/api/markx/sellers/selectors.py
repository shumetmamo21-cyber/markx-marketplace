"""Read queries for sellers and stores."""

from __future__ import annotations

import uuid
from collections.abc import Collection
from datetime import date, datetime
from typing import Any

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.orm import Session

from markx.accounts import invitations as account_invitations
from markx.accounts.models import AccountInvitationKind, User
from markx.accounts.permissions import seller_capabilities
from markx.orders.deadlines import ADDIS_ABABA
from markx.orders.models import SellerOrder
from markx.saying_no import hidden
from markx.sellers.models import (
    ReviewState,
    Seller,
    SellerDocument,
    SellerInvitation,
    SellerMember,
    SellerPayoutAccount,
    SellerStatus,
    Store,
)


def memberships_for_user(db: Session, user_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = db.execute(
        select(SellerMember, Seller, Store.slug)
        .join(Seller, Seller.id == SellerMember.seller_id)
        .outerjoin(Store, Store.seller_id == Seller.id)
        .where(SellerMember.user_id == user_id, SellerMember.is_active)
        .order_by(Seller.created_at)
    ).all()
    return [
        {
            "seller_id": seller.id,
            "role": member.role,
            "capabilities": seller_capabilities(member.role),
            "trade_name": seller.trade_name,
            "status": seller.status,
            "review_state": seller.review_state,
            # PROVISIONAL (P-124-8): a refused applicant reads MarkX's reason.
            "review_note": seller.review_note
            if seller.review_state == ReviewState.REJECTED
            else None,
            "verification_level": seller.verification_level,
            "store_slug": slug,
        }
        for member, seller, slug in rows
    ]


def members_of(db: Session, seller_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = db.execute(
        select(SellerMember, User)
        .join(User, User.id == SellerMember.user_id)
        .where(SellerMember.seller_id == seller_id, SellerMember.is_active)
        .order_by(SellerMember.created_at, SellerMember.id)
    ).all()
    return [
        {
            "id": member.id,
            "user_id": user.id,
            "name": user.name,
            "phone": user.phone,
            "role": member.role,
            "created_at": member.created_at,
            # F-36 (D-121): added by number, never signed in to.
            "can_invite": account_invitations.can_invite(
                db, user, AccountInvitationKind.SELLER_MEMBER, seller_id
            ),
        }
        for member, user in rows
    ]


def documents_of(db: Session, seller_id: uuid.UUID) -> list[SellerDocument]:
    """Without the photos that the shop replaced before its application went out (D-156)."""
    return list(
        db.scalars(
            select(SellerDocument)
            .where(SellerDocument.seller_id == seller_id, SellerDocument.replaced_at.is_(None))
            .order_by(SellerDocument.created_at, SellerDocument.id)
        )
    )


def payout_accounts_of(db: Session, seller_id: uuid.UUID) -> list[SellerPayoutAccount]:
    """The active account and any change still cooling off. Never the number."""
    return list(
        db.scalars(
            select(SellerPayoutAccount)
            .where(
                SellerPayoutAccount.seller_id == seller_id,
                SellerPayoutAccount.status.in_(("active", "pending")),
            )
            .order_by(SellerPayoutAccount.status, SellerPayoutAccount.created_at)
        )
    )


def waits_for_review() -> ColumnElement[bool]:
    """An application that staff can decide now. One whose owner closed the shop while it
    waited can be neither approved nor refused, and waits no more (D-155)."""
    return and_(Seller.status == SellerStatus.APPLIED, Seller.review_state == ReviewState.PENDING)


def new_paper_since() -> Any:
    """Since when a paper waits that a shop sent after it was approved: a renewed licence, say. One
    with its application is looked at with the application."""
    return (
        select(func.min(SellerDocument.created_at))
        .where(
            SellerDocument.seller_id == Seller.id,
            SellerDocument.review_status == "pending",
            SellerDocument.replaced_at.is_(None),
            SellerDocument.created_at > Seller.verified_at,
        )
        .correlate(Seller)
        .scalar_subquery()
    )


def check_is_due(today: date) -> ColumnElement[bool]:
    """A shop that staff look at again (blueprint D.3): its yearly check is due, or it sent a new
    paper. Not one that is closed."""
    return and_(
        or_(Seller.recheck_due_on <= today, new_paper_since().is_not(None)),
        Seller.status.in_((SellerStatus.ACTIVE, SellerStatus.SUSPENDED)),
    )


# What an application still waits for; both end when its shop is closed.
_OPEN_REVIEWS = (ReviewState.PENDING, ReviewState.NEEDS_DOCUMENTS)


def staff_seller_list(
    db: Session,
    *,
    status: str | None,
    review_state: str | None,
    recheck_due: bool,
    newest_first: bool,
    after: uuid.UUID | None,
    limit: int,
) -> list[dict[str, Any]]:
    """The staff queue, oldest first unless asked otherwise. Keys are time-ordered, so
    the last id of one page is the cursor for the next (blueprint F.5).

    Asked for applications that wait, it leaves out those whose shop is closed; with
    `status` closed it still finds them (D-155)."""
    query = (
        select(Seller, Store.slug)
        .outerjoin(Store, Store.seller_id == Seller.id)
        .order_by(Seller.id.desc() if newest_first else Seller.id)
        .limit(limit)
    )
    if status is not None:
        query = query.where(Seller.status == status)
    if review_state is not None:
        query = query.where(Seller.review_state == review_state)
        if status is None and review_state in _OPEN_REVIEWS:
            query = query.where(Seller.status == SellerStatus.APPLIED)
    else:
        # A draft is the applicant's private work until it is submitted.
        query = query.where(Seller.review_state != ReviewState.DRAFT)
    if recheck_due:
        query = query.where(check_is_due(datetime.now(ADDIS_ABABA).date()))
    if after is not None:
        query = query.where(Seller.id < after if newest_first else Seller.id > after)
    return [
        {
            "id": seller.id,
            "kind": seller.kind,
            "trade_name": seller.trade_name,
            "legal_name": seller.legal_name,
            "status": seller.status,
            "review_state": seller.review_state,
            "verification_level": seller.verification_level,
            "submitted_at": seller.submitted_at,
            "recheck_due_on": seller.recheck_due_on,
            "store_slug": slug,
        }
        for seller, slug in db.execute(query).all()
    ]


def invitations(db: Session, *, limit: int) -> list[SellerInvitation]:
    return list(
        db.scalars(select(SellerInvitation).order_by(SellerInvitation.id.desc()).limit(limit))
    )


def completed_order_count(db: Session, seller_id: uuid.UUID) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(SellerOrder)
            .where(SellerOrder.seller_id == seller_id, SellerOrder.status == "completed")
        )
        or 0
    )


def public_store(db: Session, slug: str) -> tuple[Seller, Store] | None:
    """A store page exists only for a seller that is trading (blueprint D.1).
    An applicant's, a suspended and a closed store all look like no store."""
    row = db.execute(
        select(Seller, Store)
        .join(Store, Store.seller_id == Seller.id)
        .where(Store.slug == slug, Seller.status == SellerStatus.ACTIVE)
    ).first()
    if row is None:
        return None
    if hidden.hides_shop(db, row[0].id):  # the page says so, and brings it back (D-216)
        raise hidden.shop_is_hidden(row[1])
    return row[0], row[1]


def named_stores(db: Session, slugs: Collection[str]) -> list[dict[str, Any]]:
    """The shops behind what a product page shows, its reviews and the shops'
    own photos (D-123): each once, by the name it trades under, and whether it
    has a page to open now (`public_store`'s rule). A shop that has stopped
    trading keeps its buyers' reviews and has no page."""
    if not slugs:
        return []
    rows = db.execute(
        select(Store.slug, Store.name, Seller.status, Seller.id)
        .join(Seller, Seller.id == Store.seller_id)
        .where(Store.slug.in_(set(slugs)))
        .order_by(Store.slug)
    ).all()
    return [
        {
            "slug": slug,
            "name": name,
            "has_page": status == SellerStatus.ACTIVE and not hidden.hides_shop(db, seller_id),
        }
        for slug, name, status, seller_id in rows
    ]

"""What went before an application (D-131): the other shops of the person who
applies and of its TIN, for the staff who decide it.

Only staff see it. When somebody else applies with a TIN that a shop had
before, the applicant is told nothing about that shop.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.orm import Session

from markx.audit.models import AuditLog
from markx.billing import founding
from markx.billing import service as billing
from markx.sellers.models import ReviewState, Seller, SellerMember, SellerRole, SellerStatus


def _ended_at(db: Session, seller: Seller) -> datetime | None:
    """When it ended: refused by staff, or closed by its owner."""
    if seller.status != SellerStatus.CLOSED:
        return None
    if seller.review_state == ReviewState.REJECTED:
        return seller.reviewed_at
    return db.scalar(
        select(AuditLog.occurred_at)
        .where(
            AuditLog.action == "seller.close",
            AuditLog.target_type == "seller",
            AuditLog.target_id == str(seller.id),
        )
        .order_by(AuditLog.occurred_at.desc())
        .limit(1)
    )


def earlier_shops(db: Session, seller: Seller, now: datetime) -> list[dict[str, Any]]:
    """Every other shop of this person or this TIN, the newest first. An
    application that was never sent stays its writer's own (D-118)."""
    owners = set(
        db.scalars(
            select(SellerMember.user_id).where(
                SellerMember.seller_id == seller.id, SellerMember.role == SellerRole.OWNER
            )
        )
    )
    same_person: set[uuid.UUID] = set(
        db.scalars(
            select(SellerMember.seller_id).where(
                SellerMember.user_id.in_(owners), SellerMember.role == SellerRole.OWNER
            )
        )
    )
    wanted: list[ColumnElement[bool]] = [Seller.id.in_(same_person)]
    if seller.tin is not None:
        wanted.append(Seller.tin == seller.tin)
    shops = db.scalars(
        select(Seller)
        .where(Seller.id != seller.id, Seller.review_state != ReviewState.DRAFT, or_(*wanted))
        .order_by(Seller.id.desc())
    )
    return [
        {
            "seller_id": shop.id,
            "trade_name": shop.trade_name,
            "status": shop.status,
            "review_state": shop.review_state,
            "reason": shop.review_note if shop.review_state == ReviewState.REJECTED else None,
            "ended_at": _ended_at(db, shop),
            "same_person": shop.id in same_person,
            "same_tin": seller.tin is not None and shop.tin == seller.tin,
            "had_free_months": founding.founding_rule(db, shop.id) is not None,
            "bills": [
                {
                    "id": bill["id"],
                    "month": bill["month"],
                    "status": bill["status"],
                    "total_santim": bill["total_santim"],
                    "left_santim": bill["left_santim"],
                    "said_paid": bill["claim"] is not None,
                    "due_at": bill["due_at"],
                }
                for bill in billing.bills_out(db, billing.open_bills(db, shop.id))
            ],
            "not_billed_santim": max(0, billing.not_billed_yet(db, shop.id, now)),
            "credit_santim": billing.credit_of(db, shop.id, now),
        }
        for shop in shops
    ]

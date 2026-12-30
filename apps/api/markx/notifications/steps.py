"""Who hears of an important step of somebody else (D-190).

A shop's owner, when somebody else changes the team; every other super administrator, when MarkX's
staff, a fee or a setting changes. In MarkX and in Telegram, in the transaction of the step. Nobody
hears of their own step. No email: such messages went by none before.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from markx.accounts.models import StaffMember, StaffRole, User, UserStatus
from markx.audit.service import Actor
from markx.notifications import service as notifications
from markx.notifications import staff_texts, step_texts
from markx.sellers.models import Seller, SellerMember, SellerRole


def _name(db: Session, user_id: uuid.UUID | None) -> str | None:
    """As the lists of a team show it; None for an account without a name."""
    user = db.get(User, user_id) if user_id is not None else None
    return user.name if user is not None else None


def _about(db: Session, actor: Actor, person_id: uuid.UUID | None) -> dict[str, Any]:
    return {
        "who": _name(db, actor.user_id),
        "person": _name(db, person_id),
        "at": datetime.now(UTC).isoformat(),
    }


def tell_the_owner(
    db: Session, actor: Actor, seller: Seller, step: str, *,
    person_id: uuid.UUID | None = None, role: str | None = None,
) -> None:  # fmt: skip
    """Somebody changed the team of this shop, and it was not its owner."""
    owner_id = db.scalar(
        select(SellerMember.user_id).where(
            SellerMember.seller_id == seller.id,
            SellerMember.role == SellerRole.OWNER.value,
            SellerMember.is_active,
        )
    )
    if owner_id is None or owner_id == actor.user_id:
        return
    notifications.notify(
        db, owner_id, step_texts.SHOP + step,
        {
            **_about(db, actor, person_id), "role": role, "seller_id": str(seller.id),
            "shop_name": staff_texts.plain(seller.trade_name),
        },
    )  # fmt: skip


def tell_super_administrators(
    db: Session, actor: Actor, template: str, *, person_id: uuid.UUID | None = None, **params: Any
) -> None:
    """Every super administrator who is at work, but not the one whose step it was."""
    others = db.scalars(
        select(StaffMember.user_id)
        .join(User, User.id == StaffMember.user_id)
        .where(
            StaffMember.role == StaffRole.SUPER_ADMIN.value,
            StaffMember.is_active,
            User.status == UserStatus.ACTIVE.value,
            StaffMember.user_id != actor.user_id,
        )
        .order_by(StaffMember.user_id)
    ).all()
    for user_id in others:
        notifications.notify(db, user_id, template, {**_about(db, actor, person_id), **params})

"""Who hears of an important step of somebody else (D-190).

A shop's owner, when somebody else changes the team; every other super administrator, when MarkX's
staff, a fee or a setting changes; and whoever was taken off, switched off or on, or given another
role. In MarkX and in Telegram, in the transaction of the step. Nobody
hears of their own step. No email: such messages went by none before.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, true
from sqlalchemy.orm import Session

from markx.accounts.models import StaffMember, StaffRole, User, UserStatus
from markx.audit.service import Actor
from markx.notifications import service as notifications
from markx.notifications import staff_texts, step_texts
from markx.sellers.models import Seller, SellerMember, SellerRole


def _called(db: Session, user_id: uuid.UUID | None, *, whole_number: bool) -> str | None:
    """The name, or, for an account without one, the number as the list of the team shows it: a
    shop's whole, the staff's by its end. Only in MarkX itself, never in Telegram."""
    user = db.get(User, user_id) if user_id is not None else None
    if user is None or user.name:
        return user.name if user is not None else None
    if not user.phone:
        return None
    return user.phone if whole_number else f"…{user.phone[-4:]}"


def _about(
    db: Session, actor: Actor, person_id: uuid.UUID | None, *, whole_number: bool = False
) -> dict[str, Any]:
    return {
        "who": _called(db, actor.user_id, whole_number=whole_number),
        "person": _called(db, person_id, whole_number=whole_number),
        "at": datetime.now(UTC).isoformat(),
    }


def tell_who_it_is_about(
    db: Session, actor: Actor, template: str, person_id: uuid.UUID, **params: Any
) -> None:
    """The person themselves, whatever they may still see (`step_texts.YOU`); not of the own step."""
    if person_id == actor.user_id:
        return
    by = db.get(User, actor.user_id) if actor.user_id is not None else None
    notifications.notify(
        db, person_id, template,
        {"who": by.name if by is not None else None, "at": datetime.now(UTC).isoformat(), **params},
    )  # fmt: skip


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
            **_about(db, actor, person_id, whole_number=True), "role": role, "seller_id": str(seller.id),
            "shop_name": staff_texts.plain(seller.trade_name),
        },
    )  # fmt: skip


def tell_super_administrators(
    db: Session, actor: Actor, template: str, *, person_id: uuid.UUID | None = None,
    not_to: uuid.UUID | None = None, **params: Any,
) -> None:  # fmt: skip
    """Every super administrator who is at work, but not the one whose step it was, nor whoever has
    a message of their own about it (`not_to`)."""
    others = db.scalars(
        select(StaffMember.user_id)
        .join(User, User.id == StaffMember.user_id)
        .where(
            StaffMember.role == StaffRole.SUPER_ADMIN.value,
            StaffMember.is_active,
            User.status == UserStatus.ACTIVE.value,
            StaffMember.user_id != actor.user_id,
            StaffMember.user_id != not_to if not_to is not None else true(),
        )
        .order_by(StaffMember.user_id)
    ).all()
    for user_id in others:
        notifications.notify(db, user_id, template, {**_about(db, actor, person_id), **params})

"""Staff tools behind the admin dashboard (blueprint D.18, AD-05, AD-06, AD-13,
AD-14, AD-17, C.4; D-065).

Every change here is audit-logged with before and after values (P11
criterion 3). Who may do what follows C.4 exactly; the routes check it, and
the rules that a capability alone cannot express (a super administrator
never removes the last super administrator, nor locks themselves out) are
checked here.
"""

from __future__ import annotations

import statistics
import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime, time, timedelta
from typing import Any

from sqlalchemy import Select, and_, func, select
from sqlalchemy.orm import Session

from markx.accounts import data_requests, invitations
from markx.accounts import service as accounts
from markx.accounts.models import (
    AccountInvitationKind,
    SessionKind,
    StaffMember,
    StaffRole,
    TeamInvitationStatus,
    User,
)
from markx.accounts.models import Session as UserSession
from markx.accounts.permissions import StaffCapability, staff_can
from markx.audit.models import AuditLog
from markx.audit.service import Actor, record_by
from markx.catalog import visibility
from markx.catalog.models import ProductVariant
from markx.core import setting_words, settings_store
from markx.core.brand import BRAND
from markx.core.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from markx.delivery.models import DeliveryMode, DeliveryZone, Shipment, ShipmentStatus
from markx.notifications import service as notifications
from markx.notifications import step_texts, steps
from markx.offers import family
from markx.offers.models import Offer, OfferStatus
from markx.orders import paying, received
from markx.orders.deadlines import ADDIS_ABABA
from markx.orders.models import Cart, CartItem, Order, SellerOrder, SellerOrderStatus
from markx.payments.models import FeeCharge
from markx.search.models import SearchQuery
from markx.sellers import opening
from markx.sellers.models import Seller, SellerStatus, Store
from markx.teams import service as team_invitations
from markx.teams import staff_keys
from markx.trust.models import CaseStage, DisputeCase

# -- the audit-log viewer (AD-17) ----------------------------------------------------------


def audit_entries(
    db: Session,
    *,
    action: str | None,
    target_type: str | None,
    target_id: str | None,
    actor_user_id: uuid.UUID | None,
    since: datetime | None,
    until: datetime | None,
    before: uuid.UUID | None,
    limit: int,
) -> list[AuditLog]:
    """Newest first, paged by id (ids are time-ordered). `action` matches a
    whole action or every action under a prefix ending in a dot
    ("seller." finds every seller action)."""
    query = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
    if action:
        if action.endswith("."):
            query = query.where(AuditLog.action.startswith(action, autoescape=True))
        else:
            query = query.where(AuditLog.action == action)
    if target_type:
        query = query.where(AuditLog.target_type == target_type)
    if target_id:
        query = query.where(AuditLog.target_id == target_id)
    if actor_user_id:
        query = query.where(AuditLog.actor_user_id == actor_user_id)
    if since:
        query = query.where(AuditLog.occurred_at >= since)
    if until:
        query = query.where(AuditLog.occurred_at < until)
    if before:
        query = query.where(AuditLog.id < before)
    return list(db.scalars(query))


# -- settings, switches and risk limits (AD-06, AD-13) -----------------------------------

# Risk limits (AD-13): operations may change these too (C.4, "delivery zones,
# rates and risk limits"). Every other setting is the super administrator's.
RISK_LIMITS = frozenset(
    {
        "orders.max_open_direct_orders",
        "orders.max_order_value_santim",
        # Limits for new accounts and guests (AD-13, C-07; D-108).
        "risk.new_account_days",
        "risk.new_account_max_order_value_santim",
        "risk.confirmed_max_order_value_santim",
        "risk.new_account_max_open_orders",
        "guest_checkout.enabled",
        "guest_checkout.shop_collection",
        "guest_checkout.max_open_orders_per_browser",
        "guest_checkout.max_open_orders_per_ip",
        "guest_checkout.attempts_per_ip_per_hour",
        "guest_checkout.cancellations_per_ip_per_day",
        "guest_checkout.waiting_pieces_per_ip_and_offer",
        "guest_checkout.waiting_pieces_per_ip_and_shop",
        "sellers.min_level_to_publish",
        "auth.otp_per_phone_per_hour",
        "auth.otp_per_ip_per_hour",
        "auth.sms_daily_budget",
        "auth.otp_resend_cooldown_seconds",
        # The limits on email sign-in (D-119), like the code limits above.
        "auth.password_failures_before_pause",
        "auth.password_pause_minutes",
        "auth.password_failures_per_account_per_hour",
        "auth.password_attempts_per_ip_per_hour",
        "auth.password_attempts_per_network_per_hour",
        "auth.registrations_per_ip_per_hour",
        # Strangers stop only the place they try from (D-119, review D1).
        "auth.password_failures_per_network",
        "auth.sign_in_slow_seconds",
        "auth.otp_failures_per_network",
        "auth.otp_failures_per_number_per_hour",
        "search.requests_per_ip_per_minute",
        "search.suggestions_per_ip_per_minute",
    }
)


def capability_for_setting(key: str) -> StaffCapability:
    return (
        StaffCapability.CHANGE_DELIVERY_AND_RISK
        if key in RISK_LIMITS
        else StaffCapability.MANAGE_STAFF_AND_SETTINGS
    )


def list_settings(db: Session, staff_role: str) -> list[dict[str, Any]]:
    return [
        {**row, "may_change": staff_can(staff_role, capability_for_setting(row["key"]))}
        for row in settings_store.list_settings(db)
    ]


def refuse_setting(staff_role: str, key: str) -> None:
    if key not in settings_store.SETTINGS:
        raise NotFound("setting_not_found", "There is no setting with that name.")
    if not staff_can(staff_role, capability_for_setting(key)):
        raise PermissionDenied("permission_denied", "Your role does not allow this.")


def change_setting(
    db: Session, actor: Actor, staff_role: str, key: str, value: Any
) -> dict[str, Any]:
    refuse_setting(staff_role, key)
    # In words for whoever enters it (D-197); the store refuses the same.
    if key == "email.daily_total" and isinstance(value, int) \
            and settings_store.most_emails_a_day() < value <= settings_store.MOST_A_DAY:  # fmt: skip
        raise ValidationFailed("setting_gmail_limit", "With Gmail at most 399 emails a day.")
    if key == "email.reply_to" and isinstance(value, str) \
            and not settings_store.is_an_address(value):  # fmt: skip
        raise ValidationFailed("setting_not_an_address", "This is not one email address.")
    before, after = settings_store.set_setting(db, key, value)
    record_by(db, actor, "setting.change", "setting", key, before={"value": before},
              after={"value": after})  # fmt: skip
    if after != before:
        # A text may be long, or say where money goes: then only its name is told.
        said: dict[str, Any] = {} if isinstance(after, str) else {"value": after}
        said |= {f"words_{lang}": setting_words.in_words(key, lang) for lang in ("en", "am")}
        steps.tell_super_administrators(db, actor, step_texts.SETTING, key=key, **said)
    (row,) = [r for r in list_settings(db, staff_role) if r["key"] == key]
    return row


# -- staff accounts (AD-06) ----------------------------------------------------------------


def staff_rows(db: Session) -> list[dict[str, Any]]:
    rows = db.execute(
        select(StaffMember, User)
        .join(User, User.id == StaffMember.user_id)
        .order_by(StaffMember.created_at, StaffMember.id)
    ).all()
    return [
        {
            "id": staff.id,
            "user_id": user.id,
            "name": user.name,
            # Empty for an account that has an email address and no number.
            "phone_last4": (user.phone or "")[-4:],
            "role": staff.role,
            "is_active": staff.is_active,
            "locked_until": staff.locked_until,
            "created_at": staff.created_at,
            # F-36 (D-121): made by number, never signed in to.
            "can_invite": invitations.can_invite(db, user, AccountInvitationKind.STAFF),
        }
        for staff, user in rows
    ]


def staff_invitation(db: Session, actor: Actor, staff_id: uuid.UUID) -> invitations.Made:
    """An invitation link for a member of staff whose account was made by
    phone number and has never been signed in to (F-36, D-121). The staff
    step stays their password and authenticator code; the link only lets
    their own Telegram account reach the account. Its rules are in
    `markx.accounts.invitations`."""
    # Read without locking the staff row: `invitations.create` locks the
    # account's row and reads the staff account again under it.
    staff = db.scalar(select(StaffMember).where(StaffMember.id == staff_id))
    if staff is None:
        raise NotFound("staff_not_found", "That staff account was not found.")
    made = invitations.create(db, actor, user_id=staff.user_id, kind=AccountInvitationKind.STAFF)
    _tell(db, actor, step_texts.WAY_BACK, person_id=staff.user_id, role=staff.role)
    return made


def _tell(
    db: Session, actor: Actor, step: str, *, role: str, person_id: uuid.UUID | None = None,
    you: str | None = None, not_to: uuid.UUID | None = None,
) -> None:  # fmt: skip
    """The other super administrators hear that MarkX's staff changed (D-190), and with `you` the
    person themselves, whose account may be switched off by now."""
    told = person_id if you is not None else not_to
    if you is not None and person_id is not None:
        steps.tell_who_it_is_about(db, actor, you, person_id, role=role)
    steps.tell_super_administrators(
        db, actor, step_texts.STAFF + step, person_id=person_id, not_to=told, role=role
    )


def _staff(db: Session, staff_id: uuid.UUID) -> StaffMember:
    staff = db.scalar(select(StaffMember).where(StaffMember.id == staff_id).with_for_update())
    if staff is None:
        raise NotFound("staff_not_found", "That staff account was not found.")
    return staff


def _other_active_super_admins(db: Session, staff_id: uuid.UUID) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(StaffMember)
            .where(
                StaffMember.role == StaffRole.SUPER_ADMIN,
                StaffMember.is_active,
                StaffMember.id != staff_id,
            )
        )
        or 0
    )


def _lock_staff_table(db: Session) -> None:
    # Role changes and deactivations take turns, so two at once can never
    # leave MarkX without an active super administrator.
    db.execute(select(func.pg_advisory_xact_lock(0x4D585354)))  # "MXST"


def _still_administers(db: Session, actor: Actor) -> None:
    """The caller's own staff account was checked before the staff table's
    lock was waited for: a super administrator who was switched off or given
    another role meanwhile lets nobody in any more. The answer is the one a
    member of staff without that right gets."""
    caller = db.scalar(
        select(StaffMember.id).where(
            StaffMember.user_id == actor.user_id,
            StaffMember.role == StaffRole.SUPER_ADMIN.value,
            StaffMember.is_active,
        )
    )
    if caller is None:
        raise PermissionDenied("permission_denied", "Your role does not allow this.")


def invite_staff(
    db: Session, actor: Actor, *, role: StaffRole, language: str, maker_name: str | None = None
) -> team_invitations.Made:
    """An invitation link to MarkX's staff, for one role (F-37, D-127).

    No member of staff is made from a typed phone number any more. The
    person opens the link from their own signed-in account, chooses their own
    password and authenticator, and accepts; then the super administrator
    who made the link confirms (`confirm_staff_invitation`). The very first
    staff account is still made by hand on the server, with
    `accounts.service.create_staff` (docs/DEPLOYMENT.md, "The first staff
    account"). The rules of the link are in `markx.teams.service`.
    """
    _lock_staff_table(db)
    _still_administers(db, actor)
    made = team_invitations.make(
        db,
        actor,
        kind=AccountInvitationKind.STAFF,
        seller_id=None,
        role=role.value,
        language=language,
        maker_name=maker_name,
    )
    _tell(db, actor, step_texts.INVITED, role=role.value)
    return made


def staff_invitations(db: Session, viewer_id: uuid.UUID) -> list[dict[str, Any]]:
    """The open invitations to MarkX's staff, oldest first. Of the person
    who accepted, whoever made the link sees what the staff list shows of
    everyone: the name and the last four digits of the number."""
    rows = team_invitations.open_rows(
        db, kind=AccountInvitationKind.STAFF, seller_id=None, now=datetime.now(UTC)
    )
    return [
        {
            "id": row.id,
            "role": row.role,
            "status": row.status,
            "created_at": row.created_at,
            "expires_at": row.expires_at,
            "invited_by": maker.name,
            "accepted_at": row.accepted_at,
            "accepted_by": team_invitations.who_accepted(
                row, person, viewer_id=viewer_id, whole_number=False
            ),
            "mine": row.created_by_user_id == viewer_id,
        }
        for row, maker, person in rows
    ]


def confirm_staff_invitation(db: Session, actor: Actor, invitation_id: uuid.UUID) -> StaffMember:
    """The super administrator who made the link confirms the person who
    accepted it. Only this makes the staff account, with the password and
    the authenticator the person chose themselves; until now they could see
    and do nothing. A second confirmation (the first answer was lost)
    changes nothing."""
    _lock_staff_table(db)
    _still_administers(db, actor)
    row = team_invitations.locked(
        db, invitation_id, kind=AccountInvitationKind.STAFF, seller_id=None
    )
    now = datetime.now(UTC)
    if not team_invitations.to_confirm(row, actor, now):
        staff = db.scalar(select(StaffMember).where(StaffMember.user_id == row.accepted_by_user_id))
        assert staff is not None
        return staff
    user = team_invitations.accepted_person(db, row)
    if db.scalar(select(StaffMember.id).where(StaffMember.user_id == user.id)) is not None:
        raise Conflict("already_staff", "This person already has a staff account.")
    assert row.staff_password_hash is not None
    assert row.staff_totp_secret_encrypted is not None
    staff = StaffMember(
        user_id=user.id,
        role=row.role,
        password_hash=row.staff_password_hash,
        totp_secret_encrypted=row.staff_totp_secret_encrypted,
        # The code that proved the authenticator is not taken a second time.
        totp_last_step=row.staff_totp_step,
    )
    db.add(staff)
    team_invitations.finish(db, row, TeamInvitationStatus.CONFIRMED, actor.user_id, now)
    db.flush()
    record_by(
        db, actor, "staff.create", "staff_member", staff.id,
        after={"role": staff.role, "user_id": str(user.id), "invitation_id": str(row.id)},
    )  # fmt: skip
    record_by(
        db, actor, "team_invitation.confirmed", "team_invitation", row.id,
        after={"user_id": str(user.id), "role": staff.role},
    )  # fmt: skip
    notifications.notify(db, user.id, "staff.invitation_confirmed", {})
    # They heard it for themselves just now: this one is for the others (D-195).
    _tell(db, actor, step_texts.JOINED, person_id=user.id, role=staff.role, not_to=user.id)
    return staff


def cancel_staff_invitation(db: Session, actor: Actor, invitation_id: uuid.UUID) -> None:
    """Cancel an open invitation to MarkX's staff: its maker, or any other
    super administrator (PROVISIONAL P-127-3)."""
    _lock_staff_table(db)
    _still_administers(db, actor)
    row = team_invitations.locked(
        db, invitation_id, kind=AccountInvitationKind.STAFF, seller_id=None
    )
    if team_invitations.cancel(db, actor, row):
        _tell(db, actor, step_texts.LINK_ENDED, role=row.role)


def change_staff_role(
    db: Session, actor: Actor, staff_id: uuid.UUID, role: StaffRole
) -> StaffMember:
    _lock_staff_table(db)
    staff = _staff(db, staff_id)
    if staff.user_id == actor.user_id:
        raise Conflict("own_account", "Ask another super administrator to change your own role.")
    if staff.role == role.value:
        return staff
    if (
        staff.role == StaffRole.SUPER_ADMIN
        and staff.is_active
        and _other_active_super_admins(db, staff.id) == 0
    ):
        raise Conflict("last_super_admin", f"{BRAND} must keep one active super administrator.")
    before = staff.role
    staff.role = role.value
    db.flush()
    _end_staff_sessions(db, staff.user_id)
    if before == StaffRole.SUPER_ADMIN:
        _end_open_staff_links(db, actor, staff.user_id)
    staff_keys.withdraw(db, staff)
    record_by(db, actor, "staff.change_role", "staff_member", staff.id,
              before={"role": before}, after={"role": role.value})  # fmt: skip
    _tell(
        db, actor, step_texts.ROLE, person_id=staff.user_id, role=role.value,
        you=step_texts.YOU_ROLE,
    )  # fmt: skip
    return staff


def set_staff_active(
    db: Session, actor: Actor, staff_id: uuid.UUID, *, active: bool, reason: str
) -> StaffMember:
    _lock_staff_table(db)
    staff = _staff(db, staff_id)
    if staff.user_id == actor.user_id:
        raise Conflict("own_account", "Ask another super administrator to do this.")
    if staff.is_active == active:
        return staff
    if (
        not active
        and staff.role == StaffRole.SUPER_ADMIN
        and _other_active_super_admins(db, staff.id) == 0
    ):
        raise Conflict("last_super_admin", f"{BRAND} must keep one active super administrator.")
    staff.is_active = active
    db.flush()
    if not active:
        _end_staff_sessions(db, staff.user_id)
        _end_open_staff_links(db, actor, staff.user_id)
        staff_keys.withdraw(db, staff)
    record_by(db, actor, "staff.activate" if active else "staff.deactivate", "staff_member",
              staff.id, before={"is_active": not active},
              after={"is_active": active, "reason": reason})  # fmt: skip
    _tell(
        db, actor, step_texts.PUT_BACK if active else step_texts.TAKEN_OFF,
        person_id=staff.user_id, role=staff.role,
        you=step_texts.YOU_SWITCHED_ON if active else step_texts.YOU_SWITCHED_OFF,
    )  # fmt: skip
    return staff


def make_authenticator_link(
    db: Session, actor: Actor, staff_id: uuid.UUID, *, language: str,
    lost: staff_keys.Lost = "authenticator", spoken: bool = False,
) -> staff_keys.Link:  # fmt: skip
    """For somebody of the staff who lost the authenticator, the password or both (D-151,
    D-158): made by another super administrator, who has seen the name and confirmed it. The
    person still needs their own Telegram account, and whatever they have not lost."""
    _lock_staff_table(db)
    _still_administers(db, actor)
    staff = _staff(db, staff_id)
    if staff.user_id == actor.user_id:
        raise Conflict("own_account", "Ask another super administrator to do this.")
    made = staff_keys.make_link(db, actor, staff, language=language, lost=lost, spoken=spoken)
    _tell(db, actor, step_texts.WAY_BACK, person_id=staff.user_id, role=staff.role)
    return made


def _end_open_staff_links(db: Session, actor: Actor, user_id: uuid.UUID) -> None:
    """Invitation links of someone who no longer invites staff end with that
    (D-127). The caller holds the staff table's lock."""
    team_invitations.end_open_links_of(
        db, actor, user_id, kind=AccountInvitationKind.STAFF, seller_id=None
    )


def _end_staff_sessions(db: Session, user_id: uuid.UUID) -> None:
    """A change of privilege ends the person's staff sessions (H.2: "a new
    session at sign-in and at any change of privilege")."""
    for session in db.scalars(
        select(UserSession).where(
            UserSession.user_id == user_id,
            UserSession.kind == SessionKind.STAFF,
            UserSession.revoked_at.is_(None),
        )
    ):
        accounts.end_session(db, session)


# -- the dispatch board (AD-05) -----------------------------------------------------------


def dispatch_board(db: Session, *, now: datetime, limit: int) -> list[dict[str, Any]]:
    """Parts waiting to leave a shop by rider or courier, oldest first: what
    staff dispatch for a partner courier (J.9), or chase when a seller's own
    rider is late. Collection orders never appear: the buyer comes to them."""
    rows = db.execute(
        select(SellerOrder, Shipment, Order.code, Store.slug, DeliveryZone.code)
        .join(Shipment, Shipment.seller_order_id == SellerOrder.id)
        .join(Order, Order.id == SellerOrder.order_id)
        .join(Store, Store.seller_id == SellerOrder.seller_id)
        .join(DeliveryZone, DeliveryZone.id == Order.delivery_zone_id)
        .where(
            SellerOrder.status.in_((SellerOrderStatus.CONFIRMED, SellerOrderStatus.READY)),
            Shipment.mode != DeliveryMode.SHOP_COLLECTION,
            Shipment.status.in_((ShipmentStatus.PENDING, ShipmentStatus.READY)),
        )
        .order_by(func.coalesce(SellerOrder.ready_at, SellerOrder.confirmed_at), SellerOrder.id)
        .limit(limit)
    ).all()
    out = []
    shops = opening.hours_of(db, {seller_order.seller_id for seller_order, *_ in rows})
    for seller_order, shipment, code, store, zone in rows:
        since = seller_order.ready_at or seller_order.confirmed_at or seller_order.created_at
        due = since + timedelta(hours=shipment.promised_hours) if shipment.promised_hours else None
        # Without the days on which the shop was closed; its absence is none (D-171).
        hours = replace(shops[seller_order.seller_id], away_since=None, back_on=None)
        late = due is not None and since < hours.ago(now, shipment.promised_hours or 0)
        due = hours.after(since, shipment.promised_hours) if shipment.promised_hours else None
        if seller_order.ready_by is not None and seller_order.ready_at is None:
            # Made to order: until the day that its shop has named is over (D-114, D-170).
            due = datetime.combine(seller_order.ready_by + timedelta(days=1), time.min, ADDIS_ABABA)
            late = due < now
        out.append(
            {
                "seller_order_id": seller_order.id,
                "order_code": code,
                "store_slug": store,
                "zone_code": zone,
                "mode": shipment.mode,
                "status": seller_order.status,
                "waiting_since": since,
                "promised_by": due,
                "late": late,
            }
        )
    return out


# -- the business dashboard (AD-14) --------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Period:
    start: datetime
    end: datetime


def _count(db: Session, query: Any) -> int:
    return int(db.scalar(query) or 0)


def on_sale(db: Session) -> Select[uuid.UUID, datetime, uuid.UUID]:
    """Every offer that a buyer can see and order now (AD-14): of a shop that trades, of a
    product with a photo (D-113). One shop's product is one of them; in several sizes it has an offer for
    each, and they are one by their last column (D-209)."""
    shown = visibility.all_shown()
    min_level = settings_store.get_int(db, "sellers.min_level_to_publish")
    return (
        select(ProductVariant.product_id, Offer.price_confirmed_at, family.LINE.label("line"))
        .join(Offer, Offer.variant_id == ProductVariant.id)
        .join(Seller, Seller.id == Offer.seller_id)
        .join(shown, shown.c.id == ProductVariant.product_id)
        .where(
            Offer.status == OfferStatus.ACTIVE,
            Seller.status == SellerStatus.ACTIVE,
            Seller.bill_paused_at.is_(None),
            Seller.verification_level >= min_level,
        )
    )


def dashboard(db: Session, *, now: datetime, days: int) -> dict[str, Any]:
    """The figures AD-14 names, for the last `days` days. Money in santim.
    Counts only: no buyer or seller is named."""
    period = Period(start=now - timedelta(days=days), end=now)
    in_period = and_(SellerOrder.created_at >= period.start, SellerOrder.created_at < period.end)
    by_status = dict(
        db.execute(
            select(SellerOrder.status, func.count()).where(in_period).group_by(SellerOrder.status)
        ).all()
    )
    orders = _count(
        db,
        select(func.count())
        .select_from(Order)
        .where(Order.created_at >= period.start, Order.created_at < period.end),
    )
    completed_value = _count(
        db,
        select(
            func.coalesce(
                func.sum(SellerOrder.items_total_santim - SellerOrder.given_back_santim), 0
            )
        ).where(
            SellerOrder.status == SellerOrderStatus.COMPLETED,
            SellerOrder.completed_at >= period.start,
            SellerOrder.completed_at < period.end,
        ),
    )
    fees = _count(
        db,
        select(func.coalesce(func.sum(FeeCharge.amount_santim), 0))
        .join(SellerOrder, SellerOrder.id == FeeCharge.seller_order_id)
        .where(
            # A fee that was taken back is not MarkX's income (D-133).
            FeeCharge.reversed_at.is_(None),
            func.coalesce(SellerOrder.completed_at, FeeCharge.created_at) >= period.start,
            func.coalesce(SellerOrder.completed_at, FeeCharge.created_at) < period.end,
        ),
    )
    answer_minutes = [
        # Of the time in which the shop was open (D-171); before that was written, by the clock.
        (confirmed - created).total_seconds() / 60 if counted is None else counted
        for created, confirmed, counted in db.execute(
            select(
                SellerOrder.created_at, SellerOrder.confirmed_at, SellerOrder.answer_minutes
            ).where(in_period, SellerOrder.confirmed_at.is_not(None))
        ).all()
        if confirmed is not None
    ]
    answered = sum(
        by_status.get(s, 0)
        for s in SellerOrderStatus
        if s not in (SellerOrderStatus.PLACED, SellerOrderStatus.EXPIRED)
        and s != SellerOrderStatus.CANCELLED
    )
    delivered = _count(
        db,
        select(func.count())
        .select_from(SellerOrder)
        .where(in_period, SellerOrder.delivered_at.is_not(None)),
    )
    failed_deliveries = _count(
        db,
        select(func.count(func.distinct(Shipment.seller_order_id)))
        .join(SellerOrder, SellerOrder.id == Shipment.seller_order_id)
        .where(in_period, Shipment.status.in_((ShipmentStatus.DELIVERY_FAILED,
                                               ShipmentStatus.RETURNED))),
    )  # fmt: skip
    problems_opened = _count(
        db,
        select(func.count())
        .select_from(DisputeCase)
        .where(DisputeCase.created_at >= period.start, DisputeCase.created_at < period.end),
    )
    problems_open = (
        _count(
            # Not those that shop and buyer are settling (D-176).
            db,
            select(func.count())
            .select_from(DisputeCase)
            .where(DisputeCase.stage == CaseStage.STAFF),
        )
        + _count(
            # A digital product paid for and not released (D-132).
            db,
            select(func.count()).select_from(SellerOrder).where(paying.waiting_for_staff()),
        )
        + _count(
            # The buyer got it, the shop says otherwise (D-134).
            db,
            select(func.count()).select_from(SellerOrder).where(received.waiting_for_staff()),
        )
    )
    live = on_sale(db).subquery()
    sink_after = timedelta(days=settings_store.get_int(db, "offers.sink_after_days"))
    live_offers, products_with_offers, fresh_offers = db.execute(
        select(
            func.count(live.c.line.distinct()),
            func.count(func.distinct(live.c.product_id)),
            func.count(live.c.line.distinct()).filter(
                live.c.price_confirmed_at >= now - sink_after
            ),
        ).select_from(live)
    ).one()
    searches = _count(
        db,
        select(func.count())
        .select_from(SearchQuery)
        .where(SearchQuery.created_at >= period.start, SearchQuery.created_at < period.end),
    )
    zero_result = _count(
        db,
        select(func.count())
        .select_from(SearchQuery)
        .where(
            SearchQuery.created_at >= period.start,
            SearchQuery.created_at < period.end,
            SearchQuery.result_count == 0,
        ),
    )
    # A cart is empty again once it was ordered: so those are the orders, and beside them each cart
    # that still holds something of this time (D-189; before, only the last were counted, and more
    # orders stood below than carts).
    carts = orders + _count(
        db,
        select(func.count(func.distinct(CartItem.cart_id)))
        .join(Cart, Cart.id == CartItem.cart_id)
        .where(CartItem.created_at >= period.start, CartItem.created_at < period.end),
    )

    def share(part: int, whole: int) -> float | None:
        return round(part / whole, 4) if whole else None

    return {
        "days": days,
        "from_time": period.start,
        "to_time": period.end,
        "orders": orders,
        "seller_orders": sum(by_status.values()),
        "seller_orders_by_status": by_status,
        "completed_value_santim": completed_value,
        "fees_santim": fees,
        "median_minutes_to_confirm": round(statistics.median(answer_minutes), 1)
        if answer_minutes
        else None,
        "answered_share": share(answered, sum(by_status.values())),
        "delivery_success_share": share(delivered, delivered + failed_deliveries),
        "problems_opened": problems_opened,
        "problems_open": problems_open,
        "data_requests_open": data_requests.waiting(db),
        "live_offers": live_offers,
        "products_with_offers": products_with_offers,
        "offers_per_product": round(live_offers / products_with_offers, 2)
        if products_with_offers
        else None,
        "fresh_price_share": share(fresh_offers, live_offers),
        "funnel": {
            "searches": searches,
            "zero_result_searches": zero_result,
            "carts_filled": carts,
            "orders": orders,
        },
    }

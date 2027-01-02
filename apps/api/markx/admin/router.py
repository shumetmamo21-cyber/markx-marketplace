"""Admin routes (blueprint D.18, C.4; D-065).

`/admin/audit-log`               the audit-log viewer (AD-17)        read_audit_log
`/admin/settings`                switches and risk limits (AD-06, AD-13)
`/admin/rest-days`               days of rest for everybody (D-171)   manage_staff_and_settings
`/admin/staff`                   staff accounts and roles (AD-06)    manage_staff_and_settings
`/admin/dispatch-board`          parts waiting for a rider (AD-05)   intervene_in_orders
`/admin/today`                   what waits, and the first goal (D-148)  any staff
`/admin/before-customers`        the twelve marks before real customers (D-162)  manage_staff_and_settings
`/admin/dashboard`               the business dashboard (AD-14)      find_orders
`/admin/accounts`                account recovery codes (D-119)      handle_cases
"""

from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import UTC, date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Request

from markx.accounts import data_requests, passwords, telegram_removal
from markx.accounts.deps import AnyStaff, Principal, refuse_unproved, require_staff
from markx.accounts.models import StaffRole
from markx.accounts.permissions import StaffCapability, staff_can
from markx.accounts.schemas import (
    AccountLookupIn,
    AccountLookupOut,
    AwaitingApprovalOut,
    DataRequestAnswerIn,
    DataRequestCloseIn,
    InvitationLinkOut,
    ProveIn,
    RecoveryCheckIn,
    RecoveryCodeOut,
    RecoveryRequestOut,
    StaffDataRequestOut,
    StaffStepUpIn,
    StaffTelegramRemovalOut,
    TelegramRemovalStopIn,
)
from markx.admin import by_phone, earnings, goals, launch, service
from markx.admin.schemas import (
    AuditEntryOut,
    BusinessDashboardOut,
    DispatchRowOut,
    EarningsOut,
    FirstGoalOut,
    LaunchMarkOut,
    LaunchMarksOut,
    LaunchSayIn,
    RefusedLatelyOut,
    RefusedOut,
    SettingIn,
    SettingOut,
    StaffAccountOut,
    StaffActiveIn,
    StaffInvitationIn,
    StaffRoleIn,
    TodayOut,
    WaitingOut,
)
from markx.core.errors import PermissionDenied
from markx.core.http import Db, client_ip
from markx.core.paging import more
from markx.core.schemas import Ok
from markx.core.turns.queue import InOwnTurn
from markx.notifications import staff_texts
from markx.ops import refused, waiting
from markx.orders import selectors as order_selectors
from markx.orders.schemas import ConfirmByPhoneIn, OrderOut
from markx.sellers import opening
from markx.sellers.opening_schemas import RestDayIn, RestDayOut
from markx.teams import staff_keys
from markx.teams.schemas import (
    AuthenticatorLinkOut,
    NewAuthenticatorOut,
    StaffCodeIn,
    StaffLostIn,
    StaffPasswordIn,
    TeamInvitationMadeOut,
    TeamInvitationOut,
)

router = APIRouter(prefix="/admin", tags=["admin: operations"])

AuditReader = Annotated[Principal, Depends(require_staff(StaffCapability.READ_AUDIT_LOG))]
LaunchItem = Literal[
    "legal", "lawyer", "secrets", "key", "monitor", "devices", "test_data", "wanted"
]
StaffManager = Annotated[
    Principal, Depends(require_staff(StaffCapability.MANAGE_STAFF_AND_SETTINGS))
]
# Whoever lets somebody into the staff, or changes what they may do, has just shown who they
# are (D-190).
StaffOpener = Annotated[
    Principal, Depends(require_staff(StaffCapability.MANAGE_STAFF_AND_SETTINGS, proved=True))
]
OrderIntervener = Annotated[Principal, Depends(require_staff(StaffCapability.INTERVENE_IN_ORDERS))]
DashboardReader = Annotated[Principal, Depends(require_staff(StaffCapability.FIND_ORDERS))]
# Account recovery is a support case (D-119): super admin, operations, support.
CaseHandler = Annotated[Principal, Depends(require_staff(StaffCapability.HANDLE_CASES))]
SettingKey = Annotated[str, Path(pattern=r"^[a-z_]+\.[a-z_]+$", max_length=80)]


def _role(principal: Principal) -> str:
    assert principal.staff is not None
    return principal.staff.role


@router.get("/audit-log", response_model=list[AuditEntryOut])
def audit_log(
    staff: AuditReader,
    db: Db,
    action: Annotated[str | None, Query(pattern=r"^[a-z_]+(\.[a-z_]+)*\.?$", max_length=80)] = None,
    target_type: Annotated[str | None, Query(pattern=r"^[a-z_]+$", max_length=60)] = None,
    target_id: Annotated[str | None, Query(max_length=80)] = None,
    actor_user_id: uuid.UUID | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    before: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[AuditEntryOut]:
    """Newest first. Page with `before` set to the last id received. `action`
    ending in a dot matches every action under it ("seller.")."""
    return [
        AuditEntryOut.model_validate(entry)
        for entry in service.audit_entries(
            db,
            action=action,
            target_type=target_type,
            target_id=target_id,
            actor_user_id=actor_user_id,
            since=since,
            until=until,
            before=before,
            limit=limit,
        )
    ]


@router.get("/settings", response_model=list[SettingOut])
def settings(staff: AnyStaff, db: Db) -> list[SettingOut]:
    """Every switch and limit with its default and current value, and whether
    this member of staff may change it: the super administrator any, and
    operations the risk limits (C.4)."""
    role = _role(staff)
    if not (
        staff_can(role, StaffCapability.MANAGE_STAFF_AND_SETTINGS)
        or staff_can(role, StaffCapability.CHANGE_DELIVERY_AND_RISK)
    ):
        raise PermissionDenied("permission_denied", "Your role does not allow this.")
    return [SettingOut.model_validate(row) for row in service.list_settings(db, role)]


@router.put("/settings/{key}", response_model=SettingOut)
def change_setting(
    key: SettingKey, body: SettingIn, staff: AnyStaff, request: Request, db: Db
) -> SettingOut:
    """Audit-logged with the value before and after; the other super administrators are told. It
    needs the staff password once more, or a staff sign-in of the last ten minutes (D-190)."""
    service.refuse_setting(_role(staff), key)
    refuse_unproved(staff)
    return SettingOut.model_validate(
        service.change_setting(db, staff.actor(request), _role(staff), key, body.value)
    )


# -- days of rest for everybody (D-171) ----------------------------------------------------------


@router.get("/rest-days", response_model=list[RestDayOut])
def read_rest_days(_staff: StaffManager, db: Db) -> list[RestDayOut]:
    """The days of rest to come."""
    return [
        RestDayOut(day=one.day, name_en=one.name_en, name_am=one.name_am)
        for one, _ in opening.coming_rest_days(db, datetime.now(UTC))
    ]


@router.put("/rest-days/{day}", response_model=list[RestDayOut])
def say_rest_day(
    day: date, body: RestDayIn, staff: StaffManager, request: Request, db: Db
) -> list[RestDayOut]:
    """Enter a day of rest, correct its name, or take it back (`is_active` false). No shop's time
    runs on it, unless that shop says that it is open."""
    opening.say_rest_day(
        db, staff.actor(request), day,
        name_en=body.name_en, name_am=body.name_am, is_active=body.is_active,
    )  # fmt: skip
    return read_rest_days(staff, db)


@router.get("/staff", response_model=list[StaffAccountOut])
def list_staff(staff: StaffManager, db: Db) -> list[StaffAccountOut]:
    return [StaffAccountOut.model_validate(row) for row in service.staff_rows(db)]


@router.get("/staff/invitations", response_model=list[TeamInvitationOut])
def list_staff_invitations(staff: StaffManager, db: Db) -> list[TeamInvitationOut]:
    """The open invitation links to MarkX's staff (F-37, D-127), oldest
    first: who accepted each, to be confirmed by whoever made it."""
    rows = service.staff_invitations(db, staff.user.id)
    return [TeamInvitationOut.model_validate(row) for row in rows]


@router.post("/staff/invitations", response_model=TeamInvitationMadeOut, status_code=201)
def make_staff_invitation(
    body: StaffInvitationIn,
    staff: StaffOpener,
    request: Request,
    db: Db,
    lang: Annotated[Literal["am", "en"], Query()] = "am",
) -> TeamInvitationMadeOut:
    """A new invitation link to MarkX's staff, for one role (F-37, D-127).
    No member of staff is made from a typed phone number. The person opens
    the link, signs in to their own account, chooses their own password and
    authenticator, and accepts; nobody becomes staff until whoever made the
    link confirms. The link works for one person, ends when `expires_at` is
    reached and can be cancelled; it is shown only here. `lang` is the
    language the page behind the link opens in; `name` is needed when the
    caller's own account has none."""
    actor = staff.actor(request)
    made = service.invite_staff(db, actor, role=body.role, language=lang, maker_name=body.name)
    (row,) = [
        r for r in service.staff_invitations(db, staff.user.id) if r["id"] == made.invitation.id
    ]
    return TeamInvitationMadeOut(link=made.link, invitation=TeamInvitationOut.model_validate(row))


@router.post("/staff/invitations/{invitation_id}/confirm", response_model=StaffAccountOut)
def confirm_staff_invitation(
    invitation_id: uuid.UUID, staff: StaffOpener, request: Request, db: Db
) -> StaffAccountOut:
    """Whoever made the link confirms the person who accepted it. Only this
    makes the staff account, with the password and authenticator the person
    chose. Only the maker of the link can do this (`invitation_not_yours`)."""
    created = service.confirm_staff_invitation(db, staff.actor(request), invitation_id)
    (row,) = [r for r in service.staff_rows(db) if r["id"] == created.id]
    return StaffAccountOut.model_validate(row)


@router.delete("/staff/invitations/{invitation_id}", response_model=Ok)
def cancel_staff_invitation(
    invitation_id: uuid.UUID, staff: StaffManager, request: Request, db: Db
) -> Ok:
    """Cancel an open invitation link: its maker, or any other super
    administrator. It stops working at once, also for a person who had
    accepted and was waiting."""
    service.cancel_staff_invitation(db, staff.actor(request), invitation_id)
    return Ok()


@router.post("/staff/{staff_id}/role", response_model=StaffAccountOut)
def change_staff_role(
    staff_id: uuid.UUID, body: StaffRoleIn, staff: StaffOpener, request: Request, db: Db
) -> StaffAccountOut:
    """Ends the member's staff sessions: a new role needs a new sign-in."""
    changed = service.change_staff_role(db, staff.actor(request), staff_id, body.role)
    (row,) = [r for r in service.staff_rows(db) if r["id"] == changed.id]
    return StaffAccountOut.model_validate(row)


@router.post("/staff/{staff_id}/active", response_model=StaffAccountOut)
def set_staff_active(
    staff_id: uuid.UUID, body: StaffActiveIn, staff: StaffManager, request: Request, db: Db
) -> StaffAccountOut:
    """Deactivating takes effect on the member's next request, and is done at once. Switching
    somebody on again needs the staff password once more, or a staff sign-in of the last ten
    minutes (D-190)."""
    if body.active:
        refuse_unproved(staff)
    changed = service.set_staff_active(
        db, staff.actor(request), staff_id, active=body.active, reason=body.reason
    )
    (row,) = [r for r in service.staff_rows(db) if r["id"] == changed.id]
    return StaffAccountOut.model_validate(row)


@router.post(
    "/staff/{staff_id}/authenticator-link", response_model=AuthenticatorLinkOut, status_code=201
)
def make_authenticator_link(
    staff_id: uuid.UUID, staff: StaffOpener, request: Request, db: Db,
    lang: Annotated[Literal["am", "en"], Query()] = "am",
    body: StaffLostIn | None = None,
) -> AuthenticatorLinkOut:  # fmt: skip
    """A link that works once, for somebody of the staff who lost the authenticator (D-151),
    the password, or both (D-158). It is shown only here. The person signs in with Telegram
    and gives what they still have. A newer link ends the one before."""
    asked = body or StaffLostIn()
    made = service.make_authenticator_link(
        db, staff.actor(request), staff_id, language=lang, lost=asked.lost, spoken=asked.spoken
    )
    return AuthenticatorLinkOut(link=made.url, expires_at=made.expires_at)


# -- staff's own keys (D-151) ---------------------------------------------------------------


@router.post("/prove", response_model=Ok, dependencies=[InOwnTurn])
def prove_it_is_me(body: ProveIn, staff: AnyStaff, request: Request, db: Db) -> Ok:
    """The staff password once more, before an important step (D-190): who joins the staff or gets
    another role, a fee, a setting. It holds for ten minutes in this sign-in. The step itself says
    when it needs this (`staff_password_required`). A wrong one counts like a wrong sign-in."""
    staff_keys.prove(db, staff.user, staff.session, body.password, client_ip(request))
    return Ok()


@router.post("/my-sign-in/password", response_model=Ok, dependencies=[InOwnTurn])
def change_my_staff_password(
    body: StaffPasswordIn, staff: AnyStaff, request: Request, db: Db
) -> Ok:
    """A new staff password, with the old one and a code from the authenticator. Every other
    sign-in of this member of staff ends."""
    staff_keys.change_password(
        db, staff.actor(request), staff.user, staff.session, password=body.password,
        totp_code=body.totp_code, new_password=body.new_password,
    )  # fmt: skip
    return Ok()


@router.post(
    "/my-sign-in/authenticator",
    response_model=NewAuthenticatorOut,
    status_code=201,
    dependencies=[InOwnTurn],
)
def begin_my_new_authenticator(
    body: StaffStepUpIn, staff: AnyStaff, request: Request, db: Db
) -> NewAuthenticatorOut:
    """The key of a new authenticator, shown only here. The old one works until a code from
    the new one was sent to `.../confirm`."""
    key = staff_keys.begin(
        db, staff.actor(request), staff.user, password=body.password, totp_code=body.totp_code
    )
    return NewAuthenticatorOut.of(key)


@router.post("/my-sign-in/authenticator/confirm", response_model=Ok)
def confirm_my_new_authenticator(
    body: StaffCodeIn, staff: AnyStaff, request: Request, db: Db
) -> Ok:
    """A code from the new authenticator: from now on it counts, and every other sign-in of
    this member of staff ends."""
    staff_keys.finish(db, staff.actor(request), staff.user, staff.session, totp_code=body.totp_code)
    return Ok()


@router.post("/staff/{staff_id}/invitation", response_model=InvitationLinkOut, status_code=201)
def invite_staff(
    staff_id: uuid.UUID, staff: StaffOpener, request: Request, db: Db
) -> InvitationLinkOut:
    """An invitation link for a member of staff whose account was made by
    phone number, when nobody has ever signed in to it (F-36, D-121; the
    list says so with `can_invite`). A phone number never connects Telegram
    to an existing account: the person opens this link in Telegram and
    shares their number there, and only the Telegram account that has the
    number is connected. Their staff step stays the password and the
    authenticator code. The link works once and is shown only here; a newer
    one replaces it. Refused (`invitation_not_available`) for anyone who
    signs in already."""
    made = service.staff_invitation(db, staff.actor(request), staff_id)
    return InvitationLinkOut(link=made.link, expires_at=made.expires_at)


@router.get("/dispatch-board", response_model=list[DispatchRowOut])
def dispatch_board(
    staff: OrderIntervener, db: Db, limit: Annotated[int, more()] = 100
) -> list[DispatchRowOut]:
    """Parts waiting to leave a shop by rider or courier, oldest first (AD-05)."""
    return [
        DispatchRowOut.model_validate(row)
        for row in service.dispatch_board(db, now=datetime.now(UTC), limit=limit)
    ]


@router.get("/today", response_model=TodayOut)
def today(staff: AnyStaff, db: Db) -> TodayOut:
    """What waits for this member of staff (D-148), counted where the daily message of D-146
    counts it; and for the super administrator the first goal."""
    assert staff.staff is not None
    role = staff.staff.role
    waits = waiting.what_waits(db, datetime.now(UTC), user_id=staff.user.id, role=role)
    return TodayOut(
        waiting=[WaitingOut(**asdict(one)) for one in waits],
        goal=FirstGoalOut.model_validate(asdict(goals.first_goal(db)))
        if role == StaffRole.SUPER_ADMIN
        else None,
        earnings=[EarningsOut(**asdict(one)) for one in earnings.both(db, datetime.now(UTC))]
        if role == StaffRole.SUPER_ADMIN
        else None,
        refused=_refused(db) if role == StaffRole.SUPER_ADMIN else None,
        being_settled=waiting.being_settled(db)
        if staff_can(role, StaffCapability.HANDLE_CASES)
        else 0,
        worker_quiet_since=waiting.worker_quiet_since(db, datetime.now(UTC))
        if role == StaffRole.SUPER_ADMIN
        else None,
    )


def _refused(db: Db) -> RefusedLatelyOut:
    found = refused.lately(db, datetime.now(UTC))
    return RefusedLatelyOut(
        people=found.people,
        because_of_strangers=found.because_of_strangers,
        rules=[
            RefusedOut(
                **asdict(one),
                name_en=staff_texts.REFUSED_RULES[one.rule]["en"],
                name_am=staff_texts.REFUSED_RULES[one.rule]["am"],
            )
            for one in found.rules
            if one.rule in staff_texts.REFUSED_RULES
        ],
    )


def _launch(db: Db) -> LaunchMarksOut:
    marks = launch.marks(db)
    return LaunchMarksOut(
        done=sum(one.state == "done" for one in marks),
        marks=[LaunchMarkOut.model_validate(asdict(one)) for one in marks],
    )


@router.get("/before-customers", response_model=LaunchMarksOut)
def before_customers(staff: StaffManager, db: Db) -> LaunchMarksOut:
    """How far MarkX is from real customers (D-162): twelve marks, each from what MarkX reads
    itself and from what only the founder can say."""
    return _launch(db)


@router.put("/before-customers/{item}", response_model=LaunchMarksOut)
def say_before_customers(
    item: LaunchItem, body: LaunchSayIn, staff: StaffManager, request: Request, db: Db
) -> LaunchMarksOut:
    """The founder says it, with a short note. What MarkX reads itself has no such address."""
    launch.say(db, staff.actor(request), item, body.note)
    return _launch(db)


@router.delete("/before-customers/{item}", response_model=LaunchMarksOut)
def take_back_before_customers(
    item: LaunchItem, at: datetime, staff: StaffManager, request: Request, db: Db
) -> LaunchMarksOut:
    """`at`: when what is taken back was said, as the page shows it."""
    launch.take_back(db, staff.actor(request), item, at)
    return _launch(db)


@router.get("/dashboard", response_model=BusinessDashboardOut)
def dashboard(
    staff: DashboardReader, db: Db, days: Annotated[int, Query(ge=1, le=366)] = 7
) -> BusinessDashboardOut:
    return BusinessDashboardOut.model_validate(
        service.dashboard(db, now=datetime.now(UTC), days=days)
    )


# -- account recovery (D-119) -------------------------------------------------------------


def _request_out(request: passwords.RecoveryRequest | None) -> RecoveryRequestOut | None:
    if request is None:
        return None
    return RecoveryRequestOut(
        code_id=request.code_id,
        requested_at=request.requested_at,
        usable_from=request.usable_from,
        expires_at=request.expires_at,
        needs_approval=request.needs_approval,
        approved=request.approved,
    )


@router.post("/accounts/lookup", response_model=AccountLookupOut)
def look_up_account(
    body: AccountLookupIn, staff: CaseHandler, request: Request, db: Db
) -> AccountLookupOut:
    """The account with an email address, for a person who forgot their
    password and has no Telegram (D-119). Written to the audit log. The
    address travels in the body, never in a web address. Never the phone
    number (it proves nothing: numbers are recycled, D-101 rule 2a), and
    never the details staff must ask the person for."""
    found = passwords.find_account(db, staff.actor(request), raw_email=body.email)
    return AccountLookupOut.model_validate(
        {
            "user_id": found.user_id,
            "name": found.name,
            "email": found.email,
            "telegram_connected": found.telegram_connected,
            "created_at": found.created_at,
            "shops": found.shops,
            "is_staff": found.is_staff,
            "open_code_expires_at": found.open_code_expires_at,
            "refusal": found.refusal,
            "request": _request_out(found.request),
            "wrong_checks": found.wrong_checks,
        }
    )


@router.post("/accounts/{user_id}/recovery-code", response_model=RecoveryCodeOut, status_code=201)
def make_recovery_code(
    user_id: uuid.UUID,
    staff: CaseHandler,
    request: Request,
    db: Db,
    body: RecoveryCheckIn | None = None,
) -> RecoveryCodeOut:
    """A one-time recovery code for that account, shown once (D-119). Only
    for an account without Telegram and with orders, after the person told
    staff the code of one of their orders, an item in it and the day it was
    placed (`body`). It works after the waiting period (P-119-19) and, when
    another member of staff could help, once they approved it (P-119-21).
    Logged; refused for your own account, for anyone in a shop you belong
    to, and for staff accounts. Replaces any earlier code."""
    check = (
        passwords.RecoveryCheck(
            order_code=body.order_code, item=body.item, ordered_on=body.ordered_on
        )
        if body is not None
        else None
    )
    issued = passwords.issue_recovery_code(db, staff.actor(request), user_id=user_id, check=check)
    return RecoveryCodeOut(
        code=issued.code,
        usable_from=issued.usable_from,
        expires_at=issued.expires_at,
        needs_approval=issued.needs_approval,
    )


@router.get("/accounts/recovery-codes", response_model=list[AwaitingApprovalOut])
def recovery_codes_awaiting_approval(
    staff: CaseHandler, request: Request, db: Db
) -> list[AwaitingApprovalOut]:
    """Recovery codes waiting for a second member of staff (P-119-21)."""
    return [
        AwaitingApprovalOut(
            code_id=row.code_id,
            user_id=row.user_id,
            email=row.email,
            issued_by=row.issued_by,
            issued_by_you=row.issued_by_you,
            requested_at=row.requested_at,
            usable_from=row.usable_from,
            expires_at=row.expires_at,
            checked_order=row.checked_order,
        )
        for row in passwords.awaiting_approval(db, staff.actor(request))
    ]


@router.post("/accounts/recovery-codes/{code_id}/approve", response_model=RecoveryRequestOut)
def approve_recovery_code(
    code_id: uuid.UUID, staff: CaseHandler, request: Request, db: Db
) -> RecoveryRequestOut:
    """A second member of staff approves a recovery code (P-119-21): never
    the one who made it; the not-your-own-shop rule applies. Logged."""
    approved = _request_out(passwords.approve_recovery_code(db, staff.actor(request), code_id))
    assert approved is not None
    return approved


@router.post("/accounts/recovery-codes/{code_id}/reject", response_model=Ok)
def reject_recovery_code(code_id: uuid.UUID, staff: CaseHandler, request: Request, db: Db) -> Ok:
    """Stop a recovery code before it is used: not approved, or withdrawn.
    The person is told in the app. Logged."""
    passwords.reject_recovery_code(db, staff.actor(request), code_id)
    return Ok()


# -- a Telegram account taken off for good (F-24, D-135) ----------------------------------------


@router.get("/telegram-removals", response_model=list[StaffTelegramRemovalOut])
def list_telegram_removals(
    staff: CaseHandler, request: Request, db: Db
) -> list[StaffTelegramRemovalOut]:
    """Owners who take a Telegram account off their account for good, the oldest
    first: those that wait for two members of staff, and those that can still be
    called back."""
    return [
        StaffTelegramRemovalOut.model_validate(asdict(row))
        for row in telegram_removal.for_staff(db, staff.actor(request))
    ]


@router.post("/telegram-removals/{removal_id}/check", response_model=Ok)
def check_telegram_removal(
    removal_id: uuid.UUID, body: RecoveryCheckIn, staff: CaseHandler, request: Request, db: Db
) -> Ok:
    """The first of two: what the person told you about one of the account's own
    orders, as for a recovery code. Logged, a wrong try too."""
    telegram_removal.check(
        db, staff.actor(request), removal_id,
        order_code=body.order_code, item=body.item, ordered_on=body.ordered_on,
    )  # fmt: skip
    return Ok()


@router.post("/telegram-removals/{removal_id}/approve", response_model=Ok)
def approve_telegram_removal(
    removal_id: uuid.UUID, staff: CaseHandler, request: Request, db: Db
) -> Ok:
    """The second of two, never the one who checked it: signing in with that
    Telegram account stops, and it is taken off seven days later. Logged."""
    telegram_removal.approve(db, staff.actor(request), removal_id)
    return Ok()


@router.post("/telegram-removals/{removal_id}/stop", response_model=Ok)
def stop_telegram_removal(
    removal_id: uuid.UUID, body: TelegramRemovalStopIn, staff: CaseHandler, request: Request, db: Db
) -> Ok:
    """Refuse it, or call it back while it can still be: the Telegram account
    stays. Logged with the reason."""
    telegram_removal.stop(db, staff.actor(request), removal_id, reason=body.reason)
    return Ok()


# -- requests about somebody's data (C-28, D-134) ----------------------------------------------


@router.get("/data-requests", response_model=list[StaffDataRequestOut])
def list_data_requests(
    staff: CaseHandler,
    request: Request,
    db: Db,
    status: Literal["open", "closed"] = "open",
    limit: Annotated[int, more()] = 100,
) -> list[StaffDataRequestOut]:
    """Who asks MarkX to see, correct or delete their data, and since when: the
    open ones, the oldest first, or the closed ones. Who opened them is logged."""
    return [
        StaffDataRequestOut.model_validate(row)
        for row in data_requests.for_staff(
            db, staff.actor(request), is_open=status == "open", limit=limit
        )
    ]


@router.post("/data-requests/{request_id}/answer", response_model=StaffDataRequestOut)
def answer_data_request(
    request_id: uuid.UUID, body: DataRequestAnswerIn, staff: CaseHandler, request: Request, db: Db
) -> StaffDataRequestOut:
    """Write to the person: they are told, and read it on their account page.
    Nothing is exported, corrected or deleted by this."""
    return StaffDataRequestOut.model_validate(
        data_requests.answer(
            db, staff.actor(request), request_id, body=body.body,
            idempotency_key=body.idempotency_key,
        )
    )  # fmt: skip


@router.post("/data-requests/{request_id}/close", response_model=StaffDataRequestOut)
def close_data_request(
    request_id: uuid.UUID, body: DataRequestCloseIn, staff: CaseHandler, request: Request, db: Db
) -> StaffDataRequestOut:
    """Done, or refused with the reason in the answer. Only once it was answered."""
    return StaffDataRequestOut.model_validate(
        data_requests.close(db, staff.actor(request), request_id, refused=body.outcome == "refused")
    )


# -- a buyer who cannot show the code (D-183) ---------------------------------------------------


@router.post(
    "/orders/seller-orders/{seller_order_id}/confirm-by-phone",
    response_model=OrderOut,
    dependencies=[InOwnTurn],
)
def confirm_by_phone(
    seller_order_id: uuid.UUID,
    body: ConfirmByPhoneIn,
    staff: CaseHandler,
    request: Request,
    db: Db,
    lang: Annotated[str, Query(pattern="^(am|en)$")] = "am",
) -> OrderOut:
    """The buyer cannot show the code, and staff called them: from now on the part counts as handed
    over, exactly as with the code. The staff password is typed once more; whom they reached, and at
    which number, is written down."""
    part = by_phone.confirm(
        db, staff.actor(request), staff.user, seller_order_id,
        reached=body.reached, phone=body.phone, password=body.password,
    )  # fmt: skip
    return OrderOut.model_validate(order_selectors.staff_order_by_id(db, part.order_id, lang))

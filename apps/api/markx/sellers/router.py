"""Seller routes (blueprint F.5).

`/seller/...`        the seller dashboard, always scoped to one seller the
                     caller belongs to, through `require_seller`
`/admin/sellers/...` the staff queue (AD-01); staff sessions only
`/catalog/stores`    the public store page
`/documents/...`     private documents, through five-minute signed links
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from sqlalchemy.orm import Session

from markx.accounts import passwords
from markx.accounts.deps import (
    CurrentPrincipal,
    Principal,
    SellerContext,
    load_seller_context,
    refuse_unproved,
    require_seller,
    require_staff,
)
from markx.accounts.models import AccountInvitationKind, SessionKind, TeamInvitation, User
from markx.accounts.permissions import (
    SellerCapability,
    StaffCapability,
    seller_can,
    seller_capabilities,
)
from markx.accounts.schemas import InvitationLinkOut
from markx.audit.service import record_view
from markx.billing import payments as bill_payments
from markx.billing import service as billing
from markx.billing.router import BillClaimIn, OwedBillsOut
from markx.core import ratelimit, settings_store
from markx.core.errors import NotFound, PermissionDenied
from markx.core.http import Db
from markx.core.paging import more
from markx.core.schemas import Ok
from markx.core.storage import public_url
from markx.core.turns.queue import InOwnTurn
from markx.delivery import places, shops
from markx.delivery.schemas import ShopDeliveryPublicOut, ShopTownIn, WhereOut
from markx.offers import digital
from markx.offers.schemas import WrongGoodsOut
from markx.orders import went_wrong
from markx.performance import service as performance
from markx.rules import service as rules
from markx.sellers import buyer_payments, first_steps, history, opening, selectors, service
from markx.sellers.logos import logo_file
from markx.sellers.models import BuyerPaymentAccount, DocumentType, SeenHow, Seller, Store
from markx.sellers.opening_schemas import (
    AwayIn,
    ShopHoursIn,
    ShopHoursOut,
    ShopRestDayIn,
)
from markx.sellers.schemas import (
    ApplicationIn,
    ApproveIn,
    BuyerPaymentAccountIn,
    BuyerPaymentAccountOut,
    DocumentEndIn,
    DocumentLinkOut,
    DocumentOut,
    DocumentReviewIn,
    EarlierShopOut,
    EligibilityOut,
    FirstStepIn,
    FirstStepOut,
    InvitationIn,
    InvitationOut,
    LegalOut,
    LegalUpdateIn,
    MemberOut,
    PayoutAccountIn,
    PayoutAccountOut,
    PublicStoreOut,
    ReasonIn,
    SellerAdminOut,
    SellerListItemOut,
    SellerOut,
    ShopLinkOut,
    StoreBriefOut,
    StoreOut,
    StoreUpdateIn,
    TeamInvitationIn,
    TeamRoomOut,
    VerificationLevelIn,
)
from markx.teams import service as team_invitations
from markx.teams.schemas import InvitedPersonOut, TeamInvitationMadeOut, TeamInvitationOut

router = APIRouter(prefix="/seller", tags=["seller"])
admin_router = APIRouter(prefix="/admin/sellers", tags=["admin: sellers"])
public_router = APIRouter(tags=["stores"])

# Blueprint C.3, by capability. `AnyMember` is membership alone.
AnyMember = Annotated[SellerContext, Depends(require_seller())]
StoreEditor = Annotated[SellerContext, Depends(require_seller(SellerCapability.EDIT_STORE))]
TeamManager = Annotated[SellerContext, Depends(require_seller(SellerCapability.MANAGE_STAFF))]
# Whoever lets somebody into the team has just shown who they are (D-190).
TeamOpener = Annotated[
    SellerContext, Depends(require_seller(SellerCapability.MANAGE_STAFF, proved=True))
]
LegalOwner = Annotated[
    SellerContext, Depends(require_seller(SellerCapability.CHANGE_LEGAL_DETAILS))
]
PayoutOwner = Annotated[
    SellerContext, Depends(require_seller(SellerCapability.CHANGE_PAYOUT_ACCOUNT))
]
ClosingOwner = Annotated[
    SellerContext, Depends(require_seller(SellerCapability.TRANSFER_OR_CLOSE, proved=True))
]

# Blueprint C.4.
SellerReviewer = Annotated[Principal, Depends(require_staff(StaffCapability.REVIEW_SELLERS))]
DocumentViewer = Annotated[Principal, Depends(require_staff(StaffCapability.VIEW_DOCUMENTS))]


def _legal_out(db: Session, seller: Seller) -> LegalOut:
    return LegalOut(
        legal_name=seller.legal_name, trade_name=seller.trade_name, tin=seller.tin,
        licence_number=seller.licence_number, contact_phone=seller.contact_phone,
        town=WhereOut.model_validate(places.of_shops(db, [seller.id])[seller.id]),
        place_name=seller.place_name, shop_address=seller.shop_address,
        shop_latitude=seller.shop_latitude, shop_longitude=seller.shop_longitude,
    )  # fmt: skip


def _seller_out(db: Db, context: SellerContext) -> SellerOut:
    seller, role = context.seller, context.member.role
    store = service.get_store(db, seller.id)
    is_owner = seller_can(role, SellerCapability.CHANGE_LEGAL_DETAILS)
    return SellerOut(
        id=seller.id,
        kind=seller.kind,
        trade_name=seller.trade_name,
        status=seller.status,
        review_state=seller.review_state,
        review_note=seller.review_note,
        verification_level=seller.verification_level,
        checks=service.verification_checks(db, seller),
        plan=seller.plan,
        submitted_at=seller.submitted_at,
        recheck_due_on=seller.recheck_due_on,
        store=StoreBriefOut(slug=store.slug, name=store.name),
        role=role,
        capabilities=seller_capabilities(role),
        missing=service.application_missing(db, seller) if is_owner else [],
    )


# -- applying --------------------------------------------------------------------


@router.get("/eligibility", response_model=EligibilityOut)
def read_eligibility(principal: CurrentPrincipal, db: Db) -> EligibilityOut:
    """Whether the signed-in person may apply to sell: anyone signed in, unless staff switch
    invitations on again (D-118), or a shop of theirs still owes MarkX a bill (D-131)."""
    return EligibilityOut(**service.application_eligibility(db, principal.user))


@router.get("/link", response_model=ShopLinkOut)
def read_link_for_a_name(
    principal: CurrentPrincipal,
    db: Db,
    name: Annotated[str, Query(min_length=1, max_length=200)],
) -> ShopLinkOut:
    """The link that a shop of this name would get, an Amharic name by its sound (D-192). The
    application shows it before it is sent, and sends it along as `store_slug`."""
    return ShopLinkOut(slug=service.link_for(db, name))


@router.get("/owed", response_model=OwedBillsOut)
def read_owed_bills(principal: CurrentPrincipal, db: Db) -> OwedBillsOut:
    """The bills that the shops this person opened still have to pay MarkX, those of a closed shop
    too, and how to pay (D-131)."""
    return _owed(db, principal.user.id)


@router.post("/owed/{bill_id}/claim", response_model=OwedBillsOut)
def say_owed_bill_paid(
    bill_id: uuid.UUID, body: BillClaimIn, principal: CurrentPrincipal, request: Request, db: Db
) -> OwedBillsOut:
    """ "I have paid" from whoever opened the shop, also when it is closed (D-175)."""
    if principal.session.kind == SessionKind.STAFF:
        raise PermissionDenied(
            "seller_session_required", "Sign in with your phone code to manage a store."
        )
    bill_payments.say_paid(
        db, principal.actor(request), bill_id, **body.model_dump(), now=datetime.now(UTC)
    )
    return _owed(db, principal.user.id)


def _owed(db: Session, user_id: uuid.UUID) -> OwedBillsOut:
    owed = billing.owed_by(db, user_id, datetime.now(UTC))
    return OwedBillsOut.model_validate(
        {
            "bills": billing.bills_out(db, owed.bills),
            "credit_santim": owed.credit_santim,
            **billing.payment_terms(db),
        }
    )


@router.post("/applications", response_model=SellerOut, status_code=201)
def start_application(
    body: ApplicationIn, principal: CurrentPrincipal, request: Request, db: Db
) -> SellerOut:
    if principal.session.kind == SessionKind.STAFF:
        raise PermissionDenied(
            "seller_session_required", "Sign in with your phone code to manage a store."
        )
    ratelimit.hit(f"seller-apply:{principal.user.id}", 5, timedelta(hours=1))
    seller = service.start_application(
        db, principal.actor(request), principal.user,
        service.ApplicationInput(
            kind=body.kind, legal_name=body.legal_name, trade_name=body.trade_name, tin=body.tin,
            licence_number=body.licence_number, contact_phone=body.contact_phone,
            shop_address=body.shop_address, shop_latitude=body.shop_latitude,
            shop_longitude=body.shop_longitude, store_slug=body.store_slug,
            rules_version=body.rules_version, town=body.town, place_name=body.place_name,
        ),
    )  # fmt: skip
    return _seller_out(db, load_seller_context(db, principal, seller.id, None))


@router.get("/{seller_id}", response_model=SellerOut)
def read_seller(context: AnyMember, db: Db) -> SellerOut:
    return _seller_out(db, context)


@router.get("/{seller_id}/legal", response_model=LegalOut)
def read_legal(context: LegalOwner, db: Db) -> LegalOut:
    return _legal_out(db, context.seller)


@router.patch("/{seller_id}/legal", response_model=LegalOut)
def update_legal(body: LegalUpdateIn, context: LegalOwner, request: Request, db: Db) -> LegalOut:
    seller = service.update_legal_details(
        db, context.principal.actor(request), context.seller, **body.model_dump()
    )
    return _legal_out(db, seller)


@router.post("/{seller_id}/submit", response_model=SellerOut)
def submit_application(context: LegalOwner, request: Request, db: Db) -> SellerOut:
    service.submit_application(db, context.principal.actor(request), context.seller)
    return _seller_out(db, context)


@router.post("/{seller_id}/close", response_model=SellerOut)
def close_seller(context: ClosingOwner, request: Request, db: Db) -> SellerOut:
    service.close_seller(db, context.principal.actor(request), context.seller)
    return _seller_out(db, context)


# -- documents -------------------------------------------------------------------


@router.get("/{seller_id}/documents", response_model=list[DocumentOut])
def list_documents(context: LegalOwner, db: Db) -> list[DocumentOut]:
    return [DocumentOut.model_validate(d) for d in selectors.documents_of(db, context.seller.id)]


@router.post("/{seller_id}/documents", response_model=DocumentOut, status_code=201)
def upload_document(
    context: LegalOwner,
    request: Request,
    db: Db,
    doc_type: Annotated[DocumentType, Form()],
    file: Annotated[UploadFile, File()],
    expires_on: Annotated[date | None, Form()] = None,
) -> DocumentOut:
    ratelimit.hit(f"seller-document:{context.seller.id}", 30, timedelta(hours=1))
    document = service.upload_document(
        db, context.principal.actor(request), context.seller,
        doc_type=doc_type, file=file.file, size=file.size or 0, expires_on=expires_on,
    )  # fmt: skip
    return DocumentOut.model_validate(document)


@router.put("/{seller_id}/documents/{document_id}/end", response_model=DocumentOut)
def set_document_end(
    document_id: uuid.UUID, body: DocumentEndIn, context: LegalOwner, request: Request, db: Db
) -> DocumentOut:
    """The day on which a paper ends, while the shop applies (D-156)."""
    document = service.set_document_end(
        db, context.principal.actor(request), context.seller, document_id, body.expires_on
    )
    return DocumentOut.model_validate(document)


@router.post("/{seller_id}/documents/{document_id}/link", response_model=DocumentLinkOut)
def link_own_document(
    document_id: uuid.UUID, context: LegalOwner, request: Request, db: Db
) -> DocumentLinkOut:
    link = service.issue_document_link(
        db, context.principal.actor(request), context.seller.id, document_id
    )
    return DocumentLinkOut(url=link.path, expires_at=link.expires_at)


@public_router.get("/documents/{document_id}/content")
def read_document_content(
    document_id: uuid.UUID,
    principal: CurrentPrincipal,
    request: Request,
    db: Db,
    expires: Annotated[int, Query(ge=0)],
    signature: Annotated[str, Query(min_length=20, max_length=64)],
) -> Response:
    """The file behind a signed link. The link alone is not enough: the same
    person it was issued to must be signed in, and still be allowed."""
    content = service.open_document(
        db, principal.actor(request), document_id, expires=expires, signature=signature,
        staff_role=principal.staff.role if principal.is_staff_session and principal.staff else None,
    )  # fmt: skip
    return Response(
        content=content.data,
        media_type=content.content_type,
        headers={
            "Cache-Control": "private, no-store",
            "Content-Disposition": "inline",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )


# -- payout account --------------------------------------------------------------


def _proof(db: Db, context: SellerContext, password: str | None) -> Callable[[], None]:
    """What the owner shows before money goes somewhere else (D-133). A password that came with
    the step is looked at now, before the shop's row is locked, so that no order waits for it."""
    principal = context.principal
    if password:
        passwords.prove(db, principal.user.id, principal.session, password=password)
    return lambda: refuse_unproved(principal)


@router.get("/{seller_id}/payout-accounts", response_model=list[PayoutAccountOut])
def list_payout_accounts(context: PayoutOwner, db: Db) -> list[PayoutAccountOut]:
    return [
        PayoutAccountOut.model_validate(a)
        for a in selectors.payout_accounts_of(db, context.seller.id)
    ]


@router.put(
    "/{seller_id}/payout-account", response_model=PayoutAccountOut, dependencies=[InOwnTurn]
)
def set_payout_account(
    body: PayoutAccountIn, context: PayoutOwner, request: Request, db: Db
) -> PayoutAccountOut:
    ratelimit.hit(f"seller-payout:{context.seller.id}", 10, timedelta(hours=1))
    account = service.set_payout_account(
        db, context.principal.actor(request), context.seller, kind=body.kind,
        provider_name=body.provider_name, account_name=body.account_name,
        account_number=body.account_number, prove=_proof(db, context, body.password),
    )  # fmt: skip
    return PayoutAccountOut.model_validate(account)


# -- where the buyers of digital products pay (D-132) ----------------------------


def _buyer_payment_out(account: BuyerPaymentAccount | None) -> BuyerPaymentAccountOut | None:
    if account is None:
        return None
    return BuyerPaymentAccountOut(
        kind=account.kind, bank_name=account.bank_name, account_name=account.account_name,
        account_number=buyer_payments.number_of(account), changed_at=account.created_at,
    )  # fmt: skip


@router.get("/{seller_id}/buyer-payment-account", response_model=BuyerPaymentAccountOut | None)
def read_buyer_payment_account(context: PayoutOwner, db: Db) -> BuyerPaymentAccountOut | None:
    """Where this shop's buyers pay for a digital product. The owner only."""
    return _buyer_payment_out(buyer_payments.current(db, context.seller))


@router.put(
    "/{seller_id}/buyer-payment-account",
    response_model=BuyerPaymentAccountOut,
    dependencies=[InOwnTurn],
)
def change_buyer_payment_account(
    body: BuyerPaymentAccountIn, context: PayoutOwner, request: Request, db: Db
) -> BuyerPaymentAccountOut | None:
    ratelimit.hit(f"seller-buyer-payment:{context.seller.id}", 10, timedelta(hours=1))
    account = buyer_payments.change(
        db, context.principal.actor(request), context.seller, context.principal.user,
        kind=body.kind, bank_name=body.bank_name, account_name=body.account_name,
        account_number=body.account_number, prove=_proof(db, context, body.password),
    )  # fmt: skip
    return _buyer_payment_out(account)


# -- store -----------------------------------------------------------------------


def _logo_url(store: Store) -> str | None:
    if store.logo_key is None or store.logo_public_copy_removed_at is not None:
        return None
    return public_url(logo_file(store.logo_key))


def _own_logo_url(store: Store) -> str | None:
    """For the shop's own members: while it is suspended nobody else sees it (D-145)."""
    if store.logo_key is not None and store.logo_public_copy_removed_at is not None:
        return f"/api/v1/seller/{store.seller_id}/store/logo?v={store.logo_key[-24:]}"
    return _logo_url(store)


def _store_out(store: Store) -> StoreOut:
    return StoreOut(
        slug=store.slug, name=store.name, description=store.description,
        return_policy=store.return_policy, working_hours=store.working_hours,
        areas_served=list(store.areas_served), telegram_channel=store.telegram_channel,
        logo_url=_own_logo_url(store),
    )  # fmt: skip


def _hours_out(db: Db, context: SellerContext) -> ShopHoursOut:
    return ShopHoursOut.model_validate(opening.of_shop(db, context.seller, datetime.now(UTC)))


@router.get("/{seller_id}/hours", response_model=ShopHoursOut)
def read_hours(context: StoreEditor, db: Db) -> ShopHoursOut:
    """When the shop is open, whether it is away, and the days of rest to come (D-171)."""
    return _hours_out(db, context)


@router.put("/{seller_id}/hours", response_model=ShopHoursOut)
def say_hours(body: ShopHoursIn, context: StoreEditor, request: Request, db: Db) -> ShopHoursOut:
    """The shop's hours for each day of the week. The time to answer an order runs only in them;
    an order that waits already keeps its time."""
    week = [day.model_dump() if day is not None else None for day in body.week]
    opening.say_week(db, context.principal.actor(request), context.seller, week)
    return _hours_out(db, context)


@router.put("/{seller_id}/away", response_model=ShopHoursOut)
def go_away(body: AwayIn, context: StoreEditor, request: Request, db: Db) -> ShopHoursOut:
    """ "We are away", until a day. Refused while orders wait for an answer
    (`orders_wait_for_answer`)."""
    opening.go_away(db, context.principal.actor(request), context.seller, body.back_on)
    return _hours_out(db, context)


@router.post("/{seller_id}/back", response_model=ShopHoursOut)
def come_back(context: StoreEditor, request: Request, db: Db) -> ShopHoursOut:
    """ "We are back": orders are taken again at once."""
    opening.come_back(db, context.principal.actor(request), context.seller)
    return _hours_out(db, context)


@router.put("/{seller_id}/rest-days/{day}", response_model=ShopHoursOut)
def open_on_rest_day(
    day: date, body: ShopRestDayIn, context: StoreEditor, request: Request, db: Db
) -> ShopHoursOut:
    """Whether the shop is open on a day of rest for everybody."""
    opening.say_open_on_rest_day(
        db, context.principal.actor(request), context.seller, day, is_open=body.is_open
    )
    return _hours_out(db, context)


@router.get("/{seller_id}/first-steps", response_model=list[FirstStepOut])
def read_first_steps(context: StoreEditor, db: Db) -> list[FirstStepOut]:
    """What a shop that was just approved still has to do (D-147), each step done or not;
    empty once all are done or the shop closed the box."""
    store = service.get_store(db, context.seller.id)
    return [
        FirstStepOut(key=step.key, done=step.done)
        for step in first_steps.left(db, context.seller, store)
    ]


@router.post("/{seller_id}/first-steps", response_model=list[FirstStepOut])
def note_first_step(body: FirstStepIn, context: StoreEditor, db: Db) -> list[FirstStepOut]:
    """The shop took its sign with the QR code, or closed the box."""
    first_steps.note(service.get_store(db, context.seller.id), body.what)
    db.flush()
    return read_first_steps(context, db)


@router.get("/{seller_id}/store", response_model=StoreOut)
def read_store(context: AnyMember, db: Db) -> StoreOut:
    return _store_out(service.get_store(db, context.seller.id))


@router.patch("/{seller_id}/store", response_model=StoreOut)
def update_store(body: StoreUpdateIn, context: StoreEditor, request: Request, db: Db) -> StoreOut:
    store = service.update_store(
        db, context.principal.actor(request), context.seller, **body.model_dump()
    )
    return _store_out(store)


# PROVISIONAL (P-106-5): a shop may send this many logos an hour.
LOGO_UPLOADS_PER_HOUR = 20


@router.post("/{seller_id}/store/logo", response_model=StoreOut)
def upload_store_logo(
    context: StoreEditor, request: Request, db: Db, file: Annotated[UploadFile, File()]
) -> StoreOut:
    """The shop's own logo (S-03): a JPEG, PNG or WebP photo, shown on its
    page. It replaces the logo before."""
    ratelimit.hit(f"store-logo:{context.seller.id}", LOGO_UPLOADS_PER_HOUR, timedelta(hours=1))
    # One byte past the limit is enough to know the file is too large.
    data = file.file.read(settings_store.get_int(db, "images.max_upload_bytes") + 1)
    store = service.set_store_logo(db, context.principal.actor(request), context.seller, data)
    return _store_out(store)


@router.get("/{seller_id}/store/logo")
def read_suspended_store_logo(context: AnyMember, db: Db) -> Response:
    """The logo of a suspended shop, for its own members: it has no public address
    until staff reinstate the shop (D-145)."""
    return Response(
        content=service.suspended_logo(db, context.seller.id),
        media_type="image/webp",
        headers={"Cache-Control": "private, no-store", "Content-Disposition": "inline"},
    )


@router.delete("/{seller_id}/store/logo", response_model=StoreOut)
def remove_store_logo(context: StoreEditor, request: Request, db: Db) -> StoreOut:
    """The shop shows no logo again."""
    return _store_out(
        service.remove_store_logo(db, context.principal.actor(request), context.seller)
    )


# -- members ---------------------------------------------------------------------


@router.get("/{seller_id}/members", response_model=list[MemberOut])
def list_members(context: TeamManager, db: Db) -> list[MemberOut]:
    return [MemberOut(**m) for m in selectors.members_of(db, context.seller.id)]


def _member_out(db: Db, seller_id: uuid.UUID, member_id: uuid.UUID) -> MemberOut:
    return next(MemberOut(**m) for m in selectors.members_of(db, seller_id) if m["id"] == member_id)


def _team_invitation_out(
    row: TeamInvitation, maker: User, person: User | None, context: SellerContext
) -> TeamInvitationOut:
    return TeamInvitationOut(
        id=row.id,
        role=row.role,
        status="accepted" if row.accepted_by_user_id is not None else "pending",
        created_at=row.created_at,
        expires_at=row.expires_at,
        invited_by=maker.name,
        mine=row.created_by_user_id == context.principal.user.id,
        accepted_at=row.accepted_at,
        accepted_by=(
            InvitedPersonOut(**who)
            if (
                who := team_invitations.who_accepted(
                    row, person, viewer_id=context.principal.user.id, whole_number=True
                )
            )
            else None
        ),
    )


@router.get("/{seller_id}/invitations", response_model=TeamRoomOut)
def list_team_invitations(context: TeamManager, db: Db) -> TeamRoomOut:
    """What this shop's team has room for today, and its open invitation
    links (F-37, D-127): nobody joins a team by a typed phone number. The
    page offers only what `can_invite`, `roles` and `places_free` allow."""
    room = service.team_room(db, context.seller)
    rows = team_invitations.open_rows(
        db,
        kind=AccountInvitationKind.SELLER_MEMBER,
        seller_id=context.seller.id,
        now=datetime.now(UTC),
    )
    return TeamRoomOut(
        can_invite=room.can_invite,
        reason=room.reason,
        roles=list(room.roles),
        seats=room.seats,
        members=room.members,
        places_free=room.places_free,
        invitations=[_team_invitation_out(*row, context) for row in rows],
    )


@router.post("/{seller_id}/invitations", response_model=TeamInvitationMadeOut, status_code=201)
def make_team_invitation(
    body: TeamInvitationIn,
    context: TeamOpener,
    request: Request,
    db: Db,
    lang: Annotated[Literal["am", "en"], Query()] = "am",
) -> TeamInvitationMadeOut:
    """A new invitation link to this shop's team, for one role (F-37,
    D-127). No phone number is typed and no account is made: the person
    opens the link, signs in to their own account, sees who invites them and
    for which role, and accepts or declines. Nobody is added until whoever
    made the link confirms the person who accepted. The link works for one
    person, ends when `expires_at` is reached and can be cancelled; it is
    shown only here. `lang` is the language the page behind the link opens
    in; `name` is needed when the caller's own account has none. Refused as
    adding a member was: `role_not_available`, `member_needs_approved_shop`,
    `individual_has_no_team`, `seat_limit_reached` (an open link holds a
    place)."""
    ratelimit.hit(f"seller-member:{context.seller.id}", 20, timedelta(hours=1))
    made = service.invite_member(
        db, context.principal.actor(request), context.seller, role=body.role, language=lang,
        maker_name=body.name,
    )  # fmt: skip
    return TeamInvitationMadeOut(
        link=made.link,
        invitation=_team_invitation_out(made.invitation, context.principal.user, None, context),
    )


@router.post("/{seller_id}/invitations/{invitation_id}/confirm", response_model=MemberOut)
def confirm_team_invitation(
    invitation_id: uuid.UUID, context: TeamOpener, request: Request, db: Db
) -> MemberOut:
    """Whoever made the link confirms the person who accepted it
    (`accepted_by` in the list). Only this puts the person in the team:
    until now they could see and do nothing. Every rule is checked again.
    Only the maker of the link can do this (`invitation_not_yours`)."""
    member = service.confirm_invitation(
        db, context.principal.actor(request), context.seller, invitation_id
    )
    return _member_out(db, context.seller.id, member.id)


@router.delete("/{seller_id}/invitations/{invitation_id}", response_model=Ok)
def cancel_team_invitation(
    invitation_id: uuid.UUID, context: TeamManager, request: Request, db: Db
) -> Ok:
    """Cancel an open invitation link: its maker, or anyone else who may
    invite to this team. The link stops working at once, also for a person
    who had accepted and was waiting."""
    service.cancel_invitation(db, context.principal.actor(request), context.seller, invitation_id)
    return Ok()


@router.post("/{seller_id}/members/{member_id}/restore", response_model=MemberOut)
def put_member_back(
    member_id: uuid.UUID, context: TeamOpener, request: Request, db: Db
) -> MemberOut:
    """The way back after removing the wrong person: whoever removed a team
    member puts them back, with the role they had, for a short while after
    the removal. Refused (`member_back_over`) for anyone else, later, or for
    someone who left by themselves: then a new invitation link is the way."""
    member = service.restore_member(db, context.principal.actor(request), context.seller, member_id)
    return _member_out(db, context.seller.id, member.id)


@router.post(
    "/{seller_id}/members/{member_id}/invitation",
    response_model=InvitationLinkOut,
    status_code=201,
)
def invite_member(
    member_id: uuid.UUID, context: TeamOpener, request: Request, db: Db
) -> InvitationLinkOut:
    """An invitation link for a team member the shop added by phone number,
    when nobody has ever signed in to that account (F-36, D-121; the list
    says so with `can_invite`). A phone number never connects Telegram to
    an existing account: the person opens this link in Telegram and shares
    their number there, and only the Telegram account that has the number
    they were added with is connected. The link works once and is shown
    only here; a newer one replaces it. Refused (`invitation_not_available`)
    for anyone who signs in already."""
    made = service.member_invitation(
        db, context.principal.actor(request), context.seller, member_id
    )
    return InvitationLinkOut(link=made.link, expires_at=made.expires_at)


@router.delete("/{seller_id}/members/{member_id}", response_model=Ok)
def remove_member(member_id: uuid.UUID, context: AnyMember, request: Request, db: Db) -> Ok:
    """Remove a team member (owner or manager), or leave the team yourself."""
    service.remove_member(
        db, context.principal.actor(request), context.seller, context.member, member_id
    )
    return Ok()


# -- public store page -----------------------------------------------------------


# How far back the store page's track record looks (D-080).
PUBLIC_FIGURES_DAYS = 90


def _public_store_out(db: Db, seller: Seller, store: Store) -> PublicStoreOut:
    now = datetime.now(UTC)
    record = performance.figures(db, seller.id, now - timedelta(days=PUBLIC_FIGURES_DAYS), now)
    return PublicStoreOut(
        slug=store.slug,
        name=store.name,
        description=store.description,
        return_policy=store.return_policy,
        working_hours=store.working_hours,
        areas_served=list(store.areas_served),
        telegram_channel=store.telegram_channel,
        logo_url=_logo_url(store),
        seller_kind=seller.kind,
        shop_address=seller.shop_address,
        shop_latitude=seller.shop_latitude,
        shop_longitude=seller.shop_longitude,
        verification_level=seller.verification_level,
        checks=service.verification_checks(db, seller),
        seen_how=seller.seen_how,
        seen_at=seller.shop_visited_at,
        delivery=ShopDeliveryPublicOut.model_validate(shops.for_buyers(db, seller)),
        member_since=seller.verified_at or seller.created_at,
        completed_orders=selectors.completed_order_count(db, seller.id),
        figures_days=PUBLIC_FIGURES_DAYS,
        week_hours=store.week_hours,
        hours_said=store.hours_said_at is not None,
        opening=opening.openings(db, [seller.id], now)[seller.id],
        confirmation_share=record["confirmation_share"],
        median_minutes_to_confirm=record["median_minutes_to_confirm"],
        delivery_success_share=record["delivery_success_share"],
        only_digital=digital.nothing_else(db, seller_id=seller.id),
    )


@public_router.get("/catalog/stores/{slug}", response_model=PublicStoreOut)
def read_public_store(slug: str, db: Db, response: Response) -> PublicStoreOut:
    found = selectors.public_store(db, slug)
    if found is None:
        raise NotFound("store_not_found", "That store was not found.")
    response.headers["Cache-Control"] = "public, max-age=60"
    return _public_store_out(db, *found)


# -- staff: invitations ------------------------------------------------------------
# Declared before the `/{seller_id}` routes so "invitations" is not read as an id.


@admin_router.get("/invitations", response_model=list[InvitationOut])
def list_invitations(
    _: SellerReviewer, db: Db, limit: Annotated[int, more()] = 50
) -> list[InvitationOut]:
    return [InvitationOut.model_validate(i) for i in selectors.invitations(db, limit=limit)]


@admin_router.post("/invitations", response_model=InvitationOut, status_code=201)
def create_invitation(
    body: InvitationIn, staff: SellerReviewer, request: Request, db: Db
) -> InvitationOut:
    invitation = service.create_invitation(
        db, staff.actor(request), raw_phone=body.phone, note=body.note
    )
    return InvitationOut.model_validate(invitation)


@admin_router.delete("/invitations/{invitation_id}", response_model=Ok)
def revoke_invitation(
    invitation_id: uuid.UUID, staff: SellerReviewer, request: Request, db: Db
) -> Ok:
    service.revoke_invitation(db, staff.actor(request), invitation_id)
    return Ok()


# -- staff: the review queue -------------------------------------------------------


def _admin_out(db: Db, seller: Seller) -> SellerAdminOut:
    accepted = rules.last_accepted(db, seller.id)
    return SellerAdminOut(
        id=seller.id,
        kind=seller.kind,
        status=seller.status,
        review_state=seller.review_state,
        review_note=seller.review_note,
        verification_level=seller.verification_level,
        checks=service.verification_checks(db, seller),
        plan=seller.plan,
        created_at=seller.created_at,
        submitted_at=seller.submitted_at,
        reviewed_at=seller.reviewed_at,
        verified_at=seller.verified_at,
        shop_visited_at=seller.shop_visited_at,
        seen_how=seller.seen_how,
        delivery=ShopDeliveryPublicOut.model_validate(shops.for_buyers(db, seller)),
        recheck_due_on=seller.recheck_due_on,
        legal=_legal_out(db, seller),
        store=_store_out(service.get_store(db, seller.id)),
        members=[MemberOut(**m) for m in selectors.members_of(db, seller.id)],
        documents=[DocumentOut.model_validate(d) for d in selectors.documents_of(db, seller.id)],
        payout_accounts=[
            PayoutAccountOut.model_validate(a) for a in selectors.payout_accounts_of(db, seller.id)
        ],
        earlier_shops=[
            EarlierShopOut.model_validate(shop)
            for shop in history.earlier_shops(db, seller, datetime.now(UTC))
        ],
        ended=WrongGoodsOut.model_validate(asdict(went_wrong.of_shop(db, seller.id))),
        rules_version=accepted.version if accepted else None,
        rules_accepted_at=accepted.created_at if accepted else None,
    )


def _seen(body: ApproveIn | VerificationLevelIn) -> SeenHow | None:
    if body.seen is not None:
        return SeenHow(body.seen)
    return SeenHow.VISIT if body.shop_visited else None


def _reviewable(db: Db, seller_id: uuid.UUID) -> Seller:
    seller = service.get_seller(db, seller_id)
    # A draft is the applicant's private work; staff see it once submitted.
    if seller.review_state == "draft":
        raise NotFound("seller_not_found", "That seller was not found.")
    return seller


@admin_router.get("", response_model=list[SellerListItemOut])
def list_sellers(
    _: SellerReviewer,
    db: Db,
    status: Literal["applied", "active", "suspended", "closed"] | None = None,
    review_state: Literal["pending", "needs_documents", "approved", "rejected"] | None = None,
    recheck_due: bool = False,
    newest_first: bool = False,
    after: uuid.UUID | None = None,
    limit: Annotated[int, more()] = 50,
) -> list[SellerListItemOut]:
    rows = selectors.staff_seller_list(
        db, status=status, review_state=review_state, recheck_due=recheck_due,
        newest_first=newest_first, after=after, limit=limit,
    )  # fmt: skip
    return [SellerListItemOut(**row) for row in rows]


@admin_router.get("/{seller_id}", response_model=SellerAdminOut)
def read_seller_for_review(
    seller_id: uuid.UUID, staff: SellerReviewer, request: Request, db: Db
) -> SellerAdminOut:
    """Who opened a shop's papers and people is written down, once an hour (D-133)."""
    seller = _reviewable(db, seller_id)
    record_view(db, staff.actor(request), "seller", seller.id)
    return _admin_out(db, seller)


@admin_router.post("/{seller_id}/documents/{document_id}/link", response_model=DocumentLinkOut)
def link_document_for_staff(
    seller_id: uuid.UUID, document_id: uuid.UUID, staff: DocumentViewer, request: Request, db: Db
) -> DocumentLinkOut:
    _reviewable(db, seller_id)
    link = service.issue_document_link(db, staff.actor(request), seller_id, document_id)
    return DocumentLinkOut(url=link.path, expires_at=link.expires_at)


@admin_router.post("/{seller_id}/documents/{document_id}/review", response_model=DocumentOut)
def review_document(
    seller_id: uuid.UUID,
    document_id: uuid.UUID,
    body: DocumentReviewIn,
    staff: DocumentViewer,
    request: Request,
    db: Db,
) -> DocumentOut:
    _reviewable(db, seller_id)
    document = service.review_document(
        db, staff.actor(request), seller_id, document_id, decision=body.decision, note=body.note
    )
    return DocumentOut.model_validate(document)


@admin_router.post("/{seller_id}/request-documents", response_model=SellerAdminOut)
def request_documents(
    seller_id: uuid.UUID, body: ReasonIn, staff: SellerReviewer, request: Request, db: Db
) -> SellerAdminOut:
    seller = service.request_documents(db, staff.actor(request), seller_id, note=body.reason)
    return _admin_out(db, seller)


@admin_router.post("/{seller_id}/approve", response_model=SellerAdminOut)
def approve(
    seller_id: uuid.UUID, body: ApproveIn, staff: SellerReviewer, request: Request, db: Db
) -> SellerAdminOut:
    seller = service.approve_application(
        db, staff.actor(request), seller_id, verification_level=body.verification_level,
        seen=_seen(body),
        payout_account_name_matches=body.payout_account_name_matches,
    )  # fmt: skip
    return _admin_out(db, seller)


@admin_router.post("/{seller_id}/reject", response_model=SellerAdminOut)
def reject(
    seller_id: uuid.UUID, body: ReasonIn, staff: SellerReviewer, request: Request, db: Db
) -> SellerAdminOut:
    seller = service.reject_application(db, staff.actor(request), seller_id, reason=body.reason)
    return _admin_out(db, seller)


@admin_router.post("/{seller_id}/verification-level", response_model=SellerAdminOut)
def set_verification_level(
    seller_id: uuid.UUID, body: VerificationLevelIn, staff: SellerReviewer, request: Request, db: Db
) -> SellerAdminOut:
    seller = service.set_verification_level(
        db, staff.actor(request), seller_id, level=body.level, reason=body.reason,
        seen=_seen(body),
    )  # fmt: skip
    return _admin_out(db, seller)


@admin_router.put("/{seller_id}/town", response_model=SellerAdminOut)
def put_shop_into_town(
    seller_id: uuid.UUID, body: ShopTownIn, staff: SellerReviewer, request: Request, db: Db
) -> SellerAdminOut:
    """The town in which the shop stands, when it moved or was written down wrongly (D-180)."""
    seller = service.staff_seller(db, staff.actor(request), seller_id, "seller.town")
    shops.place(db, staff.actor(request), seller, body.town, body.place_name)
    return _admin_out(db, seller)


@admin_router.post("/{seller_id}/recheck", response_model=SellerAdminOut)
def complete_recheck(
    seller_id: uuid.UUID, body: ReasonIn, staff: SellerReviewer, request: Request, db: Db
) -> SellerAdminOut:
    seller = service.complete_recheck(db, staff.actor(request), seller_id, note=body.reason)
    return _admin_out(db, seller)


@admin_router.post("/{seller_id}/suspend", response_model=SellerAdminOut)
def suspend(
    seller_id: uuid.UUID, body: ReasonIn, staff: SellerReviewer, request: Request, db: Db
) -> SellerAdminOut:
    seller = service.suspend_seller(db, staff.actor(request), seller_id, reason=body.reason)
    return _admin_out(db, seller)


@admin_router.post("/{seller_id}/reinstate", response_model=SellerAdminOut)
def reinstate(
    seller_id: uuid.UUID, body: ReasonIn, staff: SellerReviewer, request: Request, db: Db
) -> SellerAdminOut:
    seller = service.reinstate_seller(db, staff.actor(request), seller_id, reason=body.reason)
    return _admin_out(db, seller)

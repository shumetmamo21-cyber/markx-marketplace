from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from markx.core.schemas import ApiModel, LongText, PhoneText, ShortText
from markx.delivery.schemas import Code, PlaceName, ShopDeliveryPublicOut, WhereOut
from markx.offers.schemas import WrongGoodsOut
from markx.sellers.opening_schemas import OpeningOut, WeekHours
from markx.teams.schemas import OwnName, TeamInvitationOut

StoreSlug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", min_length=3, max_length=60)]  # fmt: skip
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]
Latitude = Annotated[float, Field(ge=-90, le=90)]
Longitude = Annotated[float, Field(ge=-180, le=180)]
TinText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=20)]
LicenceText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
AreaName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


# -- seller side -----------------------------------------------------------------


class ApplicationIn(ApiModel):
    kind: Literal["business", "individual"] = "business"
    legal_name: ShortText
    trade_name: ShortText
    tin: TinText | None = None
    licence_number: LicenceText | None = None
    contact_phone: PhoneText
    town: Code = Field(
        default="addis_ababa",
        description="Where the shop stands (D-180): the code of a town, `GET /delivery/towns`.",
    )
    place_name: PlaceName | None = Field(
        default=None, description='With "another place" of a region: the name of the town.'
    )
    shop_address: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]  # fmt: skip
    shop_latitude: Latitude | None = None
    shop_longitude: Longitude | None = None
    store_slug: StoreSlug | None = None
    rules_version: int | None = Field(
        default=None, ge=1,
        description="The version of the terms for shops that the applicant read and accepts "
        "(D-153). Needed as soon as one holds: `GET /rules`.",
    )  # fmt: skip


class LegalUpdateIn(ApiModel):
    legal_name: ShortText | None = None
    trade_name: ShortText | None = None
    tin: TinText | None = None
    licence_number: LicenceText | None = None
    contact_phone: PhoneText | None = None
    town: Code | None = None
    place_name: PlaceName | None = None
    shop_address: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)] | None = None  # fmt: skip
    shop_latitude: Latitude | None = None
    shop_longitude: Longitude | None = None


class EligibilityOut(ApiModel):
    invite_only: bool
    invited: bool
    may_apply: bool
    individual_enabled: bool
    owes: bool = Field(
        default=False,
        description="A shop this person opened earlier has a MarkX bill that is not paid: they "
        "cannot apply before it is (D-131). `GET /seller/owed` says which, and how to pay.",
    )


class ShopLinkOut(ApiModel):
    slug: str


class StoreBriefOut(ApiModel):
    slug: str
    name: str


class SellerOut(ApiModel):
    """What any member of the seller sees. Legal details are separate."""

    id: uuid.UUID
    kind: str
    trade_name: str
    status: str
    review_state: str
    review_note: str | None
    verification_level: int
    checks: dict[str, bool]
    plan: str
    submitted_at: datetime | None
    recheck_due_on: date | None
    store: StoreBriefOut
    role: str
    capabilities: list[str]
    # What is still needed before the application can be submitted.
    missing: list[str]


class LegalOut(ApiModel):
    legal_name: str
    trade_name: str
    tin: str | None
    licence_number: str | None
    contact_phone: str
    # Where the shop stands (D-180).
    town: WhereOut
    place_name: str | None
    shop_address: str
    shop_latitude: float | None
    shop_longitude: float | None


class DocumentOut(ApiModel):
    id: uuid.UUID
    doc_type: str
    content_type: str
    size_bytes: int
    review_status: str
    review_note: str | None
    expires_on: date | None
    created_at: datetime


class DocumentEndIn(ApiModel):
    expires_on: date | None = Field(description="Null: the paper has none.")


class DocumentLinkOut(ApiModel):
    url: str
    expires_at: datetime


class PayoutAccountIn(ApiModel):
    kind: Literal["bank", "wallet"]
    provider_name: ShortText
    account_name: ShortText
    account_number: Annotated[str, StringConstraints(strip_whitespace=True, min_length=6, max_length=40)]  # fmt: skip
    # The owner's, when `GET /me` says `proof_needed` (D-133).
    password: str | None = Field(default=None, min_length=1, max_length=256)


class PayoutAccountOut(ApiModel):
    """The account number itself is never sent back."""

    id: uuid.UUID
    kind: str
    provider_name: str
    account_name: str
    account_last4: str
    status: str
    effective_from: datetime


class BuyerPaymentAccountIn(ApiModel):
    """Where the buyers of this shop's digital products pay it (D-132)."""

    kind: Literal["telebirr", "bank"]
    # Only for a bank account.
    bank_name: ShortText | None = None
    account_name: ShortText
    account_number: Annotated[str, StringConstraints(strip_whitespace=True, min_length=6, max_length=40)]  # fmt: skip
    # The owner's, when `GET /me` says `proof_needed` (D-133).
    password: str | None = Field(default=None, min_length=1, max_length=256)


class BuyerPaymentAccountOut(ApiModel):
    """In full, to the shop's owner only: buyers are shown it as it stands."""

    kind: Literal["telebirr", "bank"]
    bank_name: str | None
    account_name: str
    account_number: str
    changed_at: datetime


class StoreUpdateIn(ApiModel):
    name: ShortText | None = None
    slug: StoreSlug | None = None
    description: LongText | None = None
    return_policy: LongText | None = None
    working_hours: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] | None = None  # fmt: skip
    areas_served: Annotated[list[AreaName], Field(max_length=50)] | None = None
    telegram_channel: Annotated[str, StringConstraints(pattern=r"^(@[A-Za-z0-9_]{5,32})?$")] | None = None  # fmt: skip


class FirstStepOut(ApiModel):
    """One of the first steps of a shop that was just approved (D-147)."""

    key: Literal["product", "shop", "hours", "delivery", "telegram", "sign"]
    done: bool


class FirstStepIn(ApiModel):
    what: Literal["sign_taken", "closed"]


class StoreOut(ApiModel):
    slug: str
    name: str
    description: str
    return_policy: str
    working_hours: str
    areas_served: list[str]
    telegram_channel: str | None
    # The shop's own logo (S-03), or null.
    logo_url: str | None


class TeamInvitationIn(ApiModel):
    """A new invitation link to this shop's team (F-37, D-127). No phone
    number: the person who opens the link signs in to their own account."""

    role: Literal["manager", "catalogue", "orders", "finance"] = "manager"
    name: OwnName | None = Field(
        default=None,
        description="The caller's own name, which the invited person sees. Needed when the "
        "caller's account has none yet (`name_required`); one that has a name keeps it.",
    )


class TeamRoomOut(ApiModel):
    """What this shop's team has room for today (D-127), so the page offers
    only what would not be refused, and the open invitations."""

    can_invite: bool
    reason: (
        Literal[
            "seller_closed",
            "individual_has_no_team",
            "member_needs_approved_shop",
            "seat_limit_reached",
        ]
        | None
    ) = Field(description="Why no invitation can be made now: the code of the refusal.")
    roles: list[str] = Field(description="The roles that can be given today.")
    seats: int = Field(description="The places of the shop's plan, the owner's included.")
    members: int
    places_free: int = Field(
        description="Places neither taken by a member nor held by an open invitation."
    )
    invitations: list[TeamInvitationOut]


class MemberOut(ApiModel):
    id: uuid.UUID
    user_id: uuid.UUID
    name: str | None
    # Empty for an owner whose account was made with an email address and
    # has no phone number yet (D-119).
    phone: str | None
    role: str
    created_at: datetime
    can_invite: bool = Field(
        default=False,
        description="This person was added by phone number and nobody has ever signed in to "
        "their account: an invitation link can be made for them (F-36, D-121). False for "
        "anyone who signs in already.",
    )


# -- public ----------------------------------------------------------------------


class NamedStoreOut(ApiModel):
    """A shop behind a product's reviews or photos (D-123): the name it trades
    under, and whether it has a page to open now."""

    slug: str
    name: str
    has_page: bool


class PublicStoreOut(ApiModel):
    """The store page (S-03). No phone number: buyer and seller see each
    other's number only after the seller confirms an order (blueprint C.5)."""

    slug: str
    name: str
    description: str
    return_policy: str
    working_hours: str
    areas_served: list[str]
    telegram_channel: str | None
    # The shop's own logo (S-03), or null.
    logo_url: str | None
    seller_kind: str
    shop_address: str
    shop_latitude: float | None
    shop_longitude: float | None
    verification_level: int
    checks: dict[str, bool]
    # Whether MarkX went to the shop or saw it in a video call, and when (D-180).
    seen_how: Literal["visit", "video_call"] | None = None
    seen_at: datetime | None = None
    # Where it stands and where it sends (D-180).
    delivery: ShopDeliveryPublicOut
    member_since: datetime
    completed_orders: int
    # When it is open (D-171): the days, Monday first, and how it is now. Its own words above stand
    # on the page until it has said its hours itself (`hours_said`).
    week_hours: WeekHours | None = None
    hours_said: bool = False
    opening: OpeningOut | None = None
    # The store's track record over the last `figures_days` days, from the
    # same figures as its performance page (blueprint D.4, I.5; D-080):
    # shares from 0 to 1, or null with nothing to count yet.
    figures_days: int
    confirmation_share: float | None
    median_minutes_to_confirm: float | None
    delivery_success_share: float | None
    # Nothing but digital goods: its links lead to the site, never into Telegram (D-207).
    only_digital: bool = False


# -- staff -----------------------------------------------------------------------


class InvitationIn(ApiModel):
    phone: PhoneText
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] | None = None


class InvitationOut(ApiModel):
    id: uuid.UUID
    phone: str
    note: str | None
    created_at: datetime
    expires_at: datetime
    used_at: datetime | None
    used_by_seller_id: uuid.UUID | None
    revoked_at: datetime | None


class SellerListItemOut(ApiModel):
    id: uuid.UUID
    kind: str
    trade_name: str
    legal_name: str
    status: str
    review_state: str
    verification_level: int
    submitted_at: datetime | None
    recheck_due_on: date | None
    store_slug: str | None


class EarlierBillOut(ApiModel):
    id: uuid.UUID
    month: date
    status: Literal["draft", "sent"]
    total_santim: int
    left_santim: int = Field(default=0, description="Of it, what is still to be paid (D-175).")
    said_paid: bool = Field(default=False, description="The shop says that it has paid it.")
    due_at: datetime | None


class EarlierShopOut(ApiModel):
    """Another shop of the person who applies, or of the application's TIN, for
    the staff who decide it (D-131). The applicant is never told of one that is
    not their own."""

    seller_id: uuid.UUID
    trade_name: str
    status: str
    review_state: str
    reason: str | None = Field(description="Why MarkX refused it, when it did.")
    ended_at: datetime | None = Field(description="When it was closed or refused.")
    same_person: bool
    same_tin: bool
    had_free_months: bool
    bills: list[EarlierBillOut] = Field(description="Not paid yet; a draft was not sent yet.")
    not_billed_santim: int = Field(description="MarkX's fees that are on no bill yet.")
    credit_santim: int = Field(description="What MarkX owes the shop for fees taken back.")


class SellerAdminOut(ApiModel):
    id: uuid.UUID
    kind: str
    status: str
    review_state: str
    review_note: str | None
    verification_level: int
    checks: dict[str, bool]
    plan: str
    created_at: datetime
    submitted_at: datetime | None
    reviewed_at: datetime | None
    verified_at: datetime | None
    # When MarkX saw the shop, and how: a visit, or a video call (D-180).
    shop_visited_at: datetime | None
    seen_how: Literal["visit", "video_call"] | None
    delivery: ShopDeliveryPublicOut
    recheck_due_on: date | None
    legal: LegalOut
    store: StoreOut
    members: list[MemberOut]
    documents: list[DocumentOut]
    payout_accounts: list[PayoutAccountOut]
    earlier_shops: list[EarlierShopOut]
    ended: WrongGoodsOut = Field(description="How its delivered orders ended, of all time (D-189).")
    rules_version: int | None = Field(
        description="The newest version of the terms for shops this shop accepted; null: none."
    )
    rules_accepted_at: datetime | None


class DocumentReviewIn(ApiModel):
    decision: Literal["accepted", "rejected"]
    note: Reason | None = None


class ReasonIn(ApiModel):
    reason: Reason


class ApproveIn(ApiModel):
    verification_level: Literal[1, 2]
    # The reviewer's checklist (AD-01). Level 2 needs a shop that MarkX has seen (C.6): in a visit
    # (`shop_visited` says the same), or in a video call (D-180).
    shop_visited: bool = False
    seen: Literal["visit", "video_call"] | None = None
    payout_account_name_matches: bool


class VerificationLevelIn(ApiModel):
    level: Annotated[int, Field(ge=0, le=3)]
    reason: Reason
    shop_visited: bool = False
    seen: Literal["visit", "video_call"] | None = None

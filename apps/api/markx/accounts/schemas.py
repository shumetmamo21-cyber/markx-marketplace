from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import Field, StringConstraints

from markx.core.schemas import ApiModel, IdempotencyKey, Language, LongText, PhoneText, ShortText

OtpCode = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9]{6}$")]


class OtpRequestIn(ApiModel):
    phone: PhoneText
    language: Language = "am"
    bot_token: str | None = Field(default=None, max_length=4096)


class OtpRequestOut(ApiModel):
    phone_masked: str
    expires_in_seconds: int


# D-153: the versions of MarkX's rules that the page showed ("buyers", "privacy"), so that what
# is written down is what the person could read.
RulesSeen = Annotated[
    dict[Annotated[str, StringConstraints(pattern="^(buyers|privacy)$")], int], Field(max_length=2)
]


class OtpVerifyIn(ApiModel):
    phone: PhoneText
    code: OtpCode
    language: Language = "am"
    rules_seen: RulesSeen | None = None


class StaffSignInIn(ApiModel):
    phone: PhoneText
    password: str = Field(min_length=1, max_length=256)
    totp_code: OtpCode


class TelegramSignInIn(ApiModel):
    init_data: str = Field(min_length=1, max_length=8192)


class TelegramConnectIn(ApiModel):
    """Connect the Telegram account the Mini App runs in (D-093). `password`:
    the account's, when `GET /me` says `proof_needed` (D-130)."""

    init_data: str = Field(min_length=1, max_length=8192)
    password: str | None = Field(default=None, min_length=1, max_length=256)


class GoogleStartIn(ApiModel):
    language: Language = "am"
    next: str | None = Field(
        default=None,
        max_length=8_000,
        description="The page to go on to; a very long one is left out. Given back as it came: the page itself looks at it.",
    )


class GoogleConnectIn(ApiModel):
    """`password`: the account's, when `GET /me` says `proof_needed` (D-130)."""

    language: Language = "am"
    password: str | None = Field(default=None, min_length=1, max_length=256)


class GoogleStartOut(ApiModel):
    """This browser's secret goes in an HttpOnly cookie, never in this body."""

    address: str = Field(description="The page at Google to open in this same tab.")


class GoogleBackIn(ApiModel):
    """What Google wrote behind the address of `/google`. None of it: how this browser stands."""

    state: str | None = Field(default=None, max_length=200)
    code: str | None = Field(default=None, max_length=2048)


class GoogleStandingOut(ApiModel):
    state: Literal["none", "choosing", "old_way", "signed_in", "connected", "refused"]
    why: (
        Literal[
            "stopped",
            "away",
            "expired",
            "no_address",
            "staff",
            "blocked",
            "other_google",
            "in_use",
            "recently_recovered",
            "signed_out",
        ]
        | None
    ) = None
    email: str | None = Field(default=None, description="The address at Google, while they choose.")
    next: str | None = None
    is_new_account: bool = False


class GoogleOldWayIn(ApiModel):
    """The old way, once: then Google opens the account too. Without `email`: the address at
    Google."""

    email: str | None = Field(default=None, min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=256)


class GoogleOldWayOut(ApiModel):
    """Signed in either way. `why`: why Google was not connected."""

    connected: bool
    why: str | None = None
    next: str | None = None


class GoogleCreateIn(ApiModel):
    rules_seen: RulesSeen | None = None


class TelegramLinkIn(ApiModel):
    """Ask for a link that connects Telegram. `password`: the account's, when
    `GET /me` says `proof_needed` (D-130)."""

    password: str | None = Field(default=None, min_length=1, max_length=256)


class ProveIn(ApiModel):
    """A password typed once more before an important step (D-190)."""

    password: str = Field(min_length=1, max_length=256)


class StaffStepUpIn(ApiModel):
    """The staff step on top of a Telegram sign-in (D-101): no phone number,
    which comes from the signed-in account."""

    password: str = Field(min_length=1, max_length=256)
    totp_code: OtpCode


class SignInMethodsOut(ApiModel):
    """Which ways of signing in this server offers (D-101, decision SI-1;
    D-119: email and password for everyone, everywhere)."""

    email: bool = Field(
        default=True,
        description="Signing in and making an account with an email address and a password "
        "(D-119). On every server.",
    )
    telegram: bool = Field(description="Signing in with Telegram is set up and switched on.")
    google: bool = Field(
        default=False,
        description="Signing in with Google is switched on, and this server has the two words from "
        "Google (D-205).",
    )
    sms: bool = Field(description="Signing in with an SMS code is switched on (a backup).")
    staff_phone_password: bool = Field(
        description="Staff may sign in with phone, password and code without Telegram. "
        "False while SMS is switched off: staff sign in with Telegram, then add their step."
    )
    password_min_length: int = Field(
        description="The fewest characters a new password may have "
        "(the setting auth.password_min_length, D-119)."
    )


class TelegramWebSignInIn(ApiModel):
    language: Language = "am"


class TelegramWebSignInOut(ApiModel):
    """A new website sign-in with Telegram (D-101). The browser's private
    secret travels in an HttpOnly cookie, never in this body."""

    link: str = Field(description="The one-time t.me link to open in Telegram.")
    expires_at: datetime


TelegramSignInRefusal = Literal[
    "phone_not_ethiopian",
    "phone_on_other_telegram",
    "phone_in_use",
    "account_inactive",
    "recently_recovered",
    "account_has_other_telegram",
    "telegram_in_use",
    "phone_on_other_account",
    "wrong_codes",
    "telegram_being_removed",
]


class TelegramRemovalStateOut(ApiModel):
    """Whether the signed-in person can take their account's Telegram account off
    for good, and how far it is when they have asked (F-24, D-135)."""

    # There is one, connected or only remembered.
    has_telegram: bool
    # Null: they can ask. An account needs an email address and a password as its
    # way in afterwards; the account of MarkX staff keeps its Telegram account.
    refusal: Literal["needs_email", "staff_account"] | None
    # The address or the password is new: it has to wait until then (D-135).
    not_before: datetime | None
    # The owner calls it back by email; otherwise two members of staff agree first.
    by_email: bool
    open: TelegramRemovalOut | None


class TelegramRemovalOut(ApiModel):
    """A Telegram account being taken off for good."""

    status: Literal["waiting_for_staff", "waiting"]
    asked_at: datetime
    # When it is done; until then the link in the email calls it back.
    cuts_at: datetime | None
    by_email: bool
    # That email has not gone out yet; the time runs from when it has.
    waits_for_email: bool


class TelegramRemovalIn(ApiModel):
    password: Annotated[str, StringConstraints(min_length=1, max_length=256)] | None = None


class TelegramRecallIn(ApiModel):
    token: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9a-f]{64}$")]


class StaffTelegramRemovalOut(ApiModel):
    """For staff (D-135): who asks, and how far it is."""

    id: uuid.UUID
    user_id: uuid.UUID
    name: str | None
    email: str | None
    # The last four digits of the account's number.
    phone_end: str | None
    status: Literal["waiting_for_staff", "waiting"]
    route: Literal["email", "staff"]
    asked_at: datetime
    checked_by: str | None
    checked_by_you: bool
    checked_at: datetime | None
    checked_order: str | None
    cuts_at: datetime | None
    waits_for_email: bool
    has_orders: bool
    # A password was chosen since, with a sign-in with Telegram alone.
    password_is_newer: bool


class TelegramRemovalStopIn(ApiModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


class TelegramWebSignInStateOut(ApiModel):
    """Where this browser's Telegram sign-in stands (D-101)."""

    state: Literal[
        "none",
        "waiting",
        "waiting_for_phone",
        "waiting_for_code",
        "choosing",
        "signed_in",
        "expired",
        "refused",
    ] = Field(
        description="`waiting_for_code` (F-25, D-130): the bot shows a code, which is typed on "
        "this page; nobody is signed in, and nothing is made or connected, before. `choosing` (F-35, D-120): no MarkX account has this Telegram account; "
        "nothing is made until the person chooses a new account or their email account."
    )
    expires_at: datetime | None = None
    reason: TelegramSignInRefusal | None = Field(
        default=None, description="Why it was refused, in the person's own terms."
    )
    me: MeOut | None = Field(default=None, description="The signed-in account, once signed in.")
    is_new_account: bool = False
    wrong_code: bool = Field(
        default=False, description="The code just sent was not the one the bot shows (D-130)."
    )
    tries_left: int | None = Field(
        default=None, description="While a code is waited for: the wrong tries it still allows."
    )
    choice: Literal["create", "email"] | None = Field(
        default=None,
        description="While `choosing`: what the person already pressed in the bot (F-35).",
    )


class TelegramCodeIn(ApiModel):
    """The six digits MarkX's bot shows, typed or pasted on the page where the
    step began (F-25, D-130)."""

    code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]


class TelegramEmailConnectOut(ApiModel):
    """F-35 (D-120): signed in with email and password while a Telegram
    sign-in waited for the person's choice. Signed in either way; the
    Telegram account is connected unless `reason` says why not."""

    me: MeOut
    telegram_connected: bool
    reason: TelegramSignInRefusal | None = Field(
        default=None, description="Why the Telegram account was not connected."
    )


class InvitationLinkOut(ApiModel):
    """A new invitation link (F-36, D-121), made for one person who was
    added by phone number and has never signed in to MarkX. The link exists
    only in this answer: MarkX keeps a keyed hash of it. It works once, in
    Telegram, for the Telegram account that has the number the person was
    added with; a newer link replaces it."""

    link: str = Field(description="The one-time t.me link to give to the person.")
    expires_at: datetime


class NewsOut(ApiModel):
    """How news of an order reaches the signed-in person outside MarkX (D-166), and what they
    can do when it does not. Said only to themselves."""

    by: Literal["telegram", "phone", "email", "none"] = Field(
        description="`telegram`: their Telegram takes MarkX's messages. `phone`: to the phones that "
        "said yes, because no message in Telegram reaches them (D-203). `email`: to their "
        "confirmed address, because neither does. `none`: they read it only in MarkX."
    )
    phone_offered: bool = Field(
        default=False, description="A phone can say yes to news here (D-203)."
    )
    only_telegram: bool = Field(
        default=False,
        description="This account opens with one Telegram alone, and its owner has not put away the "
        "words that an email address with a password opens it on any phone (D-183).",
    )
    telegram_refuses: bool = Field(
        default=False,
        description="Telegram is connected, but refused the last message: the person stopped the "
        "bot, or never pressed Start there.",
    )
    can_connect_telegram: bool = Field(
        default=False, description="No Telegram is connected, and this server can connect one."
    )
    email_to_do: Literal["confirm", "add"] | None = Field(
        default=None,
        description="What would let news come by email: confirming the address on the account, or "
        "adding one. Null where this server sends no news by email, or the address is confirmed.",
    )
    bot_link: str | None = Field(
        default=None, description="MarkX's bot in Telegram, while `telegram_refuses`."
    )


class TelegramConnectionOut(ApiModel):
    """The signed-in person's own Telegram connection (D-093). Never the
    Telegram id or username; `link` only in the answer that created it."""

    available: bool = Field(description="Connecting Telegram is switched on and set up.")
    telegram_messages_on: bool = Field(
        description="A provider carries MarkX messages to Telegram. False: none are sent there."
    )
    state: Literal[
        "not_connected",
        "pending",
        "waiting_for_code",
        "connected",
        "expired",
        "failed",
        "disconnected",
    ] = Field(
        description="`waiting_for_code` (F-25, D-130): the link was opened in Telegram, where the "
        "bot shows a code; it is typed here, in the session that asked for the link. Nothing is "
        "connected before."
    )
    connected_at: datetime | None = None
    expires_at: datetime | None = Field(
        default=None, description="When the pending link stops working."
    )
    link: str | None = Field(
        default=None,
        description="The one-time t.me link to open in Telegram. Returned once, never stored.",
    )
    wrong_code: bool = Field(
        default=False, description="The code just sent was not the one the bot shows (D-130)."
    )
    tries_left: int | None = Field(
        default=None, description="While a code is waited for: the wrong tries it still allows."
    )
    wrong_codes: bool = Field(
        default=False,
        description="With `failed`: the link ended because of too many wrong codes. No other "
        "reason is said.",
    )


class SellerMembershipOut(ApiModel):
    seller_id: uuid.UUID
    role: str
    capabilities: list[str]
    trade_name: str
    status: str
    review_state: str
    # MarkX's reason, for an application it refused: that shop is closed, and
    # none of its own pages opens any more to say it (D-124).
    review_note: str | None
    verification_level: int
    store_slug: str | None


class StaffOut(ApiModel):
    role: str
    capabilities: list[str]


class RecoveryPendingOut(ApiModel):
    """A staff recovery request waiting for the account (D-119): its code
    works from `usable_from` unless the owner signs in or cancels it."""

    requested_at: datetime
    usable_from: datetime
    expires_at: datetime


class MeOut(ApiModel):
    id: uuid.UUID
    # Empty for an account made with an email address until Telegram
    # confirms a number (D-119).
    phone: str | None
    # D-119. An address is "not yet confirmed" until the person opens the link
    # MarkX emails to it (D-122).
    email: str | None = None
    email_confirmed: bool = False
    new_email: str | None = Field(
        default=None,
        description="The corrected address, until the link that goes to it is opened (D-128). "
        "Until then the person signs in with `email`. It stands here whether or not another "
        "account has it.",
    )
    email_recovery: bool = Field(
        default=False,
        description="Whether “Forgot password?” by email works for this account now: this server "
        "sends email, the address is confirmed and the account is not a staff account (D-122). "
        "Said only here, to the person signed in.",
    )
    has_password: bool = False
    limited_as_new: bool = Field(
        default=False,
        description="The smaller limits of a new buyer hold for this account now (D-108, D-212).",
    )
    hides: bool = Field(
        default=False, description="This person has hidden a shop or somebody's words (D-216)."
    )
    google: str | None = Field(
        default=None, description="The address of the Google account that opens this one (D-205)."
    )
    only_google: bool = Field(
        default=False,
        description="Nothing but Google opens this account now: it cannot be taken off (D-205).",
    )
    sign_in_method: str | None = Field(
        default=None,
        description="How this session was signed in: sms, telegram, mini_app, password, "
        "recovery_code, email_link or staff; null for a session from before D-119.",
    )
    password_change_needs_current: bool = Field(
        default=True,
        description="A new password needs the current one: false only within 30 minutes of "
        "a sign-in with Telegram, and only where “Forgot password?” by email cannot help this "
        "account (D-119, P-119-11; D-130).",
    )
    proof_needed: Literal["none", "password", "sign_in"] = Field(
        default="none",
        description="What connecting Telegram, or adding an email address, needs in this session "
        "(D-130): nothing within 10 minutes of the sign-in, else the account's password, or a "
        "new sign-in where the account has no password.",
    )
    step_proof_needed: Literal["none", "password", "sign_in"] = Field(
        default="none",
        description="The same before an important step, such as inviting somebody to a team, closing "
        "a shop, or changing where its money goes (D-133, D-190): also nothing within 10 minutes "
        "of the last time the password was given for one (`POST /me/prove`).",
    )
    name: str | None
    language: str
    session_kind: str
    csrf_token: str
    staff: StaffOut | None
    sellers: list[SellerMembershipOut]
    unread_notifications: int
    recovery_pending: RecoveryPendingOut | None = Field(
        default=None,
        description="MarkX staff were asked to recover this account (D-119): show a clear "
        "warning. Signing in, or `POST /me/recovery/cancel`, cancels it.",
    )
    telegram_connect_blocked_until: datetime | None = Field(
        default=None,
        description="After a recovery with a staff code (D-119, P-119-20) or a link by email "
        "(D-122, P-122-9), no Telegram account can be connected until then.",
    )


class SessionOut(ApiModel):
    me: MeOut
    is_new_account: bool = False
    # Only returned to header-transport clients (the Telegram Mini App).
    session_token: str | None = None


# -- email and password (D-119) ----------------------------------------------------------

# Never trimmed: a space is a character of a password like any other.
Password = Annotated[str, Field(min_length=1, max_length=256)]
EmailText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=320)]
# Sixteen digits since the review of pull request #27 (P-119-18), with the
# spaces or dashes people type between groups; a shorter code is simply wrong.
RecoveryCodeText = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9][0-9 -]{6,30}[0-9]$")
]


class EmailRegisterIn(ApiModel):
    """A new account with a name, an email address and a password (D-119)."""

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    email: EmailText
    password: Password
    language: Language = "am"
    bot_token: str | None = Field(default=None, max_length=4096)
    rules_seen: RulesSeen | None = None


class TelegramCreateIn(ApiModel):
    """ "Create a new account", chosen on the page (F-35), with what it showed (D-153)."""

    rules_seen: RulesSeen | None = None


class EmailSignInIn(ApiModel):
    email: EmailText
    password: Password


class EmailRecoverIn(ApiModel):
    """Forgot password, through MarkX staff (D-119): the one-time code staff
    gave the person, their email address and a new password."""

    email: EmailText
    code: RecoveryCodeText
    new_password: Password


# What stands after the "#" in a link MarkX emailed (D-122). Anything that is not
# one gets the same answer as a link that was used or has expired.
LinkToken = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class EmailOfferOut(ApiModel):
    """Whether this server sends email, and how long its links live (D-122)."""

    on: bool = Field(
        description="MarkX sends email from this server. While false, no link by email is "
        "offered and asking for one is refused with email_sending_off; a link that went out "
        "before still works until it expires."
    )
    reset_minutes: int = Field(description="Minutes a link to choose a new password works.")
    confirm_hours: int = Field(description="Hours a link that confirms an address works.")


class EmailForgotIn(ApiModel):
    """ "Forgot password?" by email (D-122)."""

    email: EmailText
    language: Language = "am"
    bot_token: str | None = Field(default=None, max_length=4096)


class EmailResetCheckIn(ApiModel):
    """The link from the email, before a new password is typed (D-122)."""

    token: LinkToken


class EmailResetCheckOut(ApiModel):
    email: str = Field(description="The account's address, all but hidden: a…@example.com.")


class EmailResetIn(ApiModel):
    """The link from the email and the new password (D-122)."""

    token: LinkToken
    new_password: Password


class EmailConfirmationIn(ApiModel):
    """Email me a link that confirms my address (D-122)."""

    language: Language = "am"


class EmailConfirmIn(ApiModel):
    token: LinkToken


class EmailCorrectionIn(ApiModel):
    """Correct an address that is not confirmed yet (F-38, D-128)."""

    email: EmailText
    password: Password = Field(description="The account's password.")
    language: Language = "am"


class AddEmailIn(ApiModel):
    """Add an email address and a password to the signed-in account (D-119)."""

    email: EmailText
    password: Password
    language: Language | None = Field(
        default=None,
        description="The language of the page, for the email that confirms the address (D-122); "
        "the account's own when left out.",
    )


class ChangePasswordIn(ApiModel):
    """A new password. `current_password` is needed unless `GET /me` says
    otherwise (`password_change_needs_current`; D-119, D-130)."""

    current_password: Password | None = None
    new_password: Password


class AccountLookupIn(ApiModel):
    email: EmailText


class RecoveryRequestOut(ApiModel):
    """A recovery code staff made for an account, as staff see it: never the code."""

    code_id: uuid.UUID
    requested_at: datetime
    usable_from: datetime = Field(description="It works from then (P-119-19).")
    expires_at: datetime
    needs_approval: bool = Field(description="A second member of staff must approve it.")
    approved: bool


class AccountLookupOut(ApiModel):
    """What the recovery tool shows a member of staff (D-119): enough to
    help, no more. Never the phone number, which proves nothing (numbers are
    recycled, rule 2a of D-101), and never the answers to the check."""

    user_id: uuid.UUID
    name: str | None
    email: str
    telegram_connected: bool
    created_at: datetime
    shops: list[str]
    is_staff: bool
    open_code_expires_at: datetime | None
    refusal: (
        Literal[
            "staff_account_not_recoverable",
            "account_blocked",
            "recovery_through_telegram",
            "recovery_no_history",
        ]
        | None
    ) = Field(default=None, description="Why staff cannot make a code; null when they may.")
    request: RecoveryRequestOut | None = None
    wrong_checks: int = Field(
        default=0, description="Checks of this account that did not match, in the last 7 days."
    )


class RecoveryCheckIn(ApiModel):
    """What the person told staff about one of their own orders (D-119)."""

    order_code: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)
    ]
    item: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    ordered_on: date


class RecoveryCodeOut(ApiModel):
    """A one-time recovery code, shown once to the member of staff who made
    it; never stored or logged (D-119). It works only from `usable_from`, and
    only once approved when `needs_approval`."""

    code: str
    usable_from: datetime
    expires_at: datetime
    needs_approval: bool


class AwaitingApprovalOut(ApiModel):
    """A recovery code waiting for a second member of staff (P-119-21)."""

    code_id: uuid.UUID
    user_id: uuid.UUID
    email: str
    issued_by: str | None
    issued_by_you: bool
    requested_at: datetime
    usable_from: datetime
    expires_at: datetime
    checked_order: str | None


class ProfileIn(ApiModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)] | None = None
    language: Language | None = None


class AddressIn(ApiModel):
    recipient_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=2, max_length=80)
    ]
    phone: PhoneText
    phone2: PhoneText | None = None
    delivery_area_id: uuid.UUID
    # With "another place" of a region: the name of the town (D-180).
    place_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)] | None = (
        None
    )
    landmark: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    driver_notes: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] | None
    ) = None


class AddressOut(ApiModel):
    id: uuid.UUID
    recipient_name: str
    phone: str
    phone2: str | None
    delivery_area_id: uuid.UUID
    area_name_am: str
    area_name_en: str
    zone_id: uuid.UUID
    # The place where it lies (D-180): its code, its town and region; `area_name_*` is the town where
    # its areas have no names of their own, and the typed name of one that is not on the list.
    zone_code: str
    town_name_am: str
    town_name_en: str
    region_name_am: str
    region_name_en: str
    town_has_areas: bool
    # The typed name, when the town is not on the list.
    place_name: str | None
    # False once the place was switched off: an order can go there no more.
    is_served: bool
    landmark: str
    latitude: float | None
    longitude: float | None
    driver_notes: str | None
    # The gate photo (C-08; D-107): a five-minute link for the buyer only;
    # null without a photo.
    gate_photo_url: str | None = None


class DataRequestIn(ApiModel):
    kind: Literal["export", "correct", "delete"]
    note: LongText | None = None


class DataRequestAnswerOut(ApiModel):
    body: str
    created_at: datetime


class DataRequestOut(ApiModel):
    id: uuid.UUID
    kind: str
    note: str | None
    status: str
    created_at: datetime
    resolved_at: datetime | None = None
    # What MarkX staff wrote (D-134), the first one first.
    answers: list[DataRequestAnswerOut] = Field(default_factory=list)


class StaffDataRequestOut(DataRequestOut):
    """For staff (D-134): who asks, and how to reach them."""

    user_id: uuid.UUID
    name: str | None
    phone: str | None
    email: str | None
    email_confirmed: bool


class DataRequestAnswerIn(ApiModel):
    body: LongText
    # The same answer sent again after a lost connection arrives once (D-128).
    idempotency_key: IdempotencyKey | None = None


class DataRequestCloseIn(ApiModel):
    outcome: Literal["done", "refused"]


class NotificationOut(ApiModel):
    id: uuid.UUID
    template: str
    params: dict[str, Any]
    created_at: datetime
    read_at: datetime | None


class DevSmsOut(ApiModel):
    phone: str
    text: str
    sent_at: str


__all__ = ["ShortText"]

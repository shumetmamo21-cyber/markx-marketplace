from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import INET, UUID
from sqlalchemy.orm import Mapped, mapped_column

from markx.core.db import Base, CreatedAt, Timestamps, UUIDPrimaryKey, in_check

LANGUAGES = ("am", "en")
PHONE_PATTERN = r"^\+251[79][0-9]{8}$"
# An email address as stored (D-119): lower case, trimmed, at most 254
# characters, something@something.something. The API checks more closely
# (`markx.accounts.passwords.parse_email`); the database keeps the shape.
EMAIL_MAX_LENGTH = 254
EMAIL_PATTERN = r"^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$"


class UserStatus(StrEnum):
    ACTIVE = "active"
    BLOCKED = "blocked"
    DELETED = "deleted"


class StaffRole(StrEnum):
    SUPER_ADMIN = "super_admin"
    OPERATIONS = "operations"
    SUPPORT = "support"
    CATALOGUE = "catalogue"
    FINANCE = "finance"


class SessionKind(StrEnum):
    CUSTOMER = "customer"
    STAFF = "staff"


class SignInMethod(StrEnum):
    """How a session was signed in (D-119). Sessions from before D-119 have
    none; they came from Telegram, an SMS code or the staff sign-in."""

    SMS = "sms"  # a six-digit code by SMS (a backup, off unless configured)
    TELEGRAM = "telegram"  # the website's "Continue with Telegram" (D-101)
    MINI_APP = "mini_app"  # Telegram's signed Mini App start-up
    PASSWORD = "password"  # noqa: S105 (a method name: email and password, D-119)
    RECOVERY_CODE = "recovery_code"  # a one-time code from MarkX staff (D-119)
    EMAIL_LINK = "email_link"  # a link MarkX emailed: "Forgot password?" (D-122)
    GOOGLE = "google"  # the person's account at Google (D-205)
    STAFF = "staff"  # a staff session: password and authenticator code on top


# Signed in with the account's own Telegram account, which proves who the
# person is without the password: such a session may choose a new password
# without the old one (D-119: "Forgot password" through Telegram).
TELEGRAM_PROVEN = frozenset({SignInMethod.TELEGRAM, SignInMethod.MINI_APP})


class User(UUIDPrimaryKey, Timestamps, Base):
    """One row per person, keyed on the phone number (blueprint C.1) or,
    since D-119, the email address: an account made with an email and a
    password has no phone number until Telegram confirms one. Every account
    has at least one of the two, or a Telegram account (D-202).

    The email address is stored in lower case and is unique, so two
    spellings that differ only in capital letters are one address. It is
    "not yet confirmed" (`email_confirmed_at` empty) until the person opens
    the link MarkX emails to it, once this server sends email (D-122). An
    email always comes with a password (Argon2id, as for staff), and the
    other way round. An address that is not confirmed yet can be corrected
    (F-38, D-128): the new one waits in `new_email`, where it reserves and
    opens nothing, until the link that went to it is opened.
    """

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(f"phone ~ '{PHONE_PATTERN}'", name="phone_international_format"),
        # D-119: an account is a phone number, an email address, or both; or, since D-202, a
        # Telegram account alone, for whoever went on with it inside Telegram.
        CheckConstraint(
            # Or none of them, once its owner has deleted it (D-204).
            "phone is not null or email is not null or bound_telegram_id is not null "
            "or status = 'deleted'",
            name="phone_or_email",
        ),
        CheckConstraint(
            f"email is null or (email = lower(email) and length(email) <= {EMAIL_MAX_LENGTH} "
            f"and email ~ '{EMAIL_PATTERN}')",
            name="email_lower_case_format",
        ),
        CheckConstraint(
            # Whoever came with Google has an address and no password (D-205): then something else
            # says whose it is.
            "(email is null and password_hash is null) or (email is not null and (password_hash is "
            "not null or email_confirmed_at is not null or google_sub is not null or "
            "bound_telegram_id is not null))",
            name="email_comes_with_a_password",
        ),
        CheckConstraint(
            "(password_hash is null) = (password_changed_at is null)",
            name="password_changed_at_with_password",
        ),
        CheckConstraint(
            "email_confirmed_at is null or email is not null", name="confirmed_email_exists"
        ),
        CheckConstraint(
            f"new_email is null or (new_email = lower(new_email) "
            f"and length(new_email) <= {EMAIL_MAX_LENGTH} and new_email ~ '{EMAIL_PATTERN}')",
            name="new_email_lower_case_format",
        ),
        CheckConstraint(
            "(new_email is null) = (new_email_asked_at is null)", name="new_email_with_its_time"
        ),
        # Only an address that is not confirmed yet is corrected (F-38, b).
        CheckConstraint(
            "new_email is null or (email is not null and email_confirmed_at is null "
            "and new_email <> email)",
            name="new_email_corrects_an_unconfirmed_one",
        ),
        in_check("language", LANGUAGES),
        in_check("status", UserStatus),
        CheckConstraint(
            "buyer_reliability is null or buyer_reliability between 0 and 100",
            name="buyer_reliability_range",
        ),
        CheckConstraint(
            "(telegram_id is null) = (telegram_linked_at is null)",
            name="telegram_linked_at_with_telegram_id",
        ),
        CheckConstraint(
            "(google_sub is null) = (google_email is null) "
            "and (google_sub is null) = (google_linked_at is null)",
            name="google_together",
        ),
        CheckConstraint(
            # In full (D-104, migration 0022): `x = null` is not false, so
            # "telegram_id = bound_telegram_id" alone let a connected account
            # with no remembered Telegram account through.
            "telegram_id is null or "
            "(bound_telegram_id is not null and telegram_id = bound_telegram_id)",
            name="telegram_id_is_the_bound_one",
        ),
    )

    phone: Mapped[str | None] = mapped_column(Text, unique=True)
    # D-119: the email address, lower case; unique.
    email: Mapped[str | None] = mapped_column(Text, unique=True)
    # When the person opened the link MarkX emailed to the address (D-122).
    email_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # D-128: the corrected address, until its link is opened. Not unique: two
    # accounts may wait for one address, and whoever opens its link gets it.
    new_email: Mapped[str | None] = mapped_column(Text)
    new_email_asked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Argon2id, as staff passwords (`markx.core.security.hash_password`).
    password_hash: Mapped[str | None] = mapped_column(Text)
    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Somebody with Telegram alone has put away for good the words that an email address with a
    # password opens their orders on any phone (D-183).
    email_hint_closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The person's Telegram account, set only once they proved they control
    # it (D-093): a signed Mini App start-up or the bot's one-time link.
    # Unique, so one Telegram account belongs to one MarkX account.
    telegram_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    telegram_linked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The Telegram account this account belongs to (D-101, P-101-6): set the
    # first time any Telegram account is attached, and never changed (a database
    # trigger, migration 0021), not even by "Disconnect Telegram", which clears
    # only `telegram_id` and so stops messages. Cleared only when its owner has
    # taken it off for good (`TelegramRemoval`; migration 0042). Only
    # this Telegram account may sign in to the account, so a stranger given
    # the same recycled phone number cannot take it over.
    bound_telegram_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    # When the person last disconnected Telegram, so their settings can say so.
    telegram_unlinked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Since when Telegram refuses what MarkX sends to it: the person stopped the
    # bot, or never pressed Start there. Empty again with the first message it
    # takes, or the first one that comes from there (D-166).
    telegram_refused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The person's account at Google (D-205): Google's own number for it, which never changes and is
    # given to nobody else. The address there is only shown: it may change, and opens nothing.
    google_sub: Mapped[str | None] = mapped_column(Text, unique=True)
    google_email: Mapped[str | None] = mapped_column(Text)
    google_linked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    name: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str] = mapped_column(Text, nullable=False, server_default="am")
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="active")
    buyer_reliability: Mapped[int | None] = mapped_column(SmallInteger)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GoogleSignInStatus(StrEnum):
    WAITING = "waiting"  # the browser is at Google
    ASKING = "asking"  # it came back, and its code was used
    CHOOSING = (
        "choosing"  # nobody has this Google account: a new account, or one that is there (F-35)
    )
    OLD_WAY = "old_way"  # the address has an account: first once in the old way
    DONE = "done"
    REFUSED = "refused"


class GoogleSignIn(UUIDPrimaryKey, CreatedAt, Base):
    """A sign-in on its way to Google and back (D-205). Only keyed hashes of its words are stored;
    what Google said stands here only while the person chooses. `user_id` and `session_id`: somebody
    signed in connects Google to their account, in this very session."""

    __tablename__ = "google_sign_ins"
    __table_args__ = (
        in_check("status", GoogleSignInStatus),
        in_check("language", LANGUAGES),
        CheckConstraint(
            "octet_length(state_hash) = 32 and octet_length(browser_hash) = 32", name="hash_length"
        ),
        CheckConstraint(
            "(user_id is null) = (session_id is null)", name="account_with_its_session"
        ),
        CheckConstraint(
            "(google_sub is not null) = (status in ('choosing', 'old_way')) "
            "and (google_sub is null) = (email is null) "
            "and (google_sub is null) = (vouched is null) "
            "and (name is null or google_sub is not null)",
            name="known_while_choosing",
        ),
        CheckConstraint(
            "(finished_at is null) = (status in ('waiting', 'asking', 'choosing', 'old_way'))",
            name="finished_once_settled",
        ),
        Index(None, "created_at"),
    )

    state_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False, unique=True)
    browser_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False, index=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="waiting")
    language: Mapped[str] = mapped_column(Text, nullable=False)
    next: Mapped[str | None] = mapped_column(Text)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    session_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    google_sub: Mapped[str | None] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(Text)
    vouched: Mapped[bool | None] = mapped_column(Boolean)
    name: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OtpChallenge(UUIDPrimaryKey, CreatedAt, Base):
    """A login code. Only a keyed hash is stored; rows are purged after 24 hours."""

    __tablename__ = "otp_challenges"
    __table_args__ = (
        CheckConstraint(f"phone ~ '{PHONE_PATTERN}'", name="phone_international_format"),
        in_check("channel", ("sms", "telegram")),
        CheckConstraint("attempts between 0 and 5", name="attempts_range"),
        Index("ix_otp_challenges_phone_created", "phone", "created_at"),
    )

    phone: Mapped[str] = mapped_column(Text, nullable=False)
    code_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    channel: Mapped[str] = mapped_column(Text, nullable=False, server_default="sms")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ip: Mapped[str | None] = mapped_column(INET)
    # The browser that asked for the code (a keyed hash of its
    # `markx_browser` cookie, D-119): the code works only there, so nobody
    # else's wrong guesses can use it up. Empty for codes from before.
    browser_hash: Mapped[bytes | None] = mapped_column(LargeBinary)


class OtpLock(Base):
    """Wrong SMS codes for one number from one place: a network address, a
    network or a known browser (`scope`, D-119). Since D-119 no lock ever
    covers the whole number for everyone: strangers' wrong codes stop only
    the address and network they came from (the lesson of M3). A lock for
    the whole number (`scope` "number") is only ever written by hand."""

    __tablename__ = "otp_locks"

    phone: Mapped[str] = mapped_column(Text, primary_key=True)
    scope: Mapped[str] = mapped_column(Text, primary_key=True, server_default="number")
    locked_until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Session(UUIDPrimaryKey, CreatedAt, Base):
    """A signed-in session. Only the token's hash is stored (blueprint F.4)."""

    __tablename__ = "sessions"
    __table_args__ = (
        in_check("kind", SessionKind),
        in_check("transport", ("cookie", "header")),
        in_check("sign_in_method", SignInMethod),
        CheckConstraint("expires_at > created_at", name="expires_after_creation"),
        CheckConstraint(
            "telegram_ref is null or octet_length(telegram_ref) = 32", name="telegram_ref_length"
        ),
        Index("ix_sessions_user_id", "user_id"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False, server_default="customer")
    transport: Mapped[str] = mapped_column(Text, nullable=False, server_default="cookie")
    # How it was signed in (D-119); empty for sessions from before D-119.
    sign_in_method: Mapped[str | None] = mapped_column(Text)
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    idle_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    user_agent: Mapped[str | None] = mapped_column(Text)
    ip: Mapped[str | None] = mapped_column(INET)
    # When whoever holds it last gave the right password for an important step (D-190).
    proved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Signed in on a page that is open inside somebody's Telegram: a keyed hash of whose it is
    # (D-202). Another Telegram account on the same phone does not go on with it.
    telegram_ref: Mapped[bytes | None] = mapped_column(LargeBinary)


class StaffMember(UUIDPrimaryKey, Timestamps, Base):
    """MarkX staff. Signs in with a password and an authenticator app (blueprint C.5)."""

    __tablename__ = "staff_members"
    __table_args__ = (
        in_check("role", StaffRole),
        CheckConstraint("failed_logins >= 0", name="failed_logins_non_negative"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), unique=True, nullable=False
    )
    role: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    totp_secret_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary)
    # The last accepted time step, so one authenticator code cannot be replayed.
    totp_last_step: Mapped[int | None] = mapped_column(BigInteger)
    failed_logins: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class StaffKeySetup(UUIDPrimaryKey, CreatedAt, Base):
    """A new authenticator of a member of staff on its way (D-151, `staff_keys`): from their
    own page ("own"), or by a link for somebody who lost the old one ("link"). The old
    authenticator works until a code from the new one was typed. One is open at a time for
    each member of staff; the new secret stands here encrypted, and no longer than that.
    A link may also be for a forgotten password, or for both (`lost`, D-158)."""

    __tablename__ = "staff_key_setups"
    __table_args__ = (
        in_check("kind", ("own", "link")),
        in_check("ended", ("used", "replaced", "expired", "withdrawn")),
        in_check("lost", ("authenticator", "password", "both")),
        CheckConstraint("kind = 'link' or lost = 'authenticator'", name="lost_only_by_a_link"),
        CheckConstraint(
            "lost <> 'password' or totp_secret_encrypted is null", name="no_new_key_for_a_password"
        ),
        CheckConstraint("(kind = 'link') = (token_hash is not null)", name="token_of_a_link"),
        CheckConstraint("(ended is null) = (ended_at is null)", name="ended_and_when"),
        CheckConstraint(
            "ended is null or totp_secret_encrypted is null", name="no_secret_once_ended"
        ),
        Index(
            "uq_staff_key_setups_open", "staff_id", unique=True,
            postgresql_where=text("ended is null"),
        ),
    )  # fmt: skip

    staff_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("staff_members.id", ondelete="RESTRICT"), nullable=False
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    lost: Mapped[str] = mapped_column(Text, nullable=False, server_default="authenticator")
    # Of a link: the super administrator who made it; empty when it was made on the server.
    made_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    token_hash: Mapped[bytes | None] = mapped_column(LargeBinary, unique=True)
    totp_secret_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended: Mapped[str | None] = mapped_column(Text)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Address(UUIDPrimaryKey, Timestamps, Base):
    """A buyer's delivery address, built around a landmark (blueprint D.10).

    Each order keeps its own snapshot, so editing or archiving an address never
    changes where a past order went.
    """

    __tablename__ = "addresses"
    __table_args__ = (
        CheckConstraint(f"phone ~ '{PHONE_PATTERN}'", name="phone_international_format"),
        CheckConstraint(
            f"phone2 is null or phone2 ~ '{PHONE_PATTERN}'", name="phone2_international_format"
        ),
        CheckConstraint("length(btrim(landmark)) > 0", name="landmark_present"),
        CheckConstraint(
            "place_name is null or length(btrim(place_name)) between 1 and 80",
            name="place_name_length",
        ),
        CheckConstraint("(latitude is null) = (longitude is null)", name="map_pin_complete"),
        CheckConstraint(
            "latitude is null or (latitude between -90 and 90 and longitude between -180 and 180)",
            name="map_pin_in_range",
        ),
        Index("ix_addresses_user_id", "user_id"),
        # The gate photo must be the address owner's own (C-08; D-107).
        ForeignKeyConstraint(
            ["gate_photo_id", "user_id"],
            ["gate_photos.id", "gate_photos.user_id"],
            name="fk_addresses_gate_photo_owner",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    recipient_name: Mapped[str] = mapped_column(Text, nullable=False)
    phone: Mapped[str] = mapped_column(Text, nullable=False)
    phone2: Mapped[str | None] = mapped_column(Text)
    delivery_area_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("delivery_areas.id", ondelete="RESTRICT"), nullable=False
    )
    # A town that is not on the list, as it was typed (D-180); then the area is "another place" of
    # its region.
    place_name: Mapped[str | None] = mapped_column(Text)
    landmark: Mapped[str] = mapped_column(Text, nullable=False)
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    driver_notes: Mapped[str | None] = mapped_column(Text)
    # An optional photo of the gate (C-08; D-107). Private; each order keeps
    # the id in its address snapshot, so a later change never alters it.
    gate_photo_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GatePhoto(UUIDPrimaryKey, CreatedAt, Base):
    """A photo of the buyer's gate on an address (blueprint D.10, C-08,
    G.2; D-107). Private, like problem photos: re-encoded to WebP without
    metadata (no location data) at upload, kept in private storage, never
    edited or deleted, and opened only through a five-minute link signed for
    the person who asked: the buyer who took it, or a member of the shop
    delivering an order to that address while the delivery is under way."""

    __tablename__ = "gate_photos"
    __table_args__ = (
        CheckConstraint("width > 0 and height > 0", name="dimensions_positive"),
        CheckConstraint("size_bytes > 0", name="size_positive"),
        CheckConstraint("file_key ~ '^gate-photos/'", name="file_key_private_prefix"),
        UniqueConstraint("id", "user_id", name="uq_gate_photos_id_user_id"),
        Index("ix_gate_photos_user_id", "user_id"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    file_key: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)


class AccountDeletion(UUIDPrimaryKey, Base):
    """Somebody asked MarkX to delete the own account, or an order made without one (D-204).
    Until `goes_at` it can be called back; then a job does it. A row that is done stays: it holds
    nothing but which one it was, and with it the same is done again when an older backup is
    brought back."""

    __tablename__ = "account_deletions"
    __table_args__ = (
        CheckConstraint("(user_id is null) <> (order_id is null)", name="one_thing"),
        CheckConstraint("called_back_at is null or done_at is null", name="called_back_or_done"),
        *(
            Index(
                f"uq_account_deletions_{column}",
                column,
                unique=True,
                postgresql_where=text(f"{column} is not null and called_back_at is null"),
            )
            for column in ("user_id", "order_id")
        ),
        Index(
            "ix_account_deletions_due",
            "goes_at",
            postgresql_where=text("called_back_at is null and done_at is null"),
        ),
    )

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="RESTRICT")
    )
    asked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    goes_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    called_back_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DataRequest(UUIDPrimaryKey, CreatedAt, Base):
    """A person's request to see, correct or delete their data (requirement C-28)."""

    __tablename__ = "data_requests"
    __table_args__ = (
        in_check("kind", ("export", "correct", "delete")),
        in_check("status", ("open", "done", "refused")),
        Index("ix_data_requests_user_id", "user_id"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="open")
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DataRequestAnswer(UUIDPrimaryKey, CreatedAt, Base):
    """What MarkX staff answered to a person's request about their data (D-134).
    The person reads every one of them; none is changed afterwards."""

    __tablename__ = "data_request_answers"
    __table_args__ = (
        CheckConstraint("length(btrim(body)) > 0", name="body_present"),
        Index("ix_data_request_answers_request_id", "request_id"),
        Index(
            "uq_data_request_answers_key",
            "request_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key is not null"),
        ),
    )

    request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("data_requests.id", ondelete="CASCADE"), nullable=False
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(Text)
    answered_by_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )


class TelegramLinkStatus(StrEnum):
    PENDING = "pending"  # waiting for the bot to see it; expired once expires_at passes
    CONSUMED = "consumed"  # used: the Telegram account was linked
    FAILED = "failed"  # used, but the link was refused (failure_reason says why)
    REVOKED = "revoked"  # replaced by a newer link, cancelled or disconnected


class TelegramLinkFailure(StrEnum):
    TELEGRAM_IN_USE = "telegram_in_use"  # linked to another MarkX account
    ALREADY_CONNECTED = "already_connected"  # this account linked another meanwhile
    ACCOUNT_INACTIVE = "account_inactive"  # blocked or deleted since
    SESSION_ENDED = "session_ended"  # the sign-in that asked for it has ended
    # Recovered with a staff code (D-119, P-119-20) or a link by email (D-122,
    # P-122-9) a few days ago.
    RECENTLY_RECOVERED = "recently_recovered"
    # The code the bot showed was typed wrongly too often (F-25, D-130).
    WRONG_CODES = "wrong_codes"


class TelegramLinkToken(UUIDPrimaryKey, CreatedAt, Base):
    """A one-time link that connects a person's Telegram (D-093).

    Only a keyed hash of the token is stored: the token itself exists only
    in the link the person opens. It belongs to the account and the sign-in
    session that asked for it, lives `telegram_link_ttl_minutes`, and is
    used at most once. At most one link per account is pending.

    Opening it in Telegram connects nothing (F-25, D-130): it says which
    Telegram account opened it, and the bot shows that account a code. The
    link stays `pending` until the code is typed on the account page, in the
    session that asked. The Telegram account is kept only until then, or
    until the daily job after the link's time ran out (`ops.retention`).
    """

    __tablename__ = "telegram_link_tokens"
    __table_args__ = (
        in_check("status", TelegramLinkStatus),
        CheckConstraint(
            "failure_reason is null or failure_reason in "
            "('telegram_in_use', 'already_connected', 'account_inactive', 'session_ended', "
            "'recently_recovered', 'wrong_codes')",
            name="failure_reason_allowed",
        ),
        CheckConstraint(
            "telegram_id is null or (status = 'pending' and opened_at is not null)",
            name="telegram_account_only_while_it_waits",
        ),
        CheckConstraint("code_attempts between 0 and 5", name="code_attempts_range"),
        CheckConstraint("expires_at > created_at", name="expires_after_creation"),
        CheckConstraint(
            "(status = 'pending') = (finished_at is null)", name="finished_unless_pending"
        ),
        CheckConstraint(
            "(status = 'failed') = (failure_reason is not null)", name="failure_has_a_reason"
        ),
        CheckConstraint("octet_length(token_hash) = 32", name="token_hash_length"),
        Index(
            "uq_telegram_link_tokens_one_pending_per_user",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
        Index("ix_telegram_link_tokens_user_created", "user_id", "created_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_reason: Mapped[str | None] = mapped_column(Text)
    # D-130: the Telegram account that opened the link, and when, while its
    # code is waited for; and how often a wrong code was typed.
    telegram_id: Mapped[int | None] = mapped_column(BigInteger)
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    code_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")


class TelegramUpdate(Base):
    """A Telegram webhook update already handled (D-093), so a repeated
    delivery of the same update does nothing. Only Telegram's update id and
    the time: never the message, the sender or the chat."""

    __tablename__ = "telegram_updates"

    update_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class TelegramSignInStatus(StrEnum):
    PENDING = "pending"  # the link was made; not opened in Telegram yet
    OPENED = "opened"  # opened by one Telegram account; waiting for its phone number
    # Telegram confirmed the number, and the bot showed a code: nothing is
    # looked up, made or connected before it is typed in the browser that
    # began (F-25, D-130).
    CODE_SHOWN = "code_shown"
    # Telegram confirmed the number, and no MarkX account has this Telegram
    # account (the number may be on one that never had a Telegram account:
    # F-36, D-121): the person chooses between a new account and signing in
    # with email to connect Telegram (F-35, D-120). Nothing is made until
    # they choose.
    CHOOSING = "choosing"
    CONFIRMED = "confirmed"  # Telegram confirmed the number; the account is chosen
    CONSUMED = "consumed"  # the browser that started it received its session
    REFUSED = "refused"  # refused once Telegram confirmed the number (failure_reason)
    REVOKED = "revoked"  # replaced by a newer sign-in of the same browser or Telegram account


class TelegramSignInFailure(StrEnum):
    # The number Telegram confirmed is not an Ethiopian mobile number.
    PHONE_NOT_ETHIOPIAN = "phone_not_ethiopian"
    # The number belongs to a MarkX account tied to another Telegram account
    # (PROVISIONAL P-101-6: never moved automatically).
    PHONE_ON_OTHER_TELEGRAM = "phone_on_other_telegram"
    # This Telegram account's MarkX account has another number, and the new
    # number already belongs to a second MarkX account (one number, one account).
    PHONE_IN_USE = "phone_in_use"
    ACCOUNT_INACTIVE = "account_inactive"  # the account is blocked or deleted
    # The account was recovered with a staff code (D-119, P-119-20) or a link by
    # email (D-122, P-122-9) a few days ago and takes no new Telegram account yet.
    RECENTLY_RECOVERED = "recently_recovered"
    # F-35 (D-120), the person chose to sign in with email and connect this
    # Telegram account: the email account belongs to another Telegram
    # account (connected or remembered, D-101 rule 2a), so it cannot take
    # this one.
    ACCOUNT_HAS_OTHER_TELEGRAM = "account_has_other_telegram"
    # F-35 (D-120): while the person chose, this Telegram account became
    # another MarkX account's (one Telegram account, one MarkX account).
    TELEGRAM_IN_USE = "telegram_in_use"
    # F-36 (D-121): the number is on a MarkX account that never had a
    # Telegram account. A number alone never connects Telegram to an existing
    # account, and one number is one account, so no new account is made with
    # it either. The account's owner signs in with its email address and
    # password and connects Telegram there, or uses their invitation link.
    PHONE_ON_OTHER_ACCOUNT = "phone_on_other_account"
    # The code the bot showed was typed wrongly too often (F-25, D-130).
    WRONG_CODES = "wrong_codes"
    # The account's owner is taking this Telegram account off for good (F-24, D-135).
    TELEGRAM_BEING_REMOVED = "telegram_being_removed"


class TelegramSignInChoice(StrEnum):
    """What the person pressed in the bot before the code was typed on the
    page (F-35, D-120; D-130). It does nothing until then."""

    CREATE = "create"
    EMAIL = "email"


class TelegramSignIn(UUIDPrimaryKey, CreatedAt, Base):
    """Signing in on the website with Telegram (D-101, decision SI-1).

    The browser asks for a one-time link to the bot and receives a second,
    private secret in a cookie only it holds. Opening the link in Telegram
    sends the bot `/start si-<token>` from the person's Telegram account; the
    bot then asks them to share their phone number with Telegram's own
    button, and Telegram states the number. The bot then shows a code of six
    digits; only the browser holding the secret can use it, and only then is
    an account chosen, made or connected and the session collected, once
    (F-25, D-130). Only keyed hashes of the token and the secret are stored,
    and the code not at all.
    """

    __tablename__ = "telegram_sign_ins"
    __table_args__ = (
        in_check("status", TelegramSignInStatus),
        in_check("language", LANGUAGES),
        CheckConstraint(
            "failure_reason is null or failure_reason in ("
            + ", ".join(f"'{f.value}'" for f in TelegramSignInFailure)
            + ")",
            name="failure_reason_allowed",
        ),
        CheckConstraint("expires_at > created_at", name="expires_after_creation"),
        CheckConstraint("octet_length(token_hash) = 32", name="token_hash_length"),
        CheckConstraint("octet_length(browser_hash) = 32", name="browser_hash_length"),
        CheckConstraint(
            "status not in ('opened', 'code_shown', 'choosing', 'confirmed', 'consumed') "
            "or telegram_id is not null",
            name="opened_by_a_telegram_account",
        ),
        CheckConstraint(
            "(user_id is not null) = (status in ('confirmed', 'consumed'))",
            name="account_once_confirmed",
        ),
        CheckConstraint(
            "(finished_at is null) = "
            "(status in ('pending', 'opened', 'code_shown', 'choosing', 'confirmed'))",
            name="finished_once_settled",
        ),
        # The number Telegram confirmed is kept only while the code is waited
        # for (D-130) and while the person chooses (F-35, D-120), and only in
        # MarkX's format.
        CheckConstraint(
            "(phone is not null) = (status in ('code_shown', 'choosing'))",
            name="phone_while_choosing",
        ),
        CheckConstraint("code_attempts between 0 and 5", name="code_attempts_range"),
        CheckConstraint(
            "code_typed_at is null or status not in ('pending', 'opened', 'code_shown')",
            name="no_code_typed_before_it_is_shown",
        ),
        CheckConstraint("choice is null or choice in ('create', 'email')", name="choice_allowed"),
        CheckConstraint(f"phone is null or phone ~ '{PHONE_PATTERN}'", name="phone_format"),
        CheckConstraint(
            "(status = 'refused') = (failure_reason is not null)", name="refusal_has_a_reason"
        ),
        Index("ix_telegram_sign_ins_telegram_status", "telegram_id", "status"),
        Index("ix_telegram_sign_ins_created_at", "created_at"),
    )

    token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True, nullable=False)
    browser_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    language: Mapped[str] = mapped_column(Text, nullable=False, server_default="am")
    telegram_id: Mapped[int | None] = mapped_column(BigInteger)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE")
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_reason: Mapped[str | None] = mapped_column(Text)
    ip: Mapped[str | None] = mapped_column(INET)
    # Only while `code_shown` or `choosing` (D-120, D-130): the number Telegram
    # confirmed, for the account it leads to or the person may choose to make.
    phone: Mapped[str | None] = mapped_column(Text)
    # D-130: how often a wrong code was typed, and when the right one was.
    code_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    code_typed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # What the person pressed in the bot before that (`TelegramSignInChoice`).
    choice: Mapped[str | None] = mapped_column(Text)


class AccountInvitationKind(StrEnum):
    # Made by a shop's team manager for a member the shop added by number.
    SELLER_MEMBER = "seller_member"
    # Made by a super administrator for a staff account made by number.
    STAFF = "staff"


class AccountInvitationStatus(StrEnum):
    PENDING = "pending"  # made; not opened in Telegram yet
    OPENED = "opened"  # opened by one Telegram account; waiting for its phone number
    USED = "used"  # that Telegram account was connected to the account
    REFUSED = "refused"  # opened, then refused (failure_reason); never usable again
    # Replaced by a newer link from the same shop (or from staff), or ended
    # because another link for the same account was accepted.
    REVOKED = "revoked"


class AccountInvitationFailure(StrEnum):
    # The number Telegram confirmed is not an Ethiopian mobile number.
    PHONE_NOT_ETHIOPIAN = "phone_not_ethiopian"
    # The number Telegram confirmed is not the one the link was made for.
    PHONE_MISMATCH = "phone_mismatch"
    # The Telegram account already has (or had) a MarkX account of its own.
    TELEGRAM_IN_USE = "telegram_in_use"
    # Someone has signed in to the account, or it has an email address or a
    # Telegram account, since the link was made: its owner signs in.
    ACCOUNT_IN_USE = "account_in_use"
    ACCOUNT_INACTIVE = "account_inactive"  # blocked or deleted
    # The team seat or staff account the link was made for was removed.
    ACCESS_REMOVED = "access_removed"
    # The account is a staff account (a shop's link never reaches one) or owns
    # a shop. Another shop's team seat is no reason: it is switched off when
    # the link is accepted, so a link conveys only its own.
    OTHER_ACCESS = "other_access"


class AccountInvitation(UUIDPrimaryKey, CreatedAt, Base):
    """An invitation link made for one person (F-36, D-121).

    A shop adds a team member, and a super administrator a member of staff,
    by typing a phone number; when nobody has an account with that number,
    MarkX makes one that nobody has ever signed in to. A phone number never
    connects Telegram to an existing account, so that person gets in with a
    link made for them by whoever added them: `https://t.me/<bot>?start=iv-
    <token>`. Opening it in Telegram and sharing the number with Telegram's
    own button connects that Telegram account to the account, when the
    number is the one the link was made for and nobody has used the account.

    Only a keyed hash of the token is stored. A link is used at most once,
    whatever the outcome; a newer link from the same shop, or from staff,
    replaces an older one (one open link per account and maker: a partial
    unique index), and never ends another shop's; it expires after
    `auth.invitation_link_hours`.
    """

    __tablename__ = "account_invitations"
    __table_args__ = (
        in_check("kind", AccountInvitationKind),
        in_check("status", AccountInvitationStatus),
        CheckConstraint(
            "failure_reason is null or failure_reason in ("
            + ", ".join(f"'{f.value}'" for f in AccountInvitationFailure)
            + ")",
            name="failure_reason_allowed",
        ),
        CheckConstraint(
            "(status = 'refused') = (failure_reason is not null)", name="refusal_has_a_reason"
        ),
        CheckConstraint("expires_at > created_at", name="expires_after_creation"),
        CheckConstraint("octet_length(token_hash) = 32", name="token_hash_length"),
        CheckConstraint(
            "(kind = 'seller_member') = (seller_id is not null)", name="shop_for_a_team_member"
        ),
        CheckConstraint(
            "status not in ('opened', 'used', 'refused') or telegram_id is not null",
            name="opened_by_a_telegram_account",
        ),
        CheckConstraint(
            "(finished_at is null) = (status in ('pending', 'opened'))",
            name="finished_once_settled",
        ),
        # A staff link has no shop: two of them are one maker's too.
        Index(
            "uq_account_invitations_one_open_per_maker",
            "user_id",
            "seller_id",
            unique=True,
            postgresql_where=text("status in ('pending', 'opened')"),
            postgresql_nulls_not_distinct=True,
        ),
        Index("ix_account_invitations_telegram_status", "telegram_id", "status"),
        Index("ix_account_invitations_user_created", "user_id", "created_at"),
    )

    # The account the link is for: made by number, never signed in to.
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    # The shop whose team seat the link conveys (kind `seller_member`).
    seller_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="CASCADE")
    )
    # Who made the link. NULL: made by hand on the server, as MarkX's first
    # staff account is (docs/DEPLOYMENT.md), when nobody can sign in yet.
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    # The Telegram account that opened the link.
    telegram_id: Mapped[int | None] = mapped_column(BigInteger)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_reason: Mapped[str | None] = mapped_column(Text)


# The roles a shop's invitation can be for: every role of a shop but the
# owner's, which is never handed out (`markx.sellers.models.SellerRole`; a
# test keeps the two lists in step). Which of them can be given today is the
# service's rule (`RELEASE_1_SELLER_ROLES`), not the table's.
SHOP_TEAM_ROLES = ("manager", "catalogue", "orders", "finance")


class TeamInvitationStatus(StrEnum):
    PENDING = "pending"  # made; nobody has accepted it yet
    ACCEPTED = "accepted"  # one person accepted; its maker has not confirmed yet
    CONFIRMED = "confirmed"  # its maker confirmed: the person is in the team
    DECLINED = "declined"  # the person declined, or took the acceptance back
    CANCELLED = "cancelled"  # cancelled by its maker, or by another who manages the team
    # Its time ran out. The time itself decides (`expires_at`); the daily
    # clean-up only writes it down, and removes what the person had chosen.
    EXPIRED = "expired"


class TeamInvitation(UUIDPrimaryKey, CreatedAt, Base):
    """An invitation to a team, for one role (F-37, option a; D-127).

    Nobody joins a team by a typed phone number. A shop's owner or manager
    makes a link for a role in that shop's team, a super administrator for a
    role among MarkX's staff. The person opens it, signs in to their own
    account, sees who invites them and for which role, and accepts or
    declines. Then the one who made the link sees who accepted and confirms.
    Only the confirmation makes the team seat or the staff account: until
    then the person can see and do nothing.

    Only a keyed hash of the link's token is stored. A link is for one
    person: once somebody has accepted or declined it, nobody else can use
    it. It expires after `auth.invitation_link_hours`, acceptance and
    confirmation included.

    A member of staff signs in with a password and an authenticator app
    (blueprint C.5). The invited person chooses both while accepting, so the
    super administrator never knows them: the authenticator secret
    (encrypted) and the password (hashed) wait here, and move to the staff
    account at the confirmation. They are removed from this row whenever it
    ends any other way.
    """

    __tablename__ = "team_invitations"
    __table_args__ = (
        in_check("kind", AccountInvitationKind),
        in_check("status", TeamInvitationStatus),
        CheckConstraint(
            "(kind = 'seller_member') = (seller_id is not null)", name="shop_for_a_team_member"
        ),
        CheckConstraint(
            "(kind = 'seller_member' and role in ("
            + ", ".join(f"'{role}'" for role in SHOP_TEAM_ROLES)
            + ")) or (kind = 'staff' and role in ("
            + ", ".join(f"'{role.value}'" for role in StaffRole)
            + "))",
            name="role_of_its_kind",
        ),
        CheckConstraint("expires_at > created_at", name="expires_after_creation"),
        CheckConstraint("octet_length(token_hash) = 32", name="token_hash_length"),
        CheckConstraint(
            "(accepted_by_user_id is null) = (accepted_at is null)", name="accepted_by_and_when"
        ),
        CheckConstraint(
            "status not in ('accepted', 'confirmed') or accepted_by_user_id is not null",
            name="accepted_by_a_person",
        ),
        CheckConstraint(
            "accepted_by_user_id is null or accepted_by_user_id <> created_by_user_id",
            name="never_accepted_by_its_maker",
        ),
        CheckConstraint(
            "(finished_at is null) = (status in ('pending', 'accepted'))",
            name="finished_once_settled",
        ),
        # What a future member of staff chose waits only while the invitation
        # is open, and an accepted staff invitation has all of it.
        CheckConstraint(
            "staff_totp_secret_encrypted is null "
            "or (kind = 'staff' and status in ('pending', 'accepted'))",
            name="staff_secret_only_while_open",
        ),
        CheckConstraint(
            "(staff_password_hash is null and staff_totp_step is null) "
            "or (kind = 'staff' and status = 'accepted')",
            name="staff_password_only_while_accepted",
        ),
        CheckConstraint(
            "kind <> 'staff' or status <> 'accepted' or (staff_password_hash is not null "
            "and staff_totp_secret_encrypted is not null and staff_totp_step is not null)",
            name="accepted_staff_has_its_sign_in",
        ),
        Index("ix_team_invitations_seller_status", "seller_id", "status"),
        Index("ix_team_invitations_maker_created", "created_by_user_id", "created_at"),
        Index("ix_team_invitations_accepted_by", "accepted_by_user_id"),
    )

    kind: Mapped[str] = mapped_column(Text, nullable=False)
    # The shop whose team the invitation is for (kind `seller_member`).
    seller_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="RESTRICT")
    )
    role: Mapped[str] = mapped_column(Text, nullable=False)
    # Who made the link, and the only one who can confirm it.
    created_by_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # The one person who accepted, from their own signed-in account.
    accepted_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Who ended it: the maker who confirmed, the person who declined, or
    # whoever cancelled. Empty when its time ran out.
    finished_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    # A future member of staff's own sign-in, until the confirmation.
    staff_password_hash: Mapped[str | None] = mapped_column(Text)
    staff_totp_secret_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary)
    # The time step of the code that proved the authenticator, so that code
    # cannot be used again for the first staff sign-in.
    staff_totp_step: Mapped[int | None] = mapped_column(BigInteger)


class TelegramInitDataUse(Base):
    """Telegram Mini App start-up data already accepted (D-101, audit M4).

    Each signed start-up signs in once (`purpose` is `sign_in`, the only
    one so far), so a copy of it cannot be replayed for a second session. Only a keyed
    hash of the data is kept, and only until it would be too old anyway.
    """

    __tablename__ = "telegram_init_data_uses"
    __table_args__ = (
        in_check("purpose", ("sign_in",)),
        CheckConstraint("octet_length(digest) = 32", name="digest_length"),
        Index("ix_telegram_init_data_uses_used_at", "used_at"),
    )

    digest: Mapped[bytes] = mapped_column(LargeBinary, primary_key=True)
    purpose: Mapped[str] = mapped_column(Text, primary_key=True)
    used_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class TelegramAppVisit(UUIDPrimaryKey, CreatedAt, Base):
    """A page that is open inside Telegram, and whose Telegram that is (D-202).

    Telegram's signed start-up data is good once and for minutes; somebody who looks around first
    and orders later still has to be known. So its first use leaves this, and the page's cookie
    holds the token, of which only the hash is kept. It signs nobody in by itself.
    """

    __tablename__ = "telegram_app_visits"
    __table_args__ = (
        CheckConstraint(
            "octet_length(token_hash) = 32 and octet_length(data_digest) = 32", name="hash_lengths"
        ),
        CheckConstraint("telegram_id > 0", name="telegram_id"),
        in_check("language", LANGUAGES, name="language_valid"),
        CheckConstraint("expires_at > created_at", name="expires_after_creation"),
        CheckConstraint(
            f"phone is null or (phone_asked_at is not null and phone ~ '{PHONE_PATTERN}')",
            name="phone_was_asked_for",
        ),
        Index("ix_telegram_app_visits_telegram_id", "telegram_id"),
        Index("ix_telegram_app_visits_expires_at", "expires_at"),
    )

    token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True, nullable=False)
    # The start-up data that opened it: the same page loaded again is the same visit.
    data_digest: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    telegram_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # As Telegram says it; the name of a new account, which its owner can change.
    first_name: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Telegram lets the bot write to them; else the page has it ask with the first order.
    may_write: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    # "My number from Telegram": when it was asked for, and the number until the page has it.
    phone_asked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    phone: Mapped[str | None] = mapped_column(Text)


class TelegramAppState(Base):
    """Whether the bot is prepared for pages inside Telegram (D-202): what Telegram itself said when
    it was last asked (`getMe`, `has_main_web_app`). One row."""

    __tablename__ = "telegram_app_state"
    __table_args__ = (
        CheckConstraint("id = 1", name="one_row"),
        CheckConstraint("ready = (ready_since is not null)", name="since_when"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    ready: Mapped[bool] = mapped_column(Boolean, nullable=False)
    username: Mapped[str] = mapped_column(Text, nullable=False)
    ready_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    looked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # What the button beside the bot's chat opens, as it was set last; empty: the bot's commands.
    menu_opens: Mapped[str | None] = mapped_column(Text)


# Why a staff recovery code stopped working before it was used (D-119;
# `recovery_codes.RevokedReason` names them).
RECOVERY_CODE_REVOKED_REASONS = (
    "replaced",
    "password_changed",
    "owner_signed_in",
    "owner_cancelled",
    "rejected",
    "rules_changed",
)


class RemovalRoute(StrEnum):
    """Who can call it back, and who had to agree (D-135)."""

    EMAIL = "email"  # the owner, with the link sent to their confirmed address
    STAFF = "staff"  # no confirmed address: two members of staff agreed first


class RemovalStatus(StrEnum):
    WAITING_FOR_STAFF = "waiting_for_staff"  # nothing has changed yet
    WAITING = "waiting"  # signing in with it has stopped; it can be called back
    CALLED_BACK = "called_back"
    REFUSED = "refused"  # staff did not agree
    DONE = "done"


class TelegramRemoval(UUIDPrimaryKey, Base):
    """An owner takes a Telegram account off their account for good (F-24,
    decided by the founder; D-135). `telegram_removal` holds the rules. Which
    Telegram account it was is kept only while the request is open."""

    __tablename__ = "telegram_removals"
    __table_args__ = (
        in_check("route", RemovalRoute),
        in_check("status", RemovalStatus),
        CheckConstraint(
            "(telegram_id is null) = (status not in ('waiting_for_staff', 'waiting'))",
            name="telegram_id_only_while_open",
        ),
        CheckConstraint(
            "(ended_at is null) = (status in ('waiting_for_staff', 'waiting'))",
            name="ended_when_over",
        ),
        CheckConstraint("(started_at is null) = (cuts_at is null)", name="started_with_its_end"),
        CheckConstraint(
            "status not in ('waiting', 'called_back', 'done') or started_at is not null",
            name="begun",
        ),
        CheckConstraint("cuts_at is null or cuts_at > started_at", name="time_to_call_back"),
        CheckConstraint(
            "(checked_by_user_id is null) = (checked_at is null)", name="checked_together"
        ),
        CheckConstraint(
            "(approved_by_user_id is null) = (approved_at is null)", name="approved_together"
        ),
        CheckConstraint(
            "approved_by_user_id is null or (checked_by_user_id is not null "
            "and approved_by_user_id <> checked_by_user_id)",
            name="two_members_of_staff",
        ),
        CheckConstraint(
            "route = 'email' or started_at is null or approved_by_user_id is not null",
            name="staff_agreed_first",
        ),
        CheckConstraint(
            "token_hash is null or octet_length(token_hash) = 32", name="token_hash_length"
        ),
        Index(
            "uq_telegram_removals_one_open_per_user",
            "user_id",
            unique=True,
            postgresql_where=text("status in ('waiting_for_staff', 'waiting')"),
        ),
        Index("ix_telegram_removals_due", "cuts_at", postgresql_where=text("status = 'waiting'")),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    telegram_id: Mapped[int | None] = mapped_column(BigInteger)
    # Whether its messages went there, so that calling back restores that too.
    was_connected: Mapped[bool] = mapped_column(Boolean, nullable=False)
    route: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    asked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # The sign-in that asked: the only one that stays when it begins.
    asked_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="SET NULL")
    )
    checked_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    checked_order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="RESTRICT")
    )
    approved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # A keyed hash of the token in the email, never the token.
    token_hash: Mapped[bytes | None] = mapped_column(LargeBinary, unique=True)
    # Once it is done: keyed hashes of what was taken off, only to notice that
    # whoever reviews a shop has the Telegram account or the number that somebody
    # in its team had (D-134).
    telegram_hash: Mapped[bytes | None] = mapped_column(LargeBinary)
    phone_hash: Mapped[bytes | None] = mapped_column(LargeBinary)
    link_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cuts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The member of staff who ended it; empty for the owner's link and the job.
    ended_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    end_reason: Mapped[str | None] = mapped_column(Text)


class AccountRecoveryCode(UUIDPrimaryKey, CreatedAt, Base):
    """A one-time code MarkX staff give a person who forgot their password
    and has no Telegram (D-119). With it, their email address and a new
    password, the person signs in again: staff never see or choose the
    password. Only a keyed hash of the code is stored.

    Since the review of pull request #27 (D2, rule 2a of D-101): staff make
    one only after checking details from the account's own orders; it works
    from `usable_from` (the waiting period, PROVISIONAL), only once a second
    member of staff approved it when `needs_approval`, until `expires_at`,
    at most once. The owner signing in cancels it. Wrong tries never end it
    (D1): a valid code always works. A newer code replaces it (one open code
    per account). `attempts` is no longer counted.
    """

    __tablename__ = "account_recovery_codes"
    __table_args__ = (
        CheckConstraint("expires_at > created_at", name="expires_after_creation"),
        CheckConstraint("octet_length(code_hash) = 32", name="code_hash_length"),
        CheckConstraint("attempts between 0 and 5", name="attempts_range"),
        CheckConstraint("used_at is null or revoked_at is null", name="used_or_revoked"),
        CheckConstraint("expires_at > usable_from", name="expires_after_usable"),
        CheckConstraint(
            "(approved_by_user_id is null) = (approved_at is null)", name="approved_together"
        ),
        CheckConstraint(
            "approved_by_user_id is null or approved_by_user_id <> issued_by_user_id",
            name="approved_by_someone_else",
        ),
        CheckConstraint("approved_at is null or needs_approval", name="approved_only_when_needed"),
        CheckConstraint(
            "(revoked_at is null) = (revoked_reason is null)", name="revoked_with_a_reason"
        ),
        in_check("revoked_reason", RECOVERY_CODE_REVOKED_REASONS),
        Index("ix_account_recovery_codes_user_id", "user_id"),
        Index(
            "uq_account_recovery_codes_one_open_per_user",
            "user_id",
            unique=True,
            postgresql_where=text("used_at is null and revoked_at is null"),
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    code_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True, nullable=False)
    # The member of staff who made it (their own account).
    issued_by_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The waiting period (D-119, P-119-19): the code works from here.
    usable_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # A second member of staff must approve it (P-119-21).
    needs_approval: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    approved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Why it stopped working before it was used.
    revoked_reason: Mapped[str | None] = mapped_column(Text)
    # The order whose details staff checked (D-119).
    checked_order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="RESTRICT")
    )


class EmailLinkPurpose(StrEnum):
    CONFIRM = "confirm"  # confirms that the address is the account owner's
    RESET = "reset"  # chooses a new password ("Forgot password?")


class EmailLink(UUIDPrimaryKey, CreatedAt, Base):
    """A one-time link MarkX emailed to an account's own address (D-122).

    Only a keyed hash of the link's token is stored, and of the address it
    went to. A link works once, until `expires_at`, for its own purpose only.
    Several may be open at once (someone asks again and opens the first email
    that arrives); using one ends the others of its kind, and a new password,
    however it is chosen, ends every open reset link. Kept
    `retention.EMAIL_LINKS_KEPT`, longer than the wait before Telegram can be
    connected after a reset, which is counted from `used_at`."""

    __tablename__ = "email_links"
    __table_args__ = (
        in_check("purpose", EmailLinkPurpose),
        CheckConstraint("octet_length(token_hash) = 32", name="token_hash_length"),
        CheckConstraint("octet_length(email_ref) = 32", name="email_ref_is_a_keyed_hash"),
        CheckConstraint("expires_at > created_at", name="expires_after_creation"),
        CheckConstraint("used_at is null or revoked_at is null", name="used_or_revoked"),
        Index("ix_email_links_user_created", "user_id", "created_at"),
        Index("ix_email_links_created", "created_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    # The address the link went to; it works only while the account has it.
    email_ref: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class KnownBrowser(UUIDPrimaryKey, CreatedAt, Base):
    """A browser that has signed in to an account successfully (D-119, the
    fix of the review's D1). Other people's wrong attempts never lock it out
    of that account: it is counted on its own. Only a keyed hash of its
    `markx_browser` cookie is stored, never the cookie. One browser may be
    known to several accounts (a family computer). Kept
    `auth.known_browser_days` after its last sign-in (`retention.prune`)."""

    __tablename__ = "known_browsers"
    __table_args__ = (
        CheckConstraint("octet_length(browser_hash) = 32", name="browser_hash_length"),
        UniqueConstraint("user_id", "browser_hash"),
        Index("ix_known_browsers_last_signed_in_at", "last_signed_in_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    browser_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    last_signed_in_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

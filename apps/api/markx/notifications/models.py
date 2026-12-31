from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from markx.core.db import Base, CreatedAt, UUIDPrimaryKey, in_check
from markx.notifications import lines


class Outbox(UUIDPrimaryKey, CreatedAt, Base):
    """Work to do after a transaction commits (blueprint D.16, F.8).

    A row is written in the same transaction as the change that caused it, so
    work from a rolled-back transaction never exists. The worker claims rows
    with FOR UPDATE SKIP LOCKED; this table is the job queue.
    """

    __tablename__ = "outbox"
    __table_args__ = (
        CheckConstraint("status in ('pending', 'done', 'failed')", name="status_allowed"),
        CheckConstraint("attempts >= 0", name="attempts_non_negative"),
        CheckConstraint("line between 0 and 3", name="line_known"),
        Index("ix_outbox_due", "run_after", postgresql_where=text("status = 'pending'")),
        # The oldest of one line (D-193).
        Index(
            "ix_outbox_line", "line", "run_after", "id", postgresql_where=text("status = 'pending'")
        ),
    )

    topic: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[Any] = mapped_column(JSONB, nullable=False, server_default="{}")
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    run_after: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    # In which line it waits (`notifications.lines`, D-193). Written by the program as it was before,
    # while the new one takes its place: with the messages to people, as until then.
    line: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default="0",
        default=lambda context: lines.of_topic(context.get_current_parameters()["topic"]),
    )  # fmt: skip


class Notification(UUIDPrimaryKey, CreatedAt, Base):
    """The in-app list and the delivery record for every channel (blueprint G.2)."""

    __tablename__ = "notifications"
    __table_args__ = (
        CheckConstraint("channel in ('in_app', 'telegram', 'sms')", name="channel_allowed"),
        CheckConstraint("status in ('sent', 'failed', 'read')", name="status_allowed"),
        Index("ix_notifications_user_created", "user_id", "created_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    channel: Mapped[str] = mapped_column(Text, nullable=False)
    template: Mapped[str] = mapped_column(Text, nullable=False)
    params: Mapped[Any] = mapped_column(JSONB, nullable=False, server_default="{}")
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="sent")
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SmsStatus(StrEnum):
    """A delivery record's status. `pending`: written, the provider has not
    answered yet. `accepted`: the provider took the message. `failed`: it
    was not sent. `unknown`: the provider may or may not have taken it (a
    timeout, an unreadable answer). `delivered` and `undelivered` come from
    delivery reports, which do not exist yet (no webhook, D-089)."""

    PENDING = "pending"
    ACCEPTED = "accepted"
    FAILED = "failed"
    UNKNOWN = "unknown"
    DELIVERED = "delivered"
    UNDELIVERED = "undelivered"


class SmsPurpose(StrEnum):
    LOGIN_CODE = "login_code"
    NOTIFICATION = "notification"


class SmsMessage(UUIDPrimaryKey, Base):
    """The delivery record of one SMS (D-089). It never holds the message
    text, a login code or the whole phone number: `phone_ref` is a keyed
    hash of the number under the server secret (`sms.phone_reference`).

    A login code's record names its challenge, a notification's its
    notification. They are plain references, not foreign keys, so a record
    never stands in the way of removing a challenge or a notification.
    """

    __tablename__ = "sms_messages"
    __table_args__ = (
        in_check("purpose", SmsPurpose),
        in_check("status", SmsStatus),
        CheckConstraint("octet_length(phone_ref) = 32", name="phone_ref_is_a_keyed_hash"),
        CheckConstraint(
            "(purpose = 'login_code' and otp_challenge_id is not null and notification_id is null)"
            " or (purpose = 'notification' and notification_id is not null"
            " and otp_challenge_id is null)",
            name="reference_matches_purpose",
        ),
        CheckConstraint("segments between 1 and 255", name="segments_range"),
        CheckConstraint(
            "status not in ('failed', 'unknown', 'undelivered') or error_code is not null",
            name="failure_has_an_error_code",
        ),
        CheckConstraint(
            "provider_message_id is null or length(provider_message_id) between 1 and 128",
            name="provider_message_id_length",
        ),
        CheckConstraint("error_code is null or length(error_code) <= 64", name="error_code_length"),
        Index("ix_sms_messages_phone_ref_created", "phone_ref", "created_at"),
        Index("ix_sms_messages_created", "created_at"),
        Index(
            "ix_sms_messages_unfinished",
            "created_at",
            postgresql_where=text("status in ('pending', 'unknown')"),
        ),
    )

    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    phone_ref: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    otp_challenge_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    notification_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    provider_message_id: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    error_code: Mapped[str | None] = mapped_column(Text)
    segments: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="1")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # When the provider answered, or the attempt otherwise ended.
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # From a delivery report, once one exists.
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EmailPurpose(StrEnum):
    """What MarkX sends email for (D-122), and nothing else."""

    CONFIRM = "confirm"  # confirming an email address
    RESET = "reset"  # "Forgot password?" by email
    TEST = "test"  # the operator's test email (`markx.ops.email_test`)
    # Something changed on the account: its owner is told (D-130).
    NOTICE = "notice"
    # MarkX staff made a recovery code for the account (D-130).
    WARNING = "warning"
    # News of an order, to whoever no message in Telegram reaches (D-166).
    ORDER = "order"


class EmailStatus(StrEnum):
    """`pending`: written, the mail server has not answered yet. `accepted`:
    the mail server took the email (MarkX hears nothing after that). `failed`:
    it was not sent. `unknown`: the connection broke while the email itself
    was being handed over, so it may or may not have gone out."""

    PENDING = "pending"
    ACCEPTED = "accepted"
    FAILED = "failed"
    UNKNOWN = "unknown"


class EmailRecord(UUIDPrimaryKey, Base):
    """The delivery record of one email (D-122), written and committed before
    the mail server is called, so the day's total counts it whatever happens
    next. It never holds the text, the link or the address: `email_ref` is a
    keyed hash of the address under the server secret."""

    __tablename__ = "email_messages"
    __table_args__ = (
        in_check("purpose", EmailPurpose),
        in_check("status", EmailStatus),
        CheckConstraint("octet_length(email_ref) = 32", name="email_ref_is_a_keyed_hash"),
        CheckConstraint(
            "case purpose when 'test' then user_id is null when 'order' then true"
            " else user_id is not null end",
            name="a_test_has_no_account",
        ),
        CheckConstraint(
            "(status in ('failed', 'unknown')) = (error_code is not null)",
            name="failure_has_an_error_code",
        ),
        CheckConstraint("error_code is null or length(error_code) <= 64", name="error_code_length"),
        CheckConstraint(
            "(status = 'pending') = (completed_at is null)", name="completed_once_answered"
        ),
        Index("ix_email_messages_created", "created_at"),
        Index("ix_email_messages_user_created", "user_id", "created_at"),
    )

    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    # Whose account the email is about; empty for a test email, and for news of an order to a
    # buyer without an account (D-167).
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE")
    )
    email_ref: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    error_code: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # When the mail server answered, or the attempt otherwise ended.
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DeliveryChannel(StrEnum):
    """The channels that leave the server. The in-app list is not one of them:
    it is the `notifications` row itself and never depends on a provider."""

    TELEGRAM = "telegram"
    SMS = "sms"
    # News of an order, only where Telegram certainly did not take it (D-166), and no phone (D-203).
    EMAIL = "email"
    # On the phones whose owner said yes: where Telegram did not take it (D-203).
    PHONE = "phone"


class DeliveryStatus(StrEnum):
    """Where one notification stands on one outside channel (D-092).

    `sending`: an attempt began and its outcome is not yet stored; a worker
    that finds this left behind knows the attempt was interrupted.
    `retrying`: an attempt certainly did not go out and another will follow.
    `accepted`: the provider took it (the last word without delivery reports).
    `failed`: it was not sent and will not be. `unknown`: it may or may not
    have gone out, and MarkX will not send it again (an SMS costs money and no
    provider is known to refuse a repeat). `skipped`: deliberately not sent
    (the channel is off, the person has no Telegram, the budget is spent...).
    `unavailable`: it would have been sent, but no provider is configured.
    """

    SENDING = "sending"
    RETRYING = "retrying"
    ACCEPTED = "accepted"
    FAILED = "failed"
    UNKNOWN = "unknown"
    SKIPPED = "skipped"
    UNAVAILABLE = "unavailable"


# Nothing more happens to a delivery in one of these.
FINAL_DELIVERY_STATUSES = frozenset(
    {
        DeliveryStatus.ACCEPTED,
        DeliveryStatus.FAILED,
        DeliveryStatus.UNKNOWN,
        DeliveryStatus.SKIPPED,
        DeliveryStatus.UNAVAILABLE,
    }
)


class NotificationDelivery(UUIDPrimaryKey, Base):
    """One notification on one outside channel (D-092): whether it went out,
    was skipped or failed, and why. Never the text, never a phone number or a
    Telegram id: the notification names the person, and an SMS attempt's own
    record (`sms_messages`) holds the keyed hash of the number.

    One row per notification and channel, so a channel is never tried twice
    for one notification by accident. Rows are written in short transactions
    of their own, before and after the provider is called, so a worker that
    dies mid-send leaves a `sending` row behind that the next attempt sees.
    """

    __tablename__ = "notification_deliveries"
    __table_args__ = (
        in_check("channel", DeliveryChannel),
        in_check("status", DeliveryStatus),
        UniqueConstraint("notification_id", "channel"),
        CheckConstraint("attempts >= 0", name="attempts_non_negative"),
        CheckConstraint(
            "status not in ('failed', 'unknown', 'skipped', 'unavailable', 'retrying')"
            " or reason is not null",
            name="outcome_has_a_reason",
        ),
        CheckConstraint("reason is null or length(reason) <= 64", name="reason_length"),
        CheckConstraint(
            "provider_message_id is null or length(provider_message_id) between 1 and 128",
            name="provider_message_id_length",
        ),
        Index("ix_notification_deliveries_updated", "updated_at"),
        Index(
            "ix_notification_deliveries_open",
            "updated_at",
            postgresql_where=text("status in ('sending', 'retrying')"),
        ),
    )

    notification_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("notifications.id", ondelete="CASCADE"), nullable=False
    )
    channel: Mapped[str] = mapped_column(Text, nullable=False)
    # The template, copied so monitoring can count by kind without a join.
    template: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    provider: Mapped[str | None] = mapped_column(Text)
    provider_message_id: Mapped[str | None] = mapped_column(Text)
    # The SMS attempt's own record, for an SMS (a plain reference, as D-089).
    sms_message_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Phone(UUIDPrimaryKey, Base):
    """A browser on somebody's phone or computer that shows MarkX's news also while it is closed,
    because its owner said yes there (D-203). `endpoint` is the address at the browser maker's own
    service, `point` and `secret` what messages to it are encrypted with. It is for one account, as
    long as the sign-in in that browser lasts; or for orders without an account that are kept on it
    (`kept_orders.phone_id`); or for both. One that is not reached any more is deleted."""

    __tablename__ = "phones"
    __table_args__ = (
        CheckConstraint(
            "endpoint like 'https://%' and length(endpoint) <= 1024", name="endpoint_is_an_address"
        ),
        CheckConstraint(
            "octet_length(point) = 65 and octet_length(secret) = 16", name="key_lengths"
        ),
        CheckConstraint("language in ('am', 'en')", name="language_valid"),
        CheckConstraint("(user_id is null) = (session_id is null)", name="account_by_a_sign_in"),
        CheckConstraint("length(key_ref) = 16", name="key_ref_length"),
        UniqueConstraint("endpoint"),
        Index("ix_phones_user_id", "user_id", postgresql_where=text("user_id is not null")),
        Index(
            "ix_phones_session_id", "session_id", postgresql_where=text("session_id is not null")
        ),
    )

    endpoint: Mapped[str] = mapped_column(Text, nullable=False)
    point: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    secret: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    language: Mapped[str] = mapped_column(Text, nullable=False)
    # The address of the site and the server's key it said yes to: with another one of either it
    # takes nothing, and is asked again.
    origin: Mapped[str] = mapped_column(Text, nullable=False)
    key_ref: Mapped[str] = mapped_column(Text, nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE")
    )
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    said_yes_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

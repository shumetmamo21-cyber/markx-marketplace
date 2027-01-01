"""A shop's own posts on their way to becoming its goods (D-210)."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from markx.core.db import Base, CreatedAt, UUIDPrimaryKey, in_check


class PostState(StrEnum):
    DRAFT = "draft"
    WANTED = "wanted"  # somebody of the shop pressed "put it up"; the worker does it
    LISTED = "listed"


class PhotoState(StrEnum):
    WAITING = "waiting"
    READY = "ready"
    FAILED = "failed"


class ChannelState(StrEnum):
    OPEN = "open"  # one shop alone brings posts of this channel
    HELD = "held"  # another shop does too: staff look first
    ALLOWED = "allowed"
    REFUSED = "refused"


class BroughtMessage(UUIDPrimaryKey, CreatedAt, Base):
    """One message that reached the bot, as it came. Nothing is read while Telegram waits: the worker
    puts the messages of one album together once no more of them come, and takes the row away."""

    __tablename__ = "brought_messages"
    __table_args__ = (
        UniqueConstraint("telegram_id", "message_id", name="uq_brought_messages_message"),
        Index("ix_brought_messages_telegram_id_created_at", "telegram_id", "created_at"),
    )

    telegram_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    message_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # The photos of one album carry one number.
    album: Mapped[str | None] = mapped_column(Text)
    # Where it was posted first, when Telegram says so.
    channel_id: Mapped[int | None] = mapped_column(BigInteger)
    channel_title: Mapped[str | None] = mapped_column(Text)
    channel_name: Mapped[str | None] = mapped_column(Text)
    channel_message_id: Mapped[int | None] = mapped_column(BigInteger)
    words: Mapped[str | None] = mapped_column(Text)
    file_id: Mapped[str | None] = mapped_column(Text)
    file_ref: Mapped[str | None] = mapped_column(Text)
    file_bytes: Mapped[int | None] = mapped_column(BigInteger)


class BroughtFor(Base):
    """Whoever is in the team of several shops says for which one the posts are."""

    __tablename__ = "brought_for"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    # Empty: asked, and not yet said.
    seller_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="CASCADE")
    )
    at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class BroughtPost(UUIDPrimaryKey, CreatedAt, Base):
    """One post: a draft, until it is a product or thrown away. Once it is a product its words and
    photos are gone from here, and the row says only that this post has been used."""

    __tablename__ = "brought_posts"
    __table_args__ = (
        in_check("state", PostState),
        CheckConstraint("(state = 'listed') = (product_id is not null)", name="listed_has_product"),
        Index("ix_brought_posts_seller_id_state", "seller_id", "state", "created_at"),
        Index("ix_brought_posts_wanted", "wanted_at", postgresql_where=text("state = 'wanted'")),
        Index("ix_brought_posts_product_id", "product_id"),
    )

    seller_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="CASCADE"), nullable=False
    )
    # Who passed it on, and later who put it up.
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    state: Mapped[str] = mapped_column(Text, nullable=False, server_default="draft")
    channel_id: Mapped[int | None] = mapped_column(BigInteger)
    message_ids: Mapped[list[int]] = mapped_column(
        ARRAY(BigInteger), nullable=False, server_default="{}"
    )
    file_refs: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")
    # Telegram's number of the album, for a piece of it that comes late.
    album: Mapped[str | None] = mapped_column(Text)
    words: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    # What MarkX read in it (`posts/reading.py`), and what the shop wrote over it.
    read: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    said: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    # Why it could not be put up, in the words of the listing form.
    problem: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    touched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    wanted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    product_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE")
    )


class BroughtPhoto(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "brought_photos"
    __table_args__ = (
        in_check("state", PhotoState),
        CheckConstraint("(state = 'ready') = (file_key is not null)", name="ready_has_file"),
        Index("ix_brought_photos_post_id", "post_id", "position"),
        Index("ix_brought_photos_due", "due_at", postgresql_where=text("state = 'waiting'")),
    )

    post_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brought_posts.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    # Telegram's own name for the file: the bot asks with it for an address that holds an hour.
    file_id: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(Text, nullable=False, server_default="waiting")
    tries: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    due_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # In private storage, without what a camera writes into a photo.
    file_key: Mapped[str | None] = mapped_column(Text, unique=True)
    small_key: Mapped[str | None] = mapped_column(Text, unique=True)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    # The same photo twice in one post is one.
    colour: Mapped[str | None] = mapped_column(Text)


class BroughtChannel(UUIDPrimaryKey, CreatedAt, Base):
    """A channel whose posts a shop brings. Two shops with the same one: staff look at both."""

    __tablename__ = "brought_channels"
    __table_args__ = (
        in_check("state", ChannelState),
        UniqueConstraint("channel_id", "seller_id", name="uq_brought_channels_channel_seller"),
        Index("ix_brought_channels_seller_id", "seller_id"),
    )

    channel_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    seller_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    name: Mapped[str | None] = mapped_column(Text)
    state: Mapped[str] = mapped_column(Text, nullable=False, server_default="open")
    held_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )


class BroughtTerms(Base):
    """What a shop says once for all its posts."""

    __tablename__ = "brought_terms"

    seller_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="CASCADE"), primary_key=True
    )
    # "The posts and photos are our own."
    own_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    own_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    # How many pieces, new or used, how they are brought.
    for_all: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")

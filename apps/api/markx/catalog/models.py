from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from markx.accounts.models import LANGUAGES, PHONE_PATTERN
from markx.catalog.units import Unit
from markx.core.db import Base, CreatedAt, Timestamps, UUIDPrimaryKey, in_check
from markx.sellers.models import SLUG_PATTERN

CODE_PATTERN = r"^[a-z][a-z0-9_]*$"


class ProductStatus(StrEnum):
    DRAFT = "draft"
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    MERGED = "merged"
    ARCHIVED = "archived"


class AttributeType(StrEnum):
    TEXT = "text"
    NUMBER = "number"
    OPTION = "option"


class ImageKind(StrEnum):
    CATALOGUE = "catalogue"
    SELLER_REAL_PHOTO = "seller_real_photo"


class ImageStatus(StrEnum):
    """Where a picture is in the pipeline (D-062). Only `ready` is shown."""

    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"
    REMOVED = "removed"


class Category(UUIDPrimaryKey, CreatedAt, Base):
    """The category tree. Categories and their fee rates are data, not code (B.7)."""

    __tablename__ = "categories"
    __table_args__ = (
        CheckConstraint(f"slug ~ '{SLUG_PATTERN}'", name="slug_format"),
        CheckConstraint("parent_id is null or parent_id <> id", name="not_own_parent"),
        CheckConstraint("default_commission_bps between 0 and 10000", name="commission_bps_range"),
        Index("ix_categories_parent_id", "parent_id"),
    )

    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("categories.id", ondelete="RESTRICT")
    )
    slug: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    # Slugs from the root down, joined by "/": "electronics/phones".
    path: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    default_commission_bps: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))


class CategoryTranslation(Base):
    __tablename__ = "category_translations"
    __table_args__ = (in_check("language", LANGUAGES),)

    category_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("categories.id", ondelete="CASCADE"), primary_key=True
    )
    language: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)


class Attribute(UUIDPrimaryKey, CreatedAt, Base):
    """A typed attribute such as storage or colour (blueprint D.6)."""

    __tablename__ = "attributes"
    __table_args__ = (
        CheckConstraint(f"code ~ '{CODE_PATTERN}'", name="code_format"),
        in_check("data_type", AttributeType),
    )

    code: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    data_type: Mapped[str] = mapped_column(Text, nullable=False)
    unit: Mapped[str | None] = mapped_column(Text)


class AttributeTranslation(Base):
    __tablename__ = "attribute_translations"
    __table_args__ = (in_check("language", LANGUAGES),)

    attribute_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("attributes.id", ondelete="CASCADE"), primary_key=True
    )
    language: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)


class AttributeOption(UUIDPrimaryKey, Base):
    __tablename__ = "attribute_options"
    __table_args__ = (
        CheckConstraint(
            f"code ~ '{CODE_PATTERN}' or code ~ '^[0-9][a-z0-9_]*$'", name="code_format"
        ),
        UniqueConstraint("attribute_id", "code"),
    )

    attribute_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("attributes.id", ondelete="CASCADE"), nullable=False
    )
    code: Mapped[str] = mapped_column(Text, nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")


class AttributeOptionTranslation(Base):
    __tablename__ = "attribute_option_translations"
    __table_args__ = (in_check("language", LANGUAGES),)

    option_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("attribute_options.id", ondelete="CASCADE"),
        primary_key=True,
    )
    language: Mapped[str] = mapped_column(Text, primary_key=True)
    label: Mapped[str] = mapped_column(Text, nullable=False)


class CategoryAttribute(Base):
    """Which attributes a category uses, and how (required, filterable, variant-defining)."""

    __tablename__ = "category_attributes"
    __table_args__ = (Index("ix_category_attributes_attribute_id", "attribute_id"),)

    category_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("categories.id", ondelete="CASCADE"), primary_key=True
    )
    attribute_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("attributes.id", ondelete="RESTRICT"), primary_key=True
    )
    is_required: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    is_filterable: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    is_variant_defining: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")


class Brand(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "brands"
    __table_args__ = (CheckConstraint(f"slug ~ '{SLUG_PATTERN}'", name="slug_format"),)

    slug: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    name: Mapped[str] = mapped_column(Text, unique=True, nullable=False)


class Product(UUIDPrimaryKey, Timestamps, Base):
    """The shared product page many sellers attach offers to (blueprint D.5, G.4).

    Products are archived or merged, never deleted. A merged product points at
    its survivor so old links keep working.
    """

    __tablename__ = "products"
    __table_args__ = (
        in_check("status", ProductStatus),
        CheckConstraint(f"slug ~ '{SLUG_PATTERN}'", name="slug_format"),
        CheckConstraint(
            "(status = 'merged') = (merged_into_id is not null)", name="merged_has_survivor"
        ),
        CheckConstraint(
            "merged_into_id is null or merged_into_id <> id", name="not_merged_into_self"
        ),
        Index("ix_products_category_id", "category_id"),
        Index("ix_products_brand_id", "brand_id"),
        Index("ix_products_status", "status"),
        # A shop's own listing (D-114) is never a suggestion for the shared
        # catalogue as well.
        CheckConstraint(
            "owner_seller_id is null or proposed_by_seller_id is null",
            name="listing_is_not_a_proposal",
        ),
        # The same suggestion sent twice arrives once (D-128), as an order
        # does (D.10). Scoped to the shop that sent it.
        CheckConstraint(
            "proposal_key is null or proposed_by_seller_id is not null",
            name="proposal_key_of_a_proposal",
        ),
        Index(
            "uq_products_proposal_key",
            "proposed_by_seller_id",
            "proposal_key",
            unique=True,
            postgresql_where=text("proposal_key is not null"),
        ),
        # A shop's own product, sent twice, arrives once (D-147).
        CheckConstraint(
            "listing_key is null or owner_seller_id is not null", name="listing_key_of_a_listing"
        ),
        Index(
            "uq_products_listing_key",
            "owner_seller_id",
            "listing_key",
            unique=True,
            postgresql_where=text("listing_key is not null"),
        ),
        # Sizes and colours (D-209): a shop's own product alone.
        CheckConstraint(
            "choices is null or owner_seller_id is not null", name="choices_of_a_shops_own"
        ),
        # What it is sold by (D-215): likewise.
        in_check("unit", Unit),
        CheckConstraint(
            "unit = 'piece' or owner_seller_id is not null", name="unit_of_a_shops_own"
        ),
        Index(
            "ix_products_owner_seller_id",
            "owner_seller_id",
            postgresql_where=text("owner_seller_id is not null"),
        ),
    )

    category_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("categories.id", ondelete="RESTRICT"), nullable=False
    )
    brand_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT")
    )
    model: Mapped[str | None] = mapped_column(Text)
    slug: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    # Empty means the shared catalogue, owned by MarkX. Set, it is one shop's
    # own listing (D-114): anything legal the shop sells, with its own photos
    # and its single offer, ordered like any other offer.
    owner_seller_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="RESTRICT")
    )
    # The shop says it is handmade (a shop's own listing only, D-114).
    handmade: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    proposed_by_seller_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="RESTRICT")
    )
    # Empty: sent before D-128, or by a page that was open then.
    proposal_key: Mapped[str | None] = mapped_column(Text)
    # The same for a shop's own product; empty for one made before D-147.
    listing_key: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="draft")
    merged_into_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="RESTRICT")
    )
    # Values of the category's non-variant attributes: {"screen_inches": 6.7}.
    specs: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    # What the choices of a shop's own product differ in (D-209): [{"kind": "size"}]; null: it has one
    # version. The choices themselves are its variants with a `choice`.
    choices: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB(none_as_null=True))
    # By the piece, or by the kilo and so on (D-215, `catalog/units.py`).
    unit: Mapped[str] = mapped_column(Text, nullable=False, server_default="piece")
    # Since when by this one, where the shop said another before.
    unit_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(Text)
    # When staff archived a shop's own listing (D-137); one that its shop ended has none.
    archived_by_staff_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )


class ProductTranslation(Base):
    __tablename__ = "product_translations"
    __table_args__ = (
        in_check("language", LANGUAGES),
        CheckConstraint("length(btrim(name)) > 0", name="name_present"),
    )

    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE"), primary_key=True
    )
    language: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default="")


class ProductVariant(UUIDPrimaryKey, CreatedAt, Base):
    """A specific version, such as 128 GB in black. Offers attach here (D.6)."""

    __tablename__ = "product_variants"
    __table_args__ = (
        # A variant is unique per product and attribute set. attribute_key is the
        # canonical text of attribute_values, built by the service.
        UniqueConstraint("product_id", "attribute_key"),
    )

    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="RESTRICT"), nullable=False
    )
    # Option codes of the variant-defining attributes: {"storage": "128gb"}.
    attribute_values: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default="{}"
    )
    attribute_key: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    model_code: Mapped[str | None] = mapped_column(Text)
    position: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    # One size or colour of a shop's own product (D-209), a word for each of `products.choices`.
    choice: Mapped[list[str] | None] = mapped_column(JSONB(none_as_null=True))


class ProductImage(UUIDPrimaryKey, CreatedAt, Base):
    """A product picture (blueprint F.6, D.5; D-062). The upload is cleaned
    and kept privately as `source_key`; the worker renders it to WebP in two
    sizes under `file_key` in public storage and marks it `ready`."""

    __tablename__ = "product_images"
    __table_args__ = (
        in_check("kind", ImageKind),
        in_check("status", ImageStatus),
        # A "real photo" always names the seller who took it.
        CheckConstraint(
            "(kind = 'seller_real_photo') = (seller_id is not null)", name="real_photo_has_seller"
        ),
        CheckConstraint("width > 0 and height > 0", name="dimensions_positive"),
        CheckConstraint(
            "status <> 'ready' or (processed_at is not null and thumb_bytes > 0 "
            "and main_bytes > 0)",
            name="ready_has_renditions",
        ),
        CheckConstraint(
            "(status = 'removed') = (removed_at is not null and removed_reason is not null)",
            name="removed_has_reason",
        ),
        Index("ix_product_images_product_position", "product_id", "position"),
    )

    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="RESTRICT"), nullable=False
    )
    seller_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="RESTRICT")
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False, server_default="catalogue")
    # Storage key without size suffix; the pipeline writes two fixed sizes.
    file_key: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="processing")
    # The colour that it shows, of a product in several colours (D-209).
    colour: Mapped[str | None] = mapped_column(Text)
    # The cleaned upload, in private storage; never served.
    source_key: Mapped[str | None] = mapped_column(Text, unique=True)
    uploaded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    thumb_bytes: Mapped[int | None] = mapped_column(Integer)
    main_bytes: Mapped[int | None] = mapped_column(Integer)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_reason: Mapped[str | None] = mapped_column(Text)
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    removed_reason: Mapped[str | None] = mapped_column(Text)
    removed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    # When the worker took its two public copies out of the public store (D-137);
    # empty while they are there. The private original stays.
    public_copies_removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProductAlias(UUIDPrimaryKey, CreatedAt, Base):
    """Search synonyms and local nicknames for one product (blueprint D.5)."""

    __tablename__ = "product_aliases"
    __table_args__ = (
        in_check("script", ("ethiopic", "latin")),
        UniqueConstraint("product_id", "normalized"),
    )

    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE"), nullable=False
    )
    alias: Mapped[str] = mapped_column(Text, nullable=False)
    normalized: Mapped[str] = mapped_column(Text, nullable=False)
    script: Mapped[str] = mapped_column(Text, nullable=False)


class RestrictedTerm(UUIDPrimaryKey, CreatedAt, Base):
    """The restricted-goods filter (requirement AD-03)."""

    __tablename__ = "restricted_terms"

    term: Mapped[str] = mapped_column(Text, nullable=False)
    normalized: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False, server_default="")


class ProductRequest(UUIDPrimaryKey, CreatedAt, Base):
    """ "Request this product", offered when a search finds nothing (blueprint D.5)."""

    __tablename__ = "product_requests"
    __table_args__ = (
        in_check("status", ("open", "added", "dismissed")),
        CheckConstraint(
            f"contact_phone is null or contact_phone ~ '{PHONE_PATTERN}'",
            name="contact_phone_format",
        ),
        CheckConstraint("length(btrim(query)) > 0", name="query_present"),
        # Staff's answer (D-140).
        in_check("answer", ("added", "not_yet", "called")),
        CheckConstraint("(answer is null) = (answered_at is null)", name="answer_and_when"),
        CheckConstraint("(answer is null) = (status = 'open')", name="answered_is_not_open"),
        CheckConstraint(
            "(called_at is null) = (called_by_user_id is null)", name="called_by_and_when"
        ),
        CheckConstraint(
            "(not_yet_called_at is null) = (not_yet_called_by_user_id is null)",
            name="not_yet_called_by_and_when",
        ),
        Index("ix_product_requests_wish", "wish"),
        Index("ix_product_requests_answered_at", "answered_at"),
    )

    query: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    contact_phone: Mapped[str | None] = mapped_column(Text)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="open")
    # The words as they are compared: the same is the same wish (D-140,
    # `search.requests.wish_of`). Empty until somebody looks, for a row from before.
    wish: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    # A keyed hash of who asked, for counting people.
    asker_hash: Mapped[bytes | None] = mapped_column(LargeBinary)
    answer: Mapped[str | None] = mapped_column(Text)
    answer_note: Mapped[str | None] = mapped_column(Text)
    answer_product_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="RESTRICT")
    )
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    answered_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    # When "not yet" was said, once "MarkX has it now" took its place (D-145): the days
    # after which the number goes are counted from the first answer.
    not_yet_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    called_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    called_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    # The call about "not yet", once "MarkX has it now" took its place (D-150): whoever only
    # left a number is to be called again, so `called_at` is empty until that is done.
    not_yet_called_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    not_yet_called_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    # When the number was taken off, some time after the answer.
    number_removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProductWish(UUIDPrimaryKey, CreatedAt, Base):
    """What buyers look for, as shops may read it (D-140): the words staff chose for
    one `wish`. How many asked is counted when it is read."""

    __tablename__ = "product_wishes"
    __table_args__ = (CheckConstraint("length(btrim(words)) > 0", name="words_present"),)

    wish: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    words: Mapped[str] = mapped_column(Text, nullable=False)
    released_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    released_by_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

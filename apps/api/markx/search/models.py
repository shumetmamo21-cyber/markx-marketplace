from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column

from markx.core.db import Base, CreatedAt, UUIDPrimaryKey, in_check
from markx.search.words import WHAT
from markx.sellers.models import SLUG_PATTERN


class SearchDocument(Base):
    """One search document per product (blueprint F.7). Results are products,
    never duplicate listings.

    Everything here is derived from the catalogue and the live offers, and can
    be rebuilt at any time.
    """

    __tablename__ = "search_documents"
    __table_args__ = (
        CheckConstraint("offer_count >= 0", name="offer_count_non_negative"),
        Index("ix_search_documents_tsv", "tsv", postgresql_using="gin"),
        Index(
            "ix_search_documents_trigram",
            "search_text",
            postgresql_using="gin",
            postgresql_ops={"search_text": "gin_trgm_ops"},
        ),
        Index("ix_search_documents_skeleton_keys", "skeleton_keys", postgresql_using="gin"),
        Index("ix_search_documents_facets", "facets", postgresql_using="gin"),
        Index(
            "ix_search_documents_category_path",
            "category_path",
            postgresql_ops={"category_path": "text_pattern_ops"},
        ),
        Index("ix_search_documents_brand_id", "brand_id"),
        Index("ix_search_documents_min_price", "min_price_santim"),
        Index("ix_search_documents_kinds", "kinds", postgresql_using="gin"),
        # The oldest first, each night (D-193).
        Index("ix_search_documents_updated_at", "updated_at"),
        # A search without words, and the home page, begin with these (D-193).
        Index(
            "ix_search_documents_popular",
            text("in_stock desc"),
            text("popularity desc"),
            text("seller_count desc"),
        ),
    )

    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE"), primary_key=True
    )
    # Normalised names, brand, model and aliases in every language.
    search_text: Mapped[str] = mapped_column(Text, nullable=False)
    tsv: Mapped[Any] = mapped_column(TSVECTOR, nullable=False)
    skeleton_keys: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default="{}"
    )
    # What it is, by its name or else by its category: codes of `words.py`, with every broader
    # one. None: its name says something that the list does not know (D-169).
    kinds: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    # `service.FORM` of the version that wrote it.
    form: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    category_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    category_path: Mapped[str] = mapped_column(Text, nullable=False)
    brand_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    # Filter values: {"condition": ["new"], "storage": ["128gb", "256gb"]}.
    facets: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    min_price_santim: Mapped[int | None] = mapped_column(BigInteger)
    offer_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    seller_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    in_stock: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    best_seller_level: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    freshest_price_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    popularity: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class SearchQuery(UUIDPrimaryKey, CreatedAt, Base):
    """Every query with its result count (blueprint D.8). Feeds the zero-result report."""

    __tablename__ = "search_queries"
    __table_args__ = (
        in_check("script", ("ethiopic", "latin")),
        Index(
            "ix_search_queries_zero_results",
            "created_at",
            postgresql_where=text("result_count = 0"),
        ),
    )

    query: Mapped[str] = mapped_column(Text, nullable=False)
    normalized: Mapped[str] = mapped_column(Text, nullable=False)
    script: Mapped[str] = mapped_column(Text, nullable=False)
    result_count: Mapped[int] = mapped_column(Integer, nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class SearchSynonym(UUIDPrimaryKey, CreatedAt, Base):
    """A staff-tuned synonym: searching the term also searches its expansion (AD-07)."""

    __tablename__ = "search_synonyms"
    __table_args__ = (
        CheckConstraint("term_normalized <> expansion_normalized", name="not_self_synonym"),
    )

    term: Mapped[str] = mapped_column(Text, nullable=False)
    term_normalized: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    expansion: Mapped[str] = mapped_column(Text, nullable=False)
    expansion_normalized: Mapped[str] = mapped_column(Text, nullable=False)


class SearchWords(CreatedAt, Base):
    """What MarkX's staff wrote about one meaning (D-169): it takes the place of the line of
    `words.tsv` with the same code, or is a new one. Switched off, its words mean nothing."""

    __tablename__ = "search_words"
    __table_args__ = (
        CheckConstraint(f"code ~ '{SLUG_PATTERN}'", name="code_format"),
        in_check("what", WHAT),
        CheckConstraint("not (code = any(broader))", name="not_broader_than_itself"),
        CheckConstraint(
            "cardinality(english) + cardinality(amharic) + cardinality(latin) between 1 and 200",
            name="has_words",
        ),
    )

    code: Mapped[str] = mapped_column(Text, primary_key=True)
    what: Mapped[str] = mapped_column(Text, nullable=False)
    # The slug of the category where such goods stand, for what is near.
    category: Mapped[str | None] = mapped_column(Text)
    broader: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")
    english: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")
    amharic: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")
    latin: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class SearchShopWord(Base):
    """A word that some product's name, brand or category has (D-169), and what it sounds like.
    Derived; a word whose last product is gone stays, and finds nothing."""

    __tablename__ = "search_shop_words"
    __table_args__ = (Index("ix_search_shop_words_near", "near", postgresql_using="gin"),)

    word: Mapped[str] = mapped_column(Text, primary_key=True)
    near: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)

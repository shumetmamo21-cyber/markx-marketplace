"""A shop's own posts from Telegram become its goods (D-210).

* `brought_messages`: what reached the bot, until the worker has put it together.
* `brought_for`: for which shop, where somebody is in the team of several.
* `brought_posts`, `brought_photos`: the drafts.
* `brought_channels`: whose posts a shop brings; two shops with the same channel wait for staff.
* `brought_terms`: what a shop says once for all its posts.

Everything that is there stays as it is.

Revision ID: 0084
Revises: 0083
Create Date: 2027-01-26 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0084"
down_revision: str | None = "0083"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "brought_messages",
        sa.Column("telegram_id", sa.BigInteger(), nullable=False),
        sa.Column("message_id", sa.BigInteger(), nullable=False),
        sa.Column("album", sa.Text(), nullable=True),
        sa.Column("channel_id", sa.BigInteger(), nullable=True),
        sa.Column("channel_title", sa.Text(), nullable=True),
        sa.Column("channel_name", sa.Text(), nullable=True),
        sa.Column("channel_message_id", sa.BigInteger(), nullable=True),
        sa.Column("words", sa.Text(), nullable=True),
        sa.Column("file_id", sa.Text(), nullable=True),
        sa.Column("file_ref", sa.Text(), nullable=True),
        sa.Column("file_bytes", sa.BigInteger(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_brought_messages")),
        sa.UniqueConstraint("telegram_id", "message_id", name="uq_brought_messages_message"),
    )
    op.create_index(
        "ix_brought_messages_telegram_id_created_at",
        "brought_messages",
        ["telegram_id", "created_at"],
        unique=False,
    )
    op.create_table(
        "brought_channels",
        sa.Column("channel_id", sa.BigInteger(), nullable=False),
        sa.Column("seller_id", sa.UUID(), nullable=False),
        sa.Column("title", sa.Text(), server_default="", nullable=False),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column("state", sa.Text(), server_default="open", nullable=False),
        sa.Column("held_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "state in ('open', 'held', 'allowed', 'refused')",
            name=op.f("ck_brought_channels_state_allowed"),
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"],
            ["users.id"],
            name=op.f("fk_brought_channels_decided_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["seller_id"],
            ["sellers.id"],
            name=op.f("fk_brought_channels_seller_id_sellers"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_brought_channels")),
        sa.UniqueConstraint("channel_id", "seller_id", name="uq_brought_channels_channel_seller"),
    )
    op.create_index(
        "ix_brought_channels_seller_id", "brought_channels", ["seller_id"], unique=False
    )
    op.create_table(
        "brought_for",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("seller_id", sa.UUID(), nullable=True),
        sa.Column(
            "at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["seller_id"],
            ["sellers.id"],
            name=op.f("fk_brought_for_seller_id_sellers"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_brought_for_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_brought_for")),
    )
    op.create_table(
        "brought_terms",
        sa.Column("seller_id", sa.UUID(), nullable=False),
        sa.Column("own_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("own_by", sa.UUID(), nullable=True),
        sa.Column(
            "for_all", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["own_by"],
            ["users.id"],
            name=op.f("fk_brought_terms_own_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["seller_id"],
            ["sellers.id"],
            name=op.f("fk_brought_terms_seller_id_sellers"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("seller_id", name=op.f("pk_brought_terms")),
    )
    op.create_table(
        "brought_posts",
        sa.Column("seller_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=True),
        sa.Column("state", sa.Text(), server_default="draft", nullable=False),
        sa.Column("channel_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "message_ids", postgresql.ARRAY(sa.BigInteger()), server_default="{}", nullable=False
        ),
        sa.Column("file_refs", postgresql.ARRAY(sa.Text()), server_default="{}", nullable=False),
        sa.Column("album", sa.Text(), nullable=True),
        sa.Column("words", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "read", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False
        ),
        sa.Column(
            "said", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False
        ),
        sa.Column("problem", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "touched_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("wanted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("product_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(state = 'listed') = (product_id is not null)",
            name=op.f("ck_brought_posts_listed_has_product"),
        ),
        sa.CheckConstraint(
            "state in ('draft', 'wanted', 'listed')", name=op.f("ck_brought_posts_state_allowed")
        ),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["products.id"],
            name=op.f("fk_brought_posts_product_id_products"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["seller_id"],
            ["sellers.id"],
            name=op.f("fk_brought_posts_seller_id_sellers"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_brought_posts_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_brought_posts")),
    )
    op.create_index("ix_brought_posts_product_id", "brought_posts", ["product_id"], unique=False)
    op.create_index(
        "ix_brought_posts_seller_id_state",
        "brought_posts",
        ["seller_id", "state", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_brought_posts_wanted",
        "brought_posts",
        ["wanted_at"],
        unique=False,
        postgresql_where=sa.text("state = 'wanted'"),
    )
    op.create_table(
        "brought_photos",
        sa.Column("post_id", sa.UUID(), nullable=False),
        sa.Column("position", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("file_id", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), server_default="waiting", nullable=False),
        sa.Column("tries", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column(
            "due_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("file_key", sa.Text(), nullable=True),
        sa.Column("small_key", sa.Text(), nullable=True),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("colour", sa.Text(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(state = 'ready') = (file_key is not null)",
            name=op.f("ck_brought_photos_ready_has_file"),
        ),
        sa.CheckConstraint(
            "state in ('waiting', 'ready', 'failed')", name=op.f("ck_brought_photos_state_allowed")
        ),
        sa.ForeignKeyConstraint(
            ["post_id"],
            ["brought_posts.id"],
            name=op.f("fk_brought_photos_post_id_brought_posts"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_brought_photos")),
        sa.UniqueConstraint("file_key", name=op.f("uq_brought_photos_file_key")),
        sa.UniqueConstraint("small_key", name=op.f("uq_brought_photos_small_key")),
    )
    op.create_index(
        "ix_brought_photos_due",
        "brought_photos",
        ["due_at"],
        unique=False,
        postgresql_where=sa.text("state = 'waiting'"),
    )
    op.create_index(
        "ix_brought_photos_post_id", "brought_photos", ["post_id", "position"], unique=False
    )
    for table in ("messages", "for", "posts", "photos", "channels", "terms"):
        op.execute(f"revoke all on brought_{table} from markx_readonly")


def downgrade() -> None:
    # Migrations are forward-only (blueprint F.3). A mistake is corrected by a
    # new migration, never by rolling the schema back.
    raise NotImplementedError("migrations are forward-only")

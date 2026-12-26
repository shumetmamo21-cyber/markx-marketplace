"""D-167: a buyer without an account keeps the order.

`kept_orders`: the Telegram account and the email address where a guest keeps one order.
`kept_order_news`: the delivery record of each message to them. `order_email_refusals`: a keyed hash
of an address at which somebody said "This is not mine". An email that is news of an order
may belong to nobody's account. Nothing that is there changes.

The role for analysis reads neither the Telegram account nor the address (D-133).

Revision ID: 0061
Revises: 0060
Create Date: 2027-01-03 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0061"
down_revision: str | None = "0060"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

READABLE = (
    "id, order_id, channel, language, corrected_at, stopped_at, stop_reason, forgotten_at, "
    "created_at"
)


def _moment(name: str, *, nullable: bool = True) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "kept_orders",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("order_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("channel", sa.Text(), nullable=False),
        sa.Column("telegram_id", sa.BigInteger(), nullable=True),
        sa.Column("email", sa.Text(), nullable=True),
        sa.Column("email_ref", sa.LargeBinary(), nullable=True),
        sa.Column("language", sa.Text(), nullable=False),
        _moment("corrected_at"),
        _moment("stopped_at"),
        sa.Column("stop_reason", sa.Text(), nullable=True),
        _moment("forgotten_at"),
        _moment("created_at", nullable=False),
        sa.CheckConstraint(
            "channel in ('telegram', 'email')", name=op.f("ck_kept_orders_channel_allowed")
        ),
        sa.CheckConstraint(
            "stop_reason in ('stopped', 'not_mine')", name=op.f("ck_kept_orders_stop_reason_allowed")
        ),
        sa.CheckConstraint(
            "language in ('am', 'en')", name=op.f("ck_kept_orders_language_allowed")
        ),
        sa.CheckConstraint(
            "(telegram_id is not null) = (channel = 'telegram' and forgotten_at is null)",
            name=op.f("ck_kept_orders_telegram_while_kept"),
        ),
        sa.CheckConstraint(
            "(email is not null) = (channel = 'email' and forgotten_at is null)"
            " and (email is null) = (email_ref is null)",
            name=op.f("ck_kept_orders_email_while_kept"),
        ),
        sa.CheckConstraint(
            "email_ref is null or octet_length(email_ref) = 32",
            name=op.f("ck_kept_orders_email_ref_length"),
        ),
        sa.CheckConstraint(
            "(stopped_at is null) = (stop_reason is null)",
            name=op.f("ck_kept_orders_stop_has_a_reason"),
        ),
        sa.ForeignKeyConstraint(
            ["order_id"], ["orders.id"], name=op.f("fk_kept_orders_order_id_orders"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kept_orders")),
        sa.UniqueConstraint("order_id", "channel", name=op.f("uq_kept_orders_order_id_channel")),
    )  # fmt: skip
    for column in ("telegram_id", "email", "email_ref"):
        op.create_index(
            f"ix_kept_orders_{column}", "kept_orders", [column],
            postgresql_where=sa.text(f"{column} is not null"),
        )  # fmt: skip
    op.create_table(
        "kept_order_news",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("kept_order_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("template", sa.Text(), nullable=False),
        sa.Column("seller_order_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("status", sa.Text(), server_default="pending", nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        _moment("created_at", nullable=False),
        _moment("updated_at", nullable=False),
        sa.CheckConstraint(
            "status in ('pending', 'sending', 'accepted', 'skipped', 'failed', 'unknown')",
            name=op.f("ck_kept_order_news_status_allowed"),
        ),
        sa.CheckConstraint(
            "reason is null or length(reason) <= 64", name=op.f("ck_kept_order_news_reason_length")
        ),
        sa.CheckConstraint("attempts >= 0", name=op.f("ck_kept_order_news_attempts_non_negative")),
        sa.ForeignKeyConstraint(
            ["kept_order_id"], ["kept_orders.id"],
            name=op.f("fk_kept_order_news_kept_order_id_kept_orders"), ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["seller_order_id"], ["seller_orders.id"],
            name=op.f("fk_kept_order_news_seller_order_id_seller_orders"), ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kept_order_news")),
    )  # fmt: skip
    op.create_index("ix_kept_order_news_kept", "kept_order_news", ["kept_order_id", "created_at"])
    op.create_index("ix_kept_order_news_updated", "kept_order_news", ["updated_at"])

    op.create_table(
        "order_email_refusals",
        sa.Column("email_ref", sa.LargeBinary(), nullable=False),
        _moment("refused_at", nullable=False),
        sa.CheckConstraint(
            "octet_length(email_ref) = 32", name=op.f("ck_order_email_refusals_email_ref_length")
        ),
        sa.PrimaryKeyConstraint("email_ref", name=op.f("pk_order_email_refusals")),
    )

    name = op.f("ck_email_messages_a_test_has_no_account")
    op.drop_constraint(name, "email_messages", type_="check")
    op.create_check_constraint(
        name, "email_messages",
        "case purpose when 'test' then user_id is null when 'order' then true"
        " else user_id is not null end",
    )  # fmt: skip
    op.execute("revoke all on order_email_refusals from markx_readonly")
    op.execute("revoke all on kept_orders from markx_readonly")
    op.execute(f"grant select ({READABLE}) on kept_orders to markx_readonly")


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")

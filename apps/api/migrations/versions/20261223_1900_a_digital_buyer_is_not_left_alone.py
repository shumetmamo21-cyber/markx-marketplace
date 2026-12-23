"""D-132: the buyer of a digital product is not left alone.

* `seller_buyer_payment_accounts`: where a shop's buyers pay it for a digital
  product, written by the shop's owner. A change adds a row; the old one stays,
  marked `replaced`, because orders point at it. Hidden from the read-only
  role, like the payout accounts.
* `digital_payments`: for each accepted digital part, what its buyer was told,
  and whether the buyer asked MarkX for help.
* `payment_claims`: every "I have paid" and the shop's answer to it.

Only new, empty tables: no existing row is touched and nothing is deleted.

Revision ID: 0039
Revises: 0038
Create Date: 2026-12-23 19:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0039"
down_revision: str | None = "0038"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "seller_buyer_payment_accounts",
        sa.Column("seller_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("bank_name", sa.Text(), nullable=True),
        sa.Column("account_name", sa.Text(), nullable=False),
        sa.Column("account_number_encrypted", sa.LargeBinary(), nullable=False),
        sa.Column("account_last4", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="active", nullable=False),
        sa.Column("created_by_user_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(kind = 'bank') = (bank_name is not null)",
            name=op.f("ck_seller_buyer_payment_accounts_bank_has_its_name"),
        ),
        sa.CheckConstraint(
            "kind in ('telebirr', 'bank')",
            name=op.f("ck_seller_buyer_payment_accounts_kind_allowed"),
        ),
        sa.CheckConstraint(
            "status in ('active', 'replaced')",
            name=op.f("ck_seller_buyer_payment_accounts_status_allowed"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("fk_seller_buyer_payment_accounts_created_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["seller_id"],
            ["sellers.id"],
            name=op.f("fk_seller_buyer_payment_accounts_seller_id_sellers"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_seller_buyer_payment_accounts")),
    )
    op.create_index(
        "uq_seller_buyer_payment_accounts_one_active",
        "seller_buyer_payment_accounts",
        ["seller_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_table(
        "digital_payments",
        sa.Column("seller_order_id", sa.UUID(), nullable=False),
        sa.Column("account_id", sa.UUID(), nullable=True),
        sa.Column("problem_reported_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("problem_text", sa.Text(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(problem_reported_at is null) = (problem_text is null)",
            name=op.f("ck_digital_payments_problem_and_its_words"),
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["seller_buyer_payment_accounts.id"],
            name=op.f("fk_digital_payments_account_id_seller_buyer_payment_accounts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["seller_order_id"],
            ["seller_orders.id"],
            name=op.f("fk_digital_payments_seller_order_id_seller_orders"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("seller_order_id", name=op.f("pk_digital_payments")),
    )
    op.create_index(
        "ix_digital_payments_problem",
        "digital_payments",
        ["problem_reported_at"],
        unique=False,
        postgresql_where=sa.text("problem_reported_at is not null"),
    )
    op.create_table(
        "payment_claims",
        sa.Column("seller_order_id", sa.UUID(), nullable=False),
        sa.Column("method", sa.Text(), nullable=False),
        sa.Column("reference", sa.Text(), nullable=False),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("answer", sa.Text(), nullable=True),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("answered_by_user_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.CheckConstraint(
            "answer in ('not_received')", name=op.f("ck_payment_claims_answer_allowed")
        ),
        sa.CheckConstraint("method <> 'cash'", name=op.f("ck_payment_claims_not_cash")),
        sa.CheckConstraint(
            "method in ('cash', 'telebirr', 'bank_transfer', 'ethqr')",
            name=op.f("ck_payment_claims_method_allowed"),
        ),
        sa.CheckConstraint(
            "(answer is null) = (answered_at is null) and (answer is null) = (answered_by_user_id is null)",
            name=op.f("ck_payment_claims_answer_fields_together"),
        ),
        sa.ForeignKeyConstraint(
            ["answered_by_user_id"],
            ["users.id"],
            name=op.f("fk_payment_claims_answered_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["seller_order_id"],
            ["digital_payments.seller_order_id"],
            name=op.f("fk_payment_claims_seller_order_id_digital_payments"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payment_claims")),
    )
    op.create_index(
        "ix_payment_claims_seller_order",
        "payment_claims",
        ["seller_order_id", "claimed_at"],
        unique=False,
    )
    # Where money goes, and the buyers' own words and references: not for
    # analysis, like the payout accounts.
    for table in ("seller_buyer_payment_accounts", "digital_payments", "payment_claims"):
        op.execute(f"revoke all on {table} from markx_readonly")


def downgrade() -> None:
    # Migrations are forward-only (blueprint F.3). A mistake is corrected by a
    # new migration, never by rolling the schema back.
    raise NotImplementedError("migrations are forward-only")

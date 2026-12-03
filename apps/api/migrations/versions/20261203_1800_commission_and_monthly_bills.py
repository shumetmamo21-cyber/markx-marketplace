"""MarkX's fee, billed monthly (D-116, the founder's request of 3 December
2026, part 4; it replaces "zero fees in the first year" of D-088).

* **The founder's rule**: 3% of every completed sale, in every category,
  digital items included, at most ETB 1,500 per shop's part of an order
  (the cap is PROVISIONAL, P-116-1). One `commission_rules` row, the default
  for direct orders, in force from this migration on; added only if no
  default direct rule exists. Lines placed before keep the rate they were
  placed with (D-042), so no past order changes.
* `commission_rules` becomes append-only: a rule is never changed or
  deleted; a newer version replaces it (D.19, D-088 item 2).
* `fee_charges` gets why and by whom a fee was reversed (D-088 item 4).
* `sellers.bill_paused_at`: new orders paused while a bill is overdue.
* `seller_bills` and `seller_bill_lines`: one bill per shop and month, its
  lines never change (append-only), and its amounts never change once made.

No data is changed or deleted.

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-03 18:00:00+00:00
"""

import os
import time
import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The founder's rule (D-116): 3% (300 basis points), capped per shop's part.
# It applies to every shop: K.2's founding-seller exemption is not applied
# (PROVISIONAL P-116-8; question F-34).
FOUNDERS_RATE_BPS = 300
# PROVISIONAL P-116-1: ETB 1,500, in santim.
FOUNDERS_CAP_SANTIM = 150_000


def _uuid7() -> uuid.UUID:
    """A time-ordered id, as `markx.core.ids.uuid7` makes (RFC 9562, v7)."""
    millis = time.time_ns() // 1_000_000
    value = (millis & ((1 << 48) - 1)) << 80
    value |= int.from_bytes(os.urandom(10), "big") & ((1 << 80) - 1)
    value = (value & ~(0xF << 76)) | (0x7 << 76)  # version 7
    value = (value & ~(0x3 << 62)) | (0x2 << 62)  # the RFC's variant
    return uuid.UUID(int=value)


def add_founders_rule(connection: sa.Connection) -> bool:
    """The founder's default rule for direct orders, from now on, unless a
    default direct rule exists already. Returns whether it was added."""
    exists = connection.execute(
        sa.text(
            "select 1 from commission_rules where scope = 'default' and payment_kind = 'direct'"
        )
    ).first()
    if exists is not None:
        return False
    connection.execute(
        sa.text(
            "insert into commission_rules (id, scope, payment_kind, rate_bps, cap_santim, "
            "valid_from) values (:id, 'default', 'direct', :rate, :cap, now())"
        ),
        {"id": _uuid7(), "rate": FOUNDERS_RATE_BPS, "cap": FOUNDERS_CAP_SANTIM},
    )
    return True


def upgrade() -> None:
    # A rule is never changed or deleted: a newer version replaces it.
    op.execute(
        """
        create trigger trg_commission_rules_append_only
        before update or delete on commission_rules
        for each row execute function markx_forbid_change()
        """
    )
    op.execute("revoke update, delete, truncate on commission_rules from markx_app")
    add_founders_rule(op.get_bind())

    op.add_column("fee_charges", sa.Column("reversal_reason", sa.Text(), nullable=True))
    op.add_column("fee_charges", sa.Column("reversal_note", sa.Text(), nullable=True))
    op.add_column("fee_charges", sa.Column("reversed_by_user_id", sa.UUID(), nullable=True))
    op.create_check_constraint(
        op.f("ck_fee_charges_reversal_reason_allowed"),
        "fee_charges",
        "reversal_reason in ('refunded', 'returned')",
    )
    op.create_check_constraint(
        op.f("ck_fee_charges_reversal_has_reason"),
        "fee_charges",
        "(reversed_at is null) = (reversal_reason is null)",
    )
    op.create_check_constraint(
        op.f("ck_fee_charges_reversal_in_ledger"),
        "fee_charges",
        "reversed_at is null or amount_santim = 0 or reversal_ledger_transaction_id is not null",
    )

    op.add_column(
        "sellers", sa.Column("bill_paused_at", sa.DateTime(timezone=True), nullable=True)
    )

    op.create_table(
        "seller_bills",
        sa.Column("seller_id", sa.UUID(), nullable=False),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("status", sa.Text(), server_default="draft", nullable=False),
        sa.Column("sales_santim", sa.BigInteger(), nullable=False),
        sa.Column("fees_santim", sa.BigInteger(), nullable=False),
        sa.Column("reversals_santim", sa.BigInteger(), nullable=False),
        sa.Column("credit_santim", sa.BigInteger(), nullable=False),
        sa.Column("total_santim", sa.BigInteger(), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sent_by_user_id", sa.UUID(), nullable=True),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reminded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("paid_method", sa.Text(), nullable=True),
        sa.Column("paid_reference", sa.Text(), nullable=True),
        sa.Column("paid_by_user_id", sa.UUID(), nullable=True),
        sa.Column("payment_ledger_transaction_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),  # fmt: skip
        sa.CheckConstraint(
            "status in ('draft', 'sent', 'paid')", name=op.f("ck_seller_bills_status_allowed")
        ),
        sa.CheckConstraint(
            "paid_method in ('telebirr', 'bank_transfer')",
            name=op.f("ck_seller_bills_paid_method_allowed"),
        ),
        sa.CheckConstraint(
            "extract(day from month) = 1", name=op.f("ck_seller_bills_month_is_first_day")
        ),
        sa.CheckConstraint(
            "sales_santim >= 0 and fees_santim >= 0 and reversals_santim >= 0 "
            "and credit_santim >= 0",
            name=op.f("ck_seller_bills_parts_non_negative"),
        ),
        sa.CheckConstraint(
            "total_santim = fees_santim - reversals_santim - credit_santim",
            name=op.f("ck_seller_bills_total_adds_up"),
        ),
        sa.CheckConstraint(
            "(status = 'draft') = (sent_at is null) and (sent_at is null) = (due_at is null)",
            name=op.f("ck_seller_bills_sent_has_time_and_due_day"),
        ),
        sa.CheckConstraint(
            "(status = 'paid') = (paid_at is not null and paid_method is not null)",
            name=op.f("ck_seller_bills_paid_has_time_and_method"),
        ),
        sa.CheckConstraint(
            "status <> 'paid' or total_santim > 0",
            name=op.f("ck_seller_bills_paid_only_when_owed"),
        ),
        sa.CheckConstraint(
            "paused_at is null or (sent_at is not null and total_santim > 0)",
            name=op.f("ck_seller_bills_paused_only_when_owed"),
        ),
        sa.ForeignKeyConstraint(
            ["seller_id"], ["sellers.id"], name=op.f("fk_seller_bills_seller_id_sellers"),
            ondelete="RESTRICT",
        ),  # fmt: skip
        sa.ForeignKeyConstraint(
            ["payment_ledger_transaction_id"],
            ["ledger_transactions.id"],
            name=op.f("fk_seller_bills_payment_ledger_transaction_id_ledger_transactions"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_seller_bills")),
        sa.UniqueConstraint("seller_id", "month", name=op.f("uq_seller_bills_seller_id_month")),
    )
    op.create_index("ix_seller_bills_status_due", "seller_bills", ["status", "due_at"])

    op.create_table(
        "seller_bill_lines",
        sa.Column("bill_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("fee_charge_id", sa.UUID(), nullable=True),
        sa.Column("seller_order_id", sa.UUID(), nullable=True),
        sa.Column("from_bill_id", sa.UUID(), nullable=True),
        sa.Column("happened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("item_value_santim", sa.BigInteger(), nullable=False),
        sa.Column("amount_santim", sa.BigInteger(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),  # fmt: skip
        sa.CheckConstraint(
            "kind in ('fee', 'reversal', 'credit')",
            name=op.f("ck_seller_bill_lines_kind_allowed"),
        ),
        sa.CheckConstraint(
            "(kind = 'credit') = (fee_charge_id is null and seller_order_id is null "
            "and from_bill_id is not null)",
            name=op.f("ck_seller_bill_lines_credit_names_its_bill"),
        ),
        sa.CheckConstraint(
            "kind <> 'fee' or amount_santim >= 0", name=op.f("ck_seller_bill_lines_fee_not_negative")
        ),
        sa.CheckConstraint(
            "kind = 'fee' or amount_santim < 0",
            name=op.f("ck_seller_bill_lines_reversal_and_credit_negative"),
        ),
        sa.CheckConstraint(
            "item_value_santim >= 0", name=op.f("ck_seller_bill_lines_item_value_non_negative")
        ),
        sa.ForeignKeyConstraint(
            ["bill_id"], ["seller_bills.id"], name=op.f("fk_seller_bill_lines_bill_id_seller_bills"),
            ondelete="RESTRICT",
        ),  # fmt: skip
        sa.ForeignKeyConstraint(
            ["fee_charge_id"],
            ["fee_charges.id"],
            name=op.f("fk_seller_bill_lines_fee_charge_id_fee_charges"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["seller_order_id"],
            ["seller_orders.id"],
            name=op.f("fk_seller_bill_lines_seller_order_id_seller_orders"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["from_bill_id"],
            ["seller_bills.id"],
            name=op.f("fk_seller_bill_lines_from_bill_id_seller_bills"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_seller_bill_lines")),
    )
    op.create_index(
        "uq_seller_bill_lines_once",
        "seller_bill_lines",
        ["fee_charge_id", "kind"],
        unique=True,
        postgresql_where=sa.text("fee_charge_id is not null"),
    )
    op.create_index(
        "uq_seller_bill_lines_credit_once",
        "seller_bill_lines",
        ["from_bill_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'credit'"),
    )
    op.create_index("ix_seller_bill_lines_bill_id", "seller_bill_lines", ["bill_id"])

    # A bill's lines never change, and a bill is never deleted.
    op.execute(
        """
        create trigger trg_seller_bill_lines_append_only
        before update or delete on seller_bill_lines
        for each row execute function markx_forbid_change()
        """
    )
    op.execute("revoke update, delete, truncate on seller_bill_lines from markx_app")
    op.execute(
        """
        create trigger trg_seller_bills_never_deleted
        before delete on seller_bills
        for each row execute function markx_forbid_change()
        """
    )
    op.execute("revoke delete, truncate on seller_bills from markx_app")
    # A bill's shop, month and amounts are fixed when it is made, and it only
    # moves forward: draft, then sent, then paid (D-116).
    op.execute(
        """
        create function markx_seller_bill_fixed() returns trigger
        language plpgsql as $$
        begin
          if new.seller_id <> old.seller_id or new.month <> old.month
             or new.sales_santim <> old.sales_santim or new.fees_santim <> old.fees_santim
             or new.reversals_santim <> old.reversals_santim
             or new.credit_santim <> old.credit_santim
             or new.total_santim <> old.total_santim then
            raise exception 'a bill''s shop, month and amounts never change'
              using errcode = 'insufficient_privilege';
          end if;
          if (old.status = 'sent' and new.status = 'draft')
             or (old.status = 'draft' and new.status = 'paid')
             or (old.status = 'paid' and new.status <> 'paid') then
            raise exception 'a bill moves only from draft to sent to paid'
              using errcode = 'insufficient_privilege';
          end if;
          return new;
        end
        $$
        """
    )
    op.execute(
        """
        create trigger trg_seller_bills_fixed
        before update on seller_bills
        for each row execute function markx_seller_bill_fixed()
        """
    )


def downgrade() -> None:
    # Migrations are forward-only (blueprint F.3). A mistake is corrected by a
    # new migration, never by rolling the schema back.
    raise NotImplementedError("migrations are forward-only")

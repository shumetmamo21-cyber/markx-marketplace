"""Founding shops' free months (D-117; the founder's decision F-34 of 8
December 2026): every shop approved during MarkX's founding period pays no
fee on sales completed in its first 3 months after approval, then the
normal 3%.

* `commission_rules` gains the scope `founding`: one rule per founding shop,
  0%, with no cap, ending when the shop's free months end. It is never
  chosen when an order is placed (D-042 copies the marketplace's rule onto
  each line, which is what a sale completed after the free months pays); a
  sale completed while it is in force costs nothing. Rules stay append-only.
* `fee_charges.free_rule_id`: the founding rule that made a completed sale
  free. A free sale costs nothing.
* Shops already approved count as founding shops from their approval date
  (`sellers.is_founding`, unused until now). Each one still inside its free
  months gets its founding rule, in force from this migration until the end
  of its free months. A fee already charged and a bill already made are
  never changed: the free months apply to sales completed from now on.

No data is changed or deleted, apart from marking the founding shops.

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-09 12:00:00+00:00
"""

import calendar
import os
import time as clock
import uuid
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta, timezone

import sqlalchemy as sa
from alembic import op

revision: str = "0029"
down_revision: str | None = "0028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The settings' defaults (`billing.founding_period_ends`,
# `billing.founding_free_months`); the settings do not exist before this
# migration, so nobody can have changed them yet.
# PROVISIONAL (P-117-1): the founder's date, 31 March 2027, Addis Ababa time.
FOUNDING_PERIOD_ENDS = date(2027, 3, 31)
FREE_MONTHS = 3  # the founder's decision (F-34)
# Ethiopia keeps one offset all year (`markx.orders.deadlines.ADDIS_ABABA`).
ADDIS_ABABA = timezone(timedelta(hours=3), "EAT")


def _uuid7() -> uuid.UUID:
    """A time-ordered id, as `markx.core.ids.uuid7` makes (RFC 9562, v7)."""
    millis = clock.time_ns() // 1_000_000
    value = (millis & ((1 << 48) - 1)) << 80
    value |= int.from_bytes(os.urandom(10), "big") & ((1 << 80) - 1)
    value = (value & ~(0xF << 76)) | (0x7 << 76)  # version 7
    value = (value & ~(0x3 << 62)) | (0x2 << 62)  # the RFC's variant
    return uuid.UUID(int=value)


def free_until(approved_at: datetime, months: int) -> datetime:
    """The moment a shop's free months end, as `markx.billing.founding`
    counts it: the end of the day, Addis Ababa time, `months` calendar months
    after the approval day; a day the month lacks becomes its last day
    (PROVISIONAL P-117-2)."""
    day = approved_at.astimezone(ADDIS_ABABA).date()
    index = day.month - 1 + months
    year, month = day.year + index // 12, index % 12 + 1
    last_free_day = date(year, month, min(day.day, calendar.monthrange(year, month)[1]))
    return datetime.combine(last_free_day + timedelta(days=1), time.min, ADDIS_ABABA)


def add_founding_months(connection: sa.Connection, now: datetime | None = None) -> int:
    """Every shop approved on or before the founding period's last day is a
    founding shop; one still inside its free months gets its founding rule,
    from now on. Safe to run again. Returns how many rules it added. `now`
    is the database's, unless a test gives another."""
    if now is None:
        now = connection.execute(sa.text("select now()")).scalar_one()
    shops = connection.execute(
        sa.text(
            "select id, verified_at from sellers "
            "where review_state = 'approved' and verified_at is not null order by id"
        )
    ).all()
    added = 0
    for seller_id, approved_at in shops:
        if approved_at.astimezone(ADDIS_ABABA).date() > FOUNDING_PERIOD_ENDS:
            continue
        connection.execute(
            sa.text("update sellers set is_founding = true where id = :id and not is_founding"),
            {"id": seller_id},
        )
        ends = free_until(approved_at, FREE_MONTHS)
        exists = connection.execute(
            sa.text(
                "select 1 from commission_rules where scope = 'founding' and seller_id = :id"
            ),
            {"id": seller_id},
        ).first()
        if ends <= now or exists is not None:
            continue
        connection.execute(
            sa.text(
                "insert into commission_rules (id, scope, payment_kind, seller_id, rate_bps, "
                "cap_santim, valid_from, valid_to) "
                "values (:id, 'founding', 'direct', :seller, 0, null, :start, :end)"
            ),
            {"id": _uuid7(), "seller": seller_id, "start": now, "end": ends},
        )
        added += 1
    return added


def upgrade() -> None:
    # Alembic does not detect changed CHECK constraints; these are written by hand.
    op.drop_constraint(op.f("ck_commission_rules_scope_allowed"), "commission_rules", type_="check")
    op.create_check_constraint(
        op.f("ck_commission_rules_scope_allowed"),
        "commission_rules",
        "scope in ('default', 'category', 'plan', 'seller', 'founding')",
    )
    op.drop_constraint(
        op.f("ck_commission_rules_seller_scope_has_seller"), "commission_rules", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_commission_rules_seller_scope_has_seller"),
        "commission_rules",
        "(scope in ('seller', 'founding')) = (seller_id is not null)",
    )
    op.create_check_constraint(
        op.f("ck_commission_rules_founding_is_free_for_a_time"),
        "commission_rules",
        "scope <> 'founding' or (rate_bps = 0 and cap_santim is null and valid_to is not null)",
    )
    op.create_index(
        "uq_commission_rules_one_founding_per_seller",
        "commission_rules",
        ["seller_id"],
        unique=True,
        postgresql_where=sa.text("scope = 'founding'"),
    )

    op.add_column("fee_charges", sa.Column("free_rule_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        op.f("fk_fee_charges_free_rule_id_commission_rules"),
        "fee_charges",
        "commission_rules",
        ["free_rule_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        op.f("ck_fee_charges_free_costs_nothing"),
        "fee_charges",
        "free_rule_id is null or amount_santim = 0",
    )

    add_founding_months(op.get_bind())


def downgrade() -> None:
    # Migrations are forward-only (blueprint F.3). A mistake is corrected by a
    # new migration, never by rolling the schema back.
    raise NotImplementedError("migrations are forward-only")

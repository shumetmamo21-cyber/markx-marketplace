"""Many buyers behind one address (D-208).

* `orders.browser_hash`: the browser that placed an order without a confirmed number, as a keyed hash.
* `orders.confirmed_phone_hash`: the number that Telegram confirmed for this very order, as a keyed
  hash; `orders.number_confirmed`: whether anybody confirmed the number that stands on it. Empty for
  the orders of before: nobody knows.
* `number_proofs`: a number that somebody confirms in Telegram for an order.
* `people_refused`: who was refused by which rule on which day, by keyed hashes.
* `staff_notices` may be about that. The rule only grows wider.

Revision ID: 0082
Revises: 0081
Create Date: 2027-01-24 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0082"
down_revision: str | None = "0081"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    moment = sa.DateTime(timezone=True)
    op.add_column("orders", sa.Column("browser_hash", sa.LargeBinary()))
    op.add_column("orders", sa.Column("confirmed_phone_hash", sa.LargeBinary()))
    op.add_column("orders", sa.Column("number_confirmed", sa.Boolean()))
    op.create_check_constraint(
        op.f("ck_orders_browser_and_number_hashes"),
        "orders",
        "(browser_hash is null or octet_length(browser_hash) = 32) and"
        " (confirmed_phone_hash is null or"
        " (octet_length(confirmed_phone_hash) = 32 and number_confirmed is true))",
    )
    op.create_index(
        "ix_orders_browser_hash",
        "orders",
        ["browser_hash"],
        postgresql_where=sa.text("browser_hash is not null"),
    )
    op.create_index(
        "ix_orders_confirmed_phone_hash",
        "orders",
        ["confirmed_phone_hash"],
        postgresql_where=sa.text("confirmed_phone_hash is not null"),
    )
    op.create_table(
        "number_proofs",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column("browser_hash", sa.LargeBinary(), nullable=False),
        sa.Column("token_hash", sa.LargeBinary()),
        sa.Column("phone", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("telegram_id", sa.BigInteger()),
        sa.Column("created_at", moment, nullable=False),
        sa.Column("opened_at", moment),
        sa.Column("expires_at", moment, nullable=False),
        sa.Column("confirmed_at", moment),
        sa.CheckConstraint(
            "octet_length(browser_hash) = 32 and (token_hash is null or octet_length(token_hash) = 32)",
            name=op.f("ck_number_proofs_hash_lengths"),
        ),
        sa.CheckConstraint(
            r"phone ~ '^\+251[79][0-9]{8}$'", name=op.f("ck_number_proofs_phone_international_format")
        ),
        sa.CheckConstraint(
            "state in ('asked', 'opened', 'confirmed', 'another_number')",
            name=op.f("ck_number_proofs_state_allowed"),
        ),
        sa.CheckConstraint(
            "(state = 'confirmed') = (confirmed_at is not null)",
            name=op.f("ck_number_proofs_confirmed_has_its_time"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_number_proofs")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_number_proofs_token_hash")),
    )
    op.create_index("ix_number_proofs_browser_hash", "number_proofs", ["browser_hash"])
    op.create_index(
        "ix_number_proofs_telegram_id",
        "number_proofs",
        ["telegram_id"],
        postgresql_where=sa.text("telegram_id is not null"),
    )
    op.create_table(
        "people_refused",
        sa.Column("rule", sa.Text(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("who", sa.LargeBinary(), nullable=False),
        sa.Column("times", sa.Integer(), server_default="1", nullable=False),
        sa.Column("first_at", moment, nullable=False),
        sa.Column("last_at", moment, nullable=False),
        sa.CheckConstraint("octet_length(who) = 32", name=op.f("ck_people_refused_who_length")),
        sa.CheckConstraint("times > 0", name=op.f("ck_people_refused_times_positive")),
        sa.CheckConstraint("length(rule) <= 60", name=op.f("ck_people_refused_rule_length")),
        sa.PrimaryKeyConstraint("day", "rule", "who", name=op.f("pk_people_refused")),
    )
    op.create_index("ix_people_refused_last_at", "people_refused", ["last_at"])
    # Nothing of who somebody is for whoever only reads figures.
    op.execute("revoke all on number_proofs, people_refused from markx_readonly")
    name = "ck_staff_notices_kind_allowed"
    op.execute(f"alter table staff_notices drop constraint {name}")
    op.execute(
        f"alter table staff_notices add constraint {name} check"
        " (kind in ('at_once', 'daily', 'order', 'orders_at_night', 'people_refused')) not valid"
    )
    op.execute(f"alter table staff_notices validate constraint {name}")
    op.create_index(
        "uq_staff_notices_people_refused",
        "staff_notices",
        ["user_id", "day"],
        unique=True,
        postgresql_where=sa.text("kind = 'people_refused'"),
    )


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")

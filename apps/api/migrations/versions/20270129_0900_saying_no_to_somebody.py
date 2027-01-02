"""Saying no to somebody (D-216).

* `hidden_shops`, `hidden_writers`: what one person does not want to see, kept for an account or for a
  browser without one.
* `buyer_refusals`: from whom a shop takes no orders and no questions.
* `sellers.confirmed_number_from_santim`: from which sum on a shop takes only orders with a confirmed phone
  number; 0: for every order; empty, as every shop begins: for none.
* `reports`: a shop reports a buyer, and a person whoever wrote a review or a question.

Three new, empty tables and one new, empty column. The role for analysis reads nothing of the
tables.

Revision ID: 0087
Revises: 0086
Create Date: 2027-01-29 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0087"
down_revision: str | None = "0086"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)
ONE_OWNER = "(user_id is null) <> (browser_hash is null)"
HASH = "browser_hash is null or octet_length(browser_hash) = 32"


def _id_and_time() -> list[sa.Column[object]]:
    return [
        sa.Column("id", UUID, nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
    ]


def _to(table: str, column: str, other: str, ondelete: str = "CASCADE") -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        [column], [f"{other}.id"], name=op.f(f"fk_{table}_{column}_{other}"), ondelete=ondelete
    )


def upgrade() -> None:
    op.create_table(
        "hidden_shops",
        *_id_and_time(),
        sa.Column("user_id", UUID), sa.Column("browser_hash", sa.LargeBinary()),
        sa.Column("seller_id", UUID, nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hidden_shops")),
        sa.CheckConstraint(ONE_OWNER, name=op.f("ck_hidden_shops_one_owner")),
        sa.CheckConstraint(HASH, name=op.f("ck_hidden_shops_browser_hash_length")),
        _to("hidden_shops", "user_id", "users"), _to("hidden_shops", "seller_id", "sellers"),
    )  # fmt: skip
    op.create_index(
        "uq_hidden_shops_user", "hidden_shops", ["user_id", "seller_id"], unique=True,
        postgresql_where=sa.text("user_id is not null"),
    )  # fmt: skip
    op.create_index(
        "uq_hidden_shops_browser", "hidden_shops", ["browser_hash", "seller_id"], unique=True,
        postgresql_where=sa.text("browser_hash is not null"),
    )  # fmt: skip

    op.create_table(
        "hidden_writers",
        *_id_and_time(),
        sa.Column("user_id", UUID), sa.Column("browser_hash", sa.LargeBinary()),
        sa.Column("writer_user_id", UUID), sa.Column("question_id", UUID),
        sa.Column("product_id", UUID, nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hidden_writers")),
        sa.CheckConstraint(ONE_OWNER, name=op.f("ck_hidden_writers_one_owner")),
        sa.CheckConstraint(HASH, name=op.f("ck_hidden_writers_browser_hash_length")),
        sa.CheckConstraint(
            "writer_user_id is null or question_id is null",
            name=op.f("ck_hidden_writers_writer_or_question"),
        ),
        _to("hidden_writers", "user_id", "users"), _to("hidden_writers", "writer_user_id", "users"),
        _to("hidden_writers", "question_id", "product_questions"),
        _to("hidden_writers", "product_id", "products"),
    )  # fmt: skip
    op.create_index(
        "uq_hidden_writers_user", "hidden_writers", ["user_id", "writer_user_id"], unique=True,
        postgresql_where=sa.text("user_id is not null and writer_user_id is not null"),
    )  # fmt: skip
    op.create_index(
        "uq_hidden_writers_browser", "hidden_writers", ["browser_hash", "writer_user_id"], unique=True,
        postgresql_where=sa.text("browser_hash is not null and writer_user_id is not null"),
    )  # fmt: skip
    for name, column in (("user", "user_id"), ("browser", "browser_hash"), ("writer", "writer_user_id")):
        op.create_index(f"ix_hidden_writers_{name}", "hidden_writers", [column])

    op.create_table(
        "buyer_refusals",
        *_id_and_time(),
        sa.Column("seller_id", UUID, nullable=False),
        sa.Column("user_id", UUID), sa.Column("phone_hash", sa.LargeBinary()),
        sa.Column("seller_order_id", UUID), sa.Column("question_id", UUID),
        sa.Column("created_by_user_id", UUID),
        sa.Column("ended_at", sa.DateTime(timezone=True)), sa.Column("ended_by_user_id", UUID),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_buyer_refusals")),
        sa.CheckConstraint(
            "phone_hash is null or octet_length(phone_hash) = 32",
            name=op.f("ck_buyer_refusals_phone_hash_length"),
        ),
        sa.CheckConstraint(
            "user_id is not null or phone_hash is not null", name=op.f("ck_buyer_refusals_somebody")
        ),
        sa.CheckConstraint(
            "(seller_order_id is null) <> (question_id is null)",
            name=op.f("ck_buyer_refusals_an_order_or_a_question"),
        ),
        sa.CheckConstraint(
            "ended_at is not null or ended_by_user_id is null",
            name=op.f("ck_buyer_refusals_ended_by_somebody"),
        ),
        _to("buyer_refusals", "seller_id", "sellers"), _to("buyer_refusals", "user_id", "users"),
        _to("buyer_refusals", "seller_order_id", "seller_orders"),
        _to("buyer_refusals", "question_id", "product_questions"),
        _to("buyer_refusals", "created_by_user_id", "users", "SET NULL"),
        _to("buyer_refusals", "ended_by_user_id", "users", "SET NULL"),
    )  # fmt: skip
    op.create_index(
        "uq_buyer_refusals_user", "buyer_refusals", ["seller_id", "user_id"], unique=True,
        postgresql_where=sa.text("ended_at is null and user_id is not null"),
    )  # fmt: skip
    op.create_index(
        "uq_buyer_refusals_phone", "buyer_refusals", ["seller_id", "phone_hash"], unique=True,
        postgresql_where=sa.text("ended_at is null and user_id is null"),
    )  # fmt: skip
    op.create_index("ix_buyer_refusals_user", "buyer_refusals", ["user_id"])
    op.create_index("ix_buyer_refusals_phone_hash", "buyer_refusals", ["phone_hash"])
    op.create_index("ix_buyer_refusals_seller", "buyer_refusals", ["seller_id", "created_at"])

    for table in ("hidden_shops", "hidden_writers", "buyer_refusals"):
        op.execute(f"revoke all on {table} from markx_readonly")

    op.add_column("sellers", sa.Column("confirmed_number_from_santim", sa.BigInteger()))
    op.create_check_constraint(
        op.f("ck_sellers_confirmed_number_from_range"), "sellers",
        "confirmed_number_from_santim is null or confirmed_number_from_santim >= 0",
    )  # fmt: skip
    # It says something of the shop alone, as its break does.
    op.execute("grant select (confirmed_number_from_santim) on sellers to markx_readonly")
    op.drop_constraint(op.f("ck_reports_target_type_allowed"), "reports", type_="check")
    op.create_check_constraint(
        op.f("ck_reports_target_type_allowed"), "reports",
        "target_type in ('product', 'offer', 'store', 'review', 'question', 'buyer', "
        "'review_writer', 'question_writer')",
    )  # fmt: skip


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")

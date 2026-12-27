"""D-172: a buyer asks a shop before buying, through MarkX.

`product_questions`: one question about one product to one shop, and its answer. A report may be
about one too. All of it only adds.

Revision ID: 0064
Revises: 0063
Create Date: 2027-01-06 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0064"
down_revision: str | None = "0063"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WAITS = "asker_user_id is not null and answer is null and taken_down_at is null"


def _moment(name: str) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.DateTime(timezone=True), nullable=True)


def _of(name: str, table: str, ondelete: str, *, nullable: bool = True) -> tuple[sa.Column, sa.ForeignKeyConstraint]:  # type: ignore[type-arg]  # fmt: skip
    return (
        sa.Column(name, postgresql.UUID(as_uuid=True), nullable=nullable),
        sa.ForeignKeyConstraint(
            [name], [f"{table}.id"],
            name=op.f(f"fk_product_questions_{name}_{table}"), ondelete=ondelete,
        ),
    )  # fmt: skip


def upgrade() -> None:
    op.create_table(
        "product_questions",
        *_of("product_id", "products", "RESTRICT", nullable=False),
        *_of("seller_id", "sellers", "RESTRICT", nullable=False),
        *_of("asker_user_id", "users", "SET NULL"),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("only_for_me", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=True),
        _moment("answered_at"),
        *_of("answered_by_user_id", "users", "SET NULL"),
        _moment("wait_told_at"),
        _moment("taken_down_at"),
        *_of("taken_down_by_user_id", "users", "RESTRICT"),
        sa.Column("taken_down_reason", sa.Text(), nullable=True),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "char_length(btrim(body)) between 1 and 300",
            name=op.f("ck_product_questions_body_length"),
        ),
        sa.CheckConstraint(
            "answer is null or char_length(btrim(answer)) between 1 and 600",
            name=op.f("ck_product_questions_answer_length"),
        ),
        sa.CheckConstraint(
            "(answer is null) = (answered_at is null)",
            name=op.f("ck_product_questions_answered_when_said"),
        ),
        sa.CheckConstraint(
            "taken_down_at is null or char_length(btrim(taken_down_reason)) > 0",
            name=op.f("ck_product_questions_taken_down_with_reason"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_product_questions")),
    )
    op.create_index(
        "ix_product_questions_product", "product_questions", ["product_id", "answered_at"]
    )
    op.create_index("ix_product_questions_seller", "product_questions", ["seller_id", "created_at"])
    op.create_index(
        "ix_product_questions_asker", "product_questions", ["asker_user_id", "created_at"]
    )
    op.create_index(
        "uq_product_questions_asker_key", "product_questions", ["asker_user_id", "idempotency_key"],
        unique=True, postgresql_where=sa.text("asker_user_id is not null"),
    )  # fmt: skip
    op.create_index(
        "uq_product_questions_waiting", "product_questions",
        ["asker_user_id", "product_id", "seller_id"], unique=True, postgresql_where=sa.text(WAITS),
    )  # fmt: skip
    # The figures may count questions, and never read who asked or what somebody wrote. Nor when an
    # answer came: at that moment MarkX wrote to whoever had asked.
    op.execute("revoke all on product_questions from markx_readonly")
    op.execute(
        "grant select (id, created_at, product_id, seller_id, only_for_me, taken_down_at) "
        "on product_questions to markx_readonly"
    )
    op.drop_constraint(op.f("ck_reports_target_type_allowed"), "reports", type_="check")
    op.create_check_constraint(
        op.f("ck_reports_target_type_allowed"), "reports",
        "target_type in ('product', 'offer', 'store', 'review', 'question')",
    )  # fmt: skip


def downgrade() -> None:
    # Migrations are forward-only (blueprint F.3). A mistake is corrected by a
    # new migration, never by rolling the schema back.
    raise NotImplementedError("migrations are forward-only")

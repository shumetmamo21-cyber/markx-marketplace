"""D-134: "Did you get this order?", a conversation about an order that waits
for staff, and answers to people who ask about their data.

* `received_questions`: for each attempt at a delivery that the shop says did
  not succeed, or that nobody marked, the buyer's word and what staff decide,
  beside what the shop said.
* `order_messages`: what staff, the buyer and the shop write to each other
  about such a part.
* `data_request_answers`: what staff answered to a request about somebody's data.

Only new, empty tables: no existing row is touched and nothing is deleted. What
people wrote is not for the role that reads figures, and nobody changes it
afterwards.

Revision ID: 0041
Revises: 0040
Create Date: 2026-12-24 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0041'
down_revision: str | None = '0040'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('data_request_answers',
    sa.Column('request_id', sa.UUID(), nullable=False),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('idempotency_key', sa.Text(), nullable=True),
    sa.Column('answered_by_user_id', sa.UUID(), nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('length(btrim(body)) > 0', name=op.f('ck_data_request_answers_body_present')),
    sa.ForeignKeyConstraint(['answered_by_user_id'], ['users.id'], name=op.f('fk_data_request_answers_answered_by_user_id_users'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['request_id'], ['data_requests.id'], name=op.f('fk_data_request_answers_request_id_data_requests'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_data_request_answers'))
    )
    op.create_index('ix_data_request_answers_request_id', 'data_request_answers', ['request_id'], unique=False)
    op.create_index('uq_data_request_answers_key', 'data_request_answers', ['request_id', 'idempotency_key'], unique=True, postgresql_where=sa.text('idempotency_key is not null'))
    op.create_table('order_messages',
    sa.Column('seller_order_id', sa.UUID(), nullable=False),
    sa.Column('author_type', sa.Text(), nullable=False),
    sa.Column('author_user_id', sa.UUID(), nullable=True),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('idempotency_key', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.CheckConstraint("author_type in ('buyer', 'seller', 'staff')", name=op.f('ck_order_messages_author_type_allowed')),
    sa.CheckConstraint("author_user_id is not null or author_type = 'buyer'", name=op.f('ck_order_messages_author_is_somebody')),
    sa.CheckConstraint('length(btrim(body)) > 0', name=op.f('ck_order_messages_body_present')),
    sa.ForeignKeyConstraint(['author_user_id'], ['users.id'], name=op.f('fk_order_messages_author_user_id_users'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['seller_order_id'], ['seller_orders.id'], name=op.f('fk_order_messages_seller_order_id_seller_orders'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_order_messages'))
    )
    op.create_index('ix_order_messages_seller_order', 'order_messages', ['seller_order_id', 'created_at'], unique=False)
    op.create_index('uq_order_messages_author_key', 'order_messages', ['seller_order_id', 'author_type', 'idempotency_key'], unique=True, postgresql_where=sa.text('idempotency_key is not null'))
    op.create_table('received_questions',
    sa.Column('seller_order_id', sa.UUID(), nullable=False),
    sa.Column('number', sa.SmallInteger(), nullable=False),
    sa.Column('cause', sa.Text(), nullable=False),
    sa.Column('asked_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('answer_until', sa.DateTime(timezone=True), nullable=False),
    sa.Column('answer', sa.Text(), nullable=True),
    sa.Column('answered_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('decision', sa.Text(), nullable=True),
    sa.Column('decision_reason', sa.Text(), nullable=True),
    sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('decided_by_user_id', sa.UUID(), nullable=True),
    sa.Column('shop_told_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.CheckConstraint("answer in ('yes', 'no')", name=op.f('ck_received_questions_answer_allowed')),
    sa.CheckConstraint("cause in ('failed', 'returned', 'not_marked', 'on_the_road')", name=op.f('ck_received_questions_cause_allowed')),
    sa.CheckConstraint("decision in ('delivered', 'not_delivered')", name=op.f('ck_received_questions_decision_allowed')),
    sa.CheckConstraint("decision is null or answer = 'yes'", name=op.f('ck_received_questions_only_a_yes_is_decided')),
    sa.CheckConstraint('(answer is null) = (answered_at is null)', name=op.f('ck_received_questions_answer_and_its_time')),
    sa.CheckConstraint('(decision is null) = (decided_at is null) and (decision is null) = (decided_by_user_id is null) and (decision is null) = (decision_reason is null)', name=op.f('ck_received_questions_decision_fields_together')),
    sa.CheckConstraint('answer_until > asked_at', name=op.f('ck_received_questions_time_to_answer')),
    sa.CheckConstraint('number > 0', name=op.f('ck_received_questions_number_positive')),
    sa.ForeignKeyConstraint(['decided_by_user_id'], ['users.id'], name=op.f('fk_received_questions_decided_by_user_id_users'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['seller_order_id'], ['seller_orders.id'], name=op.f('fk_received_questions_seller_order_id_seller_orders'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_received_questions')),
    sa.UniqueConstraint('seller_order_id', 'number', name=op.f('uq_received_questions_seller_order_id_number'))
    )
    op.create_index('ix_received_questions_waiting', 'received_questions', ['answered_at'], unique=False, postgresql_where=sa.text("answer = 'yes' and decision is null"))
    op.create_index('uq_received_questions_delivered', 'received_questions', ['seller_order_id'], unique=True, postgresql_where=sa.text("decision = 'delivered'"))
    for table in ("order_messages", "data_request_answers"):
        op.execute(f"revoke all on {table} from markx_readonly")
        op.execute(f"revoke update, delete, truncate on {table} from markx_app")
    op.execute("revoke all on received_questions from markx_readonly")
    op.execute(
        "grant select (id, seller_order_id, number, cause, asked_at, answer_until, answer,"
        " answered_at, decision, decided_at, shop_told_at) on received_questions to markx_readonly"
    )


def downgrade() -> None:
    raise NotImplementedError("migrations are forward-only")

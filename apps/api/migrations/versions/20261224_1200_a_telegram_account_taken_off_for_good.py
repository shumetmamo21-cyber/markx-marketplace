"""D-135 (F-24, decided by the founder): an owner takes a Telegram account off
their account for good; and what MarkX staff do about a digital order that was
said to be paid.

* `telegram_removals`: new and empty.
* `users.bound_telegram_id`: the database refused every change. It now allows
  one: to empty, for an account whose request has waited its time out. It is
  still never changed to another Telegram account.
* `digital_payments`: when staff looked at the buyer's report, and who; when
  they ended the order. Empty for every row that exists.
* A Telegram sign-in may be refused for this reason too.

Nothing is deleted and no existing row changes.

Revision ID: 0042
Revises: 0041
Create Date: 2026-12-24 12:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0042'
down_revision: str | None = '0041'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('telegram_removals',
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('telegram_id', sa.BigInteger(), nullable=True),
    sa.Column('was_connected', sa.Boolean(), nullable=False),
    sa.Column('route', sa.Text(), nullable=False),
    sa.Column('status', sa.Text(), nullable=False),
    sa.Column('asked_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('asked_session_id', sa.UUID(), nullable=True),
    sa.Column('checked_by_user_id', sa.UUID(), nullable=True),
    sa.Column('checked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('checked_order_id', sa.UUID(), nullable=True),
    sa.Column('approved_by_user_id', sa.UUID(), nullable=True),
    sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('token_hash', sa.LargeBinary(), nullable=True),
    sa.Column('telegram_hash', sa.LargeBinary(), nullable=True),
    sa.Column('phone_hash', sa.LargeBinary(), nullable=True),
    sa.Column('link_sent_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('cuts_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('ended_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('ended_by_user_id', sa.UUID(), nullable=True),
    sa.Column('end_reason', sa.Text(), nullable=True),
    sa.Column('id', sa.UUID(), nullable=False),
    sa.CheckConstraint("(ended_at is null) = (status in ('waiting_for_staff', 'waiting'))", name=op.f('ck_telegram_removals_ended_when_over')),
    sa.CheckConstraint("(telegram_id is null) = (status not in ('waiting_for_staff', 'waiting'))", name=op.f('ck_telegram_removals_telegram_id_only_while_open')),
    sa.CheckConstraint("route = 'email' or started_at is null or approved_by_user_id is not null", name=op.f('ck_telegram_removals_staff_agreed_first')),
    sa.CheckConstraint("route in ('email', 'staff')", name=op.f('ck_telegram_removals_route_allowed')),
    sa.CheckConstraint("status in ('waiting_for_staff', 'waiting', 'called_back', 'refused', 'done')", name=op.f('ck_telegram_removals_status_allowed')),
    sa.CheckConstraint("status not in ('waiting', 'called_back', 'done') or started_at is not null", name=op.f('ck_telegram_removals_begun')),
    sa.CheckConstraint('(approved_by_user_id is null) = (approved_at is null)', name=op.f('ck_telegram_removals_approved_together')),
    sa.CheckConstraint('(checked_by_user_id is null) = (checked_at is null)', name=op.f('ck_telegram_removals_checked_together')),
    sa.CheckConstraint('(started_at is null) = (cuts_at is null)', name=op.f('ck_telegram_removals_started_with_its_end')),
    sa.CheckConstraint('approved_by_user_id is null or (checked_by_user_id is not null and approved_by_user_id <> checked_by_user_id)', name=op.f('ck_telegram_removals_two_members_of_staff')),
    sa.CheckConstraint('cuts_at is null or cuts_at > started_at', name=op.f('ck_telegram_removals_time_to_call_back')),
    sa.CheckConstraint('token_hash is null or octet_length(token_hash) = 32', name=op.f('ck_telegram_removals_token_hash_length')),
    sa.ForeignKeyConstraint(['approved_by_user_id'], ['users.id'], name=op.f('fk_telegram_removals_approved_by_user_id_users'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['asked_session_id'], ['sessions.id'], name=op.f('fk_telegram_removals_asked_session_id_sessions'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['checked_by_user_id'], ['users.id'], name=op.f('fk_telegram_removals_checked_by_user_id_users'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['checked_order_id'], ['orders.id'], name=op.f('fk_telegram_removals_checked_order_id_orders'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['ended_by_user_id'], ['users.id'], name=op.f('fk_telegram_removals_ended_by_user_id_users'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_telegram_removals_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_telegram_removals')),
    sa.UniqueConstraint('token_hash', name=op.f('uq_telegram_removals_token_hash'))
    )
    op.create_index('ix_telegram_removals_due', 'telegram_removals', ['cuts_at'], unique=False, postgresql_where=sa.text("status = 'waiting'"))
    op.create_index('uq_telegram_removals_one_open_per_user', 'telegram_removals', ['user_id'], unique=True, postgresql_where=sa.text("status in ('waiting_for_staff', 'waiting')"))
    op.add_column('digital_payments', sa.Column('looked_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('digital_payments', sa.Column('looked_by_user_id', sa.UUID(), nullable=True))
    op.add_column('digital_payments', sa.Column('ended_by_staff_at', sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key(op.f('fk_digital_payments_looked_by_user_id_users'), 'digital_payments', 'users', ['looked_by_user_id'], ['id'], ondelete='RESTRICT')
    op.create_check_constraint(op.f('ck_digital_payments_looked_at_by_somebody'), 'digital_payments', '(looked_at is null) = (looked_by_user_id is null)')
    op.create_check_constraint(op.f('ck_digital_payments_staff_act_on_a_report'), 'digital_payments', 'problem_reported_at is not null or (looked_at is null and ended_by_staff_at is null)')
    op.drop_constraint(op.f('ck_telegram_sign_ins_failure_reason_allowed'), 'telegram_sign_ins', type_='check')
    op.create_check_constraint(
        op.f('ck_telegram_sign_ins_failure_reason_allowed'),
        'telegram_sign_ins',
        "failure_reason is null or failure_reason in ('phone_not_ethiopian', 'phone_on_other_telegram', 'phone_in_use', 'account_inactive', 'recently_recovered', 'account_has_other_telegram', 'telegram_in_use', 'phone_on_other_account', 'wrong_codes', 'telegram_being_removed')",
    )
    op.execute("revoke all on telegram_removals from markx_readonly")
    op.execute("revoke delete, truncate on telegram_removals from markx_app")
    op.execute(
        """
        create or replace function markx_keep_bound_telegram() returns trigger
        language plpgsql as $$
        begin
          if old.bound_telegram_id is not null
             and new.bound_telegram_id is distinct from old.bound_telegram_id
             and not (
               new.bound_telegram_id is null and new.telegram_id is null
               and exists (
                 select 1 from telegram_removals r
                 where r.user_id = old.id and r.telegram_id = old.bound_telegram_id
                   and r.status = 'waiting' and r.cuts_at <= clock_timestamp()
               )
             ) then
            raise exception 'an account''s Telegram account is never changed, and is forgotten only when its owner has taken it off'
              using errcode = 'check_violation';
          end if;
          return new;
        end;
        $$
        """
    )


def downgrade() -> None:
    raise NotImplementedError("migrations are forward-only")

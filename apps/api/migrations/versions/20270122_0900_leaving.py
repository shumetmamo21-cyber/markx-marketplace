"""Deleting the own account, and an order without an account (D-204).

* `account_deletions`: who asked, when it goes, whether it was called back, when it was done.
* `orders.forgotten_at`: the buyer's name, number and place were taken off this order.
* Rules that only grow wider: a deleted account without a way in; an order without its buyer's number once it was forgotten; a closed
  shop, and a talk by phone that was written down, without a number.
* The Telegram account of a deleted account is let go, once its time has come.
* `markx_forget`: what the site itself may never change or delete (photos, words of a conversation,
  whom staff reached by phone) goes only through this function, only for a deletion whose time has
  come, and only for the orders and photos of whoever asked.

Revision ID: 0080
Revises: 0079
Create Date: 2027-01-22 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0080"
down_revision: str | None = "0079"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LOCAL = r"^\+251[79][0-9]{8}$"


def _wider(table: str, name: str, rule: str) -> None:
    """The same rule, with one more thing allowed: checked without keeping anybody waiting."""
    op.execute(f"alter table {table} drop constraint {name}")
    op.execute(f"alter table {table} add constraint {name} check ({rule}) not valid")
    op.execute(f"alter table {table} validate constraint {name}")


def upgrade() -> None:
    moment = sa.DateTime(timezone=True)
    op.create_table(
        "account_deletions",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", UUID(as_uuid=True)),
        sa.Column("order_id", UUID(as_uuid=True)),
        sa.Column("asked_at", moment, nullable=False),
        sa.Column("goes_at", moment, nullable=False),
        sa.Column("called_back_at", moment),
        sa.Column("done_at", moment),
        sa.CheckConstraint(
            "(user_id is null) <> (order_id is null)", name=op.f("ck_account_deletions_one_thing")
        ),
        sa.CheckConstraint(
            "called_back_at is null or done_at is null",
            name=op.f("ck_account_deletions_called_back_or_done"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="RESTRICT",
            name=op.f("fk_account_deletions_user_id_users"),
        ),
        sa.ForeignKeyConstraint(
            ["order_id"], ["orders.id"], ondelete="RESTRICT",
            name=op.f("fk_account_deletions_order_id_orders"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_account_deletions")),
    )  # fmt: skip
    for column in ("user_id", "order_id"):
        op.create_index(
            f"uq_account_deletions_{column}",
            "account_deletions",
            [column],
            unique=True,
            postgresql_where=sa.text(f"{column} is not null and called_back_at is null"),
        )
    op.create_index(
        "ix_account_deletions_due",
        "account_deletions",
        ["goes_at"],
        postgresql_where=sa.text("called_back_at is null and done_at is null"),
    )
    op.execute("revoke all on account_deletions from markx_readonly")
    op.execute("revoke delete, truncate on account_deletions from markx_app")

    op.add_column("orders", sa.Column("forgotten_at", moment))
    # A time, and nothing of anybody: figures may count them.
    op.execute("grant select (forgotten_at) on orders to markx_readonly")
    _wider(
        "orders",
        "ck_orders_one_buyer",
        "(buyer_user_id is null) <> (guest_phone is null) "
        "or (forgotten_at is not null and guest_phone is null)",
    )
    _wider(
        "users",
        "ck_users_phone_or_email",
        "phone is not null or email is not null or bound_telegram_id is not null "
        "or status = 'deleted'",
    )
    _wider(
        "sellers",
        "ck_sellers_contact_phone_format",
        f"contact_phone ~ '{LOCAL}' or (contact_phone = '' and status = 'closed')",
    )
    _wider(
        "phone_confirmations",
        "ck_phone_confirmations_ck_phone_confirmations_phone_format",
        r"phone ~ '^\+?[0-9][0-9 ]{2,19}$' or phone = ''",
    )

    op.execute(
        """
        create or replace function markx_keep_bound_telegram() returns trigger
        language plpgsql as $$
        begin
          if old.bound_telegram_id is not null
             and new.bound_telegram_id is distinct from old.bound_telegram_id
             and not (
               new.bound_telegram_id is null and new.telegram_id is null
               and (
                 exists (
                   select 1 from telegram_removals r
                   where r.user_id = old.id and r.telegram_id = old.bound_telegram_id
                     and r.status = 'waiting' and r.cuts_at <= clock_timestamp()
                 )
                 or exists (
                   select 1 from account_deletions d
                   where d.user_id = old.id and d.called_back_at is null
                     and d.goes_at <= clock_timestamp()
                 )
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
    # Photos stay as they were taken, and go only in `markx_forget`, which alone acts as their owner.
    op.execute(
        """
        create function markx_forget_only() returns trigger
        language plpgsql as $$
        begin
          if tg_op = 'DELETE' and current_setting('markx.forgetting', true) = old.id::text
             and current_user = (
               select pg_get_userbyid(relowner) from pg_class where oid = tg_relid
             ) then
            return old;
          end if;
          raise exception 'table "%" is append-only: % is not allowed', tg_table_name, tg_op
            using errcode = 'insufficient_privilege';
        end
        $$
        """
    )
    for table in ("gate_photos", "problem_photos"):
        op.execute(f"drop trigger trg_{table}_append_only on {table}")
        op.execute(
            f"""
            create trigger trg_{table}_append_only
            before update or delete on {table}
            for each row execute function markx_forget_only()
            """
        )
    # Every move of an order stays as it was written; only the buyer's own words in one can go.
    op.execute(
        """
        create function markx_forget_words_only() returns trigger
        language plpgsql as $$
        begin
          if tg_op = 'UPDATE' and current_setting('markx.forgetting', true) = old.id::text
             and to_jsonb(new) - 'reason' = to_jsonb(old) - 'reason'
             and current_user = (
               select pg_get_userbyid(relowner) from pg_class where oid = tg_relid
             ) then
            return new;
          end if;
          raise exception 'table "%" is append-only: % is not allowed', tg_table_name, tg_op
            using errcode = 'insufficient_privilege';
        end
        $$
        """
    )
    op.execute("drop trigger trg_order_status_events_append_only on order_status_events")
    op.execute(
        """
        create trigger trg_order_status_events_append_only
        before update or delete on order_status_events
        for each row execute function markx_forget_words_only()
        """
    )
    op.execute(
        """
        create function markx_forget(deletion uuid) returns setof text
        language plpgsql security definer set search_path = pg_catalog, public, pg_temp as $$
        declare
          d public.account_deletions%rowtype;
          its uuid[];
          photo record;
        begin
          select * into d from public.account_deletions
          where id = deletion and called_back_at is null and goes_at <= clock_timestamp();
          if not found then
            raise exception 'nothing is due' using errcode = 'insufficient_privilege';
          end if;
          its := array(
            select o.id from public.orders o
            where o.id = d.order_id or (d.user_id is not null and o.buyer_user_id = d.user_id)
          );
          for photo in
            select g.id, g.file_key from public.gate_photos g where g.user_id = d.user_id
          loop
            perform set_config('markx.forgetting', photo.id::text, true);
            delete from public.gate_photos where id = photo.id;
            return next photo.file_key;
          end loop;
          for photo in
            select p.id, p.file_key from public.problem_photos p
            join public.dispute_cases c on c.id = p.case_id
            join public.seller_orders s on s.id = c.seller_order_id
            where s.order_id = any(its) and p.author_type = 'buyer'
          loop
            perform set_config('markx.forgetting', photo.id::text, true);
            delete from public.problem_photos where id = photo.id;
            return next photo.file_key;
          end loop;
          perform set_config('markx.forgetting', '', true);
          update public.order_messages m set body = '—'
          from public.seller_orders s
          where s.id = m.seller_order_id and s.order_id = any(its) and m.author_type = 'buyer'
            and m.body <> '—';
          update public.phone_confirmations c set reached = '——', phone = ''
          from public.seller_orders s
          where s.id = c.seller_order_id and s.order_id = any(its) and c.phone <> '';
          for photo in
            select e.id from public.order_status_events e
            join public.seller_orders s on s.id = e.seller_order_id
            where s.order_id = any(its) and e.actor_type = 'buyer' and e.reason is not null
              and e.reason not in ('cancelled_by_buyer', 'cancelled_late', '—')
          loop
            perform set_config('markx.forgetting', photo.id::text, true);
            update public.order_status_events set reason = '—' where id = photo.id;
          end loop;
          perform set_config('markx.forgetting', '', true);
          return;
        end
        $$
        """
    )
    op.execute("revoke all on function markx_forget(uuid) from public")
    op.execute("grant execute on function markx_forget(uuid) to markx_app")


def downgrade() -> None:
    raise NotImplementedError("migrations are forward-only")

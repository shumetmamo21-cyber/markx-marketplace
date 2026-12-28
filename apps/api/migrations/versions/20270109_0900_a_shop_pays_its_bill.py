"""D-175: a shop pays its bill.

* `seller_bills.number`: a short number that a person can type and say, beside the payment. The last
  digit is worked out from the others, so that one that was typed wrongly is nobody else's. The
  bills that exist get one too. It never changes.
* `seller_bills.came_santim`: what has come of a bill, `rest_due_at` and `no_pause_before`: the
  time that a shop has for the rest, and `told_at`: when an answer of staff took the place of the
  reminder.
* `seller_bill_claims`: "I have paid", as the shop says it, and what staff answered. What was said
  never changes; a correction is a new line.
* `seller_bill_payments`: every payment that MarkX wrote down, in parts, too much or twice, each in
  the ledger. The bills that are paid get the one payment they had.
* `seller_bill_carried`: what was too much of a payment, and off which later bill it came.

It only adds. Of the rows that exist only the new columns are filled.

Revision ID: 0067
Revises: 0066
Create Date: 2027-01-09 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0067"
down_revision: str | None = "0066"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _number() -> None:
    op.add_column("seller_bills", sa.Column("number", sa.Text(), nullable=True))
    # Five digits by chance, never the next one after another shop's, and one more that is worked
    # out from them (Luhn): one wrong digit, and two that changed places, but for 0 and 9, make no
    # other bill's number. When so many are taken that twenty tries find none, one digit longer.
    op.execute(
        """
        create function markx_bill_number() returns text
        language plpgsql volatile as $$
        declare
          long integer := 5;
          tries integer := 0;
          body text;
          digit integer;
          total integer;
        begin
          loop
            body := (10 ^ (long - 1) + floor(random() * 9 * 10 ^ (long - 1)))::bigint::text;
            total := 0;
            for place in 1..length(body) loop
              digit := substr(body, length(body) - place + 1, 1)::integer;
              if place % 2 = 1 then
                digit := digit * 2;
                if digit > 9 then digit := digit - 9; end if;
              end if;
              total := total + digit;
            end loop;
            body := body || ((10 - total % 10) % 10)::text;
            if not exists (select 1 from seller_bills where number = body) then
              return body;
            end if;
            tries := tries + 1;
            if tries % 20 = 0 then long := long + 1; end if;
          end loop;
        end
        $$
        """
    )
    op.execute(
        """
        do $$
        declare bill record;
        begin
          for bill in select id from seller_bills where number is null order by month, id loop
            update seller_bills set number = markx_bill_number() where id = bill.id;
          end loop;
        end
        $$
        """
    )
    op.alter_column(
        "seller_bills", "number", nullable=False, server_default=sa.text("markx_bill_number()")
    )
    op.create_unique_constraint(op.f("uq_seller_bills_number"), "seller_bills", ["number"])
    op.create_check_constraint(
        op.f("ck_seller_bills_number_is_digits"), "seller_bills", "number ~ '^[1-9][0-9]{5,11}$'"
    )


def _created_at() -> sa.Column[sa.DateTime]:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    _number()
    op.add_column(
        "seller_bills",
        sa.Column("came_santim", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column(
        "seller_bills", sa.Column("rest_due_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "seller_bills", sa.Column("no_pause_before", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("seller_bills", sa.Column("told_at", sa.DateTime(timezone=True), nullable=True))
    op.execute("update seller_bills set came_santim = total_santim where status = 'paid'")
    op.create_check_constraint(
        op.f("ck_seller_bills_came_at_most_all"), "seller_bills",
        "came_santim >= 0 and came_santim <= greatest(total_santim, 0)",
    )  # fmt: skip
    op.create_check_constraint(
        op.f("ck_seller_bills_paid_when_all_came"), "seller_bills",
        "(status = 'paid') = (total_santim > 0 and came_santim = total_santim)",
    )  # fmt: skip
    op.create_check_constraint(
        op.f("ck_seller_bills_nothing_comes_of_a_draft"), "seller_bills",
        "status <> 'draft' or came_santim = 0",
    )  # fmt: skip

    op.create_table(
        "seller_bill_claims",
        sa.Column("bill_id", sa.UUID(), nullable=False),
        sa.Column("said_by_user_id", sa.UUID(), nullable=False),
        sa.Column("paid_on", sa.Date(), nullable=False),
        sa.Column("method", sa.Text(), nullable=False),
        sa.Column("amount_santim", sa.BigInteger(), nullable=False),
        sa.Column("reference", sa.Text(), nullable=False),
        sa.Column("replaced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("answer", sa.Text(), nullable=True),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("answered_by_user_id", sa.UUID(), nullable=True),
        sa.Column("answer_words", sa.Text(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        _created_at(),
        sa.CheckConstraint(
            "method in ('telebirr', 'bank_transfer')",
            name=op.f("ck_seller_bill_claims_method_allowed"),
        ),
        sa.CheckConstraint(
            "answer in ('all', 'part', 'nothing')",
            name=op.f("ck_seller_bill_claims_answer_allowed"),
        ),
        sa.CheckConstraint("amount_santim > 0", name=op.f("ck_seller_bill_claims_amount_above_zero")),
        sa.CheckConstraint(
            "(answer is null) = (answered_at is null)",
            name=op.f("ck_seller_bill_claims_answer_has_time"),
        ),
        sa.CheckConstraint(
            "replaced_at is null or answer is null",
            name=op.f("ck_seller_bill_claims_corrected_or_answered"),
        ),
        sa.CheckConstraint(
            "answer is distinct from 'nothing' or length(btrim(answer_words)) > 0",
            name=op.f("ck_seller_bill_claims_nothing_has_words"),
        ),
        sa.ForeignKeyConstraint(
            ["bill_id"], ["seller_bills.id"],
            name=op.f("fk_seller_bill_claims_bill_id_seller_bills"), ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["said_by_user_id"], ["users.id"],
            name=op.f("fk_seller_bill_claims_said_by_user_id_users"), ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_seller_bill_claims")),
    )  # fmt: skip
    op.create_index(
        "ix_seller_bill_claims_bill_id", "seller_bill_claims", ["bill_id", "created_at"]
    )
    # One word at a time waits for staff.
    op.create_index(
        "uq_seller_bill_claims_one_waits", "seller_bill_claims", ["bill_id"], unique=True,
        postgresql_where=sa.text("answered_at is null and replaced_at is null"),
    )  # fmt: skip

    op.create_table(
        "seller_bill_payments",
        sa.Column("bill_id", sa.UUID(), nullable=False),
        sa.Column("claim_id", sa.UUID(), nullable=True),
        sa.Column("method", sa.Text(), nullable=False),
        sa.Column("reference", sa.Text(), nullable=True),
        sa.Column("paid_on", sa.Date(), nullable=True),
        sa.Column("amount_santim", sa.BigInteger(), nullable=False),
        sa.Column("for_bill_santim", sa.BigInteger(), nullable=False),
        sa.Column("recorded_by_user_id", sa.UUID(), nullable=True),
        sa.Column("ledger_transaction_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        _created_at(),
        sa.CheckConstraint(
            "method in ('telebirr', 'bank_transfer')",
            name=op.f("ck_seller_bill_payments_method_allowed"),
        ),
        sa.CheckConstraint(
            "amount_santim > 0", name=op.f("ck_seller_bill_payments_amount_above_zero")
        ),
        sa.CheckConstraint(
            "for_bill_santim >= 0 and for_bill_santim <= amount_santim",
            name=op.f("ck_seller_bill_payments_for_bill_at_most_all"),
        ),
        sa.ForeignKeyConstraint(
            ["bill_id"], ["seller_bills.id"],
            name=op.f("fk_seller_bill_payments_bill_id_seller_bills"), ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["claim_id"], ["seller_bill_claims.id"],
            name=op.f("fk_seller_bill_payments_claim_id_seller_bill_claims"), ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["ledger_transaction_id"], ["ledger_transactions.id"],
            name=op.f("fk_seller_bill_payments_ledger_transaction_id_ledger_transactions"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_seller_bill_payments")),
        sa.UniqueConstraint("claim_id", name=op.f("uq_seller_bill_payments_claim_id")),
        sa.UniqueConstraint(
            "ledger_transaction_id", name=op.f("uq_seller_bill_payments_ledger_transaction_id")
        ),
    )  # fmt: skip
    op.create_index("ix_seller_bill_payments_bill_id", "seller_bill_payments", ["bill_id"])

    op.create_table(
        "seller_bill_carried",
        sa.Column("payment_id", sa.UUID(), nullable=False),
        sa.Column("bill_id", sa.UUID(), nullable=False),
        sa.Column("amount_santim", sa.BigInteger(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        _created_at(),
        sa.CheckConstraint(
            "amount_santim > 0", name=op.f("ck_seller_bill_carried_amount_above_zero")
        ),
        sa.ForeignKeyConstraint(
            ["payment_id"], ["seller_bill_payments.id"],
            name=op.f("fk_seller_bill_carried_payment_id_seller_bill_payments"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["bill_id"], ["seller_bills.id"],
            name=op.f("fk_seller_bill_carried_bill_id_seller_bills"), ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_seller_bill_carried")),
        sa.UniqueConstraint(
            "payment_id", "bill_id", name=op.f("uq_seller_bill_carried_payment_id_bill_id")
        ),
    )  # fmt: skip
    op.create_index("ix_seller_bill_carried_bill_id", "seller_bill_carried", ["bill_id"])

    # The payment that each paid bill had.
    op.execute(
        """
        insert into seller_bill_payments
          (id, bill_id, method, reference, amount_santim, for_bill_santim, recorded_by_user_id,
           ledger_transaction_id, created_at)
        select gen_random_uuid(), id, paid_method, paid_reference, total_santim, total_santim,
               paid_by_user_id, payment_ledger_transaction_id, paid_at
        from seller_bills
        where status = 'paid' and payment_ledger_transaction_id is not null
        """
    )

    # What came, and where it went, is never changed or deleted.
    for table in ("seller_bill_payments", "seller_bill_carried"):
        op.execute(
            f"create trigger trg_{table}_append_only before update or delete on {table} "
            "for each row execute function markx_forbid_change()"
        )
        op.execute(f"revoke update, delete, truncate on {table} from markx_app")
    # No more is taken over from a payment than was too much of it.
    op.execute(
        """
        create function markx_bill_carried_at_most_over() returns trigger
        language plpgsql as $$
        begin
          if (select p.bill_id = new.bill_id or paid.seller_id <> other.seller_id
                from seller_bill_payments p
                join seller_bills paid on paid.id = p.bill_id
                join seller_bills other on other.id = new.bill_id
                where p.id = new.payment_id) then
            raise exception 'what was too much comes off another bill of the same shop'
              using errcode = 'check_violation';
          end if;
          if (select p.amount_santim - p.for_bill_santim
                from seller_bill_payments p where p.id = new.payment_id)
             < (select coalesce(sum(c.amount_santim), 0)
                  from seller_bill_carried c where c.payment_id = new.payment_id) then
            raise exception 'more is carried over than was too much of the payment'
              using errcode = 'check_violation';
          end if;
          return null;
        end
        $$
        """
    )
    op.execute(
        "create trigger trg_seller_bill_carried_at_most_over after insert on seller_bill_carried "
        "for each row execute function markx_bill_carried_at_most_over()"
    )
    # A payment that was announced is for the bill it was announced for.
    op.execute(
        """
        create function markx_bill_payment_as_said() returns trigger
        language plpgsql as $$
        begin
          if new.claim_id is not null and not exists (
            select 1 from seller_bill_claims c where c.id = new.claim_id and c.bill_id = new.bill_id
          ) then
            raise exception 'the shop said this payment of another bill'
              using errcode = 'check_violation';
          end if;
          return new;
        end
        $$
        """
    )
    op.execute(
        "create trigger trg_seller_bill_payments_as_said before insert on seller_bill_payments "
        "for each row execute function markx_bill_payment_as_said()"
    )
    # What a shop said stays as it was said, and an answer as it was given.
    op.execute(
        """
        create function markx_bill_claim_fixed() returns trigger
        language plpgsql as $$
        begin
          if (new.id, new.bill_id, new.said_by_user_id, new.paid_on, new.method, new.amount_santim,
              new.reference, new.created_at)
             is distinct from
             (old.id, old.bill_id, old.said_by_user_id, old.paid_on, old.method, old.amount_santim,
              old.reference, old.created_at)
             or old.answered_at is not null or old.replaced_at is not null then
            raise exception 'what was said about a payment never changes'
              using errcode = 'insufficient_privilege';
          end if;
          return new;
        end
        $$
        """
    )
    op.execute(
        "create trigger trg_seller_bill_claims_fixed before update on seller_bill_claims "
        "for each row execute function markx_bill_claim_fixed()"
    )
    op.execute(
        "create trigger trg_seller_bill_claims_never_deleted before delete on seller_bill_claims "
        "for each row execute function markx_forbid_change()"
    )
    op.execute("revoke delete, truncate on seller_bill_claims from markx_app")
    # As migration 0028, and the number stays too.
    op.execute(
        """
        create or replace function markx_seller_bill_fixed() returns trigger
        language plpgsql as $$
        begin
          if new.seller_id <> old.seller_id or new.month <> old.month
             or new.number <> old.number
             or new.sales_santim <> old.sales_santim or new.fees_santim <> old.fees_santim
             or new.reversals_santim <> old.reversals_santim
             or new.credit_santim <> old.credit_santim
             or new.total_santim <> old.total_santim then
            raise exception 'a bill''s shop, number, month and amounts never change'
              using errcode = 'insufficient_privilege';
          end if;
          if new.came_santim < old.came_santim then
            raise exception 'what came of a bill never becomes less'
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

    # The role for figures reads the sums, and neither a reference nor what staff wrote.
    op.execute(
        "grant select (number, came_santim, rest_due_at, no_pause_before, told_at) "
        "on seller_bills to markx_readonly"
    )
    for table, readable in (
        ("seller_bill_claims", "id, bill_id, paid_on, method, amount_santim, replaced_at, answer, "
                               "answered_at, created_at"),
        ("seller_bill_payments", "id, bill_id, claim_id, method, paid_on, amount_santim, "
                                 "for_bill_santim, ledger_transaction_id, created_at"),
    ):  # fmt: skip
        op.execute(f"revoke all on {table} from markx_readonly")
        op.execute(f"grant select ({readable}) on {table} to markx_readonly")


def downgrade() -> None:
    # Migrations are forward-only (blueprint F.3). A mistake is corrected by a
    # new migration, never by rolling the schema back.
    raise NotImplementedError("migrations are forward-only")

"""D-175: the bills that exist get a number too, and a bill that is paid the one payment it had.

A database of its own stands where the last one stood before D-175, with a bill of each kind, and is
brought up to date by the migration itself."""

from __future__ import annotations

import subprocess
from collections.abc import Iterator

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text

from tests.conftest import API_DIR, REPO_ROOT, _psql_env, _url

NAME = "markx_test_before_d175"


@pytest.fixture
def before() -> Iterator[Engine]:
    env = _psql_env()

    def psql(sql: str) -> None:
        subprocess.run(
            ["psql", "-v", "ON_ERROR_STOP=1", "-q", "-d", "postgres", "-c", sql],
            check=True, env=env, capture_output=True,
        )  # fmt: skip

    psql(f"drop database if exists {NAME} with (force)")
    subprocess.run(
        [str(REPO_ROOT / "infra" / "postgres" / "bootstrap.sh"), NAME],
        check=True, env=env, capture_output=True,
    )  # fmt: skip
    url = _url("markx_migrator").rsplit("/", 1)[0] + f"/{NAME}"
    engine = create_engine(url)
    yield engine
    engine.dispose()
    psql(f"drop database if exists {NAME} with (force)")


def test_bills_that_exist_get_a_number_and_the_payment_they_had(before: Engine) -> None:
    config = Config(str(API_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(API_DIR / "migrations"))
    config.attributes["database_url"] = before.url.render_as_string(hide_password=False)
    command.upgrade(config, "0066")
    with before.begin() as connection:
        shop = connection.execute(
            text("insert into sellers (id, kind, legal_name, trade_name, contact_phone, shop_address, tin) "
                 "values (gen_random_uuid(), 'business', 'Old PLC', 'Old', '+251911000000', 'Merkato', '0011223344') returning id")
        ).scalar_one()  # fmt: skip
        posted = connection.execute(
            text("insert into ledger_transactions (id, idempotency_key, kind, reference_type, "
                 "reference_id) values (gen_random_uuid(), 'old', 'bill_payment', 'seller_bill', "
                 "gen_random_uuid()) returning id")
        ).scalar_one()  # fmt: skip
        for code, direction in (("receipts", "debit"), ("receivable", "credit")):
            connection.execute(
                text("with one as (insert into ledger_accounts (id, code, kind, name) values "
                     "(gen_random_uuid(), :code, 'asset', :code) returning id) insert into "
                     "ledger_entries (id, transaction_id, account_id, direction, amount_santim) "
                     "select gen_random_uuid(), :posted, id, :direction, 1234 from one"),
                {"code": code, "direction": direction, "posted": posted},
            )  # fmt: skip
        kinds = {
            "draft": ("draft", 500, None),
            "sent": ("sent", 700, None),
            "nothing": ("sent", 0, None),
            "owed": ("sent", -90, None),
            "paid": ("paid", 1_234, "TB-88231"),
        }
        for number, (status, total, reference) in enumerate(kinds.values(), 1):
            connection.execute(
                text(
                    "insert into seller_bills (id, seller_id, month, status, sales_santim, "
                    "fees_santim, reversals_santim, credit_santim, total_santim, sent_at, due_at, "
                    "paid_at, paid_method, paid_reference, payment_ledger_transaction_id) values "
                    "(gen_random_uuid(), :shop, :month, :status, 0, :fees, :back, 0, :total, "
                    "case when :status <> 'draft' then now() end, "
                    "case when :status <> 'draft' then now() end, "
                    "case when :status = 'paid' then timestamptz '2026-11-20 10:00+03' end, "
                    "case when :status = 'paid' then 'telebirr' end, :reference, "
                    "case when :status = 'paid' then cast(:posted as uuid) end)"
                ),
                {
                    "shop": shop, "month": f"2026-0{number}-01", "status": status,
                    "fees": max(total, 0), "back": max(-total, 0), "total": total,
                    "reference": reference, "posted": posted,
                },
            )  # fmt: skip
        old = connection.execute(
            text("select id, month, status, total_santim, paid_at from seller_bills order by month")
        ).all()
    command.upgrade(config, "head")
    with before.begin() as connection:
        now = connection.execute(
            text("select id, month, status, total_santim, paid_at from seller_bills order by month")
        ).all()
        assert now == old  # nothing of them changed
        rows = connection.execute(
            text("select number, came_santim from seller_bills order by month")
        ).all()
        assert len({number for number, _ in rows}) == 5
        assert all(len(number) == 6 and number.isdigit() for number, _ in rows)
        assert [came for _, came in rows] == [0, 0, 0, 0, 1_234]
        payments = connection.execute(
            text("select amount_santim, for_bill_santim, method, reference, ledger_transaction_id, "
                 "created_at from seller_bill_payments")
        ).all()  # fmt: skip
        assert payments == [(1_234, 1_234, "telebirr", "TB-88231", posted, old[4].paid_at)]

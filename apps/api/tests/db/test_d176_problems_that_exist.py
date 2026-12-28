"""D-176: a problem that was reported before its goods could be marked keeps its place with staff, and
all its goods count as wrong; one that was decided is done.

A database of its own stands where the last one stood before D-176, and is brought up to date by the
migration itself."""

from __future__ import annotations

import subprocess

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, text

from tests.conftest import API_DIR, _psql_env
from tests.db.test_d175_bills_that_exist import NAME, before

__all__ = ["before"]

# Two problems, one waiting and one decided, each of an order with goods; what stands around an order
# is of no matter here, so its keys are not looked at (`replica`).
OLD = """
set session_replication_role = replica;
with parts as (
  select gen_random_uuid() as part, gen_random_uuid() as reported, one as decided
  from unnest(array[false, true]) one
), goods as (
  insert into order_items (id, seller_order_id, offer_id, product_id, variant_id, title_am, title_en,
    condition, warranty_months, unit_price_santim, quantity, line_total_santim)
  select gen_random_uuid(), part, gen_random_uuid(), gen_random_uuid(), gen_random_uuid(), 'a', 'a',
    'new', 0, 100, many, 100 * many from parts, (values (1), (3)) as v (many)
)
insert into dispute_cases (id, seller_order_id, opened_by_user_id, problem_type, description, status,
  decision, decision_reason, resolved_at, decision_due_at)
select reported, part, gen_random_uuid(), 'damaged', 'Old', case when decided then 'resolved' else
  'open' end, case when decided then 'no_action' end, case when decided then 'Fine' end,
  case when decided then now() end, now() from parts;
"""


def test_a_problem_that_exists_waits_for_staff_with_all_its_goods(before: Engine) -> None:
    config = Config(str(API_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(API_DIR / "migrations"))
    config.attributes["database_url"] = before.url.render_as_string(hide_password=False)
    command.upgrade(config, "0067")
    subprocess.run(
        ["psql", "-v", "ON_ERROR_STOP=1", "-q", "-d", NAME, "-c", OLD],
        check=True, env=_psql_env(), capture_output=True,
    )  # fmt: skip
    command.upgrade(config, "head")
    with before.begin() as connection:
        cases = connection.execute(
            text("select status, stage, staff_why, staff_since = created_at from dispute_cases "
                 "order by status")
        ).all()  # fmt: skip
        assert cases == [("open", "staff", "kind", True), ("resolved", "done", "kind", True)]
        marked = connection.execute(
            text("select c.status, d.quantity, d.quantity = i.quantity from dispute_items d "
                 "join dispute_cases c on c.id = d.case_id join order_items i "
                 "on i.id = d.order_item_id and i.seller_order_id = c.seller_order_id order by 2")
        ).all()  # fmt: skip
        assert marked == [("open", 1, True), ("open", 3, True)]

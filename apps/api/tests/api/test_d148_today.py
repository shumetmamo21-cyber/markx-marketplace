"""The staff area's first page: what waits, and the first goal (D-148).

Every test here fails on the code before D-148, which had no such page.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffRole, User
from markx.admin import goals
from markx.notifications import staff_texts
from markx.offers.models import Inventory
from markx.ops import waiting
from markx.orders.models import SellerOrder
from markx.sellers.models import SellerMember
from tests.api.test_disputes import Delivered
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import (
    make_listing,
    render_product_pictures,
    staff_client,
    start_application,
    submit_application,
)

PHONES = {
    StaffRole.OPERATIONS: "0911000301", StaffRole.SUPPORT: "0911000302",
    StaffRole.CATALOGUE: "0911000303", StaffRole.FINANCE: "0911000304",
}  # fmt: skip


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _today(client: ApiClient) -> dict[str, Any]:
    response = client.get("/admin/today")
    assert response.status_code == 200, response.text
    return dict(response.json())


def test_each_role_sees_what_waits_for_it_as_the_daily_message_counts_it(
    bazaar: Bazaar, db: DbSession
) -> None:
    nothing = {"waiting": []}
    first = _today(bazaar.staff)
    # What MarkX earns stands there too, for the founder alone (D-206): nothing yet.
    earns = first.pop("earnings")
    assert [{v for k, v in month.items() if k != "month"} for month in earns] == [{0}, {0}]
    # And how many people were turned away (D-208): nobody.
    assert first.pop("refused") == {"people": 0, "because_of_strangers": 0, "rules": []}
    # No problem is being settled, and the worker has done nothing yet to be quiet after (D-212).
    assert (first.pop("being_settled"), first.pop("worker_quiet_since")) == (0, None)
    assert first | {"goal": None} == nothing | {"goal": None}
    client, seller_id = start_application(bazaar.staff, "0911000021", trade_name="New shop")
    submit_application(client, seller_id)
    delivered = Delivered(bazaar)
    assert delivered.report().status_code == 200
    # While the shop can still settle it with the buyer nobody of MarkX has to do anything (D-176).
    assert "problems" not in [one["key"] for one in _today(bazaar.staff)["waiting"]]
    no = {"way": "none", "reason": "It was whole."}
    assert bazaar.a.post(f"{delivered.seller}/problem/answer", json=no).status_code == 200
    asked = ApiClient().post("/product-requests", json={"query": "Loom", "note": None})
    assert asked.status_code == 201
    everybody = {StaffRole.SUPER_ADMIN: bazaar.staff} | {
        role: staff_client(db, phone, role) for role, phone in PHONES.items()
    }
    lists = {
        role: [(one["key"], one["path"], one["count"]) for one in _today(client)["waiting"]]
        for role, client in everybody.items()
    }
    problems, shops, wish = (
        ("problems", "problems", 1), ("applications", "sellers", 1), ("asked_for", "asked-for", 1),
    )  # fmt: skip
    # The most urgent first; nobody sees a list that their role may not open (C.4, D-070).
    assert lists == {
        StaffRole.SUPER_ADMIN: [problems, shops, wish], StaffRole.OPERATIONS: [problems, shops, wish],
        StaffRole.SUPPORT: [problems, wish], StaffRole.CATALOGUE: [wish], StaffRole.FINANCE: [],
    }  # fmt: skip
    # The same numbers and days as the message of D-146.
    ops = _today(everybody[StaffRole.OPERATIONS])["waiting"]
    db.rollback()
    who = db.scalars(select(User.id).where(User.phone == "+251911000301")).one()
    told = waiting.what_waits(db, datetime.now(UTC), user_id=who, role="operations")
    assert [(w["key"], w["count"], w["since"], w["own"]) for w in ops] == [
        (one.key, one.count, one.since.isoformat() if one.since else None, one.own) for one in told
    ]
    # A shop of the reader's own: another must decide (D-098).
    db.add(SellerMember(seller_id=uuid.UUID(seller_id), user_id=who, role="manager"))
    db.commit()
    own = {w["key"]: w["own"] for w in _today(everybody[StaffRole.OPERATIONS])["waiting"]}
    assert own == {"problems": 0, "applications": 1, "asked_for": 0}


def test_the_page_names_each_list_as_the_message_does() -> None:
    web = Path(__file__).resolve().parents[4] / "apps" / "web"
    for language in ("en", "am"):
        words = json.loads((web / "messages" / f"{language}.json").read_text())["today"]
        named = {key.removeprefix("list_"): text for key, text in words.items() if "list_" in key}
        assert named == {key: names[language] for key, names in staff_texts.LISTS.items()}


def test_only_staff_may_read_it(bazaar: Bazaar) -> None:
    assert ApiClient().get("/admin/today").status_code == 401
    assert error_code(bazaar.a.get("/admin/today")) == "staff_only"


def test_the_first_goal_is_three_numbers_for_the_super_administrator_alone(
    bazaar: Bazaar, db: DbSession
) -> None:
    for role, phone in PHONES.items():
        assert _today(staff_client(db, phone, role))["goal"] is None

    def goal() -> list[tuple[int, int]]:
        found = _today(bazaar.staff)["goal"]
        assert set(found) == {"shops", "products", "orders"}
        return [(found[key]["have"], found[key]["of"]) for key in ("shops", "products", "orders")]

    assert (goals.ACTIVE_SHOPS, goals.PRODUCTS_ON_SALE, goals.ORDERS_DELIVERED_AND_PAID) == (
        30, 500, 50,
    )  # fmt: skip
    render_product_pictures(bazaar.product["id"])
    # The shared product in two shops is two; its versions in one shop are one.
    assert goal() == [(2, 30), (2, 500), (0, 50)]
    # A shop's own product; another that is paused, or whose shop is suspended, does not count.
    make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"])
    assert goal()[1] == (3, 500)
    # Nobody can order what is sold out; one version left is enough.
    db.execute(update(Inventory).where(Inventory.offer_id == uuid.UUID(bazaar.a128["id"]))
               .values(on_hand=0))  # fmt: skip
    db.commit()
    assert goal()[1] == (3, 500)
    db.execute(update(Inventory).where(Inventory.offer_id == uuid.UUID(bazaar.a256["id"]))
               .values(on_hand=0))  # fmt: skip
    db.commit()
    assert goal()[1] == (2, 500)
    # Made to order has no pieces to count.
    make_listing(
        bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], title_en="A loom", quantity=0,
        made_to_order_days=9,
    )  # fmt: skip
    assert goal()[1] == (3, 500)
    db.execute(update(Inventory).where(Inventory.offer_id == uuid.UUID(bazaar.a256["id"]))
               .values(on_hand=5))  # fmt: skip
    db.commit()
    paused = bazaar.a.post(f"/seller/{bazaar.a_id}/offers/{bazaar.a256['id']}/pause")
    assert paused.status_code == 200, paused.text
    suspended = bazaar.staff.post(
        f"/admin/sellers/{bazaar.b_id}/suspend", json={"reason": "A check (test)."}
    )
    assert suspended.status_code == 200, suspended.text
    assert goal()[:2] == [(1, 30), (2, 500)]
    db.execute(update(Inventory).values(on_hand=5))
    db.commit()
    # Delivered and not paid is not yet one.
    delivered = Delivered(bazaar)
    part = uuid.UUID(delivered.so_id)
    db.execute(text("update seller_orders set paid_at = null, paid_method = null"))
    db.commit()
    assert goal()[2] == (0, 50)
    db.execute(
        update(SellerOrder).where(SellerOrder.id == part)
        .values(paid_at=datetime.now(UTC), paid_method="cash")
    )  # fmt: skip
    db.commit()
    assert goal()[2] == (1, 50)
    # While its buyer says that something is wrong with it, it does not count.
    assert delivered.report().status_code == 200
    assert goal()[2] == (0, 50)

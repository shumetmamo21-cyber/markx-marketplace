"""D-214: another size was agreed on and lies packed in the shop. A shop that counted that size too low was told
that pieces of it are kept for open orders, and for none of them which one. The played month found it."""

from __future__ import annotations

from sqlalchemy.orm import Session as DbSession

from tests.api import test_d209_another_size_instead as sizes
from tests.api.test_d209_another_size_instead import bazaar  # noqa: F401 (a fixture)
from tests.bazaar import Bazaar
from tests.conftest import error_code


def test_the_order_for_which_another_size_is_kept_is_named(
    bazaar: Bazaar,  # noqa: F811
    db: DbSession,
) -> None:
    its = sizes._sizes(bazaar)
    worn = sizes.Worn(bazaar, its["41"])
    assert worn.report(wish="another_piece", sizes={worn.item: its["42"]}).status_code == 200
    assert worn.shop("answer", way="another_piece").status_code == 200
    path = f"/seller/{bazaar.a_id}/offers/{its['42']}/stock"
    refused = bazaar.a.put(path, json={"on_hand": 0})
    assert (refused.status_code, error_code(refused)) == (409, "stock_below_reserved")
    details = refused.json()["error"]["details"]
    assert details["reserved"] == 1
    assert [(one["order_code"], one["pieces"]) for one in details["orders"]] == [
        (worn.buyer.get(f"{worn.order}?lang=en").json()["code"], 1)
    ]
    # The pair in 41 is with the buyer: nothing of it is kept in the shop, and no order is named for it.
    assert bazaar.a.put(f"/seller/{bazaar.a_id}/offers/{its['41']}/stock", json={"on_hand": 0}).status_code == 200  # fmt: skip

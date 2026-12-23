"""What the database itself keeps of an invitation to a team (D-127).

A plain SQL statement tries to break each rule: a rule that only the code
keeps is not a rule. These tests fail on the database before D-127, which
has no such table.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import Session

from markx.accounts import models as accounts
from markx.core.db import get_engine
from markx.sellers.models import SellerRole
from tests.conftest import ApiClient
from tests.factories import make_seller, staff_client

OPS = "0911000201"
OWNER = "0911000001"
PERSON = "0911000050"
NOW = datetime(2026, 12, 23, 9, tzinfo=UTC)

FIELDS = (
    "id", "kind", "seller_id", "role", "created_by_user_id", "token_hash", "status",
    "created_at", "expires_at", "accepted_by_user_id", "accepted_at", "finished_at",
    "finished_by_user_id", "staff_password_hash", "staff_totp_secret_encrypted", "staff_totp_step",
)  # fmt: skip


@pytest.fixture
def ids(db: Session) -> dict[str, uuid.UUID]:
    """A shop, its owner and another person."""
    _, seller_id = make_seller(staff_client(db, OPS), OWNER)
    ApiClient().sign_in(PERSON)
    db.rollback()
    owner = db.execute(
        text("select user_id from seller_members where seller_id = :id"), {"id": seller_id}
    ).scalar_one()
    person = db.execute(text("select id from users where phone = '+251911000050'")).scalar_one()
    db.rollback()
    return {"seller": uuid.UUID(seller_id), "owner": owner, "person": person}


def _shop_row(ids: dict[str, uuid.UUID], **changes: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": uuid.uuid4(), "kind": "seller_member", "seller_id": ids["seller"],
        "role": "manager", "created_by_user_id": ids["owner"], "token_hash": os.urandom(32),
        "status": "pending", "created_at": NOW, "expires_at": NOW + timedelta(hours=72),
        "accepted_by_user_id": None, "accepted_at": None, "finished_at": None,
        "finished_by_user_id": None, "staff_password_hash": None,
        "staff_totp_secret_encrypted": None, "staff_totp_step": None,
    }  # fmt: skip
    return row | changes


def _staff_row(ids: dict[str, uuid.UUID], **changes: Any) -> dict[str, Any]:
    return _shop_row(ids, kind="staff", seller_id=None, role="support") | changes


def _accepted(ids: dict[str, uuid.UUID], **changes: Any) -> dict[str, Any]:
    return {
        "status": "accepted", "accepted_by_user_id": ids["person"], "accepted_at": NOW,
    } | changes  # fmt: skip


SIGN_IN = {
    "staff_password_hash": "$argon2id$v=19$x", "staff_totp_secret_encrypted": b"enc",
    "staff_totp_step": 59_000_000,
}  # fmt: skip


def _insert(db: Session, row: dict[str, Any]) -> None:
    db.execute(
        text(
            f"insert into team_invitations ({', '.join(FIELDS)}) "
            f"values ({', '.join(f':{name}' for name in FIELDS)})"
        ),
        row,
    )


def test_every_row_an_invitation_really_has_is_accepted(
    db: Session, ids: dict[str, uuid.UUID]
) -> None:
    """Otherwise the refusals below would prove nothing."""
    done = {"finished_at": NOW, "finished_by_user_id": ids["owner"]}
    rows = [
        _shop_row(ids),
        _shop_row(ids, **_accepted(ids)),
        _shop_row(ids, **_accepted(ids, status="confirmed"), **done),
        _shop_row(ids, status="cancelled", **done),
        _shop_row(ids, status="expired", finished_at=NOW, finished_by_user_id=None),
        _staff_row(ids),
        _staff_row(ids, staff_totp_secret_encrypted=b"enc"),
        _staff_row(ids, **_accepted(ids), **SIGN_IN),
        _staff_row(ids, **_accepted(ids, status="confirmed"), **done),
    ]
    for row in rows:
        _insert(db, row)
    db.rollback()


@pytest.mark.parametrize(
    ("kind", "changes", "constraint"),
    [
        ("shop", {"kind": "other"}, "kind_allowed"),
        ("shop", {"seller_id": None}, "shop_for_a_team_member"),
        ("staff", {"seller_id": "seller"}, "shop_for_a_team_member"),
        ("shop", {"role": "owner"}, "role_of_its_kind"),
        ("shop", {"role": "support"}, "role_of_its_kind"),
        ("staff", {"role": "manager"}, "role_of_its_kind"),
        ("shop", {"status": "lost", "finished_at": NOW}, "status_allowed"),
        ("shop", {"expires_at": NOW}, "expires_after_creation"),
        ("shop", {"token_hash": b"short"}, "token_hash_length"),
        ("shop", {"accepted_by_user_id": "person"}, "accepted_by_and_when"),
        ("shop", {"status": "accepted"}, "accepted_by_a_person"),
        ("shop", {"status": "confirmed", "finished_at": NOW}, "accepted_by_a_person"),
        (
            "shop",
            {"status": "accepted", "accepted_by_user_id": "owner", "accepted_at": NOW},
            "never_accepted_by_its_maker",
        ),
        ("shop", {"status": "cancelled"}, "finished_once_settled"),
        ("shop", {"finished_at": NOW}, "finished_once_settled"),
        ("shop", {"staff_totp_secret_encrypted": b"enc"}, "staff_secret_only_while_open"),
        (
            "staff",
            {"status": "expired", "finished_at": NOW, "staff_totp_secret_encrypted": b"enc"},
            "staff_secret_only_while_open",
        ),
        ("staff", {"staff_password_hash": "x"}, "staff_password_only_while_accepted"),
        ("staff", {"staff_totp_step": 1}, "staff_password_only_while_accepted"),
        (
            "staff",
            {"status": "accepted", "accepted_by_user_id": "person", "accepted_at": NOW},
            "accepted_staff_has_its_sign_in",
        ),
    ],
)
def test_the_database_refuses_an_invitation_that_cannot_be(
    db: Session, ids: dict[str, uuid.UUID], kind: str, changes: dict[str, Any], constraint: str
) -> None:
    changes = {
        key: ids[value] if isinstance(value, str) and value in ids else value
        for key, value in changes.items()
    }
    row = _shop_row(ids, **changes) if kind == "shop" else _staff_row(ids, **changes)
    with pytest.raises(IntegrityError, match=f"ck_team_invitations_{constraint}"):
        _insert(db, row)
    db.rollback()


def test_one_token_is_one_link(db: Session, ids: dict[str, uuid.UUID]) -> None:
    row = _shop_row(ids)
    _insert(db, row)
    with pytest.raises(IntegrityError, match="uq_team_invitations_token_hash"):
        _insert(db, _shop_row(ids, token_hash=row["token_hash"]))
    db.rollback()


def test_a_seat_is_removed_by_someone_or_not_at_all(db: Session, ids: dict[str, uuid.UUID]) -> None:
    seat = "update seller_members set {} where seller_id = :seller and role = 'owner'"
    for change, constraint in (
        ("removed_at = now()", "removed_by_and_when"),
        (f"removed_by_user_id = '{ids['person']}'", "removed_by_and_when"),
        (f"removed_at = now(), removed_by_user_id = '{ids['person']}'", "removed_only_when_out"),
    ):
        with pytest.raises(IntegrityError, match=f"ck_seller_members_{constraint}"):
            db.execute(text(seat.format(change)), {"seller": ids["seller"]})
        db.rollback()


def test_the_roles_in_the_table_are_the_roles_in_the_code(migrator_engine: Engine) -> None:
    """The table's own list and the code's must say the same: a shop's roles
    without the owner's, and every staff role."""
    assert set(accounts.SHOP_TEAM_ROLES) == {r.value for r in SellerRole} - {"owner"}
    checks = {
        check["name"]: check["sqltext"]
        for check in inspect(migrator_engine).get_check_constraints("team_invitations")
    }
    text_ = checks["ck_team_invitations_role_of_its_kind"]
    for role in (*accounts.SHOP_TEAM_ROLES, *(r.value for r in accounts.StaffRole)):
        assert f"'{role}'" in text_, role
    assert "'owner'" not in text_


def test_the_readonly_role_cannot_read_invitations(readonly_engine: Engine) -> None:
    """The table may hold a future member of staff's password hash and
    authenticator secret: like `staff_members`, it is not for analysis."""
    with readonly_engine.connect() as connection, pytest.raises(ProgrammingError) as excinfo:
        connection.execute(text("select * from team_invitations limit 1"))
    assert "permission denied" in str(excinfo.value)
    with get_engine().connect() as connection:
        connection.execute(text("select * from team_invitations limit 1"))

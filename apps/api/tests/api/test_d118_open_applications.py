"""Anyone signed in may apply to sell; staff still review every application
(D-118, the founder's decision of 9 December 2026), and the Help page's facts.

Each test here fails on the code before D-118: there an invitation was
required, migration 0030 and `GET /help` did not exist.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffRole
from markx.audit.models import AuditLog
from markx.core import settings_store
from markx.core.brand import BRAND
from markx.core.settings_am import DESCRIPTIONS_AM
from tests.conftest import ApiClient, error_code
from tests.factories import (
    application_body,
    approve_seller,
    staff_client,
    submit_application,
)

# These tests run as MarkX ships: applications open to anyone signed in.
pytestmark = pytest.mark.founders_open_applications

OPS = "0911000200"
ADMIN = "0911000299"
ABEBE = "0911000001"
SARA = "0911000002"

MIGRATION_0030 = (
    Path(__file__).resolve().parents[2]
    / "migrations/versions/20261209_1500_open_seller_applications.py"
)


def _migration_0030() -> ModuleType:
    spec = importlib.util.spec_from_file_location("migration_0030", MIGRATION_0030)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def staff(db: DbSession) -> ApiClient:
    return staff_client(db, OPS, StaffRole.OPERATIONS)


def _signed_in(phone: str) -> ApiClient:
    client = ApiClient()
    client.sign_in(phone)
    return client


def _actions(db: DbSession) -> list[str]:
    return list(db.scalars(select(AuditLog.action).order_by(AuditLog.occurred_at, AuditLog.id)))


# -- anyone signed in may apply ----------------------------------------------------


def test_anyone_signed_in_may_apply_without_an_invitation(db: DbSession) -> None:
    assert settings_store.get_setting(db, "sellers.invite_only") is False
    person = _signed_in(ABEBE)
    assert person.get("/seller/eligibility").json() == {
        "invite_only": False, "invited": False, "may_apply": True, "individual_enabled": False,
        "owes": False,
    }  # fmt: skip
    created = person.post("/seller/applications", json=application_body())
    assert created.status_code == 201, created.text
    assert (created.json()["status"], created.json()["review_state"]) == ("applied", "draft")
    # A second person, never invited either.
    other = _signed_in(SARA)
    second = other.post(
        "/seller/applications",
        json=application_body(tin="0012345679", trade_name="Sara Mobile", contact_phone=SARA),
    )
    assert second.status_code == 201, second.text
    # Nobody was invited, and no invitation was used.
    assert not [a for a in _actions(db) if a.startswith("seller_invitation.")]


def test_a_visitor_and_a_staff_session_still_cannot_apply(db: DbSession) -> None:
    # Open applications mean signed-in people, nobody else.
    assert ApiClient().post("/seller/applications", json=application_body()).status_code == 401
    assert ApiClient().get("/seller/eligibility").status_code == 401
    staff = staff_client(db, OPS, StaffRole.OPERATIONS)
    refused = staff.post("/seller/applications", json=application_body())
    assert error_code(refused) == "seller_session_required"
    # ...while the same request from a signed-in person, never invited, works.
    assert _signed_in(ABEBE).post("/seller/applications", json=application_body()).status_code == (
        201
    )


def test_staff_still_review_every_application_exactly_as_before(
    staff: ApiClient, db: DbSession
) -> None:
    person = _signed_in(ABEBE)
    seller_id = person.post("/seller/applications", json=application_body()).json()["id"]

    # A draft: staff do not see it, and buyers see no shop.
    assert staff.get("/admin/sellers").json() == []
    assert ApiClient().get("/catalog/stores/abebe-phones").status_code == 404

    # Submitting still needs the documents and a payout account...
    assert error_code(person.post(f"/seller/{seller_id}/submit")) == "application_incomplete"
    submit_application(person, seller_id)

    # ...and then it waits in the staff queue, still hidden from buyers.
    [queued] = staff.get("/admin/sellers", params={"review_state": "pending"}).json()
    assert queued["id"] == seller_id
    assert ApiClient().get("/catalog/stores/abebe-phones").status_code == 404
    assert person.get(f"/seller/{seller_id}").json()["status"] == "applied"

    # Only staff open the shop, after checking every document.
    approved = approve_seller(staff, seller_id, level=2)
    assert (approved["status"], approved["review_state"]) == ("active", "approved")
    assert ApiClient().get("/catalog/stores/abebe-phones").status_code == 200
    actions = _actions(db)
    for expected in ("seller.apply", "seller.submit", "seller_document.review", "seller.approve"):
        assert expected in actions
    assert not [a for a in actions if a.startswith("seller_invitation.")]


def test_a_rejected_applicant_may_apply_again_and_is_reviewed_again(
    staff: ApiClient, db: DbSession
) -> None:
    person = _signed_in(ABEBE)
    first = person.post("/seller/applications", json=application_body()).json()["id"]
    submit_application(person, first)
    rejected = staff.post(f"/admin/sellers/{first}/reject", json={"reason": "Licence unreadable"})
    assert rejected.status_code == 200, rejected.text
    # With invitations required, a new invitation was needed (F-05); now it is not.
    again = person.post("/seller/applications", json=application_body(store_slug="abebe-two"))
    assert again.status_code == 201, again.text
    second = again.json()["id"]
    submit_application(person, second)
    queue = staff.get("/admin/sellers", params={"review_state": "pending"}).json()
    assert [row["id"] for row in queue] == [second]


def test_a_super_administrator_can_switch_invitations_on_again(db: DbSession) -> None:
    person = _signed_in(ABEBE)
    assert person.get("/seller/eligibility").json()["may_apply"] is True

    # Operations may not change it; the super administrator may.
    ops = staff_client(db, OPS, StaffRole.OPERATIONS)
    assert ops.put("/admin/settings/sellers.invite_only", json={"value": True}).status_code == 403
    admin = staff_client(db, ADMIN, StaffRole.SUPER_ADMIN)
    switched = admin.put("/admin/settings/sellers.invite_only", json={"value": True})
    assert switched.status_code == 200, switched.text

    assert person.get("/seller/eligibility").json() == {
        "invite_only": True, "invited": False, "may_apply": False, "individual_enabled": False,
        "owes": False,
    }  # fmt: skip
    refused = person.post("/seller/applications", json=application_body())
    assert error_code(refused) == "invitation_required"
    # An invitation works as before.
    assert admin.post("/admin/sellers/invitations", json={"phone": ABEBE}).status_code == 201
    assert person.post("/seller/applications", json=application_body()).status_code == 201

    db.rollback()
    [entry] = db.scalars(
        select(AuditLog).where(
            AuditLog.action == "setting.change", AuditLog.target_id == "sellers.invite_only"
        )
    ).all()
    assert (entry.actor_type, entry.before, entry.after) == (
        "staff", {"value": False}, {"value": True},
    )  # fmt: skip


def test_the_setting_says_so_in_both_languages() -> None:
    spec = settings_store.SETTINGS["sellers.invite_only"]
    assert spec.default is False
    assert "D-118" in spec.description
    assert "anyone signed in may apply" in spec.description
    assert "D-118" in DESCRIPTIONS_AM["sellers.invite_only"]


# -- migration 0030: a server that stored "invitation only" ------------------------


def test_the_migration_turns_a_stored_invitation_switch_off(db: DbSession) -> None:
    # As a server might hold it: staff stored the switch as on.
    db.execute(text("insert into settings (key, value) values ('sellers.invite_only', 'true')"))
    db.commit()
    person = _signed_in(ABEBE)
    assert person.get("/seller/eligibility").json()["may_apply"] is False

    migration = _migration_0030()
    assert migration.open_applications(db.connection()) is True
    db.commit()
    assert migration.open_applications(db.connection()) is False  # once only
    db.commit()

    assert settings_store.get_setting(db, "sellers.invite_only") is False
    [entry] = db.scalars(
        select(AuditLog).where(
            AuditLog.action == "setting.change", AuditLog.target_id == "sellers.invite_only"
        )
    ).all()
    assert (entry.actor_type, entry.actor_user_id, entry.target_type) == ("system", None, "setting")
    assert (entry.before, entry.after) == ({"value": True}, {"value": False})
    assert person.get("/seller/eligibility").json()["may_apply"] is True
    assert person.post("/seller/applications", json=application_body()).status_code == 201


def test_the_migration_leaves_a_stored_off_and_an_unset_switch_alone(db: DbSession) -> None:
    migration = _migration_0030()
    # Never stored: nothing to do, and the code's default (off) applies.
    assert migration.open_applications(db.connection()) is False
    db.commit()
    assert db.scalar(text("select count(*) from settings where key = 'sellers.invite_only'")) == 0
    # Stored off: left as it is.
    db.execute(text("insert into settings (key, value) values ('sellers.invite_only', 'false')"))
    db.commit()
    assert migration.open_applications(db.connection()) is False
    db.commit()
    assert settings_store.get_setting(db, "sellers.invite_only") is False
    assert db.scalar(select(AuditLog.id).where(AuditLog.target_id == "sellers.invite_only")) is None


# -- the Help page -----------------------------------------------------------------


def test_the_help_page_shows_the_support_contact_once_the_founder_fills_it_in(
    db: DbSession,
) -> None:
    visitor = ApiClient()
    first = visitor.get("/help").json()
    assert (first["support_contact"], first["problem_window_hours"]) == ("", 72)

    ops = staff_client(db, OPS, StaffRole.OPERATIONS)
    contact = f"Telegram @{BRAND}SupportExample, 8:00 to 20:00"
    assert ops.put("/admin/settings/support.contact", json={"value": contact}).status_code == 403
    admin = staff_client(db, ADMIN, StaffRole.SUPER_ADMIN)
    too_long = admin.put("/admin/settings/support.contact", json={"value": "x" * 301})
    assert error_code(too_long) == "setting_invalid"
    saved = admin.put("/admin/settings/support.contact", json={"value": contact})
    assert saved.status_code == 200, saved.text
    assert (
        admin.put("/admin/settings/orders.problem_window_hours", json={"value": 48}).status_code
        == 200
    )

    answer = visitor.get("/help")
    assert answer.status_code == 200
    # Nothing else moved with them (the other numbers came with D-142).
    assert answer.json() == {**first, "support_contact": contact, "problem_window_hours": 48}


def test_the_support_contact_is_provisional_in_both_languages() -> None:
    spec = settings_store.SETTINGS["support.contact"]
    assert (spec.default, spec.kind, spec.maximum) == ("", "str", 300)
    assert spec.description.startswith("PROVISIONAL (P-118-1)")
    assert "before going live" in spec.description
    assert DESCRIPTIONS_AM["support.contact"].startswith("ጊዜያዊ (P-118-1)")

"""F-37, option a, decided by the founder (D-127): nobody joins a team by a
typed phone number. A shop's owner or manager, and a super administrator for
MarkX's staff, makes an invitation link for one role; the person accepts it
from their own signed-in account; the one who made the link confirms. Until
the confirmation nothing at all is added.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

import pyotp
import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import Session as UserSession
from markx.accounts.models import StaffMember, StaffRole, TeamInvitation, User
from markx.admin import service as admin_service
from markx.audit.models import AuditLog
from markx.audit.service import Actor
from markx.core import settings_store
from markx.core.brand import BRAND
from markx.core.db import get_session_factory
from markx.notifications.models import Notification
from markx.ops import retention
from markx.sellers import service as sellers
from markx.sellers.models import Seller, SellerMember
from tests.api.test_d121_number_never_connects_telegram import (
    _wait_until_someone_waits_for_a_lock,
)
from tests.conftest import ApiClient, error_code
from tests.factories import (
    INVITED,
    INVITER,
    STAFF_PASSWORD,
    accept_staff_link,
    add_to_team_by_number,
    application_body,
    approve_seller,
    invitation_token,
    invite_seller,
    join_team,
    make_seller,
    make_staff_link,
    make_team_link,
    staff_client,
    staff_code,
    start_application,
    submit_application,
)

ADMIN = "0911000200"
OPS = "0911000201"
OTHER_ADMIN = "0911000202"
OWNER = "0911000001"
OTHER_OWNER = "0911000002"
PERSON = "0911000050"
OTHER_PERSON = "0911000051"
THIRD_PERSON = "0911000052"
HOURS = 72
# A shop that MarkX has not approved, or not any more.
NOT_APPROVED = "status = 'applied', review_state = 'needs_documents', verification_level = 0"


# -- helpers ----------------------------------------------------------------------------------


@pytest.fixture
def ops(db: DbSession) -> ApiClient:
    return staff_client(db, OPS, StaffRole.OPERATIONS)


@pytest.fixture
def shop(ops: ApiClient) -> tuple[ApiClient, str]:
    return make_seller(ops, OWNER)


def _person(phone: str, name: str | None = None) -> ApiClient:
    """Someone signed in to their own account."""
    person = ApiClient()
    person.sign_in(phone)
    if name:
        assert person.patch("/me", json={"name": name}).status_code == 200
    return person


def _with_an_email_address(email: str) -> ApiClient:
    """Someone signed in to an account of their own that has no number."""
    person = ApiClient()
    registered = person.post(
        "/auth/email/register",
        json={"email": email, "password": "a long enough password", "name": "Sara"},
    )
    assert registered.status_code == 201, registered.text
    return person


def _seats(db: DbSession, seats: int) -> None:
    settings_store.set_setting(db, "sellers.starter_seats", seats)
    db.commit()


def _view(person: ApiClient, token: str) -> Any:
    return person.post("/me/team-invitation/view", json={"token": token})


def _accept(person: ApiClient, token: str) -> Any:
    return person.post("/me/team-invitation/accept", json={"token": token, "name": INVITED})


def _decline(person: ApiClient, token: str) -> Any:
    return person.post("/me/team-invitation/decline", json={"token": token})


def _confirm(owner: ApiClient, seller_id: str, invitation_id: str) -> Any:
    return owner.post(f"/seller/{seller_id}/invitations/{invitation_id}/confirm")


def _cancel(owner: ApiClient, seller_id: str, invitation_id: str) -> Any:
    return owner.delete(f"/seller/{seller_id}/invitations/{invitation_id}")


def _room(owner: ApiClient, seller_id: str) -> dict[str, Any]:
    answer = owner.get(f"/seller/{seller_id}/invitations")
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def _shops_of(person: ApiClient) -> list[tuple[str, str]]:
    return [(s["seller_id"], s["role"]) for s in person.get("/me").json()["sellers"]]


def _templates(db: DbSession, phone: str) -> list[str]:
    from markx.core.phone import normalize_phone

    db.rollback()
    return list(
        db.scalars(
            select(Notification.template)
            .join(User, User.id == Notification.user_id)
            .where(User.phone == normalize_phone(phone))
            .order_by(Notification.created_at, Notification.id)
        )
    )


def _audits(db: DbSession, prefix: str = "team_invitation.") -> list[AuditLog]:
    db.rollback()
    return list(
        db.scalars(select(AuditLog).where(AuditLog.action.like(prefix + "%")).order_by(AuditLog.id))
    )


def _row(db: DbSession, invitation_id: str) -> TeamInvitation:
    db.rollback()
    db.expire_all()
    row = db.get(TeamInvitation, invitation_id)
    assert row is not None
    return row


def _let_it_expire(db: DbSession, invitation_id: str) -> None:
    db.execute(
        text(
            "update team_invitations set created_at = created_at - interval '73 hours', "
            "expires_at = expires_at - interval '73 hours' where id = :id"
        ),
        {"id": invitation_id},
    )
    db.commit()


def _hour_with_room(seconds: int = 60) -> None:
    """MarkX counts by the hours of the clock. A test that asks until it is
    refused never starts in the last moments of one, or its count would begin
    again halfway (the kind of bad luck D-126 took out of the older tests)."""
    left = 3600 - time.time() % 3600
    if left < seconds:
        time.sleep(left + 0.1)


def _signed_in_ago(db: DbSession, person: ApiClient, minutes: int) -> None:
    user_id = person.get("/me").json()["id"]
    db.execute(
        update(UserSession)
        .where(UserSession.user_id == uuid.UUID(user_id))
        .values(created_at=func.now() - timedelta(minutes=minutes))
    )
    db.commit()


def _count(db: DbSession, model: Any) -> int:
    db.rollback()
    return int(db.scalar(select(func.count()).select_from(model)) or 0)


def _ended(answer: Any) -> dict[str, Any]:
    """The one answer for every link that no longer works, without the
    request id every answer has its own of."""
    assert answer.status_code == 404, answer.text
    error = dict(answer.json()["error"])
    assert error["code"] == "invitation_ended"
    error.pop("request_id")
    return error


# -- the old way is gone ----------------------------------------------------------------------


def test_nobody_is_added_to_a_shops_team_by_a_typed_phone_number(
    db: DbSession, shop: tuple[ApiClient, str]
) -> None:
    owner, seller_id = shop
    people = _count(db, User)
    answer = owner.post(f"/seller/{seller_id}/members", json={"phone": PERSON, "role": "manager"})
    assert answer.status_code == 405, answer.text
    assert _count(db, User) == people, "a typed number made an account"
    assert len(owner.get(f"/seller/{seller_id}/members").json()) == 1

    # A link is for a role, never for a number, wherever a number is put.
    made = owner.post(f"/seller/{seller_id}/invitations", json={"role": "manager", "phone": PERSON})
    assert made.status_code == 422, "a phone number is not part of an invitation"
    assert _count(db, User) == people


def test_no_member_of_staff_is_made_from_a_typed_phone_number(db: DbSession) -> None:
    admin = staff_client(db, ADMIN)
    people, staff = _count(db, User), _count(db, StaffMember)
    answer = admin.post(
        "/admin/staff",
        json={"phone": PERSON, "name": "Sara", "role": "support", "password": STAFF_PASSWORD},
    )
    assert answer.status_code == 405, answer.text
    assert (_count(db, User), _count(db, StaffMember)) == (people, staff)


# -- the whole way into a shop's team ---------------------------------------------------------


def test_the_whole_way_into_a_shops_team(db: DbSession, shop: tuple[ApiClient, str]) -> None:
    owner, seller_id = shop
    assert owner.patch("/me", json={"name": "Abebe Kebede"}).status_code == 200
    room = _room(owner, seller_id)
    assert (room["can_invite"], room["reason"], room["roles"]) == (True, None, ["manager"])
    assert (room["seats"], room["members"], room["places_free"]) == (2, 1, 1)

    made = owner.post(f"/seller/{seller_id}/invitations?lang=en", json={"role": "manager"})
    assert made.status_code == 201, made.text
    link, invitation = made.json()["link"], made.json()["invitation"]
    assert link.startswith("http://testserver/en/invitation#")
    token = invitation_token(link)
    assert (invitation["role"], invitation["status"], invitation["mine"]) == (
        "manager", "pending", True,
    )  # fmt: skip
    assert invitation["accepted_by"] is None
    row = _row(db, invitation["id"])
    assert row.expires_at - row.created_at == timedelta(hours=HOURS)
    # An open link holds the place: no more links than places.
    room = _room(owner, seller_id)
    assert (room["can_invite"], room["reason"], room["places_free"]) == (
        False, "seat_limit_reached", 0,
    )  # fmt: skip
    # The link is kept only as a keyed hash.
    assert token not in json.dumps(room)
    assert token.encode() not in bytes(row.token_hash)

    # The person has no account yet: they make one, and see who invites them.
    person = _person(PERSON, "Sara Tesfaye")
    seen = _view(person, token)
    assert seen.status_code == 200, seen.text
    assert {key: seen.json()[key] for key in ("kind", "role", "state", "cannot_accept")} == {
        "kind": "seller_member", "role": "manager", "state": "open", "cannot_accept": None,
    }  # fmt: skip
    assert seen.json()["invited_by"] == "Abebe Kebede"
    assert seen.json()["seller_id"] == seller_id
    assert seen.json()["shop_name"]

    accepted = _accept(person, token)
    assert (accepted.status_code, accepted.json()["state"]) == (200, "waiting")
    # Accepted, not confirmed: the person sees and can do nothing.
    assert _shops_of(person) == []
    assert person.get(f"/seller/{seller_id}").status_code == 404
    assert person.get(f"/seller/{seller_id}/members").status_code == 404
    assert db.scalar(select(func.count()).select_from(SellerMember)) == 1

    # The owner sees who accepted, by name and number, and confirms.
    [waiting] = _room(owner, seller_id)["invitations"]
    assert waiting["status"] == "accepted"
    assert waiting["accepted_by"] == {
        "name": "Sara Tesfaye", "phone": "+251911000050", "phone_last4": "0050", "email": None,
    }  # fmt: skip
    assert _templates(db, OWNER)[-1] == "seller.invitation_accepted"
    confirmed = _confirm(owner, seller_id, invitation["id"])
    assert confirmed.status_code == 200, confirmed.text
    assert (confirmed.json()["role"], confirmed.json()["phone"]) == ("manager", "+251911000050")

    assert _shops_of(person) == [(seller_id, "manager")]
    assert person.get(f"/seller/{seller_id}").json()["role"] == "manager"
    assert _templates(db, PERSON)[-1] == "seller.member_added"
    assert _room(owner, seller_id)["invitations"] == []
    assert [entry.action for entry in _audits(db)] == [
        "team_invitation.created", "team_invitation.accepted", "team_invitation.confirmed",
    ]  # fmt: skip
    [added] = [a for a in _audits(db, "seller_member.") if a.action == "seller_member.add"]
    assert added.after == {
        "seller_id": seller_id, "user_id": confirmed.json()["user_id"], "role": "manager",
        "invitation_id": invitation["id"],
    }  # fmt: skip
    # The link's token is in no record, and the used link is dead for anyone.
    for entry in [*_audits(db), added]:
        assert token not in json.dumps([entry.before, entry.after])
    assert _view(person, token).json()["state"] == "joined"
    assert _ended(_view(_person(OTHER_PERSON), token))


def test_a_person_with_an_email_account_keeps_the_one_they_have(
    db: DbSession, shop: tuple[ApiClient, str]
) -> None:
    """The case that began F-37: someone already on MarkX with an email
    address used to get a second account from their phone number."""
    owner, seller_id = shop
    person = _with_an_email_address("sara@example.com")
    people = _count(db, User)
    invitation_id, token = make_team_link(owner, seller_id)
    assert _accept(person, token).status_code == 200
    # An address nobody has confirmed proves nothing about who this is.
    [waiting] = _room(owner, seller_id)["invitations"]
    assert waiting["accepted_by"]["email"] is None
    assert waiting["accepted_by"]["phone"] is None
    db.execute(text("update users set email_confirmed_at = now() where email = 'sara@example.com'"))
    db.commit()
    [waiting] = _room(owner, seller_id)["invitations"]
    assert waiting["accepted_by"]["email"] == "sara@example.com"
    member = _confirm(owner, seller_id, invitation_id).json()
    assert member["phone"] is None
    assert _count(db, User) == people, "a second account was made"
    assert _shops_of(person) == [(seller_id, "manager")]


def test_the_person_gives_a_name_only_when_their_account_has_none(
    db: DbSession, shop: tuple[ApiClient, str]
) -> None:
    """Whoever confirms has to recognise the person: an account made with a
    phone code has no name yet."""
    owner, seller_id = shop
    _seats(db, 3)
    unnamed, named = _person(PERSON), _person(OTHER_PERSON, "Hana")
    for person, given, shown in ((unnamed, "  Sara Tesfaye ", "Sara Tesfaye"),
                                 (named, "Someone Else", "Hana")):  # fmt: skip
        _, token = make_team_link(owner, seller_id)
        accepted = person.post("/me/team-invitation/accept", json={"token": token, "name": given})
        assert accepted.status_code == 200, accepted.text
        assert person.get("/me").json()["name"] == shown
        assert _room(owner, seller_id)["invitations"][-1]["accepted_by"]["name"] == shown
        assert _decline(person, token).status_code == 200
    # Nothing but a name is a name.
    _, token = make_team_link(owner, seller_id)
    for given in ("", "   ", "x" * 101):
        refused = unnamed.post("/me/team-invitation/accept", json={"token": token, "name": given})
        assert error_code(refused) == "validation_failed"


def test_both_sides_of_an_invitation_have_a_name(
    db: DbSession, shop: tuple[ApiClient, str]
) -> None:
    """The founder's rule: the person sees who invites them. An account made
    with Telegram or a phone code has no name, so its owner gives one, in one
    line; the API asks for it, not only the page (P-127-8)."""
    owner, seller_id = shop
    path = f"/seller/{seller_id}/invitations"
    refused = owner.post(path, json={"role": "manager"})
    assert (refused.status_code, error_code(refused)) == (422, "name_required")
    assert _count(db, TeamInvitation) == 0
    made = owner.post(path, json={"role": "manager", "name": "  Almaz \n  Kebede "})
    assert made.status_code == 201, made.text
    assert owner.get("/me").json()["name"] == "Almaz Kebede"
    token = invitation_token(made.json()["link"])

    person = _person(PERSON)
    assert _view(person, token).json()["invited_by"] == "Almaz Kebede"
    bare = person.post("/me/team-invitation/accept", json={"token": token})
    assert (bare.status_code, error_code(bare)) == (422, "name_required")
    assert _view(person, token).json()["state"] == "open"
    taken = person.post(
        "/me/team-invitation/accept", json={"token": token, "name": "Sara\n\nTesfaye"}
    )
    assert taken.status_code == 200, taken.text
    [waiting] = _room(owner, seller_id)["invitations"]
    assert waiting["accepted_by"]["name"] == "Sara Tesfaye"

    # The same among MarkX's staff.
    admin = staff_client(db, ADMIN)
    admin_id = admin.get("/me").json()["id"]
    db.execute(update(User).where(User.id == uuid.UUID(admin_id)).values(name=None))
    db.commit()
    refused = admin.post("/admin/staff/invitations", json={"role": "support"})
    assert (refused.status_code, error_code(refused)) == (422, "name_required")
    staff_id, staff_token = make_staff_link(admin, StaffRole.SUPPORT)
    other = _person(OTHER_PERSON)
    assert _view(other, staff_token).json()["invited_by"] == INVITER
    setup = other.post("/me/team-invitation/staff-setup", json={"token": staff_token}).json()
    body = {
        "token": staff_token, "password": STAFF_PASSWORD,
        "totp_code": pyotp.TOTP(setup["totp_secret"]).now(),
    }  # fmt: skip
    bare = other.post("/me/team-invitation/accept", json=body)
    assert (bare.status_code, error_code(bare)) == (422, "name_required")
    assert _row(db, staff_id).staff_password_hash is None


# -- a link is for one person, for 72 hours, and can be cancelled ------------------------------


def test_a_link_works_for_one_person_and_every_dead_link_answers_alike(
    db: DbSession, shop: tuple[ApiClient, str]
) -> None:
    owner, seller_id = shop
    _seats(db, 6)
    first, second = _person(PERSON), _person(OTHER_PERSON)

    _, taken = make_team_link(owner, seller_id)
    assert _accept(first, taken).status_code == 200
    declined_id, declined = make_team_link(owner, seller_id)
    assert _decline(first, declined).status_code == 200
    cancelled_id, cancelled = make_team_link(owner, seller_id)
    assert _cancel(owner, seller_id, cancelled_id).status_code == 200
    old_id, old = make_team_link(owner, seller_id)
    _let_it_expire(db, old_id)
    never = "0" * 64

    answers = [_ended(_view(second, token)) for token in (taken, declined, cancelled, old, never)]
    answers += [
        _ended(_accept(second, token)) for token in (taken, declined, cancelled, old, never)
    ]
    answers += [_ended(_decline(second, token)) for token in (taken, cancelled, old, never)]
    assert all(answer == answers[0] for answer in answers), answers
    # The one who accepted still sees where they stand.
    assert _view(first, taken).json()["state"] == "waiting"
    assert _shops_of(second) == []
    # An address with no link, or something else in it, is refused as itself.
    for token in ("", "short", "0" * 63, "g" * 64):
        assert error_code(_view(second, token)) == "validation_failed"
    # Declined twice is declined (the first answer was lost).
    assert _decline(first, declined).status_code == 200
    assert _row(db, declined_id).status == "declined"


def test_an_invitation_ends_after_72_hours_and_the_place_is_free_again(
    db: DbSession, shop: tuple[ApiClient, str]
) -> None:
    owner, seller_id = shop
    person = _person(PERSON)
    invitation_id, token = make_team_link(owner, seller_id)
    row = _row(db, invitation_id)
    assert (row.expires_at - row.created_at).total_seconds() == HOURS * 3600
    assert _accept(person, token).status_code == 200
    _let_it_expire(db, invitation_id)

    # The acceptance ended with it: it cannot be confirmed late.
    _ended(_view(person, token))
    late = _confirm(owner, seller_id, invitation_id)
    assert (late.status_code, error_code(late)) == (409, "invitation_over")
    assert _shops_of(person) == []
    room = _room(owner, seller_id)
    assert (room["invitations"], room["can_invite"], room["places_free"]) == ([], True, 1)


def test_the_time_a_link_works_is_a_setting(db: DbSession, shop: tuple[ApiClient, str]) -> None:
    owner, seller_id = shop
    settings_store.set_setting(db, "auth.invitation_link_hours", 24)
    db.commit()
    invitation_id, _ = make_team_link(owner, seller_id)
    row = _row(db, invitation_id)
    assert (row.expires_at - row.created_at).total_seconds() == 24 * 3600


def test_the_maker_cancels_a_link_and_an_acceptance_ends_with_it(
    db: DbSession, shop: tuple[ApiClient, str]
) -> None:
    owner, seller_id = shop
    _seats(db, 3)
    first, second = _person(PERSON), _person(OTHER_PERSON)
    open_id, open_token = make_team_link(owner, seller_id)
    waiting_id, waiting_token = make_team_link(owner, seller_id)
    assert _accept(second, waiting_token).status_code == 200

    for invitation_id, token, person in (
        (open_id, open_token, first),
        (waiting_id, waiting_token, second),
    ):
        assert _cancel(owner, seller_id, invitation_id).status_code == 200
        assert _cancel(owner, seller_id, invitation_id).status_code == 200, "twice is cancelled"
        _ended(_view(person, token))
        _ended(_accept(person, token))
        refused = _confirm(owner, seller_id, invitation_id)
        assert (refused.status_code, error_code(refused)) == (409, "invitation_over")
    assert _shops_of(first) == _shops_of(second) == []
    # Only the person who was waiting is told.
    assert "invitation.not_confirmed" in _templates(db, OTHER_PERSON)
    assert "invitation.not_confirmed" not in _templates(db, PERSON)
    assert _room(owner, seller_id)["places_free"] == 2

    # A confirmed invitation is not cancelled any more: the person is in.
    member = join_team(owner, seller_id, first)
    confirmed_id = db.scalar(select(TeamInvitation.id).where(TeamInvitation.status == "confirmed"))
    refused = _cancel(owner, seller_id, str(confirmed_id))
    assert (refused.status_code, error_code(refused)) == (409, "invitation_already_confirmed")
    assert member["id"] in [m["id"] for m in owner.get(f"/seller/{seller_id}/members").json()]


def test_a_person_declines_or_takes_an_acceptance_back(
    db: DbSession, shop: tuple[ApiClient, str]
) -> None:
    owner, seller_id = shop
    person = _person(PERSON)
    for accept_first in (False, True):
        invitation_id, token = make_team_link(owner, seller_id)
        if accept_first:
            assert _accept(person, token).status_code == 200
        assert _decline(person, token).status_code == 200
        _ended(_view(person, token))
        _ended(_accept(person, token))
        refused = _confirm(owner, seller_id, invitation_id)
        assert (refused.status_code, error_code(refused)) == (409, "invitation_over")
        assert _room(owner, seller_id)["invitations"] == []
        assert _shops_of(person) == []
    declined = [entry.after for entry in _audits(db) if entry.action.endswith("declined")]
    assert [after["after_accepting"] for after in declined if after] == [False, True]


# -- who may do what ----------------------------------------------------------------------------


def test_only_its_maker_confirms_an_invitation(db: DbSession, shop: tuple[ApiClient, str]) -> None:
    owner, seller_id = shop
    _seats(db, 5)
    manager = _person(OTHER_PERSON)
    join_team(owner, seller_id, manager)
    person = _person(PERSON)
    invitation_id, token = make_team_link(owner, seller_id)
    assert _accept(person, token).status_code == 200

    refused = _confirm(manager, seller_id, invitation_id)
    assert (refused.status_code, error_code(refused)) == (403, "invitation_not_yours")
    # Only whoever made the link sees who accepted: the person was told so.
    # Everyone else who manages the team sees that somebody did.
    [listed] = _room(manager, seller_id)["invitations"]
    assert (listed["mine"], listed["invited_by"]) == (False, INVITER)
    assert (listed["status"], listed["accepted_by"]) == ("accepted", None)
    assert listed["accepted_at"] is not None
    room = json.dumps(_room(manager, seller_id))
    assert INVITED not in room
    assert PERSON[-6:] not in room
    [own] = _room(owner, seller_id)["invitations"]
    assert own["accepted_by"]["name"] == INVITED
    assert _shops_of(person) == []
    # A manager may make and confirm their own, and cancel anyone's.
    mine_id, mine = make_team_link(manager, seller_id)
    third = _person(THIRD_PERSON)
    assert _accept(third, mine).status_code == 200
    assert _confirm(manager, seller_id, mine_id).status_code == 200
    assert _shops_of(third) == [(seller_id, "manager")]
    assert _cancel(manager, seller_id, invitation_id).status_code == 200
    _ended(_view(person, token))


def test_the_links_of_a_manager_who_leaves_end_with_that(
    db: DbSession, shop: tuple[ApiClient, str]
) -> None:
    """Nobody else could confirm them, and each would go on holding a place."""
    owner, seller_id = shop
    _seats(db, 5)
    person, other = _person(PERSON), _person(THIRD_PERSON)
    manager = _person(OTHER_PERSON)
    for by_themselves in (True, False):
        member = join_team(owner, seller_id, manager)
        waiting_id, waiting = make_team_link(manager, seller_id)
        open_id, _ = make_team_link(manager, seller_id)
        owners_id, owners = make_team_link(owner, seller_id)
        assert _accept(person, waiting).status_code == 200
        remover = manager if by_themselves else owner
        path = f"/seller/{seller_id}/members/{member['id']}"
        assert remover.delete(path).status_code == 200
        assert [_row(db, i).status for i in (waiting_id, open_id)] == ["cancelled", "cancelled"]
        _ended(_view(person, waiting))
        assert _templates(db, PERSON)[-1] == "invitation.not_confirmed"
        # The owner's own link lives on, and only it holds a place.
        assert _row(db, owners_id).status == "pending"
        room = _room(owner, seller_id)
        assert (room["places_free"], len(room["invitations"])) == (3, 1)
        assert _view(other, owners).json()["state"] == "open"
        assert _cancel(owner, seller_id, owners_id).status_code == 200


@pytest.mark.parametrize("asked", ["a link", "a confirmation", "a cancellation", "the way back"])
def test_a_manager_taken_off_the_team_while_their_request_waits_does_nothing_more(
    db: DbSession, shop: tuple[ApiClient, str], asked: str
) -> None:
    """The request saw them in the team and then waited for the shop's row,
    which the owner's request held to take them off it. This order of events is
    made on purpose: at the same moment it hardly ever comes by chance."""
    owner, seller_id = shop
    _seats(db, 6)
    manager, person = _person(OTHER_PERSON), _person(PERSON)
    member = join_team(owner, seller_id, manager)
    base = f"/seller/{seller_id}"
    method, path = "POST", f"{base}/invitations"
    owners_id, _ = make_team_link(owner, seller_id)
    if asked == "a confirmation":
        invitation_id, token = make_team_link(manager, seller_id)
        assert _accept(person, token).status_code == 200
        path = f"{path}/{invitation_id}/confirm"
    elif asked == "a cancellation":
        method, path = "DELETE", f"{path}/{owners_id}"
    elif asked == "the way back":
        gone = join_team(owner, seller_id, person)
        assert manager.delete(f"{base}/members/{gone['id']}").status_code == 200
        path = f"{base}/members/{gone['id']}/restore"
    owner_id = uuid.UUID(owner.get("/me").json()["id"])

    with ThreadPoolExecutor(max_workers=1) as pool, get_session_factory()() as removing:
        seller = removing.get(Seller, uuid.UUID(seller_id))
        assert seller is not None
        acting = removing.scalar(
            select(SellerMember).where(
                SellerMember.seller_id == seller.id, SellerMember.user_id == owner_id
            )
        )
        assert acting is not None
        sellers.remove_member(
            removing, Actor(type="user", user_id=owner_id), seller, acting, uuid.UUID(member["id"])
        )
        body = {"role": "manager"} if method == "POST" else None
        asking = pool.submit(manager.request, method, path, json=body)
        _wait_until_someone_waits_for_a_lock(db)
        removing.commit()
        answer = asking.result(timeout=30)
    # What their next request would be told, too.
    assert (answer.status_code, error_code(answer)) == (404, "seller_not_found"), answer.text
    assert manager.get(base).status_code == 404
    # Nothing was made, confirmed, ended or put back by them.
    assert _shops_of(person) == []
    assert [i["id"] for i in _room(owner, seller_id)["invitations"]] == [owners_id]
    assert len(owner.get(f"{base}/members").json()) == 1


def test_a_confirmed_link_says_nothing_once_the_person_has_left(
    db: DbSession, shop: tuple[ApiClient, str]
) -> None:
    owner, seller_id = shop
    person = _person(PERSON)
    invitation_id, token = make_team_link(owner, seller_id)
    assert _accept(person, token).status_code == 200
    member = _confirm(owner, seller_id, invitation_id).json()
    assert _view(person, token).json()["state"] == "joined"
    assert owner.delete(f"/seller/{seller_id}/members/{member['id']}").status_code == 200
    _ended(_view(person, token))
    _ended(_accept(person, token))
    # The confirmation, sent again after its answer was lost, brings nobody back.
    late = _confirm(owner, seller_id, invitation_id)
    assert (late.status_code, error_code(late)) == (409, "invitation_over")
    assert _shops_of(person) == []


def test_another_shop_never_sees_or_touches_an_invitation(
    db: DbSession, ops: ApiClient, shop: tuple[ApiClient, str]
) -> None:
    owner, seller_id = shop
    other, other_id = make_seller(ops, OTHER_OWNER, tin="0099999999", trade_name="Other")
    person = _person(PERSON)
    invitation_id, token = make_team_link(owner, seller_id)
    assert _accept(person, token).status_code == 200
    assert _room(other, other_id)["invitations"] == []
    for refused in (
        _confirm(other, other_id, invitation_id),
        _cancel(other, other_id, invitation_id),
        _confirm(other, seller_id, invitation_id),
        _cancel(other, seller_id, invitation_id),
        other.get(f"/seller/{seller_id}/invitations"),
        other.post(f"/seller/{seller_id}/invitations", json={"role": "manager"}),
    ):
        assert refused.status_code == 404, refused.text
    assert _row(db, invitation_id).status == "accepted"
    # Someone who is in no team at all gets the same answers.
    for path in ("invitations", "members"):
        assert person.get(f"/seller/{seller_id}/{path}").status_code == 404


def test_nobody_accepts_their_own_link(shop: tuple[ApiClient, str]) -> None:
    owner, seller_id = shop
    _, token = make_team_link(owner, seller_id)
    assert _view(owner, token).json()["state"] == "made_by_you"
    refused = _accept(owner, token)
    assert (refused.status_code, error_code(refused)) == (409, "own_invitation")
    _ended(_decline(owner, token))


def test_someone_already_in_the_team_is_not_added_twice(
    db: DbSession, shop: tuple[ApiClient, str]
) -> None:
    owner, seller_id = shop
    _seats(db, 6)
    manager = _person(PERSON)
    join_team(owner, seller_id, manager)
    _, token = make_team_link(owner, seller_id)
    assert _view(manager, token).json()["cannot_accept"] == "already_member"
    refused = _accept(manager, token)
    assert (refused.status_code, error_code(refused)) == (409, "already_member")
    # Accepted before they joined another way: the confirmation says so.
    late_id, late = make_team_link(owner, seller_id)
    person = _person(OTHER_PERSON)
    assert _accept(person, late).status_code == 200
    again_id, again = make_team_link(owner, seller_id)
    assert _accept(person, again).status_code == 200
    assert _confirm(owner, seller_id, late_id).status_code == 200
    refused = _confirm(owner, seller_id, again_id)
    assert (refused.status_code, error_code(refused)) == (409, "already_member")


def test_staff_powers_and_ones_own_account_stay_apart(
    db: DbSession, shop: tuple[ApiClient, str]
) -> None:
    """A staff session never answers an invitation: staff and seller powers
    never mix in one session (blueprint C.1)."""
    owner, seller_id = shop
    _, token = make_team_link(owner, seller_id)
    admin = staff_client(db, ADMIN)
    for answer in (_view(admin, token), _accept(admin, token), _decline(admin, token)):
        assert (answer.status_code, error_code(answer)) == (403, "customer_session_required")


# -- which roles, which shops, how many --------------------------------------------------------


def test_only_the_roles_that_can_be_given_are_offered_and_taken(
    shop: tuple[ApiClient, str],
) -> None:
    owner, seller_id = shop
    assert _room(owner, seller_id)["roles"] == ["manager"]
    for role in ("catalogue", "orders", "finance"):
        refused = owner.post(f"/seller/{seller_id}/invitations", json={"role": role})
        assert (refused.status_code, error_code(refused)) == (422, "role_not_available")
    for role in ("owner", "admin", "super_admin"):
        refused = owner.post(f"/seller/{seller_id}/invitations", json={"role": role})
        assert (refused.status_code, error_code(refused)) == (422, "validation_failed")
    assert _room(owner, seller_id)["invitations"] == []


def test_a_role_withdrawn_meanwhile_is_not_given_at_the_confirmation(
    monkeypatch: pytest.MonkeyPatch, shop: tuple[ApiClient, str]
) -> None:
    from markx.sellers import service
    from markx.sellers.models import SellerRole

    owner, seller_id = shop
    invitation_id, token = make_team_link(owner, seller_id)
    person = _person(PERSON)
    assert _accept(person, token).status_code == 200
    monkeypatch.setattr(service, "RELEASE_1_SELLER_ROLES", frozenset({SellerRole.OWNER}))
    refused = _confirm(owner, seller_id, invitation_id)
    assert (refused.status_code, error_code(refused)) == (422, "role_not_available")
    assert _shops_of(person) == []


def test_a_shop_not_approved_and_an_individual_seller_invite_nobody(
    db: DbSession, ops: ApiClient
) -> None:
    applicant, draft_id = start_application(ops, OTHER_OWNER, tin="0099999999")
    settings_store.set_setting(db, "sellers.individual_enabled", True)
    db.commit()
    invite_seller(ops, OWNER)
    individual = _person(OWNER)
    opened = individual.post(
        "/seller/applications",
        json=application_body(kind="individual", tin=None, licence_number=None),
    )
    assert opened.status_code == 201, opened.text
    alone_id = str(opened.json()["id"])
    submit_application(individual, alone_id)
    approve_seller(ops, alone_id, level=1)

    for owner, seller_id, code in (
        (applicant, draft_id, "member_needs_approved_shop"),
        (individual, alone_id, "individual_has_no_team"),
    ):
        room = _room(owner, seller_id)
        assert (room["can_invite"], room["reason"]) == (False, code)
        refused = owner.post(f"/seller/{seller_id}/invitations", json={"role": "manager"})
        assert (refused.status_code, error_code(refused)) == (409, code)


def test_a_shop_closed_meanwhile_lets_nobody_in(db: DbSession, shop: tuple[ApiClient, str]) -> None:
    owner, seller_id = shop
    invitation_id, token = make_team_link(owner, seller_id)
    person = _person(PERSON)
    assert _accept(person, token).status_code == 200
    assert owner.post(f"/seller/{seller_id}/close").status_code == 200
    # The person's link ends with the shop, and says nothing about why.
    _ended(_view(person, token))
    refused = _confirm(owner, seller_id, invitation_id)
    assert (refused.status_code, error_code(refused)) == (403, "seller_closed")
    assert db.scalar(select(func.count()).select_from(SellerMember)) == 1


@pytest.mark.parametrize("change", ["status = 'closed'", NOT_APPROVED, "kind = 'individual'"])
def test_a_link_to_a_shop_that_takes_nobody_any_more_cannot_be_accepted(
    db: DbSession, shop: tuple[ApiClient, str], change: str
) -> None:
    """Asked at the acceptance itself, also when the page was opened before."""
    owner, seller_id = shop
    invitation_id, token = make_team_link(owner, seller_id)
    person = _person(PERSON)
    assert _view(person, token).json()["state"] == "open"
    db.execute(text(f"update sellers set {change} where id = :id"), {"id": seller_id})
    db.commit()
    _ended(_accept(person, token))
    assert _row(db, invitation_id).status == "pending"


def test_an_open_link_holds_a_place(db: DbSession, shop: tuple[ApiClient, str]) -> None:
    owner, seller_id = shop
    first_id, _ = make_team_link(owner, seller_id)
    refused = owner.post(f"/seller/{seller_id}/invitations", json={"role": "manager"})
    assert (refused.status_code, error_code(refused)) == (409, "seat_limit_reached")
    _seats(db, 3)
    second_id, second = make_team_link(owner, seller_id)
    person = _person(PERSON)
    assert _accept(person, second).status_code == 200
    # Fewer places since the link was made: the confirmation checks again.
    _seats(db, 1)
    refused = _confirm(owner, seller_id, second_id)
    assert (refused.status_code, error_code(refused)) == (409, "seat_limit_reached")
    assert _shops_of(person) == []
    # The place this very invitation holds is its own: two places, the owner
    # and the person who accepted, whatever other link is still open.
    _seats(db, 2)
    assert _confirm(owner, seller_id, second_id).status_code == 200
    assert _shops_of(person) == [(seller_id, "manager")]
    # And the other link leads nowhere now that the places are taken.
    late = _person(OTHER_PERSON)
    assert _row(db, first_id).status == "pending"
    refused = owner.post(f"/seller/{seller_id}/invitations", json={"role": "manager"})
    assert (refused.status_code, error_code(refused)) == (409, "seat_limit_reached")
    assert _shops_of(late) == []


# -- the way back after removing the wrong person ----------------------------------------------


def test_whoever_removed_someone_puts_them_back_for_a_short_while(
    db: DbSession, shop: tuple[ApiClient, str]
) -> None:
    owner, seller_id = shop
    manager = _person(PERSON)
    member = join_team(owner, seller_id, manager)
    assert owner.delete(f"/seller/{seller_id}/members/{member['id']}").status_code == 200
    assert _shops_of(manager) == []

    back = owner.post(f"/seller/{seller_id}/members/{member['id']}/restore")
    assert back.status_code == 200, back.text
    assert (back.json()["id"], back.json()["role"]) == (member["id"], "manager")
    assert _shops_of(manager) == [(seller_id, "manager")]
    # Twice is once (the first answer was lost).
    again = owner.post(f"/seller/{seller_id}/members/{member['id']}/restore")
    assert (again.status_code, again.json()["id"]) == (200, member["id"])
    assert [a.action for a in _audits(db, "seller_member.")] == [
        "seller_member.add", "seller_member.remove", "seller_member.restore",
    ]  # fmt: skip


def test_the_way_back_has_its_limits(db: DbSession, shop: tuple[ApiClient, str]) -> None:
    owner, seller_id = shop
    _seats(db, 3)
    manager, other = _person(PERSON), _person(OTHER_PERSON)
    member = join_team(owner, seller_id, manager)
    join_team(owner, seller_id, other)
    path = f"/seller/{seller_id}/members/{member['id']}"

    def refused(who: ApiClient) -> None:
        answer = who.post(f"{path}/restore")
        assert (answer.status_code, error_code(answer)) == (409, "member_back_over"), answer.text
        assert _shops_of(manager) == []

    # Someone who left by themselves is never put back without them.
    assert manager.delete(path).status_code == 200
    refused(owner)
    # Removed by the owner: only the owner, and only for a short while.
    member = join_team(owner, seller_id, manager)
    path = f"/seller/{seller_id}/members/{member['id']}"
    assert owner.delete(path).status_code == 200
    refused(other)
    db.execute(
        text(
            "update seller_members set removed_at = removed_at - interval '11 minutes' "
            "where id = :id"
        ),
        {"id": member["id"]},
    )
    db.commit()
    refused(owner)
    # No place left: an open link holds one.
    member = join_team(owner, seller_id, manager)
    path = f"/seller/{seller_id}/members/{member['id']}"
    assert owner.delete(path).status_code == 200
    make_team_link(owner, seller_id)
    full = owner.post(f"{path}/restore")
    assert (full.status_code, error_code(full)) == (409, "seat_limit_reached")
    # Not a member of this shop at all.
    nobody = owner.post(f"/seller/{seller_id}/members/{uuid.uuid4()}/restore")
    assert (nobody.status_code, error_code(nobody)) == (404, "member_not_found")


def test_the_way_back_follows_the_rules_for_a_new_person(
    db: DbSession, shop: tuple[ApiClient, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """What a new link would be refused for, the way back is refused for too."""
    from markx.sellers.models import SellerRole

    owner, seller_id = shop
    manager = _person(PERSON)
    member = join_team(owner, seller_id, manager)
    path = f"/seller/{seller_id}/members/{member['id']}"
    assert owner.delete(path).status_code == 200

    def refused(status: int, code: str) -> None:
        answer = owner.post(f"{path}/restore")
        assert (answer.status_code, error_code(answer)) == (status, code), answer.text
        assert _shops_of(manager) == []

    def change(table: str, values: str, row_id: str) -> None:
        db.execute(text(f"update {table} set {values} where id = :id"), {"id": row_id})
        db.commit()

    # An account that was blocked or deleted meanwhile joins no team.
    for status in ("blocked", "deleted"):
        change("users", f"status = '{status}'", member["user_id"])
        answer = owner.post(f"{path}/restore")
        assert (answer.status_code, error_code(answer)) == (409, "member_back_over")
    change("users", "status = 'active'", member["user_id"])
    change("sellers", NOT_APPROVED, seller_id)
    refused(409, "member_needs_approved_shop")
    change(
        "sellers", "status = 'active', review_state = 'approved', verification_level = 2", seller_id
    )
    with monkeypatch.context() as patched:
        patched.setattr(sellers, "RELEASE_1_SELLER_ROLES", frozenset({SellerRole.OWNER}))
        refused(422, "role_not_available")
    assert owner.post(f"{path}/restore").status_code == 200
    assert _shops_of(manager) == [(seller_id, "manager")]


def test_the_owner_is_never_restored_or_removed(db: DbSession, shop: tuple[ApiClient, str]) -> None:
    owner, seller_id = shop
    [mine] = owner.get(f"/seller/{seller_id}/members").json()
    assert owner.post(f"/seller/{seller_id}/members/{mine['id']}/restore").status_code == 200
    assert db.scalar(select(func.count()).select_from(SellerMember)) == 1


# -- the limits -------------------------------------------------------------------------------


def test_links_are_limited_for_each_shop(db: DbSession, shop: tuple[ApiClient, str]) -> None:
    """Twenty an hour for one shop, whoever makes them: neither the owner nor
    the manager comes near a limit of their own here."""
    owner, seller_id = shop
    _seats(db, 50)
    manager = _person(OTHER_PERSON)
    join_team(owner, seller_id, manager)  # the first of the twenty
    _hour_with_room()
    ratelimited = 0
    for number in range(22):
        answer = (owner if number % 2 else manager).post(
            f"/seller/{seller_id}/invitations", json={"role": "manager", "name": INVITER}
        )
        if answer.status_code == 429:
            assert error_code(answer) == "rate_limited"
            ratelimited += 1
        else:
            assert answer.status_code == 201, answer.text
            assert not ratelimited, "made after the limit"
    # The first one counts too, unless a new hour began after it.
    assert ratelimited in (2, 3)


def test_links_are_limited_for_each_maker(db: DbSession) -> None:
    """Twenty an hour for one person. Among MarkX's staff, where no shop is
    counted, it is the only limit; another administrator is not held up."""
    admin, other = staff_client(db, ADMIN), staff_client(db, OTHER_ADMIN)
    _hour_with_room()
    for _ in range(20):
        make_staff_link(admin, StaffRole.SUPPORT)
    refused = admin.post("/admin/staff/invitations", json={"role": "support"})
    assert (refused.status_code, error_code(refused)) == (429, "rate_limited")
    make_staff_link(other, StaffRole.SUPPORT)
    assert _count(db, TeamInvitation) == 21


def test_looking_at_links_is_limited_for_each_person(shop: tuple[ApiClient, str]) -> None:
    person = _person(PERSON)
    _hour_with_room()
    answers = [_view(person, f"{n:064x}").status_code for n in range(61)]
    assert answers == [404] * 60 + [429]


@pytest.mark.parametrize("path", ["accept", "decline", "staff-setup"])
def test_answering_counts_with_the_looking(shop: tuple[ApiClient, str], path: str) -> None:
    """Whoever tries links by the thousand is stopped whichever way they do."""
    person = _person(PERSON)
    _hour_with_room()
    answers = [
        person.post(f"/me/team-invitation/{path}", json={"token": f"{n:064x}"}).status_code
        for n in range(61)
    ]
    assert answers == [404] * 60 + [429]
    assert _view(person, f"{99:064x}").status_code == 429


# -- an account that is not there any more ------------------------------------------------------


@pytest.mark.parametrize("status", ["blocked", "deleted"])
def test_a_blocked_or_deleted_account_joins_no_team(
    db: DbSession, shop: tuple[ApiClient, str], status: str
) -> None:
    owner, seller_id = shop
    invitation_id, token = make_team_link(owner, seller_id)
    person = _person(PERSON)
    assert _accept(person, token).status_code == 200
    db.execute(
        text("update users set status = :status where phone = '+251911000050'"), {"status": status}
    )
    db.commit()
    refused = _confirm(owner, seller_id, invitation_id)
    assert (refused.status_code, error_code(refused)) == (409, "invitation_over")
    assert db.scalar(select(func.count()).select_from(SellerMember)) == 1
    # Over is over: it is not offered for confirmation, and holds no place.
    room = _room(owner, seller_id)
    assert (room["invitations"], room["places_free"], room["can_invite"]) == ([], 1, True)
    make_team_link(owner, seller_id)


# -- MarkX's staff -------------------------------------------------------------------------------


def test_the_whole_way_to_markxs_staff(db: DbSession) -> None:
    admin = staff_client(db, ADMIN)
    assert admin.patch("/me", json={"name": "Admin"}).status_code in (200, 403)
    invitation_id, token = make_staff_link(admin, StaffRole.SUPPORT)
    person = _person(PERSON, "Sara")
    seen = _view(person, token).json()
    assert (seen["kind"], seen["role"], seen["shop_name"], seen["state"]) == (
        "staff", "support", None, "open",
    )  # fmt: skip
    # Accepting needs an authenticator first, then a real password and code.
    refused = person.post(
        "/me/team-invitation/accept",
        json={"token": token, "password": STAFF_PASSWORD, "totp_code": "123456"},
    )
    assert (refused.status_code, error_code(refused)) == (409, "staff_setup_missing")
    setup = person.post("/me/team-invitation/staff-setup", json={"token": token}).json()
    secret = setup["totp_secret"]
    assert setup["provisioning_uri"].startswith("otpauth://totp/")
    for body, code in (
        ({"password": "short", "totp_code": pyotp.TOTP(secret).now()}, "password_too_short"),
        ({"password": STAFF_PASSWORD, "totp_code": "000000"}, "staff_code_invalid"),
        ({}, "password_too_short"),
    ):
        refused = person.post("/me/team-invitation/accept", json={"token": token, **body})
        assert (refused.status_code, error_code(refused)) == (422, code)
    accepted, secret = accept_staff_link(person, token)
    assert (accepted.status_code, accepted.json()["state"]) == (200, "waiting"), accepted.text

    # Nobody is staff yet: no password, no code, no right.
    refused = ApiClient().post(
        "/auth/staff/sign-in",
        json={"phone": PERSON, "password": STAFF_PASSWORD, "totp_code": staff_code(secret)},
    )
    assert refused.status_code == 401
    assert _count(db, StaffMember) == 1
    # The administrator sees who it is, and never the password or the secret.
    listed = admin.get("/admin/staff/invitations").json()
    assert [row["accepted_by"] for row in listed] == [
        {"name": "Sara", "phone": None, "phone_last4": "0050", "email": None}
    ]
    assert secret not in admin.get("/admin/staff/invitations").text
    assert STAFF_PASSWORD not in admin.get("/admin/staff/invitations").text
    assert _templates(db, ADMIN)[-1] == "staff.invitation_accepted"

    confirmed = admin.post(f"/admin/staff/invitations/{invitation_id}/confirm")
    assert confirmed.status_code == 200, confirmed.text
    assert (confirmed.json()["role"], confirmed.json()["phone_last4"]) == ("support", "0050")
    assert secret not in confirmed.text
    assert _templates(db, PERSON)[-1] == "staff.invitation_confirmed"
    # The code that proved the authenticator is used up; the next one works.
    member = ApiClient()
    signed_in = member.post(
        "/auth/staff/sign-in",
        json={"phone": PERSON, "password": STAFF_PASSWORD, "totp_code": staff_code(secret)},
    )
    assert signed_in.status_code == 200, signed_in.text
    assert member.get("/admin/staff").status_code == 403, "support does not manage staff"
    [created] = [
        entry
        for entry in _audits(db, "staff.")
        if entry.action == "staff.create" and "invitation_id" in (entry.after or {})
    ]
    assert created.after == {
        "role": "support", "user_id": confirmed.json()["user_id"], "invitation_id": invitation_id,
    }  # fmt: skip
    assert _row(db, invitation_id).staff_password_hash is None


def test_the_code_that_proved_the_authenticator_is_not_taken_again(db: DbSession) -> None:
    admin = staff_client(db, ADMIN)
    invitation_id, token = make_staff_link(admin, StaffRole.SUPPORT)
    person = _person(PERSON)
    setup = person.post("/me/team-invitation/staff-setup", json={"token": token}).json()
    code = pyotp.TOTP(setup["totp_secret"]).now()
    accepted = person.post(
        "/me/team-invitation/accept",
        json={"token": token, "name": INVITED, "password": STAFF_PASSWORD, "totp_code": code},
    )
    assert accepted.status_code == 200, accepted.text
    assert admin.post(f"/admin/staff/invitations/{invitation_id}/confirm").status_code == 200
    replayed = ApiClient().post(
        "/auth/staff/sign-in", json={"phone": PERSON, "password": STAFF_PASSWORD, "totp_code": code}
    )
    assert replayed.status_code == 401


def test_what_a_future_member_of_staff_chose_never_outlives_the_invitation(
    db: DbSession,
) -> None:
    admin = staff_client(db, ADMIN)
    person = _person(PERSON)

    def waiting() -> tuple[str, str]:
        invitation_id, token = make_staff_link(admin, StaffRole.SUPPORT)
        accepted, _ = accept_staff_link(person, token)
        assert accepted.status_code == 200, accepted.text
        row = _row(db, invitation_id)
        assert row.staff_password_hash
        assert row.staff_totp_secret_encrypted
        return invitation_id, token

    def cleared(invitation_id: str, status: str) -> None:
        row = _row(db, invitation_id)
        assert row.status == status
        assert (row.staff_password_hash, row.staff_totp_secret_encrypted, row.staff_totp_step) == (
            None, None, None,
        )  # fmt: skip

    declined_id, token = waiting()
    assert _decline(person, token).status_code == 200
    cleared(declined_id, "declined")
    cancelled_id, _ = waiting()
    assert admin.delete(f"/admin/staff/invitations/{cancelled_id}").status_code == 200
    cleared(cancelled_id, "cancelled")
    expired_id, _ = waiting()
    _let_it_expire(db, expired_id)
    retention.prune(db, datetime.now(UTC))
    db.commit()
    cleared(expired_id, "expired")
    confirmed_id, _ = waiting()
    assert admin.post(f"/admin/staff/invitations/{confirmed_id}/confirm").status_code == 200
    cleared(confirmed_id, "confirmed")


def test_a_staff_invitation_needs_a_session_that_could_take_the_staff_step(
    db: DbSession,
) -> None:
    admin = staff_client(db, ADMIN)
    invitation_id, token = make_staff_link(admin, StaffRole.SUPPORT)
    person = _with_an_email_address("sara@example.com")
    assert _view(person, token).json()["cannot_accept"] == "staff_telegram_required"
    for path, body in (("staff-setup", {}), ("accept", {"password": STAFF_PASSWORD})):
        refused = person.post(f"/me/team-invitation/{path}", json={"token": token, **body})
        assert (refused.status_code, error_code(refused)) == (403, "staff_telegram_required")
    assert _row(db, invitation_id).status == "pending"


def test_a_staff_invitation_needs_somebody_who_has_just_signed_in(db: DbSession) -> None:
    """People stay signed in for months. A new password for an ordinary
    account needs a sign-in with Telegram of the last half hour (P-119-11);
    choosing a password and an authenticator for MarkX's staff needs no less.
    Whoever set theirs up in time has as long again to accept."""
    admin = staff_client(db, ADMIN)
    invitation_id, token = make_staff_link(admin, StaffRole.SUPER_ADMIN)
    person = _person(PERSON)
    _signed_in_ago(db, person, 31)
    assert _view(person, token).json()["cannot_accept"] == "staff_sign_in_again"
    refused = person.post("/me/team-invitation/staff-setup", json={"token": token})
    assert (refused.status_code, error_code(refused)) == (403, "staff_sign_in_again")

    _signed_in_ago(db, person, 29)
    assert _view(person, token).json()["cannot_accept"] is None
    setup = person.post("/me/team-invitation/staff-setup", json={"token": token})
    assert setup.status_code == 200, setup.text

    def accept() -> Any:
        code = pyotp.TOTP(setup.json()["totp_secret"]).now()
        body = {"name": INVITED, "password": STAFF_PASSWORD, "totp_code": code}
        return person.post("/me/team-invitation/accept", json={"token": token, **body})

    _signed_in_ago(db, person, 61)
    late = accept()
    assert (late.status_code, error_code(late)) == (403, "staff_sign_in_again")
    assert _row(db, invitation_id).status == "pending"
    _signed_in_ago(db, person, 59)
    assert accept().status_code == 200
    # A shop's team asks for nothing of the kind.
    owner, seller_id = make_seller(staff_client(db, OPS, StaffRole.OPERATIONS), OWNER)
    _, shops = make_team_link(owner, seller_id)
    _signed_in_ago(db, person, 60 * 24 * 60)
    assert _accept(person, shops).status_code == 200


def test_a_member_of_staff_is_not_made_twice(db: DbSession) -> None:
    admin = staff_client(db, ADMIN)
    person = _person(PERSON)
    # Two invitations, both accepted before either is confirmed.
    links = [make_staff_link(admin, role) for role in (StaffRole.SUPPORT, StaffRole.FINANCE)]
    for _, token in links:
        accepted, _ = accept_staff_link(person, token)
        assert accepted.status_code == 200, accepted.text
    first, second = (f"/admin/staff/invitations/{link_id}/confirm" for link_id, _ in links)
    assert admin.post(first).status_code == 200
    twice = admin.post(second)
    assert (twice.status_code, error_code(twice)) == (409, "already_staff")
    # And a later one cannot be accepted.
    _, token = make_staff_link(admin, StaffRole.SUPPORT)
    assert _view(person, token).json()["cannot_accept"] == "already_staff"
    refused = person.post("/me/team-invitation/staff-setup", json={"token": token})
    assert (refused.status_code, error_code(refused)) == (409, "already_staff")
    assert _count(db, StaffMember) == 2


def test_a_confirmed_staff_link_says_nothing_once_the_account_is_switched_off(
    db: DbSession,
) -> None:
    admin = staff_client(db, ADMIN)
    person = _person(PERSON)
    invitation_id, token = make_staff_link(admin, StaffRole.SUPPORT)
    accepted, _ = accept_staff_link(person, token)
    assert accepted.status_code == 200, accepted.text
    account = admin.post(f"/admin/staff/invitations/{invitation_id}/confirm").json()
    assert _view(person, token).json()["state"] == "joined"
    off = {"active": False, "reason": f"left {BRAND}"}
    assert admin.post(f"/admin/staff/{account['id']}/active", json=off).status_code == 200
    _ended(_view(person, token))


def test_only_a_super_administrator_invites_staff_and_only_its_maker_confirms(
    db: DbSession,
) -> None:
    admin = staff_client(db, ADMIN)
    other = staff_client(db, OTHER_ADMIN)
    support = staff_client(db, "0911000203", StaffRole.SUPPORT)
    person = _person(PERSON)
    invitation_id, token = make_staff_link(admin, StaffRole.SUPPORT)
    accepted, _ = accept_staff_link(person, token)
    assert accepted.status_code == 200
    base = f"/admin/staff/invitations/{invitation_id}"
    outsiders: list[Callable[[], Any]] = [
        lambda: support.get("/admin/staff/invitations"),
        lambda: support.post("/admin/staff/invitations", json={"role": "support"}),
        lambda: support.post(f"{base}/confirm"),
        lambda: support.delete(base),
        lambda: person.get("/admin/staff/invitations"),
        lambda: person.post(f"{base}/confirm"),
        lambda: person.delete(base),
    ]
    for call in outsiders:
        answer = call()
        assert answer.status_code in (401, 403), answer.text
    refused = other.post(f"{base}/confirm")
    assert (refused.status_code, error_code(refused)) == (403, "invitation_not_yours")
    assert _count(db, StaffMember) == 3
    [listed] = other.get("/admin/staff/invitations").json()
    assert (listed["mine"], listed["status"], listed["accepted_by"]) == (False, "accepted", None)
    # Another super administrator may stop it.
    assert other.delete(base).status_code == 200
    _ended(_view(person, token))
    for role in ("owner", "manager"):
        refused = admin.post("/admin/staff/invitations", json={"role": role})
        assert refused.status_code == 422


@pytest.mark.parametrize("change", ["another role", "switched off"])
def test_the_links_of_an_administrator_who_stops_being_one_end_with_that(
    db: DbSession, change: str
) -> None:
    admin, other = staff_client(db, ADMIN), staff_client(db, OTHER_ADMIN)
    person = _person(PERSON)
    waiting_id, waiting = make_staff_link(other, StaffRole.SUPPORT)
    accepted, _ = accept_staff_link(person, waiting)
    assert accepted.status_code == 200, accepted.text
    mine_id, _ = make_staff_link(admin, StaffRole.SUPPORT)
    [row] = [r for r in admin.get("/admin/staff").json() if r["phone_last4"] == OTHER_ADMIN[-4:]]
    path, body = (
        ("role", {"role": "support"})
        if change == "another role"
        else ("active", {"active": False, "reason": f"left {BRAND}"})
    )
    assert admin.post(f"/admin/staff/{row['id']}/{path}", json=body).status_code == 200
    ended = _row(db, waiting_id)
    assert (ended.status, ended.staff_password_hash) == ("cancelled", None)
    _ended(_view(person, waiting))
    assert _row(db, mine_id).status == "pending"
    assert _count(db, StaffMember) == 2


@pytest.mark.parametrize("asked", ["a link", "a confirmation", "a cancellation"])
def test_an_administrator_switched_off_while_their_request_waits_does_nothing_more(
    db: DbSession, asked: str
) -> None:
    """As in a shop's team: the request saw a super administrator, and then
    waited for the staff table's lock, which the request that switched them
    off held. Made on purpose: by chance it hardly ever comes."""
    admin, other = staff_client(db, ADMIN), staff_client(db, OTHER_ADMIN)
    person = _person(PERSON)
    [theirs] = [r for r in admin.get("/admin/staff").json() if r["phone_last4"] == OTHER_ADMIN[-4:]]
    mine_id, _ = make_staff_link(admin, StaffRole.SUPPORT)
    method, path = "POST", "/admin/staff/invitations"
    if asked == "a confirmation":
        link_id, token = make_staff_link(other, StaffRole.SUPPORT)
        accepted, _ = accept_staff_link(person, token)
        assert accepted.status_code == 200, accepted.text
        path = f"{path}/{link_id}/confirm"
    elif asked == "a cancellation":
        method, path = "DELETE", f"{path}/{mine_id}"
    admin_id = uuid.UUID(admin.get("/me").json()["id"])
    with ThreadPoolExecutor(max_workers=1) as pool, get_session_factory()() as switching:
        admin_service.set_staff_active(
            switching, Actor(type="staff", user_id=admin_id), uuid.UUID(theirs["id"]),
            active=False, reason=f"left {BRAND}",
        )  # fmt: skip
        body = {"role": "support", "name": INVITER} if method == "POST" else None
        asking = pool.submit(other.request, method, path, json=body)
        _wait_until_someone_waits_for_a_lock(db)
        switching.commit()
        answer = asking.result(timeout=30)
    assert (answer.status_code, error_code(answer)) == (403, "permission_denied"), answer.text
    assert [r["id"] for r in admin.get("/admin/staff/invitations").json()] == [mine_id]
    assert _count(db, StaffMember) == 2


# -- what is kept, and who is told when the time runs out ----------------------------------------


def test_an_invitation_whose_time_ran_out_is_told_to_whoever_waited_and_kept_30_days(
    db: DbSession, shop: tuple[ApiClient, str]
) -> None:
    """The daily job writes it down as expired and tells the person who had
    accepted; the row goes 30 days after its end (P-127-7), and never one
    that is still open."""
    owner, seller_id = shop
    _seats(db, 5)
    person = _person(PERSON)
    accepted_id, accepted = make_team_link(owner, seller_id)
    assert _accept(person, accepted).status_code == 200
    unused_id, _ = make_team_link(owner, seller_id)
    open_id, _ = make_team_link(owner, seller_id)
    for one in (accepted_id, unused_id):
        _let_it_expire(db, one)
    now = datetime.now(UTC)
    for _ in range(2):  # told once, however often the job runs
        retention.prune(db, now)
        db.commit()
    assert [_row(db, i).status for i in (accepted_id, unused_id, open_id)] == [
        "expired", "expired", "pending",
    ]  # fmt: skip
    assert _templates(db, PERSON).count("invitation.not_confirmed") == 1
    assert "invitation.not_confirmed" not in _templates(db, OWNER)

    db.execute(text("update team_invitations set expires_at = expires_at + interval '60 days'"))
    db.commit()
    retention.prune(db, now + timedelta(days=30) - timedelta(minutes=1))
    db.commit()
    assert _count(db, TeamInvitation) == 3
    retention.prune(db, now + timedelta(days=30) + timedelta(minutes=1))
    db.commit()
    assert db.scalars(select(TeamInvitation.id)).all() == [uuid.UUID(open_id)]


# -- the invitation links of D-121 stay, for accounts already made from a number ---------------


def test_an_account_made_from_a_number_before_still_gets_its_d121_link(
    db: DbSession, shop: tuple[ApiClient, str], telegram_linking: Any
) -> None:
    owner, seller_id = shop
    member = add_to_team_by_number(db, seller_id, PERSON)
    [listed] = [
        m for m in owner.get(f"/seller/{seller_id}/members").json() if m["id"] == member["id"]
    ]
    assert listed["can_invite"] is True
    made = owner.post(f"/seller/{seller_id}/members/{member['id']}/invitation")
    assert made.status_code == 201, made.text
    assert made.json()["link"].startswith("https://t.me/")

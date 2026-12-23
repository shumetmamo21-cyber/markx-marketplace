"""Two people act on an invitation to a team at the same moment (D-127).

Every change of a shop's team waits for the shop's row, and every answer to
an invitation for the invitation's row, in that order. So the last place is
given out once, one link is accepted by one person, and a confirmation and a
cancellation never both win. Real threads and connections; each race runs
five times.

These tests fail on the code before D-127: there were no team invitations.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from markx.accounts.models import Session as UserSession
from markx.accounts.models import StaffMember, StaffRole, TeamInvitation, User
from markx.admin import service as staff_service
from markx.audit.models import AuditLog
from markx.audit.service import Actor
from markx.core import settings_store
from markx.core.db import session_scope
from markx.core.errors import AppError
from markx.core.phone import normalize_phone
from markx.notifications.models import Notification
from markx.sellers import service
from markx.sellers.models import Seller, SellerMember
from markx.teams import service as team_invitations
from tests.conftest import ApiClient
from tests.db.test_fulfilment_contention import _race
from tests.factories import (
    INVITED,
    accept_staff_link,
    make_seller,
    make_staff_link,
    make_team_link,
    staff_client,
)

OPS = "0911000201"
OWNER = "0911000001"
MANAGER = "0911000055"
PEOPLE = ("0911000050", "0911000051")
ADMINS = ("0911000200", "0911000202")


class Shop:
    """A shop with its owner, a manager who joined, and two people of their
    own accounts who are not in the team."""

    def __init__(self, db: Session, seats: int) -> None:
        self.owner, seller_id = make_seller(staff_client(db, OPS), OWNER)
        self.id = uuid.UUID(seller_id)
        settings_store.set_setting(db, "sellers.starter_seats", 10)
        db.commit()
        self.manager = ApiClient()
        self.manager.sign_in(MANAGER)
        # The manager joins the only way there is.
        invitation_id, token = make_team_link(self.owner, seller_id)
        assert (
            self.manager.post(
                "/me/team-invitation/accept", json={"token": token, "name": INVITED}
            ).status_code
            == 200
        )
        assert (
            self.owner.post(f"/seller/{seller_id}/invitations/{invitation_id}/confirm").status_code
            == 200
        )
        settings_store.set_setting(db, "sellers.starter_seats", seats)
        db.commit()
        for phone in PEOPLE:
            ApiClient().sign_in(phone)

    def link(self) -> tuple[uuid.UUID, str]:
        invitation_id, token = make_team_link(self.owner, str(self.id))
        return uuid.UUID(invitation_id), token


def _user(session: Session, phone: str) -> User:
    user = session.scalar(select(User).where(User.phone == normalize_phone(phone)))
    assert user is not None
    return user


def _actor(user: User) -> Actor:
    return Actor(type="user", user_id=user.id)


def _accept(session: Session, phone: str, token: str) -> str:
    user = _user(session, phone)
    row = session.scalar(
        select(UserSession)
        .where(UserSession.user_id == user.id)
        .order_by(UserSession.created_at.desc())
    )
    assert row is not None
    return team_invitations.accept(session, _actor(user), user, row, token, name=INVITED).state


def _shop(session: Session, seller_id: uuid.UUID) -> Seller:
    seller = session.get(Seller, seller_id)
    assert seller is not None
    return seller


def _state(db: Session, invitation_id: uuid.UUID) -> str:
    db.rollback()
    return str(db.scalar(select(TeamInvitation.status).where(TeamInvitation.id == invitation_id)))


def _members(db: Session, seller_id: uuid.UUID) -> int:
    db.rollback()
    return int(
        db.scalar(
            select(func.count())
            .select_from(SellerMember)
            .where(SellerMember.seller_id == seller_id, SellerMember.is_active)
        )
        or 0
    )


def _codes(results: list[Any]) -> list[str]:
    return sorted(r.code for r in results if isinstance(r, AppError))


@pytest.mark.parametrize("round_", range(5))
def test_two_links_for_the_last_place_at_once_one_is_made(db: Session, round_: int) -> None:
    shop = Shop(db, seats=3)  # the owner, the manager, and one place

    def task(index: int) -> Any:
        with session_scope() as session:
            maker = _user(session, OWNER if index == 0 else MANAGER)
            made = service.invite_member(
                session, _actor(maker), _shop(session, shop.id), role="manager", language="en"
            )
            return made.invitation.id

    results = _race(2, task)
    assert _codes(results) == ["seat_limit_reached"], results
    made = [r for r in results if not isinstance(r, AppError)]
    assert len(made) == 1
    assert _state(db, made[0]) == "pending"
    db.rollback()
    assert (
        db.scalar(
            select(func.count())
            .select_from(TeamInvitation)
            .where(TeamInvitation.status == "pending")
        )
        == 1
    )


@pytest.mark.parametrize("round_", range(5))
def test_two_people_accept_one_link_at_once_and_one_waits(db: Session, round_: int) -> None:
    shop = Shop(db, seats=5)
    invitation_id, token = shop.link()

    def task(index: int) -> Any:
        with session_scope() as session:
            return _accept(session, PEOPLE[index], token)

    results = _race(2, task)
    assert _codes(results) == ["invitation_ended"], results
    assert [r for r in results if not isinstance(r, AppError)] == ["waiting"]
    assert _state(db, invitation_id) == "accepted"
    winner = PEOPLE[next(i for i, r in enumerate(results) if not isinstance(r, AppError))]
    with session_scope() as session:
        accepted_by = session.scalar(
            select(TeamInvitation.accepted_by_user_id).where(TeamInvitation.id == invitation_id)
        )
        assert accepted_by == _user(session, winner).id
    assert _members(db, shop.id) == 2, "accepting adds nobody"


@pytest.mark.parametrize("round_", range(5))
def test_a_confirmation_and_a_cancellation_at_once_one_wins(db: Session, round_: int) -> None:
    shop = Shop(db, seats=5)
    invitation_id, token = shop.link()
    with session_scope() as session:
        assert _accept(session, PEOPLE[0], token) == "waiting"

    def task(index: int) -> Any:
        with session_scope() as session:
            who = _user(session, OWNER if index == 0 else MANAGER)
            seller = _shop(session, shop.id)
            if index == 0:
                return service.confirm_invitation(session, _actor(who), seller, invitation_id).id
            service.cancel_invitation(session, _actor(who), seller, invitation_id)
            return "cancelled"

    results = _race(2, task)
    state = _state(db, invitation_id)
    if state == "confirmed":
        assert _codes(results) == ["invitation_already_confirmed"], results
        assert _members(db, shop.id) == 3
    else:
        assert state == "cancelled", results
        assert _codes(results) == ["invitation_over"], results
        assert _members(db, shop.id) == 2


@pytest.mark.parametrize("round_", range(5))
def test_a_confirmation_and_an_acceptance_taken_back_at_once_one_wins(
    db: Session, round_: int
) -> None:
    """Whoever changes their mind in the same moment is either in the team,
    and may leave it, or was never in it."""
    shop = Shop(db, seats=5)
    invitation_id, token = shop.link()
    with session_scope() as session:
        assert _accept(session, PEOPLE[0], token) == "waiting"

    def task(index: int) -> Any:
        with session_scope() as session:
            if index == 0:
                maker = _actor(_user(session, OWNER))
                return service.confirm_invitation(
                    session, maker, _shop(session, shop.id), invitation_id
                ).id
            person = _user(session, PEOPLE[0])
            signed_in = session.scalar(select(UserSession).where(UserSession.user_id == person.id))
            assert signed_in is not None
            team_invitations.decline(session, _actor(person), person, signed_in, token)
            return "taken back"

    results = _race(2, task)
    state = _state(db, invitation_id)
    if state == "confirmed":
        assert _codes(results) == ["invitation_ended"], results
        assert _members(db, shop.id) == 3
    else:
        assert state == "declined", results
        assert _codes(results) == ["invitation_over"], results
        assert _members(db, shop.id) == 2


@pytest.mark.parametrize("round_", range(5))
def test_two_administrators_confirming_one_person_at_once_make_one_account(
    db: Session, round_: int
) -> None:
    """Each made a link, the person accepted both, and both confirm at the
    same moment: the staff table's lock lets them take turns."""
    admins = [staff_client(db, phone) for phone in ADMINS]
    person = ApiClient()
    person.sign_in(PEOPLE[0])
    links = []
    for admin, role in zip(admins, (StaffRole.SUPPORT, StaffRole.FINANCE), strict=True):
        link_id, token = make_staff_link(admin, role)
        accepted, _ = accept_staff_link(person, token)
        assert accepted.status_code == 200, accepted.text
        links.append(uuid.UUID(link_id))
    db.rollback()

    def task(index: int) -> Any:
        with session_scope() as session:
            who = _user(session, ADMINS[index])
            return staff_service.confirm_staff_invitation(session, _actor(who), links[index]).id

    results = _race(2, task)
    assert _codes(results) == ["already_staff"], results
    db.rollback()
    assert db.scalar(select(func.count()).select_from(StaffMember)) == 3


@pytest.mark.parametrize("round_", range(5))
def test_the_maker_confirming_twice_at_once_adds_one_person_once(db: Session, round_: int) -> None:
    shop = Shop(db, seats=5)
    invitation_id, token = shop.link()
    with session_scope() as session:
        assert _accept(session, PEOPLE[0], token) == "waiting"

    def task(_: int) -> Any:
        with session_scope() as session:
            maker = _user(session, OWNER)
            return service.confirm_invitation(
                session, _actor(maker), _shop(session, shop.id), invitation_id
            ).id

    results = _race(2, task)
    assert not _codes(results), results
    assert results[0] == results[1], "one person, one seat"
    assert _members(db, shop.id) == 3
    db.rollback()
    added = db.scalars(select(AuditLog.after).where(AuditLog.action == "seller_member.add")).all()
    assert [a for a in added if a and a.get("invitation_id") == str(invitation_id)] == [added[-1]]


@pytest.mark.parametrize("round_", range(5))
def test_an_acceptance_and_a_cancellation_at_once_add_nobody(db: Session, round_: int) -> None:
    shop = Shop(db, seats=5)
    invitation_id, token = shop.link()

    def task(index: int) -> Any:
        with session_scope() as session:
            if index == 0:
                return _accept(session, PEOPLE[0], token)
            service.cancel_invitation(
                session, _actor(_user(session, OWNER)), _shop(session, shop.id), invitation_id
            )
            return "cancelled"

    results = _race(2, task)
    # The cancellation always wins in the end: it came first, or it ended an
    # acceptance that had just been made (and the person is told).
    assert _codes(results) in ([], ["invitation_ended"]), results
    assert _state(db, invitation_id) == "cancelled"
    assert _members(db, shop.id) == 2
    accepted_first = not _codes(results)
    db.rollback()
    told = db.scalar(
        select(func.count())
        .select_from(Notification)
        .join(User, User.id == Notification.user_id)
        .where(
            Notification.template == "invitation.not_confirmed",
            User.phone == normalize_phone(PEOPLE[0]),
        )
    )
    assert told == (1 if accepted_first else 0), results


@pytest.mark.parametrize("round_", range(5))
def test_the_last_place_goes_to_one_of_two_confirmations_at_once(db: Session, round_: int) -> None:
    """Two people accepted; the plan's places were reduced since. Two managers
    confirm their own links at the same moment."""
    shop = Shop(db, seats=6)
    owner_link, owner_token = shop.link()
    made = shop.manager.post(f"/seller/{shop.id}/invitations", json={"role": "manager"}).json()
    manager_link, manager_token = uuid.UUID(made["invitation"]["id"]), made["link"][-64:]
    with session_scope() as session:
        assert _accept(session, PEOPLE[0], owner_token) == "waiting"
        assert _accept(session, PEOPLE[1], manager_token) == "waiting"
    settings_store.set_setting(db, "sellers.starter_seats", 3)
    db.commit()

    def task(index: int) -> Any:
        with session_scope() as session:
            who = _user(session, OWNER if index == 0 else MANAGER)
            invitation_id = owner_link if index == 0 else manager_link
            return service.confirm_invitation(
                session, _actor(who), _shop(session, shop.id), invitation_id
            ).id

    results = _race(2, task)
    assert _codes(results) == ["seat_limit_reached"], results
    assert _members(db, shop.id) == 3
    assert sorted(_state(db, i) for i in (owner_link, manager_link)) == ["accepted", "confirmed"]


@pytest.mark.parametrize("asked", ["a link", "a confirmation"])
@pytest.mark.parametrize("round_", range(5))
def test_a_manager_taken_off_the_team_at_the_same_moment_lets_nobody_in(
    db: Session, round_: int, asked: str
) -> None:
    """The manager's request saw them in the team, then waited for the shop's
    row while the owner took them off it. Whichever comes first, no link of
    theirs stays open afterwards and nobody joins by one."""
    shop = Shop(db, seats=6)
    invitation_id = None
    if asked == "a confirmation":
        made = shop.manager.post(f"/seller/{shop.id}/invitations", json={"role": "manager"}).json()
        invitation_id = uuid.UUID(made["invitation"]["id"])
        with session_scope() as session:
            assert _accept(session, PEOPLE[0], made["link"][-64:]) == "waiting"
    db.rollback()

    def task(index: int) -> Any:
        with session_scope() as session:
            seller = _shop(session, shop.id)
            if index == 0:
                owner = _user(session, OWNER)
                mine = session.scalar(
                    select(SellerMember).where(
                        SellerMember.seller_id == shop.id, SellerMember.user_id == owner.id
                    )
                )
                theirs = session.scalar(
                    select(SellerMember.id).where(
                        SellerMember.seller_id == shop.id,
                        SellerMember.user_id == _user(session, MANAGER).id,
                    )
                )
                assert mine is not None
                assert theirs is not None
                service.remove_member(session, _actor(owner), seller, mine, theirs)
                return "removed"
            manager = _actor(_user(session, MANAGER))
            if invitation_id is None:
                service.invite_member(session, manager, seller, role="manager", language="en")
            else:
                service.confirm_invitation(session, manager, seller, invitation_id)
            return "asked first"

    results = _race(2, task)
    assert "removed" in results, results
    assert _codes(results) in ([], ["seller_not_found"]), results
    db.rollback()
    still_open = db.scalar(
        select(func.count())
        .select_from(TeamInvitation)
        .where(TeamInvitation.status.in_(("pending", "accepted")))
    )
    assert still_open == 0, "a link nobody can confirm holds a place"
    # A confirmation that came first stays; one that came second lets nobody in.
    came_first = asked == "a confirmation" and "asked first" in results
    assert _members(db, shop.id) == (2 if came_first else 1)

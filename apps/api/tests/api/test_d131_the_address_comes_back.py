"""The owner of a mailbox gets their address back from whoever typed it, by
mistake or on purpose, while the account that has it holds nothing (the
founder's request of 23 December 2026, part 2, point 6; D-131).

Emails go to a mail server on this machine (`tests/standins/smtp.py`). Every
test here fails on the code before D-131, where an address nobody had
confirmed never got a link, but for the ones that say what still gets none.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts import browsers
from markx.accounts.models import (
    AccountInvitation,
    EmailLink,
    Session,
    StaffMember,
    TeamInvitation,
    User,
)
from markx.audit.models import AuditLog
from tests.api.test_d119_email_sign_in import NEW_PASSWORD, PASSWORD, _registered, _sign_in, _user
from tests.api.test_d122_email_links import _ask, _confirm, _reset, _token, _worker
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import address_body, make_zone, staff_client
from tests.standins.smtp import SmtpStandIn

EMAIL = "abebe@example.com"
THIEF = "203.0.113.10"
OWNER = "198.51.100.40"


def _taken_address(server: SmtpStandIn) -> ApiClient:
    """Somebody made an account with an address that is not theirs. MarkX
    emailed the link that confirms it, which nobody opened."""
    somebody = _registered(EMAIL, ip=THIEF)
    _worker()
    assert len(server.taken) == 1
    return somebody


def _link_for_the_owner(server: SmtpStandIn) -> tuple[ApiClient, str]:
    owner = ApiClient(ip=OWNER)
    before = len(server.taken)
    assert _ask(owner).status_code == 202
    _worker()
    assert len(server.taken) == before + 1
    return owner, _token(server, "reset-password")


def test_the_owner_of_the_mailbox_gets_the_address_and_everybody_else_is_out(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    somebody = _taken_address(email_on)
    owner, token = _link_for_the_owner(email_on)
    words = email_on.taken[-1].part("plain")
    assert "Nobody has confirmed yet that this address is theirs" in words
    assert "እስካሁን ማንም አላረጋገጠም" in words
    done = _reset(owner, token)
    assert done.status_code == 200, done.text
    me = done.json()["me"]
    assert (me["email"], me["email_confirmed"], me["new_email"]) == (EMAIL, True, None)
    # Whoever typed it is out, with their password and in their browser.
    assert somebody.get("/me").status_code == 401
    assert _sign_in(somebody).status_code == 401
    assert _sign_in(ApiClient(ip=OWNER), password=NEW_PASSWORD).status_code == 200
    user = _user(db)
    token_there = somebody.http.cookies.get("markx_browser")
    assert token_there is not None
    assert not browsers.is_known(db, user.id, token_there, datetime.now(UTC))
    actions = set(db.scalars(select(AuditLog.action)))
    assert {"account.email_confirmed", "account.password_recovered"} <= actions
    # The link works once, and the link that would confirm the address is over.
    assert error_code(_reset(owner, token)) == "email_link_invalid"
    assert db.scalar(
        select(func.count())
        .select_from(EmailLink)
        .where(EmailLink.used_at.is_(None), EmailLink.revoked_at.is_(None))
    ) == 0  # fmt: skip


def test_a_corrected_address_that_still_waited_is_dropped(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    somebody = _taken_address(email_on)
    corrected = somebody.post(
        "/me/email/correct", json={"email": "other@example.com", "password": PASSWORD}
    )
    assert corrected.status_code == 202, corrected.text
    _worker()
    waiting = _token(email_on, "confirm-email")
    owner, token = _link_for_the_owner(email_on)
    assert _reset(owner, token).status_code == 200
    user = _user(db)
    assert (user.new_email, user.new_email_asked_at) == (None, None)
    # Nobody turns the account's address into the other one any more.
    assert error_code(_confirm(owner, waiting)) == "email_link_invalid"
    assert owner.get("/me").json()["email"] == EMAIL


# What an account can hold (the founder's list), each put there by the way
# people use it, or in the database where the way is long.
def _an_address(db: DbSession, client: ApiClient) -> None:
    zone = make_zone(staff_client(db, "0911000200"))
    saved = client.post("/me/addresses", json=address_body(zone["areas"][0]["id"]))
    assert saved.status_code == 201, saved.text


def _an_address_removed_again(db: DbSession, client: ApiClient) -> None:
    _an_address(db, client)
    mine = client.get("/me/addresses").json()[0]["id"]
    assert client.delete(f"/me/addresses/{mine}").status_code == 200


def _an_application(db: DbSession, client: ApiClient) -> None:
    from tests.factories import application_body

    assert client.post("/seller/applications", json=application_body()).status_code == 201


def _a_place_in_a_team_left_again(db: DbSession, client: ApiClient) -> None:
    from tests.factories import join_team, make_seller

    owner, seller_id = make_seller(staff_client(db, "0911000200"), "0911000001")
    member = join_team(owner, seller_id, client)
    gone = client.delete(f"/seller/{seller_id}/members/{member['id']}")
    assert gone.status_code == 200, gone.text


def _an_accepted_invitation(db: DbSession, client: ApiClient) -> None:
    from tests.factories import make_seller, make_team_link

    owner, seller_id = make_seller(staff_client(db, "0911000200"), "0911000001")
    _, token = make_team_link(owner, seller_id)
    accepted = client.post("/me/team-invitation/accept", json={"token": token, "name": "Abebe"})
    assert accepted.status_code == 200, accepted.text
    db.rollback()
    assert db.scalars(select(TeamInvitation.status)).all() == ["accepted"]


def _an_older_invitation(db: DbSession, client: ApiClient) -> None:
    now = datetime.now(UTC)
    db.add(
        AccountInvitation(
            user_id=_user(db).id, kind="staff", token_hash=b"x" * 32, created_at=now,
            expires_at=now + timedelta(hours=1),
        )
    )  # fmt: skip
    db.commit()


def _telegram(db: DbSession, client: ApiClient) -> None:
    db.execute(update(User).where(User.email == EMAIL).values(bound_telegram_id=4242))
    db.commit()


def _a_phone_number(db: DbSession, client: ApiClient) -> None:
    db.execute(update(User).where(User.email == EMAIL).values(phone="+251911223344"))
    db.commit()


def _a_staff_role_switched_off(db: DbSession, client: ApiClient) -> None:
    db.add(StaffMember(user_id=_user(db).id, role="support", password_hash="x", is_active=False))
    db.commit()


def _a_request_about_their_data(db: DbSession, client: ApiClient) -> None:
    asked = client.post("/me/data-requests", json={"kind": "delete", "note": "Call 0911 223 344"})
    assert asked.status_code in (200, 201), asked.text


@pytest.mark.founders_open_applications
@pytest.mark.parametrize(
    "holds",
    [
        _a_request_about_their_data,
        _an_address,
        _an_address_removed_again,
        _an_application,
        _a_place_in_a_team_left_again,
        _an_accepted_invitation,
        _an_older_invitation,
        _telegram,
        _a_phone_number,
        _a_staff_role_switched_off,
    ],
)
def test_an_account_that_holds_something_gets_no_link_and_nobody_is_told(
    email_on: SmtpStandIn, db: DbSession, holds: Callable[[DbSession, ApiClient], None]
) -> None:
    somebody = _taken_address(email_on)
    # A link that went out while the account was empty stops working as well.
    owner, token = _link_for_the_owner(email_on)
    holds(db, somebody)
    checked = owner.post("/auth/email/reset/check", json={"token": token})
    assert error_code(checked) == "email_link_invalid"
    assert error_code(_reset(owner, token)) == "email_link_invalid"
    before = len(email_on.taken)
    asked = _ask(ApiClient(ip="198.51.100.41"))
    nobodys = _ask(ApiClient(ip="198.51.100.42"), "nobody@example.com")
    assert (asked.status_code, asked.json()) == (nobodys.status_code, nobodys.json())
    _worker()
    assert len(email_on.taken) == before
    assert somebody.get("/me").status_code == 200
    db.rollback()
    assert _user(db).email_confirmed_at is None


def test_an_order_is_something_too(email_on: SmtpStandIn, db: DbSession) -> None:
    from tests.api.test_d119_email_sign_in import _buyer_with_an_order

    _buyer_with_an_order(Bazaar(db))
    from markx.accounts.models import Address

    db.execute(update(Address).values(user_id=_somebody_else(db)))
    db.commit()
    before = len(email_on.taken)
    _ask(ApiClient(ip=OWNER))
    _worker()
    sent = [t for t in email_on.taken[before:] if "Choose a new password" in str(t.message)]
    assert sent == []


def _somebody_else(db: DbSession) -> uuid.UUID:
    user = User(phone="+251911999888")
    db.add(user)
    db.flush()
    return user.id


def test_a_confirmed_address_works_whatever_the_account_holds(
    email_on: SmtpStandIn, db: DbSession
) -> None:
    """As before (D-122): the owner has shown that the address is theirs."""
    somebody = _taken_address(email_on)
    assert _confirm(somebody, _token(email_on, "confirm-email")).status_code == 200
    _an_address(db, somebody)
    owner, token = _link_for_the_owner(email_on)
    assert "Nobody has confirmed yet" not in email_on.taken[-1].part("plain")
    assert _reset(owner, token).status_code == 200


def test_a_blocked_account_gets_none(email_on: SmtpStandIn, db: DbSession) -> None:
    _taken_address(email_on)
    db.execute(update(User).values(status="blocked"))
    db.commit()
    _ask(ApiClient(ip=OWNER))
    _worker()
    assert len(email_on.taken) == 1


def test_the_answer_is_the_same_in_every_case(email_on: SmtpStandIn, db: DbSession) -> None:
    """No account, an empty one, one that holds something, a confirmed one: the
    page is told the same (D-122)."""
    answers: list[Any] = []
    _taken_address(email_on)
    for ip, address in ((OWNER, EMAIL), ("198.51.100.42", "nobody@example.com")):
        answers.append(_ask(ApiClient(ip=ip), address))
    db.execute(update(User).values(phone="+251911223344"))
    db.commit()
    answers.append(_ask(ApiClient(ip="198.51.100.43")))
    db.execute(update(User).values(email_confirmed_at=func.now()))
    db.commit()
    answers.append(_ask(ApiClient(ip="198.51.100.44")))
    assert {(a.status_code, a.text) for a in answers} == {(202, answers[0].text)}


def test_only_sessions_of_that_account_end(email_on: SmtpStandIn, db: DbSession) -> None:
    neighbour = _registered("other@example.com", ip="203.0.113.77")
    _worker()
    somebody = _registered(EMAIL, ip=THIEF)
    _worker()
    owner, token = _link_for_the_owner(email_on)
    assert _reset(owner, token).status_code == 200
    assert neighbour.get("/me").status_code == 200
    assert somebody.get("/me").status_code == 401
    db.rollback()
    assert db.scalar(
        select(func.count()).select_from(Session).where(Session.revoked_at.is_(None))
    ) == 2  # fmt: skip


def test_many_accounts_cannot_fill_one_persons_inbox(email_on: SmtpStandIn, db: DbSession) -> None:
    """Links for a new password are counted by inbox as well, however the
    address is written, also for the browser that made the accounts."""
    makers = []
    for number in range(5):
        makers.append(_registered(f"abebe+{number}@example.com", ip=f"203.0.113.{71 + number}"))
    _worker()
    before = len(email_on.taken)
    answers = []
    for number, maker in enumerate(makers):
        answers += [_ask(maker, f"abebe+{number}@example.com").status_code for _ in range(2)]
    _worker()
    assert answers.count(202) == 3
    assert set(answers) == {202, 429}
    assert len(email_on.taken) - before == 3
    # The same is said for addresses nobody has.
    nobodys = [
        _ask(ApiClient(ip="203.0.113.78"), f"nobody+{number}@example.com").status_code
        for number in range(5)
    ]
    assert nobodys == [202, 202, 202, 429, 429]

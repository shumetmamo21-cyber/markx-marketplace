"""The repairs of D-128 when two things happen at the same moment.

* A corrected address reserves nothing, so two accounts may wait for one, and
  somebody may make an account with it meanwhile: whoever is first gets it,
  and everyone else is told, never an error or two accounts with one address.
  The address is locked before the account (`email_links._confirm_corrected`),
  as wherever an address is given to an account (D-119).
* The old link and the correction: one of them wins, never both.
* A message, a photo or a suggestion sent twice at the same moment is there
  once. Messages and photos wait for the order's row, suggestions for a lock
  of their own (`catalog.proposal_sent_before`).

Real threads and connections; each race runs five times. These tests fail on
the code before D-128: what they call is new.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts import email_links
from markx.accounts.models import EmailLink, EmailLinkPurpose, Session, StaffRole, User
from markx.audit.service import Actor
from markx.catalog.models import Product
from markx.core.db import session_scope
from markx.core.errors import AppError
from markx.core.ids import uuid7
from markx.notifications import email
from markx.notifications.models import Notification
from markx.orders import service as orders
from markx.sellers.models import Seller, SellerMember
from markx.trust.models import DisputeMessage, ProblemPhoto
from tests.api.test_d119_email_sign_in import PASSWORD, _registered, _user
from tests.api.test_d128_arrives_once import KEY, _suggest
from tests.api.test_disputes import Delivered
from tests.bazaar import Bazaar
from tests.conftest import ApiClient
from tests.db.test_fulfilment_contention import _race
from tests.factories import image_bytes, make_catalog, make_seller, phone_body, staff_client
from tests.standins.smtp import SmtpStandIn

WANTED = "abebe@example.com"
AGAIN = pytest.mark.parametrize("attempt", range(5))


def _waits(db: DbSession, address: str, ip: str) -> tuple[uuid.UUID, str]:
    """An account that waits for `WANTED`, and the link that went there."""
    _registered(address, ip=ip)
    user_id = _user(db, address).id
    now = datetime.now(UTC)
    db.execute(
        update(User).where(User.id == user_id).values(new_email=WANTED, new_email_asked_at=now)
    )
    db.commit()
    return user_id, _link(db, user_id, WANTED)


def _link(db: DbSession, user_id: uuid.UUID, address: str) -> str:
    token = email_links._new_token()
    now = datetime.now(UTC)
    db.add(
        EmailLink(
            id=uuid7(), user_id=user_id, purpose=EmailLinkPurpose.CONFIRM.value,
            email_ref=email.address_reference(address),
            token_hash=email_links._token_hash(EmailLinkPurpose.CONFIRM, token),
            created_at=now, expires_at=now + timedelta(hours=24),
        )
    )  # fmt: skip
    db.commit()
    return token


def _confirm(user_id: uuid.UUID, token: str) -> str:
    with session_scope() as session:
        user, signed_in = session.get(User, user_id), _signed_in(session, user_id)
        assert user is not None
        done = email_links.confirm(
            session, user, signed_in, token=token, actor=Actor(type="user", user_id=user_id)
        )
        return str(done.email)


def _signed_in(session: DbSession, user_id: uuid.UUID) -> Session:
    row = session.scalar(select(Session).where(Session.user_id == user_id))
    assert row is not None
    return row


def _codes(results: list[Any]) -> list[str]:
    return sorted(r.code if isinstance(r, AppError) else str(r) for r in results)


@AGAIN
def test_of_two_accounts_that_wait_for_one_address_the_first_gets_it(
    db: DbSession, attempt: int
) -> None:
    waiting = [
        _waits(db, "one@exmaple.com", "203.0.113.71"),
        _waits(db, "two@exmaple.com", "203.0.113.72"),
    ]
    results = _race(2, lambda n: _confirm(*waiting[n]))
    assert _codes(results) == [WANTED, "email_in_use"]
    db.rollback()
    assert db.scalar(select(func.count()).select_from(User).where(User.email == WANTED)) == 1


@AGAIN
def test_the_same_link_pressed_twice_at_once_says_confirmed_both_times(
    db: DbSession, attempt: int
) -> None:
    """As a first confirmation does (D-122): a second tap reads no refusal."""
    user_id, token = _waits(db, "one@exmaple.com", "203.0.113.71")
    assert _race(2, lambda n: _confirm(user_id, token)) == [WANTED] * 2
    db.rollback()
    user = db.get(User, user_id)
    assert user is not None
    assert (user.email, user.new_email, user.email_confirmed_at is None) == (WANTED, None, False)
    told = select(func.count(Notification.id)).where(
        Notification.template == "auth.email_corrected"
    )
    assert db.scalar(told) == 1


@AGAIN
def test_an_account_made_with_the_address_at_the_same_moment_leaves_one_owner(
    db: DbSession, attempt: int
) -> None:
    user_id, token = _waits(db, "one@exmaple.com", "203.0.113.71")

    def act(n: int) -> str:
        if n == 0:
            return _confirm(user_id, token)
        made = ApiClient(ip="203.0.113.73").post(
            "/auth/email/register",
            json={"name": "Sara", "email": WANTED, "password": PASSWORD, "language": "en"},
        )
        assert made.status_code in (201, 409), made.text
        return WANTED if made.status_code == 201 else str(made.json()["error"]["code"])

    assert _codes(_race(2, act)) == [WANTED, "email_in_use"]
    db.rollback()
    assert db.scalar(select(func.count()).select_from(User).where(User.email == WANTED)) == 1


@AGAIN
def test_the_old_link_and_the_correction_never_both_win(
    email_on: SmtpStandIn, db: DbSession, attempt: int
) -> None:
    _registered("one@exmaple.com", ip="203.0.113.71")
    user_id = _user(db, "one@exmaple.com").id
    token = _link(db, user_id, "one@exmaple.com")

    def act(n: int) -> str:
        if n == 0:
            return _confirm(user_id, token)
        with session_scope() as session:
            user = session.get(User, user_id)
            assert user is not None
            email_links.ask_correction(
                session, user, _signed_in(session, user_id), raw_email=WANTED, password=PASSWORD,
                language="en", ip="203.0.113.71", actor=Actor(type="user", user_id=user_id),
            )  # fmt: skip
        return "corrected"

    results = _codes(_race(2, act))
    db.rollback()
    user = db.get(User, user_id)
    assert user is not None
    if user.new_email is None:
        assert results == ["email_already_confirmed", "one@exmaple.com"]
        assert user.email_confirmed_at is not None
    else:
        assert results == ["corrected", "email_link_invalid"]
        assert (user.new_email, user.email_confirmed_at) == (WANTED, None)


@AGAIN
def test_a_message_and_a_photo_sent_twice_at_once_are_there_once(
    db: DbSession, attempt: int
) -> None:
    bazaar = Bazaar(db)
    d = Delivered(bazaar)
    assert d.report().status_code == 200
    owner_id = db.scalar(
        select(SellerMember.user_id).where(SellerMember.seller_id == uuid.UUID(bazaar.a_id))
    )

    def reply(n: int) -> str:
        with session_scope() as session:
            seller = session.get(Seller, uuid.UUID(bazaar.a_id))
            member = session.scalar(
                select(SellerMember).where(
                    SellerMember.seller_id == uuid.UUID(bazaar.a_id),
                    SellerMember.user_id == owner_id,
                )
            )
            assert seller is not None
            assert member is not None
            orders.seller_reply_to_dispute(
                session, seller, member, uuid.UUID(d.so_id), body="Sealed.", idempotency_key=KEY
            )
        return "sent"

    def photo(n: int) -> int:
        sent = d.buyer.post(
            f"{d.mine}/problem/photos",
            data={"idempotency_key": KEY},
            files={"file": ("photo.png", image_bytes(), "image/png")},
        )
        return int(sent.status_code)

    assert _race(2, reply) == ["sent"] * 2
    assert _race(2, photo) == [201] * 2
    db.rollback()
    assert db.scalar(select(func.count()).select_from(DisputeMessage)) == 1
    assert db.scalar(select(func.count()).select_from(ProblemPhoto)) == 1
    told = db.scalars(
        select(Notification.id).where(Notification.template == "order.problem_seller_replied")
    ).all()
    assert len(told) == 1


@AGAIN
def test_a_suggestion_sent_twice_at_once_is_there_once(db: DbSession, attempt: int) -> None:
    staff = staff_client(db, "0911000201", StaffRole.SUPER_ADMIN)
    catalog = make_catalog(staff)
    shop, shop_id = make_seller(staff, "0911000011", tin="0000000301", trade_name="Gamma")
    body = phone_body(catalog, model="KJ5", name_am="ቴክኖ ስፓርክ 20", name_en="Tecno Spark 20")
    answers = _race(2, lambda n: _suggest(shop, shop_id, body, KEY))
    assert sorted(a.status_code for a in answers) == [200, 201]
    assert len({a.json()["id"] for a in answers}) == 1
    db.rollback()
    assert db.scalar(select(func.count()).select_from(Product)) == 1

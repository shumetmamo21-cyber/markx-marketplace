"""Important steps ask once more, and others hear of them (D-190, 2 and 3).

* Who joins the staff or a shop's team, another role, a fee, a setting, closing a shop: the password,
  or a sign-in of the last ten minutes. Once answered it holds for ten minutes.
* Everyday work asks for nothing. The last test but one names every route that changes something for
  staff or for a shop, so that a new one has to be decided.
* A shop's owner hears when somebody else changes the team, every other super administrator when the
  staff, a fee or a setting changes, and nobody of their own step.
* One order without an account goes to three different email addresses at the most.

Every test here fails on the code before D-190.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import Session, StaffMember, StaffRole, TeamInvitation
from markx.core import security
from markx.core import settings_store as settings
from markx.core.brand import BRAND
from markx.kept import service as kept
from markx.notifications import step_texts, texts
from markx.notifications.models import Notification, NotificationDelivery
from markx.notifications.push import read_dev_push_outbox
from markx.orders.models import KeptOrder
from markx.payments.models import CommissionRule
from markx.sellers.models import Seller, SellerMember
from markx.telegram_bot import keyboards
from markx.worker import outbox
from tests.api.test_d133_second_look import EMAIL, PASSWORD, _signed_in_ago
from tests.api.test_d167_a_guest_keeps_the_order import Kept, _mails
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import (
    INVITED,
    INVITER,
    STAFF_PASSWORD,
    accept_staff_link,
    add_to_team_by_number,
    join_staff,
    join_team,
    make_seller,
    make_staff,
    make_staff_link,
    make_team_link,
    staff_client,
)
from tests.routes import depends_on, writing_routes
from tests.standins.smtp import SmtpStandIn

# So that a link for somebody whose account was made by number can be made (D-121).
pytestmark = pytest.mark.usefixtures("telegram_linking")
ADMIN, OTHER_ADMIN = "0911000200", "0911000202"
OWNER, PERSON, SECOND = "0911000001", "0911000050", "0911000051"


def _person(phone: str, name: str | None = None) -> ApiClient:
    person = ApiClient()
    person.sign_in(phone)
    if name:
        assert person.patch("/me", json={"name": name}).status_code == 200
    return person


def _forget(db: DbSession, client: ApiClient, minutes: float = 11) -> None:
    """The sign-in, and the last answer, were so long ago."""
    _signed_in_ago(db, client, minutes)
    me = client.get("/me").json()["id"]
    db.execute(
        update(Session)
        .where(Session.user_id == me, Session.proved_at.is_not(None))
        .values(proved_at=datetime.now(UTC) - timedelta(minutes=minutes))
    )
    db.commit()


@pytest.fixture
def admin(db: DbSession) -> ApiClient:
    return staff_client(db, ADMIN)


@pytest.fixture
def shop(db: DbSession, admin: ApiClient) -> tuple[ApiClient, str]:
    """A shop whose owner has a password."""
    owner, seller_id = make_seller(admin, OWNER)
    added = owner.post("/me/email", json={"email": EMAIL, "password": PASSWORD})
    assert added.status_code == 200, added.text
    return owner, seller_id


# == a shop ========================================================================================

Step = Callable[[], Any]


def _shop_steps(db: DbSession, owner: ApiClient, seller_id: str) -> dict[str, Step]:
    """Every important step of a shop's people, each ready to be done."""
    settings.set_setting(db, "sellers.starter_seats", 9)
    db.commit()
    base = f"/seller/{seller_id}"
    waiting, token = make_team_link(owner, seller_id)
    accepted = _person(PERSON).post(
        "/me/team-invitation/accept", json={"token": token, "name": INVITED}
    )
    assert accepted.status_code == 200, accepted.text
    gone = join_team(owner, seller_id, _person(SECOND))["id"]
    assert owner.delete(f"{base}/members/{gone}").status_code == 200
    by_number = add_to_team_by_number(db, seller_id, "0911000052")["id"]
    return {
        "an invitation": lambda: owner.post(
            f"{base}/invitations", json={"role": "manager", "name": INVITER}
        ),
        "confirming": lambda: owner.post(f"{base}/invitations/{waiting}/confirm"),
        "putting back": lambda: owner.post(f"{base}/members/{gone}/restore"),
        "a link for a member": lambda: owner.post(f"{base}/members/{by_number}/invitation"),
        "closing": lambda: owner.post(f"{base}/close"),
    }


def _team(db: DbSession, seller_id: str) -> tuple[Any, ...]:
    db.rollback()
    return (
        db.scalar(select(Seller.status).where(Seller.id == seller_id)),
        sorted(
            db.scalars(
                select(SellerMember.user_id).where(
                    SellerMember.seller_id == seller_id, SellerMember.is_active
                )
            )
        ),
        sorted(db.scalars(select(TeamInvitation.id))),
        len(list(db.scalars(text("select id from account_invitations")))),
    )


@pytest.mark.parametrize(
    "step",
    ["an invitation", "confirming", "putting back", "a link for a member", "closing"],
)
def test_an_important_step_of_a_shop_asks_for_the_password(
    db: DbSession, shop: tuple[ApiClient, str], step: str
) -> None:
    owner, seller_id = shop
    do = _shop_steps(db, owner, seller_id)[step]
    before = _team(db, seller_id)
    _forget(db, owner)
    refused = do()
    assert (refused.status_code, error_code(refused)) == (422, "account_password_required")
    assert owner.get("/me").json()["step_proof_needed"] == "password"
    wrong = owner.post("/me/prove", json={"password": "not the right one"})
    assert (wrong.status_code, error_code(wrong)) == (400, "current_password_wrong")
    assert error_code(do()) == "account_password_required"
    assert _team(db, seller_id) == before
    assert owner.post("/me/prove", json={"password": PASSWORD}).status_code == 200
    assert owner.get("/me").json()["step_proof_needed"] == "none"
    done = do()
    assert done.status_code in (200, 201), done.text
    assert _team(db, seller_id) != before


def test_one_answer_holds_for_ten_minutes_and_for_this_phone_alone(
    db: DbSession, shop: tuple[ApiClient, str]
) -> None:
    owner, seller_id = shop
    steps = _shop_steps(db, owner, seller_id)
    other_phone = ApiClient()
    signed_in = other_phone.post("/auth/email/sign-in", json={"email": EMAIL, "password": PASSWORD})
    assert signed_in.status_code == 200
    _forget(db, owner)
    assert owner.post("/me/prove", json={"password": PASSWORD}).status_code == 200
    # Several steps in a row, and where the shop's money goes (D-133), ask only once.
    for step in ("an invitation", "confirming", "putting back"):
        assert steps[step]().status_code in (200, 201)
    pay = {"kind": "telebirr", "account_name": "Abebe", "account_number": "0911000999"}
    there = f"/seller/{seller_id}/buyer-payment-account"
    assert owner.put(there, json=pay).status_code == 200
    # It says nothing for the same person's other phone.
    route = f"/seller/{seller_id}/invitations"
    refused = other_phone.post(route, json={"role": "manager"})
    assert error_code(refused) == "account_password_required"
    # And a new way into the account is asked for all the same (D-130).
    assert owner.get("/me").json()["step_proof_needed"] == "none"
    assert owner.get("/me").json()["proof_needed"] == "password"
    linked = owner.post("/me/telegram/link")
    assert (linked.status_code, error_code(linked)) == (422, "account_password_required")
    # Nor for longer; and the money's own answer holds for the team as well.
    _forget(db, owner)
    assert error_code(steps["an invitation"]()) == "account_password_required"
    other = {**pay, "account_name": "Almaz", "password": PASSWORD}
    assert owner.put(there, json=other).status_code == 200
    assert steps["an invitation"]().status_code == 201


def test_an_account_without_a_password_signs_in_again(db: DbSession, admin: ApiClient) -> None:
    owner, seller_id = make_seller(admin, OWNER)
    steps = _shop_steps(db, owner, seller_id)
    _forget(db, owner)
    for step in steps.values():
        refused = step()
        assert (refused.status_code, error_code(refused)) == (403, "recent_sign_in_required")
    refused = owner.post("/me/prove", json={"password": "anything at all"})
    assert (refused.status_code, error_code(refused)) == (403, "recent_sign_in_required")
    owner.sign_in(OWNER)
    assert steps["an invitation"]().status_code == 201


def test_guessing_the_password_is_limited_and_stops_only_this_phone(
    db: DbSession, shop: tuple[ApiClient, str]
) -> None:
    owner, _ = shop
    _forget(db, owner)
    codes = [error_code(owner.post("/me/prove", json={"password": f"wrong {n}"})) for n in range(6)]
    assert codes == ["current_password_wrong"] * 5 + ["current_password_paused"]
    refused = owner.post("/me/prove", json={"password": PASSWORD})
    assert (refused.status_code, error_code(refused)) == (429, "current_password_paused")
    other = ApiClient(ip="198.51.100.9")
    signed_in = other.post("/auth/email/sign-in", json={"email": EMAIL, "password": PASSWORD})
    assert signed_in.status_code == 200


def test_whoever_may_not_do_the_step_is_told_that_and_not_asked(
    db: DbSession, shop: tuple[ApiClient, str]
) -> None:
    owner, seller_id = shop
    manager = _person(PERSON)
    join_team(owner, seller_id, manager)
    _forget(db, manager)
    assert error_code(manager.post(f"/seller/{seller_id}/close")) == "permission_denied"
    stranger = _person(SECOND)
    _forget(db, stranger)
    refused = stranger.post(f"/seller/{seller_id}/invitations", json={"role": "manager"})
    assert error_code(refused) == "seller_not_found"


def test_taking_somebody_off_and_ending_a_link_ask_for_nothing(
    db: DbSession, shop: tuple[ApiClient, str]
) -> None:
    owner, seller_id = shop
    settings.set_setting(db, "sellers.starter_seats", 9)
    db.commit()
    member = join_team(owner, seller_id, _person(PERSON))["id"]
    invitation, _ = make_team_link(owner, seller_id)
    _forget(db, owner, 600)
    assert owner.delete(f"/seller/{seller_id}/invitations/{invitation}").status_code == 200
    assert owner.delete(f"/seller/{seller_id}/members/{member}").status_code == 200


# == MarkX's staff =================================================================================


def _staff_steps(db: DbSession, admin: ApiClient) -> dict[str, Step]:
    waiting, token = make_staff_link(admin, StaffRole.SUPPORT)
    accepted, _ = accept_staff_link(_person(PERSON), token)
    assert accepted.status_code == 200, accepted.text
    member = join_staff(admin, _person(SECOND))[0]["id"]
    make_staff(db, "0911000053", StaffRole.SUPPORT)
    by_number = str(
        db.scalars(select(StaffMember.id).order_by(StaffMember.created_at.desc())).first()
    )
    base = f"/admin/staff/{member}"
    off = {"active": False, "reason": f"Left {BRAND}"}

    def back() -> Any:
        assert admin.post(f"{base}/active", json=off).status_code == 200
        return admin.post(f"{base}/active", json={"active": True, "reason": "Is back"})

    return {
        "an invitation": lambda: admin.post("/admin/staff/invitations", json={"role": "support"}),
        "confirming": lambda: admin.post(f"/admin/staff/invitations/{waiting}/confirm"),
        "putting back": back,
        "another role": lambda: admin.post(f"{base}/role", json={"role": "finance"}),
        "a way back": lambda: admin.post(f"{base}/authenticator-link", json={"lost": "password"}),
        "a link for a member": lambda: admin.post(f"/admin/staff/{by_number}/invitation"),
        "a fee": lambda: admin.post("/admin/fees/rules", json={"rate_bps": 250}),
        "a setting": lambda: admin.put("/admin/settings/support.contact", json={"value": "0911"}),
        "a limit": lambda: admin.put(
            "/admin/settings/orders.max_open_direct_orders", json={"value": 7}
        ),
    }


STAFF_STEPS = [
    "an invitation", "confirming", "putting back", "another role", "a way back",
    "a link for a member", "a fee", "a setting", "a limit",
]  # fmt: skip


@pytest.mark.parametrize("step", STAFF_STEPS)
def test_an_important_step_of_staff_asks_for_the_staff_password(
    db: DbSession, admin: ApiClient, step: str
) -> None:
    do = _staff_steps(db, admin)[step]

    def state() -> tuple[Any, ...]:
        db.rollback()
        return (
            sorted(map(tuple, db.execute(select(StaffMember.id, StaffMember.role)))),
            sorted(db.scalars(select(TeamInvitation.id))),
            sorted(db.scalars(select(CommissionRule.id))),
            settings.get_text(db, "support.contact"),
        )

    before = state()
    _forget(db, admin)
    refused = do()
    assert (refused.status_code, error_code(refused)) == (422, "staff_password_required")
    # The password of somebody's own account is not the staff password.
    wrong = admin.post("/admin/prove", json={"password": PASSWORD})
    assert (wrong.status_code, error_code(wrong)) == (403, "staff_password_wrong")
    assert error_code(do()) == "staff_password_required"
    assert state() == before
    assert admin.post("/admin/prove", json={"password": STAFF_PASSWORD}).status_code == 200
    done = do()
    assert done.status_code in (200, 201), done.text
    # The next one asks for nothing, for ten minutes.
    assert admin.post("/admin/fees/rules", json={"rate_bps": 300}).status_code == 201
    _forget(db, admin)
    refused = admin.post("/admin/fees/rules", json={"rate_bps": 350})
    assert error_code(refused) == "staff_password_required"


def test_a_staff_sign_in_of_a_moment_ago_asks_for_nothing(db: DbSession, admin: ApiClient) -> None:
    for step, do in _staff_steps(db, admin).items():
        assert do().status_code in (200, 201), step


def test_wrong_staff_passwords_count_like_wrong_sign_ins(db: DbSession, admin: ApiClient) -> None:
    _forget(db, admin)
    for _ in range(4):
        assert error_code(admin.post("/admin/prove", json={"password": "no"})) == (
            "staff_password_wrong"
        )
    # The right one in between takes none of them back: they limit the codes of the authenticator
    # too, and only a whole sign-in begins to count anew.
    assert admin.post("/admin/prove", json={"password": STAFF_PASSWORD}).status_code == 200
    db.rollback()
    assert db.scalars(select(StaffMember.failed_logins)).one() == 4
    _forget(db, admin)
    admin.post("/admin/prove", json={"password": "no"})
    refused = admin.post("/admin/prove", json={"password": STAFF_PASSWORD})
    assert (refused.status_code, error_code(refused)) == (429, "staff_locked")
    # Everyday work goes on, and so does taking somebody off.
    assert admin.get("/admin/today").status_code == 200


def test_switching_somebody_off_asks_for_nothing(db: DbSession, admin: ApiClient) -> None:
    member = join_staff(admin, _person(PERSON))[0]["id"]
    _forget(db, admin, 25)
    off = admin.post(f"/admin/staff/{member}/active", json={"active": False, "reason": "A danger"})
    assert off.status_code == 200, off.text


def test_a_setting_of_somebody_elses_is_refused_before_anything_is_asked(
    db: DbSession, admin: ApiClient
) -> None:
    support = staff_client(db, "0911000203", StaffRole.SUPPORT)
    _forget(db, support)
    refused = support.put("/admin/settings/support.contact", json={"value": "x"})
    assert error_code(refused) == "permission_denied"
    assert (
        error_code(support.post("/admin/fees/rules", json={"rate_bps": 1})) == "permission_denied"
    )


# == who hears of it ===============================================================================


def _told(db: DbSession, client: ApiClient, start: str) -> list[tuple[str, dict[str, Any]]]:
    me = client.get("/me").json()["id"]
    db.rollback()
    rows = db.scalars(
        select(Notification).where(Notification.user_id == me).order_by(Notification.id)
    )
    return [(row.template, row.params) for row in rows if row.template.startswith(start)]


def test_the_owner_hears_when_somebody_else_changes_the_team(
    db: DbSession, shop: tuple[ApiClient, str]
) -> None:
    owner, seller_id = shop
    settings.set_setting(db, "sellers.starter_seats", 9)
    db.commit()
    base = f"/seller/{seller_id}"
    manager = _person(PERSON, "Marta Manager")
    join_team(owner, seller_id, manager)
    # Nobody hears of their own step.
    assert _told(db, owner, "seller.team_") == []
    joined = join_team(manager, seller_id, _person(SECOND))
    ended, _ = make_team_link(manager, seller_id)
    for _ in range(2):  # pressed twice, told once
        assert manager.delete(f"{base}/invitations/{ended}").status_code == 200
    assert manager.delete(f"{base}/members/{joined['id']}").status_code == 200
    for _ in range(2):
        assert manager.post(f"{base}/members/{joined['id']}/restore").status_code == 200
    me = next(m for m in manager.get(f"{base}/members").json() if m["name"] == "Marta Manager")
    assert manager.delete(f"{base}/members/{me['id']}").status_code == 200
    told = _told(db, owner, "seller.team_")
    assert [template.removeprefix("seller.team_") for template, _ in told] == [
        "invited", "joined", "invited", "link_ended", "taken_off", "put_back", "left",
    ]  # fmt: skip
    for template, params in told:
        assert params["who"] == "Marta Manager"
        assert params["seller_id"] == seller_id
        assert datetime.fromisoformat(params["at"]).tzinfo
        about = {"joined": INVITED, "taken_off": INVITED, "put_back": INVITED,
                 "left": "Marta Manager"}.get(template.removeprefix("seller.team_"))  # fmt: skip
        assert params["person"] == about
    assert _told(db, manager, "seller.team_") == []


def test_every_other_super_administrator_hears_and_nobody_else(
    db: DbSession, admin: ApiClient
) -> None:
    other = staff_client(db, OTHER_ADMIN)
    operations = staff_client(db, "0911000201", StaffRole.OPERATIONS)
    switched_off = staff_client(db, "0911000204")
    db.execute(
        update(StaffMember)
        .where(StaffMember.user_id == switched_off.get("/me").json()["id"])
        .values(is_active=False)
    )
    db.commit()
    steps = _staff_steps(db, admin)
    before = len(_told(db, other, "staff."))
    for name in STAFF_STEPS:
        assert steps[name]().status_code in (200, 201), name
    ended, _ = make_staff_link(admin, StaffRole.FINANCE)
    assert admin.delete(f"/admin/staff/invitations/{ended}").status_code == 200
    # The same value again changes nothing, and tells nobody.
    assert steps["a setting"]().status_code == 200
    told = _told(db, other, "staff.")[before:]
    assert [template for template, _ in told] == [
        "staff.team_invited", "staff.team_joined", "staff.team_taken_off", "staff.team_put_back",
        "staff.team_role", "staff.team_way_back", "staff.team_way_back", "staff.fee_rule",
        "staff.setting", "staff.setting", "staff.team_invited", "staff.team_link_ended",
    ]  # fmt: skip
    said = dict(told)
    assert said["staff.fee_rule"]["rate_bps"] == 250
    assert said["staff.team_role"]["role"] == "finance"
    # What a text says is not told: it may be long, or say where money goes.
    words, limit = (p for t, p in told if t == "staff.setting")
    assert words["key"] == "support.contact"
    assert "value" not in words
    assert (limit["key"], limit["value"]) == ("orders.max_open_direct_orders", 7)
    assert "0911" not in str([p for p in told if p[0] == "staff.setting"])
    # Whoever it was, by name; and nobody of their own step, nor anybody who does not manage staff.
    assert {params["who"] for _, params in told} == {admin.get("/me").json()["name"]}
    assert _told(db, admin, "staff.team") == _told(db, admin, "staff.fee") == []
    assert _told(db, operations, "staff.team") == _told(db, operations, "staff.setting") == []
    # A risk limit that operations changes is told to both.
    risk = operations.put("/admin/settings/orders.max_open_direct_orders", json={"value": 8})
    assert risk.status_code == 200
    assert _told(db, admin, "staff.setting")[-1][1]["value"] == 8
    assert _told(db, other, "staff.setting")[-1][1]["value"] == 8


def test_whoever_is_taken_off_or_gets_another_role_hears_it_too(
    db: DbSession, admin: ApiClient, shop: tuple[ApiClient, str]
) -> None:
    """Also when they are no super administrator any more: they may be the only one who can say
    that it is wrong."""
    b, c = staff_client(db, OTHER_ADMIN), staff_client(db, "0911000204")
    ids = {row["phone_last4"]: row["id"] for row in admin.get("/admin/staff").json()}
    own_account = {}
    for client, phone, chat in ((b, OTHER_ADMIN, 71), (c, "0911000204", 72)):
        me = client.get("/me").json()["id"]
        db.execute(
            text(
                "update users set telegram_id = :t, bound_telegram_id = :t,"
                " telegram_linked_at = now() where id = :id"
            ),
            {"t": chat, "id": me},
        )
        db.commit()
        own_account[phone] = _person(phone)
    off = {"active": False, "reason": "A mistake"}
    assert admin.post(f"/admin/staff/{ids['0202']}/active", json=off).status_code == 200
    role = admin.post(f"/admin/staff/{ids['0204']}/role", json={"role": "support"})
    assert role.status_code == 200
    (told_b,) = _told(db, own_account[OTHER_ADMIN], "staff.")
    assert told_b[0] == "staff.you_switched_off"
    assert told_b[1]["who"] == "Staff Person"
    told_c = _told(db, own_account["0911000204"], "staff.")
    assert [template for template, _ in told_c] == ["staff.team_taken_off", "staff.you_role"]
    assert told_c[-1][1]["role"] == "support"
    assert _told(db, admin, "staff.") == []
    outbox.drain(limit=None)
    sent = {(one["telegram_id"], one["template"]) for one in read_dev_push_outbox()}
    assert (71, "staff.you_switched_off") in sent
    assert (72, "staff.you_role") in sent
    # A shop's member, taken off by somebody else and put back; and one who leaves.
    owner, seller_id = shop
    member = _person(PERSON)
    seat = join_team(owner, seller_id, member)["id"]
    assert owner.delete(f"/seller/{seller_id}/members/{seat}").status_code == 200
    (taken,) = _told(db, member, "seller.you_")
    assert taken[0] == "seller.you_taken_off"
    assert taken[1]["shop_name"]
    assert "seller_id" not in taken[1]  # its pages are closed to them
    assert owner.post(f"/seller/{seller_id}/members/{seat}/restore").status_code == 200
    assert [template for template, _ in _told(db, member, "seller.")][-1] == "seller.member_added"
    assert member.delete(f"/seller/{seller_id}/members/{seat}").status_code == 200
    assert len(_told(db, member, "seller.you_")) == 1


def test_an_account_without_a_name_is_called_by_its_number(
    db: DbSession, admin: ApiClient, shop: tuple[ApiClient, str]
) -> None:
    owner, seller_id = shop
    member = _person(PERSON)
    seat = join_team(owner, seller_id, member)["id"]
    db.execute(text("update users set name = null where phone = '+251911000050'"))
    db.commit()
    assert member.delete(f"/seller/{seller_id}/members/{seat}").status_code == 200
    (left,) = _told(db, owner, "seller.team_left")
    assert left[1]["person"] == left[1]["who"] == "+251911000050"
    other = staff_client(db, OTHER_ADMIN)
    db.execute(text("update users set name = null where phone = '+251911000200'"))
    db.commit()
    assert admin.post("/admin/fees/rules", json={"rate_bps": 250}).status_code == 201
    (fee,) = _told(db, other, "staff.fee_rule")
    # As the list of the staff shows it: only its end. And in Telegram neither.
    assert fee[1]["who"] == "…0200"
    assert "0200" not in texts.render_telegram("staff.fee_rule", fee[1], "en")


def _some(template: str) -> dict[str, Any]:
    params: dict[str, Any] = {
        "who": "Marta Manager", "person": "Tesfa Tadesse", "role": "support",
        "at": "2026-12-30T09:15:00+00:00", "rate_bps": 250, "cap_santim": None,
        "valid_from": "2027-01-01T00:00:00+03:00", "key": "support.contact",
    }  # fmt: skip
    if template.startswith("seller."):
        params |= {"role": "manager", "shop_name": "Alpha",
                   "seller_id": "0f0f0f0f-0f0f-4f0f-8f0f-0f0f0f0f0f0f"}  # fmt: skip
    return params


def test_telegram_says_what_and_when_and_never_who_or_what_is_written() -> None:
    for template in step_texts.TEMPLATES:
        for language in ("en", "am"):
            said = texts.render_telegram(template, _some(template), language)
            assert "{" not in said
            assert "Marta" not in said
            assert "Tesfa" not in said
            assert ("12:15" if language == "en" else "6:15") in said, said
            assert ("Alpha" in said) == template.startswith("seller.")
            rows = keyboards.for_notification(template, _some(template), language)
            assert rows is not None
            links = [button["url"] for row in rows["inline_keyboard"] for button in row]
            assert links[0].endswith(f"/{language}/account?show=messages")
            if template in step_texts.YOU:
                assert len(links) == 1  # no page that is closed to them
                continue
            assert links[1].endswith("/team" if template.startswith("seller.") else "/admin/staff")
        for key in ("at", "shop_name", "role", "rate_bps", "key"):
            words = texts.render_telegram(template, _some(template), "en")
            told = {k: v for k, v in _some(template).items() if k != key}
            try:
                assert texts.render_telegram(template, told, "en") == words
            except texts.UnsafeText:
                pass
            else:
                assert key != "at"
    fee = _some("staff.fee_rule")
    assert "with no maximum" in texts.render_telegram("staff.fee_rule", fee, "en")
    capped = texts.render_telegram("staff.fee_rule", {**fee, "cap_santim": 50_000}, "en")
    assert "at most ETB 500 for one order" in capped
    assert step_texts.percent(300) == "3%"
    assert step_texts.percent(250) == "2.5%"
    assert step_texts.percent(5) == "0.05%"
    with pytest.raises(texts.UnsafeText):
        texts.render_telegram(
            "seller.team_invited", {**_some("seller.team_invited"), "shop_name": "a\nb"}, "en"
        )


def test_who_is_no_super_administrator_any_more_gets_no_message_that_waited(
    db: DbSession, admin: ApiClient
) -> None:
    other = staff_client(db, OTHER_ADMIN)
    them = other.get("/me").json()["id"]
    db.execute(text("update users set telegram_id = 77, bound_telegram_id = 77, telegram_linked_at = now() where id = :id"),
               {"id": them})  # fmt: skip
    db.commit()
    assert admin.post("/admin/fees/rules", json={"rate_bps": 250}).status_code == 201
    outbox.drain(limit=None)
    assert [one["template"] for one in read_dev_push_outbox()] == ["staff.fee_rule"]
    assert admin.post("/admin/fees/rules", json={"rate_bps": 275}).status_code == 201
    db.execute(update(StaffMember).where(StaffMember.user_id == them).values(role="support"))
    db.commit()
    outbox.drain(limit=None)
    assert len(read_dev_push_outbox()) == 1
    db.rollback()
    last = db.scalars(select(NotificationDelivery).order_by(NotificationDelivery.id.desc())).first()
    assert last is not None
    assert last.status == "skipped"


# == every route is decided ========================================================================

# The password, or a sign-in of the last ten minutes, always.
ASKS = {
    "POST /seller/{seller_id}/invitations",
    "POST /seller/{seller_id}/invitations/{invitation_id}/confirm",
    "POST /seller/{seller_id}/members/{member_id}/restore",
    "POST /seller/{seller_id}/members/{member_id}/invitation",
    "POST /seller/{seller_id}/close",
    "POST /admin/staff/invitations",
    "POST /admin/staff/invitations/{invitation_id}/confirm",
    "POST /admin/staff/{staff_id}/role",
    "POST /admin/staff/{staff_id}/authenticator-link",
    "POST /admin/staff/{staff_id}/invitation",
    "POST /admin/fees/rules",
}
# Only sometimes, so the route asks itself; a test above, or of D-133, says when.
ASKS_SOMETIMES = {
    "POST /admin/staff/{staff_id}/active",  # to switch somebody on again
    "PUT /admin/settings/{key}",  # once it is known that they may change it
    "PUT /seller/{seller_id}/payout-account",  # not for the first one of an application
    "PUT /seller/{seller_id}/buyer-payment-account",  # not for the same one again
}
# The password stands in the route's own body, every time.
PASSWORD_EVERY_TIME = {
    "POST /admin/prove",
    "POST /admin/my-sign-in/password",
    "POST /admin/my-sign-in/authenticator",
    "POST /admin/my-sign-in/authenticator/confirm",  # begun with it
    "POST /admin/orders/seller-orders/{seller_order_id}/confirm-by-phone",
}
# Everyday work, and what ends a danger quickly: nothing is asked.
EVERYDAY = {
    "POST /admin/accounts/lookup",
    "POST /admin/accounts/recovery-codes/{code_id}/approve",
    "POST /admin/accounts/recovery-codes/{code_id}/reject",
    "POST /admin/accounts/{user_id}/recovery-code",
    "POST /admin/amharic/corrections/{reading_id}",
    "POST /admin/amharic/links",
    "DELETE /admin/amharic/links/{link_id}",
    "PUT /admin/amharic/texts/{text_hash}",
    "DELETE /admin/before-customers/{item}",
    "PUT /admin/before-customers/{item}",
    "POST /admin/bills/{bill_id}/answer",
    "POST /admin/bills/{bill_id}/more-time",
    "POST /admin/bills/{bill_id}/paid",
    "POST /admin/bills/{bill_id}/send",
    "POST /admin/bills/send",  # as sending one (D-193)
    "POST /admin/catalog/attributes",
    "PATCH /admin/catalog/attributes/{attribute_id}/names",
    "POST /admin/catalog/attributes/{attribute_id}/options",
    "POST /admin/catalog/brands",
    "POST /admin/catalog/categories",
    "PATCH /admin/catalog/categories/{category_id}",
    "PUT /admin/catalog/categories/{category_id}/attributes/{attribute_id}",
    "POST /admin/catalog/images/{image_id}/remove",
    "POST /admin/catalog/products",
    "POST /admin/catalog/products/{product_id}/aliases",
    "DELETE /admin/catalog/products/{product_id}/aliases/{alias_id}",
    "POST /admin/catalog/products/{product_id}/approve",
    "POST /admin/catalog/products/{product_id}/archive",
    "POST /admin/catalog/products/{product_id}/images",
    "PUT /admin/catalog/products/{product_id}/images/order",
    "POST /admin/catalog/products/{product_id}/merge",
    "PUT /admin/catalog/products/{product_id}/text",
    "POST /admin/catalog/products/{product_id}/variants",
    "POST /admin/catalog/restricted-terms",
    "DELETE /admin/catalog/restricted-terms/{term_id}",
    "POST /admin/data-requests/{request_id}/answer",
    "POST /admin/data-requests/{request_id}/close",
    "PATCH /admin/delivery/areas/{area_id}",
    "PATCH /admin/delivery/regions/{code}",
    "POST /admin/delivery/towns",
    "PATCH /admin/delivery/towns/{town_id}",
    "POST /admin/delivery/zones",
    "PATCH /admin/delivery/zones/{zone_id}",
    "POST /admin/delivery/zones/{zone_id}/areas",
    "PUT /admin/delivery/zones/{zone_id}/rates",
    "POST /admin/offers/{offer_id}/remove",
    "POST /admin/offers/{offer_id}/restore",
    "POST /admin/orders/seller-orders/{seller_order_id}/conversation",
    "POST /admin/orders/seller-orders/{seller_order_id}/decide-received",
    "POST /admin/orders/seller-orders/{seller_order_id}/dispatch",
    "POST /admin/orders/seller-orders/{seller_order_id}/end-reported",
    "POST /admin/orders/seller-orders/{seller_order_id}/look-at-report",
    "POST /admin/orders/seller-orders/{seller_order_id}/reissue-code",
    "POST /admin/orders/seller-orders/{seller_order_id}/resolve-problem",
    "POST /admin/orders/seller-orders/{seller_order_id}/rider-link",
    "POST /admin/product-requests/answer",
    "POST /admin/product-requests/wishes/{wish_id}/withdraw",
    "POST /admin/product-requests/{request_id}/called",
    "POST /admin/product-requests/{request_id}/open",
    "POST /admin/product-requests/{request_id}/release",
    "POST /admin/questions/{question_id}/put-back",
    "POST /admin/questions/{question_id}/take-down",
    "POST /admin/reports/{report_id}/resolve",
    "PUT /admin/rest-days/{day}",
    "POST /admin/reviews/{review_id}/moderate",
    "PUT /admin/rules/{kind}",
    "POST /admin/rules/{kind}/publish",
    "POST /admin/search/synonyms",
    "DELETE /admin/search/synonyms/{synonym_id}",
    "POST /admin/search/words",
    "DELETE /admin/search/words/{code}",
    "PUT /admin/search/words/{code}",
    "POST /admin/search/words/{code}/switch",
    "POST /admin/seller-orders/{seller_order_id}/fee-reversal",
    "POST /admin/sellers/invitations",
    "DELETE /admin/sellers/invitations/{invitation_id}",
    "POST /admin/sellers/{seller_id}/approve",
    "POST /admin/sellers/{seller_id}/documents/{document_id}/link",
    "POST /admin/sellers/{seller_id}/documents/{document_id}/review",
    "POST /admin/sellers/{seller_id}/recheck",
    "POST /admin/sellers/{seller_id}/reinstate",
    "POST /admin/sellers/{seller_id}/reject",
    "POST /admin/sellers/{seller_id}/request-documents",
    "POST /admin/sellers/{seller_id}/suspend",
    "PUT /admin/sellers/{seller_id}/town",
    "POST /admin/sellers/{seller_id}/verification-level",
    "DELETE /admin/staff/invitations/{invitation_id}",
    "POST /admin/telegram-removals/{removal_id}/approve",
    "POST /admin/telegram-removals/{removal_id}/check",
    "POST /admin/telegram-removals/{removal_id}/stop",
    "POST /seller/applications",
    "POST /seller/owed/{bill_id}/claim",
    "PUT /seller/{seller_id}/away",
    "POST /seller/{seller_id}/back",
    "POST /seller/{seller_id}/bills/{bill_id}/claim",
    "PUT /seller/{seller_id}/delivery",
    "POST /seller/{seller_id}/delivery/pick-up-only",
    "POST /seller/{seller_id}/documents",
    "PUT /seller/{seller_id}/documents/{document_id}/end",
    "POST /seller/{seller_id}/documents/{document_id}/link",
    "POST /seller/{seller_id}/first-steps",
    "PUT /seller/{seller_id}/hours",
    # D-216: taken back with one press, and they move no money and nobody's goods.
    "POST /seller/{seller_id}/buyers-refused",
    "DELETE /seller/{seller_id}/buyers-refused/{refusal_id}",
    "PUT /seller/{seller_id}/buyers-refused/confirmed-numbers",
    "POST /seller/{seller_id}/reports",
    "DELETE /seller/{seller_id}/invitations/{invitation_id}",
    "PATCH /seller/{seller_id}/legal",
    "POST /seller/{seller_id}/listings",
    "PATCH /seller/{seller_id}/listings/{product_id}",
    "POST /seller/{seller_id}/listings/{product_id}/digital-file",
    "PUT /seller/{seller_id}/listings/{product_id}/digital-link",
    # Its sizes and colours, and how many there are of each (D-209): as a price and a count are.
    "PUT /seller/{seller_id}/listings/{product_id}/choices",
    "PUT /seller/{seller_id}/listings/{product_id}/counts",
    "PUT /seller/{seller_id}/listings/{product_id}/photos/{image_id}/colour",
    "POST /seller/{seller_id}/listings/{product_id}/end",
    "POST /seller/{seller_id}/listings/{product_id}/photos",
    "POST /seller/{seller_id}/listings/{product_id}/photos/{image_id}/remove",
    "DELETE /seller/{seller_id}/members/{member_id}",
    "POST /seller/{seller_id}/offers",
    "POST /seller/{seller_id}/offers/check-in",
    "DELETE /seller/{seller_id}/offers/{offer_id}",
    "PATCH /seller/{seller_id}/offers/{offer_id}",
    "POST /seller/{seller_id}/offers/{offer_id}/pause",
    "POST /seller/{seller_id}/offers/{offer_id}/resume",
    "PUT /seller/{seller_id}/offers/{offer_id}/stock",
    "POST /seller/{seller_id}/orders/{seller_order_id}/confirm",
    "POST /seller/{seller_id}/orders/{seller_order_id}/conversation",
    "POST /seller/{seller_id}/orders/{seller_order_id}/decline",
    "POST /seller/{seller_id}/orders/{seller_order_id}/delivery-failed",
    "POST /seller/{seller_id}/orders/{seller_order_id}/dispatch",
    "POST /seller/{seller_id}/orders/{seller_order_id}/end-unpaid",
    "POST /seller/{seller_id}/orders/{seller_order_id}/handover",
    "POST /seller/{seller_id}/orders/{seller_order_id}/payment",
    "POST /seller/{seller_id}/orders/{seller_order_id}/payment-not-received",
    "POST /seller/{seller_id}/orders/{seller_order_id}/problem/answer",
    # Its own prices, to its own chat (D-202).
    "POST /seller/{seller_id}/price-list/send",
    "POST /seller/{seller_id}/orders/{seller_order_id}/problem/done",
    # The drafts that its own posts became (D-210): what goes up is a product as from the form.
    "PUT /seller/{seller_id}/posts/for-all",
    "POST /seller/{seller_id}/posts/put-up",
    "POST /seller/{seller_id}/posts/read",
    "POST /seller/{seller_id}/posts/throw-away",
    "PATCH /seller/{seller_id}/posts/{post_id}",
    "POST /seller/{seller_id}/posts/{post_id}/photos/{photo_id}/again",
    "DELETE /seller/{seller_id}/posts/{post_id}/photos/{photo_id}",
    # Whose posts they are: staff who look at listings (D-210).
    "POST /admin/brought-channels/{channel_id}/{seller_id}",
    "POST /seller/{seller_id}/orders/{seller_order_id}/problem/goods-good",
    "POST /seller/{seller_id}/orders/{seller_order_id}/problem/photos",
    "POST /seller/{seller_id}/orders/{seller_order_id}/problem/reply",
    "POST /seller/{seller_id}/orders/{seller_order_id}/ready",
    "POST /seller/{seller_id}/orders/{seller_order_id}/return",
    "DELETE /seller/{seller_id}/orders/{seller_order_id}/rider-link",
    "POST /seller/{seller_id}/orders/{seller_order_id}/rider-link",
    "POST /seller/{seller_id}/photos/{image_id}/withdraw",
    "POST /seller/{seller_id}/product-proposals",
    "POST /seller/{seller_id}/products/{product_id}/photos",
    "POST /seller/{seller_id}/questions/{question_id}/answer",
    "PUT /seller/{seller_id}/rest-days/{day}",
    "POST /seller/{seller_id}/reviews/{review_id}/reply",
    "POST /seller/{seller_id}/rules/accept",
    "PATCH /seller/{seller_id}/store",
    "DELETE /seller/{seller_id}/store/logo",
    "POST /seller/{seller_id}/store/logo",
    "POST /seller/{seller_id}/submit",
}


def test_every_route_for_staff_and_shops_says_whether_it_asks() -> None:
    """A new route that changes something: is it one of the founder's important steps (D-190)? Then
    `proved=True` stands where its permission does, and it goes into `ASKS`."""
    found, asks = set(), set()
    for name, route in writing_routes():
        if name.split(" ")[1].startswith(("/admin", "/seller")):
            found.add(name)
            if any(getattr(one, "proved", False) for one in depends_on(route)):
                asks.add(name)
    assert asks == ASKS
    kinds = (ASKS, ASKS_SOMETIMES, PASSWORD_EVERY_TIME, EVERYDAY)
    assert found == set().union(*kinds), found ^ set().union(*kinds)
    assert sum(map(len, kinds)) == len(found)


# == three addresses for one order =================================================================


@pytest.fixture
def order(db: DbSession, email_on: SmtpStandIn, telegram_linking: Any) -> Kept:
    made = Kept(Bazaar(db, stock=60), db)
    outbox.drain(limit=None)
    return made


def _left(order: Kept) -> tuple[int, bool]:
    state = order.state()
    return state["addresses_left"], state["email_can_change"]


def test_an_order_goes_to_three_different_addresses_at_the_most(
    order: Kept, db: DbSession, email_on: SmtpStandIn
) -> None:
    assert _left(order) == (3, False)
    assert order.by_email("one@example.com").status_code == 200
    assert _left(order) == (2, True)
    # The same inbox again is no new address, however it is written.
    assert order.by_email("ONE@example.com").status_code == 200
    assert order.by_email("one+markx@example.com").status_code == 200
    assert _left(order) == (2, True)
    assert order.by_email("two@example.com").status_code == 200
    assert _left(order) == (1, True)
    db.execute(text("delete from rate_limit_counters"))
    db.commit()
    assert order.by_email("three@example.com").status_code == 200
    assert _left(order) == (0, False)
    refused = order.by_email("four@example.com")
    assert (refused.status_code, error_code(refused)) == (409, "kept_email_corrected")
    assert "three" in refused.json()["error"]["message"]
    # One of the three is not a fourth.
    assert order.by_email("two@example.com").status_code == 200
    assert _left(order) == (0, False)
    outbox.drain(limit=None)
    assert _mails(email_on, "four@example.com") == []
    assert len(_mails(email_on, "two@example.com")) == 1
    assert _mails(email_on, "three@example.com") == []  # corrected before it went out


def test_an_address_that_said_not_mine_counts_too(order: Kept, db: DbSession) -> None:
    for n, address in enumerate(("one@example.com", "two@example.com", "three@example.com")):
        assert order.by_email(address).status_code == 200, n
        kept_now = db.scalars(select(KeptOrder).execution_options(populate_existing=True)).one()
        token = kept.end_link(kept_now, "en", not_mine=True).partition("#")[2]
        ended = ApiClient().post("/guest-orders/emails", json={"token": token, "again": False})
        assert ended.status_code == 200, ended.text
        db.rollback()
    assert error_code(order.by_email("four@example.com")) == "kept_email_corrected"


def test_an_order_from_before_counts_what_it_went_to(order: Kept, db: DbSession) -> None:
    """A row from before D-190 has no list: today's address counts, and the one before it if it was
    corrected."""
    order.by_email("one@example.com")
    order.by_email("two@example.com")
    db.execute(text("update kept_orders set address_refs = '{}'"))
    db.commit()
    assert _left(order) == (1, True)
    assert order.by_email("three@example.com").status_code == 200
    assert _left(order) == (0, False)
    assert error_code(order.by_email("four@example.com")) == "kept_email_corrected"


def test_addresses_typed_in_the_same_moment_are_three_all_the_same(
    order: Kept, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(kept, "ADDRESSES_PER_BROWSER_PER_DAY", 100)
    together = threading.Barrier(8)

    def type_one(n: int) -> int:
        together.wait()
        return int(order.by_email(f"somebody{n}@example.com", ip=f"198.51.{n}.9").status_code)

    with ThreadPoolExecutor(8) as crowd:
        answers = sorted(crowd.map(type_one, range(8)))
    assert answers == [200] * 3 + [409] * 5
    db.rollback()
    refs = db.scalars(select(KeptOrder.address_refs)).one()
    assert len(set(refs)) == 3


def test_the_count_outlives_nothing_but_the_order(order: Kept, db: DbSession) -> None:
    """The clean-up takes the addresses' hashes away with the address, and from then on the order
    cannot be kept at all."""
    assert order.by_email("one@example.com").status_code == 200
    db.execute(text("update orders set created_at = created_at - interval '200 days'"))
    db.commit()
    assert kept.forget(db, datetime.now(UTC)) == 1
    db.commit()
    row = db.scalars(select(KeptOrder).execution_options(populate_existing=True)).one()
    assert (row.address_refs, row.email_ref, row.email) == ([], None, None)
    assert error_code(order.by_email("two@example.com")) in (
        "kept_order_over", "tracking_link_invalid",
    )  # fmt: skip


def test_a_password_is_worked_out_before_the_shop_is_locked(
    db: DbSession, shop: tuple[ApiClient, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nobody who orders from the shop waits for its owner's password (D-133)."""
    owner, seller_id = shop
    _forget(db, owner)
    from markx.accounts import passwords

    free: list[bool] = []

    def look(kept_hash: str, password: str) -> bool:
        db.rollback()
        db.execute(select(Seller.id).where(Seller.id == seller_id).with_for_update(nowait=True))
        db.rollback()
        free.append(True)
        return security.verify_password(kept_hash, password)

    monkeypatch.setattr(passwords, "verify_password", look)
    pay = {"kind": "telebirr", "account_name": "Abebe", "account_number": "0911000999"}
    done = owner.put(
        f"/seller/{seller_id}/buyer-payment-account", json={**pay, "password": PASSWORD}
    )
    assert (done.status_code, free) == (200, [True])

"""D-202: the single rules of a page inside Telegram, each on its own, and what happens when several
things happen at once. Each fails when its rule is taken out."""

from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import Session, TelegramAppState, TelegramAppVisit, User
from markx.inside import links, service, to_chat
from tests import telegram_play as tg
from tests.api.test_d119_email_sign_in import PASSWORD, _register
from tests.api.test_d202_inside_telegram import (
    A_TG,
    B_TG,
    EMAIL,
    PHONE,
    _create,
    _data,
    _open,
    _send,
    _state,
)
from tests.conftest import ApiClient, error_code

pytestmark = [
    pytest.mark.founders_telegram_choice,
    pytest.mark.usefixtures("telegram_linking"),
]


def _clone(page: ApiClient) -> ApiClient:
    """Another request of the same page."""
    other = ApiClient()
    other.http.cookies.update(page.http.cookies)
    return other


def _together(*jobs: Callable[[], Any]) -> list[Any]:
    gate = threading.Barrier(len(jobs))

    def run(job: Callable[[], Any]) -> Any:
        gate.wait(30)
        return job()

    with ThreadPoolExecutor(len(jobs)) as pool:
        return [one.result(timeout=60) for one in [pool.submit(run, job) for job in jobs]]


def _live(db: DbSession) -> int:
    db.expire_all()
    return int(
        db.scalar(select(func.count()).select_from(Session).where(Session.revoked_at.is_(None)))
        or 0
    )


# -- who comes in --------------------------------------------------------------------------------


def test_a_telegram_that_is_being_taken_off_for_good_does_not_come_in(
    db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D-135: until it is off it can still be called back, by the owner alone."""
    page = ApiClient()
    _open(page, A_TG)
    _create(page)
    page.post("/auth/sign-out")
    monkeypatch.setattr(service.recovery_codes, "telegram_removal_waits", lambda *_: True)
    opened = _open(page, A_TG)
    assert (opened["standing"], opened["signed_in"]) == ("being_removed", False)
    late = page.post("/telegram-app/enter")
    assert (late.status_code, error_code(late)) == (409, "telegram_app_being_removed")
    assert page.get("/me").status_code == 401


def test_the_earlier_page_and_its_sign_in_end_when_telegram_opens_a_new_one(db: DbSession) -> None:
    phone = ApiClient()
    _open(phone, A_TG)
    before = _clone(phone)
    _open(phone, B_TG)
    assert _state(before)["standing"] == "none"
    _create(phone)
    assert _live(db) == 1
    # A new account in the same browser: whoever was signed in there is so no more.
    other = ApiClient()
    _open(other, 760_000_044)
    other.post("/telegram-app/sign-in-email", json={"email": EMAIL, "password": PASSWORD})
    _register(ApiClient(), EMAIL)
    signed = other.post("/telegram-app/sign-in-email", json={"email": EMAIL, "password": PASSWORD})
    assert signed.status_code == 200, signed.text
    count = _live(db)
    _create(other)
    assert _live(db) == count


def test_an_account_that_was_blocked_or_lost_its_telegram_meanwhile_does_not_come_in(
    db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Between the first look and the one with the account held."""
    page = ApiClient()
    _open(page, A_TG)
    _create(page)
    page.post("/auth/sign-out")
    real = service.standing_of
    looks: list[int] = []

    def first_look(side: DbSession, telegram_id: int) -> service.Standing:
        found = real(side, telegram_id)
        if not looks:
            db.execute(update(User).values(status="blocked"))
            db.commit()
        looks.append(1)
        return found

    monkeypatch.setattr(service, "standing_of", first_look)
    opened = _open(page, A_TG)
    assert opened["signed_in"] is False
    assert page.get("/me").status_code == 401


# -- the number ----------------------------------------------------------------------------------


def test_the_number_goes_to_no_account_with_another_telegram(db: DbSession) -> None:
    """Signed in with an email address: the number is that of whoever holds the phone."""
    _register(ApiClient(), EMAIL)
    page = ApiClient()
    _open(page, A_TG)
    page.post("/telegram-app/sign-in-email", json={"email": EMAIL, "password": PASSWORD})
    page.post("/telegram-app/phone/ask")
    tg.share_phone(A_TG, PHONE)
    took = page.post("/telegram-app/phone").json()
    assert (took["state"], took["of_another"]) == ("here", False)
    assert page.get("/me").json()["phone"] is None


def test_a_number_that_nobody_takes_is_gone_after_three_minutes(db: DbSession) -> None:
    page = ApiClient()
    _open(page, A_TG)
    page.post("/telegram-app/phone/ask")
    tg.share_phone(A_TG, PHONE)
    now = datetime.now(UTC)
    assert service.forget_numbers(db, now + timedelta(minutes=2)) == 0
    assert service.forget_numbers(db, now + timedelta(minutes=4)) == 1
    db.commit()
    assert db.scalar(select(TelegramAppVisit.phone)) is None
    # One that was asked for long ago is not taken, and one that comes too late is not kept.
    page.post("/telegram-app/phone/ask")
    tg.share_phone(A_TG, PHONE)
    late = {"phone_asked_at": now - timedelta(minutes=4)}
    db.execute(update(TelegramAppVisit).values(**late))
    db.commit()
    assert page.post("/telegram-app/phone").json()["state"] == "none"
    page.post("/telegram-app/phone/ask")
    db.execute(update(TelegramAppVisit).values(**late))
    db.commit()
    tg.share_phone(A_TG, PHONE)
    db.expire_all()
    assert db.scalar(select(TelegramAppVisit.phone)) is None


# -- messages ------------------------------------------------------------------------------------


def test_a_yes_in_one_telegram_says_nothing_about_another(db: DbSession) -> None:
    _register(ApiClient(), EMAIL)
    db.execute(
        update(User).values(
            telegram_id=B_TG, bound_telegram_id=B_TG, telegram_linked_at=func.now(),
            telegram_refused_at=func.now(),
        )
    )  # fmt: skip
    db.commit()
    page = ApiClient()
    _open(page, A_TG)
    page.post("/telegram-app/sign-in-email", json={"email": EMAIL, "password": PASSWORD})
    assert page.post("/telegram-app/may-write").status_code == 200
    db.expire_all()
    assert db.scalars(select(User)).one().telegram_refused_at is not None


def test_there_is_an_end_to_what_is_sent_into_a_chat() -> None:
    page = ApiClient()
    _open(page, A_TG)
    _create(page)
    too_much = b"\x89PNG\r\n\x1a\n" + bytes(to_chat.MOST_BYTES)
    large = page.post(
        "/telegram-app/send-file", files={"file": ("sign.png", too_much, "image/png")}
    )
    assert large.status_code in (413, 422), large.text
    answers = [_send(page).status_code for _ in range(to_chat.SENDS_PER_HOUR + 1)]
    assert answers.count(429) >= 1
    assert answers[0] == 200


def test_a_bot_with_another_name_has_no_links(db: DbSession) -> None:
    now = datetime.now(UTC)
    db.merge(
        TelegramAppState(id=1, ready=True, username="another_bot", ready_since=now, looked_at=now)
    )
    db.commit()
    links.forget()
    assert links.bot_of(db) is None
    assert _state(ApiClient())["bot"] is None


# -- at once -------------------------------------------------------------------------------------


def test_pressed_three_times_at_once_it_makes_one_account(db: DbSession) -> None:
    for turn in range(3):
        one, two = ApiClient(), ApiClient()
        _open(one, A_TG + 100 + turn)
        _open(two, A_TG + 100 + turn)
        done = _together(
            *(
                lambda page=page: page.post("/telegram-app/create", json={"language": "am"})
                for page in (one, two, _clone(one))
            )
        )
        assert sorted(answer.status_code for answer in done) == [201, 409, 409]


def test_the_same_data_at_once_opens_one_page() -> None:
    data = _data(A_TG)
    done = _together(
        *(
            lambda page=page: page.post("/telegram-app/open", json={"init_data": data})
            for page in (ApiClient(), ApiClient(), ApiClient(), ApiClient())
        )
    )
    assert sorted(answer.status_code for answer in done) == [200, 403, 403, 403]


def test_everything_at_once_ends_without_a_fault(db: DbSession) -> None:
    """Whatever takes two locks here, against each other: no deadlock, and no answer of a fault."""
    for turn in range(3):
        telegram_id = A_TG + 200 + turn
        page = ApiClient()
        _open(page, telegram_id)
        _create(page)
        page.post("/telegram-app/phone/ask")
        second = ApiClient()
        _open(second, telegram_id)
        third = ApiClient()
        _open(third, telegram_id)
        fresh = _data(telegram_id)
        done = _together(
            lambda page=second: page.post("/auth/sign-out-everywhere"),
            lambda page=page: _clone(page).post("/telegram-app/enter"),
            lambda data=fresh: ApiClient().post("/telegram-app/open", json={"init_data": data}),
            lambda who=telegram_id, n=turn: tg.share_phone(who, f"25191133{4400 + n}"),
            lambda page=page: page.post("/telegram-app/phone"),
            lambda page=third: page.delete("/me/telegram"),
            lambda page=page: page.post("/telegram-app/may-write"),
        )
        codes = [answer.status_code for answer in done if hasattr(answer, "status_code")]
        assert len(codes) == 6
        assert max(codes) < 500, codes

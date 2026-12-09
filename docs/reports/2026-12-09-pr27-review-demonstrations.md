# Appendix to the outside review of pull request #27: the demonstrations

**For the engineer who fixes D1 and D2**
(`docs/reports/2026-12-09-pr27-independent-review.md`). These six tests
were written for the review on 9 December 2026. They ran against pull
request #27's commit `ece22dc` and were never committed to it.

**Each one passes while the problem it shows is present.** Tests 1 to 4
are written that way. Tests 5 and 6 check things that are right today:
the timing of check 2, and the request-forgery checks of check 8.

To reproduce: save the code below as `apps/api/tests/api/` plus any file
name starting `test_`, on the pull request's branch, and run it with
`uv run pytest -s` from `apps/api`.

After the fix, turn tests 1 to 3 around so that they become guards:

1. The owner with the right password signs in.
2. The genuine staff code works.
3. No code is offered for an account with a Telegram account bound to it.

Test 4 shows how far a takeover reaches. It is the founder's question
(F-24) whether a staff tool may ever unbind a Telegram account.

```python
"""Independent review of pull request #27 (D-119): demonstrations only.

Never committed or pushed. Each test PASSES when the problem it describes
is present, with the PR's DEFAULT settings (nothing lowered).
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from markx.accounts import telegram_sign_in
from markx.accounts.models import StaffRole, User
from tests import telegram_play as tg
from tests.conftest import ApiClient, error_code
from tests.factories import staff_client

PASSWORD = "a long enough secret"
NEW_PASSWORD = "the strangers new secret"
EMAIL = "abebe@example.com"


def _register(client: ApiClient, email: str = EMAIL) -> Any:
    body = {"name": "Abebe Kebede", "email": email, "password": PASSWORD, "language": "en"}
    return client.post("/auth/email/register", json=body)


def _sign_in(client: ApiClient, password: str = PASSWORD, email: str = EMAIL) -> Any:
    return client.post("/auth/email/sign-in", json={"email": email, "password": password})


# -- Check 3: an outsider locks a real person out ------------------------------------------


def test_outsider_locks_the_owner_out_with_default_settings() -> None:
    owner_home = ApiClient(ip="192.0.2.10")
    assert _register(owner_home).status_code == 201
    # A stranger who knows only the address: 5 wrong guesses from each of four
    # addresses in four different networks (20 = auth.password_failures_per_account_per_hour).
    for net in ("198.51.100.7", "203.0.113.7", "100.64.1.7", "172.16.5.7"):
        stranger = ApiClient(ip=net)
        for _ in range(5):
            assert _sign_in(stranger, password="a wrong guess here").status_code == 401
    # The owner, from their own network, with the RIGHT password: refused.
    owner = ApiClient(ip="192.0.2.10")
    answer = _sign_in(owner)
    assert answer.status_code == 429, answer.text
    assert error_code(answer) == "password_sign_in_paused"
    # And from a phone on a sixth network: refused too.
    assert _sign_in(ApiClient(ip="10.20.30.40")).status_code == 429


def test_outsider_lock_also_blocks_the_staff_recovery_code(db: DbSession) -> None:
    owner_home = ApiClient(ip="192.0.2.11")
    assert _register(owner_home).status_code == 201
    support = staff_client(db, "0911000310", StaffRole.SUPPORT)
    user_id = support.post("/admin/accounts/lookup", json={"email": EMAIL}).json()["user_id"]
    code = support.post(f"/admin/accounts/{user_id}/recovery-code").json()["code"]
    for net in ("198.51.100.8", "203.0.113.8", "100.64.1.8", "172.16.5.8"):
        stranger = ApiClient(ip=net)
        for _ in range(5):
            _sign_in(stranger, password="a wrong guess here")
    # The owner, with the genuine code staff just read out to them: refused.
    recovered = ApiClient(ip="192.0.2.11").post(
        "/auth/email/recover",
        json={"email": EMAIL, "code": code, "new_password": "the owners new secret"},
    )
    assert recovered.status_code == 429, recovered.text
    assert error_code(recovered) == "password_sign_in_paused"


# -- Check 4/5: a recycled phone number and the staff recovery tool -------------------------

A_TG = 720_400_100
STRANGER_TG = 720_400_999
PHONE = "251911667788"
E164 = "+251911667788"


@pytest.mark.usefixtures("telegram_linking")
def test_a_recycled_number_holder_passes_the_staff_tools_suggested_check(db: DbSession) -> None:
    # Person A: Telegram A_TG with number P, then adds an email and password.
    a = ApiClient(ip="192.0.2.20")
    tg.sign_in(a, A_TG, PHONE)
    assert a.post("/me/email", json={"email": EMAIL, "password": PASSWORD}).status_code == 200
    # P is recycled to a stranger. Rule 2a holds for Telegram: refused.
    stranger = ApiClient(ip="203.0.113.20")
    tg.open_link(tg.start(stranger), STRANGER_TG)
    assert tg.share_phone(STRANGER_TG, PHONE)["text"] == telegram_sign_in.REPLIES["refused"]
    assert tg.check(stranger).json()["reason"] == "phone_on_other_telegram"
    # The stranger calls support. The tool shows the number masked; the
    # on-screen guidance tells staff to ask for "the phone number on the
    # account", which the stranger, who now holds P, knows in full.
    support = staff_client(db, "0911000311", StaffRole.SUPPORT)
    found = support.post("/admin/accounts/lookup", json={"email": EMAIL}).json()
    assert found["phone_masked"] == "+2519••••7788"
    assert E164.endswith(found["phone_masked"][-4:])
    # Telegram is connected (A could recover alone), yet a code is still offered.
    assert found["telegram_connected"] is True
    made = support.post(f"/admin/accounts/{found['user_id']}/recovery-code")
    assert made.status_code == 201, made.text
    # The stranger uses it and is inside A's account; A is signed out.
    inside = ApiClient(ip="203.0.113.20")
    recovered = inside.post(
        "/auth/email/recover",
        json={"email": EMAIL, "code": made.json()["code"], "new_password": NEW_PASSWORD},
    )
    assert recovered.status_code == 200, recovered.text
    me = inside.get("/me").json()
    assert me["phone"] == E164 and me["email"] == EMAIL
    assert a.get("/me").status_code == 401
    db.rollback()
    user = db.scalar(select(User).where(User.email == EMAIL))
    assert user is not None and user.bound_telegram_id == A_TG


@pytest.mark.usefixtures("telegram_linking")
def test_after_a_code_takeover_the_taker_can_bind_their_own_telegram_for_good(
    db: DbSession,
) -> None:
    # An email-only account (no Telegram ever), taken over with a staff code.
    owner = ApiClient(ip="192.0.2.30")
    assert _register(owner).status_code == 201
    support = staff_client(db, "0911000312", StaffRole.SUPPORT)
    user_id = support.post("/admin/accounts/lookup", json={"email": EMAIL}).json()["user_id"]
    code = support.post(f"/admin/accounts/{user_id}/recovery-code").json()["code"]
    taker = ApiClient(ip="203.0.113.30")
    assert (
        taker.post(
            "/auth/email/recover",
            json={"email": EMAIL, "code": code, "new_password": NEW_PASSWORD},
        ).status_code
        == 200
    )
    # The taker connects their own Telegram: bound to the account for good.
    link = taker.post("/me/telegram/link")
    assert link.status_code == 201, link.text
    payload = link.json()["link"].rsplit("=", 1)[1]
    tg.open_link(payload, STRANGER_TG)
    db.rollback()
    user = db.get(User, uuid.UUID(user_id))
    assert user is not None and user.bound_telegram_id == STRANGER_TG
    # Even after the owner gets a second code and a new password, the taker
    # signs in with Telegram and, within 30 minutes, sets a password again.
    code2 = support.post(f"/admin/accounts/{user_id}/recovery-code").json()["code"]
    assert (
        ApiClient(ip="192.0.2.30")
        .post(
            "/auth/email/recover",
            json={"email": EMAIL, "code": code2, "new_password": "the owners new secret"},
        )
        .status_code
        == 200
    )
    again = ApiClient(ip="203.0.113.31")
    signed = tg.sign_in(again, STRANGER_TG, "251911778899")
    assert signed["me"]["id"] == str(user_id)
    assert again.post("/me/password", json={"new_password": "taken again secret"}).status_code == 200


# -- Check 2: an unknown address and a wrong password take about the same time ------------


def test_timing_unknown_address_vs_wrong_password(db: DbSession) -> None:
    import statistics
    import time

    from markx.core import settings_store

    settings_store.set_setting(db, "auth.password_failures_before_pause", 100)  # its maximum
    settings_store.set_setting(db, "auth.password_failures_per_account_per_hour", 1000)
    settings_store.set_setting(db, "auth.password_attempts_per_ip_per_hour", 10000)
    settings_store.set_setting(db, "auth.password_attempts_per_network_per_hour", 100000)
    db.commit()
    assert _register(ApiClient(ip="192.0.2.40")).status_code == 201
    known: list[float] = []
    unknown: list[float] = []
    client = ApiClient(ip="192.0.2.41")
    for i in range(40):
        for email, bucket in ((EMAIL, known), (f"nobody{i}@example.com", unknown)):
            start = time.perf_counter()
            answer = _sign_in(client, password="a wrong guess here", email=email)
            bucket.append(time.perf_counter() - start)
            assert answer.status_code == 401
    k, u = statistics.median(known), statistics.median(unknown)
    print(f"\nTIMING median wrong-password={k * 1000:.1f} ms unknown-address={u * 1000:.1f} ms "
          f"difference={abs(k - u) * 1000:.1f} ms ({abs(k - u) / k * 100:.1f}%)")
    assert abs(k - u) / k < 0.15


# -- Check 8: the existing request-forgery protections cover the new routes ----------------


def test_new_routes_keep_the_request_forgery_checks() -> None:
    owner = ApiClient(ip="192.0.2.50")
    assert _register(owner).status_code == 201
    # Without the app's own header (a plain cross-site form post): refused.
    bare = ApiClient(ip="192.0.2.51", send_client_header=False)
    for path, body in (
        ("/auth/email/sign-in", {"email": EMAIL, "password": PASSWORD}),
        ("/auth/email/register", {"name": "X", "email": "x@example.com", "password": PASSWORD}),
        ("/auth/email/recover", {"email": EMAIL, "code": "12345678", "new_password": PASSWORD}),
    ):
        answer = bare.post(path, json=body)
        assert answer.status_code == 403, (path, answer.text)
        assert error_code(answer) == "csrf_header_missing"
    # Another site's origin: refused.
    foreign = owner.post(
        "/auth/email/sign-in", json={"email": EMAIL, "password": PASSWORD},
        headers={"Origin": "https://evil.example"},
    )
    assert error_code(foreign) == "csrf_origin_mismatch"
    # A signed-in cookie session without its CSRF token: refused on the new /me routes.
    owner.send_csrf = False
    for path, body in (
        ("/me/password", {"current_password": PASSWORD, "new_password": NEW_PASSWORD}),
        ("/me/email", {"email": "y@example.com", "password": PASSWORD}),
    ):
        answer = owner.post(path, json=body)
        assert error_code(answer) == "csrf_token_invalid", (path, answer.text)
```

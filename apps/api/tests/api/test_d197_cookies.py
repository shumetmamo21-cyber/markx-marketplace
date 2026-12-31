"""Each cookie is bound to exactly this one address (F-33, D-197)."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy.orm import Session

from markx.core.config import get_config
from tests.bazaar import Bazaar
from tests.conftest import ApiClient
from tests.factories import add_to_cart


@pytest.fixture
def bazaar(db: Session) -> Bazaar:
    return Bazaar(db)


@pytest.fixture
def over_https(bazaar: Bazaar, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_config(), "cookie_secure", True)


def _browser() -> ApiClient:
    client = ApiClient()
    client.http.base_url = "https://testserver"  # type: ignore[assignment]
    return client


def _given(answer: Any) -> dict[str, str]:
    """Name -> everything behind it, as a browser gets it."""
    lines = [value for key, value in answer.headers.multi_items() if key == "set-cookie"]
    return {line.split("=", 1)[0]: line.split(";", 1)[1].lower() for line in lines}


def _is_bound(marks: str) -> bool:
    """What a browser asks of a name that begins with __Host-, or it drops the cookie."""
    return (
        "; secure" in marks and "path=/;" in f"{marks};".replace(" ", "") and "domain" not in marks
    )


@pytest.mark.usefixtures("over_https")
def test_every_cookie_of_somebody_who_signs_in_and_out_is_bound(bazaar: Bazaar) -> None:
    visitor = _browser()
    carts = _given(visitor.put(f"/cart/items/{bazaar.a128['id']}", json={"quantity": 1}))
    assert list(carts) == ["__Host-cart"]
    visitor.sign_in("0911555077")
    assert {"__Host-session", "__Host-csrf"} <= set(visitor.http.cookies)
    assert not [name for name in visitor.http.cookies if not name.startswith("__Host-")]
    out = _given(visitor.post("/auth/sign-out"))
    # Also the line that takes one away has the marks: a browser ignores it otherwise.
    assert {"__Host-session", "__Host-csrf"} <= set(out)
    assert all(_is_bound(marks) for marks in (*carts.values(), *out.values()))
    assert visitor.get("/me").status_code == 401


@pytest.mark.usefixtures("over_https")
def test_a_session_that_another_site_has_put_there_opens_nothing() -> None:
    """Any site under the same domain can set a cookie with an ordinary name for all of it."""
    thief = _browser()
    thief.sign_in("0911555078")
    token = thief.http.cookies["__Host-session"]
    victim = _browser()
    victim.http.cookies.set("markx_session", token)
    assert victim.get("/me").status_code == 401


def test_a_laptop_without_https_keeps_the_plain_names(bazaar: Bazaar) -> None:
    visitor = ApiClient()
    add_to_cart(visitor, bazaar.a128["id"])
    assert list(visitor.http.cookies) == ["markx_cart"]

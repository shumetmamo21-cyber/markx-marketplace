"""The people of the play and what they do, each over the same calls as the pages.

A person has a browser of their own (a cookie jar and a network address), perhaps an account in
Telegram, and perhaps a mailbox. What they see and are told passes the book's guard, which knows
what is not theirs (`guard.py`).
"""

from __future__ import annotations

import io
import itertools
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar
from urllib.parse import parse_qs, urlsplit

import pyotp
from anyio.from_thread import BlockingPortal, start_blocking_portal
from fastapi.testclient import TestClient
from PIL import Image

from markx.core.brand import BRAND
from play.guard import Guard
from play.outside import Heard
from play.world import WEBHOOK_SECRET, World

PASSWORD = "seven green umbrellas"  # noqa: S105 (made up)
_updates = itertools.count(700_000)
_CODE = re.compile(r"^([0-9]{6})\n\n")


_running: list[Any] = []


def _portal() -> BlockingPortal:
    if not _running:
        kept = start_blocking_portal()  # over with the process
        _running.extend((kept.__enter__(), kept))
    portal: BlockingPortal = _running[0]
    return portal


class Refused(Exception):
    """MarkX said no: with which words of its own."""

    def __init__(self, status: int, code: str, details: Any = None) -> None:
        super().__init__(f"{status} {code}")
        self.status, self.code, self.details = status, code, details or {}


def refused(act: Callable[[], Any], *codes: str) -> Refused:
    """MarkX must say no to this, in one of these words of its own."""
    try:
        act()
    except Refused as no:
        if no.code in codes:
            return no
        raise
    raise AssertionError(f"{BRAND} took what it must refuse: {codes}")


class Browser:
    """As the web app calls: its header on every request, and the CSRF cookie sent back."""

    all: ClassVar[list[Browser]] = []

    def __init__(self, owner: str, ip: str, guard: Guard) -> None:
        from markx.main import app

        self.owner, self.guard = owner, guard
        self.http = TestClient(app, raise_server_exceptions=False, client=(ip, 50000))
        self.http.portal = _portal()  # one for all of them, and not a new one for each call
        self.calls = 0
        # What lies in the cart, and since when; and every browser of the play, to count them.
        self.cart: dict[str, datetime] = {}
        # What was searched for with words: when, and how much was found.
        self.searches: list[tuple[datetime, int]] = []
        Browser.all.append(self)
        # How this person comes in again when the session is over.
        self.comes_back: Callable[[], None] | None = None

    def raw(self, method: str, path: str, **more: Any) -> Any:
        headers = {"X-MarkX-Client": "web", **(more.pop("headers", None) or {})}
        csrf = self.http.cookies.get("markx_csrf")
        if csrf and method != "GET":
            headers["X-CSRF-Token"] = csrf
        path = path if path.startswith("/api/") else f"/api/v1{path}"
        self.calls += 1
        answer = self.http.request(method, path, headers=headers, **more)
        if answer.headers.get("content-type", "").startswith(("text/", "application/")):
            head = answer.headers.get("content-disposition", "")
            self.guard.reads_the_name(self.owner, f"{method} {path}", f"{head}\n{answer.text}")
        # A page never shows an error of the server.
        no_email_now = answer.status_code == 503 and "email_unavailable_now" in answer.text
        assert answer.status_code < 500 or no_email_now, (
            method, path, answer.status_code, answer.text[:500],
        )  # fmt: skip
        return answer

    def do(self, method: str, path: str, **more: Any) -> Any:
        answer = self.raw(method, path, **more)
        if answer.status_code == 401 and self.comes_back is not None:
            again, self.comes_back = self.comes_back, None
            again()
            self.comes_back = again
            answer = self.raw(method, path, **more)
        if answer.status_code >= 400:
            error = answer.json().get("error") or {}
            raise Refused(answer.status_code, str(error.get("code")), error.get("details"))
        self._puts_into_the_cart(method, path)
        if not answer.headers.get("content-type", "").startswith("application/json"):
            return answer
        seen = answer.json()
        params = more.get("params") or {}
        if path == "/search" and params.get("q") and not params.get("offset"):
            self.searches.append((datetime.now(UTC), seen["total"]))
        self.guard.saw(self.owner, f"{method} {path}", seen)
        return seen

    def _puts_into_the_cart(self, method: str, path: str) -> None:
        if path in ("/checkout", "/checkout/guest") or (method, path) == ("DELETE", "/cart"):
            self.cart.clear()
        elif path.startswith("/cart/items/") and method == "DELETE":
            self.cart.pop(path.rsplit("/", 1)[1], None)
        elif path.startswith("/cart/items/"):
            self.cart.setdefault(path.rsplit("/", 1)[1], datetime.now(UTC))

    def get(self, path: str, **params: Any) -> Any:
        return self.do("GET", path, params=params)

    def post(self, path: str, body: Any = None, **more: Any) -> Any:
        return self.do("POST", path, json={} if body is None else body, **more)

    def put(self, path: str, body: Any) -> Any:
        return self.do("PUT", path, json=body)

    def patch(self, path: str, body: Any) -> Any:
        return self.do("PATCH", path, json=body)


@dataclass
class Person:
    """Somebody with an account, or a guest."""

    name: str
    language: str
    world: World
    browser: Browser
    phone: str = ""
    email: str | None = None
    telegram: int | None = None
    # Whether news reaches them there: an address counts once it is confirmed.
    email_works: bool = False
    telegram_works: bool = False
    user_id: str = ""
    # Telegram gave the number to the account: by signing in with it, and not by connecting it (D-101).
    number_confirmed: bool = False
    read_there: int = field(default=0, repr=False)

    def __post_init__(self) -> None:
        self.browser.comes_back = self.comes_back

    def comes_back(self) -> None:
        """Signs in again, the way they have. What they put into the cart meanwhile comes along."""
        if self.telegram is not None and self.telegram_works:
            self.comes_by_telegram()
        else:
            self.browser.post("/auth/email/sign-in", {"email": self.email, "password": PASSWORD})

    # -- Telegram ------------------------------------------------------------------------------

    def _update(self, body: dict[str, Any], update_id: int | None = None) -> dict[str, Any]:
        """Telegram calls MarkX, and shows this person what MarkX answers."""
        answer = self.browser.raw(
            "POST", "/telegram/webhook",
            json={"update_id": update_id or next(_updates), **body},
            headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET},
        )  # fmt: skip
        assert answer.status_code == 200, answer.text
        said = dict(answer.json() or {})
        # The six digits for signing in are for whoever reads them here, and nobody's secret else.
        # They stand under the button that copies them too.
        code = _CODE.match(str(said.get("text", "")))
        seen = json.loads(json.dumps(said).replace(code.group(1), "")) if code else said
        self.browser.guard.saw(self.browser.owner, "the bot's answer", seen)
        return said

    def _sender(self) -> dict[str, Any]:
        assert self.telegram is not None
        return {
            "id": self.telegram, "is_bot": False, "first_name": "Someone",
            "language_code": self.language,
        }  # fmt: skip

    def says(self, *, update_id: int | None = None, **message: Any) -> dict[str, Any]:
        return self._update(
            {
                "message": {
                    "message_id": 9, "date": int(self.world.clock.now().timestamp()),
                    "from": self._sender(), "chat": {"id": self.telegram, "type": "private"},
                    **message,
                }
            },
            update_id,
        )  # fmt: skip

    def presses(self, button: str, *, update_id: int | None = None) -> dict[str, Any]:
        """A button under a message of the bot."""
        return self._update(
            {
                "callback_query": {
                    "id": "1", "from": self._sender(), "data": button,
                    "message": {
                        "message_id": 9, "date": int(self.world.clock.now().timestamp()),
                        "chat": {"id": self.telegram, "type": "private"},
                    },
                }
            },
            update_id,
        )  # fmt: skip

    def _shares_number(self) -> str:
        return _code_in(
            self.says(
                contact={
                    "phone_number": self.phone, "first_name": "Someone", "user_id": self.telegram,
                }
            )
        )  # fmt: skip

    # -- coming in -----------------------------------------------------------------------------

    def comes_by_telegram(self) -> None:
        """ "Sign in with Telegram", and a new account."""
        link = self.browser.post("/auth/telegram/sign-in", {"language": self.language})["link"]
        self.says(text=f"/start {_start_of(link)}")
        state = self.browser.post("/auth/telegram/sign-in/code", {"code": self._shares_number()})
        is_new = state["state"] == "choosing"
        if is_new:
            state = self.browser.post("/auth/telegram/sign-in/create")
        assert state["state"] == "signed_in", state
        self.user_id, self.telegram_works = state["me"]["id"], True
        self.number_confirmed = True
        if is_new:
            self.browser.patch("/me", {"language": self.language, "name": self.name})

    def comes_by_email(self) -> None:
        """An account with an address, which the link in the first email confirms."""
        assert self.email is not None
        made = self.browser.post(
            "/auth/email/register",
            {
                "email": self.email, "password": PASSWORD, "name": self.name,
                "language": self.language,
            },
        )  # fmt: skip
        self.user_id = made["me"]["id"]

    def proves(self) -> None:
        """An important step asks once more who it is (D-190): the password, or a new sign-in."""
        if self.email is None:
            self.comes_by_telegram()
        else:
            self.browser.post("/me/prove", {"password": PASSWORD})

    def confirms_email(self) -> None:
        """Opens the link in the email that MarkX sent."""
        letter = self.last_letter()
        links = [link for link in letter.links if "/confirm-email#" in link]
        assert links, letter
        me = self.browser.post("/me/email/confirm", {"token": links[0].split("#")[1]})
        assert me["email_confirmed"], me
        self.email_works = True

    def connects_telegram(self, *, password: str = PASSWORD) -> None:
        """From the account's own page."""
        link = self.browser.post("/me/telegram/link", {"password": password})["link"]
        code = _code_in(self.says(text=f"/start {_start_of(link)}"))
        state = self.browser.post("/me/telegram/code", {"code": code})
        assert state["state"] == "connected", state
        self.telegram_works = True

    def last_letter(self) -> Heard:
        mine = [h for h in self.world.mail.heard if h.to == self.email]
        assert mine, f"no letter for {self.name}"
        return mine[-1]


def _code_in(said: dict[str, Any]) -> str:
    """The six digits that somebody reads in the bot's message."""
    code = _CODE.match(str(said.get("text")))
    assert code, said
    return code.group(1)


def _start_of(link: str) -> str:
    return parse_qs(urlsplit(link).query)["start"][0]


class Staff(Person):
    """A member of MarkX's staff: their password and their authenticator."""

    secret: str = ""
    role: str = ""
    came_at: datetime | None = None

    def comes_back(self) -> None:
        self.comes_to_work()

    def comes_to_work(self) -> None:
        """In with Telegram, then the password and the code of the authenticator (D-101)."""
        if self.came_at and self.world.clock.now() - self.came_at < timedelta(minutes=2):
            return  # just now, and one code of the authenticator is good for once
        self.came_at = self.world.clock.now()
        self.browser.http.cookies.clear()
        self.comes_by_telegram()
        self.steps_up()

    def steps_up(self) -> None:
        self.browser.post(
            "/auth/staff/step-up",
            {"password": PASSWORD, "totp_code": pyotp.TOTP(self.secret).at(self.world.clock.now())},
        )


def photo(seed: int) -> bytes:
    """A small picture; another colour for each product."""
    out = io.BytesIO()
    colour = (40 + seed * 37 % 200, 40 + seed * 91 % 200, 40 + seed * 53 % 200)
    Image.new("RGB", (64, 48), colour).save(out, "PNG")
    return out.getvalue()

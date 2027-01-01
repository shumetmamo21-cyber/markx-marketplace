"""Playing Telegram in the tests (D-101), as `test_telegram_linking.py` does
for connecting Telegram: the webhook is called the way Telegram would call
it, with the test-only secret, and the bot's answers are read from the
webhook's reply. Nothing is sent to or received from Telegram, and nothing
here proves that a real bot works.
"""

from __future__ import annotations

import itertools
import re
from typing import Any

from tests.conftest import TEST_BOT_USERNAME, TEST_WEBHOOK_SECRET, ApiClient

SIGN_IN_LINK = re.compile(rf"^https://t\.me/{TEST_BOT_USERNAME}\?start=(si-[A-Za-z0-9_-]{{43}})$")
_update_ids = itertools.count(500_000)


def webhook(update: dict[str, Any]) -> dict[str, Any]:
    caller = ApiClient(send_client_header=False, ip="198.51.100.7")
    response = caller.post(
        "/telegram/webhook",
        json=update,
        headers={"X-Telegram-Bot-Api-Secret-Token": TEST_WEBHOOK_SECRET},
    )
    assert response.status_code == 200, response.text
    return dict(response.json())


def _envelope(telegram_id: int, **message: Any) -> dict[str, Any]:
    return {
        "update_id": next(_update_ids),
        "message": {
            "message_id": 9,
            "date": 1_790_000_000,
            "from": {"id": telegram_id, "is_bot": False, "first_name": "Abebe"},
            "chat": {"id": telegram_id, "type": "private"},
            **message,
        },
    }


def start(browser: ApiClient, language: str = "en") -> str:
    """The browser presses "Sign in with Telegram". Returns the start payload."""
    response = browser.post("/auth/telegram/sign-in", json={"language": language})
    assert response.status_code == 201, response.text
    match = SIGN_IN_LINK.fullmatch(response.json()["link"])
    assert match, response.json()["link"]
    return match.group(1)


def open_link(payload: str, telegram_id: int) -> dict[str, Any]:
    """The person opens the link in Telegram: the bot receives /start."""
    return webhook(_envelope(telegram_id, text=f"/start {payload}"))


def share_phone(
    telegram_id: int,
    phone_number: str,
    *,
    owner: int | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """The person presses "Share my phone number": Telegram sends the contact
    with the sender's own user id (unless `owner` says otherwise)."""
    contact = {
        "phone_number": phone_number,
        "first_name": "Abebe",
        "user_id": telegram_id if owner is None else owner,
    }
    return webhook(_envelope(telegram_id, contact=contact, **extra))


CODE = re.compile(r"^([0-9]{6})\n\n")


def code_of(answer: dict[str, Any]) -> str:
    """The six digits the person reads in the bot's message (D-130)."""
    match = CODE.match(str(answer.get("text")))
    assert match, answer
    return match.group(1)


def words_of(answer: dict[str, Any]) -> str:
    """The bot's message without its code."""
    return CODE.sub("", str(answer.get("text")))


def type_code(browser: ApiClient, code: str | dict[str, Any]) -> Any:
    """The person types the code from the bot on the page where they began."""
    digits = code if isinstance(code, str) else code_of(code)
    return browser.post("/auth/telegram/sign-in/code", json={"code": digits})


def press(telegram_id: int, data: str) -> dict[str, Any]:
    """The person presses a button under one of the bot's messages."""
    return webhook(
        {
            "update_id": next(_update_ids),
            "callback_query": {
                "id": "1",
                "from": {"id": telegram_id, "is_bot": False, "first_name": "Abebe"},
                "message": {
                    "message_id": 9,
                    "date": 1_790_000_000,
                    "chat": {"id": telegram_id, "type": "private"},
                },
                "data": data,
            },
        }
    )


def check(browser: ApiClient) -> Any:
    return browser.post("/auth/telegram/sign-in/check")


def sign_in(browser: ApiClient, telegram_id: int, phone_number: str) -> dict[str, Any]:
    """The whole sign-in, start to session. Returns the answer that
    signs the browser in: the code, typed (D-130)."""
    payload = start(browser)
    open_link(payload, telegram_id)
    response = type_code(browser, share_phone(telegram_id, phone_number))
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "signed_in", response.json()
    return dict(response.json())


def sign_in_new(browser: ApiClient, telegram_id: int, phone_number: str) -> dict[str, Any]:
    """The same for somebody new, as MarkX ships: the question of F-35 comes, and they choose a new
    account."""
    payload = start(browser)
    open_link(payload, telegram_id)
    asked = type_code(browser, share_phone(telegram_id, phone_number))
    assert asked.json()["state"] == "choosing", asked.text
    made = browser.post("/auth/telegram/sign-in/create")
    assert made.json()["state"] == "signed_in", made.text
    return dict(made.json())


def send_message(telegram_id: int, message: dict[str, Any]) -> dict[str, Any]:
    """The person sends anything: a photo, or a post that is passed on."""
    return webhook(_envelope(telegram_id, **message))

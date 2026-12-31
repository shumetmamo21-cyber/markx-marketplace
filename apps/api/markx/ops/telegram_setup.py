"""Telegram's side of the launch (D-111): who the bot is, and its webhook.

The launch script (infra/production/launch.sh) runs this inside the API's
own container, where the bot token already is (api.env), so the token never
appears on a command line, in another file, or on the screen:

    python -m markx.ops.telegram_setup whoami    the bot's username, as
                                                 "username=<name>" (not secret)
    python -m markx.ops.telegram_setup webhook   point Telegram at this site's
                                                 webhook, then read it back

`webhook` registers `https://<the site>/api/v1/telegram/webhook` with the
webhook secret Telegram repeats in every call (D-093) and the two kinds of
update MarkX reads (`message`, `callback_query`: D-101, D-102), then checks
`getWebhookInfo`. Any https:// address whose certificate a browser accepts
will do, an sslip.io one included (D-111). It sends nothing to anyone.

The Bot API calls used (getMe, setWebhook, getWebhookInfo) and their fields
are Telegram's documented ones (https://core.telegram.org/bots/api), written
without reaching that page from here: the runbook says to re-read it before
switching Telegram on (docs/runbooks/telegram-linking.md).

Exit status: 0 when Telegram accepted; 1 when Telegram refused or could not
be reached; 2 when a setting is missing. No error ever prints the token: a
failure is a fixed word, or Telegram's own short description.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from typing import Any

import urllib3
from urllib3.exceptions import HTTPError as Urllib3Error

TELEGRAM_API = "https://api.telegram.org"
WEBHOOK_PATH = "/api/v1/telegram/webhook"
ALLOWED_UPDATES = ["message", "callback_query"]
_MAX_ANSWER = 64 * 1024
_USERNAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{1,28}[Bb][Oo][Tt]")
_REAL = ("staging", "production")


class SetupFailed(Exception):
    """Telegram refused, or could not be reached. `reason` (English, or a
    fixed word) and `amharic` (the same in Amharic; a fixed word stays as it
    is) are safe to print."""

    def __init__(self, reason: str, amharic: str | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.amharic = amharic or reason


def _say(line: str) -> None:
    print(line, flush=True)  # noqa: T201  (a command-line tool)


def api_base(environ: dict[str, str] | os._Environ[str] = os.environ) -> str:
    """Telegram's own address. Only a laptop and the tests may point it at a
    stand-in (MARKX_TELEGRAM_API_URL): a real server sends its token nowhere
    else."""
    base = (environ.get("MARKX_TELEGRAM_API_URL") or "").strip().rstrip("/")
    if not base:
        return TELEGRAM_API
    if (environ.get("MARKX_ENV") or "local").strip() in _REAL and base != TELEGRAM_API:
        raise SetupFailed("MARKX_TELEGRAM_API_URL must be left empty on a real server",
                          "በእውነተኛ ሰርቨር ላይ MARKX_TELEGRAM_API_URL ባዶ መቅረት አለበት")  # fmt: skip
    return base


class BotApi:
    """The three Bot API methods the launch needs, and nothing else."""

    def __init__(self, token: str, *, base: str = TELEGRAM_API, timeout: float = 15.0) -> None:
        if not token.strip():
            raise SetupFailed("MARKX_TELEGRAM_BOT_TOKEN is not set",
                              "MARKX_TELEGRAM_BOT_TOKEN አልተቀመጠም")  # fmt: skip
        self._token = token.strip()
        self._base = base
        self._http = urllib3.PoolManager(retries=False)
        self._timeout = urllib3.Timeout(connect=timeout, read=timeout)

    def __repr__(self) -> str:  # never the token
        return "BotApi(token='**********')"

    def call(self, method: str, params: dict[str, Any] | None = None) -> Any:
        url = f"{self._base}/bot{self._token}/{method}"
        try:
            response = self._http.request(
                "POST", url, body=json.dumps(params or {}).encode(),
                headers={"Content-Type": "application/json"},
                timeout=self._timeout, retries=False, redirect=False,
            )  # fmt: skip
        except Urllib3Error:
            # The exception's own text may hold the address, token included.
            raise SetupFailed("telegram_unreachable") from None
        try:
            answer = json.loads(response.data[:_MAX_ANSWER])
        except ValueError:
            raise SetupFailed(f"telegram_answer_unreadable:{response.status}") from None
        if not isinstance(answer, dict) or answer.get("ok") is not True:
            description = answer.get("description") if isinstance(answer, dict) else None
            code = answer.get("error_code") if isinstance(answer, dict) else response.status
            safe = _safe_text(description, self._token)
            raise SetupFailed(f"telegram_refused:{code}" + (f" ({safe})" if safe else ""))
        return answer.get("result")


def _safe_text(value: object, token: str) -> str:
    """Telegram's own short description, printable, and never the token."""
    if not isinstance(value, str):
        return ""
    text = "".join(c for c in value if c.isprintable())[:200]
    return text.replace(token, "**********")


def whoami(bot: BotApi) -> str:
    me = bot.call("getMe")
    username = me.get("username") if isinstance(me, dict) else None
    if not isinstance(username, str) or not _USERNAME.fullmatch(username):
        raise SetupFailed("telegram_answer_unreadable:getMe")
    if me.get("is_bot") is not True:
        raise SetupFailed("the token does not belong to a bot", "ቶከኑ የቦት አይደለም")
    return username


def register_webhook(
    bot: BotApi, *, public_origin: str, secret: str, username: str
) -> dict[str, Any]:
    """Point Telegram at this site's webhook and read it back."""
    actual = whoami(bot)
    if actual.lower() != username.lower():
        raise SetupFailed(f"the token belongs to @{actual}, not MARKX_TELEGRAM_BOT_USERNAME",
                          f"ቶከኑ የ@{actual} ነው እንጂ የMARKX_TELEGRAM_BOT_USERNAME አይደለም")  # fmt: skip
    url = public_origin.rstrip("/") + WEBHOOK_PATH
    if not url.startswith("https://"):
        raise SetupFailed("Telegram sends updates to an https:// address only",
                          "ቴሌግራም መልዕክቶችን የሚልከው ወደ https:// አድራሻ ብቻ ነው")  # fmt: skip
    accepted = bot.call("setWebhook", {"url": url, "secret_token": secret,
                                       "allowed_updates": ALLOWED_UPDATES,
                                       "drop_pending_updates": False})  # fmt: skip
    if accepted is not True:
        raise SetupFailed("telegram_refused:setWebhook")
    info = bot.call("getWebhookInfo")
    if not isinstance(info, dict) or info.get("url") != url:
        raise SetupFailed("Telegram does not report the webhook that was set",
                          "ቴሌግራም የተዘጋጀውን ዌብሁክ አያሳይም")  # fmt: skip
    return info


def _look_at_the_app() -> tuple[str, ...]:
    """Whether the bot is prepared for MarkX inside Telegram (D-202): asked at every launch and after
    every move to another address. The worker asks again by itself, so nothing here fails a launch."""
    from markx.core.db import session_scope
    from markx.telegram_bot import inside

    try:
        with session_scope() as db:
            inside.look(db)
            opens = inside.bot_of(db) is not None
    except Exception:  # the webhook is what the launch needs
        return ()
    return (
        f"inside Telegram: {'ON' if opens else 'not yet (docs/runbooks/inside-telegram.md)'}",
        f"በቴሌግራም ውስጥ፦ {'በርቷል' if opens else 'ገና አልተዘጋጀም (docs/runbooks/inside-telegram.md)'}",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m markx.ops.telegram_setup",
                                     description="Telegram's side of the launch (D-111)")  # fmt: skip
    parser.add_argument("step", choices=["whoami", "webhook"])
    arguments = parser.parse_args(argv)
    try:
        base = api_base()
        if arguments.step == "whoami":
            # Before linking is switched on: the token alone, from api.env.
            token = os.environ.get("MARKX_TELEGRAM_BOT_TOKEN") or ""
            _say(f"username={whoami(BotApi(token, base=base))}")
            return 0
        from markx.core.config import get_config

        config = get_config()
        if not (config.telegram_bot_token and config.telegram_linking_ready):
            _say("telegram: NOT SET UP: the bot token, its username, the webhook secret and "
                 "MARKX_TELEGRAM_LINKING_ENABLED=true are all needed")  # fmt: skip
            _say("ቴሌግራም፦ አልተዘጋጀም፦ የቦቱ ቶከን፣ የተጠቃሚ ስሙ፣ የዌብሁክ ሚስጥሩ እና "
                 "MARKX_TELEGRAM_LINKING_ENABLED=true ሁሉም ያስፈልጋሉ")  # fmt: skip
            return 2
        assert config.telegram_webhook_secret is not None
        assert config.telegram_bot_username is not None
        info = register_webhook(
            BotApi(config.telegram_bot_token, base=base, timeout=config.telegram_push_timeout_seconds),
            public_origin=config.public_origin,
            secret=config.telegram_webhook_secret.get_secret_value(),
            username=config.telegram_bot_username,
        )  # fmt: skip
    except SetupFailed as failed:
        _say(f"telegram: FAILED: {failed.reason}")
        _say(f"ቴሌግራም፦ አልተሳካም፦ {failed.amharic}")
        return 1
    app_lines = _look_at_the_app()
    pending = info.get("pending_update_count", 0)
    error = _safe_text(info.get("last_error_message"), config.telegram_bot_token)
    _say(f"telegram: webhook set for @{config.telegram_bot_username} at {info['url']} "
         f"(updates waiting: {pending}; last error: {error or 'none'})")  # fmt: skip
    _say(f"ቴሌግራም፦ ዌብሁኩ ለ@{config.telegram_bot_username} ተዘጋጅቷል "
         f"(የሚጠብቁ መልዕክቶች፦ {pending}፤ የመጨረሻ ስህተት፦ {error or 'የለም'})")  # fmt: skip
    for line in app_lines:  # behind the two that the launch reads
        _say(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())

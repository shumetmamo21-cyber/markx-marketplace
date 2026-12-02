"""Telegram's side of the launch (D-111): `python -m markx.ops.telegram_setup`.

Against tests/standins/telegram.py: the bot's username comes from getMe; the
webhook is registered at the site's own https:// address (an sslip.io one
too, item 4), with the webhook secret and the two kinds of update MarkX
reads, and read back; the token is never printed, whatever happens.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from markx.ops import telegram_setup
from markx.ops.telegram_setup import ALLOWED_UPDATES, SetupFailed, api_base
from tests.standins.telegram import TelegramStandIn

API_DIR = Path(__file__).resolve().parents[2]
TOKEN = "7000000001:TEST-ONLY-AAbbCCddEEffGGhhIIjjKKllMMnnOOpp"
SECRET = "test_only_webhook_secret_0123456789abcdefghijklmn"
SITE = "https://35-234-81-91.sslip.io"


@pytest.fixture
def telegram() -> Iterator[TelegramStandIn]:
    standin = TelegramStandIn(TOKEN)
    standin.start()
    try:
        yield standin
    finally:
        standin.stop()


def _run(step: str, telegram: TelegramStandIn, **env: str) -> subprocess.CompletedProcess[str]:
    environment = {
        "PATH": "/usr/bin:/bin", "MARKX_ENV": "test", "MARKX_TELEGRAM_API_URL": telegram.base_url,
        "MARKX_TELEGRAM_BOT_TOKEN": TOKEN, "MARKX_PUBLIC_ORIGIN": SITE,
        "MARKX_TELEGRAM_LINKING_ENABLED": "true", "MARKX_TELEGRAM_BOT_USERNAME": "markx_test_bot",
        "MARKX_TELEGRAM_WEBHOOK_SECRET": SECRET, "MARKX_LOG_LEVEL": "WARNING",
        **env,
    }  # fmt: skip
    return subprocess.run([sys.executable, "-m", "markx.ops.telegram_setup", step], cwd=API_DIR,
                          env=environment, capture_output=True, text=True, timeout=60, check=False)  # fmt: skip


def test_whoami_gives_the_bots_username_and_never_the_token(telegram: TelegramStandIn) -> None:
    done = _run("whoami", telegram, MARKX_TELEGRAM_LINKING_ENABLED="false",
                MARKX_TELEGRAM_BOT_USERNAME="")  # fmt: skip
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.strip() == "username=markx_test_bot"
    assert TOKEN not in done.stdout + done.stderr
    assert telegram.calls == [("getMe", {})]


def test_the_webhook_is_set_at_the_sites_sslip_address_with_its_secret(
    telegram: TelegramStandIn,
) -> None:
    done = _run("webhook", telegram)
    assert done.returncode == 0, done.stdout + done.stderr
    assert telegram.webhook == {
        "url": f"{SITE}/api/v1/telegram/webhook", "secret_token": SECRET,
        "allowed_updates": ALLOWED_UPDATES, "drop_pending_updates": False,
    }  # fmt: skip
    assert ALLOWED_UPDATES == ["message", "callback_query"]
    out = done.stdout
    assert f"webhook set for @markx_test_bot at {SITE}/api/v1/telegram/webhook" in out
    assert "ዌብሁኩ ለ@markx_test_bot ተዘጋጅቷል" in out
    for secret in (TOKEN, SECRET):
        assert secret not in out + done.stderr
    # Running it again sets the same webhook again: safe twice.
    assert _run("webhook", telegram).returncode == 0
    assert [method for method, _ in telegram.calls].count("setWebhook") == 2


def test_a_refusal_says_why_without_the_token(telegram: TelegramStandIn) -> None:
    done = _run("whoami", telegram, MARKX_TELEGRAM_BOT_TOKEN="7000000001:TEST-ONLY-wrong-token-xyz")
    assert done.returncode == 1
    assert "telegram: FAILED: telegram_refused:401 (Unauthorized)" in done.stdout
    assert "ቴሌግራም፦ አልተሳካም" in done.stdout
    assert "TEST-ONLY-wrong-token-xyz" not in done.stdout + done.stderr


def test_a_token_of_another_bot_is_refused(telegram: TelegramStandIn) -> None:
    done = _run("webhook", telegram, MARKX_TELEGRAM_BOT_USERNAME="another_markx_bot")
    assert done.returncode == 1
    assert "belongs to @markx_test_bot" in done.stdout
    assert (
        "ቴሌግራም፦ አልተሳካም፦ ቶከኑ የ@markx_test_bot ነው እንጂ የMARKX_TELEGRAM_BOT_USERNAME አይደለም"
        in done.stdout
    )
    assert telegram.webhook == {}


def test_telegram_out_of_reach_is_a_plain_failure(telegram: TelegramStandIn) -> None:
    done = _run("whoami", telegram, MARKX_TELEGRAM_API_URL="http://127.0.0.1:9")
    assert done.returncode == 1
    assert "telegram: FAILED: telegram_unreachable" in done.stdout
    assert TOKEN not in done.stdout + done.stderr


def test_without_linking_set_up_nothing_is_sent(telegram: TelegramStandIn) -> None:
    done = _run("webhook", telegram, MARKX_TELEGRAM_LINKING_ENABLED="false")
    assert done.returncode == 2
    assert "telegram: NOT SET UP" in done.stdout
    assert telegram.calls == []


def test_a_real_server_talks_to_telegram_only() -> None:
    assert api_base({"MARKX_ENV": "production"}) == "https://api.telegram.org"
    with pytest.raises(SetupFailed, match="must be left empty on a real server") as refused:
        api_base({"MARKX_ENV": "production", "MARKX_TELEGRAM_API_URL": "http://stand-in"})
    assert refused.value.amharic == "በእውነተኛ ሰርቨር ላይ MARKX_TELEGRAM_API_URL ባዶ መቅረት አለበት"
    assert api_base({"MARKX_ENV": "test", "MARKX_TELEGRAM_API_URL": "http://x:1/"}) == "http://x:1"


def test_a_description_that_repeats_the_token_is_masked() -> None:
    assert telegram_setup._safe_text(f"bad {TOKEN} here", TOKEN) == "bad ********** here"
    assert repr(telegram_setup.BotApi(TOKEN)) == "BotApi(token='**********')"

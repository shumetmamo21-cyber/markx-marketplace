"""The bot check switched off on a real server (D-111, PROVISIONAL P-111-1).

The founder decided to launch with the "are you a person" check (Cloudflare
Turnstile) off. One setting does it, MARKX_BOT_CHECK_PROVIDER=off, given by
the Compose file to the API, the worker and the web app alike. A real server
then starts without Turnstile's keys, says so loudly at every start (in
English and in Amharic) and on the staff status screen, and lets every
request through. Whenever the check is NOT off, nothing changed: the fake is
refused on staging and production, and so are Cloudflare's test keys.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError
from sqlalchemy.orm import Session as DbSession

from markx.core import botcheck
from markx.core.botcheck import GUEST_CHECKOUT_ACTION, OffBotCheck, TurnstileBotCheck
from markx.core.config import BOT_CHECK_OFF_WARNING, Config
from markx.ops import router as ops_router
from tests.deployment.test_production_config import production
from tests.factories import staff_client

REPO_ROOT = Path(__file__).resolve().parents[4]


def off(**overrides: Any) -> dict[str, Any]:
    """A complete production configuration with the check off and no keys."""
    settings = production(bot_check_provider="off", **overrides)
    for name in ("turnstile_secret_key", "turnstile_site_key", "turnstile_allowed_hostnames"):
        settings.pop(name, None)
    return settings


def _check_for(config: Config, action: str = botcheck.SIGN_IN_ACTION) -> Any:
    original = botcheck.get_config
    botcheck.get_config = lambda: config  # type: ignore[assignment]
    try:
        return botcheck.get_bot_check(action)
    finally:
        botcheck.get_config = original  # type: ignore[assignment]


@pytest.mark.parametrize("env", ["production", "staging"])
def test_a_real_server_starts_with_the_check_off_and_without_turnstiles_keys(env: str) -> None:
    config = Config(**off(env=env))
    assert config.bot_check_off
    assert config.turnstile_secret_key is None
    assert config.turnstile_site_key is None


def test_it_says_so_loudly_at_every_start_in_english_and_amharic() -> None:
    warnings = Config(**off()).startup_warnings()
    assert warnings[0] == BOT_CHECK_OFF_WARNING
    assert "THE 'ARE YOU A PERSON' CHECK (TURNSTILE) IS OFF" in BOT_CHECK_OFF_WARNING
    assert "PROVISIONAL P-111-1" in BOT_CHECK_OFF_WARNING
    assert "MARKX_BOT_CHECK_PROVIDER=off" in BOT_CHECK_OFF_WARNING
    # The same warning in Amharic, in the same line: "the check ... is off".
    assert "«ሰው ነዎት?» የሚለው ማረጋገጫ (Turnstile) በዚህ ሰርቨር ላይ ጠፍቷል" in BOT_CHECK_OFF_WARNING
    assert "ጊዜያዊ P-111-1" in BOT_CHECK_OFF_WARNING
    # Only while it is off, and only on a real server (a laptop warns of nothing).
    assert BOT_CHECK_OFF_WARNING not in Config(**production()).startup_warnings()
    assert Config(env="local", bot_check_provider="off").startup_warnings() == []


def test_with_the_check_off_every_request_passes_for_both_actions() -> None:
    config = Config(**off())
    for action in (botcheck.SIGN_IN_ACTION, GUEST_CHECKOUT_ACTION):
        check = _check_for(config, action)
        assert isinstance(check, OffBotCheck)
        assert check.verify(None, None) is True
        assert check.verify("bot", "198.51.100.7") is True
    # While the check is on, a real server still gets the real check.
    assert isinstance(_check_for(Config(**production())), TurnstileBotCheck)


@pytest.mark.parametrize("env", ["production", "staging"])
def test_while_the_check_is_not_off_the_fake_and_test_keys_are_still_refused(env: str) -> None:
    assert Config(**off(env=env)).bot_check_off
    with pytest.raises(ValidationError, match="MARKX_BOT_CHECK_PROVIDER must be a real bot check"):
        Config(**production(env=env, bot_check_provider="fake"))
    with pytest.raises(ValidationError, match="not Cloudflare's test keys"):
        Config(**production(env=env, turnstile_site_key="1x00000000000000000000AA"))
    with pytest.raises(ValidationError, match="MARKX_TURNSTILE_SECRET_KEY must be set"):
        Config(**production(env=env, turnstile_secret_key=None))
    # A typing mistake is refused, never read as "off".
    with pytest.raises(ValidationError, match="bot_check_provider"):
        Config(**production(env=env, bot_check_provider="of"))


def test_the_staff_status_screen_says_the_check_is_off(
    db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    staff = staff_client(db, "0911000777")
    assert staff.get("/admin/ops/status").json()["notices"] == []
    monkeypatch.setattr(ops_router, "get_config", lambda: Config(bot_check_provider="off"))
    body = staff.get("/admin/ops/status").json()
    assert body["notices"] == ["bot_check_off"]


def test_one_setting_in_compose_env_reaches_the_api_the_worker_and_the_web_app() -> None:
    """The production Compose file passes MARKX_BOT_CHECK_PROVIDER from
    compose.env to every service that reads it, so the pages and the API can
    never disagree; api.env no longer holds it."""
    compose = yaml.safe_load((REPO_ROOT / "infra/production/compose.yaml").read_text())
    for service in ("api", "worker", "migrate", "web"):
        environment = compose["services"][service]["environment"]
        assert "MARKX_BOT_CHECK_PROVIDER" in environment, service
        assert environment["MARKX_BOT_CHECK_PROVIDER"] is None, service  # from compose.env
    examples = REPO_ROOT / "infra/production/env"
    assert (
        "\nMARKX_BOT_CHECK_PROVIDER=turnstile\n" in (examples / "compose.env.example").read_text()
    )
    assert "\nMARKX_BOT_CHECK_PROVIDER=" not in (examples / "api.env.example").read_text()

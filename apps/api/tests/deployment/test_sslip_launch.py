"""The founder's launch without a domain, at 35-234-81-91.sslip.io (D-111).

No settings check, certificate step, picture address or Telegram setup may
refuse the address (Telegram's: tests/deployment/test_telegram_setup.py):

- the API starts as production with the settings the launch script writes:
  the sslip.io origin, pictures at Google's own host for the pictures
  bucket, files and backups in Google with no key, the bot check off, SMS
  off, Telegram on;
- if Turnstile is switched on later, the sslip.io name is a valid hostname
  for its widget;
- deploy.sh accepts a certificate for the name, and asks Let's Encrypt for
  it with or without an email address, never twice while it is not due.
"""

# The deploy.sh fixture is imported from test_d105_scripts; a test naming it
# as a parameter is not a redefinition.
# ruff: noqa: F811

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from markx.core.config import BOT_CHECK_OFF_WARNING, Config
from tests.deployment.test_d105_scripts import DEPLOY, Server, server  # noqa: F401  (fixture)

HOST = "35-234-81-91.sslip.io"
ORIGIN = f"https://{HOST}"
PICTURES = "https://markx-pictures-284929371615.storage.googleapis.com"


def launch_settings(**overrides: Any) -> dict[str, Any]:
    """What infra/production/launch.sh writes to api.env (secrets replaced by
    test-only values) plus what the Compose file adds."""
    settings: dict[str, Any] = {
        "env": "production", "trusted_proxies": "172.30.10.0/24",
        "database_url": "postgresql+psycopg://markx_app:test-only-0a1b2c3d4e5f@postgres:5432/markx",
        "migration_database_url": "postgresql+psycopg://markx_migrator@postgres:5432/markx",
        "secret_key": "test-only-0123456789abcdef0123456789abcdef0123",
        "encryption_key": "dGVzdC1vbmx5LW5vdC1hLXJlYWwta2V5LTMyYnl0ZXM=",
        "public_origin": ORIGIN, "cookie_secure": True, "log_level": "INFO",
        "sms_provider": "off", "bot_check_provider": "off",
        "file_storage_provider": "gcs",
        "storage_private_bucket": "markx-files-284929371615",
        "storage_public_bucket": "markx-pictures-284929371615",
        "public_media_base_url": PICTURES,
        "telegram_bot_token": "7000000001:TEST-ONLY-AAbbCCddEEffGGhhIIjjKKllMM",
        "telegram_push_provider": "bot_api", "telegram_linking_enabled": True,
        "telegram_bot_username": "markx_test_bot",
        "telegram_webhook_secret": "not-a-real-secret-for-the-sslip-io-launch-test",
    }  # fmt: skip
    settings.update(overrides)
    return settings


def test_the_api_starts_as_production_at_the_sslip_io_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("MARKX_STORAGE_ACCESS_KEY_ID", "MARKX_STORAGE_SECRET_ACCESS_KEY"):
        monkeypatch.delenv(name, raising=False)
    config = Config(**launch_settings())
    assert config.public_origin == ORIGIN
    assert config.telegram_linking_ready
    assert config.turnstile_hostnames == [HOST]
    warnings = config.startup_warnings()
    assert BOT_CHECK_OFF_WARNING in warnings
    # Alerts have no group yet: said too, as before.
    assert any("MARKX_ALERT_TELEGRAM_CHAT_ID" in w for w in warnings)


def test_the_picture_address_is_googles_host_for_the_pictures_bucket_never_the_sites() -> None:
    config = Config(**launch_settings())
    assert config.public_media_base_url == PICTURES
    with pytest.raises(ValueError, match="own domain"):
        Config(**launch_settings(public_media_base_url=f"{ORIGIN}/media"))


def test_turnstile_may_be_switched_on_later_for_the_sslip_io_name() -> None:
    config = Config(**launch_settings(bot_check_provider="turnstile",
                                      turnstile_secret_key="0x4AAAAAAA-test-only-secret",
                                      turnstile_site_key="0x4AAAAAAA-test-only-site",
                                      turnstile_allowed_hostnames=HOST))  # fmt: skip
    assert config.turnstile_hostnames == [HOST]
    assert not config.bot_check_off


def _sslip_server(server: Server) -> Path:
    compose_env = server.config / "compose.env"
    compose_env.write_text(compose_env.read_text() + f"MARKX_SITE_HOSTNAME={HOST}\n"
                           "MARKX_TLS_RENEWAL=certbot\nMARKX_ACME_EMAIL=none\n")  # fmt: skip
    return compose_env


def _certificate(folder: Path, name: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "90",
                    "-subj", f"/CN={name}", "-addext", f"subjectAltName=DNS:{name}",
                    "-keyout", str(folder / "privkey.pem"), "-out", str(folder / "fullchain.pem")],
                   check=True, capture_output=True)  # fmt: skip


def test_the_certificate_step_takes_the_sslip_io_name_without_an_email_never_twice_too_soon(
    server: Server,
    tmp_path: Path,
) -> None:
    _sslip_server(server)
    calls = tmp_path / "certbot.calls"
    certbot = tmp_path / "certbot"
    certbot.write_text(f'#!/usr/bin/env bash\nprintf "%s\\n" "$*" >> {calls}\nexit 0\n')
    certbot.chmod(0o755)
    # The proxy answers the challenge: the stand-in docker says it is running.
    docker = server.root / "bin" / "docker"
    docker.write_text(
        docker.read_text().replace(
            'case "$args" in',
            'case "$args" in\n  *" ps --status running -q proxy"*) echo proxy-id; exit 0 ;;',
        )
    )
    _certificate(server.tls, HOST)
    done = server.deploy_sh("certificate", "issue", MARKX_CERTBOT_COMMAND=str(certbot))
    assert done.returncode == 0, done.stdout + done.stderr
    (call,) = calls.read_text().splitlines()
    assert call.startswith("certonly --non-interactive --agree-tos --register-unsafely-without-email "
                           "--keep-until-expiring --webroot -w ")  # fmt: skip
    assert f" -d {HOST} " in call
    assert " -m " not in call
    # With an address, it is given; an empty one is still refused.
    compose_env = server.config / "compose.env"
    compose_env.write_text(compose_env.read_text().replace("MARKX_ACME_EMAIL=none",
                                                           "MARKX_ACME_EMAIL=founder@markx.test"))  # fmt: skip
    assert (
        server.deploy_sh("certificate", "issue", MARKX_CERTBOT_COMMAND=str(certbot)).returncode == 0
    )
    assert " -m founder@markx.test --keep-until-expiring " in calls.read_text().splitlines()[-1]
    compose_env.write_text(compose_env.read_text().replace("MARKX_ACME_EMAIL=founder@markx.test",
                                                           "MARKX_ACME_EMAIL="))  # fmt: skip
    empty = server.deploy_sh("certificate", "issue", MARKX_CERTBOT_COMMAND=str(certbot))
    assert empty.returncode == 1
    assert "set MARKX_ACME_EMAIL" in empty.stderr
    assert os.path.exists(calls)
    # And a certificate for the name passes deploy.sh's own checks (another
    # sslip.io name does not).
    _certificate(tmp_path / "good", HOST)
    _certificate(tmp_path / "other", "35-234-81-92.sslip.io")
    script = (f"source {DEPLOY}; certificate_problems {tmp_path}/good/fullchain.pem "
              f"{tmp_path}/good/privkey.pem 86400 && echo accepted; "
              f"certificate_problems {tmp_path}/other/fullchain.pem {tmp_path}/other/privkey.pem 86400 "
              "|| echo refused")  # fmt: skip
    checked = subprocess.run(["bash", "-c", script], env=server.env, capture_output=True, text=True,
                             timeout=60, check=False)  # fmt: skip
    assert "accepted" in checked.stdout, checked.stdout + checked.stderr
    assert "refused" in checked.stdout
    assert f"the certificate is not for MARKX_SITE_HOSTNAME ({HOST})" in checked.stdout

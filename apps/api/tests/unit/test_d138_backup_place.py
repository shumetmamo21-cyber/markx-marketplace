"""BK-8: the backups must leave the server, and a doubt is said (D-138)."""

from __future__ import annotations

import ipaddress
import re
from pathlib import Path
from typing import Any

import pytest

from markx.backup import __main__ as cli
from markx.backup import place
from markx.backup.config import BackupConfig

ROOT = Path(__file__).resolve().parents[4]
ELSEWHERE = "203.0.113.9"  # said to be another company's
SITE = "35.234.81.91"


def _config(endpoint: str | None = "https://s3.example.com", **more: Any) -> BackupConfig:
    given: dict[str, Any] = {
        "env": "production", "destination": "s3", "destination_region": "eu",
        "destination_bucket": "markx-backups", "destination_access_key_id": "a",
        "destination_secret_access_key": "b", "destination_endpoint_url": endpoint,
        "site_hostname": "shop.example.com",
    }  # fmt: skip
    return BackupConfig(**{**given, **more})


def _ask(**names: str) -> Any:
    """What the name service says: a name it does not know is an error."""

    def ask(host: str) -> place.Addresses:
        found = {"shop.example.com": SITE, place.socket.gethostname(): "172.18.0.5", **names}
        if host not in found:
            raise OSError("unknown name")
        return {_Outside(one) if one == ELSEWHERE else ipaddress.ip_address(one)
                for one in found[host].split()}  # fmt: skip

    return ask


class _Outside(ipaddress.IPv4Address):
    """An address for documents, taken for one on the open internet."""

    is_global = True


@pytest.mark.parametrize("address", ["127.0.0.1", "::1", "10.1.2.3", "172.18.0.5", "192.168.0.9",
                                     "169.254.169.254", "fd00::1", "0.0.0.0", SITE,  # noqa: S104
                                     f"{ELSEWHERE} 127.0.0.1"])  # fmt: skip
def test_a_backup_place_on_this_server_or_in_its_own_network_is_refused(address: str) -> None:
    config = _config()
    assert place.where_it_goes(config, ask=_ask(**{"s3.example.com": address})) == place.HERE


def test_a_place_elsewhere_and_a_providers_own_address_are_accepted() -> None:
    ask = _ask(**{"s3.example.com": ELSEWHERE})
    assert place.where_it_goes(_config(), ask=ask) == place.ELSEWHERE
    assert place.where_it_goes(_config(None), ask=ask) == place.ELSEWHERE
    google = _config(None, destination="gcs", destination_access_key_id=None,
                     destination_secret_access_key=None, destination_region=None)  # fmt: skip
    assert place.where_it_goes(google, ask=ask) == place.ELSEWHERE


def test_what_cannot_be_looked_up_is_a_doubt_not_a_refusal() -> None:
    assert place.where_it_goes(_config(), ask=_ask()).startswith("unknown: ")
    no_site = _config(site_hostname="gone.example.com")
    found = place.where_it_goes(no_site, ask=_ask(**{"s3.example.com": ELSEWHERE}))
    assert found.startswith("unknown: the site's own address")


def test_a_laptop_is_not_asked() -> None:
    config = _config("http://127.0.0.1:9000", env="local", destination="minio")
    assert place.where_it_goes(config, ask=_ask()) == place.NOT_ASKED


def test_the_service_does_not_start_against_this_server() -> None:
    with pytest.raises(SystemExit, match="this server's own"):
        cli._refuse_this_server(_config("https://127.0.0.1"))
    cli._refuse_this_server(_config("http://127.0.0.1:9000", env="local", destination="minio"))


def test_the_service_asks_before_it_does_anything(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "_config", lambda service: _config("https://127.0.0.1"))
    monkeypatch.setattr(cli, "_context", lambda config: pytest.fail("it went on"))
    assert cli.main(["serve"]) == cli.EXIT_USAGE


def test_the_server_says_where_the_site_answers() -> None:
    compose = (ROOT / "infra" / "production" / "compose.yaml").read_text()
    service = compose[compose.index("\n  backup:\n") :]
    assert re.search(r"MARKX_BACKUP_SITE_HOSTNAME: \$\{MARKX_SITE_HOSTNAME", service)

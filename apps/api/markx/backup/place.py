"""Whether the backups really leave this server (BK-8, D-138).

`destination=s3` says what kind of store it is, not where: an S3-compatible
service on this very machine would be lost with it. So a real server asks where
the address leads: to this machine (loopback, an address of its own, or the one
the site answers at), or into its own private network, which is refused; or
elsewhere. **When it cannot be told** (the name does not resolve just now), the
backup goes on, the run says so, and the watch tells staff.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable
from urllib.parse import urlsplit

from markx.backup.config import BackupConfig

HERE = "here"
ELSEWHERE = "elsewhere"
NOT_ASKED = "not asked"  # a laptop and the tests, where the stand-in is on this machine

Addresses = set[ipaddress.IPv4Address | ipaddress.IPv6Address]


def resolve(host: str) -> Addresses:
    found = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return {ipaddress.ip_address(str(entry[4][0]).split("%")[0]) for entry in found}


def destination_host(config: BackupConfig) -> str | None:
    """Null for a provider's own default address, which is never this server's."""
    return urlsplit(config.destination_endpoint_url or "").hostname


def where_it_goes(config: BackupConfig, *, ask: Callable[[str], Addresses] = resolve) -> str:
    """`here`, `elsewhere`, or `unknown: why`."""
    if not config.is_real_environment:
        return NOT_ASKED
    host = destination_host(config)
    if host is None:
        return ELSEWHERE
    try:
        there = ask(host)
    except (OSError, ValueError) as exc:
        return f"unknown: the address of the backup place could not be looked up ({type(exc).__name__})"
    if any(not address.is_global for address in there):
        return HERE  # loopback, link-local, or a private network this server is part of
    mine: Addresses = set()
    doubt = None
    for name in (socket.gethostname(), config.site_hostname):
        if not name:
            continue
        try:
            mine |= ask(name)
        except (OSError, ValueError) as exc:
            if name == config.site_hostname:
                doubt = (
                    f"unknown: the site's own address could not be looked up ({type(exc).__name__})"
                )
    if there & mine:
        return HERE
    return doubt or ELSEWHERE

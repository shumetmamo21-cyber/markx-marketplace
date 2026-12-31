"""Which addresses of the site are a name of its own, and not only its server's number (D-197).

Asked where the domain matters: the marks before real customers, search engines and the site's own
email. The same list stands in `apps/web/src/lib/link-card.ts` and in `infra/production/domain.sh`;
a test holds the three together.
"""

from __future__ import annotations

import ipaddress

# Names that only stand for a number, or for no real site at all.
NUMBERED = (".sslip.io", ".nip.io", ".xip.io", ".localhost", ".local", ".invalid", ".test")


def own_name(host: str | None) -> bool:
    """Whether the site stands at a name of its own, and not at a number."""
    if not host or "." not in host or host.endswith(NUMBERED):
        return False
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return True
    return False

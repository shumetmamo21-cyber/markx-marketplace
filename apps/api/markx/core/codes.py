"""Short public codes people read aloud (blueprint G.1, P.1).

Order codes look like MX-7K3F9Q: the short form of the marketplace's name, and six signs. The
alphabet leaves out every character that is confused when read or typed: 0/O, 1/I/L, 2/Z, 5/S and
8/B. When the name changes, new orders get the new short form (D-196); a code that was given once
stays as it is for ever, so everything that reads one takes any two capital letters.
"""

from __future__ import annotations

import re
import secrets

from markx.core.brand import EVER, NOW

ORDER_CODE_ALPHABET = "34679ACDEFGHJKMNPQRTUVWXY"
ORDER_CODE_PREFIX = f"{NOW.short}-"
ORDER_CODE_LENGTH = 6
# What a code may look like, in the program, in the database and in an address.
ORDER_CODE_PATTERN = rf"^[A-Z]{{2}}-[{ORDER_CODE_ALPHABET}]{{{ORDER_CODE_LENGTH}}}$"
# And how somebody may say or type one: `order_codes_meant` reads it.
ORDER_CODE_SAID = rf"^(?:[A-Za-z]{{2}}[ -]?)?[{ORDER_CODE_ALPHABET}{ORDER_CODE_ALPHABET.lower()}]{{{ORDER_CODE_LENGTH}}}$"

_ORDER_CODE = re.compile(ORDER_CODE_PATTERN)


def new_order_code() -> str:
    body = "".join(secrets.choice(ORDER_CODE_ALPHABET) for _ in range(ORDER_CODE_LENGTH))
    return f"{ORDER_CODE_PREFIX}{body}"


def is_order_code(value: str) -> bool:
    return _ORDER_CODE.fullmatch(value) is not None


def order_codes_meant(raw: str) -> list[str]:
    """Which orders somebody can mean who typed "mx7k3f9q", "MX 7K3F9Q" or "MX-7K3F9Q": one. Of
    whoever leaves out the letters before it, one for each short form that there ever was, today's
    first."""
    compact = re.sub(r"[\s\-]", "", raw.strip().upper())
    shorts = list(dict.fromkeys(name.short for name in EVER))
    if len(compact) == ORDER_CODE_LENGTH:
        meant = [f"{short}-{compact}" for short in shorts]
    else:
        meant = [f"{short}-{compact[2:]}" for short in shorts if compact.startswith(short)]
    return [code for code in meant if is_order_code(code)]


def normalize_order_code(raw: str) -> str | None:
    """The same as one code, or None: today's short form where none was typed."""
    return next(iter(order_codes_meant(raw)), None)


def new_numeric_code(digits: int = 6) -> str:
    """A uniformly random decimal code, keeping leading zeros."""
    return f"{secrets.randbelow(10**digits):0{digits}d}"

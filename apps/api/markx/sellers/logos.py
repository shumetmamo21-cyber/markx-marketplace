"""Where a shop's logo lives (blueprint S-03, D.4; D-106).

A shop uploads its own logo; it is drawn again as one WebP file in the public
store, the key kept in `stores.logo_key`. This module names that file, so the
service that writes it, the backup that copies it (`backup/references.py`) and
the copy tool agree on one key.
"""

from __future__ import annotations

# PROVISIONAL (P-106-5): a logo is drawn at most 256 pixels wide or high, in
# at most 40 KB.
LOGO_SIDE = 256
LOGO_MAX_BYTES = 40_000


# Where the private store has them.
KEPT_LOGOS = "logos-taken-down"


def logo_file(logo_key: str) -> str:
    """The public file of a logo whose key is `logo_key`."""
    return f"{logo_key}-{LOGO_SIDE}.webp"


def kept_logo_file(logo_key: str) -> str:
    """Where the file goes in the private store once no shop shows that logo any
    more (D-137): no row names it then; the record of actions keeps its key. And where it
    lies while its shop is suspended (D-145, `Store.logo_public_copy_removed_at`)."""
    return f"{KEPT_LOGOS}/{logo_file(logo_key)}"

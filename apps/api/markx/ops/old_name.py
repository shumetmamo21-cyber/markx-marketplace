"""Where an earlier name of the marketplace still stands in the database, or a shop has the new one
(D-196).

    python -m markx.ops.old_name       (infra/production/deploy.sh old-name; the launch asks it too)

What the code says takes the name from its one place. What somebody typed into MarkX does not: a
setting, a rule that was published, the name of a category. This only looks and says where; each is
changed by its owner, on its own page. Exit 0 whatever it finds: nothing is broken by it.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Iterator

from sqlalchemy import select
from sqlalchemy.orm import Session

from markx.catalog.models import CategoryTranslation
from markx.core.brand import BRAND, EARLIER, NOW, earlier_words
from markx.core.config import get_config
from markx.core.db import session_scope
from markx.core.models import Setting
from markx.rules.models import RuleText
from markx.sellers.models import Seller, SellerStatus, Store
from markx.sellers.names import says_ours


def _says_an_earlier_one(text: object) -> bool:
    words = earlier_words()
    return isinstance(text, str) and any(
        re.search(re.escape(word), text, re.IGNORECASE) for word in words
    )


def places(db: Session) -> Iterator[tuple[str, str]]:
    """What it is, and where it is changed."""
    for setting in db.scalars(select(Setting).order_by(Setting.key)):
        if _says_an_earlier_one(setting.value):
            yield f"the setting {setting.key}", "staff area, Settings"
    newest: dict[str, RuleText] = {}
    for version in db.scalars(select(RuleText).order_by(RuleText.kind, RuleText.version)):
        newest[version.kind] = version
    for kind, version in newest.items():
        if _says_an_earlier_one(version.body_en) or _says_an_earlier_one(version.body_am):
            yield f"the published rule “{kind}”", "staff area, Rules: its draft has the new name"
    for name in db.scalars(select(CategoryTranslation.name).order_by(CategoryTranslation.name)):
        if _says_an_earlier_one(name):
            yield f"the category “{name}”", "staff area, Catalogue setup"
    config = get_config()
    if _says_an_earlier_one(config.telegram_bot_username):
        yield f"the bot @{config.telegram_bot_username}", "BotFather: docs/runbooks/the-new-name.md"
    if _says_an_earlier_one(config.email_address):
        yield "the address that emails come from", "docs/runbooks/the-new-name.md"
    open_shops = select(Store.name).join(Seller, Seller.id == Store.seller_id).where(
        Seller.status == SellerStatus.ACTIVE
    )  # fmt: skip
    for name in db.scalars(open_shops.order_by(Store.name)):
        if says_ours(name, (NOW,)):
            yield f"the shop “{name}” has the new name in its own", "talk to the shop"


def main() -> int:
    if not EARLIER:
        sys.stdout.write(f"{BRAND} has had no other name.\n")
        return 0
    with session_scope() as db:
        found = list(places(db))
    if not found:
        sys.stdout.write(f"No earlier name of {BRAND} stands in what people typed.\n")
        return 0
    for what, where in found:
        sys.stdout.write(f"{what}  ({where})\n")
    sys.stdout.write(
        f"{len(found)} places still have an earlier name of {BRAND}, or the new one.\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

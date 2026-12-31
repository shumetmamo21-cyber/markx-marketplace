"""Prints the corrections that the founder took, for whoever runs the server (D-157).

    python -m markx.amharic.taken       (infra/production/deploy.sh amharic-corrections)

The list goes to the screen as JSON and names no reader. `scripts/take_amharic.py` puts it
into the repository: docs/runbooks/amharic-corrections.md. A correction of a text that MarkX
no longer has is not in it: the text that took its place is read anew.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime

from markx.amharic import service
from markx.core.brand import BRAND
from markx.core.db import session_scope


def main() -> int:
    with session_scope() as db:
        service.note_live(db, datetime.now(UTC))
        taken = [
            {
                "am": one.text.am, "en": one.text.en, "better": one.reading.better,
                "where": one.text.in_database or one.text.where_en,
            }
            for one in service.corrections(db, "taken")
        ]  # fmt: skip
    sys.stdout.write(json.dumps({"taken": taken}, ensure_ascii=False, indent=1) + "\n")
    sys.stderr.write(f"{len(taken)} corrections were taken and are not on {BRAND} yet.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

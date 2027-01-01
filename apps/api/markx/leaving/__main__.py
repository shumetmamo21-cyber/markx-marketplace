"""After an older backup was brought back: delete again who was deleted since it was made (D-204).

    python -m markx.leaving again < gone.jsonl

`gone.jsonl` comes from the backup store (`python -m markx.backup gone`): one line for each, with
an id and a time, and nothing else of anybody.
"""

from __future__ import annotations

import json
import sys

from markx.core.db import session_scope
from markx.leaving import service


def main() -> int:
    if sys.argv[1:] != ["again"]:
        sys.stderr.write(__doc__ or "")
        return 2
    lines = [json.loads(line) for line in sys.stdin if line.strip()]
    with session_scope() as db:
        done = service.again(db, lines)
    sys.stdout.write(f"deleted again: {done} of {len(lines)} that were deleted before\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

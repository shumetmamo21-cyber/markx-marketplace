"""Is the backup service well? A verified set newer than `MARKX_BACKUP_MAX_AGE_HOURS`, and off-server on
a real server. Docker asks it every five minutes (infra/production/compose.yaml).

It needs nothing but Python itself (D-199): the whole service is 140 MB in the memory, and to load it a
second time for this one question was more than its container may have on the small server.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path


def health(work_dir: Path, max_age_hours: int, *, real: bool, now: datetime) -> tuple[bool, str]:
    try:
        status = json.loads((work_dir / "status.json").read_text(encoding="utf-8"))
        at = datetime.fromisoformat(status["last_verified_at"])
    except (FileNotFoundError, ValueError, KeyError):
        return False, "no verified backup yet"
    if real and not status.get("offsite"):
        return False, "the last verified backup is not off-server"
    age = now - at
    if age > timedelta(hours=max_age_hours):
        return False, f"the last verified backup is {age.total_seconds() / 3600:.1f} hours old"
    return True, f"last verified backup {status['last_verified_backup_id']}"


def main() -> int:
    # The same names and the same values as in `config.py`; a test holds the two together.
    ok, why = health(
        Path(os.environ.get("MARKX_BACKUP_WORK_DIR") or "./var/backups"),
        int(os.environ.get("MARKX_BACKUP_MAX_AGE_HOURS") or 26),
        real=os.environ.get("MARKX_ENV") in ("staging", "production"),
        now=datetime.now(UTC),
    )
    sys.stdout.write(f"{why}\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

"""D-199: Docker asks every five minutes whether the backup service is well. That question must not load
the whole service a second time: beside the one that runs it was more than the container may have on the
small server, and the kernel stopped the service in the middle of its work."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

from markx.backup.config import BackupConfig
from markx.backup.runner import health

ROOT = Path(__file__).resolve().parents[4]
API = ROOT / "apps/api"


def _asked(folder: Path, **env: str) -> subprocess.CompletedProcess[str]:
    compose = (ROOT / "infra/production/compose.yaml").read_text()
    test = yaml.safe_load(compose)["services"]["backup"]["healthcheck"]["test"]
    assert test[:2] == ["CMD", "python"]
    return subprocess.run(
        [sys.executable, "-X", "importtime", *test[2:]], capture_output=True, text=True, check=False, cwd=API,
        env={"PATH": os.environ["PATH"], "MARKX_BACKUP_WORK_DIR": str(folder), **env}, timeout=60,
    )  # fmt: skip


@pytest.mark.parametrize(
    ("hours", "offsite", "env"),
    [(1, True, "production"), (1, False, "production"), (1, False, "local"), (30, True, "production"),
     (None, True, "local")],
)  # fmt: skip
def test_the_small_program_says_what_the_service_says(
    tmp_path: Path, hours: int | None, offsite: bool, env: str
) -> None:
    if hours is not None:
        at = datetime.now(UTC) - timedelta(hours=hours)
        (tmp_path / "status.json").write_text(
            json.dumps({"last_verified_at": at.isoformat(), "offsite": offsite, "last_verified_backup_id": "a-set"})
        )  # fmt: skip
    done = _asked(tmp_path, MARKX_ENV=env)
    config = BackupConfig.model_construct(env=env, work_dir=tmp_path, max_age_hours=26)  # type: ignore[arg-type]
    ok, why = health(config, datetime.now(UTC))
    assert (done.returncode == 0, done.stdout.strip()) == (ok, why)
    assert ok == (hours == 1 and (offsite or env == "local"))
    # It loads neither the settings' library nor that of the stores.
    assert "pydantic" not in done.stderr
    assert "botocore" not in done.stderr


def test_what_it_takes_by_itself_is_what_the_service_takes(monkeypatch: pytest.MonkeyPatch) -> None:
    fields = BackupConfig.model_fields
    source = (API / "markx/backup/alive.py").read_text()
    assert f'or "./{fields["work_dir"].default}"' in source
    assert f"or {fields['max_age_hours'].default})" in source

"""Backups to Google Cloud Storage, as the server's own service account (D-111).

Against the stand-in in tests/standins/gcs.py and a real PostgreSQL 17:

- a backup set (database and files) made from the Google file buckets into a
  Google backup bucket with no key anywhere, and restored whole into a new
  database and new folders, byte for byte;
- the founder's rule for Google: the bucket's RETENTION POLICY of at least
  MARKX_BACKUP_OBJECT_LOCK_MIN_DAYS (30) stands in for S3's object lock, and
  a bucket without one is still refused; so are a bucket that is too short,
  public, or whose account could delete a backup or lift an unlocked policy;
- Google keeps each object for the bucket's period from when it was written
  and the server can never write it again: a file whose copy would be kept
  too briefly goes up again under a new name, and nothing is written over.
"""

# The shared fixtures are imported from test_backup_recovery; a test naming one
# as a parameter is not a redefinition.
# ruff: noqa: F811

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy.orm import Session as DbSession
from urllib3.exceptions import ProtocolError

from markx.backup import crypto
from markx.backup.config import BackupConfig
from markx.backup.destination import (
    DestinationError,
    DestinationUnavailable,
    GCSDestination,
    make_destination,
)
from markx.backup.records import Recorder
from markx.backup.restore import FileTargets, restore_set
from markx.backup.runner import BackupContext, LedgerEntry, run_backup
from markx.backup.sources import GCSBucketSource, make_source
from markx.backup.weekly import run_weekly_check
from markx.core.storage import LocalPrivateStorage, LocalPublicStorage
from tests.standins.gcs import ADD, READ, GCSStandIn
from tests.storage.conftest import GCS_BACKUPS, GCS_PRIVATE, GCS_PUBLIC
from tests.storage.test_backup_recovery import (  # noqa: F401  (fixtures)
    BOOTSTRAP,
    DATABASE,
    MIGRATOR,
    SUPERUSER,
    Tools,
    _marketplace,
    keys,
    restored_db,
    tools,
)


def _config(gcs: GCSStandIn, tools: Tools, work: Path, **overrides: Any) -> BackupConfig:
    settings: dict[str, Any] = {
        "env": "test", "release": "test-release", "database": DATABASE,
        "pg_dump_command": tools.pg_dump, "pg_restore_command": tools.pg_restore,
        "psql_command": tools.psql, "work_dir": work,
        # The staging and production rule, asked for here (BK-1, D-111).
        "require_object_lock": True,
        "destination": "gcs", "destination_endpoint_url": gcs.base_url,
        "destination_bucket": GCS_BACKUPS, "destination_prefix": "markx/test",
        "source_provider": "gcs", "source_endpoint_url": gcs.base_url,
        "source_private_bucket": GCS_PRIVATE, "source_public_bucket": GCS_PUBLIC,
        "gcs_metadata_url": gcs.base_url,
    }  # fmt: skip
    settings.update(overrides)
    return BackupConfig(**settings)


@dataclass
class GoogleSetup:
    ctx: BackupContext
    gcs: GCSStandIn
    keys: crypto.GeneratedKeys
    tools: Tools

    @property
    def destination(self) -> GCSDestination:
        assert isinstance(self.ctx.destination, GCSDestination)
        return self.ctx.destination


@pytest.fixture
def google(on_gcs: GCSStandIn, tools: Tools, keys: crypto.GeneratedKeys,
           tmp_path: Path) -> GoogleSetup:  # fmt: skip
    """The API keeps its files in the Google stand-in; the backup reads them
    and writes the set to the backup bucket, both as the server's own
    account, built from the configuration exactly as the service builds them."""
    config = _config(on_gcs, tools, tmp_path / "work")
    ctx = BackupContext(
        config=config, server=MIGRATOR, destination=make_destination(config),
        source=make_source(config), recipient=keys.recovery.recipient, signing=keys.signing,
        recorder=Recorder(MIGRATOR, DATABASE),
    )  # fmt: skip
    return GoogleSetup(ctx, on_gcs, keys, tools)


def _backup_objects(gcs: GCSStandIn) -> dict[str, Any]:
    bucket = gcs.buckets[GCS_BACKUPS]
    return {name: gens for name, gens in bucket.objects.items() if name.startswith("markx/test/")}


def _blobs(gcs: GCSStandIn) -> set[str]:
    return {name for name in _backup_objects(gcs) if name.startswith("markx/test/objects/")}


# -- a whole set, there and back --------------------------------------------------------------


def test_a_set_goes_to_google_with_no_key_and_comes_back_whole(
    google: GoogleSetup, db: DbSession, restored_db: str, tmp_path: Path
) -> None:
    _marketplace(db)
    assert isinstance(google.ctx.source, GCSBucketSource)
    outcome = run_backup(google.ctx)
    assert outcome.status == "succeeded", outcome.error_code
    body = outcome.manifest
    assert body["files"]["missing_references"] == 0
    assert body["files"]["stores"]["private"]["objects"] >= 10
    assert body["destination"]["offsite"] is True  # Google is off the server
    assert body["destination"]["identity"].startswith(f"gcs:127.0.0.1/{GCS_BACKUPS}/markx/test")
    # 44 days of retention found from below (this account may not read the
    # bucket's own settings), and every object of the set kept at least 30 days.
    lock = google.destination.lock
    assert lock is not None
    assert (lock.mode, lock.days) == ("UNKNOWN", 44)
    now = datetime.now(UTC)
    for name, generations in _backup_objects(google.gcs).items():
        if "/checks/" in name:
            continue
        until = generations[-1].created + timedelta(days=44)
        assert until >= now + timedelta(days=30), name
    # No key anywhere: every credential Google saw was a token its metadata
    # server gave this machine (the stand-in refuses any other).
    assert google.gcs.unknown_tokens == 0
    assert any(path.startswith("/computeMetadata/") for _, path, _ in google.gcs.requests)
    assert any(authorized for _, path, authorized in google.gcs.requests
               if path.startswith("/upload/"))  # fmt: skip

    private = LocalPrivateStorage(tmp_path / "restored" / "private")
    public = LocalPublicStorage(tmp_path / "restored" / "public")
    targets = FileTargets({"private": private, "public": public}, "test folders")  # type: ignore[dict-item]
    report = restore_set(
        destination=google.destination, backup_id=str(outcome.backup_id),
        signers=[google.keys.signing.signer], keys={google.keys.recovery.key_id: google.keys.recovery},
        server=SUPERUSER, target_db=restored_db, confirm=restored_db, files=targets,
        bootstrap_script=BOOTSTRAP, psql_command=google.tools.psql,
        pg_restore_command=google.tools.pg_restore,
    )  # fmt: skip
    assert report.passed, report.text()
    for store, bucket in (("private", GCS_PRIVATE), ("public", GCS_PUBLIC)):
        for name, generations in google.gcs.buckets[bucket].objects.items():
            if name.startswith("ops/"):
                continue
            restored = targets.stores[store].get(name)  # type: ignore[index]
            assert (
                hashlib.sha256(restored).digest() == hashlib.sha256(generations[-1].data).digest()
            )


def test_the_weekly_check_and_the_question_of_strangers_work_on_google_too(
    google: GoogleSetup, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D-138: every byte of a set is read again, and strangers are asked for."""
    _marketplace(db)
    outcome = run_backup(google.ctx)
    manifest = f"sets/{outcome.backup_id}/manifest.json"
    assert google.destination.anonymous_can_read(manifest) is False
    google.gcs.buckets[GCS_BACKUPS].public = True
    assert google.destination.anonymous_can_read(manifest) is True
    google.gcs.buckets[GCS_BACKUPS].public = False

    assert run_weekly_check(google.ctx).status == "succeeded"
    # Without this server's notes Google's own note beside each object serves.
    for ledger in google.ctx.config.work_dir.glob("blob-ledger-*.json"):
        ledger.unlink()
    assert run_weekly_check(google.ctx).status == "succeeded"
    with monkeypatch.context() as patch:
        patch.setattr(GCSDestination, "stated_sha256", lambda *_: "0" * 64)
        assert run_weekly_check(google.ctx).error_code == "a_set_is_damaged"

    # A connection that breaks in the middle of an object is "unavailable", said so.
    class Breaks:
        def read(self, *_: Any) -> bytes:
            raise ProtocolError("Connection broken")

        def release_conn(self) -> None: ...

    monkeypatch.setattr(google.destination._client, "open_media", lambda *_, **__: Breaks())
    with pytest.raises(DestinationUnavailable, match="connection_lost"):
        google.destination.read_bytes(manifest, limit=10)


# -- the retention policy in place of the object lock ----------------------------------------------


def _check(gcs: GCSStandIn, tools: Tools, tmp_path: Path) -> GCSDestination:
    destination = make_destination(_config(gcs, tools, tmp_path / "work"))
    assert isinstance(destination, GCSDestination)
    destination.check_access()
    return destination


def _refusal(gcs: GCSStandIn, tools: Tools, tmp_path: Path) -> str:
    with pytest.raises(DestinationError) as refused:
        _check(gcs, tools, tmp_path)
    return refused.value.reason


def test_a_retention_policy_of_at_least_30_days_is_accepted_in_place_of_object_lock(
    gcs: GCSStandIn, tools: Tools, tmp_path: Path
) -> None:
    lock = _check(gcs, tools, tmp_path).lock
    assert lock is not None
    assert (lock.mode, lock.days) == ("UNKNOWN", 44)
    # An empty bucket was shown the policy with a few bytes of its own, kept
    # like a backup; retention (run elsewhere) never touches them.
    assert [n for n in gcs.buckets[GCS_BACKUPS].objects if "/checks/" in n]
    # Where the account may read the bucket's settings, they are read instead.
    gcs.buckets[GCS_BACKUPS].permissions["server"].add("storage.buckets.get")
    lock = _check(gcs, tools, tmp_path).lock
    assert lock is not None
    assert (lock.mode, lock.days) == ("UNLOCKED", 44)
    gcs.buckets[GCS_BACKUPS].retention_seconds = 30 * 86400
    gcs.buckets[GCS_BACKUPS].retention_locked = True
    lock = _check(gcs, tools, tmp_path).lock
    assert lock is not None
    assert (lock.mode, lock.days) == ("LOCKED", 30)


@pytest.mark.parametrize("can_read_the_bucket", [True, False])
def test_a_bucket_without_a_retention_policy_is_still_refused(
    gcs: GCSStandIn, tools: Tools, tmp_path: Path, can_read_the_bucket: bool
) -> None:
    gcs.add_bucket(GCS_BACKUPS, permissions=ADD | READ, retention_days=None)
    if can_read_the_bucket:
        gcs.buckets[GCS_BACKUPS].permissions["server"].add("storage.buckets.get")
    assert _refusal(gcs, tools, tmp_path) == "retention_policy_missing"


def test_a_retention_shorter_than_the_minimum_is_refused(
    gcs: GCSStandIn, tools: Tools, tmp_path: Path
) -> None:
    gcs.buckets[GCS_BACKUPS].retention_seconds = 20 * 86400
    assert _refusal(gcs, tools, tmp_path) == "retention_policy_too_short:20<30"


def test_a_public_backup_bucket_is_refused(gcs: GCSStandIn, tools: Tools, tmp_path: Path) -> None:
    gcs.buckets[GCS_BACKUPS].public = True
    assert _refusal(gcs, tools, tmp_path) == "bucket_is_public"


def test_an_account_that_could_delete_a_backup_is_refused(
    gcs: GCSStandIn, tools: Tools, tmp_path: Path
) -> None:
    gcs.buckets[GCS_BACKUPS].permissions["server"].add("storage.objects.delete")
    assert _refusal(gcs, tools, tmp_path) == "server_can_delete_backups"


@pytest.mark.parametrize("right", ["storage.buckets.update", "storage.buckets.setIamPolicy"])
def test_an_account_that_could_lift_an_unlocked_policy_is_refused_a_locked_one_is_safe(
    gcs: GCSStandIn, tools: Tools, tmp_path: Path, right: str
) -> None:
    held = gcs.buckets[GCS_BACKUPS].permissions["server"]
    held.add(right)
    assert _refusal(gcs, tools, tmp_path) == "server_can_lift_the_retention"
    held.add("storage.buckets.get")  # now it can see the policy is unlocked
    assert _refusal(gcs, tools, tmp_path) == "server_can_lift_the_retention"
    gcs.buckets[GCS_BACKUPS].retention_locked = True  # nobody can lift a locked policy
    assert _check(gcs, tools, tmp_path).lock is not None


def test_an_account_that_cannot_add_backups_is_told_what_it_lacks(
    gcs: GCSStandIn, tools: Tools, tmp_path: Path
) -> None:
    gcs.buckets[GCS_BACKUPS].permissions["server"] = set(READ) | {"storage.buckets.get"}
    assert _refusal(gcs, tools, tmp_path) == "missing_rights:create"


def test_the_backup_service_does_not_start_without_the_policy(
    google: GoogleSetup, db: DbSession
) -> None:
    google.gcs.buckets[GCS_BACKUPS].retention_seconds = None
    outcome = run_backup(google.ctx)
    assert outcome.status == "failed"
    assert outcome.error_code == "destination:retention_policy_missing"
    assert not _blobs(google.gcs)


# -- nothing is ever written over ---------------------------------------------------------------


def test_a_reused_file_goes_up_again_once_its_copy_would_be_kept_too_briefly(
    google: GoogleSetup, db: DbSession
) -> None:
    _marketplace(db)
    first = run_backup(google.ctx)
    assert first.status == "succeeded", first.error_code
    blobs = _blobs(google.gcs)
    assert blobs
    second = run_backup(google.ctx)
    assert second.status == "succeeded", second.error_code
    assert second.manifest["files"]["new_blobs"] == 0  # reused within the period
    assert _blobs(google.gcs) == blobs

    # Fifteen days on: a copy made then is kept 29 more days at most, less
    # than the 30 a set needs, and Google cannot keep it longer.
    later = datetime.now(UTC) + timedelta(days=15)
    google.gcs.clock_offset = timedelta(days=15)
    google.ctx.clock = lambda: later
    third = run_backup(google.ctx)
    assert third.status == "succeeded", third.error_code
    # As the first set did: every distinct file goes up once (files with the
    # same bytes share one copy within a set, counted as reused).
    assert third.manifest["files"]["new_blobs"] == first.manifest["files"]["new_blobs"]
    assert third.manifest["files"]["reused_blobs"] == first.manifest["files"]["reused_blobs"]
    new = _blobs(google.gcs) - blobs
    assert len(new) == len(blobs)  # every file again, under a new name
    for name in new:
        created = google.gcs.buckets[GCS_BACKUPS].objects[name][-1].created
        assert created + timedelta(days=44) >= later + timedelta(days=30)
    # Every object holds the one version it was written with.
    assert all(len(gens) == 1 for gens in _backup_objects(google.gcs).values())


def test_a_name_taken_by_an_upload_this_server_never_proved_is_passed_over(
    google: GoogleSetup, db: DbSession
) -> None:
    _marketplace(db)
    first = run_backup(google.ctx)
    assert first.status == "succeeded", first.error_code
    blobs = _blobs(google.gcs)
    # As if every upload had been cut short before it was proved: the copies
    # are there, but this server cannot vouch for them and cannot replace them.
    for ledger in google.ctx.config.work_dir.rglob("blob-ledger-*.json"):
        ledger.unlink()
    for catalog in google.ctx.config.work_dir.rglob("file-catalog-*.json"):
        catalog.unlink()
    second = run_backup(google.ctx)
    assert second.status == "succeeded", second.error_code
    assert second.manifest["files"]["new_blobs"] == len(blobs)
    assert len(_blobs(google.gcs)) == 2 * len(blobs)
    assert all(len(gens) == 1 for gens in _backup_objects(google.gcs).values())


def test_a_copy_kept_too_briefly_is_never_reused_nor_written_over_even_in_its_period(
    google: GoogleSetup, db: DbSession
) -> None:
    _marketplace(db)
    first = run_backup(google.ctx)
    assert first.status == "succeeded", first.error_code
    blobs = _blobs(google.gcs)
    # As if the bucket's (unlocked) policy had been shortened since: every
    # proved copy is now kept only one more day.
    soon = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    for path in google.ctx.config.work_dir.rglob("blob-ledger-*.json"):
        rows = json.loads(path.read_text())
        for row in rows.values():
            row["locked_until"] = soon
        path.write_text(json.dumps(rows))
    second = run_backup(google.ctx)
    assert second.status == "succeeded", second.error_code
    assert second.manifest["files"]["new_blobs"] == first.manifest["files"]["new_blobs"]
    assert len(_blobs(google.gcs)) == 2 * len(blobs)
    assert all(len(gens) == 1 for gens in _backup_objects(google.gcs).values())


def test_the_ledger_keeps_each_copys_retention_date(google: GoogleSetup, db: DbSession) -> None:
    _marketplace(db)
    assert run_backup(google.ctx).status == "succeeded"
    from markx.backup.runner import _ledger_path, _load_ledger

    ledger = _load_ledger(_ledger_path(google.ctx, google.ctx.config.work_dir))
    assert ledger
    for entry in ledger.values():
        assert isinstance(entry, LedgerEntry)
        assert entry.locked_until is not None
        assert datetime.fromisoformat(entry.locked_until) >= datetime.now(UTC) + timedelta(days=43)


# -- the settings -----------------------------------------------------------------------------------


def _real(**overrides: Any) -> dict[str, Any]:
    settings: dict[str, Any] = {
        "env": "production", "release": "abc1234",
        "destination": "gcs", "destination_bucket": "markx-backups-284929371615",
        "destination_prefix": "markx/production",
        "source_provider": "gcs", "source_private_bucket": "markx-files-284929371615",
        "source_public_bucket": "markx-pictures-284929371615",
        "retention_days": 0, "retention_min_sets": 30,
        "public_key_file": "/run/secrets/backup-public.key",
        "signing_key_file": "/run/secrets/backup-signing.key",
    }  # fmt: skip
    settings.update(overrides)
    return settings


def test_a_real_server_backs_up_to_google_with_no_key() -> None:
    config = BackupConfig(**_real())
    assert config.offsite
    assert config.object_lock_required
    assert config.service_problems() == []
    assert config.destination_identity == (
        "gcs:storage.googleapis.com/markx-backups-284929371615/markx/production"
    )
    settings = config.gcs_settings(config.destination_endpoint_url)
    assert (settings.api_url, settings.metadata_url) == (
        "https://storage.googleapis.com", "http://169.254.169.254",
    )  # fmt: skip


@pytest.mark.parametrize(
    ("overrides", "refusal"),
    [
        ({"destination_access_key_id": "test-only-key-id"}, "must not be set for gcs"),
        ({"source_secret_access_key": "test-only-secret"}, "must not be set for gcs"),
        ({"destination_endpoint_url": "https://storage.example"}, "for gcs must be left empty"),
        ({"source_endpoint_url": "https://storage.example"}, "for gcs must be left empty"),
        ({"gcs_metadata_url": "http://metadata.example"}, "MARKX_GCS_METADATA_URL must be left empty"),
        ({"destination_bucket": "markx-files-284929371615"}, "must be its own bucket"),
    ],
)  # fmt: skip
def test_a_real_server_refuses_a_key_or_any_address_but_googles(
    overrides: dict[str, Any], refusal: str
) -> None:
    with pytest.raises(ValidationError) as refused:
        BackupConfig(**_real(**overrides))
    assert refusal in str(refused.value)
    assert "test-only-secret" not in str(refused.value)


@pytest.mark.parametrize(
    "overrides",
    [
        {"destination_access_key_id": "test-only-key-id"},
        {"source_secret_access_key": "test-only-secret"},
        {"destination_endpoint_url": "https://storage.example"},
        {"source_endpoint_url": "https://storage.example"},
        {"gcs_metadata_url": "http://metadata.example"},
        {"gcs_metadata_url": "ftp://metadata.example"},
        {"destination": "local"},
    ],
)
def test_each_new_refusal_is_said_in_english_and_amharic(overrides: dict[str, Any]) -> None:
    """The founder's rule for D-111: every new message in English and Amharic."""
    with pytest.raises(ValidationError) as refused:
        BackupConfig(**_real(**overrides))
    assert re.search(r" / [^;]*[\u1200-\u137f]", str(refused.value))


def test_a_real_server_reading_files_from_a_laptop_is_told_in_amharic_too() -> None:
    problems = BackupConfig(**_real(source_provider="local")).service_problems()
    assert any("SOURCE_PROVIDER must be s3 or r2" in p and re.search("[\u1200-\u137f]", p)
               for p in problems)  # fmt: skip


def test_the_founders_retention_is_still_required_on_google() -> None:
    config = BackupConfig(**_real(retention_days=None))
    assert any("MARKX_BACKUP_RETENTION_DAYS" in p for p in config.service_problems())


def test_a_laptop_may_point_the_backup_at_a_google_stand_in(gcs: GCSStandIn) -> None:
    config = BackupConfig(**{**_real(), "env": "test", "destination_endpoint_url": gcs.base_url,
                             "gcs_metadata_url": gcs.base_url + "/"})  # fmt: skip
    assert config.gcs_settings(config.destination_endpoint_url).api_url == gcs.base_url
    assert config.gcs_metadata_url == gcs.base_url
    replaced = replace(config.gcs_settings(None))
    assert replaced.api_url == "https://storage.googleapis.com"

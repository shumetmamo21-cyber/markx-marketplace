"""Backups that prove themselves (D-138).

* The rehearsal brings back one example of everything and compares it byte for
  byte; a table, a column or a kind of file that nobody added makes it fail.
* BK-11: once a week two whole sets are read and checked, and the result is
  written down for the watch.
* BK-13: a backup that strangers can read is found, and a doubt is said.
* BK-14: every page of unfinished uploads. BK-15: what is not encrypted counts
  nothing. BK-16: a restore that fails always leaves a report.
* The sets that exist already are read as before.

Every test here fails on the code before D-138.
"""

from __future__ import annotations

import json
import signal
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError
from sqlalchemy.orm import Session as DbSession

from markx.backup import __main__ as cli
from markx.backup import crypto, destination, manifest, restore, runner, weekly
from markx.backup.contents import compare_files, compare_tables, tables
from markx.backup.database import database_exists
from markx.backup.destination import (
    DestinationError,
    DestinationUnavailable,
    LocalDestination,
    S3Destination,
)
from markx.backup.drill import manifest_with_details, run_drill
from markx.backup.records import RunRecord
from markx.backup.restore import verify_set
from markx.backup.retention import prune
from markx.backup.runner import MIN_BLOB_LINES, real_blobs, run_backup
from markx.backup.weekly import run_weekly_check
from markx.core.files import KINDS
from markx.core.storage import (
    ObjectStorageSettings,
    StoredFileRefused,
    get_private_storage,
    get_public_storage,
    make_s3_client,
)
from scripts import one_of_everything
from tests.storage.test_backup_recovery import (
    BOOTSTRAP,
    DATABASE,
    SUPERUSER,
    Setup,
    _marketplace,
    _restore,
    _runs,
    _targets,
    backup_bucket,  # noqa: F401 (fixtures)
    keys,  # noqa: F401
    restored_db,  # noqa: F401
    setup,  # noqa: F401
    tools,  # noqa: F401
    users,  # noqa: F401
)


@pytest.fixture
def empty_stores(on_minio: ObjectStorageSettings) -> None:
    """This run's two buckets are every test's: what others left there is no file of
    the marketplace that is about to be made."""
    client = make_s3_client(on_minio)
    for bucket in (on_minio.private_bucket, on_minio.public_bucket):
        for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket):
            for item in page.get("Contents", []):
                client.delete_object(Bucket=bucket, Key=item["Key"])
    client.close()


def _everything() -> None:
    """What `scripts/one_of_everything.py` does, in the tests' own database."""
    with SUPERUSER.connect(DATABASE) as conn:
        conn.execute("set session_replication_role = replica")
        one_of_everything.fill_tables(conn)
        for table in tables(conn):
            one_of_everything.fill_columns(conn, table)
        made = one_of_everything.files(conn, get_private_storage(), get_public_storage())
        conn.commit()
    assert set(made) == set(KINDS)
    assert min(made.values()) >= 1


def _ticking(s: Setup) -> Setup:
    """Backups made one after the other, a minute apart: two in one second would
    stand in any order."""
    began, calls = datetime.now(UTC) - timedelta(days=1), iter(range(10_000))
    return replace(s, ctx=replace(s.ctx, clock=lambda: began + timedelta(seconds=20 * next(calls))))


@contextmanager
def _also(*statements: str) -> Iterator[None]:
    """Something new in the database, gone afterwards."""
    with SUPERUSER.connect(DATABASE, autocommit=True) as conn:
        try:
            for statement in statements[::2]:
                conn.execute(statement)
            yield
        finally:
            for statement in statements[1::2]:
                conn.execute(statement)


# == the rehearsal ==============================================================================


def _drill(s: Setup, monkeypatch: pytest.MonkeyPatch) -> dict[str, tuple[bool, str]]:
    monkeypatch.setenv("MARKX_RESTORE_TARGET_ACCESS_KEY_ID", s.users.restore_target.access_key)
    monkeypatch.setenv("MARKX_RESTORE_TARGET_SECRET_ACCESS_KEY", s.users.restore_target.secret_key)
    result = run_drill(s.ctx, superuser=SUPERUSER, keys=s.ring, signers=s.signers,
                       bootstrap_script=BOOTSTRAP, inject=False, everything=True)  # fmt: skip
    assert result.contents, result.text()
    assert result.passed == all(ok for _, ok, _ in result.contents)
    assert ("DRILL PASSED" in result.text()) == result.passed
    return {name: (ok, detail) for name, ok, detail in result.contents}


def test_one_of_everything_comes_back_byte_for_byte_and_anything_new_is_noticed(
    empty_stores: None, setup: Setup, db: DbSession, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:  # fmt: skip
    _marketplace(db)
    _everything()
    contents = _drill(setup, monkeypatch)
    assert [name for name, (ok, _) in contents.items() if not ok] == []
    assert contents["an example of every kind of file"][1] == f"{len(KINDS)} kinds"

    # A new table without an example; a column that names a kind of file nobody added;
    # a file of such a kind. Each makes the rehearsal fail, and says where to look.
    picture = one_of_everything._picture("PNG", 1)
    with pytest.raises(StoredFileRefused, match=r"core/files\.py"):
        get_private_storage().put("invoices/2026/one", picture, "image/png")
    with pytest.raises(StoredFileRefused):  # known, but not in this store
        get_public_storage().put("gate-photos/one", picture, "image/png")
    client = make_s3_client(setup.minio)
    client.put_object(Bucket=setup.minio.private_bucket, Key="invoices/2026/one", Body=picture)
    client.close()
    with _also(
        "create table quite_new (id int); alter table quite_new owner to markx_migrator", "drop table quite_new",
        "alter table stores add column invoice_file text", "alter table stores drop column invoice_file",
    ):  # fmt: skip
        contents = _drill(setup, monkeypatch)
    get_private_storage().delete("invoices/2026/one")
    failed = {name: detail for name, (ok, detail) in contents.items() if not ok}
    assert set(failed) == {
        "an example of every table", "every column that names a file is known",
        "every stored file is of a known kind",
    }  # fmt: skip
    assert "quite_new" in failed["an example of every table"]
    assert "stores.invoice_file" in failed["every column that names a file is known"]
    assert "private:invoices/" in failed["every stored file is of a known kind"]


def test_the_comparison_sees_one_changed_letter_and_one_changed_byte(
    empty_stores: None, setup: Setup, db: DbSession, restored_db: str  # noqa: F811
) -> None:  # fmt: skip
    _marketplace(db)
    _everything()
    started = datetime.now(UTC)
    outcome = run_backup(setup.ctx)
    targets = _targets(setup.minio)
    report = _restore(setup, str(outcome.backup_id), restored_db, targets)
    assert report.passed, report.text()

    def failed() -> dict[str, str]:
        rows = compare_tables(SUPERUSER, DATABASE, restored_db, before=started)
        rows += compare_files(setup.ctx.source, targets.stores)
        return {name: detail for name, ok, detail in rows if not ok}

    assert failed() == {}
    with SUPERUSER.connect(restored_db, autocommit=True) as conn:
        conn.execute("set session_replication_role = replica")
        conn.execute("update stores set name = name || ' ' where slug = 'alpha'")
    private = targets.stores["private"]
    private.put("ops/example.png", one_of_everything._picture("PNG", 71), "image/png")
    private.delete("digital/example/epub")
    found = failed()
    assert found["every table came back byte for byte"] == "different: stores"
    assert "missing: private:digital/example/epub" in found["every file came back byte for byte"]
    assert "different: private:ops/example.png" in found["every file came back byte for byte"]


# == what is not encrypted (BK-15) ================================================================


def _numbers(value: Any) -> Iterator[int]:
    if isinstance(value, dict):
        for one in value.values():
            yield from _numbers(one)
    elif isinstance(value, list):
        for one in value:
            yield from _numbers(one)
    elif isinstance(value, int) and not isinstance(value, bool):
        yield value


def test_what_is_not_encrypted_says_nothing_about_the_size_of_the_business(
    setup: Setup, db: DbSession  # noqa: F811
) -> None:  # fmt: skip
    _marketplace(db)
    outcome = run_backup(setup.ctx)
    backup_id = str(outcome.backup_id)
    raw = setup.reader.read_bytes(manifest.manifest_key(backup_id), limit=2**20)
    written = json.loads(raw)
    assert list(_numbers(written)) == []
    assert "seller_documents" not in raw.decode()  # not even which tables there are
    lines = setup.reader.read_bytes(f"sets/{backup_id}/blobs.txt", limit=2**24).decode().split()
    assert len(lines) == len(set(lines)) == MIN_BLOB_LINES
    blobs = {obj.key.rsplit("/", 1)[-1] for obj in setup.reader.list("objects/")}
    assert set(real_blobs(setup.keys.signing, lines)) == blobs
    # The made-up names are the same in every set: what two lists have in common does
    # not tell the real ones.
    again = str(run_backup(setup.ctx).backup_id)
    other = setup.reader.read_bytes(f"sets/{again}/blobs.txt", limit=2**24).decode().split()
    assert set(other) == set(lines)
    # Few numbers have few hashes: a salt keeps them from being guessed.
    salts = [json.loads(verify_set(destination=setup.reader, backup_id=one, signers=setup.signers,
                                   keys=setup.ring, deep=False).facts["set_details"])["salt"]
             for one in (backup_id, again)]  # fmt: skip
    assert len(set(salts)) == 2
    assert min(map(len, salts)) == 64
    # With the recovery key all of it is there again, as before.
    assert outcome.manifest["database"]["row_counts"]["seller_documents"] == 8
    report = verify_set(destination=setup.reader, backup_id=backup_id, signers=setup.signers,
                        keys=setup.ring, deep=True)  # fmt: skip
    assert report.passed, report.text()
    details = json.loads(report.facts["set_details"])
    assert details["database"]["row_counts"] == outcome.manifest["database"]["row_counts"]
    # A size stays hidden however it grows: a list is as long as the next power of two.
    many = [f"{n:064x}" for n in range(1500)]
    assert runner.blob_list(setup.ctx, many).count("\n") == 2048


def test_the_details_of_another_set_are_refused_and_so_is_a_drill_without_them(
    setup: Setup, db: DbSession  # noqa: F811
) -> None:  # fmt: skip
    _marketplace(db)
    s = _ticking(setup)
    first, second = run_backup(s.ctx), run_backup(s.ctx)
    one, two = (str(outcome.backup_id) for outcome in (first, second))
    client = make_s3_client(setup.minio)
    client.copy_object(
        Bucket=setup.bucket, Key=f"markx/test/sets/{two}/details.mxb",
        CopySource=f"{setup.bucket}/markx/test/sets/{one}/details.mxb",
    )  # fmt: skip
    client.close()
    report = verify_set(destination=setup.reader, backup_id=two, signers=setup.signers,
                        keys=setup.ring, deep=False)  # fmt: skip
    assert ("set accepted", False, "altered_piece:details.mxb") in report.checks

    # Where there is no recovery key, a report brings the details, and only the right ones.
    body = restore.read_manifest(setup.reader, one, setup.signers)
    good = verify_set(destination=setup.reader, backup_id=one, signers=setup.signers,
                      keys=setup.ring, deep=False).as_dict()  # fmt: skip
    whole = manifest_with_details({"restore": good}, body)
    assert whole["files"]["object_count"] == first.manifest["files"]["object_count"]
    good["facts"]["set_details"] = good["facts"]["set_details"].replace('"rows":', '"rows":1')
    for report_ in ({"restore": good}, {}):
        assert manifest_with_details(report_, body)["files"]["object_count"] == -1


# == the sets that exist already =================================================================


@contextmanager
def _as_before(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Sets as the code before D-138 made them: all in the open manifest, only real
    names in the list, no details."""
    encode = manifest.encode

    def old(body: dict[str, Any], signing: crypto.SigningKey) -> bytes:
        return encode({k: v for k, v in whole[-1].items() if k != "details"}, signing)

    whole: list[dict[str, Any]] = []

    def split(body: dict[str, Any], *, salt: str) -> tuple[dict[str, Any], dict[str, Any]]:
        whole.append(body)
        return dict(body), {}

    with monkeypatch.context() as patch:
        patch.setattr(manifest, "split", split)
        patch.setattr(manifest, "encode", old)
        patch.setattr(runner, "blob_list", lambda ctx, blobs: "".join(
            f"{blob}\n" for blob in blobs))  # fmt: skip
        yield


def test_a_set_from_before_is_checked_brought_back_and_kept_as_before(
    setup: Setup, db: DbSession, restored_db: str, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:  # fmt: skip
    _marketplace(db)
    s = _ticking(setup)
    with _as_before(monkeypatch):
        old = str(run_backup(s.ctx).backup_id)
    body = restore.read_manifest(setup.reader, old, setup.signers)
    assert "details" not in body
    assert body["database"]["row_counts"]["seller_documents"] == 8
    new = str(run_backup(s.ctx).backup_id)
    report = _restore(setup, old, restored_db, _targets(setup.minio))
    assert report.passed, report.text()
    # The weekly check reads both, and retention still knows what both need.
    record = run_weekly_check(s.ctx)
    assert (record.status, _read_sets(record)) == ("succeeded", {new: [], old: []})
    later = datetime.now(UTC) + timedelta(days=400)
    plan = prune(setup.retention, setup.signers, now=later, retention_days=30, min_sets=2,
                 grace=timedelta(hours=48), execute=False)  # fmt: skip
    assert (plan.keep, plan.delete_sets, plan.delete_blobs) == ([new, old], [], [])


# == the weekly check (BK-11) ====================================================================


def _altered(s: Setup, key: str) -> None:
    client = make_s3_client(s.minio)
    client.put_object(Bucket=s.bucket, Key=f"markx/test/{key}", Body=b"these are other bytes")
    client.close()


def _deleted(s: Setup, key: str) -> None:
    client = make_s3_client(s.minio)
    client.delete_object(Bucket=s.bucket, Key=f"markx/test/{key}")
    client.close()


def _read_sets(record: RunRecord) -> dict[str, list[str]]:
    return {one["backup_id"]: one["problems"] for one in record.details["sets"]}


def test_once_a_week_whole_sets_are_read_and_the_result_is_written_down(
    setup: Setup, db: DbSession  # noqa: F811
) -> None:  # fmt: skip
    _marketplace(db)
    s = _ticking(setup)
    sets = [str(run_backup(s.ctx).backup_id) for _ in range(3)]
    now = datetime.now(UTC)
    assert weekly.due(s.ctx, now)
    record = run_weekly_check(s.ctx)
    assert (record.status, record.verified, _read_sets(record)) == (
        "succeeded", True, {sets[2]: [], sets[0]: []},
    )  # fmt: skip
    blobs = sum(1 for _ in setup.reader.list("objects/"))
    assert [(one["pieces"], one["blobs"]) for one in record.details["sets"]] == [(4, blobs)] * 2
    (row,) = _runs(db, "verify")
    assert (row.status, row.verified, row.backup_id) == ("succeeded", True, sets[2])
    # Not again for a week; then the older set that was read longest ago.
    assert not weekly.due(s.ctx, record.started_at + timedelta(days=6))
    assert weekly.due(s.ctx, record.started_at + timedelta(days=7))
    assert set(_read_sets(run_weekly_check(s.ctx))) == {sets[2], sets[1]}


def test_every_set_is_read_again_in_its_turn_however_many_are_added() -> None:
    """Seven sets a week are added and one is read: with "never read first" none
    would ever be read twice."""
    began = datetime(2027, 1, 1, 23, tzinfo=UTC)
    notes, sets, read = weekly._Notes(), [], []
    for night in range(365):
        sets.insert(0, f"{began + timedelta(days=night):%Y%m%dT%H%M%SZ}-{night:08x}")
        if night % 7 == 6:
            newest, *older = weekly.choose(sets, notes)
            assert newest == sets[0]
            read += older
            for one in (newest, *older):
                notes.read[one] = (began + timedelta(days=night)).isoformat()
    assert len(read) == 52
    assert len(set(read)) < len(read) - 3
    # What was found damaged is read each time, beside the others.
    notes.damaged = [sets[200], sets[100]]
    assert set(weekly.choose(sets, notes)[:3]) == {sets[0], sets[100], sets[200]}


def test_damage_stays_an_alert_until_the_set_reads_well_or_is_gone(
    setup: Setup, db: DbSession  # noqa: F811
) -> None:  # fmt: skip
    _marketplace(db)
    s = _ticking(setup)
    sets = [str(run_backup(s.ctx).backup_id) for _ in range(3)]
    dump = f"sets/{sets[2]}/database.dump.mxb"
    whole = setup.reader.read_bytes(dump, limit=2**24)
    _altered(s, dump)

    def damaged() -> bool:
        record = run_weekly_check(s.ctx)
        assert (record.status == "failed") == (record.error_code == "a_set_is_damaged")
        assert weekly.due(s.ctx, record.started_at + timedelta(days=1)) == (
            record.status == "failed"
        )
        return f"{sets[2]}: database.dump.mxb: altered" in (record.error_summary or "")

    assert damaged()
    for _ in range(3):  # more backups and more nights: it is an older set by then
        sets.append(str(run_backup(s.ctx).backup_id))
        assert damaged()
    client = make_s3_client(setup.minio)
    client.put_object(Bucket=s.bucket, Key=f"markx/test/{dump}", Body=whole)
    client.close()
    assert not damaged()
    # A set that retention has removed is no damage either.
    _altered(s, dump)
    record = run_weekly_check(s.ctx)
    while sets[2] not in _read_sets(record):
        record = run_weekly_check(s.ctx)
    assert record.status == "failed"
    for key in [obj.key for obj in setup.reader.list(f"sets/{sets[2]}/")]:
        _deleted(s, key)
    assert run_weekly_check(s.ctx).status == "succeeded"


def test_what_was_found_before_the_check_broke_off_is_not_lost(
    setup: Setup, db: DbSession, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:  # fmt: skip
    _marketplace(db)
    s = _ticking(setup)
    first, second = (str(run_backup(s.ctx).backup_id) for _ in range(2))
    _altered(s, f"sets/{second}/files.index.mxb")
    real = S3Destination.reader

    def fails(what: str, exc: Exception) -> Any:
        def reader(self: S3Destination, key: str, version_id: str | None = None) -> Any:
            if what in key:
                raise exc
            return real(self, key, version_id)

        return reader

    with monkeypatch.context() as patch:
        patch.setattr(
            S3Destination,
            "reader",
            fails(f"{first}/files.index", DestinationUnavailable("timeout")),
        )
        record = run_weekly_check(s.ctx)
    assert (record.status, record.error_code) == ("failed", "a_set_is_damaged")
    assert record.details["broke_off"] == "destination:timeout"
    assert _read_sets(record)[second] == ["files.index.mxb: altered"]
    # Whatever it was that broke off: what was found is remembered.
    with monkeypatch.context() as patch:
        (Path(s.ctx.config.work_dir) / "weekly-checks.json").unlink()
        patch.setattr(S3Destination, "reader", fails(f"{first}/files.index", RuntimeError("x")))
        record = run_weekly_check(s.ctx)
    assert (record.error_code, record.details["broke_off"]) == (
        "a_set_is_damaged", "unexpected:RuntimeError",
    )  # fmt: skip
    run_backup(s.ctx)
    assert second in _read_sets(run_weekly_check(s.ctx))
    # One object that cannot be read, though the place answers, is damage as well.
    with monkeypatch.context() as patch:
        patch.setattr(S3Destination, "reader", fails("details.mxb", DestinationError("provider:x")))
        record = run_weekly_check(s.ctx)
    assert "details.mxb: cannot be read (provider:x)" in _read_sets(record)[first]


def test_a_damaged_file_is_uploaded_again_by_the_next_backup(
    setup: Setup, db: DbSession, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:  # fmt: skip
    _marketplace(db)
    s = _ticking(setup)
    run_backup(s.ctx)
    blob = next(iter(setup.reader.list("objects/"))).key
    _altered(s, blob)
    # Damage as storage has it: size and checksum are still stated as they were.
    ledger = next(Path(s.ctx.config.work_dir).glob("blob-ledger-*.json"))
    notes = json.loads(ledger.read_text())
    head = setup.reader.head(blob)
    assert head is not None
    notes[blob.rsplit("/", 1)[-1]] |= {"etag": head.etag, "bytes": head.size}
    ledger.write_text(json.dumps(notes))
    assert run_backup(s.ctx).manifest["files"]["new_blobs"] == 0  # nobody can tell yet
    assert run_weekly_check(s.ctx).error_code == "a_set_is_damaged"
    again = run_backup(s.ctx)
    assert (again.status, again.manifest["files"]["new_blobs"]) == ("succeeded", 1)
    report = verify_set(destination=setup.reader, backup_id=str(again.backup_id),
                        signers=setup.signers, keys=setup.ring, deep=True)  # fmt: skip
    assert report.passed, report.text()
    assert run_weekly_check(s.ctx).status == "succeeded"
    assert run_backup(s.ctx).manifest["files"]["new_blobs"] == 0


def test_damage_that_nobody_can_upload_again_stays_an_alert(
    setup: Setup, db: DbSession  # noqa: F811
) -> None:  # fmt: skip
    """The file of a damaged blob may have left the store since (D-137)."""
    _marketplace(db)
    s = _ticking(setup)
    client = make_s3_client(setup.minio)
    extra = "logos-taken-down/example/logo-320.webp"
    where = {"Bucket": setup.minio.private_bucket, "Key": extra}
    client.put_object(**where, Body=b"RIFF-a logo that was taken down", ContentType="image/webp")
    run_backup(s.ctx)
    work = Path(s.ctx.config.work_dir)
    catalog = json.loads(next(work.glob("file-catalog-*.json")).read_text())
    (blob,) = {one["blob"] for one in catalog if one["key"] == extra}
    client.delete_object(**where)
    client.close()
    _altered(s, manifest.blob_key(blob))
    assert run_weekly_check(s.ctx).error_code == "a_set_is_damaged"
    for _ in range(2):
        # The backup still says that somebody wrote a file again (RN-1) ...
        assert run_backup(s.ctx).status == "succeeded"
        assert _runs(db)[-1].details["overwritten"]["count"] == 1
        # ... and the check that the older set is damaged.
        assert run_weekly_check(s.ctx).error_code == "a_set_is_damaged"
    # Also when this server has lost its own notes of what it wrote: then nobody can
    # tell, and that is no end of the damage.
    next(work.glob("blob-ledger-*.json")).unlink()
    record = run_weekly_check(s.ctx)
    assert record.error_code == "a_set_is_damaged"
    assert "not comparable now" in str(record.error_summary)


def test_the_last_backup_this_server_made_must_be_the_one_that_is_there(
    setup: Setup, db: DbSession  # noqa: F811
) -> None:  # fmt: skip
    _marketplace(db)
    s = _ticking(setup)
    older, newest = (str(run_backup(s.ctx).backup_id) for _ in range(2))
    key = f"sets/{newest}/manifest.json"
    written = setup.reader.read_bytes(key, limit=2**20)
    problem = {newest: ["manifest: missing, or not this server's"], older: []}
    _deleted(s, key)
    assert _read_sets(run_weekly_check(s.ctx)) == problem
    # Signed by somebody else: the same.
    stranger = crypto.generate_keys()
    body = {k: v for k, v in json.loads(written).items()
            if k not in ("signature", "signer_key_id", "format")}  # fmt: skip
    client = make_s3_client(setup.minio)
    client.put_object(Bucket=s.bucket, Key=f"markx/test/{key}",
                      Body=manifest.encode(body, stranger.signing))  # fmt: skip
    assert _read_sets(run_weekly_check(s.ctx)) == problem
    client.put_object(Bucket=s.bucket, Key=f"markx/test/{key}", Body=written)
    client.close()
    assert run_weekly_check(s.ctx).status == "succeeded"


def test_what_cannot_be_compared_is_a_doubt_and_a_place_that_does_not_answer_a_failure(
    setup: Setup, db: DbSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:  # fmt: skip
    _marketplace(db)
    assert run_weekly_check(setup.ctx).error_code == "no_set_to_check"
    run_backup(setup.ctx)
    for ledger in Path(setup.ctx.config.work_dir).glob("blob-ledger-*.json"):
        ledger.unlink()
    # Without this server's own notes the store's note beside each object serves.
    assert run_weekly_check(setup.ctx).status == "succeeded"
    # But this server's own come first: who can write there can write both.
    run_backup(setup.ctx)
    with monkeypatch.context() as patch:
        patch.setattr(S3Destination, "stated_sha256", lambda *_: "0" * 64)
        assert run_weekly_check(setup.ctx).status == "succeeded"
    # A check that died is no check that is running.
    dead = RunRecord(kind="verify", environment="test", destination="x", offsite=False,
                     started_at=datetime(2026, 1, 1, tzinfo=UTC))  # fmt: skip
    setup.ctx.recorder.start(dead)
    # A folder keeps no such note.
    local = replace(setup.ctx, destination=LocalDestination(tmp_path / "sets", prefix="markx"))
    run_backup(local)
    assert run_weekly_check(local).status == "succeeded"
    for ledger in Path(setup.ctx.config.work_dir).glob("blob-ledger-*.json"):
        ledger.unlink()
    record = run_weekly_check(local)
    assert (record.status, record.error_code) == ("incomplete", "blobs_not_comparable")
    assert record.details["sets"][0]["doubt_count"] > 0

    assert run_weekly_check(setup.ctx, stop=lambda: True).status == "skipped"
    with monkeypatch.context() as patch:
        patch.setattr(weekly, "AT_MOST", timedelta(0))
        assert run_weekly_check(setup.ctx).error_code == "took_too_long"

    def silent(*_: Any, **__: Any) -> Any:
        raise DestinationUnavailable("unreachable")

    with monkeypatch.context() as patch:
        patch.setattr(S3Destination, "reader", silent)
        assert run_weekly_check(setup.ctx).error_code == "destination:unreachable"
    assert [run.status for run in _runs(db, "verify")] == [
        "abandoned", "failed", "succeeded", "succeeded", "succeeded", "incomplete", "skipped",
        "failed", "failed",
    ]  # fmt: skip


def test_the_service_checks_at_night_after_the_backup_and_not_when_it_starts(
    setup: Setup, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:  # fmt: skip
    done: list[str] = []
    nights = iter([1, 2, 3])

    def sleep(_: float) -> None:
        done.append("night")
        if next(nights) == 3:
            monkeypatch.setattr(cli, "_stop", True)

    monkeypatch.setattr(cli, "_stop", False)
    monkeypatch.setattr(cli, "_config", lambda service: setup.ctx.config)
    monkeypatch.setattr(cli, "_context", lambda config: setup.ctx)
    monkeypatch.setattr(cli, "_sleep", sleep)
    monkeypatch.setattr(cli.signal, "signal", lambda *_: None)
    monkeypatch.setattr(cli, "run_backup", lambda ctx: done.append("backup") or runner.BackupOutcome(
        "failed", None, "x", False))  # fmt: skip
    monkeypatch.setattr(cli, "due", lambda ctx, now: "check" not in done)
    real = cli.run_weekly_check
    monkeypatch.setattr(
        cli, "run_weekly_check", lambda ctx, stop: done.append("check") or real(ctx, stop=stop)
    )
    assert cli.main(["serve"]) == 0
    # Also when that night's backup failed: the older sets matter all the more.
    assert done == ["backup", "night", "backup", "check", "night", "backup", "night"]


# == strangers, and where it goes (BK-13, BK-8) ===================================================


def test_a_backup_that_strangers_can_read_is_found_and_a_doubt_stops_nothing(
    setup: Setup, db: DbSession, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:  # fmt: skip
    def found() -> Any:
        outcome = run_backup(setup.ctx)
        assert outcome.status == "succeeded", outcome.error_code
        return _runs(db)[-1].details["readable_by_strangers"]

    assert found() is False
    # Reading open to all, listing not: the bucket's own check at the start passes.
    client = make_s3_client(setup.minio)
    client.put_bucket_policy(Bucket=setup.bucket, Policy=json.dumps({
        "Version": "2012-10-17", "Statement": [{
            "Effect": "Allow", "Principal": {"AWS": ["*"]}, "Action": ["s3:GetObject"],
            "Resource": [f"arn:aws:s3:::{setup.bucket}/*"]}]}))  # fmt: skip
    client.close()
    assert found() is True

    # Only the dump open: found as well.
    client = make_s3_client(setup.minio)
    client.put_bucket_policy(
        Bucket=setup.bucket,
        Policy=json.dumps(
            {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Principal": {"AWS": ["*"]},
                        "Action": ["s3:GetObject"],
                        "Resource": [
                            f"arn:aws:s3:::{setup.bucket}/markx/test/sets/*/database.dump.mxb"
                        ],
                    }
                ],
            }
        ),
    )
    client.close()  # fmt: skip
    assert found() is True

    # What is no answer is a doubt; a refusal, in whatever words, is a refusal.
    def answers(status: int | None) -> None:
        def head_object(**_: Any) -> Any:
            if status is None:
                raise EndpointConnectionError(endpoint_url="https://x")
            raise ClientError({"Error": {"Code": "X"},
                               "ResponseMetadata": {"HTTPStatusCode": status}}, "HeadObject")  # type: ignore[typeddict-item]  # fmt: skip

        class Nobody:
            def head_object(self, **given: Any) -> Any:
                return head_object(**given)

            def list_objects_v2(self, **given: Any) -> Any:
                return head_object(**given)

            def close(self) -> None: ...

        real = make_s3_client
        monkeypatch.setattr(
            destination, "make_s3_client",
            lambda *a, **k: Nobody() if k.get("unsigned") else real(*a, **k),
        )  # fmt: skip

    for status, said in ((400, False), (403, False), (429, None), (503, None), (None, None)):
        answers(status)
        if said is None:
            assert str(found()).startswith("unknown: "), status
        else:
            assert found() is said, status


def test_no_backup_goes_to_this_server_and_a_doubt_is_written_down(
    setup: Setup, db: DbSession, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:  # fmt: skip
    monkeypatch.setattr(runner, "where_it_goes", lambda config: "here")
    refused = run_backup(setup.ctx)
    assert (refused.status, refused.error_code) == (
        "failed",
        "destination:destination_is_this_server",
    )
    assert list(setup.reader.list("sets/")) == []
    monkeypatch.setattr(runner, "where_it_goes", lambda config: "unknown: no such name")
    assert run_backup(setup.ctx).status == "succeeded"
    assert _runs(db)[-1].details["place"] == "unknown: no such name"


# == unfinished uploads (BK-14) ===================================================================


def test_every_page_of_unfinished_uploads_is_cleared(setup: Setup) -> None:  # noqa: F811
    long_ago, today = datetime.now(UTC) - timedelta(days=3), datetime.now(UTC)
    pages = [
        {"Uploads": [{"Key": "a", "UploadId": "1", "Initiated": long_ago}]},
        {},
        {"Uploads": [{"Key": "b", "UploadId": "2", "Initiated": today},
                     {"Key": "c", "UploadId": "3", "Initiated": long_ago}]},
    ]  # fmt: skip
    aborted: list[str] = []

    class Client:
        def get_paginator(self, name: str) -> Any:
            assert name == "list_multipart_uploads"
            return self

        def paginate(self, **_: Any) -> Any:
            return pages

        def abort_multipart_upload(self, **which: Any) -> None:
            aborted.append(which["Key"])

    real = setup.destination._client
    setup.destination._client = Client()  # type: ignore[assignment]
    try:
        assert setup.destination.abort_stale_uploads(timedelta(hours=24)) == 2
    finally:
        setup.destination._client = real
    assert aborted == ["a", "c"]


# == a restore that fails leaves a report (BK-16) ===================================================


@pytest.mark.parametrize("fault", [RuntimeError("what nobody thought of"), OSError(28, "disk full"),
                                   KeyboardInterrupt()], ids=["unexpected", "disk", "stopped"])  # fmt: skip
def test_a_restore_that_breaks_off_says_so_and_leaves_no_half_database(
    setup: Setup, db: DbSession, restored_db: str, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
    fault: BaseException,
) -> None:  # fmt: skip
    _marketplace(db)
    outcome = run_backup(setup.ctx)

    def breaks(*_: Any, **__: Any) -> None:
        raise fault

    monkeypatch.setattr(restore, "_restore_files", breaks)
    report = _restore(setup, str(outcome.backup_id), restored_db, _targets(setup.minio))
    assert not report.passed
    assert ("restore", False, type(fault).__name__) in report.checks
    assert ("the half-restored database was removed", True, restored_db) in report.checks
    assert "RESULT: FAILED" in report.text()


def test_a_database_that_was_only_half_made_is_removed_too(
    setup: Setup, db: DbSession, restored_db: str, tmp_path: Path  # noqa: F811
) -> None:  # fmt: skip
    _marketplace(db)
    outcome = run_backup(setup.ctx)
    script = tmp_path / "bootstrap.sh"
    script.write_text(f'#!/bin/bash\n"{BOOTSTRAP}" "$@"\nexit 1\n')
    script.chmod(0o755)
    report = restore.restore_set(
        destination=setup.reader, backup_id=str(outcome.backup_id), signers=setup.signers,
        keys=setup.ring, server=SUPERUSER, target_db=restored_db, confirm=restored_db, files=None,
        bootstrap_script=script, psql_command=setup.tools.psql,
        pg_restore_command=setup.tools.pg_restore,
    )  # fmt: skip
    assert not report.passed
    assert ("the half-restored database was removed", True, restored_db) in report.checks
    assert not database_exists(SUPERUSER, restored_db)


def test_a_check_of_a_set_that_breaks_off_says_so(
    setup: Setup, db: DbSession, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:  # fmt: skip
    _marketplace(db)
    outcome = run_backup(setup.ctx)

    def breaks(*_: Any, **__: Any) -> None:
        raise RuntimeError("what nobody thought of")

    monkeypatch.setattr(restore, "verify_blobs", breaks)
    report = verify_set(destination=setup.reader, backup_id=str(outcome.backup_id),
                        signers=setup.signers, keys=setup.ring, deep=True)  # fmt: skip
    assert ("the check ran to its end", False, "RuntimeError") in report.checks


def test_a_full_disk_leaves_the_earlier_report_whole(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = tmp_path / "report.json"
    assert cli._write_report(str(path), {"passed": False})

    def full(self: Path, text: str, **_: Any) -> int:
        self.write_bytes(text.encode()[:3])
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, "write_text", full)
    assert not cli._write_report(str(path), {"passed": True})
    assert json.loads(path.read_text()) == {"passed": False}
    assert list(tmp_path.iterdir()) == [path]


def test_the_report_of_a_restore_is_there_before_it_begins(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    config = cli.BackupConfig(env="local", destination_dir=tmp_path / "none")  # type: ignore[call-arg]
    monkeypatch.setattr(cli, "_config", lambda service: config)
    monkeypatch.setattr(cli, "_signers", lambda paths, config=None: [])
    monkeypatch.setattr(cli, "_keys", lambda paths: {})
    told: dict[int, Any] = {}
    monkeypatch.setattr(
        cli.signal, "signal", lambda number, handler: told.update({number: handler})
    )
    where = tmp_path / "restore-report-20261201T000000Z-0a1b2c3d.json"
    seen: list[dict[str, Any]] = []

    def begun(**_: Any) -> Any:
        seen.append(json.loads(where.read_text()))  # as a machine that stops now leaves it
        report = restore.Report("x")
        report.check("restore", False, "RuntimeError")
        return report

    monkeypatch.setattr(cli, "restore_set", begun)
    code = cli.main(["restore", "--set", "20261201T000000Z-0a1b2c3d", "--target-db", "t",
                     "--confirm-target", "t", "--recovery-key", "k", "--signer", "s",
                     "--no-files"])  # fmt: skip
    assert code == cli.EXIT_FAILED
    assert seen[0]["passed"] is False
    assert "has not ended" in seen[0]["checks"][0]["detail"]
    assert json.loads(where.read_text())["checks"][0]["detail"] == "RuntimeError"
    # Told to stop by the system: as Ctrl-C, so that what it began is cleaned up.
    with pytest.raises(KeyboardInterrupt):
        told[signal.SIGTERM](signal.SIGTERM, None)

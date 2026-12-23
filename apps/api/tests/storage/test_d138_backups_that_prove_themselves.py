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
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session as DbSession

from markx.backup import __main__ as cli
from markx.backup import crypto, manifest, restore, runner, weekly
from markx.backup.contents import compare_files, compare_tables
from markx.backup.destination import DestinationUnavailable, LocalDestination, S3Destination
from markx.backup.drill import manifest_with_details, run_drill
from markx.backup.references import KINDS
from markx.backup.restore import verify_set
from markx.backup.retention import prune
from markx.backup.runner import MIN_BLOB_LINES, real_blobs, run_backup
from markx.backup.weekly import run_weekly_check
from markx.core.storage import get_private_storage, get_public_storage, make_s3_client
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


def _everything() -> None:
    """What `scripts/one_of_everything.py` does, in the tests' own database."""
    with SUPERUSER.connect(DATABASE) as conn:
        conn.execute("set session_replication_role = replica")
        one_of_everything.fill_tables(conn)
        made = one_of_everything.files(conn, get_private_storage(), get_public_storage())
        conn.commit()
    assert set(made) == set(KINDS)
    assert min(made.values()) >= 1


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
    setup: Setup, db: DbSession, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:  # fmt: skip
    _marketplace(db)
    _everything()
    contents = _drill(setup, monkeypatch)
    assert [name for name, (ok, _) in contents.items() if not ok] == []
    assert contents["an example of every kind of file"][1] == f"{len(KINDS)} kinds"

    # A new table without an example; a column that names a kind of file nobody added;
    # a file of such a kind. Each makes the rehearsal fail, and says where to look.
    get_private_storage().put("invoices/2026/one", one_of_everything._picture("PNG", 1),
                              "image/png")  # fmt: skip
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
    setup: Setup, db: DbSession, restored_db: str  # noqa: F811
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
    assert set(real_blobs(setup.keys.signing, backup_id, lines)) == blobs
    # With the recovery key all of it is there again, as before.
    assert outcome.manifest["database"]["row_counts"]["seller_documents"] == 8
    report = verify_set(destination=setup.reader, backup_id=backup_id, signers=setup.signers,
                        keys=setup.ring, deep=True)  # fmt: skip
    assert report.passed, report.text()
    details = json.loads(report.facts["set_details"])
    assert details["database"]["row_counts"] == outcome.manifest["database"]["row_counts"]
    # A size stays hidden however it grows: a list is as long as the next power of two.
    many = [f"{n:064x}" for n in range(1500)]
    assert runner.blob_list(setup.ctx, backup_id, many).count("\n") == 2048


def test_the_details_of_another_set_are_refused_and_so_is_a_drill_without_them(
    setup: Setup, db: DbSession  # noqa: F811
) -> None:  # fmt: skip
    _marketplace(db)
    first, second = run_backup(setup.ctx), run_backup(setup.ctx)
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
        patch.setattr(runner, "blob_list", lambda ctx, backup_id, blobs: "".join(
            f"{blob}\n" for blob in blobs))  # fmt: skip
        yield


def test_a_set_from_before_is_checked_brought_back_and_kept_as_before(
    setup: Setup, db: DbSession, restored_db: str, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:  # fmt: skip
    _marketplace(db)
    with _as_before(monkeypatch):
        old = str(run_backup(setup.ctx).backup_id)
    body = restore.read_manifest(setup.reader, old, setup.signers)
    assert "details" not in body
    assert body["database"]["row_counts"]["seller_documents"] == 8
    new = str(run_backup(setup.ctx).backup_id)
    report = _restore(setup, old, restored_db, _targets(setup.minio))
    assert report.passed, report.text()
    # The weekly check reads both, and retention still knows what both need.
    record = run_weekly_check(setup.ctx)
    assert (record.status, [s["backup_id"] for s in record.details["sets"]]) == (
        "succeeded", [new, old],
    )  # fmt: skip
    later = datetime.now(UTC) + timedelta(days=400)
    plan = prune(setup.retention, setup.signers, now=later, retention_days=30, min_sets=2,
                 grace=timedelta(hours=48), execute=False)  # fmt: skip
    assert (plan.keep, plan.delete_sets, plan.delete_blobs) == ([new, old], [], [])


# == the weekly check (BK-11) ====================================================================


def _altered(s: Setup, key: str) -> None:
    client = make_s3_client(s.minio)
    client.put_object(Bucket=s.bucket, Key=f"markx/test/{key}", Body=b"these are other bytes")
    client.close()


def test_once_a_week_two_whole_sets_are_read_and_a_changed_byte_is_found(
    setup: Setup, db: DbSession  # noqa: F811
) -> None:  # fmt: skip
    _marketplace(db)
    sets = [str(run_backup(setup.ctx).backup_id) for _ in range(3)]
    now = datetime.now(UTC)
    assert weekly.due(setup.ctx, now)
    record = run_weekly_check(setup.ctx)
    assert (record.status, record.verified) == ("succeeded", True)
    first = record.details["sets"]
    assert [s["backup_id"] for s in first] == [sets[2], sets[0]]
    blobs = sum(1 for _ in setup.reader.list("objects/"))
    assert [(s["pieces"], s["blobs"]) for s in first] == [(4, blobs), (4, blobs)]
    (row,) = _runs(db, "verify")
    assert (row.status, row.verified, row.backup_id) == ("succeeded", True, sets[2])
    # Not again for a week; then the older set that waited longest.
    assert not weekly.due(setup.ctx, now + timedelta(days=6))
    assert weekly.due(setup.ctx, now + timedelta(days=7))
    assert [s["backup_id"] for s in run_weekly_check(setup.ctx).details["sets"]] == [
        sets[2], sets[1],
    ]  # fmt: skip

    # A set and a file go bad where they lie.
    blob = next(iter(setup.reader.list("objects/"))).key
    for key in (blob, f"sets/{sets[0]}/database.dump.mxb"):
        _altered(setup, key)
    record = run_weekly_check(setup.ctx)
    assert (record.status, record.verified, record.error_code) == (
        "failed", False, "a_set_is_damaged",
    )  # fmt: skip
    problems = {s["backup_id"]: s["problems"] for s in record.details["sets"]}
    named = f"blob {blob.rsplit('/', 1)[-1][:16]}: altered"
    assert problems == {sets[2]: [named], sets[0]: ["database.dump.mxb: altered", named]}
    # A failure is tried again the next night, not the next week.
    assert weekly.due(setup.ctx, now + timedelta(days=8))
    client = make_s3_client(setup.minio)
    client.delete_object(Bucket=setup.bucket, Key=f"markx/test/{blob}")
    client.delete_object(Bucket=setup.bucket, Key=f"markx/test/sets/{sets[0]}/blobs.txt")
    client.close()
    problems = {s["backup_id"]: s["problems"] for s in run_weekly_check(setup.ctx).details["sets"]}
    assert problems[sets[2]] == [named.replace("altered", "missing")]
    assert problems[sets[0]] == ["database.dump.mxb: altered", "blobs.txt: missing"]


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

    def silent(*_: Any, **__: Any) -> Any:
        raise DestinationUnavailable("unreachable")

    with monkeypatch.context() as patch:
        patch.setattr(S3Destination, "reader", silent)
        assert run_weekly_check(setup.ctx).error_code == "destination:unreachable"
    assert [run.status for run in _runs(db, "verify")] == [
        "failed", "succeeded", "succeeded", "incomplete", "skipped", "failed",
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

    def unreachable(*_: Any) -> bool:
        raise DestinationUnavailable("timeout")

    monkeypatch.setattr(S3Destination, "anonymous_can_read", unreachable)
    assert found() == "unknown: timeout"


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


def test_the_report_of_a_restore_is_there_before_it_begins(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    config = cli.BackupConfig(env="local", destination_dir=tmp_path / "none")  # type: ignore[call-arg]
    monkeypatch.setattr(cli, "_config", lambda service: config)
    monkeypatch.setattr(cli, "_signers", lambda paths, config=None: [])
    monkeypatch.setattr(cli, "_keys", lambda paths: {})
    monkeypatch.setattr(cli.signal, "signal", lambda *_: None)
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

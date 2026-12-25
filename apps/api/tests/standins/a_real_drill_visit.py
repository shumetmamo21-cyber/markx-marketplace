"""Step 4 of the visit to Google Cloud (D-152), with everything real but Google.

    uv run python -m tests.standins.a_real_drill_visit

A real backup set of the database at PGHOST goes into the stand-in for Google
Cloud Storage (`gcs.py`), as the server's account, which may only add and
read. Then `infra/production/google_visit.py` runs its fourth step as the
founder would: it fetches the code, starts the throwaway PostgreSQL without a
network, runs the real drill through its reading-only address, with a founder's
account that could write and delete, and has the real `record-drill` enter the
result in the database. Nothing in the store may have changed, and nothing may be
left on this machine.

For CI and a laptop, with the settings of CI's drill (.github/workflows/ci.yml):
PGHOST and the like, MARKX_BACKUP_SOURCE_*, MARKX_BACKUP_DATABASE and the three
MARKX_BACKUP_PG_*_COMMAND.
"""

# ruff: noqa: T201  (a program of its own, which says what it found)

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import psycopg

from tests.standins.gcs import ADD, READ, READ_WRITE, GCSStandIn
from tests.standins.google_visit import BACKUPS, GoogleAndTheServer

ROOT = Path(__file__).resolve().parents[4]
API = ROOT / "apps/api"


def _module(env: dict[str, str], *words: str) -> str:
    done = subprocess.run([sys.executable, "-m", "markx.backup", *words], cwd=API, env=env,
                          capture_output=True, text=True, check=False)  # fmt: skip
    print(done.stdout[-3000:], done.stderr[-3000:], sep="\n", flush=True)
    if done.returncode != 0:
        raise SystemExit(f"markx.backup {words[0]} failed")
    return done.stdout


class RealDrill(GoogleAndTheServer):
    """The stand-in, but the drill, Docker and the database are the real ones."""

    server_env: dict[str, str]
    founders_token: str

    def _gcloud(self, name: str, words: list[str], flags: dict[str, str], stdin: str) -> str:
        if name == "auth print-access-token":
            return self.founders_token + "\n"
        return super()._gcloud(name, words, flags, stdin)

    def _programs(self, program: str, argv: list[str]) -> tuple[int, str]:
        assert program == "docker"
        assert "record-drill" in argv
        report = argv[argv.index("-v") + 1].split(":")[0]
        return 0, _module(self.server_env, "record-drill", "--report", report)


def _in_the_store(store: GCSStandIn) -> dict[str, list[int]]:
    return {n: [g.generation for g in made] for n, made in store.buckets[BACKUPS].objects.items()}


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="mxv-") as name:
        return _rehearse(Path(name))


def _rehearse(work: Path) -> int:
    store = GCSStandIn()
    store.add_bucket(BACKUPS, permissions=ADD | READ, retention_days=44)
    store.buckets[BACKUPS].permissions["founder"] = set(READ_WRITE)
    store.start()
    server_env = {
        **{k: v for k, v in os.environ.items() if not k.startswith("MARKX_BACKUP_DESTINATION")}, "MARKX_BACKUP_DESTINATION": "gcs", "MARKX_BACKUP_DESTINATION_BUCKET": BACKUPS,
        "MARKX_BACKUP_DESTINATION_PREFIX": "markx/production",
        "MARKX_BACKUP_DESTINATION_ENDPOINT_URL": store.base_url,
        "MARKX_GCS_METADATA_URL": store.base_url, "MARKX_BACKUP_WORK_DIR": str(work / "backup"),
        "MARKX_BACKUP_PUBLIC_KEY_FILE": str(work / "keys/backup-public.key"),
        "MARKX_BACKUP_SIGNING_KEY_FILE": str(work / "keys/signing.key"),
        "NO_PROXY": "*", "no_proxy": "*",
    }  # fmt: skip
    _module(server_env, "keygen", "--out", str(work / "keys"))
    _module(server_env, "run")
    before = _in_the_store(store)

    world = RealDrill(work / "world", sys.executable)
    world.server_env, world.founders_token = server_env, store.token_for("founder")
    key, public, signer = (
        (work / "keys" / n).read_text().strip()
        for n in ("recovery.key", "backup-public.key", "signer-public.key")
    )
    world.make_the_server(recovery_key=key, public_key=public, signer=signer)
    for pretence in ("docker", "uv"):  # here: the real ones
        (world.bin / pretence).unlink()
    # The server runs this checkout's commit.
    commit = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], check=True,
                            capture_output=True, text=True).stdout.strip()  # fmt: skip
    code = world.server_root / "opt/markx"
    subprocess.run(
        ["git", "-C", str(code), "fetch", "-q", "--depth", "1", str(ROOT), commit], check=True
    )
    log = world.server_root / "etc/markx/releases.log"
    log.write_text(f"2026-12-24T10:11:12Z deploy {commit[:12]}\n")

    home = work / "home"
    (home / "tmp").mkdir(parents=True)
    env: dict[str, Any] = {
        **{k: v for k, v in os.environ.items() if not k.startswith(("MARKX_", "PG"))},
        "PATH": f"{world.bin}:{os.environ['PATH']}", "HOME": str(home), "TMPDIR": str(home / "tmp"),
        "MARKX_VISIT_TEST": "1", "MARKX_VISIT_TEST_STORAGE": store.base_url,
        "MARKX_VISIT_TEST_REPOSITORY": str(ROOT),
        "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost",
    }  # fmt: skip
    done = subprocess.run(
        [sys.executable, str(ROOT / "infra/production/google_visit.py")],
        input="n\nn\nn\ny\nn\n\n", env=env, capture_output=True, text=True, check=False,
    )  # fmt: skip
    print(done.stdout, done.stderr, sep="\n", flush=True)
    world.stop()
    store.stop()

    with psycopg.connect(dbname=os.environ.get("MARKX_BACKUP_DATABASE", "markx")) as conn:
        entered = conn.execute(
            "select status, verified, details ->> 'offsite_report' from backup_runs "
            "where kind = 'drill' order by finished_at desc limit 1"
        ).fetchone()
    left = subprocess.run(["docker", "ps", "-aq", "--filter", "label=markx.recovery"], check=True,
                          capture_output=True, text=True).stdout.split()  # fmt: skip
    proofs = {
        "the visit says PASSED": "PASSED: backup " in done.stdout and done.returncode == 0,
        "no line for the architect": "MARKX-VISIT" not in done.stdout,
        "the result is entered in the database": entered == ("succeeded", True, "true"),
        "nothing in the store was added, changed or deleted": _in_the_store(store) == before,
        "the key is not on the screen": key.split(":")[1] not in done.stdout + done.stderr,
        "no container is left": not left,
        "no file is left": list((home / "tmp").iterdir()) == []
        and not list(Path("/dev/shm").glob("markx-key-*")),  # noqa: S108
    }
    for what, holds in proofs.items():
        print(f"{'ok   ' if holds else 'FAIL '} {what}")
    return 0 if all(proofs.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())

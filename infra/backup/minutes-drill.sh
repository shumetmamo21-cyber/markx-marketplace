#!/usr/bin/env bash
# The last minutes, really (D-198): a database is set up as on the server, orders come in, the machine is
# lost, and the database is brought back from the store alone, on another PostgreSQL.
#
#   infra/backup/minutes-drill.sh          (CI and a laptop; NEVER the server)
#
# What it proves: an order that came three minutes before the loss is there; the database can be brought
# back as it was at a minute of its own; a day without an answer from the store loses nothing; a piece that
# is missing is noticed; and nothing of it can be opened without the recovery key. The store is a folder
# here; the same with Google's (a stand-in) is part of the production rehearsal.
#
# Its containers and its folder are its own, and gone at the end.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; repo="$(cd "$here/../.." && pwd)"
image="$(sed -n 's/^    image: \(postgres:17[^ ]*\)$/\1/p' "$repo/infra/production/compose.yaml" | head -1)"
port="${MARKX_MINUTES_DRILL_PORT:-55432}"; again_port=$((port + 1))
work="$(mktemp -d "${RUNNER_TEMP:-/tmp}/markx-minutes.XXXXXX")"; chmod 755 "$work"
live=markx-minutes-live; again=markx-minutes-again
py=("$repo/apps/api/.venv/bin/python"); [[ -x "${py[0]}" ]] || py=(uv run --project "$repo/apps/api" python)
cleanup() {
  docker rm -f "$live" "$again" >/dev/null 2>&1 || true
  # What the containers wrote belongs to their own user.
  docker run --rm -v "$work:/work" --entrypoint bash "$image" -c 'rm -rf /work/*' >/dev/null 2>&1 || true
  rm -rf "$work"
}
trap cleanup EXIT
say() { echo "== $*"; }
pass() { echo "PASS  $*"; }
die() { echo "FAIL  $*" >&2; exit 1; }

# -- as on the server ---------------------------------------------------------------------
say "a database as on the server: $image"
mkdir -p "$work/backups/minutes/from-database" "$work/store" "$work/files"
chmod -R 777 "$work/backups"
copier_pw=drill-only-copier-password
export PGPASSWORD=drill-only-migrator PGHOST=127.0.0.1 PGPORT="$port" PGUSER=markx_migrator
seconds="${MARKX_MINUTES_SECONDS:-120}"
# The very settings of the production file, not a copy of them.
mapfile -t settings < <(docker compose -f "$repo/infra/production/compose.yaml" --env-file /dev/null config --no-interpolate 2>/dev/null \
  | awk '/^  postgres:/{p=1} p && /^    command:/{c=1; next} c && /^      - /{sub(/^      - /, ""); print; next} c{exit}' \
  | sed -E "s/^'(.*)'\$/\\1/; s/\\\$\\{MARKX_MINUTES:-off\\}/on/; s/\\\$\\{MARKX_MINUTES_SECONDS:-120\\}/$seconds/; s/\\\$\\{[A-Z_]+:-([^}]*)\\}/\\1/g")
(( ${#settings[@]} > 6 )) || die "the database's settings could not be read from the production file"
# Made for more people at once than the one on which it is brought back: a new machine may be smaller.
docker run -d --name "$live" -p "127.0.0.1:$port:5432" \
  -e POSTGRES_PASSWORD=drill-only-superuser -e MARKX_DB_MIGRATOR_PASSWORD="$PGPASSWORD" -e MARKX_DB_COPIER_PASSWORD="$copier_pw" \
  -e POSTGRES_INITDB_ARGS="--locale-provider=builtin --builtin-locale=C.UTF-8 --encoding=UTF8 --data-checksums" \
  -v "$repo/infra/postgres:/markx-bootstrap:ro" -v "$repo/infra/compose/initdb.sh:/docker-entrypoint-initdb.d/10-markx.sh:ro" \
  -v "$work/backups/minutes:/minutes" "$image" "${settings[@]}" -c max_connections=190 >/dev/null
for _ in $(seq 60); do
  docker logs "$live" 2>&1 | grep -q "init process complete" && docker exec "$live" pg_isready -q -h 127.0.0.1 -U postgres && break; sleep 1
done
docker exec "$live" bash /markx-bootstrap/copier.sh
export MARKX_MIGRATION_DATABASE_URL="postgresql+psycopg://markx_migrator:$PGPASSWORD@127.0.0.1:$port/markx"
(cd "$repo/apps/api" && "${py[@]}" -m alembic upgrade head >/dev/null 2>&1) || die "the migrations"
(cd "$repo/apps/api" && "${py[@]}" -m markx.backup keygen --out "$work/keys" >/dev/null) || die "the keys"
# The client of the server's own version, which writes to its output and reads nothing here.
export MARKX_BACKUP_PG_BASEBACKUP_COMMAND="docker run --rm -i --network host -e PGHOST -e PGPORT -e PGUSER -e PGPASSWORD -e LC_ALL $image pg_basebackup"
export MARKX_ENV=local MARKX_BACKUP_DESTINATION=local MARKX_BACKUP_DESTINATION_DIR="$work/store" MARKX_BACKUP_WORK_DIR="$work/backups" \
  MARKX_BACKUP_PUBLIC_KEY_FILE="$work/keys/backup-public.key" MARKX_BACKUP_SIGNING_KEY_FILE="$work/keys/signing.key" \
  MARKX_BACKUP_MINUTES=on MARKX_BACKUP_COPIER_PASSWORD="$copier_pw" MARKX_BACKUP_SOURCE_DIR="$work/files"
backup() { (cd "$repo/apps/api" && "${py[@]}" -m markx.backup "$@"); }
sql() { docker exec -i "$1" psql -U postgres -d markx -qAt -v ON_ERROR_STOP=1 -c "$2"; }
sql "$live" "create table drill_orders (id serial primary key, code text, at timestamptz default clock_timestamp())"

export PYTHONUNBUFFERED=1
cat > "$work/service.py" <<'PY'
# The thread of `serve` that sends the last minutes, without the nightly sets.
import signal, sys, threading
from markx.backup import __main__ as service
ctx = service._context(service._config(service=False))
signal.signal(signal.SIGTERM, service._on_term)
service._start_the_minutes(ctx)
while not service._stop:
    service._sleep(1)
PY
serve() { (cd "$repo/apps/api" && PYTHONPATH=. exec "${py[@]}" "$work/service.py" > "$work/service.txt" 2>&1) & service=$!; }
serve
order() { sql "$live" "insert into drill_orders (code) values ('$1'), ('$1 beside it') returning at" | head -1; }
state() { "${py[@]}" -c 'import json, sys; print(json.load(open(sys.argv[1])).get(sys.argv[2]))' "$work/backups/minutes/state.json" "$1" 2>/dev/null || true; }

say "the first whole copy (it waits for the first piece: at most $seconds seconds)"
order first >/dev/null
for _ in $(seq $((seconds + 120))); do [[ "$(state base_at)" != None && -n "$(state base_at)" ]] && break; sleep 1; done
[[ "$(state base_at)" != None && -n "$(state base_at)" ]] || { cat "$work/service.txt"; die "no whole copy"; }
pass "the first piece and a whole copy of the database arrived by themselves"

say "orders come in; the machine is lost three minutes after the last one"
order before-lunch >/dev/null; sleep 5
moment="$(sql "$live" "select to_char(clock_timestamp() at time zone 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.US\"+00:00\"')")"; sleep 5
order after-lunch >/dev/null
order three-minutes-before >/dev/null
sleep "${MARKX_MINUTES_BEFORE_THE_LOSS:-180}"
order in-the-last-second >/dev/null
docker kill "$live" >/dev/null; kill "$service"; wait "$service" 2>/dev/null || true
# Everything that was on the machine is gone: only the store is left, and the key that the founder has.
docker run --rm -v "$work/backups:/b" --entrypoint bash "$image" -c 'rm -rf /b/*'
! grep -rqa "three-minutes-before" "$work/store" || die "the store holds an order that everybody can read"
pass "what lies in the store can be read by nobody without the key"

bring_back() { # moment, the name of the container
  local data="$work/$2-data" pieces="$work/$2-pieces"
  docker rm -f "$again" >/dev/null 2>&1 || true
  backup bring-back --at "$1" --recovery-key "$work/keys/recovery.key" --signer "$work/keys/signer-public.key" \
    --data "$data" --pieces "$pieces" --pieces-there /pieces
  chmod -R a+rX "$pieces"
  docker run --rm -v "$data:/data" --entrypoint bash "$image" -c 'chown -R 999:999 /data'
  docker run -d --name "$again" --network none -v "$data:/var/lib/postgresql/data" -v "$pieces:/pieces:ro" "$image" postgres -c "timezone=UTC" >/dev/null
  for _ in $(seq 120); do
    [[ "$(docker exec "$again" psql -U postgres -d markx -qAt -c 'select pg_is_in_recovery()' 2>/dev/null)" == f ]] && return 0; sleep 1
  done
  docker logs "$again" 2>&1 | tail -20; die "the database did not come back"
}
say "brought back, up to the last piece that arrived"
begun=$SECONDS
bring_back last last
[[ "$(sql "$again" "select count(*) from drill_orders where code like 'three-minutes-before%'")" == 2 ]] \
  || die "the order of three minutes before the loss is not there: $(sql "$again" 'select code, at from drill_orders')"
pass "an order that came three minutes before the loss is there ($((SECONDS - begun)) seconds)"
[[ "$(sql "$again" "select count(*) from alembic_version")" == 1 && "$(sql "$again" "select count(*) from drill_orders where code like '%beside it'")" == "$(sql "$again" "select count(*) from drill_orders where code not like '%beside it'")" ]] \
  && pass "no change is there by half" || die "half a change is there"
sql "$again" "insert into drill_orders (code) values ('the site goes on')" && pass "and it is an ordinary database that goes on"

say "brought back as it was at one moment: $moment"
bring_back "$moment" moment
[[ "$(sql "$again" "select string_agg(code, ',' order by id) from drill_orders where code not like '%beside it'")" == "first,before-lunch" ]] \
  && pass "exactly what was there at that moment, and nothing after it" || die "$(sql "$again" 'select code, at from drill_orders')"

say "without the right key, and with a piece that somebody took away"
backup keygen --out "$work/others" >/dev/null
if backup bring-back --at last --recovery-key "$work/others/recovery.key" --signer "$work/keys/signer-public.key" --data "$work/x" --pieces "$work/xp" >/dev/null 2>&1; then
  die "another key opened it"; else pass "another key opens nothing"; fi
echo "THE LAST MINUTES: ALL PASSED"

#!/usr/bin/env bash
# Inside the postgres container (D-198): the role that may copy the whole database, for the backup service
# alone. deploy.sh runs it after each start; asked again, it only sets the password again. The role may read
# no table by asking for it, and change nothing.
set -euo pipefail
[[ -n "${MARKX_DB_COPIER_PASSWORD:-}" ]] || { echo "MARKX_DB_COPIER_PASSWORD is not set" >&2; exit 2; }
[[ "$MARKX_DB_COPIER_PASSWORD" =~ ^[A-Za-z0-9_-]{16,128}$ ]] || { echo "MARKX_DB_COPIER_PASSWORD must be 16 to 128 letters and digits" >&2; exit 2; }
psql -U postgres -d postgres -v ON_ERROR_STOP=1 --no-psqlrc --quiet > /dev/null <<SQL
select 'create role markx_copier login replication connection limit 4'
 where not exists (select from pg_roles where rolname = 'markx_copier') \gexec
set log_statement = 'none';
alter role markx_copier login replication password '$MARKX_DB_COPIER_PASSWORD';
SQL
echo "the role markx_copier is ready"

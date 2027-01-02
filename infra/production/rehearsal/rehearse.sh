#!/usr/bin/env bash
# The local rehearsal of a production deployment (D-091).
#
#   sudo -E infra/production/rehearsal/rehearse.sh            (all of it: a laptop)
#   sudo -E infra/production/rehearsal/rehearse.sh --piece server|launch|gone   (CI, D-214)
#   MARKX_BUILD_CA=/path/ca.crt sudo -E .../rehearse.sh      (behind a TLS-inspecting proxy)
#
# It builds the production images and runs the PRODUCTION Compose file and
# deploy.sh on this machine, with throwaway settings made up for the run
# (random passwords, a self-signed certificate for markx.example.invalid,
# MinIO instead of buckets), then tests what a real server relies on:
#
#   configuration  the file is valid; deploy.sh refuses example values; the
#                  API, the worker and the web app refuse to start as
#                  "production" without real settings, naming them, never a
#                  value
#   deployment     deploy.sh deploy: build, preflight, backup, one-time
#                  migration, start, verify
#   isolation      only the proxy has ports; PostgreSQL and the web app have
#                  no way out; PostgreSQL is unreachable from the proxy and
#                  the web app
#   the proxy      HTTP to HTTPS, certificate challenges, unknown names
#                  refused, TLS 1.2 and 1.3 only, security headers once, the
#                  dev routes and the API description hidden, body limits,
#                  the edge rate limit, the visitor's real address reaching
#                  the API (also through the web server's own calls)
#   health         readiness through the proxy, the worker's heartbeat and
#                  its jobs
#   migrations     two migration runs at once both succeed; nothing changes
#   backups        the backup service makes a verified, signed set; a real
#                  server refuses a same-server destination; the recovery
#                  drill restores database and files and refuses tampering
#   alerts and    (D-105) the secrets copy made by deploy.sh holds no secret in
#   secrets copy   plain form and opens with the recovery key from the bucket;
#                  the test alert says nobody was told while alerts are off;
#                  the test email says that email is off, and what is missing
#                  (D-122);
#                  a paused container is found by the watch, which tries to
#                  alert; the recovery PostgreSQL's socket folder is private
#                  and a folder that is not its own is left alone
#   containers     (D-103) every outside image by digest; memory, CPU and
#                  process limits on every service; the user ids the images set
#   certificate    (D-103) a new certificate installed and served without a
#                  restart; a wrong one refused; renewal off by default and,
#                  switched on, renewed through certbot's deploy hook (a
#                  stand-in for certbot: no certificate authority is
#                  contacted); the renewal timer's units; the worker's watch
#                  alerts before expiry and stops when renewed
#   rollback       deploy.sh rollback to an earlier release, every service
#                  including the backup service, with MARKX_IMAGE_PREFIX set
#   failed update  (D-103) a release that fails its checks after the
#                  migration: back on the last working release; and when that
#                  release refuses the migrated database, a safe stop with
#                  instructions, then the documented way out
#   the setting    (D-103) MARKX_ALLOW_NEWER_SCHEMA left on: a rollback needs
#   left on        --accept-newer-schema as well; deploy refuses to start, and
#                  the new release refuses it wherever it is set; the
#                  reviewer's case (a database with a later change, the
#                  setting on, a failed update): the automatic return checks
#                  the old release with the setting forced off and refuses;
#                  then a roll forward, and the run ends with the setting off
#   front door     (D-145) other settings of nginx reach the front door with the next
#   settings       deployment, rollback or automatic return, and not before, also
#                  not when it is started again; the same settings leave it alone;
#                  settings that nginx refuses stop deploy.sh before anything
#                  changes; `status` says which it runs with
#   the builder's  (D-145) after a deployment the image builder's memory is cut, and
#   memory         the next build still finds what it needs
#   shutdown       every service stops on SIGTERM within its grace period
#   the launch     (D-111) infra/production/launch.sh, run twice as on
#                  markx-server, with stand-ins for Google (storage and the
#                  metadata server), Telegram and Let's Encrypt: the sslip.io
#                  address, Google with no key, the bot check off, a verified
#                  backup under the 44-day retention, the real certificate,
#                  the webhook; the second run makes and changes nothing, and
#                  neither prints a secret
#   email          (D-122) on that server, as docs/DEPLOYMENT.md says: the four
#                  settings written into api.env by hand, `deploy.sh
#                  email-test` to a stand-in mail server that takes mail only
#                  encrypted and signed in, and the launch run once more:
#                  the four lines are kept and the site offers links by email
#   the domain     (D-197) a name that leads nowhere yet and a certificate that
#                  does not come leave the site where it is; then it moves,
#                  each link of before leads to the same page, Telegram's
#                  messages arrive at both addresses, the launch keeps it
#                  there, and one word leads back
#   a bigger       (D-199) the launch on a machine twice as large gives each
#   machine        part more, and back on the small one as much as before
#   the machine    (D-198) somebody opens an account, three minutes later the
#   is gone        machine is gone with its disk and settings; from the backups'
#                  store and the founder's key alone everything comes back
#                  (rescue.sh), that account too
#   ready-made     (D-194) GitHub's own program says yes to an image that GitHub
#   images         really signed, for its commit, and no to everything else; then,
#                  with a registry on this machine and a stand-in for the
#                  signature: a launch whose images are ready builds nothing;
#                  images that are missing, that somebody changed, or that nobody
#                  gives out are built here; an earlier version comes back, from
#                  this machine and ready-made; nothing but the last three stays
#
# Everything is local: no account, domain, certificate authority or bucket
# is contacted. It removes its containers, networks, volumes and files at
# the end (it is the only place `down -v` is ever run, on its own project).
# Exit status 0 only when every check passed.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
prod="$(cd "$here/.." && pwd)"
repo="$(cd "$prod/../.." && pwd)"
# What the marketplace is called, from its one place (D-196).
brand="$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["latin"])' "$repo/brand/name.json")"
brand_am="$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["amharic"])' "$repo/brand/name.json")"
[[ $EUID -eq 0 ]] || { echo "run as root (sudo -E): it sets file owners as a server would" >&2; exit 2; }

work="$(mktemp -d "${RUNNER_TEMP:-/tmp}/markx-rehearsal.XXXXXX")"
chmod 755 "$work"
host="markx.example.invalid"
http_port=18080
https_port=18443

export MARKX_COMPOSE_ENV="$work/compose.env"
export MARKX_COMPOSE_OVERRIDE="$here/compose.rehearsal.yaml"
compose_files=(-f "$prod/compose.yaml" -f "$here/compose.rehearsal.yaml")
if [[ -n "${MARKX_BUILD_CA:-}" ]]; then
  MARKX_COMPOSE_OVERRIDE+=":$here/compose.build-ca.yaml"
  compose_files+=(-f "$here/compose.build-ca.yaml")
fi
# D-170: `rehearse.sh --crowd` deploys the same stack, held to the live server's memory and
# processor, and lets many people in at the same moment (crowd.sh). Nothing else is checked then.
crowd=""
# D-214: the rehearsal had grown to 34 of the 40 minutes that CI gives it. It runs in three pieces at the
# same time, each on a machine of its own: `server` is sections 2 to 10; `launch` is section 11 to 11b2;
# `gone` is 11c and 12, on a server that the same launch made. Without a piece all of it runs, one after
# another. What a piece checks it writes down ($MARKX_REHEARSAL_RECORD), and
# .github/scripts/rehearsal_pieces.py compares that with everything that this file checks.
pieces=(server launch gone)
piece=""
if [[ "${1:-}" == --piece ]]; then
  piece="${2:-}"
  printf '%s\n' "${pieces[@]}" | grep -qxF -- "$piece" || { echo "which piece? one of: ${pieces[*]}" >&2; exit 2; }
fi
runs_here() { # piece...: whether this run has that piece (a run without a piece has them all)
  local one; [[ -z "$piece" ]] && return 0
  for one in "$@"; do [[ "$one" == "$piece" ]] && return 0; done
  return 1
}
if [[ "${1:-}" == --crowd ]]; then
  crowd=1
  # While it is built and deployed it may use both processors; the crowd then finds it as the
  # live server is (like_e2_small.py), or with so many for good when MARKX_CROWD_CPUS says so.
  # D-199: MARKX_CROWD_MACHINE names another one of Google's: then each part has the share that the
  # launch gives it there (sizes.sh), and these processors.
  crowd_machine="${MARKX_CROWD_MACHINE:-e2-small}"
  case "$crowd_machine" in
    e2-small) crowd_memory=1990 ;; e2-medium) crowd_memory=3920 ;; e2-standard-2) crowd_memory=7950 ;;
    *) echo "this machine cannot be held here: $crowd_machine" >&2; exit 2 ;;
  esac
  crowd_like="${MARKX_CROWD_CPUS:+for good}"
  [[ "$crowd_machine" != e2-standard-2 ]] || crowd_like="for good"
  export MARKX_CROWD_CPUS="${MARKX_CROWD_CPUS:-2}"
  if [[ "$(docker info --format '{{.CgroupDriver}}')" == systemd ]]; then
    export MARKX_CROWD_CGROUP=markxcrowd.slice
    crowd_group=/sys/fs/cgroup/markxcrowd.slice
    systemctl set-property --runtime markxcrowd.slice "CPUQuota=$(awk "BEGIN{print $MARKX_CROWD_CPUS * 100}")%"
    systemctl start markxcrowd.slice
  else
    export MARKX_CROWD_CGROUP=/markxcrowd
    crowd_group=/sys/fs/cgroup/cpu/markxcrowd
    crowd_usage=/sys/fs/cgroup/cpuacct/markxcrowd/cpuacct.usage
    mkdir -p /sys/fs/cgroup/cpu/markxcrowd
    echo 100000 > /sys/fs/cgroup/cpu/markxcrowd/cpu.cfs_period_us
    awk "BEGIN{printf \"%d\", $MARKX_CROWD_CPUS * 100000}" > /sys/fs/cgroup/cpu/markxcrowd/cpu.cfs_quota_us
  fi
  MARKX_COMPOSE_OVERRIDE+=":$here/compose.crowd.yaml"
  compose_files+=(-f "$here/compose.crowd.yaml")
fi
export MARKX_DEPLOY_REHEARSAL=1
export MARKX_DEPENDENCY_SERVICES="postgres minio"
# D-145: nginx's settings come from a copy, which the checks below change.
export MARKX_PROXY_SOURCE_DIR="$work/nginx"
cp -R "$prod/nginx" "$MARKX_PROXY_SOURCE_DIR"
# D-103: the whole rehearsal names its images with a prefix of its own, so
# deploy, rollback and recovery prove they use MARKX_IMAGE_PREFIX.
prefix="markx-rehearsal"

compose() {
  docker compose "${compose_files[@]}" --env-file "$MARKX_COMPOSE_ENV" "$@"
}
# Images from somebody else's server: asked for again when it does not answer.
fetch() {
  "$repo/.github/scripts/try_again.sh" docker compose "${compose_files[@]}" --env-file "$MARKX_COMPOSE_ENV" \
    pull --quiet "$@"
}

passed=0
failed=0
record="${MARKX_REHEARSAL_RECORD:-/dev/null}"
note() { printf '%s\t%s\n' "$1" "$2" >> "$record"; }
[[ "$record" == /dev/null ]] || { mkdir -p "$(dirname "$record")"; : > "$record"; note piece "${piece:-all}"; }
section() { echo "== $*"; note section "$*"; }
pass() { echo "PASS  $*"; passed=$((passed + 1)); note PASS "${*//[$'\t\n']/ }"; }
fail() { echo "FAIL  $*"; failed=$((failed + 1)); note FAIL "${*//[$'\t\n']/ }"; }
check() { # description, command...
  local what="$1"; shift
  if "$@" >/dev/null 2>&1; then pass "$what"; else fail "$what"; fi
}
refuse() { # description, command... (must fail)
  local what="$1"; shift
  if "$@" >/dev/null 2>&1; then fail "$what"; else pass "$what"; fi
}

cleanup() {
  local status=$?
  if [[ -n "$crowd" && -n "${MARKX_CROWD_STAY:-}" ]]; then
    echo "the stack stays up (MARKX_CROWD_STAY); its settings are in $work"
    return
  fi
  if [[ $status -ne 0 || $failed -ne 0 ]]; then
    echo "---- container states and the last log lines, for the failure above"
    compose ps -a 2>/dev/null || true
    compose logs --tail 40 2>/dev/null | grep -v -E 'PASSWORD|SECRET' || true
  fi
  export MARKX_RELEASE=rehearsal-1
  compose --profile migrate down -v --remove-orphans >/dev/null 2>&1 || true
  # D-111: the launch's stand-ins, their network and the images it built.
  docker rm -f markx-rehearsal-google markx-rehearsal-telegram markx-rehearsal-mail markx-rehearsal-registry >/dev/null 2>&1 || true
  docker network rm markx-rehearsal-standins >/dev/null 2>&1 || true
  docker image ls --format '{{.Repository}}:{{.Tag}}' "$prefix/*" 2>/dev/null \
    | grep -v ':rehearsal-' | xargs -r docker image rm -f >/dev/null 2>&1 || true
  local r i
  for r in 1 2 3 4 5 6 7; do
    for i in api web backup; do docker image rm -f "$prefix/$i:rehearsal-$r" >/dev/null 2>&1 || true; done
  done
  rm -rf "$work"
}
trap cleanup EXIT

# What the image builder remembers of earlier builds, in bytes (D-145), beside what an
# image has as well: that takes no room of its own and is not pruned.
builder_memory() {
  docker system df --format '{{.Type}}|{{.Reclaimable}}' | sed -n 's/^Build Cache|//p' \
    | awk '{ n = $1 + 0; u = $1; gsub(/[0-9.]/, "", u); f["B"] = 1; f["kB"] = 1e3; f["MB"] = 1e6; f["GB"] = 1e9; printf "%.0f\n", n * f[u] }'
}

random() { head -c 32 /dev/urandom | base64 | tr -d '/+=' | cut -c1-32; }

# -- 1. throwaway settings, laid out as on a server -------------------------------

config="$work/etc"; tls="$config/tls"; acme="$work/acme"; backups="$work/backups"
mkdir -p "$config" "$tls" "$acme/.well-known/acme-challenge" "$backups"
superuser_pw="rehearsal-$(random)"; migrator_pw="rehearsal-$(random)"
app_pw="rehearsal-$(random)"; readonly_pw="rehearsal-$(random)"
secret_key="rehearsal-$(random)$(random)"
# D-105: a real server has its own encryption key (the secrets copy refuses
# an api.env without one); a random Fernet key for this run.
encryption_key="$(head -c 32 /dev/urandom | base64 | tr '+/' '-_')"

cat > "$MARKX_COMPOSE_ENV" <<EOF
MARKX_ENV=local
MARKX_CONFIG_DIR=$config
MARKX_SITE_HOSTNAME=$host
MARKX_PUBLIC_ORIGIN=https://$host
MARKX_MEDIA_ORIGIN=https://media.$host
MARKX_HSTS_MAX_AGE=31536000
MARKX_TLS_DIR=$tls
MARKX_ACME_DIR=$acme
MARKX_BACKUP_HOST_DIR=$backups
MARKX_PUBLIC_BIND=127.0.0.1
MARKX_HTTP_PORT=$http_port
MARKX_HTTPS_PORT=$https_port
MARKX_API_WORKERS=1
MARKX_IMAGE_PREFIX=$prefix
MARKX_TLS_RENEWAL=none
EOF
if [[ -n "$crowd" ]]; then
  # What the launch gives each part on that machine (sizes.sh, D-199). No service may have more than
  # all of them together.
  sed -i '/^MARKX_API_WORKERS=/d' "$MARKX_COMPOSE_ENV"
  # shellcheck source=infra/production/sizes.sh
  source "$prod/sizes.sh"
  sizes_for "$crowd_memory" 2 \
    | awk -F= -v all="$MARKX_CROWD_CPUS" '/_CPUS=/ { print $1 "=" ($2 + 0 < all + 0 ? $2 : all); next } { print }' >> "$MARKX_COMPOSE_ENV"
  # Another way to share it out, for measuring: "KEY=VALUE KEY=VALUE".
  for s in ${MARKX_CROWD_SIZES:-}; do
    sed -i "/^${s%%=*}=/d" "$MARKX_COMPOSE_ENV"; echo "$s" >> "$MARKX_COMPOSE_ENV"
  done
fi
cat > "$config/api.env" <<EOF
MARKX_DATABASE_URL=postgresql+psycopg://markx_app:$app_pw@postgres:5432/markx
MARKX_MIGRATION_DATABASE_URL=postgresql+psycopg://markx_migrator@postgres:5432/markx
MARKX_SECRET_KEY=$secret_key
MARKX_ENCRYPTION_KEY=$encryption_key
MARKX_PUBLIC_ORIGIN=https://$host
MARKX_COOKIE_SECURE=true
MARKX_LOG_LEVEL=INFO
MARKX_FILE_STORAGE_PROVIDER=minio
MARKX_STORAGE_ENDPOINT_URL=http://minio:9000
MARKX_STORAGE_ACCESS_KEY_ID=markx-dev-only
MARKX_STORAGE_SECRET_ACCESS_KEY=markx-minio-dev-only-password
MARKX_STORAGE_PRIVATE_BUCKET=markx-private
MARKX_STORAGE_PUBLIC_BUCKET=markx-public
EOF
echo "MARKX_MIGRATION_DATABASE_URL=postgresql+psycopg://markx_migrator:$migrator_pw@postgres:5432/markx" > "$config/migrate.env"
cat > "$config/postgres.env" <<EOF
POSTGRES_PASSWORD=$superuser_pw
MARKX_DB_MIGRATOR_PASSWORD=$migrator_pw
MARKX_DB_APP_PASSWORD=$app_pw
MARKX_DB_READONLY_PASSWORD=$readonly_pw
MARKX_DB_COPIER_PASSWORD=$readonly_pw-copier
EOF
# No site key: the production start-up check below must name it.
echo "MARKX_TURNSTILE_SITE_KEY=" > "$config/web.env"
# The backup service (D-094) writes to a MinIO bucket of its own here; a
# real server refuses MinIO (checked below) and needs s3 or r2.
cat > "$config/backup.env" <<EOF
PGPASSWORD=$migrator_pw
MARKX_BACKUP_COPIER_PASSWORD=$readonly_pw-copier
MARKX_BACKUP_DESTINATION=minio
MARKX_BACKUP_DESTINATION_ENDPOINT_URL=http://minio:9000
MARKX_BACKUP_DESTINATION_BUCKET=markx-backups
MARKX_BACKUP_DESTINATION_PREFIX=markx/rehearsal
MARKX_BACKUP_DESTINATION_ACCESS_KEY_ID=markx-dev-only
MARKX_BACKUP_DESTINATION_SECRET_ACCESS_KEY=markx-minio-dev-only-password
MARKX_BACKUP_SOURCE_PROVIDER=minio
MARKX_BACKUP_SOURCE_ENDPOINT_URL=http://minio:9000
MARKX_BACKUP_SOURCE_PRIVATE_BUCKET=markx-private
MARKX_BACKUP_SOURCE_PUBLIC_BUCKET=markx-public
MARKX_BACKUP_SOURCE_ACCESS_KEY_ID=markx-dev-only
MARKX_BACKUP_SOURCE_SECRET_ACCESS_KEY=markx-minio-dev-only-password
MARKX_BACKUP_HOUR_UTC=23
MARKX_BACKUP_RETENTION_DAYS=7
MARKX_BACKUP_RETENTION_MIN_SETS=3
EOF
chmod 600 "$config"/*.env
# The backup keys, made with openssl in the format `python -m markx.backup
# keygen` writes (the image is not built yet). The RECOVERY key stays out of
# the server's configuration folder, as on a real server.
raw_keypair() { # algorithm, private label, public label, private file, public file
  openssl genpkey -algorithm "$1" -outform DER -out "$work/key.der" 2>/dev/null
  printf '%s:%s\n' "$2" "$(tail -c 32 "$work/key.der" | base64 -w0)" > "$4"
  printf '%s:%s\n' "$3" "$(openssl pkey -inform DER -in "$work/key.der" -pubout -outform DER | tail -c 32 | base64 -w0)" > "$5"
  rm -f "$work/key.der"
}
raw_keypair X25519 MARKX-BACKUP-RECOVERY-KEY-1 MARKX-BACKUP-PUBLIC-KEY-1 "$work/recovery.key" "$config/backup-public.key"
raw_keypair ED25519 MARKX-BACKUP-SIGNING-KEY-1 MARKX-BACKUP-SIGNER-1 "$config/backup-signing.key" "$work/signer-public.key"
chown 999:999 "$config/backup-signing.key"; chmod 400 "$config/backup-signing.key"
chmod 644 "$config/backup-public.key"
# Only the drill below reads these, mounted into a one-off container.
chown 999:999 "$work/recovery.key" "$work/signer-public.key"; chmod 600 "$work/recovery.key"
chown 999:999 "$backups"; chmod 700 "$backups"
openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=$host" \
  -addext "subjectAltName=DNS:$host" -keyout "$tls/privkey.pem" -out "$tls/fullchain.pem" 2>/dev/null
chown 101:101 "$tls/privkey.pem"; chmod 400 "$tls/privkey.pem"; chmod 644 "$tls/fullchain.pem"
echo "rehearsal-token-content" > "$acme/.well-known/acme-challenge/rehearsal-token"
chmod -R a+rX "$acme"

secrets_of_this_run=("$superuser_pw" "$migrator_pw" "$app_pw" "$readonly_pw" "$secret_key" "$encryption_key")
leaks_none() { # file: none of this run's secrets appears in it
  local s; for s in "${secrets_of_this_run[@]}"; do ! grep -qF -- "$s" "$1" || return 1; done
}

if runs_here server; then
# -- 2. configuration -------------------------------------------------------------

section "configuration"
examples="$work/examples"; mkdir -p "$examples"
for f in "$prod"/env/*.env.example; do cp "$f" "$examples/$(basename "$f" .example)"; done
sed -i "s|^MARKX_CONFIG_DIR=.*|MARKX_CONFIG_DIR=$examples|" "$examples/compose.env"
check "the production Compose file is valid with the example settings" \
  env MARKX_RELEASE=check docker compose -f "$prod/compose.yaml" --env-file "$examples/compose.env" config --quiet
refuse "deploy.sh check refuses the example settings (placeholders, owners, no certificate)" \
  env -u MARKX_DEPLOY_REHEARSAL MARKX_COMPOSE_ENV="$examples/compose.env" "$prod/deploy.sh" check
check "deploy.sh refuses a stage other than staging or production" \
  bash -c "sed 's/^MARKX_ENV=.*/MARKX_ENV=prod/' '$examples/compose.env' > '$work/bad.env'; ! MARKX_COMPOSE_ENV='$work/bad.env' '$prod/deploy.sh' check"
check "deploy.sh check passes for the rehearsal's server layout" "$prod/deploy.sh" check
cp "$work/recovery.key" "$config/stray-recovery.key"
refuse "deploy.sh check refuses a backup RECOVERY key on the server" "$prod/deploy.sh" check
rm -f "$config/stray-recovery.key"

export MARKX_RELEASE=rehearsal-1
section "build (this takes a few minutes)"
build_began=$SECONDS
compose build api web backup
build_took=$((SECONDS - build_began))

fetch postgres minio proxy
# What deploy.sh puts there before it starts the database (D-198).
install -d -m 755 "$config/database"; install -m 755 "$prod"/../postgres/{archive.sh,alive.sh,pg_hba.conf} "$config/database/"
compose up -d --wait postgres
compose run --rm --no-deps -T -e MARKX_ENV=production api python -c "import markx.main" > "$work/api-refusal.txt" 2>&1 || true
if grep -q "MARKX_SMS_PROVIDER must be a real SMS provider" "$work/api-refusal.txt" \
  && grep -q "MARKX_FILE_STORAGE_PROVIDER must be real object storage" "$work/api-refusal.txt" \
  && grep -q "MARKX_BOT_CHECK_PROVIDER must be a real bot check" "$work/api-refusal.txt" \
  && leaks_none "$work/api-refusal.txt"; then
  pass "the API refuses to start as production with development settings, naming them, no value"
else
  fail "the API refuses to start as production with development settings"; cat "$work/api-refusal.txt"
fi
compose run --rm --no-deps -T -e MARKX_ENV=production worker > "$work/worker-refusal.txt" 2>&1 && worker_status=0 || worker_status=$?
if [[ $worker_status -ne 0 ]] && grep -q "MARKX_SMS_PROVIDER" "$work/worker-refusal.txt" && leaks_none "$work/worker-refusal.txt"; then
  pass "the worker refuses to start as production with development settings"
else
  fail "the worker refuses to start as production"; cat "$work/worker-refusal.txt"
fi
compose run --rm --no-deps -T -e MARKX_ENV=production api python -m markx.ops.preflight --config-only > "$work/preflight.txt" 2>&1 && pre_status=0 || pre_status=$?
if [[ $pre_status -eq 2 ]] && grep -q "configuration: REFUSED" "$work/preflight.txt" && leaks_none "$work/preflight.txt"; then
  pass "preflight refuses the production configuration with exit 2, no value"
else
  fail "preflight refuses the production configuration"; cat "$work/preflight.txt"
fi
compose run --rm --no-deps -T -e MARKX_ENV=production backup python -m markx.backup run > "$work/backup-refusal.txt" 2>&1 && backup_status=0 || backup_status=$?
if [[ $backup_status -eq 2 ]] && grep -q "must be off-server object storage" "$work/backup-refusal.txt" \
  && ! grep -q "markx-minio-dev-only-password" "$work/backup-refusal.txt" && leaks_none "$work/backup-refusal.txt"; then
  pass "the backup service refuses, as production, a backup that is not off-server (exit 2, no value)"
else
  fail "the backup service refuses a same-server backup as production"; cat "$work/backup-refusal.txt"
fi
compose run --rm --no-deps -T -e MARKX_ENV=production web > "$work/web-refusal.txt" 2>&1 && web_status=0 || web_status=$?
if [[ $web_status -eq 2 ]] && grep -q "MARKX_TURNSTILE_SITE_KEY must be set" "$work/web-refusal.txt"; then
  pass "the web app refuses to start as production without its site key (exit 2)"
else
  fail "the web app refuses to start as production"; cat "$work/web-refusal.txt"
fi

# -- 3. deployment ----------------------------------------------------------------

# MinIO reports healthy a moment before it has made its two buckets; a real
# provider's buckets exist before any deploy.
compose up -d --wait minio >/dev/null 2>&1
for _ in $(seq 1 30); do
  compose exec -T minio sh -c 'test -d /bitnami/minio/data/markx-private && test -d /bitnami/minio/data/markx-public' \
    >/dev/null 2>&1 && break
  sleep 1
done

section "deploy.sh deploy rehearsal-1"
if "$prod/deploy.sh" deploy rehearsal-1 > "$work/deploy.txt" 2>&1; then
  pass "deploy.sh deploy: build, preflight, backup, migration, start, verify"
else
  fail "deploy.sh deploy"; tail -40 "$work/deploy.txt"; exit 1
fi
check "the deploy log holds none of this run's secrets" leaks_none "$work/deploy.txt"
check "the release is recorded" grep -q " deploy rehearsal-1$" "$config/releases.log"

if [[ -n "$crowd" ]]; then
  # shellcheck source=infra/production/rehearsal/crowd.sh
  source "$here/crowd.sh"
fi

# -- 4. isolation -----------------------------------------------------------------

# From here on every check runs and is reported, whatever an earlier one did.
set +e

section "isolation"
published=""
for s in $(compose ps --services); do
  ports="$(docker inspect "$(compose ps -q "$s")" --format '{{range $p, $b := .NetworkSettings.Ports}}{{if $b}}{{$p}} {{end}}{{end}}')"
  if [[ -n "$ports" ]]; then published+="$s "; fi
done
if [[ "$published" == "proxy " ]]; then pass "only the proxy publishes ports"; else fail "published ports: $published"; fi
tcp() { # service, host, port: can that container open a TCP connection?
  case "$1" in
    web) compose exec -T web node -e "const s=require('net').connect({host:'$2',port:$3,timeout:4000});s.on('connect',()=>process.exit(0));s.on('error',()=>process.exit(1));s.on('timeout',()=>process.exit(1))" ;;
    proxy) compose exec -T proxy nc -z -w 4 "$2" "$3" ;;
    *) compose exec -T "$1" bash -c "timeout 5 bash -c '</dev/tcp/$2/$3'" ;;
  esac
}
refuse "PostgreSQL has no way out to the internet" tcp postgres 1.1.1.1 443
refuse "the web app has no way out to the internet" tcp web 1.1.1.1 443
check  "the API can reach the internet (outside services)" tcp api 1.1.1.1 443
refuse "the web app cannot reach PostgreSQL" tcp web postgres 5432
refuse "the proxy cannot reach PostgreSQL" tcp proxy postgres 5432
check  "the API reaches PostgreSQL" tcp api postgres 5432
if tcp proxy api 8000 >/dev/null 2>&1 && tcp proxy web 3000 >/dev/null 2>&1; then
  pass "the proxy reaches the API and the web app"
else
  fail "the proxy reaches the API and the web app"
fi
for s in api worker web proxy backup; do
  user="$(docker inspect "$(compose ps -q "$s")" --format '{{.Config.User}}')"
  [[ -z "$user" ]] && user="$(compose exec -T "$s" id -u)"
  case "$user" in 0|root) fail "$s runs as root" ;; *) pass "$s runs as an unprivileged user ($user)" ;; esac
  ro="$(docker inspect "$(compose ps -q "$s")" --format '{{.HostConfig.ReadonlyRootfs}}')"
  [[ "$ro" == true ]] && pass "$s has a read-only root file system" || fail "$s root file system is writable"
done

section "containers (D-103)"
for s in postgres api worker web proxy backup; do
  limits="$(docker inspect "$(compose ps -q "$s")" --format '{{.HostConfig.Memory}} {{.HostConfig.NanoCpus}} {{.HostConfig.PidsLimit}}')"
  read -r memory cpus pids <<<"$limits"
  if (( memory > 0 && cpus > 0 && cpus <= 1000000000 && pids > 0 )); then
    pass "$s has memory, CPU and process limits ($memory bytes, $((cpus / 10000000))% of a CPU, $pids processes)"
  else
    fail "$s limits: $limits"
  fi
done
for s in api worker backup; do
  [[ "$(docker inspect "$(compose ps -q "$s")" --format '{{.Config.User}}')" == 999:999 ]] \
    && pass "$s runs as uid 999, set by its image" || fail "$s user: $(docker inspect "$(compose ps -q "$s")" --format '{{.Config.User}}')"
done
[[ "$(docker inspect "$(compose ps -q web)" --format '{{.Config.User}}')" == 1000:1000 ]] \
  && pass "web runs as uid 1000, set by its image" || fail "web user"
for s in postgres proxy minio; do
  [[ "$(docker inspect "$(compose ps -q "$s")" --format '{{.Config.Image}}')" =~ @sha256:[0-9a-f]{64}$ ]] \
    && pass "$s runs an image pinned to its digest" || fail "$s image: $(docker inspect "$(compose ps -q "$s")" --format '{{.Config.Image}}')"
done
[[ "$(docker inspect "$(compose ps -q api)" --format '{{.Config.Image}}')" == "$prefix/api:rehearsal-1" ]] \
  && pass "the release's images carry MARKX_IMAGE_PREFIX ($prefix)" || fail "api image name"
check  "the worker reads the certificate, for its expiry" compose exec -T worker test -r /run/markx-tls/fullchain.pem
refuse "the worker cannot read the certificate's private key" compose exec -T worker cat /run/markx-tls/privkey.pem

# -- 5. the proxy -----------------------------------------------------------------

section "the proxy"
cacert="$tls/fullchain.pem"
url="https://$host:$https_port"
code() { https -o /dev/null -w '%{http_code}' "$@"; }
# --noproxy: talk to this machine's proxy container directly, even where an
# outbound HTTP(S) proxy is configured for everything else.
https() { curl -sS --noproxy '*' --resolve "$host:$https_port:127.0.0.1" --cacert "$cacert" "$@"; }

redirect="$(curl -sS --noproxy '*' -o /dev/null -w '%{http_code} %{redirect_url}' "http://127.0.0.1:$http_port/am/search?q=x")"
[[ "$redirect" == "302 https://$host/am/search?q=x" ]] && pass "HTTP is redirected to HTTPS on the site's hostname" || fail "HTTP redirect: $redirect"
redirect="$(curl -sS --noproxy '*' -o /dev/null -w '%{redirect_url}' -H 'Host: evil.example' "http://127.0.0.1:$http_port/")"
[[ "$redirect" == "https://$host/" ]] && pass "the redirect never uses the visitor's Host header" || fail "redirect with a forged Host: $redirect"
[[ "$(curl -sS --noproxy '*' "http://127.0.0.1:$http_port/.well-known/acme-challenge/rehearsal-token")" == "rehearsal-token-content" ]] \
  && pass "certificate challenges are served over HTTP" || fail "certificate challenges"
unknown="$(curl -sS --noproxy '*' --resolve "other.invalid:$https_port:127.0.0.1" -k -o /dev/null "https://other.invalid:$https_port/" 2>&1)"
if grep -qi -E 'alert|handshake|unrecognized name|ssl' <<<"$unknown" && https -o /dev/null "$url/healthz"; then
  pass "an unknown hostname is refused at the TLS handshake"
else
  fail "unknown hostname: $unknown"
fi
# A client that offers TLS 1.1 at most must be refused by the server (if the
# local OpenSSL cannot offer 1.1 at all, this proves less; it is said so).
if openssl s_client -connect "127.0.0.1:$https_port" -servername "$host" -tls1_1 </dev/null >"$work/tls11.txt" 2>&1; then
  fail "TLS 1.1 is accepted"
elif grep -qi 'no protocols available' "$work/tls11.txt"; then
  pass "TLS 1.1 is refused (the local OpenSSL cannot offer it either; weaker evidence)"
else
  pass "TLS 1.1 is refused by the server"
fi
check  "TLS 1.2 is accepted" https --tlsv1.2 --tls-max 1.2 -o /dev/null "$url/healthz"
check  "TLS 1.3 is accepted" https --tlsv1.3 -o /dev/null "$url/healthz"

https -D - -o /dev/null "$url/am" | tr -d '\r' > "$work/page.h"
grep -qi '^HTTP/2 200' "$work/page.h" && pass "a page is served over HTTP/2" || fail "page: $(head -1 "$work/page.h")"
[[ "$(grep -ci '^strict-transport-security: max-age=31536000' "$work/page.h")" == 1 ]] && pass "a page has HSTS exactly once" || fail "page HSTS"
grep -qi '^content-security-policy:' "$work/page.h" && pass "a page has its security policy" || fail "page CSP"
grep -qi '^x-powered-by' "$work/page.h" && fail "a page says X-Powered-By" || pass "a page does not name its framework"
grep -qi '^server: nginx$' "$work/page.h" && pass "the Server header has no version" || fail "server header: $(grep -i '^server' "$work/page.h")"

# D-141: MarkX's own picture and its icon are in the image; search engines are asked to
# stay away while `MARKX_SEARCH_ENGINES` is empty, and nothing is closed to a chat.
grep -qi '^x-robots-tag: noindex, nofollow$' "$work/page.h" && pass "search engines are asked not to list the site" || fail "X-Robots-Tag"
for file in /card.png /icon-192.png /icon.svg /favicon.ico /apple-touch-icon.png /manifest.webmanifest /robots.txt /sitemap.xml /.well-known/assetlinks.json; do
  [[ "$(code "$url$file")" == 200 ]] && pass "$file is served" || fail "$file is missing in the image"
done
https -o "$work/robots.txt" "$url/robots.txt"; https -o "$work/home.html" "$url/en"
grep -qi '^disallow: /' "$work/robots.txt" && fail "robots.txt closes pages to the chats too" || pass "robots.txt closes nothing"
grep -q "property=\"og:image\" content=\"https://$host/card.png\"" "$work/home.html" && pass "the card of a link names the site's own address" || fail "the card's picture address"

https -D - -o "$work/ready.json" "$url/api/v1/healthz/ready" | tr -d '\r' > "$work/ready.h"
grep -q '"status":"ready"' "$work/ready.json" && pass "the API is ready through the proxy" || fail "readiness: $(cat "$work/ready.json")"
[[ "$(grep -ci '^strict-transport-security' "$work/ready.h")" == 1 ]] && pass "an API answer has HSTS exactly once" || fail "API HSTS"
grep -qi '^server: uvicorn' "$work/ready.h" && fail "the API names its server" || pass "the API does not name its server"
[[ "$(code "$url/api/v1/healthz/live")" == 200 ]] && pass "liveness answers" || fail "liveness"
for path in /api/v1/openapi.json /api/v1/docs "/api/v1/dev/sms-inbox?phone=0911000000"; do
  [[ "$(code "$url$path")" == 404 ]] && pass "$path is not public" || fail "$path is public"
done

head -c 2000000 /dev/zero > "$work/2mb"; head -c 5000000 /dev/zero > "$work/5mb"; head -c 25000000 /dev/zero > "$work/25mb"
[[ "$(code -X POST -H 'Content-Type: application/json' --data-binary @"$work/2mb" "$url/api/v1/auth/otp/request")" == 413 ]] \
  && pass "a 2 MB JSON body is refused at the proxy (413)" || fail "2 MB JSON body"
upload="$url/api/v1/seller/00000000-0000-0000-0000-000000000000/documents"
status="$(code -X POST -H 'Content-Type: application/octet-stream' --data-binary @"$work/5mb" "$upload")"
[[ "$status" != 413 && "$status" =~ ^4 ]] && pass "a 5 MB upload reaches the API, which decides ($status)" || fail "5 MB upload: $status"
# D-156: a photo of a shop's paper may come as a phone's own camera writes it, up to 65 MB;
# every other upload stays refused at the proxy above 21 MB (below).
head -c 60000000 /dev/zero > "$work/60mb"; head -c 70000000 /dev/zero > "$work/70mb"
for size in 25 60; do
  status="$(code -X POST -H 'Content-Type: application/octet-stream' --data-binary @"$work/${size}mb" "$upload")"
  [[ "$status" != 413 && "$status" =~ ^4 ]] && pass "a paper of $size MB reaches the API, which decides ($status)" || fail "a paper of $size MB: $status"
done
[[ "$(code -X POST -H 'Content-Type: application/octet-stream' --data-binary @"$work/70mb" "$upload")" == 413 ]] \
  && pass "a paper of 70 MB is refused at the proxy (413)" || fail "a paper of 70 MB"
# R17-1 (D-111): a shop's logo and a buyer's gate photo, the two upload routes
# the pre-launch review found missing, now pass the proxy like the other five.
# D-113: a shop's product suggestion now carries its photos, so it is an
# upload route too; D-114: so does a shop's own listing; D-115: and the file
# a digital listing sells (up to 20 MB, like any other). The answer must be
# the API's own JSON error (nobody is signed in), which proves the 5 MB body
# went through nginx; before the fix nginx answered 413 with its own page.
# 25 MB stays refused at the proxy.
for route in seller/00000000-0000-0000-0000-000000000000/store/logo \
             me/addresses/00000000-0000-0000-0000-000000000000/gate-photo \
             seller/00000000-0000-0000-0000-000000000000/product-proposals \
             seller/00000000-0000-0000-0000-000000000000/listings \
             seller/00000000-0000-0000-0000-000000000000/listings/00000000-0000-0000-0000-000000000000/digital-file; do
  status="$(https -o "$work/upload-answer.json" -w '%{http_code}' -X POST \
    -H 'Content-Type: application/octet-stream' --data-binary @"$work/5mb" "$url/api/v1/$route")"
  api_code="$(sed -n 's/^{"error":{"code":"\([a-z_]*\)".*/\1/p' "$work/upload-answer.json")"
  if [[ "$status" =~ ^4 && "$status" != 413 && -n "$api_code" ]]; then
    pass "a 5 MB upload to /api/v1/$route reaches the API, which decides ($status $api_code)"
  else
    fail "5 MB upload to /api/v1/$route: $status $(head -c 200 "$work/upload-answer.json")"
  fi
  [[ "$(code -X POST -H 'Content-Type: application/octet-stream' --data-binary @"$work/25mb" "$url/api/v1/$route")" == 413 ]] \
    && pass "a 25 MB upload to /api/v1/$route is refused at the proxy (413)" || fail "25 MB upload to /api/v1/$route"
done

# The visitor's address. The proxy SETS X-Forwarded-For; the API trusts only
# the frontend network; the web server passes the address on (D-091).
psql_markx() { compose exec -T postgres psql -U postgres -d markx -tAc "$1"; }
psql_markx "delete from rate_limit_counters where bucket like 'search:%'" >/dev/null
https -o /dev/null -H 'X-Forwarded-For: 6.6.6.6' "$url/api/v1/search?q=rehearsal&lang=en"
# The search page asks for each visitor; the home page's rows are the same for everybody and
# may come from the last five seconds (D-170).
https -o /dev/null -H 'X-Forwarded-For: 6.6.6.6' "$url/en/search?q=rehearsal"
buckets="$(psql_markx "select bucket || '=' || sum(count) from rate_limit_counters where bucket like 'search:ip:%' group by bucket order by bucket")"
subnet_prefix="172.30.10."
if [[ -n "$buckets" ]] && ! grep -q '6.6.6.6' <<<"$buckets" && ! grep -q "$subnet_prefix" <<<"$buckets" \
  && [[ "$(wc -l <<<"$buckets")" == 1 ]] && grep -q '=2$' <<<"$buckets"; then
  pass "one visitor is one address: the API call and the page's own call count the visitor, never a forged or internal address"
else
  fail "visitor address in the rate-limit counters: $buckets"
fi

# Three hundred at once: one address may begin to sign in 120 times at once, and five times a second then (D-208).
codes="$(seq 1 300 | xargs -P 30 -I{} curl -sS --noproxy '*' --resolve "$host:$https_port:127.0.0.1" --cacert "$cacert" \
  -o /dev/null -w '%{http_code}\n' "$url/api/v1/auth/sign-out-everywhere" | sort | uniq -c | tr '\n' ' ')"
grep -q ' 429' <<<"$codes" && pass "the edge rate limit answers 429 to a burst on sign-in" || fail "edge rate limit: $codes"
turned="$(psql_markx "select count(*) from people_refused where rule = 'front_door'")"
[[ "$turned" == 1 ]] && pass "whoever is turned away at the front door is counted, once" || fail "counted at the front door: $turned"
# A flood costs the API next to nothing: ten at once and two a second of an address are passed on.
turned_away="$(psql_markx "select coalesce(sum(times), 0) from people_refused where rule = 'front_door'")"
away="$(grep -o '[0-9]* 429' <<<"$codes" | cut -d' ' -f1)"
(( turned_away >= 1 && turned_away <= 40 && turned_away * 3 < ${away:-0} )) \
  && pass "of $away who were turned away at once the API was asked only $turned_away times" \
  || fail "the API was asked $turned_away times for ${away:-no} refusals at the front door"
[[ "$(code "$url/api/v1/door")" == 404 ]] && pass "nobody else asks at the door's own address" || fail "the door's own address answers"
[[ "$(code -X POST -H "X-MarkX-Website: 1" "$url/api/v1/website/hung")" == 404 ]] && pass "and nobody from outside says that the website hung (D-211)" || fail "somebody from outside can say that the website hung"

# -- 6. health, migrations, backups ------------------------------------------------

section "health, migrations, backups"
for _ in $(seq 1 30); do
  [[ "$(docker inspect "$(compose ps -q worker)" --format '{{.State.Health.Status}}')" == healthy ]] && break; sleep 3
done
[[ "$(docker inspect "$(compose ps -q worker)" --format '{{.State.Health.Status}}')" == healthy ]] \
  && pass "the worker's heartbeat check is healthy" || fail "worker health"
for _ in $(seq 1 30); do [[ "$(code "$url/api/v1/healthz/worker")" == 200 ]] && break; sleep 3; done
[[ "$(code "$url/api/v1/healthz/worker")" == 200 ]] && pass "the worker runs its scheduled jobs (/healthz/worker)" || fail "/healthz/worker"

before="$(psql_markx "select version_num from alembic_version")"
compose --profile migrate run --rm -T migrate > "$work/m1.txt" 2>&1 & m1=$!
compose --profile migrate run --rm -T migrate > "$work/m2.txt" 2>&1 & m2=$!
if wait $m1 && wait $m2; then pass "two migration runs at once both finish"; else fail "concurrent migrations"; cat "$work/m1.txt" "$work/m2.txt"; fi
[[ "$(psql_markx "select version_num from alembic_version")" == "$before" ]] && pass "and the schema did not change" || fail "schema changed"

for _ in $(seq 1 40); do
  [[ "$(docker inspect "$(compose ps -q backup)" --format '{{.State.Health.Status}}')" == healthy ]] && break; sleep 3
done
check "the backup service is healthy (a verified set exists)" bash -c "[[ \$(docker inspect $(compose ps -q backup) --format '{{.State.Health.Status}}') == healthy ]]"
compose run --rm --no-deps -T backup python -m markx.backup list > "$work/sets.txt" 2>&1
grep -q " complete " "$work/sets.txt" && pass "the backup destination holds a complete, signed set" \
  || { fail "backup sets"; cat "$work/sets.txt"; }
dump="$(find "$backups/sets" -name database.dump.mxb 2>/dev/null | head -1)"
[[ -n "$dump" && "$(stat -c %u "$dump")" == 999 && "$(stat -c %a "$dump")" == 600 ]] \
  && head -c 8 "$dump" | grep -q "MARKXBK" \
  && pass "the local copy is MXB2 ciphertext, owner 999, mode 600" || fail "local backup copy: $dump"
# D-096 (BK-7): the drill logs in as the owner and application roles with
# their passwords, and never resets one; the MARKX_DB_*_PASSWORD values,
# which would, are refused on a server whose roles exist. (A real drill runs
# on a separate recovery machine, BK-2; this one rehearses the code path.)
if compose run --rm --no-deps -T \
    -v "$work/recovery.key:/run/recovery/recovery.key:ro" -v "$work/signer-public.key:/run/recovery/signer-public.key:ro" \
    -e PGUSER=postgres -e PGPASSWORD="$superuser_pw" \
    -e MARKX_RESTORE_OWNER_PASSWORD="$migrator_pw" -e MARKX_RESTORE_APP_PASSWORD="$app_pw" backup \
    python -m markx.backup drill --recovery-key /run/recovery/recovery.key --signer /run/recovery/signer-public.key \
    > "$work/drill.txt" 2>&1 && grep -q "DRILL PASSED" "$work/drill.txt" && grep -q "migration version: $before" "$work/drill.txt"; then
  pass "the recovery drill restores database and files into new targets, verified, and refuses every injected fault"
else
  fail "recovery drill"; cat "$work/drill.txt"
fi
check "the drill log holds none of this run's secrets" leaks_none "$work/drill.txt"
if compose exec -T api python -m markx.ops.preflight 2>&1 | grep -q 'preflight: PASSED'; then
  pass "the drill did not change the running site's passwords (preflight still passes)"
else
  fail "after the drill the API cannot use the database"
fi
[[ -z "$(psql_markx "select datname from pg_database where datname like 'markx_drill%'")" ]] \
  && pass "the drill removed its own database" || fail "a drill database was left behind"

# -- 6b. alerts that do not need the server, and the secrets copy (D-105) ----------------

section "alerts without the application, the secrets copy (D-105)"
# BK-5: deploy.sh pipes the settings and the certificate key into the backup
# image, which encrypts them to the recovery key's public half and puts the
# copy in the bucket too.
if "$prod/deploy.sh" escrow-secrets > "$work/escrow.txt" 2>&1; then
  pass "deploy.sh escrow-secrets makes a secrets copy and puts it in the backup bucket"
else
  fail "deploy.sh escrow-secrets"; cat "$work/escrow.txt"
fi
escrow_file="$(find "$backups/escrow" -name 'markx-secrets-*.json' 2>/dev/null | head -1)"
[[ -n "$escrow_file" && "$(stat -c %u "$escrow_file")" == 999 && "$(stat -c %a "$escrow_file")" == 600 ]] \
  && pass "the secrets copy is owner 999, mode 600" || fail "secrets copy file: $escrow_file"
[[ -n "$escrow_file" ]] && leaks_none "$escrow_file" \
  && pass "the secrets copy holds none of this run's secrets in plain form" \
  || fail "the secrets copy is missing or holds a secret in plain form"
check "deploy.sh escrow-secrets printed none of this run's secrets" leaks_none "$work/escrow.txt"
if compose run --rm --no-deps -T \
    -v "$work/recovery.key:/run/recovery/recovery.key:ro" -v "$work/signer-public.key:/run/recovery/signer-public.key:ro" \
    backup python -m markx.backup open-secrets --from-destination \
    --recovery-key /run/recovery/recovery.key --signer /run/recovery/signer-public.key --check \
    > "$work/escrow-open.txt" 2>&1 \
   && grep -q "signature and contents verified" "$work/escrow-open.txt" \
   && grep -q "  api.env " "$work/escrow-open.txt" && grep -q "  postgres.env " "$work/escrow-open.txt" \
   && grep -q "  tls/privkey.pem " "$work/escrow-open.txt"; then
  pass "the copy in the bucket opens with the recovery key: api.env, postgres.env, the certificate key"
else
  fail "opening the secrets copy"; cat "$work/escrow-open.txt"
fi
check "opening the copy printed none of this run's secrets" leaks_none "$work/escrow-open.txt"
# BK-4: alerts are off until the founder's group exists (F-18): the test
# alert must say that nobody was told, and fail.
if "$prod/deploy.sh" alert-test > "$work/alert-test.txt" 2>&1; then
  fail "alert-test passed although no alert group is configured"
else
  grep -q "NOT DELIVERED TO ANY PERSON" "$work/alert-test.txt" \
    && grep -q "outside heartbeat: OFF" "$work/alert-test.txt" \
    && pass "the test alert says nobody was told while alerts and the heartbeat are off" \
    || { fail "alert-test output"; cat "$work/alert-test.txt"; }
fi
# D-122: email is off until its four settings are in api.env: the test email
# must say so, name what is missing, and fail.
if "$prod/deploy.sh" email-test someone@example.com > "$work/email-test.txt" 2>&1; then
  fail "email-test passed although no email setting is set"
else
  grep -q "NOT SENT: email is OFF on this server" "$work/email-test.txt" \
    && grep -q "MARKX_EMAIL_ADDRESS, MARKX_EMAIL_SMTP_SERVER, MARKX_EMAIL_SMTP_PORT, MARKX_EMAIL_SMTP_PASSWORD" "$work/email-test.txt" \
    && leaks_none "$work/email-test.txt" \
    && pass "the test email says that email is off, and which four settings are missing" \
    || { fail "email-test output"; cat "$work/email-test.txt"; }
fi
# BK-4: the container watch on real containers. A paused container is a
# problem; seen for longer than the alert time (aged in the watch's state),
# the watch tries to alert through the worker's image; then all clear. The
# worker is paused for a few seconds only (its health check, every 30 s with
# 3 tries, stays healthy), and is waited for before the all-clear.
export MARKX_WATCH_STATE_DIR="$work/watch"
if "$prod/deploy.sh" watch > "$work/watch.txt" 2>&1 && grep -q "every container is running and healthy" "$work/watch.txt"; then
  pass "the container watch finds every container running and healthy"
else
  fail "container watch"; cat "$work/watch.txt"
fi
docker pause "$(compose ps -q worker)" >/dev/null
"$prod/deploy.sh" watch > "$work/watch.txt" 2>&1 || true
sed -i "s/^worker [0-9]* /worker $(( $(date +%s) - 3600 )) /" "$work/watch/containers"
"$prod/deploy.sh" watch > "$work/watch2.txt" 2>&1 && watch_status=0 || watch_status=$?
docker unpause "$(compose ps -q worker)" >/dev/null
for _ in $(seq 1 40); do
  [[ "$(docker inspect "$(compose ps -q worker)" --format '{{.State.Health.Status}}')" == healthy ]] && break; sleep 3
done
if [[ $watch_status -ne 0 ]] && grep -q "PROBLEM  worker: paused" "$work/watch2.txt" \
   && grep -q "NOT DELIVERED TO ANY PERSON" "$work/watch2.txt"; then
  pass "a paused container is found and the watch tries to alert the staff group through the bot"
else
  fail "the watch and a paused container"; cat "$work/watch.txt" "$work/watch2.txt"
fi
"$prod/deploy.sh" watch > "$work/watch3.txt" 2>&1 \
  && pass "unpaused, the watch is clear again" || { fail "watch after unpause"; cat "$work/watch3.txt"; }
unset MARKX_WATCH_STATE_DIR
# RN-2, RN-3: the recovery machine's PostgreSQL, for real.
recovery_sock="$work/rsock"
if MARKX_RECOVERY_SOCKET_DIR="$recovery_sock" MARKX_RECOVERY_CONTAINER=markx-rehearsal-recovery \
     "$repo/infra/backup/recovery-host.sh" start > "$work/recovery.env" 2> "$work/recovery.txt" \
   && [[ "$(stat -c %a "$recovery_sock")" == 700 ]] \
   && (source "$work/recovery.env" && pg_isready -q 2>/dev/null || [[ -S "$PGHOST/.s.PGSQL.5432" ]]); then
  pass "the recovery PostgreSQL starts with no network and a private (700) socket folder"
else
  fail "recovery PostgreSQL"; cat "$work/recovery.txt"
fi
MARKX_RECOVERY_SOCKET_DIR="$recovery_sock" MARKX_RECOVERY_CONTAINER=markx-rehearsal-recovery \
  "$repo/infra/backup/recovery-host.sh" stop 2>/dev/null
[[ ! -e "$recovery_sock" ]] && ! docker container inspect markx-rehearsal-recovery >/dev/null 2>&1 \
  && pass "and stop removes its container and its socket folder" || fail "recovery stop"
mkdir -p "$work/not-ours"; echo keep > "$work/not-ours/precious.txt"
refuse "the recovery script refuses a socket folder that is not its own" \
  env MARKX_RECOVERY_SOCKET_DIR="$work/not-ours" "$repo/infra/backup/recovery-host.sh" stop
[[ -f "$work/not-ours/precious.txt" ]] && pass "and leaves that folder's files alone" || fail "a foreign folder was emptied"

# -- 7. the certificate (D-103) ------------------------------------------------------

section "the certificate"
served_serial() {
  openssl s_client -connect "127.0.0.1:$https_port" -servername "$host" </dev/null 2>/dev/null \
    | openssl x509 -noout -serial 2>/dev/null
}
file_serial() { openssl x509 -in "$1" -noout -serial; }
# nginx applies a reload through new worker processes a moment later.
serves() { # certificate file: wait until the proxy serves it
  local want; want="$(file_serial "$1")"
  for _ in $(seq 1 15); do [[ "$(served_serial)" == "$want" ]] && return 0; sleep 1; done
  return 1
}
make_certificate() { # folder, days, [hostname]
  mkdir -p "$1"
  openssl req -x509 -newkey rsa:2048 -nodes -days "$2" -subj "/CN=${3:-$host}" \
    -addext "subjectAltName=DNS:${3:-$host}" -keyout "$1/privkey.pem" -out "$1/fullchain.pem" 2>/dev/null
}
alert_state() { # the open certificate alert's severity, or nothing
  psql_markx "select severity from ops_alerts where key = 'tls.certificate_expiring' and resolved_at is null"
}
run_watch_now() {
  psql_markx "update scheduled_jobs set next_run_at = now() where name = 'ops.watch'" >/dev/null
}
run_watch_now
for _ in $(seq 1 40); do [[ "$(alert_state)" == critical ]] && break; sleep 3; done
[[ "$(alert_state)" == critical ]] \
  && pass "the worker's watch raised a critical alert: the rehearsal's certificate expires in 2 days" \
  || fail "certificate alert: '$(alert_state)'"
"$prod/deploy.sh" certificate check > "$work/cert-check.txt" 2>&1 && st=0 || st=$?
[[ $st -ne 0 ]] && grep -q "was not renewed" "$work/cert-check.txt" \
  && pass "deploy.sh certificate check fails inside the warning time" || { fail "certificate check"; cat "$work/cert-check.txt"; }

before_serial="$(served_serial)"
make_certificate "$work/cert-other-host" 90 other.example.invalid
refuse "a certificate for another hostname is refused" "$prod/deploy.sh" certificate install "$work/cert-other-host"
make_certificate "$work/cert-a" 90; make_certificate "$work/cert-b" 90
mkdir -p "$work/cert-mismatch"; cp "$work/cert-a/fullchain.pem" "$work/cert-b/privkey.pem" "$work/cert-mismatch/"
refuse "a certificate with somebody else's key is refused" "$prod/deploy.sh" certificate install "$work/cert-mismatch"
[[ -n "$before_serial" && "$(served_serial)" == "$before_serial" ]] \
  && pass "after both refusals the proxy still serves the certificate it had" || fail "served certificate changed"
proxy_started="$(docker inspect "$(compose ps -q proxy)" --format '{{.State.StartedAt}}')"
if "$prod/deploy.sh" certificate install "$work/cert-a" > "$work/cert-install.txt" 2>&1 \
  && serves "$work/cert-a/fullchain.pem"; then
  pass "deploy.sh certificate install puts a new certificate in place and the proxy serves it"
else
  fail "certificate install"; cat "$work/cert-install.txt"
fi
[[ "$(docker inspect "$(compose ps -q proxy)" --format '{{.State.StartedAt}}')" == "$proxy_started" ]] \
  && pass "the proxy reloaded the certificate without a restart" || fail "the proxy was restarted"
[[ "$(stat -c '%u %a' "$tls/fullchain.pem")" == "0 644" && "$(stat -c '%u %a' "$tls/privkey.pem")" == "101 400" ]] \
  && pass "the installed files have the owners and modes deploy.sh check requires" || fail "installed file modes"
check "deploy.sh check passes with the installed certificate" "$prod/deploy.sh" check
check "deploy.sh certificate check passes with 90 days left" "$prod/deploy.sh" certificate check
run_watch_now
for _ in $(seq 1 40); do [[ -z "$(alert_state)" ]] && break; sleep 3; done
[[ -z "$(alert_state)" ]] && pass "the watch resolved the certificate alert after the renewal" || fail "alert still open: $(alert_state)"

"$prod/deploy.sh" certificate renew > "$work/renew-off.txt" 2>&1 \
  && grep -q "automatic renewal is OFF" "$work/renew-off.txt" \
  && pass "renewal is off by default (MARKX_TLS_RENEWAL=none) and says so" || { fail "renew with renewal off"; cat "$work/renew-off.txt"; }
refuse "deploy.sh certificate issue refuses while renewal is off" "$prod/deploy.sh" certificate issue
# A stand-in for certbot: contacts nobody; makes a "renewed" certificate in a
# lineage folder and runs the deploy hook it was given, as certbot does.
cat > "$work/certbot" <<STANDIN
#!/usr/bin/env bash
set -euo pipefail
echo "\$*" >> "$work/certbot.calls"
hook=""; webroot=""
while (( \$# )); do
  case "\$1" in --deploy-hook) hook="\$2"; shift 2 ;; -w) webroot="\$2"; shift 2 ;; *) shift ;; esac
done
[[ "\$webroot" == "$acme" ]] || { echo "certbot stand-in: wrong webroot '\$webroot'" >&2; exit 1; }
lineage="$work/letsencrypt/live/$host"; mkdir -p "\$lineage"
openssl req -x509 -newkey rsa:2048 -nodes -days 90 -subj "/CN=$host" -addext "subjectAltName=DNS:$host" \
  -keyout "\$lineage/privkey.pem" -out "\$lineage/fullchain.pem" 2>/dev/null
RENEWED_LINEAGE="\$lineage" sh -c "\$hook"
STANDIN
chmod 700 "$work/certbot"
sed -i 's/^MARKX_TLS_RENEWAL=.*/MARKX_TLS_RENEWAL=certbot/' "$MARKX_COMPOSE_ENV"
if MARKX_CERTBOT_COMMAND="$work/certbot" "$prod/deploy.sh" certificate renew > "$work/renew-on.txt" 2>&1 \
  && grep -q "^renew " "$work/certbot.calls" \
  && serves "$work/letsencrypt/live/$host/fullchain.pem"; then
  pass "with MARKX_TLS_RENEWAL=certbot, renew runs certbot, whose deploy hook installs the new certificate"
else
  fail "renewal through certbot's deploy hook"; cat "$work/renew-on.txt"
fi
sed -i 's/^MARKX_TLS_RENEWAL=.*/MARKX_TLS_RENEWAL=none/' "$MARKX_COMPOSE_ENV"
if MARKX_SYSTEMD_DIR="$work/systemd" "$prod/deploy.sh" certificate install-timer > /dev/null 2>&1 \
  && grep -qxF "ExecStart=$prod/deploy.sh certificate renew" "$work/systemd/markx-certificate.service" \
  && grep -qxF "Environment=MARKX_COMPOSE_ENV=$MARKX_COMPOSE_ENV" "$work/systemd/markx-certificate.service" \
  && grep -qxF "Persistent=true" "$work/systemd/markx-certificate.timer"; then
  if command -v systemd-analyze >/dev/null 2>&1; then
    if systemd-analyze verify "$work/systemd/markx-certificate.service" "$work/systemd/markx-certificate.timer" > "$work/verify.txt" 2>&1; then
      pass "the renewal timer's units are written with this server's paths and systemd accepts them"
    else
      fail "systemd-analyze verify"; cat "$work/verify.txt"
    fi
  else
    pass "the renewal timer's units are written with this server's paths (no systemd-analyze here; weaker evidence)"
  fi
else
  fail "the renewal timer's units"
fi

# -- 8. rollback, with MARKX_IMAGE_PREFIX set (D-103) ----------------------------------

section "rollback"
image_of() { docker inspect "$(compose ps -q "$1")" --format '{{.Config.Image}}'; }
release_images_of() { echo "$(image_of api) $(image_of worker) $(image_of web) $(image_of backup)"; }
images_of_release() { echo "$prefix/api:$1 $prefix/api:$1 $prefix/web:$1 $prefix/backup:$1"; }
# D-145: which container the front door is and since when it runs; the mark that a
# setting of nginx puts into every page; and settings with another mark.
front_door() { docker inspect "$(compose ps -q proxy)" --format '{{.Id}} {{.State.StartedAt}}'; }
door_mark() { https -D - -o /dev/null "$url/healthz" | tr -d '\r' | sed -n 's/^x-rehearsal: //ip'; }
door_settings() { # mark, one more line of settings (or nothing)
  rm -rf "$MARKX_PROXY_SOURCE_DIR"; cp -R "$prod/nginx" "$MARKX_PROXY_SOURCE_DIR"
  sed -i "s|^    add_header Strict-Transport-Security .*|&\n    add_header X-Rehearsal \"$1\" always;\n${2:-}|" "$MARKX_PROXY_SOURCE_DIR/templates/markx.conf.template"
  echo "# rehearsal: $1" >> "$MARKX_PROXY_SOURCE_DIR/nginx.conf"
  # As on a server whose code was cloned with a strict umask (D-112).
  chmod -R go-rwx "$MARKX_PROXY_SOURCE_DIR"
}
for i in api web backup; do docker tag "$prefix/$i:rehearsal-1" "$prefix/$i:rehearsal-2"; done
door_before="$(front_door)"
if MARKX_RELEASE=rehearsal-2 "$prod/deploy.sh" rollback rehearsal-2 > "$work/rollback.txt" 2>&1 \
  && [[ "$(release_images_of)" == "$(images_of_release rehearsal-2)" ]]; then
  pass "deploy.sh rollback starts another release's images, the backup service's too, verified"
else
  fail "rollback ($(release_images_of))"; tail -30 "$work/rollback.txt"
fi
export MARKX_RELEASE=rehearsal-2
[[ -n "$door_before" && "$(front_door)" == "$door_before" ]] \
  && pass "a rollback with the same settings of nginx leaves the front door alone (the same container, not started again)" \
  || fail "the front door was touched by a rollback with the same settings"

# -- 8b. the front door's settings (D-145) -----------------------------------------------

section "the front door's settings"
door_status() { "$prod/deploy.sh" status > "$work/status-door.txt" 2>&1; grep -q "$1" "$work/status-door.txt"; }
check "deploy.sh status says that the front door runs with the settings of the code" \
  door_status "^front door: it runs with the settings of the code here"
# Only the settings change, in both kinds of file; the Compose file does not.
door_settings one
door_status "^!! front door: it runs with OTHER settings than the code here" && [[ "$(door_mark)" == "" ]] \
  && pass "deploy.sh status says so when newer settings lie in the code and have not reached the front door" \
  || { fail "status with newer settings in the code"; grep "front door" "$work/status-door.txt"; }
door_before="$(front_door)"
compose restart proxy >/dev/null 2>&1; for _ in $(seq 1 30); do [[ "$(code "$url/healthz")" == 200 ]] && break; sleep 1; done
[[ "$(front_door)" != "$door_before" && "$(code "$url/healthz")" == 200 && "$(door_mark)" == "" ]] \
  && pass "a front door that is only started again keeps the settings that were tried" || fail "the front door after a restart: $(door_mark)"
if "$prod/deploy.sh" rollback rehearsal-2 > "$work/rollback-door.txt" 2>&1 && [[ "$(door_mark)" == one ]] \
  && [[ "$(compose exec -T proxy cat /etc/nginx/nginx.conf)" == *"# rehearsal: one"* ]]; then
  pass "after a rollback the front door runs with the settings of the code at that moment"
else
  fail "the front door after a rollback: $(door_mark)"; tail -20 "$work/rollback-door.txt"
fi
check "... and deploy.sh status says so" door_status "^front door: it runs with the settings of the code here"

# Settings that nginx refuses.
everything_running() { for s in postgres minio api worker web proxy backup; do docker inspect "$(compose ps -q "$s")" --format '{{.Id}} {{.State.StartedAt}}'; done; }
running_before="$(everything_running)"; log_before="$(cat "$config/releases.log")"; sets_before="$(ls "$backups" | sort)"
kept_before="$(ls -A "$config/proxy-settings" | sort)"
door_settings two "    no_such_directive on;"
for how in "deploy rehearsal-3" "rollback rehearsal-2"; do
  # shellcheck disable=SC2086
  "$prod/deploy.sh" $how > "$work/refused-door.txt" 2>&1 && st=0 || st=$?
  if [[ $st -ne 0 ]] && grep -q 'unknown directive "no_such_directive"' "$work/refused-door.txt" \
    && grep -q "Nothing was changed: the site runs as before" "$work/refused-door.txt" \
    && ! grep -q -E "== (build|the database|a verified|the one-time|start)" "$work/refused-door.txt" \
    && [[ "$(everything_running)" == "$running_before" && "$(cat "$config/releases.log")" == "$log_before" ]] \
    && [[ "$(ls "$backups" | sort)" == "$sets_before" && "$(ls -A "$config/proxy-settings" | sort)" == "$kept_before" ]] \
    && [[ "$(door_mark)" == one ]]; then
    pass "settings that nginx refuses stop '${how%% *}' before anything is changed; the front door goes on"
  else
    fail "$how with settings that nginx refuses (exit $st, $(door_mark))"; tail -20 "$work/refused-door.txt"
  fi
done
door_settings one # as they run now

refuse "rollback refuses a release whose images are not here" "$prod/deploy.sh" rollback no-such-release
docker image rm "$prefix/backup:rehearsal-2" >/dev/null 2>&1 || true
refuse "rollback refuses a release whose backup image is missing" "$prod/deploy.sh" rollback rehearsal-2
docker tag "$prefix/backup:rehearsal-1" "$prefix/backup:rehearsal-2"

# -- 9. a release that fails its checks after the migration (D-103) -------------------

section "a failed update"
# A broken release: the same code, except that its API never becomes ready.
# Only its build context differs (a copy of apps/api, given to deploy.sh as
# one more Compose file), so the running services are not touched by it.
broken_release() { # name, with a newer migration (yes/no), broken (default) or healthy
  local dir="$work/$1"
  mkdir -p "$dir"
  tar -C "$repo/apps" --exclude=.venv --exclude=.mypy_cache --exclude=.ruff_cache \
    --exclude=.pytest_cache --exclude=__pycache__ -cf - api | tar -C "$dir" -xf -
  if [[ "${3:-broken}" == broken ]]; then
    sed -i 's/return self.schema == "current" or (self.schema == "ahead" and self.newer_schema_allowed)/return False  # rehearsal: a broken release/' \
      "$dir/api/markx/ops/health.py"
    grep -q "rehearsal: a broken release" "$dir/api/markx/ops/health.py" || return 1
  fi
  if [[ "$2" == yes ]]; then
    cat > "$dir/api/migrations/versions/29991231_0000_rehearsal_newer_schema.py" <<MIGRATION
"""The rehearsal's own migration: the database becomes newer than every real release."""
from alembic import op

revision = "rehearsal_newer"
down_revision = "$before"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("comment on table alembic_version is 'rehearsal: a newer schema'")


def downgrade() -> None:
    pass
MIGRATION
  fi
  cat > "$dir.yaml" <<OVERRIDE
services:
  api:
    build:
      context: $dir/api
  backup:
    build:
      context: $dir/api
      target: backup
OVERRIDE
}
if broken_release broken-a no; then
  door_settings three
  MARKX_COMPOSE_OVERRIDE="$MARKX_COMPOSE_OVERRIDE:$work/broken-a.yaml" "$prod/deploy.sh" deploy rehearsal-3 \
    > "$work/deploy-3.txt" 2>&1 && st=0 || st=$?
  if [[ $st -ne 0 ]] && grep -q "rehearsal-2 is running again, verified" "$work/deploy-3.txt" \
    && [[ "$(release_images_of)" == "$(images_of_release rehearsal-2)" ]] \
    && [[ "$(tail -1 "$config/releases.log" | cut -d' ' -f2-)" == "auto-rollback rehearsal-2" ]] \
    && [[ ! -e "$config/deploy-halted" ]]; then
    pass "a release that fails after its migration: deploy fails and the last working release runs again, every service"
  else
    fail "the automatic return to the last working release (exit $st, $(release_images_of))"; tail -40 "$work/deploy-3.txt"
  fi
  [[ "$(https "$url/api/v1/healthz/ready")" == *'"status":"ready"'* ]] \
    && pass "and the site is ready through the proxy" || fail "site after the automatic return"
  [[ "$(door_mark)" == three ]] && pass "and the front door runs with the settings of the code (D-145)" \
    || fail "the front door after the automatic return: $(door_mark)"
  grep -q " deploy rehearsal-3$" "$config/releases.log" && fail "the failed release was recorded as deployed" \
    || pass "the failed release is never recorded as deployed"
else
  fail "making the broken release"
fi

if broken_release broken-b yes; then
  MARKX_COMPOSE_OVERRIDE="$MARKX_COMPOSE_OVERRIDE:$work/broken-b.yaml" "$prod/deploy.sh" deploy rehearsal-4 \
    > "$work/deploy-4.txt" 2>&1 && st=0 || st=$?
  stopped=1
  for s in api worker web; do
    [[ -z "$(compose ps --status running -q "$s")" ]] || stopped=0
  done
  if [[ $st -ne 0 ]] && grep -q "refuses the migrated database" "$work/deploy-4.txt" \
    && grep -q "DEPLOYMENT HALTED in a safe state" "$work/deploy-4.txt" \
    && grep -q "MARKX_ALLOW_NEWER_SCHEMA=true" "$work/deploy-4.txt" \
    && [[ "$(psql_markx "select version_num from alembic_version")" == rehearsal_newer ]] \
    && (( stopped )); then
    pass "when the last working release refuses the migrated database: the API, worker and web app stop, with instructions"
  else
    fail "the safe stop (exit $st, stopped=$stopped)"; tail -40 "$work/deploy-4.txt"
  fi
  [[ -n "$(compose ps --status running -q postgres)" && -n "$(compose ps --status running -q backup)" ]] \
    && pass "in the safe stop the database and the backup service keep running" || fail "postgres or backup stopped"
  grep -qx "failed_release=rehearsal-4" "$config/deploy-halted" 2>/dev/null \
    && [[ "$(stat -c %a "$config/deploy-halted")" == 600 ]] \
    && pass "the safe stop is written down (deploy-halted in the settings folder)" || fail "halt record"
  "$prod/deploy.sh" status > "$work/status-halted.txt" 2>&1 || true
  grep -q "THE LAST DEPLOYMENT HALTED" "$work/status-halted.txt" \
    && pass "deploy.sh status says the deployment halted" || { fail "status after the halt"; cat "$work/status-halted.txt"; }
  # 502 or 504 from the proxy itself: no application answers at all.
  halted_code="$(code "$url/api/v1/healthz/ready")"
  [[ "$halted_code" =~ ^50[234]$ ]] \
    && pass "the site answers $halted_code from the proxy: nothing half-working serves visitors" \
    || fail "site in the safe stop: $halted_code"
  refuse "the last working release still refuses the newer database without the acknowledgement" \
    "$prod/deploy.sh" rollback rehearsal-2
  # The documented way out for a backward-compatible migration (rollback.md).
  echo "MARKX_ALLOW_NEWER_SCHEMA=true" >> "$config/api.env"
  # D-103: the setting alone, as if left on, never decides a rollback.
  "$prod/deploy.sh" rollback rehearsal-2 > "$work/rollback-setting-only.txt" 2>&1 && st=0 || st=$?
  if [[ $st -ne 0 ]] && grep -q "the database is newer than rehearsal-2: nothing was started" "$work/rollback-setting-only.txt" \
    && [[ -e "$config/deploy-halted" ]] && [[ -z "$(compose ps --status running -q api)" ]]; then
    pass "with the setting on but without --accept-newer-schema, rollback still refuses the newer database"
  else
    fail "a rollback decided by the setting alone (exit $st)"; tail -20 "$work/rollback-setting-only.txt"
  fi
  if "$prod/deploy.sh" rollback rehearsal-2 --accept-newer-schema > "$work/rollback-ack.txt" 2>&1 \
    && [[ "$(https "$url/api/v1/healthz/ready")" == *'"schema":"ahead"'* ]] \
    && [[ ! -e "$config/deploy-halted" ]] && [[ "$(release_images_of)" == "$(images_of_release rehearsal-2)" ]]; then
    pass "with MARKX_ALLOW_NEWER_SCHEMA=true the rollback ends the safe stop (schema: ahead)"
  else
    fail "the way out of the safe stop"; tail -30 "$work/rollback-ack.txt"
  fi
else
  fail "making the broken release with a newer migration"
fi

# -- 9b. the setting left on (D-103, the founder's rule) --------------------------------
# Go back to an older release only when it truly accepts the database. The
# compatible rollback above left MARKX_ALLOW_NEWER_SCHEMA=true in api.env and
# the database carries a change rehearsal-2 does not know (rehearsal_newer).

section "the setting left on"
running_release_line="$(tail -1 "$config/releases.log" | cut -d' ' -f2-)"
"$prod/deploy.sh" deploy rehearsal-5 > "$work/deploy-5.txt" 2>&1 && st=0 || st=$?
if [[ $st -ne 0 ]] && grep -q "MARKX_ALLOW_NEWER_SCHEMA is on in $config/api.env" "$work/deploy-5.txt" \
  && grep -q "Remove that line from $config/api.env" "$work/deploy-5.txt" \
  && grep -q "Nothing was changed" "$work/deploy-5.txt" \
  && [[ "$(tail -1 "$config/releases.log" | cut -d' ' -f2-)" == "$running_release_line" ]] \
  && [[ "$(release_images_of)" == "$(images_of_release rehearsal-2)" ]]; then
  pass "deploy refuses to start while MARKX_ALLOW_NEWER_SCHEMA is on, saying what to do, and changes nothing"
else
  fail "deploy with the setting left on (exit $st)"; tail -20 "$work/deploy-5.txt"
fi
"$prod/deploy.sh" check > "$work/check-setting.txt" 2>&1 || true
grep -q "WARNING  MARKX_ALLOW_NEWER_SCHEMA is on" "$work/check-setting.txt" \
  && pass "deploy.sh check warns while the setting is on" || { fail "check with the setting on"; tail -10 "$work/check-setting.txt"; }

# The same setting where deploy.sh cannot read it (Compose's own environment
# for the API and the worker, not api.env): the containers see it exactly as
# if api.env held it.
sed -i '/^MARKX_ALLOW_NEWER_SCHEMA=/d' "$config/api.env"
cat > "$work/setting-elsewhere.yaml" <<'OVERRIDE'
services:
  api:
    environment:
      MARKX_ALLOW_NEWER_SCHEMA: "true"
  worker:
    environment:
      MARKX_ALLOW_NEWER_SCHEMA: "true"
OVERRIDE
MARKX_COMPOSE_OVERRIDE="$MARKX_COMPOSE_OVERRIDE:$work/setting-elsewhere.yaml" "$prod/deploy.sh" deploy rehearsal-5 \
  > "$work/deploy-5b.txt" 2>&1 && st=0 || st=$?
if [[ $st -ne 0 ]] && grep -q "deployment: REFUSED: MARKX_ALLOW_NEWER_SCHEMA is on" "$work/deploy-5b.txt" \
  && ! grep -q "the one-time migration step" "$work/deploy-5b.txt" \
  && [[ "$(tail -1 "$config/releases.log" | cut -d' ' -f2-)" == "$running_release_line" ]]; then
  pass "the new release itself refuses a deployment with the setting on, wherever it is set (before any migration)"
else
  fail "the new release's own refusal (exit $st)"; tail -20 "$work/deploy-5b.txt"
fi

# The reviewer's case. A failed update, the database carrying a later change,
# the setting on for every container. The new release here is one made
# before the rule (its own refusal taken out), so the deployment gets as far
# as the automatic return: only the forced-off check stands in the way.
if broken_release broken-c yes; then
  sed -i 's/    if arguments.deploying and config.allow_newer_schema:/    if False:  # rehearsal: a release made before D-103/' \
    "$work/broken-c/api/markx/ops/preflight.py"
  if grep -q "rehearsal: a release made before D-103" "$work/broken-c/api/markx/ops/preflight.py"; then
    MARKX_COMPOSE_OVERRIDE="$MARKX_COMPOSE_OVERRIDE:$work/broken-c.yaml:$work/setting-elsewhere.yaml" \
      "$prod/deploy.sh" deploy rehearsal-6 > "$work/deploy-6.txt" 2>&1 && st=0 || st=$?
    stopped=1
    for s in api worker web; do
      [[ -z "$(compose ps --status running -q "$s")" ]] || stopped=0
    done
    if [[ $st -ne 0 ]] && grep -q "checked with MARKX_ALLOW_NEWER_SCHEMA forced off" "$work/deploy-6.txt" \
      && grep -q "rehearsal-2 refuses the migrated database" "$work/deploy-6.txt" \
      && grep -q "DEPLOYMENT HALTED in a safe state" "$work/deploy-6.txt" \
      && ! grep -q "running again, verified" "$work/deploy-6.txt" \
      && [[ "$(tail -1 "$config/releases.log" | cut -d' ' -f2-)" == "$running_release_line" ]] \
      && [[ "$(psql_markx "select version_num from alembic_version")" == rehearsal_newer ]] \
      && (( stopped )); then
      pass "the reviewer's case: a newer database and the setting on; the automatic return checks rehearsal-2 with it forced off, refuses, and stops safely"
    else
      fail "the automatic return with the setting left on (exit $st, stopped=$stopped)"; tail -40 "$work/deploy-6.txt"
    fi
    [[ "$(image_of backup)" == "$prefix/backup:rehearsal-6" ]] \
      && pass "in the safe stop the backup service runs as the release that migrated the database" \
      || fail "backup service in the safe stop: $(image_of backup)"
  else
    fail "making the release without the deploy-time refusal"
  fi
else
  fail "making the broken release for the reviewer's case"
fi

# The way out the runbook prefers: roll forward. The run ends with the
# setting off everywhere and the schema current. With it the program files of
# older releases go (D-137): the last three that ran stay, and so does every image
# that is not one of the three.
if broken_release fixed yes healthy; then
  docker tag "$prefix/api:rehearsal-1" "$prefix/other:rehearsal-4"
  door_settings four
  if MARKX_COMPOSE_OVERRIDE="$MARKX_COMPOSE_OVERRIDE:$work/fixed.yaml" "$prod/deploy.sh" deploy rehearsal-7 \
    > "$work/deploy-7.txt" 2>&1 \
    && [[ "$(https "$url/api/v1/healthz/ready")" == *'"schema":"current"'* ]] \
    && [[ "$(release_images_of)" == "$(images_of_release rehearsal-7)" ]] \
    && [[ ! -e "$config/deploy-halted" ]]; then
    pass "a roll forward ends the safe stop (schema: current)"
  else
    fail "the roll forward"; tail -30 "$work/deploy-7.txt"
  fi
  [[ "$(door_mark)" == four ]] && grep -q "^front door: it runs with the settings of the code here" "$work/deploy-7.txt" \
    && pass "after a deployment the front door runs with the settings of the code (D-145)" || fail "the front door after a deployment: $(door_mark)"
  left="$(docker image ls --format '{{.Repository}}:{{.Tag}}' | grep "^$prefix/" | grep ':rehearsal-' | sort | tr '\n' ' ')"
  wanted="$(for r in 1 2 7; do for i in api web backup; do echo "$prefix/$i:rehearsal-$r"; done; done; echo "$prefix/other:rehearsal-4")"
  wanted="$(sort <<< "$wanted" | tr '\n' ' ')"
  [[ "$left" == "$wanted" ]] \
    && pass "after a deployment that was verified, the images of all but the last three releases are gone, and nothing else" \
    || { fail "the images that are left: $left"; grep -A12 "program files" "$work/deploy-7.txt"; }
  docker volume inspect "$(docker inspect "$(compose ps -q postgres)" --format '{{range .Mounts}}{{if .Name}}{{.Name}}{{end}}{{end}}')" >/dev/null 2>&1 \
    && pass "... the database's volume among it" || fail "the database's volume"
  docker image rm "$prefix/other:rehearsal-4" >/dev/null 2>&1 || true
  # D-145: once more, with nothing changed: the front door is not touched. The
  # builder's memory is cut to a third of what it is, volumes, images and files stay,
  # and the build after it still finds its newest part.
  door_before="$(front_door)"
  memory_before="$(builder_memory)"; limit=$(( memory_before / 3 ))
  everything_else() { docker image ls --format '{{.Repository}}:{{.Tag}}' | sort -u; docker volume ls -q | sort; ls "$config" "$backups" | grep -v '^markx-' | sort; }
  others_before="$(everything_else)"
  if MARKX_BUILD_CACHE_LIMIT="$limit" MARKX_COMPOSE_OVERRIDE="$MARKX_COMPOSE_OVERRIDE:$work/fixed.yaml" "$prod/deploy.sh" deploy rehearsal-7 \
    > "$work/deploy-7b.txt" 2>&1; then
    [[ "$(front_door)" == "$door_before" ]] \
      && pass "a deployment with the same settings leaves the front door alone" || fail "the front door was touched by a deployment with the same settings"
  else
    fail "the same release once more"; tail -30 "$work/deploy-7b.txt"
  fi
  memory_after="$(builder_memory)"
  (( memory_before > 0 && memory_after <= limit + limit / 10 )) \
    && pass "the image builder's memory is cut after a deployment ($(( memory_before / 1000000 )) MB, now $(( memory_after / 1000000 )) MB)" \
    || fail "the image builder's memory: before $memory_before, limit $limit, now $memory_after"
  [[ "$(everything_else)" == "$others_before" ]] \
    && pass "... and nothing else: the images, the volumes and the settings are as they were" \
    || { fail "something else changed with the builder's memory"; diff <(echo "$others_before") <(everything_else); }
  started=$SECONDS
  MARKX_COMPOSE_OVERRIDE="$MARKX_COMPOSE_OVERRIDE:$work/fixed.yaml" MARKX_RELEASE=rehearsal-7 \
    docker compose "${compose_files[@]}" -f "$work/fixed.yaml" --env-file "$MARKX_COMPOSE_ENV" build api web backup > "$work/build-again.txt" 2>&1
  steps="$(grep -c CACHED "$work/build-again.txt")"
  (( SECONDS - started <= 60 && steps > 0 )) \
    && pass "... and the newest part is still there: the next build takes $((SECONDS - started)) s, $steps steps of it from memory" \
    || { fail "the next build after the memory was cut: $((SECONDS - started)) s, $steps steps from memory"; tail -5 "$work/build-again.txt"; }
else
  fail "making the fixed release"
fi
if ! grep -q "MARKX_ALLOW_NEWER_SCHEMA" "$config/api.env" \
  && [[ "$(compose exec -T api printenv MARKX_ALLOW_NEWER_SCHEMA 2>/dev/null)" == "" ]] \
  && [[ "$(compose exec -T worker printenv MARKX_ALLOW_NEWER_SCHEMA 2>/dev/null)" == "" ]]; then
  pass "the rehearsal ends with MARKX_ALLOW_NEWER_SCHEMA off: not in api.env, not in the running API or worker"
else
  fail "MARKX_ALLOW_NEWER_SCHEMA is still on at the end"
fi

# -- 10. shutdown ------------------------------------------------------------------

section "shutdown"
for s in proxy web api worker backup postgres; do
  id="$(compose ps -q "$s")"
  started=$(date +%s)
  compose stop "$s" >/dev/null 2>&1
  took=$(( $(date +%s) - started ))
  exit_code="$(docker inspect "$id" --format '{{.State.ExitCode}}')"
  # 137 is SIGKILL: the grace period ran out.
  if [[ "$exit_code" != 137 ]]; then pass "$s stops on SIGTERM in ${took}s (exit $exit_code)"; else fail "$s was killed after ${took}s"; fi
done

fi # the piece `server` ends here

if runs_here launch gone; then
set +e # here too every check runs and is reported, whatever an earlier one did
# -- 11. the launch on the Google Cloud server (D-111) ----------------------------------
# infra/production/launch.sh, run twice as on markx-server, against this
# machine's Docker, with stand-ins for Google (its storage API and metadata
# server: apps/api/tests/standins/gcs.py), Telegram (telegram.py) and Let's
# Encrypt (a certificate authority made here; certbot's challenge is really
# fetched through the proxy over HTTP). MARKX_ENV stays local (the stand-ins'
# addresses are refused on a real server); everything else is what the
# script does there: Google with no key, the bot check off, the backup's
# retention check, the real launch's memory limits.

section "the launch script (D-111), twice, with stand-ins for Google, Telegram and Let's Encrypt"
if [[ -n "$piece" ]]; then
  # The pieces beside this one fetch them too.
  MARKX_RELEASE=none fetch postgres proxy
fi
compose --profile migrate down -v --remove-orphans >/dev/null 2>&1 || true
unset MARKX_PROXY_SOURCE_DIR # the launch has a copy of the code of its own
launch="$work/launch"; mkdir -p "$launch"
launch_etc="$launch/etc"; launch_recovery="$launch/recovery"
launch_host="127-0-0-1.sslip.io"
project_number=123456789012
python_image="$(sed -n 's/^ARG PYTHON_IMAGE=//p' "$repo/apps/api/Dockerfile")"
standins_net=markx-rehearsal-standins
launch_token="7000000001:REHEARSAL-$(random)"
launch_chat=-1009876543210
printf '%s\n' "$launch_token" > "$launch/telegram-token"; chmod 644 "$launch/telegram-token"
install -d -m 700 "$launch_etc" "$launch_etc/secrets"
install -m 600 "$launch/telegram-token" "$launch_etc/secrets/telegram-bot-token"
docker network create "$standins_net" >/dev/null
docker run -d --rm --name markx-rehearsal-google --network "$standins_net" -p 127.0.0.1:18090:8080 \
  -v "$repo/apps/api/tests/standins:/standins:ro" "$python_image" python /standins/gcs.py \
  --listen 0.0.0.0:8080 --public-url http://markx-rehearsal-google:8080 \
  --bucket "markx-files-$project_number:read-write" --bucket "markx-pictures-$project_number:read-write:public" \
  --bucket "markx-backups-$project_number:add-read:retention=44d" \
  --external-ip 127.0.0.1 --project-number "$project_number" >/dev/null
docker run -d --rm --name markx-rehearsal-telegram --network "$standins_net" \
  -v "$repo/apps/api/tests/standins:/standins:ro" -v "$launch/telegram-token:/run/token:ro" \
  "$python_image" python /standins/telegram.py --listen 0.0.0.0:8081 --token-file /run/token \
  --username markx_rehearsal_bot --chat="$launch_chat" >/dev/null
for _ in $(seq 1 30); do curl -fsS --noproxy '*' -o /dev/null -H 'Metadata-Flavor: Google' \
  http://127.0.0.1:18090/computeMetadata/v1/project/numeric-project-id 2>/dev/null && break; sleep 1; done

# Let's Encrypt's stand-in: a certificate authority of this run, and a
# certbot that asks the proxy for the challenge over HTTP first, as Let's
# Encrypt does, and keeps a certificate that is not yet due.
ca="$launch/ca"; mkdir -p "$ca"
openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj "/CN=MarkX rehearsal CA" \
  -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign" \
  -keyout "$ca/ca.key" -out "$ca/ca.crt" 2>/dev/null
cat > "$launch/certbot" <<STANDIN
#!/usr/bin/env bash
set -euo pipefail
echo "\$*" >> "$launch/certbot.calls"
hook=""; webroot=""; domain=""; names=(); keep=0
while (( \$# )); do
  case "\$1" in
    --deploy-hook) hook="\$2"; shift 2 ;; -w) webroot="\$2"; shift 2 ;; -d) names+=("\$2"); shift 2 ;;
    --cert-name) domain="\$2"; shift 2 ;;
    --keep-until-expiring) keep=1; shift ;; *) shift ;;
  esac
done
sign() { # lineage: a certificate for the names that its request was made with
  openssl x509 -req -in "\$1/req.csr" -CA "$ca/ca.crt" -CAkey "$ca/ca.key" -CAcreateserial \
    -days 90 -extfile "\$1/ext" -out "\$1/fullchain.pem" 2>/dev/null
}
# Asked to renew, it renews every certificate that it has, and runs the hook once for each.
if (( ! \${#names[@]} )); then
  for lineage in "$launch"/letsencrypt/live/*; do sign "\$lineage"; RENEWED_LINEAGE="\$lineage" sh -c "\$hook"; done
  exit 0
fi
domain="\${domain:-\${names[0]}}"
lineage="$launch/letsencrypt/live/\$domain"
# Let's Encrypt gives none today, for a domain (D-197).
if [[ -f "$launch/no-certificate" && "\${#names[@]}" == 2 ]]; then echo "certbot stand-in: too many certificates" >&2; exit 1; fi
if (( keep )) && [[ -f "\$lineage/fullchain.pem" ]] && openssl x509 -in "\$lineage/fullchain.pem" -noout -checkend \$((30 * 86400)) >/dev/null; then
  echo "certbot stand-in: not yet due"; exit 0
fi
challenge="rehearsal-\$(head -c 8 /dev/urandom | od -An -tx1 | tr -d ' \n')"
mkdir -p "\$webroot/.well-known/acme-challenge"
echo "\$challenge" > "\$webroot/.well-known/acme-challenge/\$challenge"
chmod -R a+rX "\$webroot"
for name in "\${names[@]}"; do
  got="\$(curl -fsS --noproxy '*' -H "Host: \$name" "http://127.0.0.1:$http_port/.well-known/acme-challenge/\$challenge")"
  [[ "\$got" == "\$challenge" ]] || break
done
rm -f "\$webroot/.well-known/acme-challenge/\$challenge"
[[ "\$got" == "\$challenge" ]] || { echo "certbot stand-in: the challenge was not served" >&2; exit 1; }
mkdir -p "\$lineage"
openssl req -newkey rsa:2048 -nodes -subj "/CN=\$domain" -keyout "\$lineage/privkey.pem" -out "\$lineage/req.csr" 2>/dev/null
printf 'subjectAltName=%s\nbasicConstraints=CA:FALSE\nextendedKeyUsage=serverAuth\n' "\$(printf 'DNS:%s,' "\${names[@]}" | sed 's/,\$//')" > "\$lineage/ext"
sign "\$lineage"
RENEWED_LINEAGE="\$lineage" sh -c "\$hook"
STANDIN
chmod 700 "$launch/certbot"

# The code "from main": this checkout's tracked files, as a repository of
# the rehearsal's own (git refuses another user's checkout to root).
source_repo="$launch/source"; mkdir -p "$source_repo"
tar -C "$repo" --exclude=.git --exclude=node_modules --exclude=.venv --exclude=.next \
  --exclude=__pycache__ --exclude=.mypy_cache --exclude=.ruff_cache --exclude=.pytest_cache \
  --exclude=var -cf - . | tar -C "$source_repo" -xf -
git -C "$source_repo" init -q -b main
git -C "$source_repo" add -A
git -C "$source_repo" -c user.name=rehearsal -c user.email=rehearsal@markx.invalid commit -q -m "the code from main"

# D-194: where ready-made images would be. Nobody answers there yet, so the first launches build here. The
# stand-in for GitHub's program knows what was signed from a list; section 12 writes it.
ready_place="localhost:18479/markx"
signed_list="$launch/signed"; : > "$signed_list"
cat > "$launch/proves" <<STANDIN
#!/usr/bin/env bash
# Asked like \`gh attestation verify oci://NAME:COMMIT ... --source-digest COMMIT ...\`, and answers like it.
image="\${3#oci://}"; name="\${image%:*}"; tag="\${image##*:}"; said="\$(mktemp)"
[[ " \$* " == *" --source-ref refs/heads/main "* && " \$* " == *" --source-digest \$tag "* ]] || exit 9
if ! curl -fsS --noproxy '*' -o "\$said" -H 'Accept: application/vnd.docker.distribution.manifest.v2+json' \\
    -H 'Accept: application/vnd.oci.image.manifest.v1+json' -H 'Accept: application/vnd.oci.image.index.v1+json' \\
    "http://\${name%%/*}/v2/\${name#*/}/manifests/\$tag" 2>/dev/null; then
  echo "Error: failed to fetch remote image" >&2; exit 1
fi
content="\$(sha256sum < "\$said" | cut -d' ' -f1)"; rm -f "\$said"
grep -qxF "\$name \$content \$tag" "$signed_list" || { echo "Error: verifying with issuer" >&2; exit 1; }
echo "\$name \$content"
STANDIN
chmod 755 "$launch/proves"

# The production file and the stand-ins' network only (no MinIO here); the
# build's certificate authority where the builder needs one.
launch_overrides="$here/compose.standins.yaml"
[[ -n "${MARKX_BUILD_CA:-}" ]] && launch_overrides+=":$here/compose.build-ca.yaml"
# D-199: the launch gives each part its share of the machine. Whatever this one has, it plays an e2-small.
a_machine_with() { printf 'MemTotal:  %s kB\nMemFree: 1 kB\n' "$(( $1 * 1024 ))" > "$launch/meminfo"; }
a_machine_with 1990
launch_env=(
  MARKX_LAUNCH_MEMINFO="$launch/meminfo" MARKX_LAUNCH_PROCESSORS=2
  MARKX_LAUNCH_REHEARSAL=1 MARKX_LAUNCH_ENV=local MARKX_DEPLOY_REHEARSAL=1
  MARKX_LAUNCH_REPOSITORY="$source_repo" MARKX_LAUNCH_BRANCH=main MARKX_LAUNCH_DIR="$launch/opt-markx"
  MARKX_LAUNCH_CONFIG_DIR="$launch_etc" MARKX_LAUNCH_RECOVERY_DIR="$launch_recovery"
  MARKX_LAUNCH_LOG_DIR="$launch/log" MARKX_LAUNCH_ACME_DIR="$launch/acme" MARKX_LAUNCH_BACKUP_DIR="$launch/backups"
  MARKX_LAUNCH_SKIP_DNS_CHECK=1 MARKX_LAUNCH_SKIP_APT=1
  MARKX_LAUNCH_METADATA_URL=http://127.0.0.1:18090 MARKX_LAUNCH_STORAGE_URL=http://127.0.0.1:18090
  MARKX_LAUNCH_INSIDE_URL=http://markx-rehearsal-google:8080
  MARKX_LAUNCH_TELEGRAM_API_URL=http://markx-rehearsal-telegram:8081
  MARKX_LAUNCH_HTTP_PORT="$http_port" MARKX_LAUNCH_HTTPS_PORT="$https_port" MARKX_LAUNCH_BIND=127.0.0.1
  MARKX_LAUNCH_IMAGE_PREFIX="$prefix" MARKX_LAUNCH_CACERT="$ca/ca.crt"
  MARKX_CERTBOT_COMMAND="$launch/certbot" MARKX_SYSTEMD_DIR="$launch/systemd"
  MARKX_LETSENCRYPT_DIR="$launch/letsencrypt" MARKX_RESOLVE_COMMAND="$launch/leads-to"
  MARKX_COMPOSE_OVERRIDE="$launch_overrides"
  MARKX_READY_IMAGES="$ready_place" MARKX_PROVING_PROGRAM="$launch/proves"
  MARKX_DEPENDENCY_SERVICES=postgres MARKX_COMPOSE_ENV= MARKX_RELEASE=
)
run_launch() { # output file
  env "${launch_env[@]}" bash "$source_repo/infra/production/launch.sh" > "$1" 2>&1
}
launch_compose() {
  local files=(-f "$launch/opt-markx/infra/production/compose.yaml" -f "$here/compose.standins.yaml")
  [[ -n "${MARKX_BUILD_CA:-}" ]] && files+=(-f "$here/compose.build-ca.yaml")
  MARKX_RELEASE="$(git -C "$launch/opt-markx" rev-parse --short=12 HEAD)" \
    docker compose "${files[@]}" --env-file "$launch_etc/compose.env" "$@"
}
launch_secrets() { # every secret the launch made, and the token: none may be printed
  printf '%s\n' "$launch_token"
  sed -n -E 's/^(POSTGRES_PASSWORD|MARKX_DB_[A-Z]+_PASSWORD|MARKX_SECRET_KEY|MARKX_ENCRYPTION_KEY|MARKX_PUSH_KEY|MARKX_TELEGRAM_WEBHOOK_SECRET|PGPASSWORD)=//p' \
    "$launch_etc"/*.env | sort -u
  cut -d: -f2 "$launch_etc/backup-signing.key" "$launch_recovery"/*.key 2>/dev/null
}
prints_no_secret() { # file...
  local secret
  while IFS= read -r secret; do
    [[ -z "$secret" ]] && continue
    if grep -qF -- "$secret" "$@"; then return 1; fi
  done < <(launch_secrets)
}

# D-112: the code cloned by the one-line launch command where root's umask
# is 077, as on markx-server on 2 December 2026: every file readable by root
# only. The launch must still start every container, whose users read it.
(umask 077; git clone -q --branch main "$source_repo" "$launch/opt-markx")
[[ "$(stat -c %a "$launch/opt-markx/apps/api/markx/main.py")" == 600 ]] \
  && pass "the launch's checkout is cloned with umask 077 (files readable by root only)" \
  || fail "the strict checkout: $(stat -c %a "$launch/opt-markx/apps/api/markx/main.py")"

if run_launch "$work/launch-1.txt"; then
  pass "the launch script's first run: code from main, settings and secrets, deploy, certificate, Telegram, checks"
else
  fail "the launch script's first run"; tail -40 "$work/launch-1.txt"; tail -60 "$launch"/log/*.log 2>/dev/null
fi
grep -q "$brand launch: DONE" "$work/launch-1.txt" && grep -q "$brand_am ማስጀመሪያ፦ ተጠናቋል" "$work/launch-1.txt" \
  && grep -q "አድራሻ          https://$launch_host" "$work/launch-1.txt" \
  && grep -q "ጣቢያው           በHTTPS ዝግጁ ነው" "$work/launch-1.txt" \
  && grep -q "ሰርተፊኬት         አሁን ተሰጥቷል" "$work/launch-1.txt" \
  && grep -q "ቴሌግራም          ዌብሁኩ ለ@markx_rehearsal_bot ተዘጋጅቷል" "$work/launch-1.txt" \
  && grep -q "^== the code from main  /  ኮዱ ከmain" "$work/launch-1.txt" \
  && pass "it prints a short summary, and every step, in English and Amharic" \
  || fail "summary: $(tail -5 "$work/launch-1.txt")"
grep -q "images        BUILT HERE: GitHub has no images of this commit, has not signed them, keeps them closed, or did not answer" "$work/launch-1.txt" \
  && pass "no ready-made images: the server built them itself, and says so and why (D-194)" \
  || fail "images in the summary: $(grep images "$work/launch-1.txt")"
check "the first run printed no secret, nor did its log" prints_no_secret "$work/launch-1.txt" "$launch"/log/*.log
code_is_readable() {
  [[ "$(stat -c %a "$launch/opt-markx/apps/api/markx/main.py")" == 644 ]] \
    && [[ -z "$(find "$launch/opt-markx" ! -type l \( ! -perm -o=r -o -perm /go=w \) -print -quit)" ]]
}
check "D-112: the launch made the strict checkout readable by all, writable by none but its owner" code_is_readable
# The summary as the architect sees it (checked above to hold no secret).
sed -n "/^$brand launch: DONE/,\$p" "$work/launch-1.txt" | sed 's/^/      | /'
grep -q "address       https://$launch_host" "$work/launch-1.txt" \
  && pass "the address is the sslip.io name of the server's IP ($launch_host)" || fail "address in the summary"
grep -q "site          ready over HTTPS" "$work/launch-1.txt" \
  && pass "the site is ready over HTTPS at that name, through the proxy" || fail "site in the summary"
https_launch() { curl -sS --noproxy '*' --cacert "$ca/ca.crt" --resolve "$launch_host:$https_port:127.0.0.1" "$@"; }
[[ "$(https_launch "https://$launch_host:$https_port/api/v1/healthz/ready")" == *'"storage":"up"'* ]] \
  && pass "readiness through the proxy: the files are in Google (the stand-in), storage up" \
  || fail "readiness: $(https_launch "https://$launch_host:$https_port/api/v1/healthz/ready")"
issuer="$(openssl s_client -connect "127.0.0.1:$https_port" -servername "$launch_host" </dev/null 2>/dev/null | openssl x509 -noout -issuer 2>/dev/null)"
[[ "$issuer" == *"MarkX rehearsal CA"* ]] && grep -q "certificate   issued now" "$work/launch-1.txt" \
  && pass "the real certificate replaced the temporary one, after the challenge was served over HTTP" \
  || fail "certificate: $issuer"
grep -q -- "--register-unsafely-without-email --keep-until-expiring" "$launch/certbot.calls" \
  && pass "Let's Encrypt is asked without an email address, never for a certificate not yet due" \
  || fail "certbot calls: $(cat "$launch/certbot.calls")"
webhook="$(docker logs markx-rehearsal-telegram 2>&1 | tail -1)"
# D-203: the key for news on phones is made here, in a file that only root reads, and the API has it.
push_key="$(sed -n 's/^MARKX_PUSH_KEY=//p' "$launch_etc/push.env" 2>/dev/null)"
[[ ${#push_key} -eq 44 && "$(stat -c '%u %a' "$launch_etc/push.env")" == "0 600" ]] \
  && ! grep -q MARKX_PUSH_KEY "$launch_etc/api.env" \
  && [[ "$(https_launch "https://$launch_host:$https_port/api/v1/phone")" == *'"key":"B'* ]] \
  && pass "the key for news on phones: made once, readable by root alone, and phones get its public half" \
  || fail "the key for news on phones: ${#push_key} signs, $(https_launch "https://$launch_host:$https_port/api/v1/phone")"
secret_now="$(sed -n 's/^MARKX_TELEGRAM_WEBHOOK_SECRET=//p' "$launch_etc/api.env")"
if grep -q "telegram      webhook set for @markx_rehearsal_bot at https://$launch_host/api/v1/telegram/webhook" "$work/launch-1.txt" \
   && [[ "$(sed -n 's/^MARKX_TELEGRAM_BOT_USERNAME=//p' "$launch_etc/api.env")" == markx_rehearsal_bot ]] \
   && [[ ${#secret_now} -eq 48 ]]; then
  pass "Telegram: the bot's name asked of Telegram, the webhook registered at the sslip.io address"
else
  fail "Telegram setup: $(grep telegram "$work/launch-1.txt") $webhook"
fi
grep -q "bot check     OFF (the founder's launch decision, PROVISIONAL P-111-1)" "$work/launch-1.txt" \
  && [[ "$(launch_compose exec -T api printenv MARKX_BOT_CHECK_PROVIDER 2>/dev/null)" == off ]] \
  && [[ "$(launch_compose exec -T web printenv MARKX_BOT_CHECK_PROVIDER 2>/dev/null)" == off ]] \
  && pass "the bot check is off for the API and the web app alike, from compose.env, and said so" \
  || fail "the bot check setting"
if grep -q "backups       a verified set in gs://markx-backups-$project_number" "$work/launch-1.txt" \
   && grep -q "MARKX_BACKUP_REQUIRE_OBJECT_LOCK=1" "$launch_etc/backup.env" \
   && grep -q "MARKX_BACKUP_DESTINATION=gcs" "$launch_etc/backup.env" \
   && ! grep -q "ACCESS_KEY" "$launch_etc/backup.env" "$launch_etc/api.env"; then
  pass "a verified backup set in the Google backup bucket, its 44-day retention accepted, no key anywhere"
else
  fail "backups: $(grep backups "$work/launch-1.txt")"
fi
[[ "$(stat -c '%u %a' "$launch_etc/api.env")" == "0 600" && "$(stat -c '%u %a' "$launch_etc/backup-signing.key")" == "999 400" ]] \
  && compgen -G "$launch_recovery/recovery-*.key" >/dev/null \
  && ! grep -rlq "MARKX-BACKUP-RECOVERY-KEY" "$launch_etc" \
  && grep -q "ACTION        the backup RECOVERY key is still on this server" "$work/launch-1.txt" \
  && pass "secrets root's alone; the recovery key outside /etc/markx, and the summary asks for it to leave" \
  || fail "secret files and the recovery key"
# D-150: what the closing words say of the alarms is asked of Telegram, and names no chat.
grep -q "alerts        OFF: only to the log until a Telegram chat is set" "$work/launch-1.txt" \
  && grep -q "ማንቂያዎች         ጠፍተዋል" "$work/launch-1.txt" \
  && pass "without a chat the closing words say that the alarms are off, in English and Amharic" \
  || fail "alerts, off: $(grep alerts "$work/launch-1.txt")"
all_limits() { # -> total and counted
total=0; counted=0
for s in postgres api worker web proxy backup; do
  id="$(launch_compose ps -q "$s" 2>/dev/null)"
  [[ -n "$id" ]] || { echo "      memory  $s: no container"; continue; }
  limit="$(docker inspect "$id" --format '{{.HostConfig.Memory}}')"
  used="$(docker stats --no-stream --format '{{.MemUsage}}' "$id" 2>/dev/null | cut -d/ -f1)"
  echo "      memory  $s: limit $((limit / 1048576)) MiB, using ${used:-?}"
  total=$(( total + limit )); counted=$(( counted + 1 ))
done
}
all_limits
(( counted == 6 && total > 0 && total <= 2000 * 1048576 )) \
  && pass "the long-running services' memory limits add up to $((total / 1048576)) MiB (an e2-small has 2 GB and 4 GB of swap)" \
  || fail "memory limits: $counted of 6 services running, $((total / 1048576)) MiB in all"

# What both pieces need: a mail server, a domain, and how the site is asked at either address.
# A mail server that takes mail only encrypted (STARTTLS) and signed in, with
# a certificate of this run's authority for its own name.
mail_host=mail.markx-rehearsal.test
mail_box=notify@markx-rehearsal.test
mail_reader=founder@example.com
# Sixteen letters, as an app password is; api.env gets them as they are shown
# to people, in groups of four.
mail_pw="$(head -c 400 /dev/urandom | base64 -w0 | tr -dc 'a-z' | cut -c1-16)"
mail_pw_shown="${mail_pw:0:4} ${mail_pw:4:4} ${mail_pw:8:4} ${mail_pw:12:4}"
mail="$launch/mail"; mkdir -p "$mail/taken"; chmod 777 "$mail/taken"
printf '%s\n' "$mail_pw" > "$mail/password"
openssl req -newkey rsa:2048 -nodes -subj "/CN=$mail_host" -keyout "$mail/key.pem" -out "$mail/req.csr" 2>/dev/null
printf 'subjectAltName=DNS:%s\nbasicConstraints=CA:FALSE\nextendedKeyUsage=serverAuth\n' "$mail_host" > "$mail/ext"
openssl x509 -req -in "$mail/req.csr" -CA "$ca/ca.crt" -CAkey "$ca/ca.key" -CAcreateserial \
  -days 30 -extfile "$mail/ext" -out "$mail/certificate.pem" 2>/dev/null
cp "$ca/ca.crt" "$mail/authority.pem"
chmod 644 "$mail/key.pem" "$mail/certificate.pem" "$mail/authority.pem" "$mail/password"
docker run -d --rm --name markx-rehearsal-mail --network "$standins_net" --network-alias "$mail_host" \
  -v "$repo/apps/api/tests/standins:/standins:ro" -v "$mail:/mail" "$python_image" \
  python /standins/smtp.py --listen 0.0.0.0:587 --address "$mail_box" --password-file /mail/password \
  --certificate /mail/certificate.pem --key /mail/key.pem --mail-dir /mail/taken >/dev/null
for _ in $(seq 1 30); do docker logs markx-rehearsal-mail 2>&1 | grep -q "mail stand-in on" && break; sleep 1; done
own=abuvo-rehearsal.test
: > "$launch/names"
cat > "$launch/leads-to" <<STANDIN
#!/usr/bin/env bash
# Where a name leads, from a list that the rehearsal writes: the world's name servers know no such name.
sed -n "s/^\$1 //p" "$launch/names"
STANDIN
chmod 755 "$launch/leads-to"
launch_deploy() { env "${launch_env[@]}" MARKX_COMPOSE_ENV="$launch_etc/compose.env" MARKX_LAUNCH_CACERT="$ca/ca.crt" \
  "$launch/opt-markx/infra/production/deploy.sh" "$@"; }
at() { # address, path, curl's options...
  local name="$1" path="$2"; shift 2
  curl -sS --noproxy '*' --cacert "$ca/ca.crt" --resolve "$name:$https_port:127.0.0.1" "$@" "https://$name:$https_port$path"
}
site_is_at() { [[ "$(sed -n 's/^MARKX_SITE_HOSTNAME=//p' "$launch_etc/compose.env")" == "$1" ]] \
  && [[ "$(at "$1" /api/v1/healthz/ready)" == *'"status":"ready"'* ]]; }
fi # what the pieces `launch` and `gone` share ends here

if runs_here launch; then
# Twice: nothing made again, nothing overwritten, the same certificate. The chat of the
# alarms is written in by hand between the two, as the architect does (D-150).
sed -i '/^MARKX_ALERT_TELEGRAM_CHAT_ID=/d' "$launch_etc/api.env"
printf '%s\n' "MARKX_ALERT_TELEGRAM_CHAT_ID=$launch_chat" >> "$launch_etc/api.env"
before="$(sha256sum "$launch_etc"/*.env "$launch_etc"/backup-*.key | sort)"
certificate_before="$(openssl x509 -in "$launch_etc/tls/fullchain.pem" -noout -serial)"
recovery_before="$(ls "$launch_recovery")"
if run_launch "$work/launch-2.txt"; then
  pass "the launch script's second run succeeds"
else
  fail "the launch script's second run"; tail -40 "$work/launch-2.txt"
fi
grep -q "made now      nothing: every setting and secret was already there" "$work/launch-2.txt" \
  && [[ "$(sha256sum "$launch_etc"/*.env "$launch_etc"/backup-*.key | sort)" == "$before" ]] \
  && [[ "$(ls "$launch_recovery")" == "$recovery_before" ]] \
  && pass "run twice: no setting, secret or key is made again or changed" || fail "the second run changed settings"
[[ "$(openssl x509 -in "$launch_etc/tls/fullchain.pem" -noout -serial)" == "$certificate_before" ]] \
  && grep -q "certificate   kept (not yet due)" "$work/launch-2.txt" \
  && pass "run twice: the certificate is kept, not ordered again" || fail "the certificate after the second run"
grep -q "site          ready over HTTPS" "$work/launch-2.txt" && pass "run twice: the site is still ready" \
  || fail "site after the second run"
grep -q "alerts        ON: they reach a Telegram chat" "$work/launch-2.txt" \
  && grep -q "ማንቂያዎች         በርተዋል" "$work/launch-2.txt" \
  && ! grep -qF -e "$launch_chat" "$work/launch-2.txt" "$launch"/log/*.log \
  && pass "with a chat they say that the alarms reach Telegram, and neither they nor the log name it" \
  || fail "alerts, on: $(grep alerts "$work/launch-2.txt")"
check "the second run printed no secret, nor did its log" prints_no_secret "$work/launch-2.txt" "$launch"/log/*.log
env "${launch_env[@]}" MARKX_COMPOSE_ENV="$launch_etc/compose.env" "$launch/opt-markx/infra/production/deploy.sh" status \
  > "$work/launch-status.txt" 2>&1 || true
grep -q "THE 'ARE YOU A PERSON' CHECK (TURNSTILE) IS OFF" "$work/launch-status.txt" \
  && grep -q "«ሰው ነዎት?» የሚለው ማረጋገጫ (Turnstile) ጠፍቷል" "$work/launch-status.txt" \
  && pass "deploy.sh status says the check is off, in English and Amharic" || fail "deploy.sh status banner"

# -- 12. email on that server (D-122), as docs/DEPLOYMENT.md, "Email", says ------------------

section "email (D-122): the four settings by hand, a test email, the launch once more"
offers_email() { https_launch "https://$launch_host:$https_port/api/v1/auth/email"; }
[[ "$(offers_email)" == *'"on":false'* ]] && pass "email is off after the launch: the site offers no link by email" \
  || fail "email after the launch: $(offers_email)"
# Only this run's authority vouches for the stand-in: given to the test
# email's container alone, as a real mail server's is in every system.
cat > "$launch/compose.mail.yaml" <<MAIL
services:
  worker:
    environment:
      SSL_CERT_FILE: /run/rehearsal/authority.pem
    volumes:
      - $mail/authority.pem:/run/rehearsal/authority.pem:ro
MAIL
email_test() { # output file
  env "${launch_env[@]}" MARKX_COMPOSE_ENV="$launch_etc/compose.env" \
    MARKX_COMPOSE_OVERRIDE="$launch_overrides:$launch/compose.mail.yaml" \
    "$launch/opt-markx/infra/production/deploy.sh" email-test "$mail_reader" > "$1" 2>&1
}
says_no_mail_secret() { # file: neither the app password, nor the mailbox, nor the reader's address
  ! grep -qF -e "$mail_pw" -e "$mail_pw_shown" -e "$mail_box" -e "$mail_reader" "$1" && prints_no_secret "$1"
}
# The architect's four lines, in single quotes as the guide's command writes
# them, first with a wrong password. Without the quotes Compose would take
# $Words for a variable, print its name and change the password.
cat >> "$launch_etc/api.env" <<EOF
MARKX_EMAIL_ADDRESS='$mail_box'
MARKX_EMAIL_SMTP_SERVER='$mail_host'
MARKX_EMAIL_SMTP_PORT='587'
MARKX_EMAIL_SMTP_PASSWORD='not\$Words of the #app password'
EOF
if email_test "$work/email-wrong.txt"; then
  fail "email-test passed with a wrong app password"
else
  grep -q "NOT SENT: the mail server does not accept the mailbox and its app password" "$work/email-wrong.txt" \
    && ! compgen -G "$mail/taken/*.eml" >/dev/null && says_no_mail_secret "$work/email-wrong.txt" \
    && ! grep -qF -e "Words" -e "#app" "$work/email-wrong.txt" \
    && pass "with a wrong app password the test email says so and what to do, and nothing is sent" \
    || { fail "email-test with a wrong app password"; cat "$work/email-wrong.txt"; }
fi
sed -i "s|^MARKX_EMAIL_SMTP_PASSWORD=.*|MARKX_EMAIL_SMTP_PASSWORD='$mail_pw_shown'|" "$launch_etc/api.env"
if email_test "$work/email-sent.txt" && grep -q "^SENT: the mail server took the test email" "$work/email-sent.txt" \
   && grep -q "email-test: PASSED" "$work/email-sent.txt" && says_no_mail_secret "$work/email-sent.txt"; then
  pass "with the four settings the test email is taken, encrypted and signed in; no address or password is printed"
else
  fail "email-test"; cat "$work/email-sent.txt"; docker logs markx-rehearsal-mail 2>&1 | tail -20
fi
if docker run --rm -v "$mail:/mail:ro" "$python_image" python -c '
import email, glob, sys
from email import policy
box, reader = sys.argv[1:]
(name,) = glob.glob("/mail/taken/*.eml")
message = email.message_from_bytes(open(name, "rb").read(), policy=policy.default)
text = message.get_body(("plain",)).get_content()
assert message["From"].addresses[0].addr_spec == box and message["To"].addresses[0].addr_spec == reader
assert "This is a test email from '"$brand"'" in text and "የሙከራ ኢሜይል" in text
assert "Test email" in message["Subject"] and "የሙከራ ኢሜይል" in message["Subject"]
' "$mail_box" "$mail_reader"; then
  pass "one email arrived: from the mailbox in api.env, to the address given, in English and Amharic"
else
  fail "the email the stand-in took"
fi
# As the guide says: the launch once more starts the site with them.
before="$(sha256sum "$launch_etc/api.env" "$launch_etc/push.env")"
if run_launch "$work/launch-3.txt" && [[ "$(sha256sum "$launch_etc/api.env" "$launch_etc/push.env")" == "$before" ]]; then
  pass "the launch, run once more, keeps the four lines as they are"
else
  fail "the launch after the email settings"; tail -40 "$work/launch-3.txt"
fi
[[ "$(offers_email)" == *'"on":true'* ]] && pass "and the site now offers links by email" \
  || fail "email after the third run: $(offers_email)"
check "the third run printed no secret, nor did its log" prints_no_secret "$work/launch-3.txt" "$launch"/log/*.log
launch_compose logs > "$work/launch-containers.txt" 2>&1 || true
if grep -qF -e "$mail_pw" -e "$mail_pw_shown" -e "$mail_box" "$work/launch-3.txt" "$launch"/log/*.log "$work/launch-containers.txt"; then
  fail "a log holds the app password or the mailbox"
else
  pass "no log of the launch or of a container holds the app password or the mailbox"
fi

# -- 11b. the site's own domain (D-197), as docs/runbooks/the-domain.md says -----------------

section "the domain (D-197): a name that leads nowhere yet, a certificate that does not come, the move, and back"
settings_before="$(sha256sum "$launch_etc/api.env" "$launch_etc/tls/fullchain.pem")"
status=0; launch_deploy domain "https://www.$own/" > "$work/domain-1.txt" 2>&1 || status=$?
[[ "$status" == 3 ]] && grep -q "^domain: NOT YET: $own leads nowhere yet.* must say 127.0.0.1.*The site stays at https://$launch_host" "$work/domain-1.txt" \
  && site_is_at "$launch_host" && [[ "$(sha256sum "$launch_etc/api.env" "$launch_etc/tls/fullchain.pem")" == "$settings_before" ]] \
  && pass "a name that leads nowhere yet: one line says why, and the site stays where it is, as it is" \
  || { fail "the domain that leads nowhere"; cat "$work/domain-1.txt"; }
printf '%s 127.0.0.1\n' "$own" "www.$own" > "$launch/names"
: > "$launch/no-certificate"
if run_launch "$work/launch-domain.txt" && grep -q "domain        NOT YET: Let's Encrypt gave no certificate for $own" "$work/launch-domain.txt" \
   && grep -q "address       https://$launch_host" "$work/launch-domain.txt" && site_is_at "$launch_host"; then
  pass "a certificate that does not come: the launch goes on, says why, and the site stays at the address before"
else
  fail "the launch without the domain's certificate"; tail -40 "$work/launch-domain.txt"
fi
rm -f "$launch/no-certificate"
if launch_deploy domain apply > "$work/domain-2.txt" 2>&1 && grep -q "^domain: https://$own since now" "$work/domain-2.txt" && site_is_at "$own"; then
  pass "when both are there the site moves: it is ready at its domain, with a certificate for it"
else
  fail "the move to the domain"; cat "$work/domain-2.txt"; launch_compose logs --tail 30 proxy
fi
leads_to() { # from, path, wanted
  local got; got="$(at "$1" "$2" -o /dev/null -w '%{http_code} %{redirect_url}')"
  [[ "$got" == "302 https://$own$3" ]] || { echo "      $1$2 -> $got"; return 1; }
  # A browser that kept it would go round in a circle after a way back.
  at "$1" "$2" -D - -o /dev/null | grep -qi '^cache-control: no-store' || { echo "      $1$2 may be kept"; return 1; }
}
leads_to "$launch_host" "/am/track/01a2?expires=1&signature=a%2Bb" "/am/track/01a2?expires=1&signature=a%2Bb" \
  && leads_to "$launch_host" "/en/confirm-email?token=x" "/en/confirm-email?token=x" \
  && leads_to "www.$own" "/am/p/x" "/am/p/x" \
  && pass "each link of before leads to the same page at the domain, letter for letter, and so does www." || fail "the links of before"
said="$(at "$launch_host" /api/v1/auth/email -X POST -d '{}' -w ' %{http_code}')"
[[ "$said" == *site_moved*'"en":"The site has a new address now.'*'"am":"ድረ-ገጹ አዲስ አድራሻ አለው።'*" 409" ]] && pass "a page that was open while the site moved is told so, in both languages" || fail "the open page: $said"
said="$(at "$launch_host" /api/v1/telegram/webhook -X POST -H 'Content-Type: application/json' \
  -H "X-Telegram-Bot-Api-Secret-Token: $secret_now" -d '{"update_id": 1}' -o /dev/null -w '%{http_code}')"
[[ "$said" == 200 ]] && [[ "$(at "$launch_host" /api/v1/healthz/ready)" == *ready* ]] \
  && pass "what Telegram still sends to the address before arrives, and whoever looks there from outside is answered" \
  || fail "the webhook at the address before: $said"
grep -q "webhook set for @markx_rehearsal_bot at https://$own/api/v1/telegram/webhook" "$work/domain-2.txt" \
  && pass "Telegram was told the new address" || fail "Telegram's address: $(grep -i telegram "$work/domain-2.txt")"
[[ "$(at "$own" /en -D - -o /dev/null | grep -i '^set-cookie')" != *"Domain="* ]] \
  && [[ "$(at "$own" /robots.txt)" != *Disallow:\ /* ]] && at "$own" /en | grep -q "https://$own" \
  && pass "links on the pages say the domain, and no cookie is for more than this one address" || fail "the pages at the domain"
certificates="$(grep -c . "$launch/certbot.calls")"
before="$(sha256sum "$launch_etc"/*.env)"
if run_launch "$work/launch-at-home.txt" && [[ "$(sha256sum "$launch_etc"/*.env)" == "$before" ]] && site_is_at "$own" \
   && grep -q "address       https://$own" "$work/launch-at-home.txt" && grep -q "domain        https://$own; https://www.$own and https://$launch_host lead there" "$work/launch-at-home.txt" \
   && grep -q "site          ready over HTTPS" "$work/launch-at-home.txt" && grep -q "certificate   kept (not yet due)" "$work/launch-at-home.txt"; then
  pass "the launch, run once more, keeps the site at its domain and changes no setting (certbot was asked $(( $(grep -c . "$launch/certbot.calls") - certificates )) times)"
else
  fail "the launch at the domain"; tail -50 "$work/launch-at-home.txt"; diff <(echo "$before") <(sha256sum "$launch_etc"/*.env) || true
fi
launch_deploy search-engines open > "$work/search-1.txt" 2>&1 && [[ "$(launch_compose exec -T web printenv MARKX_SEARCH_ENGINES)" == allow ]] \
  && [[ "$(launch_compose exec -T api printenv MARKX_SEARCH_ENGINES)" == allow ]] \
  && pass "one word opens the site for search engines, at the domain" || { fail "search-engines open"; cat "$work/search-1.txt"; }
if launch_deploy certificate renew > "$work/domain-renew.txt" 2>&1 && site_is_at "$own" && leads_to "$launch_host" /en /en; then
  pass "both certificates are renewed as before"
else fail "renewal with two certificates"; tail -20 "$work/domain-renew.txt"; fi
# The machine goes off in the middle of the way back: the settings name one address, the containers the other.
launch_deploy domain none > "$work/domain-cut.txt" 2>&1 &
for _ in $(seq 300); do [[ "$(sed -n 's/^MARKX_SITE_HOSTNAME=//p' "$launch_etc/compose.env")" == "$launch_host" ]] && break; sleep 0.1; done
pkill -9 -f "infra/production/deploy.sh domain none" || true
wait $! 2>/dev/null || true
while pgrep -f "docker[ -]compose .* up -d --wait" >/dev/null; do sleep 0.5; done
[[ -f "$launch_etc/.move-under-way" ]] && launch_deploy domain apply > "$work/domain-mended.txt" 2>&1; status=$?
[[ "$status" == 3 || "$status" == 0 ]] && grep -q "a move of the site was broken off before: first everything is as it was at https://$own" "$work/domain-mended.txt" \
  && [[ ! -f "$launch_etc/.move-under-way" ]] && grep -q "^domain: none; the site is back at https://$launch_host" "$work/domain-mended.txt" && site_is_at "$launch_host" \
  && launch_deploy domain "$own" > "$work/domain-there.txt" 2>&1 && site_is_at "$own" \
  && pass "a move that was cut in the middle is first put back and then done, and never said to be done before" \
  || { fail "the move that was cut"; tail -20 "$work/domain-cut.txt" "$work/domain-mended.txt"; }
if launch_deploy domain none > "$work/domain-3.txt" 2>&1 && grep -q "^domain: none; the site is back at https://$launch_host" "$work/domain-3.txt" \
   && site_is_at "$launch_host" && [[ "$(at "$own" "/am/orders?x=1" -o /dev/null -w '%{redirect_url}')" == "https://$launch_host/am/orders?x=1" ]] \
   && at "$launch_host" /en -D - -o /dev/null | grep -qi '^x-robots-tag: noindex'; then
  pass "one word leads back: the site is where it was, the domain leads there, and search engines are asked to stay away"
else
  fail "the way back"; cat "$work/domain-3.txt"
fi

# -- 11b2. a bigger machine, and back (D-199) -------------------------------------------------

section "the website hangs: it still runs and answers nobody (D-206)"
# The process that draws the pages is stopped where it stands, as in a loop without an end.
cat > "$work/drawing.cjs" <<'JS'
// Which processes draw pages: the children of the first process of deploy/start.mjs. They are known by that
// alone, for Next.js gives itself another name.
const fs = require("node:fs");
const parent = new Map();
const starts = new Set();
for (const pid of fs.readdirSync("/proc").filter((name) => /^[0-9]+$/.test(name))) {
  try {
    const stat = fs.readFileSync(`/proc/${pid}/stat`, "utf8");
    parent.set(pid, stat.slice(stat.lastIndexOf(")") + 2).split(" ")[1]);
    const [program, ...words] = fs.readFileSync(`/proc/${pid}/cmdline`, "utf8").split("\0");
    if (/(^|\/)node$/.test(program) && words.some((word) => word.endsWith("deploy/start.mjs"))) starts.add(pid);
  } catch {
    // it has ended meanwhile
  }
}
const first = [...starts].filter((pid) => !starts.has(parent.get(pid)));
const drawing = [...parent].filter(([, from]) => first.includes(from)).map(([pid]) => pid);
if (process.env.STOP_THEM) for (const pid of drawing) process.kill(Number(pid), "SIGSTOP");
console.log(drawing.join(" "));
JS
drawing() { launch_compose exec -T "$@" web node - < "$work/drawing.cjs" | tr -d '\r'; }
pages_come() { [[ "$(at "$launch_host" /en)" == *"</html>"* ]]; }
hung="$(drawing --env STOP_THEM=1)"
if [[ -z "$hung" ]]; then
  fail "the process that draws the pages was not found"
else
  for _ in $(seq 40); do sleep 3; now="$(drawing)"; [[ -n "$now" && "$now" != "$hung" ]] && pages_come && break; done
  if [[ -n "$now" && "$now" != "$hung" ]] && pages_come; then pass "a website that hangs is started anew by itself ($hung, now $now)"
  else fail "the website hangs and nobody starts it anew ($hung, $now)"; launch_compose logs --tail 20 web; fi
fi

section "a bigger machine (D-199): the launch gives each part more, and on the small one as much as before"
as_it_was="$(grep -E '^MARKX_.*(MEMORY|CPUS|PIDS|WORKERS|PROCESSES|_DB_.*)=' "$launch_etc/compose.env" | sort)"
a_machine_with 3920
if run_launch "$work/launch-bigger.txt" && all_limits && (( counted == 6 && total > 3200 * 1048576 && total < 3700 * 1048576 )) \
  && [[ "$(launch_compose exec -T postgres psql -U postgres -qAtc 'show max_connections')" == 130 ]] \
  && [[ "$(launch_compose logs api 2>&1 | grep -c 'Started server process')" -ge 2 ]] \
  && [[ "$(launch_compose exec -T web printenv MARKX_WEB_PROCESSES)" == 2 ]] && site_is_at "$launch_host"; then
  pass "on a machine twice as large each part has more: $((total / 1048576)) MiB in all, two processes of the API and of the website, and the site is ready"
else
  fail "a bigger machine: $((total / 1048576)) MiB"; tail -30 "$work/launch-bigger.txt"; launch_compose logs --tail 20 api web postgres
fi
a_machine_with 1990
if run_launch "$work/launch-smaller.txt" && all_limits && (( total <= 2000 * 1048576 )) && site_is_at "$launch_host" \
  && [[ "$(grep -E '^MARKX_.*(MEMORY|CPUS|PIDS|WORKERS|PROCESSES|_DB_.*)=' "$launch_etc/compose.env" | sort)" == "$as_it_was" ]]; then
  pass "and back on the small one everything is as it was"
else
  fail "back on the small machine: $((total / 1048576)) MiB"; tail -30 "$work/launch-smaller.txt"
fi

fi # the piece `launch` ends here

if runs_here gone; then
if [[ -n "$piece" ]]; then
  # As the piece `launch` leaves its server: with a chat for the alarms, with email, and back from a domain.
  sed -i '/^MARKX_ALERT_TELEGRAM_CHAT_ID=/d' "$launch_etc/api.env"
  printf '%s\n' "MARKX_ALERT_TELEGRAM_CHAT_ID=$launch_chat" "MARKX_EMAIL_ADDRESS='$mail_box'" \
    "MARKX_EMAIL_SMTP_SERVER='$mail_host'" "MARKX_EMAIL_SMTP_PORT='587'" \
    "MARKX_EMAIL_SMTP_PASSWORD='$mail_pw_shown'" >> "$launch_etc/api.env"
  printf '%s 127.0.0.1\n' "$own" "www.$own" > "$launch/names"
  if launch_deploy domain "$own" > "$work/before-the-loss.txt" 2>&1 && site_is_at "$own" \
    && launch_deploy domain none >> "$work/before-the-loss.txt" 2>&1 && site_is_at "$launch_host"; then
    pass "before the loss the server is as another piece leaves it: with email, and back from a domain"
  else
    fail "the server before the loss"; tail -40 "$work/before-the-loss.txt"
  fi
  # And after a whole copy of its database the machine grew and shrank again, so that what brings it back reads a
  # log with two new starts of the database in it, and with the numbers of a bigger one.
  for _ in $(seq 60); do
    [[ "$(launch_compose exec -T backup python -c "import json; print(json.load(open('/backups/minutes/state.json')).get('base_at') or '')" 2>/dev/null)" ]] && break
    sleep 5
  done
  a_machine_with 3920
  if run_launch "$work/before-the-loss.txt" \
    && [[ "$(launch_compose exec -T postgres psql -U postgres -qAtc 'show max_connections')" == 130 ]] \
    && a_machine_with 1990 && run_launch "$work/before-the-loss.txt" \
    && [[ "$(launch_compose exec -T postgres psql -U postgres -qAtc 'show max_connections')" != 130 ]] && site_is_at "$launch_host"; then
    pass "before the loss its machine was larger for a while, after the whole copy of its database"
  else
    fail "a larger machine before the loss"; tail -40 "$work/before-the-loss.txt"
  fi
  a_machine_with 1990
fi
# -- 11c. the last minutes, and the machine is gone (D-198) ------------------------------------

section "the last minutes (D-198): every change leaves the server; then the machine is gone"
minutes_state() { launch_compose exec -T backup python -c \
  "import json; print(json.load(open('/backups/minutes/state.json')).get('$1') or '')" 2>/dev/null; }
for _ in $(seq 60); do [[ -n "$(minutes_state base_at)" ]] && break; sleep 5; done
[[ -n "$(minutes_state base_at)" ]] && launch_compose exec -T backup python -m markx.backup minutes > "$work/minutes.txt" 2>&1 \
  && pass "a whole copy of the database and the pieces of its log are in Google's store: $(cut -c1-160 "$work/minutes.txt")" \
  || { fail "the last minutes"; cat "$work/minutes.txt" 2>/dev/null; launch_compose logs --tail 30 backup postgres; }
launch_compose exec -T postgres psql -U postgres -d markx -qAt -c "select waiting is not null and last_arrived_at > now() - interval '10 minutes' from backup_minutes" 2>/dev/null \
  | grep -qx t && pass "the watch reads when the last piece arrived" || fail "backup_minutes: $(launch_compose exec -T postgres psql -U postgres -d markx -c 'table backup_minutes' 2>&1)"
# Somebody opens an account three minutes before the loss, and somebody else in its last second.
new_account() { at "$launch_host" /api/v1/auth/email/register -X POST -H 'Content-Type: application/json' -H 'X-MarkX-Client: web' \
  -d "{\"name\": \"$1\", \"email\": \"$1@example.com\", \"password\": \"a long password of $1\", \"language\": \"am\"}" -o /dev/null -w '%{http_code}'; }
signs_in() { at "$launch_host" /api/v1/auth/email/sign-in -X POST -H 'Content-Type: application/json' -H 'X-MarkX-Client: web' \
  -d "{\"email\": \"$1@example.com\", \"password\": \"a long password of $1\"}" -o /dev/null -w '%{http_code}'; }
made="$(new_account almaz)"
[[ "$made" == 2* && "$(signs_in almaz)" == 2* ]] && pass "an account is made, three minutes before the machine is lost" || fail "a new account: $made"
# D-204: somebody had the own account deleted. The backup service writes that down beside the backups.
new_account chaltu >/dev/null
launch_compose exec -T api python - <<'DELETED' > "$work/deleted.txt" 2>&1 || true
from datetime import UTC, datetime, timedelta
from sqlalchemy import select
from markx.accounts.models import AccountDeletion, User
from markx.core.db import session_scope
from markx.leaving import service
now = datetime.now(UTC)
with session_scope() as db:
    who = db.scalar(select(User.id).where(User.email == "chaltu@example.com"))
    db.add(AccountDeletion(user_id=who, asked_at=now - timedelta(days=8), goes_at=now - timedelta(days=1)))
with session_scope() as db:
    print("deleted", service.do_due(db, now))
DELETED
grep -qx "deleted 1" "$work/deleted.txt" && [[ "$(signs_in chaltu)" == 401 ]] && pass "somebody had the own account deleted" \
  || { fail "an account is deleted"; cat "$work/deleted.txt"; }
for _ in $(seq 24); do launch_compose logs backup 2>/dev/null | grep -q "the list of who was deleted: arrived" && break; sleep 5; done
launch_compose logs backup 2>/dev/null | grep -q "the list of who was deleted: arrived" \
  && pass "who was deleted is written down beside the backups" || { fail "the list of who was deleted"; launch_compose logs --tail 30 backup; }
# D-201: a shop has a logo, and changes it in the very minutes that are lost. Its public file is then with the
# private ones already, and the database that comes back still counts on it.
a_logo() { launch_compose exec -T api python - "$1" <<'LOGO'
import sys
from sqlalchemy import select
from markx.core.db import session_scope
from markx.core.storage import get_private_storage, get_public_storage
from markx.sellers.logos import kept_logo_file, logo_file
from markx.sellers.models import Seller, Store
key, public, private = "stores/rehearsal/logo", get_public_storage(), get_private_storage()
if sys.argv[1] == "given":
    public.put(logo_file(key), b"RIFF\x04\x00\x00\x00WEBP", "image/webp")
    with session_scope() as db:
        shop = Seller(kind="individual", legal_name="Rehearsal", trade_name="Rehearsal", contact_phone="+251911000000", shop_address="Bole")
        db.add(shop); db.flush()
        db.add(Store(seller_id=shop.id, slug="rehearsal", name="Rehearsal", logo_key=key))
elif sys.argv[1] == "changed":
    private.put(kept_logo_file(key), public.get(logo_file(key)), "image/webp")
    public.delete(logo_file(key))
with session_scope() as db:
    print("counted on" if db.scalar(select(Store.id).where(Store.logo_key == key)) else "unknown", public.exists(logo_file(key)))
LOGO
}
[[ "$(a_logo given)" == "counted on True" ]] && pass "a shop has a logo" || fail "a shop with a logo"
sleep 180
[[ "$(a_logo changed)" == "counted on False" ]] && pass "and changes it in the minutes that are lost" || fail "the logo is changed"
new_account bereket >/dev/null
lost_at=$SECONDS
# The machine, its disk, its certificates and its settings are gone; the founder has the key, Google the store.
safe="$launch/safe"; mkdir -p "$safe"; cp "$launch_recovery"/recovery-*.key "$launch_recovery"/signer-public-*.key "$safe/"
launch_compose --profile migrate kill >/dev/null 2>&1 || true
launch_compose --profile migrate down -v --remove-orphans >/dev/null 2>&1 || true
rm -rf "$launch_etc" "$launch/backups" "$launch/opt-markx" "$launch/letsencrypt" "$launch/acme" "$launch_recovery"
python3 - "$safe" "markx-backups-$project_number" > "$launch/given.json" <<'GIVEN'
import json, pathlib, sys
safe = pathlib.Path(sys.argv[1])
read = lambda pattern: [p.read_text().strip() for p in sorted(safe.glob(pattern))]
print(json.dumps({"key": read("recovery-*.key")[-1], "signers": read("signer-public-*.key"),
                  "bucket": sys.argv[2], "prefix": "markx/production", "at": "last"}))
GIVEN
rescue() { env "${launch_env[@]}" MARKX_RESCUE_DIR="$launch/rescue" MARKX_RESCUE_KEYS="$launch/keys-in-memory" \
  bash "$source_repo/infra/production/rescue.sh" < "$launch/given.json" > "$1" 2>&1; }
if rescue "$work/rescue.txt" && grep -q "^RESCUE DONE after" "$work/rescue.txt"; then
  pass "on an empty machine, with nothing but Google's store and the founder's key, everything is brought back"
else
  fail "the rescue"; tail -40 "$work/rescue.txt"; tail -40 "$launch"/log/rescue-*.log 2>/dev/null
fi
grep -q "1 accounts and orders were deleted, by" "$work/rescue.txt" && grep -rq "deleted again: [01] of 1 that" "$work/rescue.txt" "$launch/log" \
  && [[ "$(signs_in chaltu)" == 401 && ! -e "$launch_etc/deleted.jsonl" ]] \
  && pass "whoever was deleted before the machine was lost stays deleted" \
  || { fail "deleted again after the rescue: $(signs_in chaltu)"; grep -rh "deleted" "$work/rescue.txt" "$launch/log" | tail -5; }
echo "TIME  from the loss to the site that answers again: $((SECONDS - lost_at)) s on this machine (its images were there already)"
[[ "$(at "$launch_host" /api/v1/healthz/ready)" == *'"status":"ready"'* && "$(signs_in almaz)" == 2* ]] \
  && pass "the site answers at the same address, and whoever came three minutes before the loss signs in" \
  || fail "after the rescue: $(at "$launch_host" /api/v1/healthz/ready) $(signs_in almaz)"
[[ "$(a_logo asked)" == "counted on True" ]] && pass "a logo that was changed in the lost minutes is there again, and did not stop the way back" \
  || fail "the logo: $(a_logo asked)"
[[ ! -e "$launch/keys-in-memory" ]] && ! grep -rqlF "MARKX-BACKUP-RECOVERY-KEY-1" "$launch_etc" "$launch/rescue" "$launch/log" "$work/rescue.txt" 2>/dev/null \
  && pass "the recovery key is nowhere on the new machine" || fail "the recovery key stayed"
rescued_id="$(launch_compose ps -q postgres)"
[[ -n "$rescued_id" ]] && launch_compose exec -T postgres psql -U postgres -d markx -qAt -c "select count(*) from alembic_version" | grep -qx 1 \
  && for _ in $(seq 60); do [[ -n "$(minutes_state base_at)" ]] && break; sleep 5; done
[[ -n "$(minutes_state base_at)" ]] && pass "and the last minutes leave the new machine as they left the old one" || fail "the minutes of the new machine"
if rescue "$work/rescue-again.txt"; then pass "run once more it brings nothing back a second time, and starts the site as it is"
else fail "the rescue once more"; tail -20 "$work/rescue-again.txt"; fi
rm -rf "$launch/rescue"
if rescue "$work/rescue-full.txt"; then fail "the rescue went over a server that has settings"
else grep -q "it is no new one, and nothing is put over it" "$work/rescue-full.txt" && pass "on a server that has settings it stops and touches nothing" || fail "$(tail -3 "$work/rescue-full.txt")"; fi
mkdir -p "$launch_recovery"; cp "$safe"/*.key "$launch_recovery/"

# -- 12. images that GitHub built (D-194) ------------------------------------------------

section "ready-made images: the proof itself, with an image that GitHub really signed"
if "$here/signed/try.sh" "$launch" > "$work/proof.txt" 2>&1; then
  pass "GitHub's own program says yes to a signed image for its commit, and no to seven others"
  sed 's/^/      /' "$work/proof.txt"
else
  fail "the proof"; tail -20 "$work/proof.txt"
fi

section "ready-made images: a registry on this machine, and a list for what was signed"
"$repo/.github/scripts/try_again.sh" docker pull --quiet registry:3.0.0@sha256:6c5666b861f3505b116bb9aa9b25175e71210414bd010d92035ff64018f9457e >/dev/null
docker run -d --name markx-rehearsal-registry -p 127.0.0.1:18479:5000 \
  registry:3.0.0@sha256:6c5666b861f3505b116bb9aa9b25175e71210414bd010d92035ff64018f9457e >/dev/null
for _ in $(seq 60); do curl -fsS --noproxy '*' "http://$(cut -d/ -f1 <<< "$ready_place")/v2/" >/dev/null 2>&1 && break; sleep 0.5; done

new_version() { # what: a new commit "on main", as a merge makes one
  git -C "$source_repo" -c user.name=rehearsal -c user.email=rehearsal@markx.invalid commit -q --allow-empty -m "$1"
  version="$(git -C "$source_repo" rev-parse HEAD)"; short="${version:0:12}"
}
# What GitHub's job does: builds each image from that commit, keeps it, signs it. The mark tells them from
# those that are built here.
github_builds() { # commit, mark, `signed` or `not signed`
  local name image
  for name in api web backup; do
    image="$ready_place/$name:$1"
    printf 'FROM %s\nLABEL made-by="%s"\n' "$prefix/$name:$first_short" "$2" | docker build -q -t "$image" - >/dev/null
    docker push --quiet "$image" >/dev/null
    if [[ "$3" == signed ]]; then
      echo "${image%:*} $(docker image inspect --format '{{index .RepoDigests 0}}' "$image" | sed 's/.*@sha256://') $1" >> "$signed_list"
    fi
    docker image rm -f "$image" "$ready_place/$name" >/dev/null 2>&1 || true
  done
}
made_by() { docker image inspect "$prefix/$1:$2" --format '{{index .Config.Labels "made-by"}}' 2>/dev/null; }
runs_made_by() { docker inspect "$(launch_compose ps -q "$1" 2>/dev/null)" --format '{{index .Config.Labels "made-by"}}' 2>/dev/null; }
launch_deploy() { env "${launch_env[@]}" MARKX_COMPOSE_ENV="$launch_etc/compose.env" "$launch/opt-markx/infra/production/deploy.sh" "$@"; }
code_at() { git -C "$launch/opt-markx" fetch -q "$source_repo" main; git -C "$launch/opt-markx" -c advice.detachedHead=false checkout -q --detach "$1"; }
first_short="$(git -C "$launch/opt-markx" rev-parse --short=12 HEAD)"

new_version "the second version"; second="$version"; second_short="$short"
github_builds "$second" github signed
began=$SECONDS
if run_launch "$work/launch-ready.txt" && grep -q "images        READY-MADE: built by GitHub from this commit on main, and proved" "$work/launch-ready.txt" \
  && [[ "$(made_by api "$second_short") $(made_by web "$second_short") $(made_by backup "$second_short")" == "github github github" ]] \
  && [[ "$(runs_made_by api) $(runs_made_by worker) $(runs_made_by web) $(runs_made_by backup)" == "github github github github" ]]; then
  pass "ready: the launch takes the images that GitHub built from this commit, proved, and every service runs with them"
else
  fail "a launch with ready-made images"; tail -30 "$work/launch-ready.txt"; tail -30 "$(ls -t "$launch"/log/*.log | head -1)"
fi
ready_launch_took=$((SECONDS - began))
last_log="$(ls -t "$launch"/log/*.log | head -1)"
! grep -qE '^ ?(#[0-9]+|Building|\[\+\] Building)' "$last_log" && pass "... and nothing at all was built on the server" \
  || fail "something was built: $(grep -E '^ ?(#[0-9]+|Building|\[\+\] Building)' "$last_log" | head -3)"
[[ -z "$(docker image ls -q "$ready_place/*")" ]] && pass "... and they are here under MarkX's own names alone, so they leave the disk with their release" \
  || fail "left under another name: $(docker image ls "$ready_place/*")"
ready_took="$(sed -n 's/^images: READY-MADE.*(\([0-9]*\) s)$/\1/p' "$last_log" | head -1)"
check "... and the launch printed no secret, nor did its log" prints_no_secret "$work/launch-ready.txt" "$last_log"

# Missing: a commit whose checks have not passed yet.
new_version "the third version"; third_short="$short"
code_at "$version"
launch_deploy images "$third_short" > "$work/images-missing.txt" 2>&1 || true
grep -q "^images: BUILT HERE: GitHub has no images of this commit" "$work/images-missing.txt" && [[ -z "$(made_by web "$third_short")" ]] \
  && pass "missing: the server builds them itself" || { fail "missing images"; tail -10 "$work/images-missing.txt"; }

# GitHub is ready a moment after the server built them itself: what the launch said stays true.
github_builds "$version" github signed
launch_deploy images "$third_short" > "$work/images-later.txt" 2>&1 || true
grep -q "^images: BUILT HERE: .*(here already)" "$work/images-later.txt" && [[ -z "$(made_by web "$third_short")" ]] \
  && pass "... and keeps what it built, and says so, when GitHub is ready later" || { fail "ready later"; tail -10 "$work/images-later.txt"; }

# Changed: GitHub signed them, and somebody then put another one under the same name.
new_version "the fourth version"; fourth_short="$short"
github_builds "$version" github signed
printf 'FROM %s\nLABEL made-by="somebody"\n' "$prefix/web:$first_short" | docker build -q -t "$ready_place/web:$version" - >/dev/null
docker push --quiet "$ready_place/web:$version" >/dev/null; docker image rm -f "$ready_place/web:$version" >/dev/null 2>&1 || true
code_at "$version"
launch_deploy images "$fourth_short" > "$work/images-changed.txt" 2>&1 || true
grep -q "^images: BUILT HERE: NOT PROVED that GitHub built them from this commit on main (web)" "$work/images-changed.txt" \
  && [[ -z "$(made_by api "$fourth_short")$(made_by web "$fourth_short")$(made_by backup "$fourth_short")" ]] \
  && [[ -z "$(docker image ls -q --filter label=made-by=somebody)" ]] \
  && pass "changed: none of the three is taken, the changed one is not even fetched, and the server builds them itself" \
  || { fail "changed images"; tail -10 "$work/images-changed.txt"; }

# An earlier version: from this machine, as always; and ready-made, when its images have left the machine.
launch_deploy rollback "$first_short" > "$work/ready-rollback.txt" 2>&1 && [[ -z "$(runs_made_by web)" ]] \
  && pass "an earlier version: a rollback starts the images that are still here" \
  || { fail "a rollback after ready-made images"; tail -20 "$work/ready-rollback.txt"; }
docker image rm "$prefix/api:$second_short" "$prefix/web:$second_short" "$prefix/backup:$second_short" >/dev/null 2>&1 || true
code_at "$second"
launch_deploy deploy "$second_short" > "$work/ready-again.txt" 2>&1 \
  && grep -q "^images: READY-MADE" "$work/ready-again.txt" && [[ "$(runs_made_by web)" == github ]] \
  && pass "... and one whose images have left the server comes ready-made again, and is deployed with a verified backup" \
  || { fail "an earlier version, ready-made"; tail -20 "$work/ready-again.txt"; }
[[ -z "${build_took:-}" ]] || echo "TIME  building the three images from nothing: ${build_took} s on this machine"
echo "TIME  taking the ready-made ones, proof and all: ${ready_took:-?} s; a whole launch with them: ${ready_launch_took} s"
fi # the piece `gone` ends here

echo
echo "rehearsal${piece:+, the piece $piece}: $passed passed, $failed failed"
note whole "$passed"$'\t'"$failed"$'\t'"$SECONDS"
[[ $failed -eq 0 ]]

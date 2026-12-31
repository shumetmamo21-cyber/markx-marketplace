#!/usr/bin/env bash
# The launch of MarkX on its Google Cloud server, markx-server (D-111).
#
# Run on markx-server, as the ubuntu user, with this one command
# (docs/DEPLOYMENT.md, "Launching on the Google Cloud server"):
#
#   sudo bash -c 'test -d /opt/markx/.git || git clone --quiet --branch main https://github.com/shumetmamo21-cyber/markx-marketplace.git /opt/markx; /opt/markx/infra/production/launch.sh'
#
# Before the first run the architect places the Telegram bot token in
# /etc/markx/secrets/telegram-bot-token (owner root, mode 600), and a second
# bucket for pictures must exist (blueprint F.6: documents never share a
# bucket with public pictures; see DEPLOYMENT.md). One run:
#
#   1. takes the code from main into /opt/markx, and runs that copy of itself
#   2. checks this server: root, Docker and Compose, the tools, the token
#      file, the address, the three buckets and what this server may do
#   3. the address: the server's public IP from Google's metadata server as
#      <a-b-c-d>.sslip.io (35-234-81-91.sslip.io), which must resolve here
#   4. makes MarkX's own secrets ONCE (database passwords, keys, the webhook
#      secret, the backup keys) and the settings in /etc/markx, never
#      overwriting a value that is there; the bot token follows its file
#   5. the images, ready-made by GitHub when that is proved, or built here
#      (D-194); a temporary certificate, the deployment (deploy.sh deploy:
#      check, a verified backup, migrate, start), then the real certificate
#      from Let's Encrypt and its renewal twice a day
#   6. registers the Telegram webhook, runs the checks, prints a summary
#
# Safe to run again: nothing made once is made again, nothing set is
# overwritten, a certificate that is not due is never ordered again, and
# deploying the same release changes nothing. It never prints a secret: the
# summary and the log (in /var/log/markx/) name files and settings, never
# their values.
#
# The rehearsal (infra/production/rehearsal/rehearse.sh) runs it with
# MARKX_LAUNCH_REHEARSAL=1 and stand-ins for Google, Telegram and Let's
# Encrypt; the rehearsal-only settings are refused on any other run.
set -euo pipefail
umask 077

say() { printf '%s\n' "$*"; }
fail() {
  printf 'launch: STOPPED: %s\n' "$1" >&2
  printf 'ማስጀመሪያ፦ ቆሟል፦ %s\n' "${2:-ከላይ ያለውን ይመልከቱ።}" >&2
  [[ -n "${log_file:-}" ]] && printf 'launch: the full log: %s\nማስጀመሪያ፦ ሙሉ መዝገቡ፦ %s\n' "$log_file" "$log_file" >&2
  exit 1
}
step() { # English, Amharic
  printf '== %s  /  %s\n' "$1" "$2" | tee -a "${log_file:-/dev/null}"
}

rehearsal="${MARKX_LAUNCH_REHEARSAL:-}"
if [[ "$rehearsal" != 1 ]]; then
  # The settings that exist for the rehearsal's stand-ins only.
  for knob in MARKX_LAUNCH_ENV MARKX_LAUNCH_METADATA_URL MARKX_LAUNCH_STORAGE_URL \
              MARKX_LAUNCH_INSIDE_URL MARKX_LAUNCH_TELEGRAM_API_URL MARKX_LAUNCH_HTTP_PORT MARKX_LAUNCH_HTTPS_PORT \
              MARKX_LAUNCH_BIND MARKX_LAUNCH_SKIP_APT MARKX_LAUNCH_SKIP_DNS_CHECK \
              MARKX_LAUNCH_CACERT MARKX_LAUNCH_IMAGE_PREFIX MARKX_COMPOSE_OVERRIDE \
              MARKX_CERTBOT_COMMAND MARKX_SYSTEMD_DIR MARKX_DEPLOY_REHEARSAL MARKX_LAUNCH_MEMINFO \
              MARKX_PROVING_PROGRAM MARKX_READY_IMAGES; do
    [[ -z "${!knob:-}" ]] || fail "$knob is for the rehearsal only; unset it" \
      "$knob ለልምምዱ ብቻ ነው፤ ያንሱት።"
  done
fi

launch_repo="${MARKX_LAUNCH_REPOSITORY:-https://github.com/shumetmamo21-cyber/markx-marketplace.git}"
launch_branch="${MARKX_LAUNCH_BRANCH:-main}"
launch_dir="${MARKX_LAUNCH_DIR:-/opt/markx}"
config_dir="${MARKX_LAUNCH_CONFIG_DIR:-/etc/markx}"
token_file="${MARKX_LAUNCH_TOKEN_FILE:-$config_dir/secrets/telegram-bot-token}"
recovery_dir="${MARKX_LAUNCH_RECOVERY_DIR:-/root/markx-recovery}"
log_dir="${MARKX_LAUNCH_LOG_DIR:-/var/log/markx}"
tls_dir="$config_dir/tls"
acme_dir="${MARKX_LAUNCH_ACME_DIR:-/var/lib/markx/acme}"
backup_dir="${MARKX_LAUNCH_BACKUP_DIR:-/var/backups/markx}"
metadata_url="${MARKX_LAUNCH_METADATA_URL:-http://169.254.169.254}"
storage_url="${MARKX_LAUNCH_STORAGE_URL:-https://storage.googleapis.com}"
# The rehearsal's stand-in, as the containers reach it (this script reaches
# it at storage_url from the host). On a real server: Google, as above.
inside_url="${MARKX_LAUNCH_INSIDE_URL:-$storage_url}"
stage="${MARKX_LAUNCH_ENV:-production}"
https_port="${MARKX_LAUNCH_HTTPS_PORT:-443}"
compose_env="$config_dir/compose.env"
created=()   # what this run made, for the summary (names only)

# What the marketplace is called, from its one place in the code (D-196): this copy's until the
# newest code is there.
brand="The site"; brand_am="ድረ-ገጹ"
read_the_name() { # the file; code from before D-196 has none
  [[ -f "$1" ]] || return 0
  brand="$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["latin"])' "$1")" \
    && brand_am="$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["amharic"])' "$1")" \
    || fail "the name could not be read from $1" "ስሙ ከ$1 ሊነበብ አልቻለም።"
}
read_the_name "$(dirname "${BASH_SOURCE[0]}")/../../brand/name.json"

# -- 1. the code from main ------------------------------------------------------------------

# The code is public and goes into images whose programs run as other
# users: it is written readable by all (umask 022), unlike the secrets.
# D-112: a copy cloned before this script ran, with a strict umask (077, as
# on markx-server on 2 December 2026), stays unreadable to those users
# whatever umask later commands use, so every run also gives the code's
# files the modes the containers need: readable by all, folders and
# programs open to all, nothing writable but by its owner. Bind-mounted
# files (PostgreSQL's first-start script, nginx's configuration, the
# backup's bootstrap.sh) are read by the containers' own users too.
code_readable_by_all() {
  chmod -R u+rwX,go+rX,go-w "$launch_dir" \
    || fail "could not make the code in $launch_dir readable" "በ$launch_dir ያለውን ኮድ ተነባቢ ማድረግ አልተቻለም።"
}

take_the_code() {
  if [[ ! -d "$launch_dir/.git" ]]; then
    (umask 022; git clone --quiet --branch "$launch_branch" "$launch_repo" "$launch_dir") \
      || fail "could not clone $launch_repo" "ኮዱን ማውረድ አልተቻለም።"
  fi
  (umask 022; git -C "$launch_dir" fetch --quiet "$launch_repo" "$launch_branch") \
    || fail "could not fetch $launch_branch from $launch_repo" "ኮዱን ማዘመን አልተቻለም።"
  local target; target="$(git -C "$launch_dir" rev-parse FETCH_HEAD)"
  if [[ "$(git -C "$launch_dir" rev-parse HEAD)" != "$target" ]]; then
    (umask 022; git -C "$launch_dir" -c advice.detachedHead=false checkout --quiet --force --detach "$target")
  fi
  code_readable_by_all
  release="$(git -C "$launch_dir" rev-parse --short=12 HEAD)"
  deploy="$launch_dir/infra/production/deploy.sh"
  read_the_name "$launch_dir/brand/name.json"
}

# -- 2. this server ---------------------------------------------------------------------------

metadata() { # path -> the metadata server's answer (only Google's answers carry its header)
  curl -fsS --max-time 5 --noproxy '*' -H 'Metadata-Flavor: Google' "$metadata_url/computeMetadata/v1/$1"
}

check_the_server() {
  [[ $EUID -eq 0 ]] || fail "run it with sudo (it writes /etc/markx and starts Docker containers)" \
    "በsudo ያስኪዱት።"
  local tool
  for tool in docker git curl openssl python3 getent stat install; do
    command -v "$tool" >/dev/null 2>&1 || fail "$tool is missing on this server" "$tool በዚህ ሰርቨር ላይ የለም።"
  done
  docker compose version >/dev/null 2>&1 || fail "Docker Compose is missing" "Docker Compose የለም።"
  docker info >/dev/null 2>&1 || fail "Docker does not answer (systemctl start docker)" "Docker መልስ አይሰጥም።"
}

read_the_token() {
  [[ -f "$token_file" && ! -L "$token_file" ]] \
    || fail "place the Telegram bot token in $token_file first (owner root, mode 600)" \
            "የቴሌግራም ቦቱን ቶከን መጀመሪያ በ$token_file ያስቀምጡ (ባለቤት root፣ mode 600)።"
  [[ "$(stat -c %u "$token_file")" == 0 ]] || fail "$token_file must belong to root" \
    "$token_file የroot መሆን አለበት።"
  local mode; mode="$(stat -c %a "$token_file")"
  (( (8#$mode & 8#077) == 0 )) || fail "$token_file must be readable by root only (mode 600), not $mode" \
    "$token_file በroot ብቻ የሚነበብ መሆን አለበት (mode 600)።"
  local dir_mode; dir_mode="$(stat -c %a "$(dirname "$token_file")")"
  (( (8#$dir_mode & 8#077) == 0 )) || fail "$(dirname "$token_file") must be root's only (mode 700)" \
    "$(dirname "$token_file") የroot ብቻ መሆን አለበት (mode 700)።"
  token="$(tr -d '[:space:]' < "$token_file")"
  [[ "$token" =~ ^[0-9]{5,16}:[A-Za-z0-9_-]{30,64}$ ]] \
    || fail "$token_file does not hold a Telegram bot token (digits, a colon, then letters and digits)" \
            "$token_file የቴሌግራም ቦት ቶከን አልያዘም።"
}

find_the_address() {
  ip="${MARKX_LAUNCH_IP:-$(metadata instance/network-interfaces/0/access-configs/0/external-ip 2>/dev/null || true)}"
  [[ "$ip" =~ ^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$ ]] \
    || fail "the server's public address could not be read from Google's metadata server; give it: MARKX_LAUNCH_IP=a.b.c.d" \
            "የሰርቨሩ የወል አድራሻ አልተገኘም፤ MARKX_LAUNCH_IP=a.b.c.d ብለው ይስጡ።"
  # D-111: the founder's launch without a domain: an sslip.io name, which
  # sslip.io's own name servers answer with the address in the name.
  base_host="${ip//./-}.sslip.io"
  # D-197: once the site has moved to its own domain, it is there that everything below looks.
  local site; site="$(get_line "$compose_env" MARKX_SITE_HOSTNAME)"
  if [[ -n "$site" && "$site" != *.sslip.io ]]; then host="$site"; else host="$base_host"; fi
  origin="https://$host"
  if [[ -z "${MARKX_LAUNCH_SKIP_DNS_CHECK:-}" && "$host" == "$base_host" ]]; then
    getent ahostsv4 "$host" 2>/dev/null | awk '{print $1}' | grep -qxF "$ip" \
      || fail "$host does not resolve to $ip (sslip.io unreachable?); Let's Encrypt would refuse it too" \
              "$host ወደ $ip አይመራም።"
  fi
  project_number="${MARKX_LAUNCH_PROJECT_NUMBER:-$(metadata project/numeric-project-id 2>/dev/null || true)}"
  [[ "$project_number" =~ ^[0-9]{6,20}$ ]] \
    || fail "the project number could not be read; give it: MARKX_LAUNCH_PROJECT_NUMBER=..." \
            "የፕሮጀክቱ ቁጥር አልተገኘም።"
  files_bucket="${MARKX_LAUNCH_FILES_BUCKET:-markx-files-$project_number}"
  pictures_bucket="${MARKX_LAUNCH_PICTURES_BUCKET:-markx-pictures-$project_number}"
  backups_bucket="${MARKX_LAUNCH_BACKUPS_BUCKET:-markx-backups-$project_number}"
  media_origin="https://$pictures_bucket.storage.googleapis.com"
}

# The machine's own access token goes to curl through its standard input,
# never on a command line another user could read (ps).
storage_get() { # url -> HTTP status; the answer's body in $answer_file
  local token_now
  token_now="$(metadata instance/service-accounts/default/token | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')" \
    || return 1
  printf 'header = "Authorization: Bearer %s"\n' "$token_now" \
    | curl -sS --max-time 20 --noproxy '*' --config - -o "$answer_file" -w '%{http_code}' "$1"
}

check_google() {
  answer_file="$(mktemp)"
  trap 'rm -f "$answer_file"' EXIT
  local scopes
  scopes="$(metadata instance/service-accounts/default/scopes 2>/dev/null || true)"
  grep -qE '/auth/(cloud-platform|devstorage\.read_write|devstorage\.full_control)$' <<< "$scopes" \
    || fail "this server's access scopes do not let it write to Cloud Storage. Stop the VM, set its access scopes to 'Allow full access to all Cloud APIs' (or Storage: Read Write), start it, and run this again" \
            "የዚህ ሰርቨር የመዳረሻ ወሰን ወደ Cloud Storage መጻፍ አይፈቅድም።"
  local bucket what what_am status
  for bucket in "$files_bucket" "$pictures_bucket" "$backups_bucket"; do
    case "$bucket" in
      "$files_bucket") what="documents"; what_am="የሰነዶቹ" ;;
      "$pictures_bucket") what="pictures"; what_am="የሥዕሎቹ" ;;
      *) what="backups"; what_am="የምትኬዎቹ" ;;
    esac
    status="$(storage_get "$storage_url/storage/v1/b/$bucket/o?maxResults=1&fields=kind" 2>>"$log_file")" || true
    [[ "$status" =~ ^[0-9]{3}$ ]] || status=000
    if [[ "$status" != 200 ]]; then
      if [[ "$bucket" == "$pictures_bucket" ]]; then
        say "The bucket for pictures, $bucket, does not answer (HTTP $status). $brand keeps public"
        say "pictures apart from documents (blueprint F.6). Create it once (it costs storage only):"
        say "  gcloud storage buckets create gs://$bucket --location=europe-west3 --uniform-bucket-level-access"
        say "  gcloud storage buckets add-iam-policy-binding gs://$bucket --member=serviceAccount:\$(curl -s -H 'Metadata-Flavor: Google' $metadata_url/computeMetadata/v1/instance/service-accounts/default/email) --role=roles/storage.objectAdmin"
        say "  gcloud storage buckets add-iam-policy-binding gs://$bucket --member=allUsers --role=roles/storage.legacyObjectReader"
        say "The last one lets everybody open a picture by its address, and nobody list the pictures."
        say "(docs/DEPLOYMENT.md, 'Launching on the Google Cloud server'). Then run this again."
        say "የሥዕሎቹ ባልዲ $bucket መልስ አይሰጥም (HTTP $status)። $brand_am የወል ሥዕሎችን ከሰነዶች ለይቶ ያስቀምጣል"
        say "(blueprint F.6)። ከላይ ባሉት ሦስት ትዕዛዞች አንድ ጊዜ ይፍጠሩት (የማከማቻ ወጪ ብቻ ነው)፤ ከዚያ ይህን እንደገና ያስኪዱት።"
        say "የመጨረሻው ትዕዛዝ ማንም ሰው ሥዕልን በአድራሻው እንዲከፍት ይፈቅዳል፤ የሥዕሎቹን ዝርዝር ግን ማንም ማየት አይችልም።"
      fi
      fail "the $what bucket gs://$bucket does not answer this server's account (HTTP $status)" \
           "$what_am ባልዲ gs://$bucket ለዚህ ሰርቨር መለያ መልስ አይሰጥም (HTTP $status)።"
    fi
  done
  rm -f "$answer_file"
}

# -- 4. settings and secrets: made once, never overwritten ---------------------------------------

get_line() { # file key -> value ("" when absent)
  [[ -f "$1" ]] || return 0
  local line
  while IFS= read -r line || [[ -n "$line" ]]; do
    [[ "$line" == "$2="* ]] && { printf '%s' "${line#"$2="}"; return 0; }
  done < "$1"
  # What is not there is no failure: whoever asks stops at one (set -e).
  return 0
}

# Replace or add KEY=VALUE, the value never on a command line (printf and
# read are the shell's own). Owner, group and mode as given.
set_line() { # file key value [mode] [owner]
  local file="$1" key="$2" value="$3" mode="${4:-600}" owner="${5:-0:0}" tmp line found=0
  tmp="$(mktemp "$file.XXXXXX")"
  if [[ -f "$file" ]]; then
    while IFS= read -r line || [[ -n "$line" ]]; do
      if [[ "$line" == "$key="* ]]; then
        (( found )) || printf '%s=%s\n' "$key" "$value"
        found=1
      else
        printf '%s\n' "$line"
      fi
    done < "$file" > "$tmp"
  fi
  (( found )) || printf '%s=%s\n' "$key" "$value" >> "$tmp"
  chown "$owner" "$tmp"; chmod "$mode" "$tmp"; mv -f "$tmp" "$file"
}

# Add KEY=VALUE only when the file does not have KEY yet.
ensure_line() { # file key value [mode]
  if [[ -z "$(get_line "$1" "$2")" ]] && ! grep -q "^$2=" "$1" 2>/dev/null; then
    set_line "$@"
    created+=("$(basename "$1"): $2")
  fi
}

# 48 hex characters (192 random bits): fits every rule a secret here has
# (the webhook secret's letters, a password in a database URL) unescaped.
random_secret() { openssl rand -hex 24; }
fernet_key() { openssl rand 32 | base64 | tr '+/' '-_'; }

# The backup keys in the format `python -m markx.backup keygen` writes (as
# the rehearsal makes them; the image is not built yet). The recovery key
# and the signer's public key go to $recovery_dir, never to /etc/markx.
raw_keypair() { # algorithm, private label, public label, private file, public file
  local der; der="$(mktemp)"
  openssl genpkey -algorithm "$1" -outform DER -out "$der" 2>/dev/null
  printf '%s:%s\n' "$2" "$(tail -c 32 "$der" | base64 -w0)" > "$4"
  printf '%s:%s\n' "$3" "$(openssl pkey -inform DER -in "$der" -pubout -outform DER | tail -c 32 | base64 -w0)" > "$5"
  rm -f "$der"
}

# D-112: how many API processes this server runs. Below 4 GB of memory
# (MemTotal under 4 GiB; a machine sold as 4 GB usually reports a little
# less, and so gets one): one, which uvicorn runs without a parent process
# or health check. From 4 GB: two, each given the Compose file's health
# check time. On 2 December 2026, two on markx-server (2 GB, one
# processor) were killed while they started.
api_workers() {
  local meminfo="${MARKX_LAUNCH_MEMINFO:-/proc/meminfo}" kb
  kb="$(awk '$1 == "MemTotal:" {print $2}' "$meminfo" 2>/dev/null || true)"
  [[ "$kb" =~ ^[0-9]+$ ]] || fail "the server's memory could not be read from $meminfo" \
    "የሰርቨሩ ማህደረ ትውስታ መጠን ከ$meminfo ሊነበብ አልቻለም።"
  if (( kb < 4 * 1024 * 1024 )); then echo 1; else echo 2; fi
}

make_the_settings() {
  install -d -o 0 -g 0 -m 700 "$config_dir"
  install -d -o 0 -g 0 -m 755 "$tls_dir" "$acme_dir" "$acme_dir/.well-known" "$acme_dir/.well-known/acme-challenge"
  install -d -o 999 -g 999 -m 700 "$backup_dir"
  install -d -o 0 -g 0 -m 700 "$recovery_dir" "$log_dir"
  local postgres="$config_dir/postgres.env" api="$config_dir/api.env" migrate="$config_dir/migrate.env"
  local web="$config_dir/web.env" backup="$config_dir/backup.env" name
  for name in POSTGRES_PASSWORD MARKX_DB_MIGRATOR_PASSWORD MARKX_DB_APP_PASSWORD MARKX_DB_READONLY_PASSWORD MARKX_DB_COPIER_PASSWORD; do
    ensure_line "$postgres" "$name" "$(random_secret)"
  done
  local app_pw migrator_pw
  app_pw="$(get_line "$postgres" MARKX_DB_APP_PASSWORD)"
  migrator_pw="$(get_line "$postgres" MARKX_DB_MIGRATOR_PASSWORD)"

  ensure_line "$api" MARKX_DATABASE_URL "postgresql+psycopg://markx_app:$app_pw@postgres:5432/markx"
  ensure_line "$api" MARKX_MIGRATION_DATABASE_URL "postgresql+psycopg://markx_migrator@postgres:5432/markx"
  ensure_line "$api" MARKX_SECRET_KEY "$(random_secret)"
  ensure_line "$api" MARKX_ENCRYPTION_KEY "$(fernet_key)"
  ensure_line "$api" MARKX_PUBLIC_ORIGIN "$origin"
  ensure_line "$api" MARKX_COOKIE_SECURE true
  ensure_line "$api" MARKX_LOG_LEVEL INFO
  # D-101 (SI-1): people sign in with Telegram; SMS stays off.
  ensure_line "$api" MARKX_SMS_PROVIDER off
  # D-111: files in Google Cloud Storage as this server's own account, no key.
  ensure_line "$api" MARKX_FILE_STORAGE_PROVIDER gcs
  ensure_line "$api" MARKX_STORAGE_PRIVATE_BUCKET "$files_bucket"
  ensure_line "$api" MARKX_STORAGE_PUBLIC_BUCKET "$pictures_bucket"
  ensure_line "$api" MARKX_PUBLIC_MEDIA_BASE_URL "$media_origin"
  # The bot token follows its file (the architect may replace it); the rest
  # of Telegram is made once.
  set_line "$api" MARKX_TELEGRAM_BOT_TOKEN "$token"
  ensure_line "$api" MARKX_TELEGRAM_PUSH_PROVIDER bot_api
  ensure_line "$api" MARKX_TELEGRAM_WEBHOOK_SECRET "$(random_secret)"
  if [[ "$rehearsal" == 1 ]]; then
    set_line "$api" MARKX_STORAGE_ENDPOINT_URL "$inside_url"
    set_line "$api" MARKX_GCS_METADATA_URL "$inside_url"
    set_line "$api" MARKX_TELEGRAM_API_URL "${MARKX_LAUNCH_TELEGRAM_API_URL:-}"
  fi

  ensure_line "$migrate" MARKX_MIGRATION_DATABASE_URL "postgresql+psycopg://markx_migrator:$migrator_pw@postgres:5432/markx"
  # The bot check is off (D-111, PROVISIONAL P-111-1): the web app needs no site key.
  ensure_line "$web" MARKX_TURNSTILE_SITE_KEY ""

  ensure_line "$backup" PGPASSWORD "$migrator_pw"
  # D-198: the role that may take a whole copy of the database, and nothing else.
  ensure_line "$backup" MARKX_BACKUP_COPIER_PASSWORD "$(get_line "$postgres" MARKX_DB_COPIER_PASSWORD)"
  ensure_line "$backup" MARKX_BACKUP_DESTINATION gcs
  ensure_line "$backup" MARKX_BACKUP_DESTINATION_BUCKET "$backups_bucket"
  ensure_line "$backup" MARKX_BACKUP_DESTINATION_PREFIX markx/production
  ensure_line "$backup" MARKX_BACKUP_SOURCE_PROVIDER gcs
  ensure_line "$backup" MARKX_BACKUP_SOURCE_PRIVATE_BUCKET "$files_bucket"
  ensure_line "$backup" MARKX_BACKUP_SOURCE_PUBLIC_BUCKET "$pictures_bucket"
  ensure_line "$backup" MARKX_BACKUP_HOUR_UTC 23
  # PROVISIONAL (P-111-3): keep every set (0 days) until the founder decides
  # F-20; the server cannot delete anyway, and the bucket keeps each file 44
  # days. 30 sets are never deleted, whatever retention later decides.
  ensure_line "$backup" MARKX_BACKUP_RETENTION_DAYS 0
  ensure_line "$backup" MARKX_BACKUP_RETENTION_MIN_SETS 30
  ensure_line "$backup" MARKX_BACKUP_OBJECT_LOCK_MIN_DAYS 30
  if [[ "$rehearsal" == 1 ]]; then
    set_line "$backup" MARKX_BACKUP_DESTINATION_ENDPOINT_URL "$inside_url"
    set_line "$backup" MARKX_BACKUP_SOURCE_ENDPOINT_URL "$inside_url"
    set_line "$backup" MARKX_GCS_METADATA_URL "$inside_url"
    set_line "$backup" MARKX_BACKUP_REQUIRE_OBJECT_LOCK 1
  fi

  ensure_line "$compose_env" MARKX_ENV "$stage" 644
  ensure_line "$compose_env" MARKX_CONFIG_DIR "$config_dir" 644
  # The address of the server's number: of this server, also when its settings came from another one or
  # its number has changed. The site is there until it has a domain (D-197).
  local base_before; base_before="$(get_line "$compose_env" MARKX_BASE_HOSTNAME)"
  [[ -n "$base_before" ]] || base_before="$(get_line "$compose_env" MARKX_SITE_HOSTNAME)"
  if [[ "$base_before" != "$base_host" ]]; then
    set_line "$compose_env" MARKX_BASE_HOSTNAME "$base_host" 644
    if [[ -n "$base_before" ]]; then
      if [[ "$host" == "$base_host" ]]; then
        set_line "$compose_env" MARKX_SITE_HOSTNAME "$host" 644
        set_line "$compose_env" MARKX_PUBLIC_ORIGIN "$origin" 644
        set_line "$api" MARKX_PUBLIC_ORIGIN "$origin"
      else
        set_line "$compose_env" MARKX_OTHER_HOSTNAMES "$base_host" 644
      fi
    fi
  elif [[ -z "$(get_line "$compose_env" MARKX_BASE_HOSTNAME)" ]]; then
    set_line "$compose_env" MARKX_BASE_HOSTNAME "$base_host" 644
  fi
  ensure_line "$compose_env" MARKX_SITE_HOSTNAME "$host" 644
  ensure_line "$compose_env" MARKX_PUBLIC_ORIGIN "$origin" 644
  ensure_line "$compose_env" MARKX_MEDIA_ORIGIN "$media_origin" 644
  ensure_line "$compose_env" MARKX_HSTS_MAX_AGE 31536000 644
  ensure_line "$compose_env" MARKX_TLS_DIR "$tls_dir" 644
  ensure_line "$compose_env" MARKX_ACME_DIR "$acme_dir" 644
  ensure_line "$compose_env" MARKX_TLS_RENEWAL certbot 644
  ensure_line "$compose_env" MARKX_ACME_EMAIL "${MARKX_LAUNCH_ACME_EMAIL:-none}" 644
  ensure_line "$compose_env" MARKX_BACKUP_HOST_DIR "$backup_dir" 644
  # D-198: every change of the database leaves this server within minutes. `off` stops it.
  ensure_line "$compose_env" MARKX_MINUTES on 644
  # D-111: the founder's launch without the bot check (PROVISIONAL P-111-1).
  ensure_line "$compose_env" MARKX_BOT_CHECK_PROVIDER off 644
  # Memory for an e2-small (2 GB, with 4 GB of swap): the long-running
  # services' limits add up to 1.9 GB; swap takes a peak (P-111-4).
  # D-112: one API process below 4 GB of memory, two from 4 GB.
  ensure_line "$compose_env" MARKX_API_WORKERS "$(api_workers)" 644
  ensure_line "$compose_env" MARKX_POSTGRES_MEMORY 512m 644
  ensure_line "$compose_env" MARKX_API_MEMORY 512m 644
  ensure_line "$compose_env" MARKX_WORKER_MEMORY 352m 644
  ensure_line "$compose_env" MARKX_WEB_MEMORY 288m 644
  ensure_line "$compose_env" MARKX_PROXY_MEMORY 64m 644
  ensure_line "$compose_env" MARKX_BACKUP_MEMORY 256m 644
  ensure_line "$compose_env" MARKX_MIGRATE_MEMORY 384m 644
  if [[ "$rehearsal" == 1 ]]; then
    set_line "$compose_env" MARKX_HTTP_PORT "${MARKX_LAUNCH_HTTP_PORT:-80}" 644
    set_line "$compose_env" MARKX_HTTPS_PORT "$https_port" 644
    set_line "$compose_env" MARKX_PUBLIC_BIND "${MARKX_LAUNCH_BIND:-0.0.0.0}" 644
    set_line "$compose_env" MARKX_IMAGE_PREFIX "${MARKX_LAUNCH_IMAGE_PREFIX:-markx}" 644
  fi

  if [[ ! -f "$config_dir/backup-public.key" || ! -f "$config_dir/backup-signing.key" ]]; then
    # Never one without the other, and never over an existing key: the sets
    # already made stay readable with the recovery key they were made for.
    [[ ! -f "$config_dir/backup-public.key" && ! -f "$config_dir/backup-signing.key" ]] \
      || fail "only one of $config_dir/backup-public.key and backup-signing.key exists; restore the other (docs/runbooks/backup-and-restore.md, 'Keys')" \
              "ከሁለቱ የምትኬ ቁልፎች አንዱ ብቻ ይገኛል።"
    local stamp; stamp="$(date -u +%Y%m%dT%H%M%SZ)"
    raw_keypair X25519 MARKX-BACKUP-RECOVERY-KEY-1 MARKX-BACKUP-PUBLIC-KEY-1 \
      "$recovery_dir/recovery-$stamp.key" "$config_dir/backup-public.key"
    raw_keypair ED25519 MARKX-BACKUP-SIGNING-KEY-1 MARKX-BACKUP-SIGNER-1 \
      "$config_dir/backup-signing.key" "$recovery_dir/signer-public-$stamp.key"
    chown 0:0 "$config_dir/backup-public.key"; chmod 644 "$config_dir/backup-public.key"
    chown 999:999 "$config_dir/backup-signing.key"; chmod 400 "$config_dir/backup-signing.key"
    chmod 600 "$recovery_dir"/*.key
    created+=("the backup keys (the recovery key: $recovery_dir)")
  fi
}

# -- 5. certificate and deployment -------------------------------------------------------------

compose() {
  local files=(-f "$launch_dir/infra/production/compose.yaml") extra f
  IFS=: read -r -a extra <<< "${MARKX_COMPOSE_OVERRIDE:-}"
  for f in "${extra[@]}"; do [[ -n "$f" ]] && files+=(-f "$f"); done
  MARKX_RELEASE="$release" docker compose "${files[@]}" --env-file "$compose_env" "$@"
}

run_deploy_sh() { # arguments... (output to the log)
  MARKX_COMPOSE_ENV="$compose_env" "$deploy" "$@" >> "$log_file" 2>&1
}

certificate_is_real() { # a certificate for $host, not self-signed, not inside the warning time
  local cert="$tls_dir/fullchain.pem"
  [[ -f "$cert" ]] || return 1
  openssl x509 -in "$cert" -noout -checkhost "$host" 2>/dev/null | grep -q "does match" || return 1
  [[ "$(openssl x509 -in "$cert" -noout -subject -nameopt RFC2253 2>/dev/null | sed 's/^subject=//')" \
     != "$(openssl x509 -in "$cert" -noout -issuer -nameopt RFC2253 2>/dev/null | sed 's/^issuer=//')" ]] || return 1
  openssl x509 -in "$cert" -noout -checkend $((21 * 86400)) >/dev/null 2>&1
}

# The three images: ready-made by GitHub when that is proved, or built here (D-194, ready-images.sh).
get_the_images() {
  run_deploy_sh images "$release" || fail "the images could not be built (see the log)" "ምስሎቹ አልተገነቡም።"
  export MARKX_IMAGES_TAKEN=1  # by this launch: the deployment uses them, and says nothing else of them
  images_note="$(sed -n 's/^images: //p' "$log_file" | tail -1)"
  if [[ "$images_note" == READY-MADE* ]]; then images_am="በGitHub የተዘጋጁ፣ ከዚህ ኮድ መሠራታቸው የተረጋገጠ"
  else images_am="እዚህ የተገነቡ (ምክንያቱ ከላይ በእንግሊዝኛ)"; fi
  say "   $images_note"
}

get_the_bot_username() {
  local out
  out="$(compose run --rm --no-deps -T api python -m markx.ops.telegram_setup whoami 2>>"$log_file")" \
    || fail "asking Telegram for the bot's name failed: ${out:-the container did not run (see the log)}" \
            "የቦቱን ስም ከቴሌግራም መጠየቅ አልተሳካም።"
  bot_username="$(sed -n 's/^username=//p' <<< "$out" | tail -1)"
  [[ "$bot_username" =~ ^[A-Za-z][A-Za-z0-9_]{3,31}$ ]] || fail "Telegram did not give the bot's username" \
    "ቴሌግራም የቦቱን የተጠቃሚ ስም አልሰጠም።"
  set_line "$config_dir/api.env" MARKX_TELEGRAM_BOT_USERNAME "$bot_username"
  # Telegram sign-in and linking (D-101, D-093): on, with the secret made above.
  ensure_line "$config_dir/api.env" MARKX_TELEGRAM_LINKING_ENABLED true
}

deploy_and_certify() {
  if [[ -z "${MARKX_LAUNCH_SKIP_APT:-}" ]] && ! command -v certbot >/dev/null 2>&1; then
    step "certbot (Let's Encrypt's client), from Ubuntu" "certbot (የLet's Encrypt ደንበኛ)፣ ከUbuntu"
    DEBIAN_FRONTEND=noninteractive apt-get install -y -q certbot >> "$log_file" 2>&1 \
      || fail "certbot could not be installed" "certbot ሊጫን አልቻለም።"
  fi
  # D-197: also when the server's number has changed, and with it the address: the certificate that is there
  # is for the one before, and nothing starts with it. A broken move is settled by deploy.sh itself.
  # D-198: nor with one that has expired, as the copy of the settings may have it for a new machine.
  if [[ ! -f "$tls_dir/fullchain.pem" || ! -f "$tls_dir/privkey.pem" ]] \
     || ! openssl x509 -in "$tls_dir/fullchain.pem" -noout -checkend 0 >/dev/null 2>&1 \
     || { [[ "$host" == "$base_host" && ! -f "$config_dir/.move-under-way" ]] \
          && ! openssl x509 -in "$tls_dir/fullchain.pem" -noout -checkhost "$host" 2>/dev/null | grep -q "does match"; }; then
    step "a temporary certificate, so the web server can start" "ጊዜያዊ ሰርተፊኬት፣ የድር ሰርቨሩ እንዲጀምር"
    run_deploy_sh certificate temporary || fail "the temporary certificate failed (see the log)" \
      "ጊዜያዊ ሰርተፊኬቱ አልተሳካም።"
  fi
  step "deploy release $release (check, a verified backup, migrate, start; a few minutes)" \
       "ስሪት $release ማሰማራት (መፈተሽ፣ የተረጋገጠ ምትኬ፣ ማዛወር፣ ማስጀመር፤ ጥቂት ደቂቃዎች)"
  run_deploy_sh deploy "$release" || fail "the deployment failed: $(grep -E 'deploy\.sh:|FAILED|UNSAFE|MISSING' "$log_file" | tail -3 | tr '\n' ' ')" \
    "ማሰማራቱ አልተሳካም።"
  # As it is now: a move that was broken off has just been put back.
  host="$(get_line "$compose_env" MARKX_SITE_HOSTNAME)"; origin="https://$host"
  if certificate_is_real; then
    certificate_note="kept (not yet due)"
    certificate_am="ተይዟል (የሚታደስበት ጊዜ ገና አልደረሰም)"
  else
    step "the real certificate from Let's Encrypt for $host" "እውነተኛው ሰርተፊኬት ከLet's Encrypt ለ$host"
    if run_deploy_sh certificate issue; then
      certificate_note="issued now"
      certificate_am="አሁን ተሰጥቷል"
    elif [[ -f "/etc/letsencrypt/live/$host/fullchain.pem" ]] \
         && run_deploy_sh certificate install "/etc/letsencrypt/live/$host"; then
      certificate_note="installed from Let's Encrypt's copy"
      certificate_am="ከLet's Encrypt ቅጂ ተጭኗል"
    else
      certificate_note="NOT OBTAINED: browsers warn until it is (see the log; Let's Encrypt may limit sslip.io names: run this again later)"
      certificate_am="አልተገኘም፦ እስኪገኝ ድረስ አሳሾች ያስጠነቅቃሉ (መዝገቡን ይመልከቱ፤ Let's Encrypt የsslip.io ስሞችን ሊገድብ ይችላል፤ ቆይተው እንደገና ያስኪዱት)"
    fi
  fi
  # D-197: the site's own domain, when one is asked for: only when its name leads here and its certificate
  # is there; else the site stays at the address that it has, and the line says why.
  local wanted; wanted="$(get_line "$compose_env" MARKX_DOMAIN)"
  domain_note=""; domain_am=""
  if [[ -n "$wanted" && "$wanted" != none ]] || [[ "$host" != "$base_host" ]]; then
    step "the domain ${wanted:-none}" "ድረ-ገጹ የራሱ አድራሻ፦ ${wanted:-የለም}"
    run_deploy_sh domain apply || true
    domain_note="$(sed -n 's/^domain: //p' "$log_file" | tail -1)"
    host="$(get_line "$compose_env" MARKX_SITE_HOSTNAME)"; origin="https://$host"
    if [[ "$domain_note" == "NOT "* || -z "$domain_note" ]]; then
      domain_am="እስካሁን አልተቻለም (ምክንያቱ ከላይ በእንግሊዝኛ)። ድረ-ገጹ በ$origin እንዳለ ነው"
      domain_note="${domain_note:-NOT YET: see the log}"
    else domain_am="ድረ-ገጹ አሁን በ$origin ነው፤ የቀድሞው አድራሻም ወደዚያ ይመራል"; fi
    say "   $domain_note"
  fi
  step "the renewal and container-watch timers" "የእድሳትና የኮንቴይነር ክትትል ጊዜ ቆጣሪዎች"
  run_deploy_sh certificate install-timer || fail "the renewal timer could not be installed" "የእድሳት ጊዜ ቆጣሪው አልተጫነም።"
  run_deploy_sh watch install-timer || fail "the watch timer could not be installed" "የክትትል ጊዜ ቆጣሪው አልተጫነም።"
}

# -- 6. Telegram, the checks and the summary ------------------------------------------------------

check_everything() {
  step "Telegram's webhook" "የቴሌግራም ዌብሁክ"
  # The setup prints its line in English, then in Amharic.
  if telegram_out="$(compose exec -T api python -m markx.ops.telegram_setup webhook 2>>"$log_file")"; then
    telegram_note="$(head -1 <<< "$telegram_out" | sed 's/^telegram: //')"
    telegram_am="$(sed -n 2p <<< "$telegram_out" | sed 's/^ቴሌግራም፦ //')"
  else
    telegram_note="NOT SET: $(head -1 <<< "$telegram_out" | sed 's/^telegram: //')"
    telegram_am="አልተዘጋጀም፦ $(sed -n 2p <<< "$telegram_out" | sed 's/^ቴሌግራም፦ //')"
  fi
  [[ -n "$telegram_am" ]] || telegram_am="$telegram_note"
  printf '%s\n' "$telegram_out" >> "$log_file"
  step "the checks" "ፍተሻዎቹ"
  # What people typed into the site keeps an earlier name until they change it (D-196).
  old_name_note=""
  if ! grep -q '"earlier": \[\]' "$launch_dir/brand/name.json"; then
    old_name_note="$(MARKX_RELEASE="$release" MARKX_COMPOSE_ENV="$compose_env" "$deploy" old-name 2>>"$log_file" || true)"
    [[ "$old_name_note" != "No earlier name"* ]] || old_name_note=""
  fi
  check_note="PASSED"; check_am="አልፏል"
  run_deploy_sh check || { check_note="FAILED (see the log)"; check_am="አልተሳካም (መዝገቡን ይመልከቱ)"; }
  local cacert=() ready
  [[ -n "${MARKX_LAUNCH_CACERT:-}" ]] && cacert=(--cacert "$MARKX_LAUNCH_CACERT")
  ready="$(curl -sS --max-time 20 --noproxy '*' "${cacert[@]}" --resolve "$host:$https_port:127.0.0.1" \
            "https://$host:$https_port/api/v1/healthz/ready" 2>>"$log_file" || true)"
  if [[ "$ready" == *'"status":"ready"'* ]]; then
    site_note="ready over HTTPS"; site_am="በHTTPS ዝግጁ ነው"
  else
    site_note="NOT READY: $ready"; site_am="ዝግጁ አይደለም (መዝገቡን ይመልከቱ)"
  fi
  # D-150: said as it is, by what Telegram answers now; nobody gets a message, and the chat
  # is not named.
  local alerts
  alerts="$(compose exec -T worker python -m markx.ops.notify check 2>>"$log_file" | sed -n 's/^alerts=//p' | tail -1 || true)"
  case "$alerts" in
    on)
      alerts_note="ON: they reach a Telegram chat (Telegram was asked just now)"
      alerts_am="በርተዋል፦ ወደ አንድ የቴሌግራም ውይይት ይደርሳሉ (ቴሌግራም አሁን ተጠይቋል)" ;;
    off)
      alerts_note="OFF: only to the log until a Telegram chat is set (MARKX_ALERT_TELEGRAM_CHAT_ID)"
      alerts_am="ጠፍተዋል፦ የቴሌግራም ውይይት እስኪቀመጥ ድረስ ወደ መዝገቡ ብቻ (MARKX_ALERT_TELEGRAM_CHAT_ID)" ;;
    refused)
      alerts_note="NOT ARRIVING: a Telegram chat is set, and Telegram does not let the bot write there"
      alerts_am="አይደርሱም፦ የቴሌግራም ውይይት ተቀምጧል፤ ቴሌግራም ግን ቦቱ እዚያ እንዲጽፍ አይፈቅድም" ;;
    *)
      alerts_note="NOT KNOWN: Telegram could not be asked just now (see deploy.sh alert-test)"
      alerts_am="አልታወቀም፦ ቴሌግራምን አሁን መጠየቅ አልተቻለም (deploy.sh alert-test ይመልከቱ)" ;;
  esac
  backup_note="no verified set yet (see deploy.sh status)"
  backup_am="እስካሁን የተረጋገጠ ምትኬ የለም (deploy.sh status ይመልከቱ)"
  if compose run --rm --no-deps -T backup python -m markx.backup check >> "$log_file" 2>&1; then
    backup_note="a verified set in gs://$backups_bucket"
    backup_am="የተረጋገጠ ምትኬ በgs://$backups_bucket ውስጥ አለ"
  fi
  # BK-5: an encrypted copy of this server's secrets, after any was made.
  if (( ${#created[@]} > 0 )) || ! compgen -G "$backup_dir/escrow/markx-secrets-*.json" >/dev/null; then
    run_deploy_sh escrow-secrets || {
      backup_note+="; the secrets copy FAILED (see the log)"
      backup_am+="፤ የሚስጥሮቹ ቅጂ አልተሳካም (መዝገቡን ይመልከቱ)"
    }
  fi
}

summary() {
  local recovery_keys; recovery_keys="$(compgen -G "$recovery_dir/recovery-*.key" | tr '\n' ' ' || true)"
  say ""
  say "$brand launch: DONE   /   $brand_am ማስጀመሪያ፦ ተጠናቋል"
  say "  address       $origin"
  [[ -z "${domain_note:-}" ]] || say "  domain        $domain_note"
  say "  release       $release (from $launch_branch)"
  say "  images        $images_note"
  say "  site          $site_note"
  say "  certificate   $certificate_note; renewed twice a day"
  say "  checks        deploy.sh check: $check_note"
  if [[ "$(get_line "$compose_env" MARKX_BOT_CHECK_PROVIDER)" == off ]]; then
    say "  bot check     OFF (the founder's launch decision, PROVISIONAL P-111-1): sign-in codes and"
    say "                guest orders pass without the 'are you a person' check"
  else
    say "  bot check     $(get_line "$compose_env" MARKX_BOT_CHECK_PROVIDER)"
  fi
  say "  files         Google Cloud Storage, this server's own account, no key: gs://$files_bucket"
  say "                (documents) and gs://$pictures_bucket (pictures, at $media_origin)"
  say "  backups       $backup_note; nothing is ever deleted by this server"
  say "  telegram      $telegram_note"
  say "  alerts        $alerts_note"
  if (( ${#created[@]} > 0 )); then
    say "  made now      ${#created[@]} setting(s) and secret(s), in $config_dir (never printed)"
  else
    say "  made now      nothing: every setting and secret was already there"
  fi
  if [[ -n "$recovery_keys" ]]; then
    say "  ACTION        the backup RECOVERY key is still on this server: $recovery_keys"
    say "                copy it to the founder's safe place (F-19), then delete it here; without it"
    say "                no backup can ever be opened, and with it on the server a thief can open them"
  fi
  say "  next          create the first staff account (docs/DEPLOYMENT.md, 'After the launch')"
  if [[ -n "${old_name_note:-}" ]]; then
    say "  earlier name  still stands in what people typed; each is changed on its own page:"
    say "$(sed 's/^/                /' <<<"$old_name_note")"
  fi
  say "  log           $log_file"
  say ""
  # The same, in Amharic.
  say "  አድራሻ          $origin"
  [[ -z "${domain_am:-}" ]] || say "  የራሱ አድራሻ      $domain_am"
  say "  ስሪት            $release (ከ$launch_branch)"
  say "  ምስሎች           $images_am"
  say "  ጣቢያው           $site_am"
  say "  ሰርተፊኬት         $certificate_am፤ በቀን ሁለት ጊዜ ይታደሳል"
  say "  ፍተሻዎች          deploy.sh check፦ $check_am"
  if [[ "$(get_line "$compose_env" MARKX_BOT_CHECK_PROVIDER)" == off ]]; then
    say "  «ሰው ነዎት?»      ጠፍቷል (የመሥራቹ የማስጀመሪያ ውሳኔ፣ ጊዜያዊ P-111-1)፦ የመግቢያ ኮዶችና የእንግዳ"
    say "                 ትዕዛዞች ያለዚህ ማረጋገጫ ያልፋሉ"
  else
    say "  «ሰው ነዎት?»      $(get_line "$compose_env" MARKX_BOT_CHECK_PROVIDER)"
  fi
  say "  ፋይሎች           Google Cloud Storage፣ በዚህ ሰርቨር የራሱ መለያ፣ ያለ ቁልፍ፦ gs://$files_bucket"
  say "                 (ሰነዶች) እና gs://$pictures_bucket (ሥዕሎች፣ በ$media_origin)"
  say "  ምትኬዎች          $backup_am፤ ይህ ሰርቨር ምንም ምትኬ አያጠፋም"
  say "  ቴሌግራም          $telegram_am"
  say "  ማንቂያዎች         $alerts_am"
  if (( ${#created[@]} > 0 )); then
    say "  አሁን የተሠሩ       ${#created[@]} ቅንብሮችና ሚስጥሮች፣ በ$config_dir (አይታተሙም)"
  else
    say "  አሁን የተሠሩ       ምንም፦ ሁሉም ቅንብሮችና ሚስጥሮች ቀድመው ነበሩ"
  fi
  if [[ -n "$recovery_keys" ]]; then
    say "  እርምጃ           የምትኬ መክፈቻ (RECOVERY) ቁልፉ አሁንም በዚህ ሰርቨር ላይ ነው፦ $recovery_keys"
    say "                 ወደ መሥራቹ ደህንነቱ የተጠበቀ ቦታ ይቅዱትና (F-19) እዚህ ያጥፉት፤ ያለ እሱ ምንም ምትኬ"
    say "                 ሊከፈት አይችልም፤ በሰርቨሩ ላይ ካለ ደግሞ ሌባ ሊከፍታቸው ይችላል"
  fi
  say "  ቀጣይ            የመጀመሪያውን የሠራተኛ መለያ ይፍጠሩ (docs/DEPLOYMENT.md፣ 'After the launch')"
  if [[ -n "${old_name_note:-}" ]]; then
    say "  የቀድሞው ስም        ሰዎች በጻፉት ውስጥ አሁንም አለ፤ ከላይ ያለው ዝርዝር የት እንደሆነና የት እንደሚቀየር ይናገራል"
  fi
  say "  መዝገብ           $log_file"
  return 0
}

main() {
  # This copy's own content, to run the newer one if main brings a change.
  local own; own="$(sha256sum < "${BASH_SOURCE[0]}")"
  check_the_server
  install -d -o 0 -g 0 -m 700 "$log_dir"
  log_file="$log_dir/launch-$(date -u +%Y%m%dT%H%M%SZ).log"
  : > "$log_file"; chmod 600 "$log_file"
  step "the code from $launch_branch" "ኮዱ ከ$launch_branch"
  take_the_code
  # Run the newest copy of this script: the one just taken from main.
  if [[ -z "${MARKX_LAUNCH_FRESH:-}" && "$own" != "$(sha256sum < "$launch_dir/infra/production/launch.sh")" ]]; then
    step "main has a newer copy of this script: running it" "main የዚህ ስክሪፕት አዲስ ቅጂ አለው፦ እሱ ይሠራል"
    export MARKX_LAUNCH_FRESH=1
    exec bash "$launch_dir/infra/production/launch.sh" "$@"
  fi
  step "this server, its address and its buckets" "ይህ ሰርቨር፣ አድራሻውና ባልዲዎቹ"
  read_the_token
  find_the_address
  check_google
  step "settings and secrets in $config_dir (made once, never overwritten, never printed)" \
       "ቅንብሮችና ሚስጥሮች በ$config_dir (አንድ ጊዜ ይሠራሉ፤ በጭራሽ አይተኩም፣ አይታተሙም)"
  make_the_settings
  step "the images of $release: ready-made by GitHub, or built here (then several minutes)" \
       "የ$release ምስሎች፦ በGitHub የተዘጋጁ፣ ወይም እዚህ የሚገነቡ (ያኔ ብዙ ደቂቃዎች)"
  get_the_images
  step "the bot's name, from Telegram" "የቦቱ ስም፣ ከቴሌግራም"
  get_the_bot_username
  deploy_and_certify
  check_everything
  summary
}

# Sourced (the tests call the functions one by one), it stops here.
[[ "${BASH_SOURCE[0]}" == "$0" ]] || return 0
main "$@"; exit $?

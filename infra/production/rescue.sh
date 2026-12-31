#!/usr/bin/env bash
# The machine is gone (D-198): on a NEW server, everything is brought back from Google's store alone. The
# founder starts it from Google Cloud Shell with one line (google_rescue.py; docs/runbooks/the-machine-is-gone.md):
# nobody types this one by hand.
#
#   rescue.sh < given.json       {"key": the recovery key, "signers": [..], "bucket": .., "prefix": .., "at": "last"}
#
#   1. looks that this is an empty server
#   2. the newest version of the code, and its images
#   3. the server's settings and secrets, from their encrypted copy
#   4. the database: the newest whole copy, and every piece of its log after it, up to the last minutes
#   5. the launch, as always: it finds everything there and starts the site
#   6. new certificates, and a new copy of the settings
#
# The recovery key comes through the standard input, lies in the memory of this machine alone (a place of its
# own that is never swapped to the disk) while it is needed, and is gone before the site starts. Nothing secret is printed. A step that was finished is not
# done again when this runs once more. The pictures and papers are in Google's stores and were never gone.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# The places, the words and the small tools of the launch.
# shellcheck source=/dev/null
source "$here/launch.sh"

work="${MARKX_RESCUE_DIR:-/var/lib/markx/rescue}"
in_memory=/run/markx-key
keys="${MARKX_RESCUE_KEYS:-$in_memory/rescue}"
began=$SECONDS
done_before() { [[ -f "$work/$1" ]]; }
note_done() { date -u +%Y-%m-%dT%H:%M:%SZ > "$work/$1"; }
forget_the_key() { rm -rf "$keys"; }
# The phone may lose the connection: what was begun goes on.
trap '' HUP PIPE

# One at a time: a line that is pasted twice looks on, and does not begin a second one.
one_at_a_time() {
  exec {turn}<>"$work/turn"
  flock -n "$turn" || fail "it is being brought back at this moment already" "አሁን በመመለስ ላይ ነው።"
  trap forget_the_key EXIT  # only from here on it is this one's key
}
# As google_rescue.py made it for the key; made here too when somebody else calls this.
a_place_in_memory() {
  [[ -z "${MARKX_RESCUE_KEYS:-}" ]] || return 0
  mountpoint -q "$in_memory" && return 0
  install -d -m 700 "$in_memory"
  mount -t tmpfs -o noswap,size=1m,mode=700 markx-key "$in_memory" 2>/dev/null || mount -t tmpfs -o size=1m,mode=700 markx-key "$in_memory"
}

given() { python3 -c 'import json, sys; v = json.load(open(sys.argv[1]))[sys.argv[2]]; print("\n".join(v) if isinstance(v, list) else v)' "$keys/given.json" "$1"; }

take_what_is_given() {
  a_place_in_memory; forget_the_key; install -d -o 999 -g 999 -m 700 "$keys"
  (umask 077; cat > "$keys/given.json")
  given key > "$keys/recovery.key"
  [[ "$(head -c 28 "$keys/recovery.key")" == MARKX-BACKUP-RECOVERY-KEY-1: ]] || fail "no recovery key was given" "የመክፈቻ ቁልፉ አልተሰጠም።"
  bucket="$(given bucket)"; prefix="$(given prefix)"; at="$(given at)"
  local n=0 line
  while IFS= read -r line; do printf '%s\n' "$line" > "$keys/signer-$n.key"; n=$((n + 1)); done < <(given signers)
  (( n )) || fail "no signer was given: without it nobody knows whether a backup is ours" "የፊርማ ቁልፉ አልተሰጠም።"
  rm -f "$keys/given.json"
  chown -R 999:999 "$keys"; chmod 400 "$keys"/*.key
}

look_that_it_is_empty() {
  install -d -o 0 -g 0 -m 700 "$work" "$log_dir"
  if [[ -f "$compose_env" ]] && ! done_before settings; then
    fail "this server has settings already ($compose_env): it is no new one, and nothing is put over it" \
         "ይህ ሰርቨር አስቀድሞ ቅንብሮች አሉት፤ አዲስ አይደለም። በምንም ላይ አልጽፍም።"
  fi
  # A small machine needs room beside its memory, as the first one had.
  if [[ -z "$rehearsal" && -z "$(swapon --noheadings --show 2>/dev/null)" ]]; then
    fallocate -l 4G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile \
      && { grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab; } \
      || fail "no swap could be made" "የswap ቦታ ማዘጋጀት አልተቻለም።"
  fi
}

# The backup program of this version, against the store, with the key. It is a tool here, and no server:
# only so does it take the recovery key at all (BK-2).
backup_program() { # arguments...
  local extra=() data=()
  # The volume only once it is made for this: a name that Docker does not know yet would make one.
  [[ "$1" != bring-back ]] || data=(-v "$volume:/data" -v "$work/pieces:/pieces")
  if [[ "$rehearsal" == 1 ]]; then
    extra=(--network markx-rehearsal-standins -e "MARKX_BACKUP_DESTINATION_ENDPOINT_URL=$inside_url" -e "MARKX_GCS_METADATA_URL=$inside_url")
  else extra=(--network host); fi
  docker run --rm -i "${extra[@]}" --user 999:999 -e MARKX_ENV=local -e MARKX_BACKUP_DESTINATION=gcs \
    -e "MARKX_BACKUP_DESTINATION_BUCKET=$bucket" -e "MARKX_BACKUP_DESTINATION_PREFIX=$prefix" -e MARKX_BACKUP_WORK_DIR=/tmp/work \
    -v "$keys:/keys:ro" -v "$work/out:/out" "${data[@]}" \
    "$image_prefix/backup:$release" python -m markx.backup "$@" 2>> "$log_file"
}
with_the_key() { # the parts of the command that name the keys
  local one; printf -- '--recovery-key\n/keys/recovery.key\n'
  for one in "$keys"/signer-*.key; do printf -- '--signer\n/keys/%s\n' "$(basename "$one")"; done
}

get_the_programs() {
  take_the_code
  # What deploy.sh needs to know to fetch or build the images; the real settings come next.
  local meanwhile="$work/compose.env"
  if [[ ! -f "$compose_env" ]]; then
    cat > "$meanwhile" <<EOF
MARKX_ENV=$stage
MARKX_CONFIG_DIR=$config_dir
MARKX_SITE_HOSTNAME=new-server.invalid
MARKX_PUBLIC_ORIGIN=https://new-server.invalid
MARKX_MEDIA_ORIGIN=https://new-server-media.invalid
MARKX_IMAGE_PREFIX=$image_prefix
EOF
  else meanwhile="$compose_env"; fi
  install -d -o 0 -g 0 -m 700 "$config_dir"
  MARKX_COMPOSE_ENV="$meanwhile" "$deploy" images "$release" >> "$log_file" 2>&1 \
    || fail "the images could not be fetched or built" "ምስሎቹ አልተዘጋጁም።"
  rm -f "$work/compose.env"
}

bring_the_settings_back() {
  if done_before settings; then return 0; fi
  # The way before broke off inside this step: what it left is no settings.
  rm -rf "$work/out"; install -d -o 999 -g 999 -m 700 "$work/out"
  mapfile -t words < <(with_the_key)
  backup_program open-secrets --from-destination "${words[@]}" --out /out/secrets >> "$log_file" \
    || fail "the copy of the settings could not be opened (see the log)" "የቅንብሮቹ ቅጂ ሊከፈት አልቻለም።"
  local from="$work/out/secrets" name
  for name in api.env postgres.env migrate.env backup.env web.env; do
    [[ ! -f "$from/$name" ]] || install -o 0 -g 0 -m 600 "$from/$name" "$config_dir/$name"
  done
  install -o 0 -g 0 -m 644 "$from/backup-public.key" "$config_dir/backup-public.key"
  install -o 999 -g 999 -m 400 "$from/backup-signing.key" "$config_dir/backup-signing.key"
  if [[ -f "$from/tls/fullchain.pem" && -f "$from/tls/privkey.pem" ]]; then
    install -d -o 0 -g 0 -m 755 "$tls_dir"
    install -o 0 -g 0 -m 644 "$from/tls/fullchain.pem" "$tls_dir/fullchain.pem"
    install -o 101 -g 101 -m 400 "$from/tls/privkey.pem" "$tls_dir/privkey.pem"
  fi
  # The launch takes the bot's token from a file of its own.
  install -d -o 0 -g 0 -m 700 "$config_dir/secrets"
  if [[ ! -f "$token_file" ]]; then
    (umask 077; get_line "$config_dir/api.env" MARKX_TELEGRAM_BOT_TOKEN > "$token_file")
  fi
  # Last: with it the settings are there.
  note_done settings
  install -o 0 -g 0 -m 644 "$from/compose.env" "$compose_env"
  rm -rf "$work/out"
}

bring_the_database_back() {
  if done_before database; then return 0; fi
  local database=markx-rescue-db image words
  docker rm -f "$database" >/dev/null 2>&1 || true
  # Only what an earlier try of this very step left may go: its mark is on it.
  if docker volume inspect "$volume" >/dev/null 2>&1; then
    [[ "$(docker volume inspect "$volume" --format '{{index .Labels "markx.rescue"}}')" == making ]] \
      || fail "this server has a database already ($volume): nothing is put over it" "ይህ ሰርቨር አስቀድሞ የውሂብ ጎታ አለው። በላዩ ላይ አልጽፍም።"
    docker volume rm "$volume" >/dev/null
  fi
  docker volume create --label "com.docker.compose.project=markx-$stage" --label com.docker.compose.volume=postgres-data \
    --label markx.rescue=making "$volume" >/dev/null
  rm -rf "$work/pieces" "$work/out"; install -d -o 999 -g 999 -m 700 "$work/pieces" "$work/out"
  image="$(sed -n 's/^    image: \(postgres:17[^ ]*\)$/\1/p' "$launch_dir/infra/production/compose.yaml" | head -1)"
  docker run --rm --user 0 -v "$volume:/data" --entrypoint chown "$image" 999:999 /data
  mapfile -t words < <(with_the_key)
  backup_program bring-back --at "$at" "${words[@]}" --data /data --pieces /pieces | tee -a "$log_file" | sed 's/^/   /' \
    || fail "the database could not be brought back (see the log)" "የውሂብ ጎታው ሊመለስ አልቻለም።"
  # Whoever was deleted since then is deleted again, before the site opens (D-204; deploy.sh does it).
  backup_program gone "${words[@]}" --out /out/deleted.jsonl | tee -a "$log_file" | sed 's/^/   /' \
    || fail "the list of who was deleted could not be fetched (see the log)" "የተሰረዙ መለያዎች ዝርዝር ሊመጣ አልቻለም።"
  install -o 0 -g 0 -m 600 "$work/out/deleted.jsonl" "$config_dir/deleted.jsonl"
  forget_the_key
  # As on the server it hands its log over: the new database begins with a small piece that says from where
  # it goes on, and only now is that written. Without it in the store a second loss could not be mended.
  install -d -o 0 -g 0 -m 755 "$backup_dir"
  rm -rf "$backup_dir/minutes/from-database"  # of an earlier try of this step
  install -d -o 999 -g 999 -m 700 "$backup_dir/minutes" "$backup_dir/minutes/from-database"
  docker run -d --name "$database" --network none -v "$volume:/var/lib/postgresql/data" -v "$work/pieces:/pieces:ro" \
    -v "$backup_dir/minutes:/minutes" -v "$launch_dir/infra/postgres:/markx-database:ro" \
    "$image" postgres -c timezone=UTC -c archive_mode=on -c 'archive_command=sh /markx-database/archive.sh "%p" "%f"' >/dev/null
  local try
  for (( try = 0; try < 3600; try++ )); do
    [[ "$(docker exec "$database" psql -U postgres -d markx -qAt -c 'select pg_is_in_recovery()' 2>/dev/null)" == f ]] && break
    [[ "$(docker inspect "$database" --format '{{.State.Running}}')" == true ]] \
      || { docker logs --tail 30 "$database" >> "$log_file" 2>&1; fail "the database did not start with what was brought back (see the log)" "የውሂብ ጎታው አልተነሳም።"; }
    sleep 1
  done
  last_order="$(docker exec "$database" psql -U postgres -d markx -qAt -F ' ' -c \
    "select code, to_char(created_at at time zone 'Africa/Addis_Ababa', 'YYYY-MM-DD HH24:MI:SS') from orders order by created_at desc limit 1" 2>/dev/null || true)"
  printf '%s\n' "$last_order" > "$work/last-order"
  docker stop -t 120 "$database" >/dev/null; docker rm "$database" >/dev/null
  docker run --rm -i --user 999:999 --network none -v "$volume:/data" "$image_prefix/backup:$release" \
    python -c 'from pathlib import Path; from markx.backup.minutes_back import forget_how_it_was_brought_back as f; f(Path("/data"))'
  rm -rf "$work/pieces" "$work/out"
  note_done database
}

main_of_the_rescue() {
  volume="markx-${stage}_postgres-data"
  image_prefix="${MARKX_LAUNCH_IMAGE_PREFIX:-markx}"
  check_the_server
  look_that_it_is_empty
  one_at_a_time
  log_file="$log_dir/rescue-$(date -u +%Y%m%dT%H%M%SZ).log"; : > "$log_file"; chmod 600 "$log_file"
  take_what_is_given
  step "the newest version of $launch_branch and its images (some minutes)" "አዲሱ ስሪትና ምስሎቹ (ጥቂት ደቂቃዎች)"
  get_the_programs
  step "the settings and secrets, from their encrypted copy" "ቅንብሮቹና ሚስጥሮቹ፣ ከተመሰጠረው ቅጂያቸው"
  bring_the_settings_back
  step "the database, up to the last minutes" "የውሂብ ጎታው፣ እስከ መጨረሻዎቹ ደቂቃዎች"
  bring_the_database_back
  last_order="$(cat "$work/last-order" 2>/dev/null || true)"
  forget_the_key
  say "RESCUE the last order that is there: ${last_order:-none} (Addis Ababa time), after $((SECONDS - began)) s"
  step "the launch, as always" "ማስጀመሪያው፣ እንደ ሁልጊዜው"
  MARKX_BROUGHT_BACK=1 MARKX_LAUNCH_FRESH=1 bash "$launch_dir/infra/production/launch.sh" || fail "the launch did not end well; everything that was brought back is there. Run this once more" \
    "ማስጀመሪያው አልተሳካም፤ የተመለሰው ሁሉ ግን አለ። ይህን እንደገና ያስኪዱት።"
  step "new certificates, so that they are renewed here from now on" "አዲስ ሰርተፊኬቶች፣ ከአሁን በኋላ እዚህ እንዲታደሱ"
  run_deploy_sh certificate issue || say "   not yet: the certificate that was brought back goes on until it ends; run: deploy.sh certificate issue"
  run_deploy_sh escrow-secrets || say "   the copy of the settings was not made: run deploy.sh escrow-secrets"
  note_done all
  say "RESCUE DONE after $((SECONDS - began)) s; the last order that is there: ${last_order:-none} (Addis Ababa time)"
}

[[ "${BASH_SOURCE[0]}" == "$0" ]] || return 0
main_of_the_rescue

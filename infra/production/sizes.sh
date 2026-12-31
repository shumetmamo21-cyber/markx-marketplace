#!/usr/bin/env bash
# The share of the machine that each part of MarkX gets (D-199). Sourced by launch.sh, which asks for it at
# each launch, so a bigger machine is really used from its first launch on, and a smaller one is not
# overrun. docs/runbooks/a-bigger-machine.md.
#
# A size that somebody chose by hand in compose.env stays. MARKX_SIZES_WRITTEN, in the same file, says
# what the launch wrote itself: a size that is not what stands there was changed by a person. The file
# goes into the copy of the secrets, so this is known on another machine too.

# What the launch wrote before D-199, once, for 2 GB; and 2 processes of the API from 4 GB on.
sizes_before_d199="MARKX_POSTGRES_MEMORY=512m MARKX_API_MEMORY=512m MARKX_WORKER_MEMORY=352m MARKX_WEB_MEMORY=288m
  MARKX_PROXY_MEMORY=64m MARKX_BACKUP_MEMORY=256m MARKX_MIGRATE_MEMORY=384m MARKX_API_WORKERS=1 MARKX_API_WORKERS=2"

# KEY=VALUE for a machine with so many MiB of memory and so many processors. All numbers here are
# PROVISIONAL (P-199-1), and measured (D-199, section 4).
sizes_for() { # MiB of memory, processors
  local mem="$1" cpus="$2" processes=1 half=0.5
  if (( mem < 3072 )); then
    # An e2-small, as the live server: exactly what it had before D-199. The limits add up to 1.9 GB,
    # and 4 GB of swap take a peak.
    cat <<'EOF'
MARKX_API_WORKERS=1
MARKX_WEB_PROCESSES=1
MARKX_POSTGRES_MEMORY=512m
MARKX_API_MEMORY=512m
MARKX_WORKER_MEMORY=352m
MARKX_WEB_MEMORY=288m
MARKX_PROXY_MEMORY=64m
MARKX_BACKUP_MEMORY=256m
MARKX_MIGRATE_MEMORY=384m
MARKX_POSTGRES_CPUS=1.0
MARKX_API_CPUS=1.0
MARKX_WEB_CPUS=1.0
MARKX_WORKER_CPUS=0.5
MARKX_PROXY_CPUS=0.5
MARKX_POSTGRES_PIDS=256
MARKX_API_PIDS=256
MARKX_WEB_PIDS=128
MARKX_DB_SHARED_BUFFERS=128MB
MARKX_DB_CACHE=4GB
MARKX_DB_WORK_MEM=4MB
MARKX_DB_MAINTENANCE_MEM=64MB
MARKX_DB_CONNECTIONS=100
EOF
    return 0
  fi
  # A process of the API or of the website can keep one processor busy, and needs its memory. Each
  # process of the API works out one password at a time (MARKX_PASSWORD_PLACES), so these grow with it.
  processes=$(( mem / 1700 ))
  (( processes <= cpus )) || processes="$cpus"
  (( processes <= 16 )) || processes=16
  local api=480 web=288 worker=448 backup=320 proxy=96 work_mem=8
  if (( mem >= 6144 )); then api=640 web=448 worker=768 backup=384 proxy=128 work_mem=16 half=1.0; fi
  # The database gets what is left, after a tenth for the machine itself.
  local postgres=$(( mem - mem / 10 - processes * (api + web) - worker - backup - proxy ))
  local maintenance=$(( postgres / 16 ))
  (( maintenance >= 64 )) || maintenance=64
  (( maintenance <= 1024 )) || maintenance=1024
  # Each process has at most 30 connections (core/db.py), and so has the worker; 40 are for the backup,
  # the migration and whoever looks.
  local connections=$(( 40 + 30 * (processes + 1) ))
  cat <<EOF
MARKX_API_WORKERS=$processes
MARKX_WEB_PROCESSES=$processes
MARKX_POSTGRES_MEMORY=${postgres}m
MARKX_API_MEMORY=$(( processes * api ))m
MARKX_WORKER_MEMORY=${worker}m
MARKX_WEB_MEMORY=$(( processes * web ))m
MARKX_PROXY_MEMORY=${proxy}m
MARKX_BACKUP_MEMORY=${backup}m
MARKX_MIGRATE_MEMORY=640m
MARKX_POSTGRES_CPUS=$cpus.0
MARKX_API_CPUS=$processes.0
MARKX_WEB_CPUS=$processes.0
MARKX_WORKER_CPUS=$half
MARKX_PROXY_CPUS=$half
MARKX_POSTGRES_PIDS=$(( connections + 156 ))
MARKX_API_PIDS=$(( 128 + 128 * processes ))
MARKX_WEB_PIDS=$(( 64 + 64 * processes ))
MARKX_DB_SHARED_BUFFERS=$(( postgres / 4 ))MB
MARKX_DB_CACHE=$(( postgres * 3 / 4 ))MB
MARKX_DB_WORK_MEM=${work_mem}MB
MARKX_DB_MAINTENANCE_MEM=${maintenance}MB
MARKX_DB_CONNECTIONS=$connections
EOF
}

machine_memory() { # -> MiB
  local meminfo="${MARKX_LAUNCH_MEMINFO:-/proc/meminfo}" kb
  kb="$(awk '$1 == "MemTotal:" {print $2}' "$meminfo" 2>/dev/null || true)"
  [[ "$kb" =~ ^[0-9]+$ ]] || fail "the server's memory could not be read from $meminfo" \
    "የሰርቨሩ ማህደረ ትውስታ መጠን ከ$meminfo ሊነበብ አልቻለም።"
  echo $(( kb / 1024 ))
}

machine_processors() {
  local n="${MARKX_LAUNCH_PROCESSORS:-$(nproc)}"
  [[ "$n" =~ ^[1-9][0-9]*$ ]] || fail "the server's processors could not be counted" "የሰርቨሩ ፕሮሰሰሮች ሊቆጠሩ አልቻሉም።"
  echo "$n"
}

# Writes what this machine gets into compose.env, and says what changed and what stays by hand.
give_each_its_share() {
  local mem cpus sizes written one key value now changed=() kept=() note=()
  mem="$(machine_memory)"; cpus="$(machine_processors)"
  sizes="$(sizes_for "$mem" "$cpus")"
  written="$(get_line "$compose_env" MARKX_SIZES_WRITTEN)"
  written="${written//,/ }"
  [[ -n "$written" ]] || written="$sizes_before_d199"
  written=" $(tr -s ' \n' ' ' <<<"$written") "
  for one in $sizes; do
    key="${one%%=*}"; value="${one#*=}"; now="$(get_line "$compose_env" "$key")"
    if [[ -n "$now" && "$written" != *" $key=$now "* ]]; then
      # More processors than there are, and Docker would not start that part.
      [[ "$key" != *_CPUS ]] || awk -v a="$now" -v b="$cpus" 'BEGIN { exit !(a + 0 <= b + 0) }' \
        || fail "$compose_env has $key=$now, chosen by hand, and this machine has only $cpus processors: take the line away" \
                "በ$compose_env ውስጥ $key=$now በእጅ ተመርጧል፤ ይህ ሰርቨር ግን ያለው $cpus ፕሮሰሰሮች ብቻ ነው። መስመሩን ያጥፉት።"
      kept+=("$key=$now")
      continue
    fi
    note+=("$one")
    [[ "$now" == "$value" ]] && continue
    [[ -z "$now" ]] || changed+=("$key: $now -> $value")
    set_line "$compose_env" "$key" "$value" 644
  done
  one="$(IFS=,; echo "${note[*]}")"
  [[ "$(get_line "$compose_env" MARKX_SIZES_WRITTEN)" == "$one" ]] || set_line "$compose_env" MARKX_SIZES_WRITTEN "$one" 644
  local processes; processes="$(get_line "$compose_env" MARKX_API_WORKERS)"
  step "this machine: $mem MiB of memory, processors: $cpus; processes of the API: $processes, of the website: $(get_line "$compose_env" MARKX_WEB_PROCESSES); memory of the database: $(get_line "$compose_env" MARKX_POSTGRES_MEMORY)" \
    "ይህ ሰርቨር፦ ማህደረ ትውስታ $mem MiB፣ ፕሮሰሰሮች፦ $cpus"
  (( ! ${#changed[@]} )) || step "the machine is another one than before, so these are different now: $(IFS=';'; echo "${changed[*]}")" \
    "ሰርቨሩ ከበፊቱ የተለየ ስለሆነ ለእያንዳንዱ ክፍል ያለው ድርሻ ተቀይሯል።"
  (( ! ${#kept[@]} )) || step "chosen by hand, and kept: $(IFS=' '; echo "${kept[*]}")" "በእጅ የተመረጠ፣ እንዳለ የቀረ፦ $(IFS=' '; echo "${kept[*]}")"
}

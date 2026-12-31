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

# What a person chose, by its key. What depends on such a value is reckoned from it, and not from the
# machine: a database that is kept at 768 MB must not take 2 GB for its buffers.
declare -A by_hand=()
hand_mib() { # key, what the machine would give it -> MiB. Read as Docker reads it: 768m, 768MiB, 1.5g, 1 GB
  local value="${by_hand[$1]:-}" number unit mib
  [[ -n "$value" ]] || { echo "$2"; return; }
  value="${value,,}"
  # One that nobody can read is taken for a small one: too little of the rest never hurts.
  [[ "$value" =~ ^([0-9]+)(\.[0-9]+)?\ ?([bkmgt]?)i?b?$ ]] || { at_most 512 "$2"; return; }
  number="${BASH_REMATCH[1]}${BASH_REMATCH[2]}"; unit="${BASH_REMATCH[3]}"
  mib="$(awk -v n="$number" -v u="$unit" 'BEGIN { f["t"] = 1048576; f["g"] = 1024; f["m"] = 1; f["k"] = 1 / 1024
    printf "%d", n * (u in f ? f[u] : 1 / 1048576) }')"
  # 0 is "no limit" for Docker: then the part has what the machine would give it, and more.
  (( mib >= 1 )) && echo "$mib" || echo "$2"
}
hand_number() { [[ "${by_hand[$1]:-}" =~ ^[1-9][0-9]{0,2}$ ]] && echo "${by_hand[$1]}" || echo "$2"; }
at_most() { (( $1 <= $2 )) && echo "$1" || echo "$(( $2 < 1 ? 1 : $2 ))"; }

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
MARKX_DB_SHM=256m
EOF
    processes="$(hand_number MARKX_API_WORKERS 1)"
    echo "MARKX_DB_CONNECTIONS=$(( processes == 1 ? 100 : 40 + 30 * (processes + 1) ))"
    return 0
  fi
  # A process of the API or of the website can keep one processor busy, and needs its memory. Each
  # process of the API works out one password at a time (MARKX_PASSWORD_PLACES), so these grow with it.
  processes=$(( mem / 1700 ))
  (( processes <= cpus )) || processes="$cpus"
  (( processes <= 16 )) || processes=16
  local api=480 web=288 worker=448 backup=320 proxy=96 work_mem=8 shm=256
  # What large queries share at the same moment lies in the database's part of the shared memory: it
  # grows with what each of them may take.
  if (( mem >= 6144 )); then api=640 web=448 worker=768 backup=384 proxy=128 work_mem=16 shm=1024 half=1.0; fi
  local others; others=$(( mem / 10 + $(hand_mib MARKX_WORKER_MEMORY "$worker") + $(hand_mib MARKX_BACKUP_MEMORY "$backup") + $(hand_mib MARKX_PROXY_MEMORY "$proxy") ))
  # The database gets what is left, after a tenth for the machine itself; and it needs a gigabyte.
  while (( processes > 1 && mem - others - processes * (api + web) < 1000 )); do processes=$(( processes - 1 )); done
  # Never more processes than what a person kept can carry.
  local apis webs api_memory web_memory
  apis="$(hand_number MARKX_API_WORKERS "$(at_most "$processes" "$(( $(hand_mib MARKX_API_MEMORY 1000000) / 480 ))")")"
  webs="$(hand_number MARKX_WEB_PROCESSES "$(at_most "$processes" "$(( $(hand_mib MARKX_WEB_MEMORY 1000000) / 288 ))")")"
  api_memory="$(hand_mib MARKX_API_MEMORY "$(( apis * api ))")"
  web_memory="$(hand_mib MARKX_WEB_MEMORY "$(( webs * web ))")"
  local postgres=$(( mem - others - api_memory - web_memory ))
  (( postgres >= 512 )) || postgres=512
  postgres="$(hand_mib MARKX_POSTGRES_MEMORY "$postgres")"
  local maintenance=$(( postgres / 16 ))
  (( maintenance >= 64 )) || maintenance=64
  (( maintenance <= 1024 )) || maintenance=1024
  # Each process has at most 30 connections (core/db.py), and so has the worker; 40 are for the backup,
  # the migration and whoever looks.
  local connections=$(( 40 + 30 * (apis + 1) ))
  cat <<EOF
MARKX_API_WORKERS=$apis
MARKX_WEB_PROCESSES=$webs
MARKX_POSTGRES_MEMORY=${postgres}m
MARKX_API_MEMORY=${api_memory}m
MARKX_WORKER_MEMORY=${worker}m
MARKX_WEB_MEMORY=${web_memory}m
MARKX_PROXY_MEMORY=${proxy}m
MARKX_BACKUP_MEMORY=${backup}m
MARKX_MIGRATE_MEMORY=640m
MARKX_POSTGRES_CPUS=$cpus.0
MARKX_API_CPUS=$(at_most "$apis" "$cpus").0
MARKX_WEB_CPUS=$(at_most "$webs" "$cpus").0
MARKX_WORKER_CPUS=$half
MARKX_PROXY_CPUS=$half
MARKX_POSTGRES_PIDS=$(( connections + 156 ))
MARKX_API_PIDS=$(( 128 + 128 * apis ))
MARKX_WEB_PIDS=$(( 64 + 64 * webs ))
MARKX_DB_SHARED_BUFFERS=$(( postgres / 4 ))MB
MARKX_DB_CACHE=$(( postgres * 3 / 4 ))MB
MARKX_DB_WORK_MEM=${work_mem}MB
MARKX_DB_MAINTENANCE_MEM=${maintenance}MB
MARKX_DB_SHM=${shm}m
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

new_shares=""   # set when something is another one: the copy of the settings is made anew then (launch.sh)

# Writes what this machine gets into compose.env, and says what changed and what stays by hand.
give_each_its_share() {
  local mem cpus written one key value now changed=() kept=() note=() lowered=()
  mem="$(machine_memory)"; cpus="$(machine_processors)"
  written="$(get_line "$compose_env" MARKX_SIZES_WRITTEN)"
  written="${written//,/ }"
  [[ -n "$written" ]] || written="$sizes_before_d199"
  written=" $(tr -s ' \n' ' ' <<<"$written") "
  # The last line of a key counts, as for Docker Compose: a person may have added one at the end. And as
  # there, what stands behind a " #" is a remark, and quotes around a value are not part of it.
  now_in_file() {
    sed -n "s/^$1=//p" "$compose_env" 2>/dev/null | tail -1 \
      | sed -E "s/^\"([^\"]*)\".*/\1/; t; s/^'([^']*)'.*/\1/; t; s/[[:space:]]+#.*//; s/[[:space:]]+\$//"
  }
  by_hand=()
  for key in $(sizes_for "$mem" "$cpus" | sed 's/=.*//'); do
    now="$(now_in_file "$key")"
    [[ -n "$now" && "$written" != *" $key=$now "* ]] || continue
    # More processors than there are, and Docker would not start that part: it gets those that there are.
    if [[ "$key" == *_CPUS ]] && ! awk -v a="$now" -v b="$cpus" 'BEGIN { exit !(a + 0 <= b + 0) }'; then
      lowered+=("$key=$now"); continue
    fi
    by_hand[$key]="$now"
  done
  for one in $(sizes_for "$mem" "$cpus"); do
    key="${one%%=*}"; value="${one#*=}"; now="$(now_in_file "$key")"
    if [[ -n "${by_hand[$key]:-}" ]]; then
      kept+=("$key=$now")
      # One line of it: when a person takes it away again, no older one must come to light behind it.
      (( $(grep -c "^$key=" "$compose_env") == 1 )) || set_line "$compose_env" "$key" "$now" 644
      continue
    fi
    note+=("$one")
    [[ "$now" == "$value" ]] && continue
    [[ -z "$now" ]] || changed+=("$key: $now -> $value")
    set_line "$compose_env" "$key" "$value" 644
  done
  one="$(IFS=,; echo "${note[*]}")"
  [[ "$(get_line "$compose_env" MARKX_SIZES_WRITTEN)" == "$one" ]] || { set_line "$compose_env" MARKX_SIZES_WRITTEN "$one" 644; new_shares=1; }
  local processes; processes="$(get_line "$compose_env" MARKX_API_WORKERS)"
  step "this machine: $mem MiB of memory, processors: $cpus; processes of the API: $processes, of the website: $(get_line "$compose_env" MARKX_WEB_PROCESSES); memory of the database: $(get_line "$compose_env" MARKX_POSTGRES_MEMORY)" \
    "ይህ ሰርቨር፦ ማህደረ ትውስታ $mem MiB፣ ፕሮሰሰሮች፦ $cpus"
  (( ! ${#changed[@]} )) || step "the machine is another one than before, so these are different now: $(IFS=';'; echo "${changed[*]}")" \
    "ሰርቨሩ ከበፊቱ የተለየ ስለሆነ ለእያንዳንዱ ክፍል ያለው ድርሻ ተቀይሯል።"
  (( ! ${#lowered[@]} )) || step "chosen by hand for more processors than the $cpus of this machine, and taken down to what there is: $(IFS=' '; echo "${lowered[*]}")" \
    "በእጅ የተመረጠው ከዚህ ሰርቨር ፕሮሰሰሮች ($cpus) በላይ ስለሆነ ወደ ያለው ዝቅ ተደርጓል፦ $(IFS=' '; echo "${lowered[*]}")"
  (( ! ${#kept[@]} )) || step "chosen by hand, and kept: $(IFS=' '; echo "${kept[*]}")" "በእጅ የተመረጠ፣ እንዳለ የቀረ፦ $(IFS=' '; echo "${kept[*]}")"
}

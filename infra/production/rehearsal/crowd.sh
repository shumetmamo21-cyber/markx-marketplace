# Sourced by rehearse.sh --crowd (D-170), once the production stack is deployed: many people at the
# same moment. 50 look around while 10 order, for ten minutes; then what they saw is laid beside
# the database. After it, everybody comes from ONE address, as phones behind one carrier do, and
# nobody may be refused.
#
# The stack is held to what the live server has (an e2-small, D-111): the memory limits that
# launch.sh writes, and its processor as Google describes it (like_e2_small.py): two of them for a
# while, then half of one. MARKX_CROWD_CPUS=1 gives it one for good instead.
#
#   MARKX_CROWD_MINUTES (10)   MARKX_CROWD_SECONDS (2: 95 of 100 pages)
#   MARKX_CROWD_PAUSE ("5 15": who looks around stays so many seconds on a page)
#   MARKX_CROWD_EVENING="600 900" people an hour come and go instead (D-208)
#   MARKX_CROWD_STAY=1 leaves the stack there for a closer look

crowd_minutes="${MARKX_CROWD_MINUTES:-10}"
crowd_seconds="${MARKX_CROWD_SECONDS:-2}"
api_source="$repo/apps/api"

crowd_inside() { # a command in the API's image, with the play beside it
  compose run --rm --no-deps -T -v "$api_source/play:/app/play:ro" -v "$api_source/tests:/app/tests:ro" \
    -v "$api_source/search_eval:/app/search_eval:ro" -e PYTHONPATH=/app api python "$@"
}

# D-199: MARKX_CROWD_COPY is a dump of the copy with 100,000 products (`play.many`; made with
# `pg_dump -Fc markx_many`). The crowd then looks around in that.
if [[ -n "${MARKX_CROWD_COPY:-}" ]]; then
  echo "== the crowd: the copy with very many shops and goods is put in"
  compose stop api worker web backup >/dev/null 2>&1
  compose exec -T postgres pg_restore -U postgres -d markx --clean --if-exists < "$MARKX_CROWD_COPY" 2> "$work/restore.err" \
    || { tail -5 "$work/restore.err"; fail "the copy could not be put in"; exit 1; }
  # MARKX_CROWD_ALSO=backup: while the last minutes are sent away too (D-198).
  compose up -d --no-build --wait api web ${MARKX_CROWD_ALSO:-} >/dev/null 2>&1
fi

minutes_say() { compose exec -T backup python -c "import json; print(json.load(open('/backups/minutes/state.json')).get('$1') or '')" 2>/dev/null || true; }
if [[ " ${MARKX_CROWD_ALSO:-} " == *" backup "* ]]; then
  echo "== the crowd: the first set and the first whole copy are taken before anybody comes"
  began_copy=$SECONDS
  for _ in $(seq 240); do [[ -n "$(minutes_say base_at)" ]] && compose exec -T backup test -f /backups/status.json && break; sleep 5; done
  echo "they took $((SECONDS - began_copy)) s; the copy is $(( $(minutes_say base_bytes) / 1000000 )) MB"
fi

echo "== the crowd: the shelves are filled"
crowd_inside -m play.crowd.seed > "$work/seed.json" 2> "$work/seed.err" || { tail -5 "$work/seed.err"; fail "the shelves could not be filled"; exit 1; }
compose exec -T postgres psql -U postgres -d markx -qc 'vacuum analyze' >/dev/null

# People with an address each: the bridge that only the proxy is on gets some more of them, on
# this side.
proxy="$(compose ps -q proxy)"
edge="$(docker inspect "$proxy" --format '{{range $n, $v := .NetworkSettings.Networks}}{{if $v.Gateway}}{{$n}} {{$v.IPAddress}} {{$v.NetworkID}}{{println}}{{end}}{{end}}' | grep _edge)"
read -r _ proxy_ip network_id <<<"$edge"
bridge="br-${network_id:0:12}"
net="${proxy_ip%.*}"
for n in $(seq 101 160); do ip addr add "$net.$n/32" dev "$bridge" 2>/dev/null || true; done

crowd_comes() { # name, further arguments
  local name="$1"; shift
  python3 "$api_source/play/crowd/visit.py" --seed "$work/seed.json" --out "$work/$name.json" \
    --connect "$proxy_ip:8443" --host "$host" --ca "$tls/fullchain.pem" --pause ${MARKX_CROWD_PAUSE:-5 15} "$@" > "$work/$name.txt" 2>&1
}
of() { python3 -c "import json,sys; s=json.load(open('$work/$1.json'))['summary']; print($2)"; }
restarts() { local s; for s in postgres api worker web proxy; do docker inspect "$(compose ps -q "$s")" --format '{{.RestartCount}} {{.State.OOMKilled}}'; done | sort -u; }

# D-199: how many at the same moment, on this machine: MARKX_CROWD_HOW_MANY="60 90 120". One in six
# orders. Each number comes for MARKX_CROWD_MINUTES, on a machine whose store for bursts is used up, as
# after the first minutes of a busy evening. It ends with the first number that needs too long.
if [[ -n "${MARKX_CROWD_HOW_MANY:-}" ]]; then
  processors="$(nproc)"; crowds=$(( processors > 3 ? 2 : 1 ))
  # First some people for two minutes with all that the machine has: afterwards the database has in its
  # memory what a site that has run all day has there.
  python3 "$api_source/play/crowd/visit.py" --seed "$work/seed.json" --out "$work/warm.json" --connect "$proxy_ip:8443" \
    --host "$host" --ca "$tls/fullchain.pem" --pause 1 3 --look 12 --order 2 --minutes "${MARKX_CROWD_WARM:-2}" \
    --from-addresses "$net.101-$net.160" > "$work/warm.txt" 2>&1 || { tail -5 "$work/warm.txt"; fail "nobody came"; }
  for many in $MARKX_CROWD_HOW_MANY; do
    like=""
    if [[ -z "$crowd_like" ]]; then
      python3 "$here/like_e2_small.py" "$crowd_group" "$crowd_machine" empty > "$work/processor.txt" & like=$!
    fi
    # MARKX_CROWD_COPY_NOW=1: a piece goes missing in this very moment, so a whole copy is taken beside them.
    if [[ -n "${MARKX_CROWD_COPY_NOW:-}" ]]; then
      copied="$(minutes_say base_at)"; compose exec -T backup touch /backups/minutes/gap; began_copy=$SECONDS
      (for _ in $(seq 400); do now_at="$(minutes_say base_at)"; [[ -n "$now_at" && "$now_at" != "$copied" ]] && { echo "    a whole copy beside them took $((SECONDS - began_copy)) s"; break; }; sleep 3; done) &
      copy_watch=$!
    fi
    before="$(python3 -c "print(open('$crowd_usage').read())")"
    waiting=()
    for (( part = 0; part < crowds; part++ )); do
      taskset -c "2-$(( processors - 1 ))" python3 "$api_source/play/crowd/visit.py" --seed "$work/seed.json" \
        --out "$work/m$many-$part.json" --connect "$proxy_ip:8443" --host "$host" --ca "$tls/fullchain.pem" \
        --pause ${MARKX_CROWD_PAUSE:-5 15} --look $(( many * 5 / 6 / crowds )) --order $(( many / 6 / crowds )) \
        --minutes "$crowd_minutes" --from-addresses "$net.101-$net.160" --part "$part" "$crowds" > "$work/m$many-$part.txt" 2>&1 &
      waiting+=($!)
    done
    wait "${waiting[@]}" || { tail -5 "$work/m$many-0.txt"; fail "the crowd broke off"; }
    [[ -z "$like" ]] || kill "$like"
    python3 - "$many" "$crowd_minutes" "$crowd_machine" "$before" "$crowd_usage" "$work"/m"$many"-*.json <<'PY' | tee "$work/last.txt"
import json, sys
many, minutes, machine, before, usage = sys.argv[1:6]
seen = [json.load(open(one)) for one in sys.argv[6:]]
pages = sorted(s for one in seen for kind, s in one["pages"] if not kind.startswith("press"))
at = lambda share: pages[min(len(pages) - 1, int(len(pages) * share))]
bad = {}
for one in seen:
    for k, n in one["summary"]["statuses"].items():
        if k[0] in "45n" and k not in ("401", "409"):
            bad[k] = bad.get(k, 0) + n
work = (int(open(usage).read()) - int(before)) / 1e9 / (float(minutes) * 60)
print(f"MEASURED {machine} people={many} pages={len(pages)} half={at(.5):.2f} of95={at(.95):.2f} longest={pages[-1]:.2f}"
      f" orders={sum(one['summary']['orders'] for one in seen)} asked_a_second={sum(one['summary']['requests_a_second'] for one in seen):.0f}"
      f" processors_used={work:.2f} errors={bad}")
kinds = {}
for one in seen:
    for kind, s in one["pages"]:
        kinds.setdefault(kind, []).append(s)
print("    " + ", ".join(f"{kind} {len(v)}: {sorted(v)[int(len(v) * .95)]:.1f}" for kind, v in sorted(kinds.items())))
said_no = {}
for one in seen:
    for words, n in one["summary"]["refused"].items():
        said_no[words] = said_no.get(words, 0) + n
if said_no:
    print("    said no:", said_no)
for one in [t for one in seen for t in one["summary"]["troubles"]][:3]:
    print("   ", one[:200])
PY
    [[ -z "${MARKX_CROWD_COPY_NOW:-}" ]] || wait "$copy_watch"
    docker stats --no-stream --format '{{.Name}} {{.MemUsage}} {{.CPUPerc}}' | grep "${COMPOSE_PROJECT_NAME:-markx}" || true
    if ! grep -q "errors={}" "$work/last.txt"; then
      compose logs --since "$(( crowd_minutes + 1 ))m" api web proxy 2>/dev/null | grep -E '"level": "ERROR"|Error|\[error\]|" 50[0-9] ' | cut -c1-600 | tail -12
      break
    fi
    grep MEASURED "$work/last.txt" | awk -v most="$crowd_seconds" '{ sub(/.*of95=/, ""); exit !($1 + 0 <= most) }' || break
    sleep 5
  done
  exit 0
fi

# D-208: how many people may come within one hour on the evening on which a shop shows its goods:
# MARKX_CROWD_EVENING="600 900 1200", each for MARKX_CROWD_MINUTES, on a machine whose store for bursts is
# used up. It ends with the first number for which the pages are too slow.
if [[ -n "${MARKX_CROWD_EVENING:-}" ]]; then
  processors="$(nproc)"; crowds=$(( processors > 3 ? 2 : 1 ))
  evening() { # an hour, minutes, name
    local waiting=() part
    for (( part = 0; part < crowds; part++ )); do
      taskset -c "2-$(( processors - 1 ))" python3 "$api_source/play/crowd/evening.py" --seed "$work/seed.json" --out "$work/$3-$part.json" \
        --connect "$proxy_ip:8443" --host "$host" --ca "$tls/fullchain.pem" --from-addresses "$net.101-$net.110" \
        --an-hour "$1" --minutes "$2" --part "$part" "$crowds" > "$work/$3-$part.txt" 2>&1 & waiting+=($!)
    done
    wait "${waiting[@]}"
  }
  evening 1500 "${MARKX_CROWD_WARM:-1.5}" warm || { tail -5 "$work/warm-0.txt"; fail "nobody came"; }
  for many in $MARKX_CROWD_EVENING; do
    like=""
    if [[ -z "$crowd_like" ]]; then
      python3 "$here/like_e2_small.py" "$crowd_group" "$crowd_machine" empty > "$work/processor.txt" & like=$!
    fi
    before="$(python3 -c "print(open('$crowd_usage').read())")"
    evening "$many" "$crowd_minutes" "e$many" || { tail -5 "$work/e$many-0.txt"; fail "the crowd broke off"; }
    [[ -z "$like" ]] || kill "$like"
    python3 - "$many" "$crowd_minutes" "$crowd_machine" "$before" "$crowd_usage" "$work"/e"$many"-?.json <<'PY' | tee "$work/last.txt"
import json, sys
many, minutes, machine, before, usage = sys.argv[1:6]
seen = [json.load(open(one)) for one in sys.argv[6:]]
pages = sorted(s for one in seen for kind, s in one["pages"] if not kind.startswith("press"))
at = lambda share: pages[min(len(pages) - 1, int(len(pages) * share))]
add = lambda key: sum(one["summary"][key] for one in seen)
bad, said_no, kinds = {}, {}, {}
for one in seen:
    for k, n in one["summary"]["statuses"].items():
        if k[0] in "45n" and k not in ("401", "404", "409"):
            bad[k] = bad.get(k, 0) + n
    for words, n in one["summary"]["refused"].items():
        said_no[words[:90]] = said_no.get(words[:90], 0) + n
    for kind, s in one["pages"]:
        kinds.setdefault(kind, []).append(s)
work = (int(open(usage).read()) - int(before)) / 1e9 / (float(minutes) * 60)
print(f"MEASURED {machine} an_hour={many} came={add('came')} at_once={add('most_at_once')} pages={len(pages)} half={at(.5):.2f} of95={at(.95):.2f}"
      f" longest={pages[-1]:.2f} orders={add('orders')} processors_used={work:.2f} errors={bad}")
print("    " + ", ".join(f"{kind} {len(v)}: {sorted(v)[int(len(v) * .95)]:.1f}" for kind, v in sorted(kinds.items())))
if said_no:
    print("    said no:", said_no)
for one in [t for one in seen for t in one["summary"]["troubles"]][:3]:
    print("   ", one[:200])
PY
    grep MEASURED "$work/last.txt" | awk -v most="$crowd_seconds" '{ sub(/.*of95=/, ""); exit !($1 + 0 <= most) }' || break
    sleep 5
  done
  exit 0
fi

echo "== the crowd: 50 look around and 10 order, for $crowd_minutes minutes"
if [[ -z "$crowd_like" ]]; then
  python3 "$here/like_e2_small.py" "$crowd_group" > "$work/processor.txt" &
  like=$!
  disown
fi
crowd_comes crowd --look 50 --order 10 --minutes "$crowd_minutes" --from-addresses "$net.101-$net.160" \
  && pass "everybody went home" || { fail "the crowd broke off"; tail -5 "$work/crowd.txt"; }
cat "$work/crowd.txt"
docker stats --no-stream --format '{{.Name}} {{.MemUsage}} {{.CPUPerc}}' | grep "${COMPOSE_PROJECT_NAME:-markx}" || true
[[ "$(of crowd "sorted(k for k in s['statuses'] if k[0] in '45n' and k not in ('401','409'))")" == "[]" ]] \
  && pass "no page showed an error, and nobody was refused" || fail "answers: $(of crowd "s['statuses']")"
[[ "$(of crowd "s['pages']['95 of 100'] <= $crowd_seconds")" == True ]] \
  && pass "95 of 100 pages came within $(of crowd "s['pages']['95 of 100']") seconds" \
  || fail "95 of 100 pages needed $(of crowd "s['pages']['95 of 100']") seconds"
crowd_inside -m play.crowd.check < "$work/crowd.json" && pass "no order is lost, doubled or wrong, and no shelf is below zero" \
  || fail "the orders are not as they were placed"
[[ "$(restarts)" == "0 false" ]] && pass "nothing ran out of memory or started again" || fail "a service started again: $(restarts)"

if [[ -n "${like:-}" ]]; then
  kill "$like" || fail "the server was not held to its processor to the end"
  cat "$work/processor.txt"
fi

echo "== the crowd: fifty people behind one address"
crowd_comes one --look 50 --order 0 --minutes "${MARKX_CROWD_ONE_MINUTES:-3}"
cat "$work/one.txt"
[[ "$(of one "s['statuses'].get('429', 0)")" == 0 ]] && pass "nobody of fifty behind one address was refused" \
  || fail "$(of one "s['statuses'].get('429', 0)") answers were refusals"

echo "== $passed passed, $failed failed"
[[ $failed -eq 0 ]] || exit 1
exit 0

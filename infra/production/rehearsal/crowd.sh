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
#   MARKX_CROWD_STAY=1 leaves the stack there for a closer look

crowd_minutes="${MARKX_CROWD_MINUTES:-10}"
crowd_seconds="${MARKX_CROWD_SECONDS:-2}"
api_source="$repo/apps/api"

crowd_inside() { # a command in the API's image, with the play beside it
  compose run --rm --no-deps -T -v "$api_source/play:/app/play:ro" -v "$api_source/tests:/app/tests:ro" \
    -v "$api_source/search_eval:/app/search_eval:ro" -e PYTHONPATH=/app api python "$@"
}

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

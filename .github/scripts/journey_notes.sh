# What a part of the browser journeys has really run (D-178). Bash reads this file before every step of
# `.github/workflows/journeys.yml` that comes after "This part writes down what it runs", because BASH_ENV
# names it there. It changes nothing of a journey: `node e2e/one.mjs ...` runs with the same words, the
# same settings and the same end as without it, and its beginning and its end are written down in
# $JOURNEYS_RAN, one line each, with tabs between: what, when (seconds), the end, the command.
# `journey_parts.py` beside this file compares what all parts wrote with the journeys there are.
unset BASH_ENV # what a step starts finds its settings as they were, but for $JOURNEYS_RAN

node() {
  case "${1:-}" in
    e2e/* | */e2e/*) ;;
    *)
      command node "$@"
      return
      ;;
  esac
  local end=0
  printf 'start\t%s\t-\t%s\n' "$(date +%s)" "$*" >> "$JOURNEYS_RAN"
  command node "$@" || end=$?
  printf 'end\t%s\t%s\t%s\n' "$(date +%s)" "$end" "$*" >> "$JOURNEYS_RAN"
  return "$end"
}

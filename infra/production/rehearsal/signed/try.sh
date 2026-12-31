#!/usr/bin/env bash
# The proof itself, with GitHub's own program and an image that GitHub really signed (D-194).
#
#   try.sh DIR        DIR: where the program is kept
#
# It says yes to that image from that commit, and no to everything else. Needs the internet: the program
# comes from GitHub, and what it trusts from Sigstore.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
setting() { :; }
fail() { echo "try.sh: $*" >&2; exit 1; }
compose_env=none
config_dir="$1"
export MARKX_TOOLS_DIR="$1/tools"
# shellcheck source=infra/production/ready-images.sh
source "$here/../../ready-images.sh"
# Who signed it, and for which commit.
ready_repository=renovatebot/renovate
ready_workflow="$ready_repository/.github/workflows/build.yml"
commit=522012205089f5f6d20f6c5c3f18f5f9e1867745
content=696c7da27d3238a921d286eb2fa153394c90b94f6be636151b0426cd2b4198f8
signed_name() { printf 'ghcr.io/renovatebot/renovate'; }

port=18477
python3 "$here/serve.py" "$port" & first=$!
python3 "$here/serve.py" "$((port + 1))" changed & second=$!
trap 'kill "$first" "$second" 2>/dev/null || true' EXIT
for _ in $(seq 50); do curl -fsS --noproxy '*' "http://127.0.0.1:$((port + 1))/v2/" >/dev/null 2>&1 && break; sleep 0.2; done

program=""
for _ in 1 2 3; do program="$(proving_program)" && break; sleep 10; done
[[ -n "$program" ]] || fail "GitHub's program could not be fetched"
own="$(mktemp -d)"
image="localhost:$port/markx/web"
says() { proved_content "$program" "$1" "$2" "$own" || true; }

for _ in 1 2 3; do yes="$(says "$image" "$commit")"; [[ -n "$yes" ]] && break; sleep 10; done
[[ "$yes" == "$content" ]] || { cat "$own/said" >&2; fail "the signed image was not taken"; }
echo "yes: signed by GitHub, for this commit on main of its repository"

no() { # what, image, commit; and `nobody knows` when the proof cannot even be looked at
  local said words=no; said="$(says "$2" "$3")"
  [[ -z "$said" ]] || fail "$1 was taken"
  said_no "$own" || words="nobody knows"
  [[ "$words" == "${4:-no}" ]] || { cat "$own/said" >&2; fail "$1: '$words' instead of '${4:-no}'"; }
  echo "no:  $1 ($(grep -v '^ *$' "$own/said" | tail -1 | cut -c1-120))"
}
no "the same image for another commit" "$image" 1111111111111111111111111111111111111111
no "an image that was changed, with the old signature beside it" "localhost:$((port + 1))/markx/web" "$commit"
(ready_workflow="$ready_repository/.github/workflows/other.yml"; no "one of another workflow" "$image" "$commit")
(ready_workflow="$ready_repository/.github/workflows/build.y"; no "one whose workflow only begins like it" "$image" "$commit")
(ready_repository=shumetmamo21-cyber/markx-marketplace; ready_workflow="$ready_repository/.github/workflows/images.yml"
 no "one of another repository" "$image" "$commit")
(signed_name() { printf '%s' "$1"; }; no "one that was signed under another name" "$image" "$commit")
no "one that nobody gives out" "localhost:1/markx/web" "$commit" "nobody knows"

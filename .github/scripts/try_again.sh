#!/usr/bin/env bash
# try_again.sh <command...> : for what is fetched from somebody else's server, such as the images of
# PostgreSQL and MinIO. That server answers "502 Bad Gateway" once in a while (D-173); after a pause
# it is asked again, five times in all. Never for a check of MarkX itself: one that fails has a reason.
set -uo pipefail
for try in 1 2 3 4 5; do
  "$@" && exit 0
  echo "try $try of 5 failed: $*" >&2
  [ "$try" = 5 ] || sleep "$((try * ${TRY_AGAIN_SECONDS:-10}))"
done
exit 1

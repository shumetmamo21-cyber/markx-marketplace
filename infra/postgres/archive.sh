#!/bin/sh
# What PostgreSQL calls for each piece of its write-ahead log that is full, or two minutes old (D-198):
#
#   archive.sh PATH NAME        (archive_command in infra/production/compose.yaml)
#
# It only copies the piece into a folder on this server, from which the backup service seals it and sends
# it away. It never waits for the network. PostgreSQL keeps a piece and asks again as long as this fails,
# and a disk that is full would stop the whole site: so when there is no room left, or the folder is not
# there, the piece is given up and a mark says so. The backup service then raises an alarm, and takes a
# whole copy of the database as soon as it can, from which it goes on.
set -eu

here="${MARKX_MINUTES_DIR:-/minutes}"
into="$here/from-database"
piece="$1"
name="$2"

give_up() {
  echo "minutes: $name is given up: $1" >&2
  date -u +%Y-%m-%dT%H:%M:%SZ > "$here/gap" 2>/dev/null || true
  exit 0
}

[ -d "$into" ] || give_up "$into is not there"

# Room for the site comes first: less than a tenth of the disk, or than 1.5 GB, and nothing more is put here.
room="$(df -Pk "$into" | awk 'NR == 2 {print ($4 < 1572864 || $4 * 10 < $2) ? "no" : "yes"}')"
[ "$room" = yes ] || give_up "the disk is nearly full"

# Nobody collects them: the backup service does not run, or is one from before D-198. 64 are a gigabyte.
waiting=0
for one in "$into"/*; do [ -f "$one" ] && waiting=$((waiting + 1)); done
[ "$waiting" -lt 64 ] || [ -f "$into/$name" ] || give_up "$waiting pieces wait here, and nobody collects them"

# Asked again after an answer that was lost: the same piece is there already.
if [ -f "$into/$name" ]; then
  cmp -s "$piece" "$into/$name" && exit 0
  echo "minutes: another piece with the name $name is waiting" >&2
  exit 1
fi

cp "$piece" "$into/.$name.new"
sync "$into/.$name.new"
mv "$into/.$name.new" "$into/$name"
sync "$into"

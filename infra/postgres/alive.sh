#!/bin/sh
# Is the database well? Asked by Docker every few seconds, inside its container.
#
# And, once after each start of its checkpointer (D-198): it is woken. PostgreSQL's checkpointer sleeps for
# five minutes after a start before it looks for the first time whether a piece of the log is two minutes old,
# so after every restart the newest orders would stay on this server for longer than was promised. A reload
# of its settings wakes it, and changes nothing. Looked at once a minute, for a crash starts it anew too.
pg_isready -q -U postgres -d markx || exit 1

mark=/tmp/markx-woken
[ -z "$(find "$mark" -mmin -1 2>/dev/null)" ] || exit 0
ask() { psql -U postgres -d postgres -qAtX -c "$1" 2>/dev/null; }
now="$(ask "select pid, backend_start from pg_stat_activity where backend_type = 'checkpointer'")" || exit 0
[ -z "$now" ] || [ "$now" = "$(cat "$mark" 2>/dev/null)" ] || ask "select pg_reload_conf()" >/dev/null || exit 0
printf '%s\n' "$now" > "$mark"
exit 0

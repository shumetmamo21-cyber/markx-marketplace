# The site's own domain (D-197), read by deploy.sh:
#
#   deploy.sh domain                 which address the site has, and why not the domain
#   deploy.sh domain NAME            from now on the site answers at https://NAME; www.NAME and the
#                                    address before lead there
#   deploy.sh domain none            back to the address that is made of the server's number
#   deploy.sh domain apply           what the launch does each time: move if it is asked for and possible
#
# One setting says what is wanted: MARKX_DOMAIN in compose.env. The rest follows: the certificate for the
# name and for www., the front door, the address in every link of messages, emails, cards and the bot, the
# bot's connection, and the backups' name for this server. NOTHING CHANGES until the name leads here and its
# certificate is there; if one of them is missing, the site stays where it is, and one line says why.
# When the site does not answer at the new address after the move, everything is put back. A move that was
# broken off (the machine was restarted, somebody ended it) is put back by the next command.
#
#   deploy.sh search-engines            may search engines list the site?
#   deploy.sh search-engines open       from now on yes, and only at the domain
#   deploy.sh search-engines closed     from now on they are asked not to

# The address made of the server's number, which never goes away. The launch writes it; before D-197 it was
# the site's own.
base_host() {
  local base; base="$(setting MARKX_BASE_HOSTNAME)"
  [[ -n "$base" ]] || base="$site_host"
  echo "$base"
}

wanted_domain() { setting MARKX_DOMAIN; }

domain_line() { say "domain: $*"; }

# Letters, digits, single hyphens and dots, in small letters: "abuvo.com", never "https://…", "www.…" or an
# address of the kind that the server has already. Only then may it go into a file or to a program.
domain_is_well_written() {
  [[ "$1" =~ ^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$ ]] && (( ${#1} <= 190 )) \
    && [[ "$1" != www.* && "$1" != *.sslip.io && "$1" != *.nip.io && "$1" != *.invalid ]] \
    || { [[ "${MARKX_DEPLOY_REHEARSAL:-}" == 1 && "$1" =~ ^[a-z0-9.-]+\.(invalid|test)$ && "$1" != www.* ]]; }
}

# The server's own number, from the name that is made of it: 35-234-81-91.sslip.io.
server_number() {
  local base; base="$(base_host)"
  [[ "$base" =~ ^([0-9]{1,3})-([0-9]{1,3})-([0-9]{1,3})-([0-9]{1,3})\. ]] || return 1
  echo "${BASH_REMATCH[1]}.${BASH_REMATCH[2]}.${BASH_REMATCH[3]}.${BASH_REMATCH[4]}"
}

# Where a name leads: every number, one to a line. Only the rehearsal asks somebody else.
numbers_of() {
  local asked=(getent ahosts "$1")
  [[ "${MARKX_DEPLOY_REHEARSAL:-}" == 1 && -n "${MARKX_RESOLVE_COMMAND:-}" ]] && asked=("$MARKX_RESOLVE_COMMAND" "$1")
  "${asked[@]}" 2>/dev/null | awk '{print $1}' | sort -u
}

# Does a certificate hold these names, and has it a day left? certificate_problems says the rest.
certificate_is_for() { # certificate, name...
  local cert="$1" name; shift
  openssl x509 -in "$cert" -noout -checkend 86400 >/dev/null 2>&1 || return 1
  for name in "$@"; do
    openssl x509 -in "$cert" -noout -checkhost "$name" 2>/dev/null | grep -q "does match" || return 1
  done
}

lineage_of() { echo "${MARKX_LETSENCRYPT_DIR:-/etc/letsencrypt}/live/$1"; }

# Why the site cannot be at this domain now, in one line; nothing when it can. The certificate is asked for
# here: Let's Encrypt looks at the name from outside, so it is the last proof that the name leads here.
why_not_at() { # domain
  local name number found
  number="$(server_number)" || { echo "the server's own number is not known (MARKX_BASE_HOSTNAME in $compose_env)"; return; }
  for name in "$1" "www.$1"; do
    found="$(numbers_of "$name" | tr '\n' ' ')"; found="${found% }"
    if [[ -z "$found" ]]; then
      echo "$name leads nowhere yet. A line of kind A for it must say $number; a new line can take some hours until everybody knows it"; return
    elif [[ "$found" != "$number" ]]; then
      echo "$name leads to $found, not only to this server ($number). Correct its lines of kind A, and take away those of kind AAAA"; return
    fi
  done
  local live; live="$(lineage_of "$1")"
  if ! certificate_is_for "$live/fullchain.pem" "$1" "www.$1" 2>/dev/null; then
    if [[ "$tls_renewal" != certbot ]]; then echo "no certificate for $1 and www.$1 is in $live, and MARKX_TLS_RENEWAL is not certbot"; return; fi
    proxy_running || { echo "the front door does not run, so nobody can prove to Let's Encrypt that the name leads here"; return; }
    local contact=(--register-unsafely-without-email)
    [[ -n "$acme_email" && "$acme_email" != none ]] && contact=(-m "$acme_email")
    "$certbot" certonly --non-interactive --agree-tos "${contact[@]}" --keep-until-expiring --cert-name "$1" \
      --webroot -w "$acme_dir" -d "$1" -d "www.$1" --deploy-hook "$(deploy_hook)" >&2 || true
  fi
  certificate_is_for "$live/fullchain.pem" "$1" "www.$1" 2>/dev/null \
    || echo "Let's Encrypt gave no certificate for $1 and www.$1 (what it said stands above, or in the launch's log). Run this again in an hour"
}

# A certificate in one of the two places that the front door reads, whole files only.
put_certificate() { # folder it comes from, folder it goes to
  mkdir -p "$2"; chmod 755 "$2"
  install -o 0 -g 0 -m 644 "$1/fullchain.pem" "$2/.fullchain.pem.new"
  install -o 101 -g 101 -m 400 "$1/privkey.pem" "$2/.privkey.pem.new"
  mv -f "$2/.fullchain.pem.new" "$2/fullchain.pem"; mv -f "$2/.privkey.pem.new" "$2/privkey.pem"
}

# The front door reads a second certificate, that of the address before. Where there is none it is the first
# one once more, for a name that nobody can ask for.
other_certificate_is_there() {
  [[ -f "$tls_dir/other/fullchain.pem" && -f "$tls_dir/other/privkey.pem" ]] && return 0
  [[ -f "$tls_dir/fullchain.pem" && -f "$tls_dir/privkey.pem" ]] || return 0
  put_certificate "$tls_dir" "$tls_dir/other"
}

set_setting() { # file key value: in place of the line, or behind the last; owner and mode stay
  local tmp; tmp="$(mktemp "$1.XXXXXX")"
  awk -v key="$2" -v value="$3" 'BEGIN {n = 0}
    index($0, key "=") == 1 { if (!n) print key "=" value; n = 1; next } { print }
    END { if (!n) print key "=" value }' "$1" > "$tmp"
  chown --reference="$1" "$tmp"; chmod --reference="$1" "$tmp"; mv -f "$tmp" "$1"
}

# Does the site answer at this name, with a certificate that a browser takes, through the front door?
answers_at() {
  local port cacert=(); port="$(setting MARKX_HTTPS_PORT)"; port="${port:-443}"
  [[ -n "${MARKX_LAUNCH_CACERT:-}" ]] && cacert=(--cacert "$MARKX_LAUNCH_CACERT")
  local try
  for try in 1 2 3 4 5 6; do
    [[ "$(curl -sS --max-time 20 --noproxy '*' "${cacert[@]}" --resolve "$1:$port:127.0.0.1" \
        "https://$1:$port/api/v1/healthz/ready" 2>/dev/null)" == *'"status":"ready"'* ]] && return 0
    sleep "$((try * 2))"
  done
  return 1
}

# Everything that has the address in it, for the site at $1 and the other address or addresses $2.
write_addresses() { # site, others, www
  local api="$config_dir/api.env"
  set_setting "$compose_env" MARKX_SITE_HOSTNAME "$1"
  set_setting "$compose_env" MARKX_PUBLIC_ORIGIN "https://$1"
  set_setting "$compose_env" MARKX_OTHER_HOSTNAMES "$2"
  set_setting "$compose_env" MARKX_WWW_HOSTNAME "$3"
  set_setting "$api" MARKX_PUBLIC_ORIGIN "https://$1"
}

restart_with_the_addresses() {
  make_the_minutes_folder && compose up -d --wait api worker web && compose up -d --wait --remove-orphans
}

# A phone that loses its connection must not end a move in the middle: from here on nothing that is said
# has to be heard, and what Docker says goes into a file.
go_on_without_a_listener() {
  trap '' HUP PIPE
  say() { printf '%s\n' "$*" 2>/dev/null || true; }
}

# While a move is under way this file names the folder with what was there before. Once the settings are back
# it says "start again", until the containers run with them: only then is a broken move settled.
move_mark="$config_dir/.move-under-way"
broken_move=0

# One at a time: a move, a deployment, a way back. Held until this command ends.
take_the_turn() {
  [[ -n "${the_turn:-}" ]] && return 0
  exec {the_turn}<>"$config_dir/.one-at-a-time"
  flock -n "$the_turn" || fail "the site is being moved or started at this moment by another command; wait until that has ended"
}

put_back_what_was_there() { # folder: the certificates, and the five lines that a move writes, and no other
  put_certificate "$1/tls" "$tls_dir"; put_certificate "$1/tls/other" "$tls_dir/other"
  was() { sed -n "s/^$2=//p" "$1" | tail -1; }
  local key api="$config_dir/api.env"
  for key in MARKX_SITE_HOSTNAME MARKX_PUBLIC_ORIGIN MARKX_OTHER_HOSTNAMES MARKX_WWW_HOSTNAME; do
    set_setting "$compose_env" "$key" "$(was "$1/compose.env" "$key")"
  done
  set_setting "$api" MARKX_PUBLIC_ORIGIN "$(was "$1/api.env" MARKX_PUBLIC_ORIGIN)"
  site_host="$(setting MARKX_SITE_HOSTNAME)"
}

mark_the_move() { # what the file says from now on, whole
  printf '%s\n' "$1" > "$move_mark.new"; sync "$move_mark.new"; mv -f "$move_mark.new" "$move_mark"
}

# Settings that name one address while the site runs at another would look like a move that is done. So
# whoever deploys or moves next begins with what was there before. What else was written since stays: a new
# version's settings, a new token, and what is wanted (MARKX_DOMAIN).
after_a_broken_move() {
  take_the_turn
  # A move that was cut before it had begun leaves only its copies.
  [[ -f "$move_mark" ]] || { rm -rf "$config_dir"/.before-the-move.??????; return 0; }
  local folder; folder="$(head -1 "$move_mark")"
  if [[ -n "$folder" && -f "$folder/compose.env" && -f "$folder/api.env" && -f "$folder/tls/fullchain.pem" ]]; then
    put_back_what_was_there "$folder"
    mark_the_move "start again"
    rm -rf "$folder"
    say "   a move of the site was broken off before: first everything is as it was at https://$site_host"
  fi
  broken_move=1
}
the_move_is_settled() { rm -f "$move_mark"; broken_move=0; }

# The move itself, there or back. What was there is kept beside it until the site has answered.
move_to() { # site, others, www, folder with the site's certificate, folder with the other's (or nothing)
  local kept; kept="$(mktemp -d "$config_dir/.before-the-move.XXXXXX")"; chmod 700 "$kept"
  cp -p "$compose_env" "$kept/compose.env"; cp -p "$config_dir/api.env" "$kept/api.env"
  cp -Rp "$tls_dir" "$kept/tls"
  # Both are taken first: each may lie where the other one goes.
  mkdir "$kept/site" "$kept/other"
  cp -L "$4/fullchain.pem" "$4/privkey.pem" "$kept/site/"
  cp -L "${5:-$tls_dir}/fullchain.pem" "${5:-$tls_dir}/privkey.pem" "$kept/other/"
  local before="$site_host"
  sync "$kept"/*.env "$kept"/tls/*.pem
  mark_the_move "$kept"
  if put_certificate "$kept/site" "$tls_dir" && put_certificate "$kept/other" "$tls_dir/other" \
     && write_addresses "$1" "$2" "$3" && restart_with_the_addresses > "$kept/docker.txt" 2>&1 && answers_at "$1"; then
    site_host="$1"; the_move_is_settled; rm -rf "$kept"
    compose exec -T api python -m markx.ops.telegram_setup webhook \
      || say "   Telegram was not told the new address: run the launch again; until then the old one passes its messages on"
    return 0
  fi
  say "   the site did not answer at https://$1: everything is put back"
  [[ ! -s "$kept/docker.txt" ]] || tail -15 "$kept/docker.txt" >&2 || true
  put_back_what_was_there "$kept"
  mark_the_move "start again"
  if restart_with_the_addresses >> "$kept/docker.txt" 2>&1 && answers_at "$before"; then
    the_move_is_settled; rm -rf "$kept"; return 1
  fi
  fail "THE SITE DOES NOT ANSWER at https://$before either. What was there lies in $kept; run the launch again, and tell the architect"
}

# The address before the domain needs a certificate of its own for ever: old links lead over it, and the way
# back does. certbot renews it. Where it is missing, not for this number, or at its end, it is asked for.
the_first_address_has_its_certificate() {
  local base live; base="$(base_host)"; live="$(lineage_of "$base")"
  certificate_lasts "$tls_dir/other/fullchain.pem" "$base" && return 0
  if ! certificate_lasts "$live/fullchain.pem" "$base" && [[ "$tls_renewal" == certbot ]] && proxy_running; then
    local contact=(--register-unsafely-without-email)
    [[ -n "$acme_email" && "$acme_email" != none ]] && contact=(-m "$acme_email")
    "$certbot" certonly --non-interactive --agree-tos "${contact[@]}" --keep-until-expiring --cert-name "$base" \
      --webroot -w "$acme_dir" -d "$base" --deploy-hook "$(deploy_hook)" >&2 || true
  fi
  # One that ends soon is still better than none.
  certificate_is_for "$live/fullchain.pem" "$base" 2>/dev/null || { certificate_is_for "$tls_dir/other/fullchain.pem" "$base" 2>/dev/null; return; }
  put_certificate "$live" "$tls_dir/other"
  ! proxy_running || compose exec -T proxy nginx -s reload >/dev/null 2>&1 || true
}
certificate_lasts() { # certificate, name: right, and longer than the watch would begin to warn
  certificate_is_for "$1" "$2" 2>/dev/null && openssl x509 -in "$1" -noout -checkend "$((tls_warn_days * 86400))" >/dev/null 2>&1
}

# Whether the domain still leads to this server: the site cannot see from inside that nobody reaches it.
# Only an answer counts, not the silence of a name server.
where_it_leads_instead() { # domain
  local found number; number="$(server_number)" || return 0
  found="$(numbers_of "$1" | tr '\n' ' ')"; found="${found% }"
  [[ -z "$found" || "$found" == "$number" ]] || echo "$1 leads to $found, and this server is $number. Correct its lines of kind A, and take away those of kind AAAA"
}

domain_apply() {
  local wanted base why; wanted="$(wanted_domain)"; base="$(base_host)"
  # Written once, before the site's own name can be another one.
  [[ -n "$(setting MARKX_BASE_HOSTNAME)" ]] || set_setting "$compose_env" MARKX_BASE_HOSTNAME "$base"
  other_certificate_is_there
  if [[ -z "$wanted" || "$wanted" == none ]]; then
    if [[ "$site_host" == "$base" ]]; then
      at_home "$base" || return 3
      domain_line "none; the site is at https://$base"; return 0
    fi
    local old="$site_host"
    the_first_address_has_its_certificate \
      || { domain_line "NOT CHANGED: there is no certificate for https://$base, and none was given (see above). The site stays at https://$old; run this again in an hour"; return 3; }
    # The base's own certificate has been the second one, and is renewed as before.
    if move_to "$base" "$old www.$old" www.unused.invalid "$tls_dir/other" "$tls_dir"; then
      domain_line "none; the site is back at https://$base, and https://$old leads there"; return 0
    fi
    domain_line "NOT CHANGED: the site did not answer at https://$base and stays at https://$old"; return 3
  fi
  domain_is_well_written "$wanted" || { domain_line "NOT YET: MARKX_DOMAIN=$wanted is no name of a site. The site stays at https://$site_host"; return 3; }
  if [[ "$site_host" == "$wanted" ]] && certificate_is_for "$tls_dir/fullchain.pem" "$wanted" "www.$wanted"; then
    at_home "$wanted" || return 3
    the_first_address_has_its_certificate \
      || say "   the address before, https://$base, has no certificate now: old links show a warning. The next launch asks for one again"
    why="$(where_it_leads_instead "$wanted")"
    if [[ -n "$why" ]]; then domain_line "NOT REACHED: $why. The site stays at https://$site_host"; return 3; fi
    domain_line "https://$wanted; https://www.$wanted and https://$base lead there"; return 0
  fi
  why="$(why_not_at "$wanted")"
  if [[ -n "$why" ]]; then domain_line "NOT YET: $why. The site stays at https://$site_host"; return 3; fi
  # Coming from the first address, its certificate becomes the second one; coming from another domain, it
  # is the second one already. (A domain that is given up for another one leads nowhere any more.)
  local second=""; [[ "$site_host" == "$base" ]] || second="$tls_dir/other"
  if move_to "$wanted" "$base" "www.$wanted" "$(lineage_of "$wanted")" "$second"; then
    domain_line "https://$wanted since now; https://www.$wanted and https://$base lead there"; return 0
  fi
  domain_line "NOT YET: the site did not answer at https://$wanted. It stays at https://$site_host"; return 3
}

# Said to be there only when it answers there.
at_home() { # address
  answers_at "$1" || starts_again_at "$1"
}

starts_again_at() { # address
  if restart_with_the_addresses >/dev/null 2>&1 && answers_at "$1"; then
    the_move_is_settled
    compose exec -T api python -m markx.ops.telegram_setup webhook || true
    return 0
  fi
  domain_line "NOT RIGHT: the site does not answer at https://$1. Run the launch again"; return 1
}

cmd_domain() {
  local what="${1:-}"
  [[ -z "$what" ]] || { go_on_without_a_listener; after_a_broken_move; }
  [[ ! -f "$move_mark" || -n "$what" ]] \
    || { domain_line "a move of the site is under way, or was broken off. If nobody is at it: deploy.sh domain apply"; return 0; }
  export MARKX_RELEASE="${MARKX_RELEASE:-$(last_release)}"
  case "$what" in
    "")
      local wanted; wanted="$(wanted_domain)"
      if [[ -z "$wanted" || "$wanted" == none ]]; then domain_line "none; the site is at https://$site_host"
      elif [[ "$wanted" == "$site_host" ]]; then domain_line "https://$wanted; https://www.$wanted and https://$(base_host) lead there"
      else domain_line "$wanted is asked for, and the site is at https://$site_host. Why: deploy.sh domain apply"; fi
      return 0 ;;
    apply) ;;
    none) set_setting "$compose_env" MARKX_DOMAIN "" ;;
    *)
      what="$(tr '[:upper:]' '[:lower:]' <<< "$what")"; what="${what#https://}"; what="${what#http://}"; what="${what%/}"; what="${what#www.}"
      domain_is_well_written "$what" || fail "$1 is no name of a site; give it as in abuvo.com"
      set_setting "$compose_env" MARKX_DOMAIN "$what" ;;
  esac
  [[ -n "$MARKX_RELEASE" ]] || fail "no release deployed yet; the launch does the rest"
  # What was stopped on purpose is not started by a move.
  [[ ! -f "$halt_file" ]] || { domain_line "NOT YET: the last deployment halted, and nothing is started before that is settled (deploy.sh status). The site stays at https://$site_host"; return 3; }
  take_proxy_settings
  # The settings are as before the move that was broken off; the containers may still be those of the other
  # address, and both answer whoever asks after their health.
  if (( broken_move )); then starts_again_at "$site_host" || return 3; fi
  local status=0; domain_apply || status=$?
  # The copy of the settings with which a new machine is set up has the address too (D-198).
  (( status )) || (cmd_escrow_secrets) || say "   the copy of the settings was not made: deploy.sh escrow-secrets"
  return "$status"
}

# One word opens the site for search engines. It holds only at the domain (apps/web/src/lib/link-card.ts asks
# too), so nobody finds the address of the server's number there, also after a way back.
cmd_search_engines() {
  local what="${1:-}" now; now="$(setting MARKX_SEARCH_ENGINES)"
  [[ -z "$what" ]] || after_a_broken_move
  case "$what" in
    "") if [[ "$now" == allow && "$site_host" != "$(base_host)" ]]; then say "search engines: OPEN: they may list https://$site_host"
        elif [[ "$now" == allow ]]; then say "search engines: CLOSED until the site is at its domain; then they may list it"
        else say "search engines: CLOSED: they are asked not to list the site"; fi
        return 0 ;;
    open)
      [[ "$site_host" == "$(wanted_domain)" ]] && domain_is_well_written "$site_host" \
        || fail "search engines: not opened: the site is at https://$site_host, which is not its domain. First: deploy.sh domain NAME"
      set_setting "$compose_env" MARKX_SEARCH_ENGINES allow ;;
    closed) set_setting "$compose_env" MARKX_SEARCH_ENGINES "" ;;
    *) fail "search-engines: (nothing) | open | closed" ;;
  esac
  export MARKX_RELEASE="${MARKX_RELEASE:-$(last_release)}"
  [[ -n "$MARKX_RELEASE" && ! -f "$halt_file" ]] || { say "search engines: ${what^^}, from the next launch on"; return 0; }
  take_proxy_settings
  restart_with_the_addresses && the_move_is_settled || fail "search engines: the word is written, but the site did not start again with it: run the launch"
  say "search engines: ${what^^}"
}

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
# When the site does not answer at the new address after the move, everything is put back.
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
  compose up -d --wait api worker web && compose up -d --wait --remove-orphans
}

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
  if put_certificate "$kept/site" "$tls_dir" && put_certificate "$kept/other" "$tls_dir/other" \
     && write_addresses "$1" "$2" "$3" && restart_with_the_addresses && answers_at "$1"; then
    site_host="$1"; rm -rf "$kept"
    compose exec -T api python -m markx.ops.telegram_setup webhook \
      || say "   Telegram was not told the new address: run the launch again; until then the old one passes its messages on"
    return 0
  fi
  say "   the site did not answer at https://$1: everything is put back"
  put_certificate "$kept/tls" "$tls_dir"; put_certificate "$kept/tls/other" "$tls_dir/other"
  cp -p "$kept/compose.env" "$compose_env"; cp -p "$kept/api.env" "$config_dir/api.env"
  restart_with_the_addresses || true
  if answers_at "$before"; then rm -rf "$kept"; return 1; fi
  fail "THE SITE DOES NOT ANSWER at https://$before either. What was there lies in $kept; run the launch again, and tell the architect"
}

domain_apply() {
  local wanted base why; wanted="$(wanted_domain)"; base="$(base_host)"
  # Written once, before the site's own name can be another one.
  [[ -n "$(setting MARKX_BASE_HOSTNAME)" ]] || set_setting "$compose_env" MARKX_BASE_HOSTNAME "$base"
  other_certificate_is_there
  if [[ -z "$wanted" || "$wanted" == none ]]; then
    if [[ "$site_host" == "$base" ]]; then domain_line "none; the site is at https://$base"; return 0; fi
    local old="$site_host"
    # The base's own certificate has been the second one, and is renewed as before.
    if move_to "$base" "$old www.$old" www.unused.invalid "$tls_dir/other" "$tls_dir"; then
      domain_line "none; the site is back at https://$base, and https://$old leads there"; return 0
    fi
    domain_line "NOT CHANGED: the site did not answer at https://$base and stays at https://$old"; return 3
  fi
  domain_is_well_written "$wanted" || { domain_line "NOT YET: MARKX_DOMAIN=$wanted is no name of a site. The site stays at https://$site_host"; return 3; }
  if [[ "$site_host" == "$wanted" ]] && certificate_is_for "$tls_dir/fullchain.pem" "$wanted" "www.$wanted"; then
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

cmd_domain() {
  local what="${1:-}"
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
  take_proxy_settings
  local status=0; domain_apply || status=$?
  # The copy of the settings with which a new machine is set up has the address too (D-198).
  (( status )) || (cmd_escrow_secrets) || say "   the copy of the settings was not made: deploy.sh escrow-secrets"
  return "$status"
}

# One word opens the site for search engines. It holds only at the domain (apps/web/src/lib/link-card.ts asks
# too), so nobody finds the address of the server's number there, also after a way back.
cmd_search_engines() {
  local what="${1:-}" now; now="$(setting MARKX_SEARCH_ENGINES)"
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
  [[ -n "$MARKX_RELEASE" ]] || { say "search engines: ${what^^}, from the next launch on"; return 0; }
  take_proxy_settings
  restart_with_the_addresses || fail "search engines: the word is written, but the site did not start again with it: run the launch"
  say "search engines: ${what^^}"
}

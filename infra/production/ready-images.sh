# shellcheck shell=bash
# The images of a release: ready-made by GitHub, or built here (D-194). Read by deploy.sh, never run.
#
# When every check of a commit on main has passed, GitHub builds the three images from exactly that
# commit, keeps them, and signs what it did (.github/workflows/images.yml): "this image was built by this
# workflow, from this commit, on main of this repository". That is GitHub's own way ("artifact
# attestations"), and `gh attestation verify`, GitHub's own program, is what proves it here.
#
# `take_images RELEASE` takes them only when that is proved of all three, for exactly the commit of the
# code that lies here, and it takes what was proved: by its content, not by a name that somebody could
# have given to something else. When they are missing, closed, not proved or cannot be fetched, the server
# builds them itself, as it always did. One line says which of the two it was, and why.
#
# Nothing here is secret and nobody has to sign in anywhere: the images, the signatures and the program
# are public.

# Where GitHub keeps them. compose.env may say `off` (MARKX_READY_IMAGES): then this server always builds.
ready_repository=shumetmamo21-cyber/markx-marketplace
ready_workflow="$ready_repository/.github/workflows/images.yml"
ready_from="$(setting MARKX_READY_IMAGES)"
[[ -z "$ready_from" || "$ready_from" == off ]] \
  || fail "MARKX_READY_IMAGES in $compose_env must be off, or not be there, not '$ready_from'"
# Only a rehearsal has another place, and a stand-in for the proof: never a server that is in use
# (launch.sh refuses both as well).
rehearsing() { [[ "${MARKX_DEPLOY_REHEARSAL:-}" == 1 && "$(setting MARKX_ENV)" == local ]]; }
rehearsing && ready_from="${MARKX_READY_IMAGES:-$ready_from}"
ready_from="${ready_from:-ghcr.io/$ready_repository}"
# Which of the two it was, for the later steps of the same launch: the release, its commit, its three images
# by their content, and `proved`, or why they were built here. The folder is root's.
ready_note="$config_dir/ready-images"

# GitHub's program, exactly this version, by its content. PROVISIONAL (P-194-1): 2.89.0.
gh_version=2.89.0
#   the archive as GitHub gives it out, and the program in it
gh_sha256_x86_64=d0422caade520530e76c1c558da47daebaa8e1203d6b7ff10ad7d6faba3490d8
gh_sha256_aarch64=9e64a623dfc242990aa5d9b3f507111149c4282f66b68eaad1dc79eeb13b9ce5
gh_program_x86_64=540cffbf2146101a713284bc06427efbf370a40756c0356e3a0f8d1e038e7122
gh_program_aarch64=cd07f11ff1cfe58ecc6c172c06fa2986d5574b1fe7e1e00229632d1f18b4b63d
tools_dir="${MARKX_TOOLS_DIR:-/var/lib/markx/tools}"

# So long at most for one question, and for one image. PROVISIONAL (P-194-2). A server whose way out is
# slower than this builds the images itself.
ask_seconds=60
fetch_seconds=600

not_ready=""   # why the ready-made ones were not taken, in words

# The full commit of a release, when the code that lies here is exactly that commit.
commit_here() { # release
  local code commit changed
  code="$(cd "$here/../.." && pwd)"
  commit="$(git -c "safe.directory=$code" -C "$code" rev-parse --verify --quiet "$1^{commit}" 2>/dev/null)" || return 1
  [[ "$commit" == "$(git -c "safe.directory=$code" -C "$code" rev-parse HEAD 2>/dev/null)" ]] || return 1
  changed="$(git -c "safe.directory=$code" -C "$code" --no-optional-locks status --porcelain --untracked-files=no 2>/dev/null)" || return 1
  [[ -z "$changed" ]] || return 1
  printf '%s\n' "$commit"
}

# The path of GitHub's program: fetched once, kept, and used only when its content is the one written above.
proving_program() {
  if [[ -n "${MARKX_PROVING_PROGRAM:-}" ]]; then
    # The rehearsal's stand-in: its images are not GitHub's, so nobody could have signed them.
    rehearsing || return 1
    printf '%s\n' "$MARKX_PROVING_PROGRAM"; return 0
  fi
  local file="$tools_dir/gh-$gh_version" machine name want program new
  machine="$(uname -m)"
  case "$machine" in
    x86_64) name=amd64; want=$gh_sha256_x86_64; program=$gh_program_x86_64 ;;
    aarch64) name=arm64; want=$gh_sha256_aarch64; program=$gh_program_aarch64 ;;
    *) return 1 ;;
  esac
  # Looked at each time: one that was damaged, or changed, is fetched anew.
  if [[ -x "$file" ]] && printf '%s  %s\n' "$program" "$file" | sha256sum --check --status 2>/dev/null; then
    printf '%s\n' "$file"; return 0
  fi
  mkdir -p "$tools_dir" && chmod 755 "$tools_dir" || return 1
  new="$(mktemp -d "$tools_dir/.new.XXXXXX")" || return 1
  if curl -fsSL --max-time "$ask_seconds" -o "$new/gh.tar.gz" \
      "https://github.com/cli/cli/releases/download/v$gh_version/gh_${gh_version}_linux_$name.tar.gz" 2>/dev/null \
    && printf '%s  %s\n' "$want" "$new/gh.tar.gz" | sha256sum --check --status \
    && tar -xzf "$new/gh.tar.gz" -O "gh_${gh_version}_linux_$name/bin/gh" > "$new/gh" \
    && printf '%s  %s\n' "$program" "$new/gh" | sha256sum --check --status \
    && chmod 755 "$new/gh" && mv -f "$new/gh" "$file"; then
    rm -rf "$new"; printf '%s\n' "$file"; return 0
  fi
  rm -rf "$new"; return 1
}

# The name that stands in the signature: the image's own. (The rehearsal tries the proof with an image that
# GitHub signed for somebody else, and says here for whom.)
signed_name() { printf '%s' "$1"; }

# Ask GitHub's program for the proof of one image. Prints the content (sha256) that was proved, and
# nothing else. It says no when the image is of another commit, branch, workflow or repository, when it
# was not built on GitHub's own machines, when it was signed for another image, or when it was changed.
proved_content() { # program, image, commit, folder for its own files
  local out
  rm -f "$4/other"
  # It wants a token before it starts, and uses none: everything it reads here is public.
  out="$(GH_TOKEN=none GH_CONFIG_DIR="$4" HOME="$4" XDG_CACHE_HOME="$4" GH_PROMPT_DISABLED=1 GH_NO_UPDATE_NOTIFIER=1 \
    timeout "$ask_seconds" "$1" attestation verify "oci://$2:$3" --bundle-from-oci \
      --repo "$ready_repository" --cert-identity "https://github.com/$ready_workflow@refs/heads/main" \
      --source-ref refs/heads/main --source-digest "$3" --deny-self-hosted-runners \
      --format json --jq '.[0].verificationResult.statement.subject[] | .name + " " + .digest.sha256' \
    2> "$4/said")" || return 1
  # Signed for something else: known, and not the answer of a bad moment.
  [[ "$out" =~ ^([^[:space:]]+)\ ([0-9a-f]{64})$ && "${BASH_REMATCH[1]}" == "$(signed_name "$2")" ]] \
    || { : > "$4/other"; return 1; }
  printf '%s\n' "${BASH_REMATCH[2]}"
}

# Did GitHub's program look at the proof and say no? When it could not look at all (GitHub does not answer,
# nothing is signed yet, the time was over), nobody knows, and that is no reason for an alarm.
said_no() { # the same folder
  [[ -f "$1/other" ]] || grep -qiE 'verifying with issuer|expected .* to be ' "$1/said" 2>/dev/null
}

image_ids() { # release -> its three images by their content, in one line
  local images; mapfile -t images < <(release_images "$1")
  docker image inspect --format '{{.Id}}' "${images[@]}" 2>/dev/null | tr '\n' ' '
}

# What the note says of the images that are here for this release: `proved`, or why they were built. Nothing
# when one of them is missing or is another one by now, or when the code is not one commit.
noted() { # release, commit
  local release commit ids words
  [[ "$2" != - ]] && images_present "$1" || return 1
  { read -r release commit words < "$ready_note"; } 2>/dev/null || return 1
  ids="$(image_ids "$1")"
  [[ "$release $commit" == "$1 $2" && "$words" == "$ids"?* ]] || return 1
  printf '%s\n' "${words#"$ids"}"
}

note() { # release, commit (or `-`), `proved` or why they were built
  (umask 077; printf '%s %s %s%s\n' "$1" "$2" "$(image_ids "$1")" "$3" > "$ready_note") 2>/dev/null || true
}

# The images that a release had under its names, once others have them: without a name nothing would ever
# take them off the disk. Docker keeps what a container still uses.
drop_unnamed() { # their contents
  local id
  for id in "$@"; do
    [[ "$(docker image inspect --format '{{len .RepoTags}}' "$id" 2>/dev/null)" == 0 ]] \
      && docker image rm "$id" >/dev/null 2>&1
  done
  return 0
}

# The three ready-made images of this release, proved, under the names that the Compose file uses.
# Status 1, and the reason in $not_ready, when they were not taken.
take_ready_images() { # release, commit
  local release="$1" commit="$2" program own name image content machine
  local -a found=()
  if [[ "$ready_from" == off ]]; then not_ready="MARKX_READY_IMAGES=off in $compose_env"; return 1; fi
  if [[ "$commit" == - ]]; then not_ready="the code here is not exactly one commit"; return 1; fi
  if ! program="$(proving_program)"; then not_ready="GitHub's program for the proof could not be fetched"; return 1; fi
  own="$(mktemp -d)"
  machine="$(docker version --format '{{.Server.Os}}/{{.Server.Arch}}' 2>/dev/null)" || machine=""
  # First the proof of all three, then the images: nothing is fetched that is not proved.
  for name in api web backup; do
    image="$ready_from/$name"
    if ! content="$(proved_content "$program" "$image" "$commit" "$own")"; then
      if said_no "$own"; then
        not_ready="NOT PROVED that GitHub built them from this commit on main ($name)"
      else
        not_ready="GitHub has no images of this commit, has not signed them, keeps them closed, or did not answer ($name)"
      fi
      sed 's/^/   /' "$own/said" 2>/dev/null | grep -v '^ *$' | tail -3 || true
      rm -rf "$own"; return 1
    fi
    found+=("$image@sha256:$content")
  done
  rm -rf "$own"
  for image in "${found[@]}"; do
    if ! timeout "$fetch_seconds" docker pull --quiet "$image" >/dev/null 2>&1; then
      not_ready="they could not be fetched"; break
    fi
    if [[ "$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$image" 2>/dev/null)" != "$machine" ]]; then
      not_ready="they are for another kind of machine than this one ($machine)"; break
    fi
  done
  if [[ -z "$not_ready" ]]; then
    for name in api web backup; do
      image="$ready_from/$name@"
      for content in "${found[@]}"; do [[ "$content" == "$image"* ]] && image="$content"; done
      docker tag "$image" "$image_prefix/$name:$release" || { not_ready="Docker could not name them"; break; }
    done
  fi
  # Their other names go, so that an image leaves the disk with its release (remove_old_images), and at once
  # when it is not used.
  for image in "${found[@]}"; do docker image rm "$image" >/dev/null 2>&1 || true; done
  [[ -z "$not_ready" ]]
}

take_images() { # release, and `--ready-only`: never build
  local began=$SECONDS commit words
  local -a before
  not_ready=""
  say "== the images of release $1"
  commit="$(commit_here "$1")" || commit=-
  # They are here, and it is known which they are: a later step of the same launch, or the same version once
  # more. Asked again, GitHub could have them by now, and the launch would have said another thing than what
  # runs; and the same code would only take the place of itself.
  # Somebody who switches GitHub's images off wants none of them, also not one that is here.
  if words="$(noted "$1" "$commit")" && [[ "$words" != proved || "$ready_from" != off ]]; then
    if [[ "$words" == proved ]]; then
      say "images: READY-MADE: built by GitHub from this commit on main, and proved (here already)"; return 0
    fi
    say "images: BUILT HERE: $words (here already)"
    [[ "${2:-}" != --ready-only ]]; return
  fi
  mapfile -t before < <(release_images "$1" | xargs -r -n 1 docker image inspect --format '{{.Id}}' 2>/dev/null)
  if take_ready_images "$1" "$commit"; then
    note "$1" "$commit" proved; drop_unnamed "${before[@]}"
    say "images: READY-MADE: built by GitHub from this commit on main, and proved ($((SECONDS - began)) s)"
    return 0
  fi
  if [[ "${2:-}" == --ready-only ]]; then say "images: NOT READY-MADE: $not_ready"; return 1; fi
  say "   not the ready-made ones: $not_ready. They are built here (several minutes)."
  compose build api web backup || return 1
  note "$1" "$commit" "$not_ready"; drop_unnamed "${before[@]}"
  say "images: BUILT HERE: $not_ready ($((SECONDS - began)) s)"
}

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
# Another place could hold only what GitHub signed for this repository: the proof below is the same.
ready_repository=shumetmamo21-cyber/markx-marketplace
ready_workflow="$ready_repository/.github/workflows/images.yml"
ready_from="$(setting MARKX_READY_IMAGES)"
# Only the rehearsal says it like this (launch.sh refuses it on any other run).
[[ "${MARKX_DEPLOY_REHEARSAL:-}" == 1 ]] && ready_from="${MARKX_READY_IMAGES:-$ready_from}"
ready_from="${ready_from:-ghcr.io/$ready_repository}"
[[ "$ready_from" == off || "$ready_from" =~ ^[a-z0-9][a-z0-9._:/-]*[a-z0-9]$ ]] \
  || fail "MARKX_READY_IMAGES in $compose_env must be off, or where the images are kept, not '$ready_from'"
# What was proved before, so that a second step of the same launch does not ask for it again: the release
# and its three images by their content. The folder is root's.
ready_note="$config_dir/ready-images"

# GitHub's program, exactly this version, by its content. PROVISIONAL (P-194-1): 2.89.0.
gh_version=2.89.0
gh_sha256_x86_64=d0422caade520530e76c1c558da47daebaa8e1203d6b7ff10ad7d6faba3490d8
gh_sha256_aarch64=9e64a623dfc242990aa5d9b3f507111149c4282f66b68eaad1dc79eeb13b9ce5
tools_dir="${MARKX_TOOLS_DIR:-/var/lib/markx/tools}"

# So long at most for one question, and for one image. PROVISIONAL (P-194-2). A server whose way out is
# slower than this builds the images itself.
ask_seconds=60
fetch_seconds=600

not_ready=""   # why the ready-made ones were not taken, in words

# The full commit of a release, when the code that lies here is exactly that commit.
commit_here() { # release
  local code commit
  code="$(cd "$here/../.." && pwd)"
  commit="$(git -c "safe.directory=$code" -C "$code" rev-parse --verify --quiet "$1^{commit}" 2>/dev/null)" || return 1
  [[ "$commit" == "$(git -c "safe.directory=$code" -C "$code" rev-parse HEAD 2>/dev/null)" ]] || return 1
  [[ -z "$(git -c "safe.directory=$code" -C "$code" --no-optional-locks status --porcelain --untracked-files=no 2>/dev/null)" ]] || return 1
  printf '%s\n' "$commit"
}

# The path of GitHub's program: fetched once, kept, and used only when its content is the one written above.
proving_program() {
  if [[ -n "${MARKX_PROVING_PROGRAM:-}" ]]; then
    # The rehearsal's stand-in: its images are not GitHub's, so nobody could have signed them.
    [[ "${MARKX_DEPLOY_REHEARSAL:-}" == 1 ]] || return 1
    printf '%s\n' "$MARKX_PROVING_PROGRAM"; return 0
  fi
  local file="$tools_dir/gh-$gh_version" machine name want new
  if [[ -x "$file" ]]; then printf '%s\n' "$file"; return 0; fi
  machine="$(uname -m)"
  case "$machine" in
    x86_64) name=amd64; want=$gh_sha256_x86_64 ;;
    aarch64) name=arm64; want=$gh_sha256_aarch64 ;;
    *) return 1 ;;
  esac
  mkdir -p "$tools_dir" && chmod 755 "$tools_dir" || return 1
  new="$(mktemp -d "$tools_dir/.new.XXXXXX")" || return 1
  if curl -fsSL --max-time "$ask_seconds" -o "$new/gh.tar.gz" \
      "https://github.com/cli/cli/releases/download/v$gh_version/gh_${gh_version}_linux_$name.tar.gz" 2>/dev/null \
    && printf '%s  %s\n' "$want" "$new/gh.tar.gz" | sha256sum --check --status \
    && tar -xzf "$new/gh.tar.gz" -O "gh_${gh_version}_linux_$name/bin/gh" > "$new/gh" \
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
  # It wants a token before it starts, and uses none: everything it reads here is public.
  out="$(GH_TOKEN=none GH_CONFIG_DIR="$4" HOME="$4" XDG_CACHE_HOME="$4" GH_PROMPT_DISABLED=1 GH_NO_UPDATE_NOTIFIER=1 \
    timeout "$ask_seconds" "$1" attestation verify "oci://$2:$3" --bundle-from-oci \
      --repo "$ready_repository" --signer-workflow "$ready_workflow" \
      --source-ref refs/heads/main --source-digest "$3" --deny-self-hosted-runners \
      --format json --jq '.[0].verificationResult.statement.subject[] | .name + " " + .digest.sha256' \
    2> "$4/said")" || return 1
  [[ "$out" =~ ^([^[:space:]]+)\ ([0-9a-f]{64})$ && "${BASH_REMATCH[1]}" == "$(signed_name "$2")" ]] || return 1
  printf '%s\n' "${BASH_REMATCH[2]}"
}

image_ids() { # release -> its three images by their content, in one line
  local images; mapfile -t images < <(release_images "$1")
  docker image inspect --format '{{.Id}}' "${images[@]}" 2>/dev/null | tr '\n' ' '
}

# The three ready-made images of this release, proved, under the names that the Compose file uses.
# Status 1, and the reason in $not_ready, when they were not taken; then nothing was changed.
take_ready_images() { # release
  local release="$1" commit program own name image content machine
  local -a found=()
  if [[ "$ready_from" == off ]]; then not_ready="MARKX_READY_IMAGES=off in $compose_env"; return 1; fi
  if ! commit="$(commit_here "$release")"; then not_ready="the code here is not exactly one commit"; return 1; fi
  if images_present "$release" && grep -qxF "$release $commit $(image_ids "$release")" "$ready_note" 2>/dev/null; then
    say "   they are here already, and were proved when they came"
    return 0
  fi
  if ! program="$(proving_program)"; then not_ready="GitHub's program for the proof could not be fetched"; return 1; fi
  own="$(mktemp -d)"
  machine="$(docker version --format '{{.Server.Os}}/{{.Server.Arch}}' 2>/dev/null)" || machine=""
  # First the proof of all three, then the images: nothing is fetched that is not proved.
  for name in api web backup; do
    image="$ready_from/$name"
    if ! content="$(proved_content "$program" "$image" "$commit" "$own")"; then
      if grep -qiE 'fetch remote image|MANIFEST_UNKNOWN|DENIED|UNAUTHORIZED|NAME_UNKNOWN|connect|dial|timeout|lookup' "$own/said" 2>/dev/null; then
        not_ready="GitHub has no images of this commit, keeps them closed, or did not answer ($name)"
      else
        not_ready="NOT PROVED that GitHub built them from this commit on main ($name)"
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
      image="${found[0]}"; found=("${found[@]:1}")
      docker tag "$image" "$image_prefix/$name:$release" || { not_ready="Docker could not name them"; break; }
      # Its other name goes, so that the image leaves the disk with the release (remove_old_images).
      docker image rm "$image" >/dev/null 2>&1 || true
    done
  fi
  # What came without being used goes again; Docker keeps what another name still needs.
  if [[ -n "$not_ready" ]]; then
    for image in "${found[@]}"; do docker image rm "$image" >/dev/null 2>&1 || true; done
    return 1
  fi
  (umask 077; printf '%s %s %s\n' "$release" "$commit" "$(image_ids "$release")" > "$ready_note")
}

take_images() { # release, and `--ready-only`: never build
  local began=$SECONDS
  not_ready=""
  say "== the images of release $1"
  if take_ready_images "$1"; then
    say "images: READY-MADE: built by GitHub from this commit on main, and proved ($((SECONDS - began)) s)"
    return 0
  fi
  if [[ "${2:-}" == --ready-only ]]; then say "images: NOT READY-MADE: $not_ready"; return 1; fi
  say "   not the ready-made ones: $not_ready. They are built here (several minutes)."
  compose build api web backup || return 1
  say "images: BUILT HERE: $not_ready ($((SECONDS - began)) s)"
}

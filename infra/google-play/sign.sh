#!/usr/bin/env bash
# Signs the app for Google Play with the founder's own key, in the founder's own Google account
# (Cloud Shell), and nowhere else (D-204; docs/runbooks/google-play.md).
#
#   bash sign.sh FILE       FILE: "for-the-store.zip" from GitHub, or the .aab in it
#
# The first time it makes the key and keeps it in ~/markx-app-key: in the founder's Google account,
# where Cloud Shell keeps the home folder. It is never sent anywhere. Google keeps the key with which
# phones get the app ("Play App Signing"); this one only shows that an upload comes from the founder,
# and Google can replace it if it is lost.
set -euo pipefail

folder="${MARKX_APP_KEY_DIR:-$HOME/markx-app-key}"
out="${MARKX_APP_OUT:-$HOME/app-for-google-play.aab}"
say() { printf '%s\n' "$1"; [[ -z "${2:-}" ]] || printf '%s\n' "$2"; }
stop() { say "STOP: $1" "ቆሟል፦ $2" >&2; exit 1; }

given="${1:-}"
[[ -f "$given" ]] || stop "give the file that you uploaded: bash sign.sh for-the-store.zip" "የጫኑትን ፋይል ይጻፉ፦ bash sign.sh for-the-store.zip"
for tool in keytool jarsigner unzip; do
  command -v "$tool" >/dev/null || stop "$tool is not here; use Cloud Shell" "$tool እዚህ የለም፤ Cloud Shell ይጠቀሙ"
done

work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT
case "$given" in
  *.zip) unzip -q -j "$given" '*.aab' -d "$work" || stop "there is no app in this file" "በዚህ ፋይል ውስጥ መተግበሪያ የለም" ;;
  *.aab) cp "$given" "$work/" ;;
  *) stop "this is neither a .zip nor an .aab" "ይህ .zip ወይም .aab አይደለም" ;;
esac
files=("$work"/*.aab)
[[ ${#files[@]} -eq 1 && -f "${files[0]}" ]] || stop "one app was expected in this file" "በዚህ ፋይል ውስጥ አንድ መተግበሪያ ብቻ መኖር ነበረበት"
app="${files[0]}"
# Of the trial nobody makes an upload: a file that somebody signed already is not the right one.
if unzip -l "$app" | grep -qE 'META-INF/[^/]*\.(RSA|EC|DSA)$'; then
  stop "this file is signed already: take \"for-the-store\", not the trial" "ይህ ፋይል አስቀድሞ ተፈርሟል፦ የሙከራውን ሳይሆን «for-the-store»ን ይውሰዱ"
fi

if [[ ! -f "$folder/upload.p12" ]]; then
  say "Making your key, once. It stays here, in your Google account: $folder" "ቁልፍዎ አንድ ጊዜ ይሠራል። እዚህ በGoogle መለያዎ ውስጥ ይቆያል፦ $folder"
  rm -rf "$folder.new"  # of a run that was broken off
  mkdir -p "$folder.new"; chmod 700 "$folder.new"
  (umask 077; LC_ALL=C tr -dc 'A-Za-z0-9' < /dev/urandom | head -c 40 > "$folder.new/word" || true)
  [[ "$(wc -c < "$folder.new/word")" -eq 40 ]] || stop "no word for the key could be made" "ለቁልፉ የሚስጥር ቃል ሊሠራ አልቻለም"
  keytool -genkeypair -alias upload -keyalg RSA -keysize 4096 -sigalg SHA256withRSA -validity 10950 \
    -storetype PKCS12 -keystore "$folder.new/upload.p12" -storepass:file "$folder.new/word" -dname 'CN=upload' >/dev/null 2>&1 \
    || stop "the key could not be made" "ቁልፉ ሊሠራ አልቻለም"
  chmod 600 "$folder.new"/*
  mv "$folder.new" "$folder"
fi

jarsigner -sigalg SHA256withRSA -digestalg SHA-256 -keystore "$folder/upload.p12" -storepass:file "$folder/word" "$app" upload >/dev/null \
  || stop "it could not be signed" "ሊፈረም አልቻለም"
jarsigner -verify "$app" | grep -q 'jar verified' || stop "the signature is not right" "ፊርማው ትክክል አይደለም"
cp "$app" "$out"
print="$(keytool -list -v -keystore "$folder/upload.p12" -storepass:file "$folder/word" -alias upload 2>/dev/null | sed -n 's/^[[:space:]]*SHA256: //p' | head -1)"
say "DONE. Download this file and give it to Google Play: $out" "ተጠናቋል። ይህን ፋይል አውርደው ለGoogle Play ይስጡ፦ $out"
say "Your key's fingerprint: $print" "የቁልፍዎ የጣት አሻራ፦ $print"

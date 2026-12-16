#!/bin/zsh
# Signs The Crate.app for other people's Macs, after mac/build-app.sh:
#
#   CRATE_SIGN_ID="Developer ID Application: … (TEAMID)" CRATE_NOTARY=crate mac/sign.sh
#
# 1. signs every program inside (Python's, Sparkle's, the launcher) with the Developer ID and the hardened runtime,
# 2. has Apple notarize the app and staples the ticket to it,
# 3. makes "The Crate.dmg" (the app and an Applications shortcut), signs, notarizes and staples it,
# 4. zips the app for Sparkle and writes the appcast (signed with the Sparkle key in this Mac's Keychain).
#
# CRATE_NOTARY is a notarytool keychain profile (xcrun notarytool store-credentials crate …), so no password is
# ever typed here. `sign.sh --adhoc <app>` only signs ad hoc (what build-app.sh does for this Mac).
#
#   mac/sign.sh --friends   no Apple Developer account: the ad hoc build as "The Crate.dmg", with FRIENDS-INSTALL.md
#                           inside (macOS asks once, in Privacy & Security, before it opens). Only the friends'
#                           edition: everything shows (SoundCloud, Soulseek and all); a paid build is refused.
#
# CRATE_OUT: the build folder (default mac/build), as build-app.sh.
set -euo pipefail
MAC="${0:A:h}"
OUT="${CRATE_OUT:-$MAC/build}"
SP="$OUT/Sparkle"  # build-app.sh unpacks it fresh from the checked download

sign_all() {  # identity app
  local id="$1" app="$2" C="$2/Contents" opts=(--force --sign "$1")
  [ "$id" = - ] || opts+=(--options runtime --timestamp)
  # Python's programs and libraries, deepest first. Its own entitlement: ctypes needs memory it can run.
  local ent="$MAC/python.entitlements"
  find "$C/Resources" -type f \( -name '*.so' -o -name '*.dylib' -o -perm -u+x \) -print0 | sort -rz |
    while IFS= read -r -d '' f; do
      file -b "$f" | grep -q Mach-O || continue
      case "$f" in */bin/python3*) codesign $opts --entitlements "$ent" "$f" ;; *) codesign $opts "$f" ;; esac
    done
  # Sparkle, as its own documentation orders it (its XPC services are left out of this app).
  local F="$C/Frameworks/Sparkle.framework"
  codesign $opts "$F/Versions/B/Autoupdate"
  codesign $opts "$F/Versions/B/Updater.app"
  codesign $opts "$F"
  codesign $opts "$app"
  codesign --verify --strict --deep "$app"
}

# "The Crate.dmg": the app and an Applications shortcut (plus any extra files given), in build/.
make_dmg() {  # extra files...
  local ST="$OUT/dmg"; [ -e "$ST" ] && /usr/bin/trash "$ST"; mkdir -p "$ST"
  ditto "$APP" "$ST/The Crate.app"; ln -s /Applications "$ST/Applications"
  local f; for f in "$@"; do cp "$f" "$ST/"; done
  DMG="$OUT/The Crate.dmg"; [ -e "$DMG" ] && /usr/bin/trash "$DMG"
  hdiutil create -volname "The Crate" -srcfolder "$ST" -fs HFS+ -format UDZO -ov "$DMG" >/dev/null
  /usr/bin/trash "$ST"
}

if [ "${1:-}" = --adhoc ]; then sign_all - "$2"; exit 0; fi
APP="$OUT/The Crate.app"
[ -d "$APP" ] || { echo "Build it first: mac/build-app.sh" >&2; exit 1; }

if [ "${1:-}" = --friends ]; then
  # Only ever the friends' edition: everything a git install has (Michael, Dec 15), checked again here.
  CODE="$APP/Contents/Resources/crate"
  grep -q '"downloads": true' "$CODE/edition.json" || { echo "This is a paid build (things hidden): not for friends." >&2; exit 1; }
  for f in soulseek.sh sockseek.sh ytdlp.sh; do
    [ -f "$CODE/$f" ] || { echo "$f is missing from this build: not for friends." >&2; exit 1; }
  done
  codesign --verify --strict --deep "$APP"
  RM="$OUT/How to open The Crate.md"; cp "$MAC/FRIENDS-INSTALL.md" "$RM"
  make_dmg "$RM"; /usr/bin/trash "$RM"
  echo "Ready for friends: $DMG (ad hoc signed, not notarized; FRIENDS-INSTALL.md is inside)."
  exit 0
fi

: "${CRATE_SIGN_ID:?Set CRATE_SIGN_ID to your Developer ID Application identity (security find-identity -v -p codesigning)}"
: "${CRATE_NOTARY:?Set CRATE_NOTARY to your notarytool keychain profile (xcrun notarytool store-credentials)}"
VERSION="$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' "$APP/Contents/Info.plist")"

sign_all "$CRATE_SIGN_ID" "$APP"

notarize() {  # file
  xcrun notarytool submit "$1" --keychain-profile "$CRATE_NOTARY" --wait --output-format json >"$OUT/notary.json"
  grep -q '"status" *: *"Accepted"' "$OUT/notary.json" || {
    echo "Apple didn't accept it:" >&2; cat "$OUT/notary.json" >&2
    id=$(sed -n 's/.*"id" *: *"\([^"]*\)".*/\1/p' "$OUT/notary.json" | head -1)
    [ -n "$id" ] && xcrun notarytool log "$id" --keychain-profile "$CRATE_NOTARY" >&2
    exit 1; }
}

# The app itself, notarized and stapled (so it opens without asking the internet, and Sparkle ships a stapled copy).
Z="$OUT/The Crate-notarize.zip"
ditto -c -k --keepParent "$APP" "$Z"
notarize "$Z"; /usr/bin/trash "$Z"
xcrun stapler staple "$APP"

# The disk image people download.
make_dmg
codesign --force --sign "$CRATE_SIGN_ID" --timestamp "$DMG"
notarize "$DMG"
xcrun stapler staple "$DMG"
spctl --assess --type open --context context:primary-signature -v "$DMG"

# The update Sparkle downloads, and the appcast that lists it (signed with the EdDSA key generate_keys keeps in
# the Keychain; CRATE_DOWNLOAD_URL is the folder the zips are served from).
U="$OUT/updates"; mkdir -p "$U"
ditto -c -k --keepParent "$APP" "$U/The Crate $VERSION.zip"
"$SP/bin/generate_appcast" ${CRATE_DOWNLOAD_URL:+--download-url-prefix "$CRATE_DOWNLOAD_URL"} "$U"
echo "Ready: $DMG and $U/appcast.xml (upload both; the appcast goes at the app's SUFeedURL)."

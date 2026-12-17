#!/bin/zsh
# Builds "The Crate.app" into mac/build/: the launcher (TheCrate.swift), its own Python (python-build-standalone,
# the same pinned release as dj-setup.sh), Sparkle for updates, and The Crate's code. Signed ad hoc, so it runs on
# this Mac only; mac/sign.sh signs it with the Developer ID, notarizes it and makes the disk image.
#
#   CRATE_ARCHS="arm64 x86_64"   chips to build for (default both; "arm64" alone is quicker for a try)
#   CRATE_VERSION=1.0            the version people see
#   CRATE_BUILD=123              the build number Sparkle compares (default: the commit count; mac/release.sh sets it)
#   CRATE_EDITION=friends        what's in it (edition.py): "friends" (the default) is everything a git install has,
#                                SoundCloud, Soulseek and all; "paid" switches the hiding on (no downloads, no
#                                Soulseek scripts), only for a future edition with billing (Michael, Dec 15)
#   CRATE_FEED_URL=https://…     the appcast Sparkle reads (empty: no update checks in this build). http:// only on
#                                this Mac (127.0.0.1 or localhost), for trying an update from a local feed
#   CRATE_PUBLIC_KEY=…           Sparkle's public EdDSA key (default: mac/sparkle-public-key.txt)
#   CRATE_BUNDLE_ID=…            default com.thecrate.TheCrate; a trial build takes another, so its settings and
#                                Sparkle's helper never share the real app's
#   CRATE_OUT=…                  where it's built (default mac/build)
#
# Every download is checked against its pinned sha256 before use; nothing is installed on this Mac.
set -euo pipefail
MAC="${0:A:h}"; ROOT="${MAC:h}"
ARCHS=(${=CRATE_ARCHS:-arm64 x86_64})
VERSION="${CRATE_VERSION:-1.0}"
BUILD="${CRATE_BUILD:-$(git -C "$ROOT" rev-list --count HEAD)}"
EDITION="${CRATE_EDITION:-friends}"
[[ "$EDITION" == (friends|paid) ]] || { echo "CRATE_EDITION must be friends or paid" >&2; exit 1; }
BUNDLE_ID="${CRATE_BUNDLE_ID:-com.thecrate.TheCrate}"
CACHE="${CRATE_BUILD_CACHE:-$HOME/Library/Caches/thecrate-build}"
OUT="${CRATE_OUT:-$MAC/build}"; APP="$OUT/The Crate.app"
FEED="${CRATE_FEED_URL:-}"
LOCALFEED=""
if [[ "$FEED" =~ '^http://(127\.0\.0\.1|localhost)(:[0-9]+)?/' ]]; then LOCALFEED=1
elif [ -n "$FEED" ] && [[ "$FEED" != https://* ]]; then echo "CRATE_FEED_URL must be https:// (or http:// on this Mac)" >&2; exit 1; fi

PYVER=3.12.16 PYTAG=20261110  # as dj-setup.sh
typeset -A PYSHA=(
  arm64  2f11b8aa3726bdbd87dd9eb76568412faddf4f47e26913fa45d6a2e424972acd
  x86_64 b78a4c479f1964ec484880bee567568266f68da102269fb93a05fe8716b45f91
)
SPARKLE=2.11.0 SPARKLE_SHA=34940e60a4f8a0b1c3bcbb8a6ecc15a0708b55d0b667e9a3bfc732df354bb89e

fetch() {  # url sha file
  if [ ! -f "$3" ] || [ "$(shasum -a 256 "$3" | cut -d' ' -f1)" != "$2" ]; then
    mkdir -p "${3:h}"; curl -fsSL -o "$3.part" "$1"
    [ "$(shasum -a 256 "$3.part" | cut -d' ' -f1)" = "$2" ] || { echo "Checksum doesn't match: $1" >&2; exit 1; }
    mv "$3.part" "$3"
  fi
}

# Sparkle: the framework (and its tools, for sign.sh) unpacked fresh from the checked download every build.
fetch "https://github.com/sparkle-project/Sparkle/releases/download/$SPARKLE/Sparkle-$SPARKLE.tar.xz" \
  "$SPARKLE_SHA" "$CACHE/Sparkle-$SPARKLE.tar.xz"
SP="$OUT/Sparkle"
[ -e "$SP" ] && /usr/bin/trash "$SP"
mkdir -p "$SP"; tar -xJf "$CACHE/Sparkle-$SPARKLE.tar.xz" -C "$SP"

# Start clean (the last build goes to the Trash, never deleted).
[ -e "$APP" ] && /usr/bin/trash "$APP"
C="$APP/Contents"
mkdir -p "$C/MacOS" "$C/Resources/crate" "$C/Frameworks"

# The launcher, one slice per chip, joined.
SLICES=()
for a in $ARCHS; do
  swiftc -O -target "$a-apple-macos12.0" -F "$SP" -framework Sparkle \
    -Xlinker -rpath -Xlinker @executable_path/../Frameworks \
    -o "$OUT/TheCrate-$a" "$MAC/TheCrate.swift"
  SLICES+=("$OUT/TheCrate-$a")
done
lipo -create -output "$C/MacOS/The Crate" $SLICES
/usr/bin/trash $SLICES

# Sparkle, without its XPC services (only sandboxed apps use them; this one isn't).
ditto "$SP/Sparkle.framework" "$C/Frameworks/Sparkle.framework"
for x in "$C/Frameworks/Sparkle.framework/Versions/B/XPCServices" "$C/Frameworks/Sparkle.framework/XPCServices"; do
  [ -e "$x" ] && /usr/bin/trash "$x"
done

# The app's own Python, one per chip (the launcher picks this Mac's).
for a in $ARCHS; do
  pa=$([ $a = arm64 ] && echo aarch64 || echo x86_64)
  t="$CACHE/cpython-$PYVER+$PYTAG-$pa.tar.gz"
  fetch "https://github.com/astral-sh/python-build-standalone/releases/download/$PYTAG/cpython-$PYVER+$PYTAG-$pa-apple-darwin-install_only_stripped.tar.gz" \
    "${PYSHA[$a]}" "$t"
  mkdir -p "$C/Resources/python-$a"
  tar -xzf "$t" -C "$C/Resources/python-$a" --strip-components 1
  # Not needed to run The Crate: the test suite, IDLE, Tk and the headers (about a third of the size).
  for x in lib/python3.12/test lib/python3.12/idlelib lib/python3.12/tkinter lib/python3.12/turtledemo 'lib/python3.12/lib-dynload/_tkinter.*' \
      'lib/tcl[89]*' 'lib/tk[89]*' 'lib/itcl*' 'lib/thread[23]*' 'lib/libtcl*' 'lib/libtk*' lib/pkgconfig include; do
    for y in "$C/Resources/python-$a"/${~x}(N); do /usr/bin/trash "$y"; done
  done
done

# The Crate's code: the files git tracks at the top level (never an untracked file: in a working copy those are
# its owner's records), without the tests and the command-line installers (the app installs itself). The app for
# paid edition leaves out the Soulseek scripts too: what isn't in it can't be switched on.
cd "$ROOT"
LEAVE='test_.*|get\.sh|install\.sh|uninstall\.sh|crate-helper\.c|CLAUDE\.md|README\.md|\.gitignore'
# (Every soulseek*/sockseek* script, by pattern, so one added later can't slip in.)
[ "$EDITION" = paid ] && LEAVE="$LEAVE|.*(sock|soul)seek.*\.(sh|zsh|command)"
git ls-files --cached | grep -v / | grep -Ev "^($LEAVE)\$" | sort -u |
  while IFS= read -r f; do [ -f "$f" ] && cp -p "$f" "$C/Resources/crate/$f"; done
chmod +x "$C/Resources/crate"/*.sh
# The cloud's address (cloud/deploy.sh writes it; never in git, where it would be public): in the app, so a friend
# only signs in.
if [ -f cloud-url.txt ]; then cp -p cloud-url.txt "$C/Resources/crate/cloud-url.txt"; fi
if [ "$EDITION" = friends ]; then
  print '{"app": true, "downloads": true}' >"$C/Resources/crate/edition.json"
  # Checked, not trusted: the friends' app has everything, Soulseek's scripts included.
  for f in sync.sh soulseek.sh sockseek.sh soulseek-share.sh soulseek-now.sh soulseek-login.sh ytdlp.sh freedl.py liked.py; do
    [ -f "$C/Resources/crate/$f" ] || { echo "$f is missing from the friends' app" >&2; exit 1; }
  done
else
  print '{"app": true, "downloads": false}' >"$C/Resources/crate/edition.json"
fi
# Checked, not trusted: a paid edition has no Soulseek or sockseek script and says downloads off.
if [ "$EDITION" = paid ]; then
  () { setopt localoptions extendedglob
    local seek=("$C/Resources/crate"/(#i)*(sock|soul)seek*.(sh|zsh|command)(N))
    [ ${#seek} -eq 0 ] || { echo "Soulseek got into the app: ${seek:t}" >&2; exit 1; } }
  grep -q '"downloads": false' "$C/Resources/crate/edition.json" || { echo "edition.json isn't downloads off" >&2; exit 1; }
fi
# What the launcher compares to know the code changed (a hash of every file and its name).
(cd "$C/Resources/crate" && find . -type f ! -name .build-id | LC_ALL=C sort | xargs shasum -a 256 | shasum -a 256 |
  cut -c1-16) >"$C/Resources/crate/.build-id"

# The icon, from icon.png.
IS="$OUT/icon.iconset"; mkdir -p "$IS"
for s in 16 32 128 256 512; do
  sips -z $s $s icon.png --out "$IS/icon_${s}x${s}.png" >/dev/null
  [ $s -le 256 ] && sips -z $((s*2)) $((s*2)) icon.png --out "$IS/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$IS" -o "$C/Resources/AppIcon.icns"; /usr/bin/trash "$IS"

KEY="$(print -r -- "${CRATE_PUBLIC_KEY:-$(cat "$MAC/sparkle-public-key.txt" 2>/dev/null)}" | tr -d '[:space:]')"
# Only on this Mac's own address, for a local test feed: macOS allows plain http there.
ATS=""; [ -n "$LOCALFEED" ] && ATS='<key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>'

cat >"$C/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>The Crate</string>
  <key>CFBundleDisplayName</key><string>The Crate</string>
  <key>CFBundleIdentifier</key><string>$BUNDLE_ID</string>
  <key>CFBundleExecutable</key><string>The Crate</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundleVersion</key><string>$BUILD</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>LSUIElement</key><true/>
  <key>NSHumanReadableCopyright</key><string>The Crate</string>
  <key>CFBundleURLTypes</key><array><dict>
    <key>CFBundleURLName</key><string>$BUNDLE_ID</string>
    <key>CFBundleURLSchemes</key><array><string>thecrate</string></array>
  </dict></array>
  <key>SUFeedURL</key><string>$FEED</string>
  <key>SUPublicEDKey</key><string>$KEY</string>
  <key>SUEnableAutomaticChecks</key><true/>
  <key>SUAutomaticallyUpdate</key><true/>
  <key>SUScheduledCheckInterval</key><integer>3600</integer>
  $ATS
</dict></plist>
EOF
plutil -lint -s "$C/Info.plist"

# Signed ad hoc, inside out (sign.sh signs again with the Developer ID).
"$MAC/sign.sh" --adhoc "$APP"
echo "Built: $APP (version $VERSION, build $BUILD, $EDITION edition, ${ARCHS[*]})"

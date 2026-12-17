#!/bin/zsh
# slskd (github.com/slskd/slskd, AGPL-3.0), what The Crate shares your music folder with on Soulseek while it's
# open (slskshare.py): pinned release for this Mac's chip, checksum checked, into a folder of The Crate's own in
# ~/.local/share (never another slskd on this Mac; nothing outside your home folder, no password). Safe to run again: install.sh and every sync run it, and the page runs it when
# sharing is on and it's missing.
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
# A paid edition of the Mac app (later) never downloads from SoundCloud or Soulseek (edition.json, see edition.py).
[ -e "${0:A:h}/edition.json" ] && ! grep -Eq '"downloads"[[:space:]]*:[[:space:]]*true' "${0:A:h}/edition.json" && exit 0
SLSKD_VER=0.26.2
if [ "$(uname -m)" = arm64 ]; then SLSKD_OS=osx-arm64 SLSKD_SHA=18d3ebf7760cd93296b61f640c87b383b41a142cd445a04a633d3b596313ef85
else SLSKD_OS=osx-x64 SLSKD_SHA=1df5c0cbe3b44dd6fae78f2461b5dd3353930a3c5b4128a8309d63b6bd435d95; fi
V="$HOME/.local/share/crate-slskd-$SLSKD_VER"
# Its fingerprint, taken from the checked download: slskshare.py starts only the file that still matches it.
SUM="${0:A:h}/.slskd.sha256"
[ -f "$V/slskd" ] && [ ! -L "$V/slskd" ] && [ -s "$SUM" ] &&
  [ "$(shasum -a 256 "$V/slskd" | cut -d' ' -f1)" = "$(cut -d' ' -f1 "$SUM")" ] && exit 0
echo "Getting the Soulseek sharing helper (slskd $SLSKD_VER)..."
T="$(mktemp -d)"; F="$T/slskd.zip"; trap 'rm -rf "$T"' EXIT
curl -fsSL -o "$F" "https://github.com/slskd/slskd/releases/download/$SLSKD_VER/slskd-$SLSKD_VER-$SLSKD_OS.zip" ||
  { echo "Soulseek sharing helper download FAILED. Check the internet; the next sync tries again."; exit 1; }
[ "$(shasum -a 256 "$F" | cut -d' ' -f1)" = "$SLSKD_SHA" ] || { echo "Soulseek sharing helper FAILED its fingerprint check; not installed."; exit 1; }
mkdir -p "$T/x" "$HOME/.local/share" && ditto -x -k "$F" "$T/x" && chmod +x "$T/x/slskd" &&
  shasum -a 256 "$T/x/slskd" | cut -d' ' -f1 >"$T/sum" && rm -rf "$V" && mv "$T/x" "$V" && mv "$T/sum" "$SUM" ||
  { echo "Soulseek sharing helper couldn't be put in place; the next sync tries again."; exit 1; }
"$V/slskd" --version >/dev/null 2>&1 || { echo "Soulseek sharing helper installed but won't start."; exit 1; }

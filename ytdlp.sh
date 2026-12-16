#!/bin/zsh
# yt-dlp (the SoundCloud downloader): the copy already on this Mac, else the official Mac build, pinned and checksum
# checked, into ~/.local/bin (no Homebrew, no password). Safe to run again: install.sh runs it, sync.sh runs it before
# every sync that downloads, and the Mac app's page runs it when it starts (app.py tools()), so a fresh Mac gets it
# without an installer. sync.sh keeps it current every week (yt-dlp -U).
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
# A paid edition never downloads from SoundCloud (edition.json, see edition.py).
[ -e "${0:A:h}/edition.json" ] && ! grep -Eq '"downloads"[[:space:]]*:[[:space:]]*true' "${0:A:h}/edition.json" && exit 0
command -v yt-dlp >/dev/null && exit 0
YTDLP_VER=2026.10.26 YTDLP_SHA=0f922c15ccc0b83eefa1c8bc9104e434318c4bf16e408e1ee93b7745a6efe0aa
echo "Getting the SoundCloud downloader (yt-dlp $YTDLP_VER)..."
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
curl -fsSL -o "$T/yt-dlp" "https://github.com/yt-dlp/yt-dlp/releases/download/$YTDLP_VER/yt-dlp_macos" ||
  { echo "yt-dlp install FAILED (download). Check the internet; the next sync tries again."; exit 1; }
[ "$(shasum -a 256 "$T/yt-dlp" | cut -d' ' -f1)" = "$YTDLP_SHA" ] || { echo "yt-dlp install FAILED its checksum; not installed."; exit 1; }
mkdir -p "$HOME/.local/bin" && chmod +x "$T/yt-dlp" && mv "$T/yt-dlp" "$HOME/.local/bin/yt-dlp" ||
  { echo "yt-dlp couldn't be put in place; the next sync tries again."; exit 1; }

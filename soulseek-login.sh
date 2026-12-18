#!/bin/zsh
# One-time Soulseek sign-in for The Crate. Soulseek makes the account the first time a new name signs in,
# so pick a name nobody has and a NEW password you use nowhere else. Both go into the Keychain only.
SERVICE=soundcloud-sync-soulseek
SOCKSEEK="$HOME/.local/bin/sockseek"
DIR="${0:A:h}"
read "SUSER?Soulseek username (new or existing): "
[ -z "$SUSER" ] && { echo "No name given; nothing changed."; exit 1; }
# Soulseek's settings file holds the sign-in on one line: no quotes, backslashes or line breaks.
BAD() { case "$1" in *'"'*|*'\'*|*$'\n'*|*$'\r'*|*$'\t'*) return 0;; esac; return 1; }
BAD "$SUSER" && { echo "Use a name without quotes or backslashes; nothing changed."; exit 1; }
# Soulseek allows one sign-in per name: taken first (only if no search holds it, removed only if this script took
# it), so the saved sign-in is never changed while a sync searches with it.
CONF=""
trap '[ -n "$CONF" ] && rm -f "$CONF"; python3 "$DIR/slskshare.py" unclaim "$DIR" $$ 2>/dev/null' EXIT
python3 "$DIR/slskshare.py" claim "$DIR" $$ || { echo "The Crate is searching Soulseek right now. Nothing changed; run this again once it's done."; exit 1; }
while security delete-generic-password -s "$SERVICE" >/dev/null 2>&1; do :; done
echo "Now type the password (it won't show), then type it again:"
security add-generic-password -U -s "$SERVICE" -a "$SUSER" -T /usr/bin/security -w || { echo "Not saved."; exit 1; }
SPASS="$(security find-generic-password -s "$SERVICE" -w)"
if BAD "$SPASS"; then
  security delete-generic-password -s "$SERVICE" >/dev/null 2>&1
  echo "Use a password without quotes or backslashes. Run this again."; exit 1
fi
echo "Saved in the Keychain. Checking the sign-in with one test search..."
# The sign-in goes to sockseek in a private settings file (on its command line any program could see it), and
# sharing (slskd, while The Crate is open) stops first: Soulseek allows one sign-in per name. It starts again after.
CONF="$(mktemp "$DIR/.sockseek-XXXXXX")" || { echo "Couldn't check it right now."; exit 1; }
printf 'username = %s\npassword = %s\n' "$SUSER" "$SPASS" >"$CONF"
python3 "$DIR/slskshare.py" pause "$DIR" $$ 2>/dev/null
# The test search keeps the searches' spacing (soulseek.sh: Soulseek allows 34 every 220 seconds per name).
SEARCHED="$DIR/.soulseek-searched"
LEFT=$(( $(cat "$SEARCHED" 2>/dev/null || echo 0) + 220 - $(date +%s) ))
(( LEFT > 0 && LEFT <= 220 )) && sleep $LEFT
# Counted from the test search itself: noted as it starts (should this stop midway), again once it ends (signing in
# can take a minute), and put back as it was when it never searched (the sign-in failed).
WAS="$(cat "$SEARCHED" 2>/dev/null)"
date +%s >"$SEARCHED"
OUT="$("$SOCKSEEK" "Daft Punk - Around the World" -s --print results --config "$CONF" --no-progress 2>&1)"
# A search made (its lines about one): its spacing stays, whatever the sign-in lines say.
RAN="$(echo "$OUT" | grep -i -E 'SongJob|search|result')"
# (only lines about the sign-in: a found file's name can say anything)
OUT="$(echo "$OUT" | grep -v -i -E 'SongJob|search|download|transfer|upload|result|enqueue|\.(mp3|flac|wav|aiff?|m4a|ogg|opus|alac|aac)\b')"
# The server turning every sign-in away for now (full, private, an old version) is never the password.
SERVERSIDE='SVRFULL|SVRPRIVATE|INVALIDVERSION'
NO="$(echo "$OUT" | grep -v -i -E "$SERVERSIDE" | grep -i -E "invalid ?pass|rejected login|logged out|unauthor")"
# No internet, or the server out of reach: never signed in, so no search made either.
OFFLINE='failed to (connect|resolve)|resolve address|nodename nor servname|No such host|Name or service not known|unreachable|HostNotFound|Connection refused|Network is down|No route to host|Host is down|Temporary failure in name'
if [ -z "$RAN" ] && { [ -n "$NO" ] || echo "$OUT" | grep -q -i -E "login failed|$SERVERSIDE|$OFFLINE"; }; then
  if [ -n "$WAS" ]; then printf '%s\n' "$WAS" >"$SEARCHED"; else rm -f "$SEARCHED"; fi
else
  date +%s >"$SEARCHED"
fi
if [ -n "$NO" ]; then
  echo "Soulseek said no: that name is taken with a different password. Run this again with another name."; exit 1
elif echo "$OUT" | grep -q -i -E "$SERVERSIDE"; then
  echo "Soulseek's server isn't taking sign-ins right now. Run this again later."; exit 1
elif echo "$OUT" | grep -q -i -E "login failed|$OFFLINE"; then
  echo "Soulseek didn't answer that sign-in. Check the internet, then run this again (or try another name)."; exit 1
elif echo "$OUT" | grep -q -i -E "error|exception"; then
  echo "Couldn't check it right now:"; echo "$OUT" | grep -i -E "error|exception" | tail -2; exit 1
fi
python3 "$DIR/slskshare.py" signedin "$DIR" 2>/dev/null  # (an earlier name's refusal no longer shows on the page)
echo "Signed in. The Crate will look on Soulseek for anything still to get on the next sync."

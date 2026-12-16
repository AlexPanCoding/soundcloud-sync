#!/bin/bash
# The Crate cloud on Michael's own Cloudflare account, in one command (DEPLOY.md):
#   ./deploy.sh                 make or update everything, print the address
#   ./deploy.sh invite "Sam"    a one-time invite link for a friend (14 days)
#   ./deploy.sh users           who has an account
#   ./deploy.sh block <name>    stop an account signing in, by invite name or email (unblock undoes it)
# Its own wrangler sign-in (~/.config/crate-wrangler), never the Mac's other one; refuses any Almari account.
set -euo pipefail
cd "$(dirname "$0")"

export XDG_CONFIG_HOME="${CRATE_WRANGLER_HOME:-$HOME/.config/crate-wrangler}"
export WRANGLER_SEND_METRICS=false
unset CLOUDFLARE_API_TOKEN CLOUDFLARE_API_KEY CLOUDFLARE_EMAIL CF_API_TOKEN CF_API_KEY CF_EMAIL  # (only this sign-in)
mkdir -p "$XDG_CONFIG_HOME"
GEN=wrangler.deploy.toml DB=crate BUCKET=crate-media
die() { printf '\n%s\n' "$*" >&2; exit 1; }
[ -d node_modules ] || npm ci --silent
W() { npx --no-install wrangler "$@"; }

# 1. whose account: signed in here, not Almari, one account picked
who=$(W whoami --json 2>/dev/null) || die "Not signed in. Run: XDG_CONFIG_HOME=$XDG_CONFIG_HOME npx wrangler login"
read -r email accounts ids < <(node -e '
  const w = JSON.parse(process.argv[1]), a = w.accounts || [];
  console.log(w.email || "-", a.map(x => x.name).join("|").replace(/\s+/g, "_") || "-", a.map(x => x.id).join(",") || "-");' "$who")
[ "$email" != "-" ] || die "Signed in without an email (an API token?). Sign in with: XDG_CONFIG_HOME=$XDG_CONFIG_HOME npx wrangler login"
shopt -s nocasematch
if [[ "$email" == *@almari.store || "$accounts" == *almari* ]]; then
  die "Refusing: signed in as $email ($accounts). The Crate never goes on Almari's Cloudflare account."
fi
shopt -u nocasematch
if [ -n "${CLOUDFLARE_ACCOUNT_ID:-}" ]; then
  [[ ",$ids," == *",$CLOUDFLARE_ACCOUNT_ID,"* ]] || die "CLOUDFLARE_ACCOUNT_ID=$CLOUDFLARE_ACCOUNT_ID isn't one of this sign-in's accounts ($ids)."
else
  [[ "$ids" != *,* && "$ids" != "-" ]] || die "More than one Cloudflare account ($accounts): run again with CLOUDFLARE_ACCOUNT_ID=<id> (one of $ids)."
  export CLOUDFLARE_ACCOUNT_ID="$ids"
fi
echo "Cloudflare: $email ($accounts)"

# 2. the generated config: the real database id, workers.dev on, the invited addresses
db_id() { W d1 list --json | node -e 'let s="";process.stdin.on("data",d=>s+=d).on("end",()=>{
  const d=JSON.parse(s).find(x=>x.name===process.argv[1]);console.log(d?d.uuid:"")})' "$DB"; }
write_gen() {
  local id; id=$(db_id)
  [ -n "$id" ] || die "No D1 database \"$DB\" yet: run ./deploy.sh first."
  INV=$( [ -f invites.txt ] && grep -v '^\s*#' invites.txt | tr '\n,' '  ' | tr -s ' ' || true)
  node -e '
    const fs = require("fs"), [id, inv] = process.argv.slice(1);
    if (!/^[0-9a-f-]{36}$/.test(id)) throw new Error("odd database id " + id);
    if (!/^[A-Za-z0-9@._+\- ]*$/.test(inv)) throw new Error("invites.txt: addresses only, one a line");
    let s = fs.readFileSync("wrangler.toml", "utf8")
      .replace(/^database_id = .*$/m, `database_id = "${id}"`)
      .replace(/^workers_dev = false$/m, "workers_dev = true")
      .replace(/^INVITES = .*$/m, `INVITES = "${inv.trim()}"`);
    fs.writeFileSync("wrangler.deploy.toml", "# Made by deploy.sh from wrangler.toml: edit that, not this.\n" + s);' "$id" "$INV"
}
sql() { W d1 execute "$DB" --remote -c "$GEN" --json --command "$1"; }

case "${1:-deploy}" in
  invite)
    write_gen
    label=$(printf '%s' "${2:-friend}" | tr -cd 'A-Za-z0-9 ._@-' | cut -c1-60)
    code=$(openssl rand -base64 33 | tr '+/' '-_' | tr -d '=\n')
    hash=$(printf '%s' "$code" | shasum -a 256 | cut -d' ' -f1)
    sql "INSERT INTO invites (hash, label, created, expires) VALUES ('$hash', '$label', unixepoch(), unixepoch() + 14 * 86400)" >/dev/null
    url=$(cat ../cloud-url.txt 2>/dev/null || echo "https://<your cloud>")
    printf '\nInvite for %s (one use, 14 days):\n%s/join?c=%s\n' "$label" "$url" "$code"
    exit 0 ;;
  users)
    write_gen
    sql "SELECT email, blocked, round(bytes_used / 1048576.0) AS mb, datetime(created, 'unixepoch') AS since,
         (SELECT label FROM invites i WHERE i.user_id = users.id) AS invite FROM users ORDER BY created" |
      node -e 'let s="";process.stdin.on("data",d=>s+=d).on("end",()=>console.table(JSON.parse(s)[0].results))'
    exit 0 ;;
  block|unblock)
    write_gen
    e=$(printf '%s' "${2:?which invite name or email}" | tr -cd 'A-Za-z0-9 ._@+-' | cut -c1-60)
    lo=$(printf '%s' "$e" | tr 'A-Z' 'a-z')
    who_sql="(SELECT id FROM users WHERE email = '$lo' UNION SELECT user_id FROM invites WHERE label = '$e' AND user_id IS NOT NULL)"
    n=$(sql "SELECT count(*) AS n FROM $who_sql" | node -e 'let s="";process.stdin.on("data",d=>s+=d).on("end",()=>console.log(JSON.parse(s)[0].results[0].n))')
    [ "$n" = 1 ] || die "That names $n accounts: use the email or a unique invite name (./deploy.sh users)."
    sql "UPDATE users SET blocked = $([ "$1" = block ] && echo 1 || echo 0) WHERE id IN $who_sql" >/dev/null
    [ "$1" = block ] && sql "DELETE FROM sessions WHERE user_id IN $who_sql" >/dev/null
    echo "$1: $e"; exit 0 ;;
  deploy) ;;
  *) die "Use: ./deploy.sh [invite <name> | users | block <email> | unblock <email>]" ;;
esac

# 3. the database and the file store (made once; found after)
have_db=$(db_id)
[ -n "$have_db" ] || W d1 create "$DB" --location wnam --no-update-config </dev/null
if ! W r2 bucket list 2>&1 | grep -Eq "(^|[[:space:]])$BUCKET([[:space:]]|\$)"; then
  W r2 bucket create "$BUCKET" --location wnam --no-update-config </dev/null 2>&1 | tee /dev/stderr | grep -qiE "created|already" ||
    die "R2 isn't on for this account yet: Cloudflare dashboard > R2 > Purchase R2 / Add R2 subscription (free tier, card on file), then run again."
fi
write_gen

# 4. tables, the phone page, the Worker, its two keys
W d1 migrations apply "$DB" --remote -c "$GEN"
npm run --silent build
out=$(W deploy -c "$GEN" 2>&1 | tee /dev/stderr)
url=$(printf '%s' "$out" | grep -Eo 'https://[a-z0-9.-]+\.workers\.dev' | head -1)
have=$(W secret list -c "$GEN" --format json 2>/dev/null || true)
for k in SESSION_KEY MEDIA_KEY; do
  if ! printf '%s' "$have" | grep -q "\"$k\""; then
    openssl rand -base64 48 | tr -d '\n' | W secret put "$k" -c "$GEN" >/dev/null
    echo "made $k"
  fi
done
[ -n "$url" ] || die "Deployed, but no workers.dev address in the output: open Workers & Pages in the dashboard once (it picks your workers.dev name), then run again."
printf '%s\n' "$url" > ../cloud-url.txt
printf '\nThe Crate cloud is live: %s\nSign yourself up: ./deploy.sh invite "Michael"  (then open the link on the iPhone)\n' "$url"

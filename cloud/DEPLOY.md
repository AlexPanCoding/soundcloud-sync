# Putting The Crate cloud live

The cloud is one Cloudflare Worker with a D1 database and an R2 file store, on **Michael's own personal Cloudflare
account**: never Almari's. The iPhone talks only to it; each Mac sends its songs' cues, waveforms and small sound copies
up and takes the phone's edits back. No Tailscale, no computer of ours has to be on.

## Michael's steps (once, about 10 minutes)

1. Make a free Cloudflare account with a **personal** address (not @almari.store): https://dash.cloudflare.com/sign-up
2. In that account's dashboard: **R2 Object Storage > Purchase R2 Plan** and finish the checkout. It asks for a card;
   it charges nothing while the cloud stays inside R2's free amounts (below).
3. Open **Workers & Pages** once, so the account gets its own `*.workers.dev` address.
4. In Terminal, sign this Mac's Crate tools in to that account (a browser page opens; pick the personal account):

   ```
   cd ~/soundcloud-sync/cloud && XDG_CONFIG_HOME=~/.config/crate-wrangler npx wrangler login
   ```

That's all that needs him. The rest is one command, run by Claude:

```
./deploy.sh                    # makes the database, the file store, the tables, the keys; prints the address
./deploy.sh invite "Michael"   # a one-time link: open it on the iPhone, tap Join
```

`deploy.sh` uses its own sign-in folder (`~/.config/crate-wrangler`), so it never sees the Almari login on this Mac, and
it stops if the signed-in address ends in @almari.store or an account's name says Almari. Running it again updates
the site; it never remakes the keys (that would sign everyone out).

## Friends

- `./deploy.sh invite "Sam"` prints a link (one use, 14 days). Sam opens it **on the iPhone** and taps Join, and lands
  on **Your crate** (then Share > Add to Home Screen).
- Their Mac: The Crate > Options > Connect, paste the cloud's address; the Mac shows a code to type on Your crate.
- Another device later: **Show a code for my phone** on a signed-in one, typed at `/signin` (10 minutes, once).
- Every account sees only its own songs. `./deploy.sh users` lists them; `./deploy.sh block <invite name or email>` ends
  its sessions and stops it signing in (`unblock` undoes it).
- Invite-only is on (`INVITE_ONLY = "1"` in `wrangler.toml`). Addresses in `invites.txt` (one a line, not committed)
  may also make an account with Google, Apple or emailed links once those are set up. Until then, invites and codes are
  the way in; no mail service is needed.

## Limits and costs (Cloudflare's own pages, read Dec 15, 2026)

| | Free each month | Past it |
|---|---|---|
| R2 storage | 10 GB-month, 1M writes, 10M reads, downloads free | about $0.015 per GB-month |
| Workers | 100,000 requests a day, 10 ms CPU each | Workers Paid, $5 a month |
| D1 | 5M rows read and 100,000 written a day, 5 GB | (on Workers Paid) |

- Each account holds 25 GB and 20,000 songs (`MAX_GB`, `MAX_SONGS`); every account together stops at 100 GB
  (`TOTAL_GB`), so the R2 bill can't pass about $1.35 a month without changing that line.
- A first upload of a large library writes many rows: past 100,000 rows in a day, it carries on the next day by itself.
- If the Mac's log shows error 1102 (CPU time), that's the 10 ms limit: move to Workers Paid ($5 a month).

Sources: R2 pricing https://developers.cloudflare.com/r2/pricing/ · R2 needs a subscription bought at checkout
https://developers.cloudflare.com/r2/get-started/ · Workers and D1 limits
https://developers.cloudflare.com/workers/platform/pricing/
